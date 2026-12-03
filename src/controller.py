"""App state + audio lifecycle behind the UI (src/app.py). No UI code here.

The UI calls these methods from pywebview's worker threads, so everything that touches audio
holds one lock. A watcher thread (1 s) handles the outside world:
    - output device changed (e.g. headphones connected)   -> restart on the new device
    - output sample rate changed (e.g. Bluetooth call mode) -> restart at the new rate
    - eqMac took over / gave back the output               -> wait, then start again
Settings persist in ~/Library/Application Support/XEQ/settings.json.

EQ per output device (opt-in, settings["device_eq"]): settings["eq"] always belongs to the output in
use (device_eq["current"]). When the output changes, that EQ is kept for the old device and the new
device's own EQ comes back (a device seen for the first time keeps the EQ as it is).

The menu-bar icon and the keyboard shortcuts change things outside the window: those methods bump
`_outside`, which levels() reports, so the window re-reads its state.

Volume works like eqMac's: the knob goes 0..2. Up to 1 (100 %) it IS the device's hardware volume
(the same one the volume keys change); above 1 the device stays at 100 % and we add boost gain
(effects.Booster, with a limiter). Balance = per-channel gain in the native helper.
"""

import copy
import json
import math
import os
import re
import threading
import time
import traceback
import uuid

from capture import OutputUnavailable, real_output_device
from coreaudio_util import (default_output_device, device_volume, is_eqmac_device, list_output_devices,
                            set_default_output, set_device_volume, transport_icon)
from effects import EXPERT_MAX_BANDS, FILTERS, FREQUENCIES, GAIN_RANGE, EffectChain
from eq_presets import ADVANCED_PRESETS
from live import LiveAudio, nominal_rate
from mixer import app_groups, icon_data_url
from permission import audio_capture_permission
from spectrum import octave_levels, third_levels, visual_levels
from spatial import DECAY_SECONDS, DEFAULT_MIX, DEFAULT_PRESET, PRESETS, preset_label

APP_NAME = "XEQ"
APP_VERSION = "0.1"
SETTINGS_PATH = os.path.expanduser(f"~/Library/Application Support/{APP_NAME}/settings.json")
RETRY_SECONDS = 2.0
EQ_KINDS = ("advanced", "expert")

FLAT_EXPERT = [
    {"type": "low-shelf", "freq": 80.0, "gain": 0.0, "q": 0.7, "on": True},
    {"type": "peak", "freq": 250.0, "gain": 0.0, "q": 1.0, "on": True},
    {"type": "peak", "freq": 1000.0, "gain": 0.0, "q": 1.0, "on": True},
    {"type": "peak", "freq": 4000.0, "gain": 0.0, "q": 1.0, "on": True},
    {"type": "high-shelf", "freq": 10000.0, "gain": 0.0, "q": 0.7, "on": True},
]


def _slug(name):
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


# Built-in presets: {kind: {id: (name, values)}}. Advanced = eqMac's; Expert ones are ours.
BUILTIN_PRESETS = {
    "advanced": {_slug(n): (n, {"global": 0.0, "bands": list(g)}) for n, g in ADVANCED_PRESETS.items()},
    "expert": {
        "flat": ("Flat", {"global": 0.0, "bands": FLAT_EXPERT}),
        "warm": ("Warm", {"global": 0.0, "bands": [
            {"type": "low-shelf", "freq": 120.0, "gain": 3.0, "q": 0.7, "on": True},
            {"type": "peak", "freq": 3000.0, "gain": -1.5, "q": 1.0, "on": True},
            {"type": "high-shelf", "freq": 10000.0, "gain": -2.0, "q": 0.7, "on": True}]}),
        "clarity": ("Clarity", {"global": -1.0, "bands": [
            {"type": "high-pass", "freq": 35.0, "gain": 0.0, "q": 0.7, "on": True},
            {"type": "peak", "freq": 250.0, "gain": -2.0, "q": 1.2, "on": True},
            {"type": "peak", "freq": 3000.0, "gain": 2.0, "q": 1.0, "on": True},
            {"type": "high-shelf", "freq": 10000.0, "gain": 3.0, "q": 0.7, "on": True}]}),
        "sub-bass": ("Sub Bass", {"global": -3.0, "bands": [
            {"type": "high-pass", "freq": 25.0, "gain": 0.0, "q": 0.7, "on": True},
            {"type": "peak", "freq": 55.0, "gain": 7.0, "q": 1.4, "on": True}]}),
    },
}

DEFAULTS = {
    "power": True,
    "volume": {"gain": 1.0, "boost": True, "balance": 0.0, "open": True, "width": 1.0},
    "eq": {
        "enabled": True, "type": "advanced", "open": True,
        "advanced": {"preset": "flat", **copy.deepcopy(BUILTIN_PRESETS["advanced"]["flat"][1])},
        "expert": {"preset": "flat", **copy.deepcopy(BUILTIN_PRESETS["expert"]["flat"][1])},
    },
    "user_presets": {"advanced": [], "expert": []},
    "spatial": {"enabled": True, "preset": DEFAULT_PRESET, "mix": DEFAULT_MIX, "open": True},
    "mixer": {"open": True, "apps": {}},  # apps: {app bundle ID: {"volume": 0..1, "muted": bool}}
    "theme": {"accent": "green"},
    "shortcuts": {"enabled": True},       # global keyboard shortcuts (src/hotkeys.py)
    # devices: {output UID: {"name": str, "eq": EQ as in "eq" minus "open"}}; current: whose EQ "eq" is
    "device_eq": {"enabled": False, "current": "", "devices": {}},
}
THEMES = ("green", "red", "yellow", "blue", "white")
EQ_STATE_KEYS = ("enabled", "type", "advanced", "expert")  # what "EQ per output device" remembers
FREE_FORM = {"user_presets", "apps", "devices"}  # saved as-is (their keys aren't known in advance)


def db(x):
    return round(20 * math.log10(x), 1) if x > 1e-9 else -120.0


def _same_kind(default, v):
    """A saved value may replace a default only if it is the same kind (True stays a bool...)."""
    if isinstance(default, bool) or isinstance(v, bool):
        return isinstance(default, bool) and isinstance(v, bool)
    if isinstance(default, (int, float)):
        return isinstance(v, (int, float))
    return isinstance(v, type(default))


def _is_user_preset(p):
    return isinstance(p, dict) and isinstance(p.get("id"), str) and isinstance(p.get("name"), str) \
        and isinstance(p.get("values"), dict)


def _merge(base, saved):
    """DEFAULTS filled in with whatever valid keys the saved file has (any depth). A value of the
    wrong kind (a hand-edited or broken file) keeps the default."""
    out = copy.deepcopy(base)
    if not isinstance(saved, dict):
        return out
    for k, v in saved.items():
        if k not in out or not _same_kind(out[k], v):
            continue
        if k == "user_presets":
            out[k] = {kind: [p for p in v[kind] if _is_user_preset(p)] if isinstance(v.get(kind), list) else []
                      for kind in out[k]}
        elif k in FREE_FORM:
            out[k] = copy.deepcopy(v)
        elif isinstance(out[k], dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


def _clean_values(kind, values, current):
    """Validate values coming from the UI for one EQ kind; unknown keys are ignored."""
    v = copy.deepcopy(current)
    g = lambda x: max(-GAIN_RANGE, min(GAIN_RANGE, float(x)))  # noqa: E731
    if "global" in values:
        v["global"] = g(values["global"])
    if "bands" in values:
        if kind == "advanced":
            bands = [g(x) for x in values["bands"]][:len(FREQUENCIES)]
            v["bands"] = bands + [0.0] * (len(FREQUENCIES) - len(bands))
        else:
            v["bands"] = [{
                "type": b.get("type") if b.get("type") in FILTERS else "peak",
                "freq": max(20.0, min(20000.0, float(b.get("freq", 1000)))),
                "gain": g(b.get("gain", 0.0)),
                "q": max(0.1, min(18.0, float(b.get("q", 1.0)))),
                "on": bool(b.get("on", True)),
            } for b in values["bands"][:EXPERT_MAX_BANDS]]
    return v


class Controller:
    def __init__(self, settings_path=SETTINGS_PATH, audio=True):
        self._lock = threading.RLock()
        self._path = settings_path
        self._audio = audio  # False = UI only (development): never touches the sound
        self.settings = self._load()
        self._live = None
        self._chain = None
        self._status, self._error = "off", ""
        self._device = {"id": None, "name": "", "uid": "", "icon": "speaker"}
        self._outputs = []
        self._hw_volume = None  # last hardware volume we set/saw (None: device has none)
        self._rate = None
        self._probing = False  # running unmuted while macOS asks for the recording permission
        self._groups = {}      # Volume Mixer: apps using audio now (mixer.app_groups)
        self._tapped = []      # [(app_id, bundle_ids)] with their own tap in the running capture
        self._mixer_key = None
        self._mixer_version = 0
        self._outside = 0      # +1 when something outside the window changed the state (see top)
        self._last_attempt = 0.0
        self._stop = threading.Event()
        self._save_timer = None
        self._watcher = threading.Thread(target=self._watch, name="device-watch", daemon=True)

    # ---------- lifecycle ----------

    def begin(self):
        """Called once the window is up."""
        with self._lock:
            self._refresh_device()
            self._sync_volume_from_device()
            if self.settings["power"]:
                self._start()
        self._watcher.start()

    def shutdown(self):
        """Stop the capture (the apps play normally again) and save. Called once, from the main
        thread, when the window has closed. It never waits forever: if another thread still holds
        the lock after 3 s, it stops the audio anyway (we are quitting)."""
        self._stop.set()
        locked = self._lock.acquire(timeout=3.0)
        try:
            self._stop_audio()
            self._status = "off"
        finally:
            if locked:
                self._lock.release()
        try:
            self._save_now(timeout=1.0)
        except OSError:
            pass

    # ---------- state for the UI ----------

    def state(self):
        with self._lock:
            s = copy.deepcopy(self.settings)
            s.pop("user_presets")
            s["volume"]["hardware"] = self._hw_volume is not None
            s["device_eq"] = {"enabled": s["device_eq"]["enabled"]}  # the saved EQs stay here
            return {
                "app": APP_NAME,
                "version": APP_VERSION,
                "audio": self._audio,
                **s,
                "eq_presets": {k: self._preset_list(k) for k in EQ_KINDS},
                "frequencies": FREQUENCIES,
                "presets": [{"id": k, "label": preset_label(k), "decay": DECAY_SECONDS[k]} for k in PRESETS],
                "outputs": [{k: d[k] for k in ("name", "uid", "icon")} for d in self._outputs],
                "mixer": self._mixer_view(icons=True),
                "outside": self._outside,
                **self._status_dict(),
            }

    def levels(self, spectrum=False):
        """Meters for the UI poll (~12/s). spectrum=True adds how loud each frequency is right now
        (output after all effects): "bands" = one per Basic EQ slider, "thirds" = 1/3 octaves,
        "visual" = the Visualizer's 24 bars."""
        with self._lock:
            out = {"in": -120.0, "out": -120.0}
            if self._live is not None:
                s = self._live.stats()
                if s.callbacks > 0 and self._status == "waiting" and not self._probing:
                    self._status = "running"
                out = {"in": db(s.in_peak), "out": db(s.out_peak)}
                if spectrum:
                    x = self._live.bridge.read_recent(8192)
                    out["bands"] = octave_levels(x, self._rate)
                    out["thirds"] = third_levels(x, self._rate)
                    out["visual"] = visual_levels(x, self._rate)
            self._sync_volume_from_device()
            out["volume"] = self.settings["volume"]["gain"]
            out["power"] = self.settings["power"]
            out["mixer_version"] = self._mixer_version
            out["outside"] = self._outside
            out.update(self._status_dict())
            return out

    # ---------- UI actions ----------

    def set_power(self, on):
        with self._lock:
            self._set_power(on)
            return self.state()

    def _set_power(self, on):
        self.settings["power"] = bool(on)
        self._save()
        if on:
            self._start()
        else:
            self._stop_audio()
            self._status, self._error = "off", ""

    def set_theme(self, accent):
        with self._lock:
            if accent not in THEMES:
                raise ValueError(f"unknown theme colour {accent!r}")
            self.settings["theme"]["accent"] = accent
            self._save()
            return dict(self.settings["theme"])

    def set_open(self, section, is_open):
        with self._lock:
            if section in ("volume", "eq", "spatial", "mixer"):
                self.settings[section]["open"] = bool(is_open)
                self._save()

    def set_volume(self, changes):
        with self._lock:
            v = self.settings["volume"]  # boost is always available: no "boost" switch
            if "gain" in changes:
                v["gain"] = max(0.0, min(2.0 if v["boost"] else 1.0, float(changes["gain"])))
            if not v["boost"]:
                v["gain"] = min(v["gain"], 1.0)
            if "balance" in changes:
                v["balance"] = max(-1.0, min(1.0, float(changes["balance"])))
            if "width" in changes:
                v["width"] = max(0.0, min(2.0, float(changes["width"])))
            self._apply_volume(write_hardware="gain" in changes or "boost" in changes)
            self._save()
            return dict(v)

    def set_eq(self, changes):
        with self._lock:
            eq = self.settings["eq"]
            if "enabled" in changes:
                eq["enabled"] = bool(changes["enabled"])
            if changes.get("type") in EQ_KINDS:
                eq["type"] = changes["type"]
            self._apply_effects()
            self._save()
            return self._eq_view()

    def set_eq_values(self, kind, values):
        """The user moved a knob/slider/band: values become the 'Manual' preset."""
        with self._lock:
            cur = self.settings["eq"][kind]
            new = _clean_values(kind, values, {k: v for k, v in cur.items() if k != "preset"})
            self.settings["eq"][kind] = {"preset": "manual", **new}
            self._apply_effects()
            self._save()
            return self._eq_view()

    def select_eq_preset(self, kind, preset_id):
        with self._lock:
            values = self._preset_values(kind, preset_id)
            if values is None:
                raise ValueError(f"unknown {kind} preset {preset_id!r}")
            self.settings["eq"][kind] = {"preset": preset_id, **copy.deepcopy(values)}
            self._apply_effects()
            self._save()
            return self._eq_view()

    def save_eq_preset(self, kind, name):
        with self._lock:
            name = str(name).strip()[:40] or "My preset"
            values = {k: v for k, v in self.settings["eq"][kind].items() if k != "preset"}
            preset = {"id": "user-" + uuid.uuid4().hex[:8], "name": name, "values": copy.deepcopy(values)}
            self.settings["user_presets"][kind].append(preset)
            self.settings["eq"][kind]["preset"] = preset["id"]
            self._save()
            return self._eq_view()

    def delete_eq_preset(self, kind, preset_id):
        with self._lock:
            before = self.settings["user_presets"][kind]
            self.settings["user_presets"][kind] = [p for p in before if p["id"] != preset_id]
            if self.settings["eq"][kind]["preset"] == preset_id:
                self.settings["eq"][kind]["preset"] = "manual"
            self._save()
            return self._eq_view()

    def set_spatial(self, changes):
        with self._lock:
            sp = self.settings["spatial"]
            if changes.get("preset") is not None:
                if changes["preset"] not in PRESETS:
                    raise ValueError(f"unknown preset {changes['preset']!r}")
                sp["preset"] = changes["preset"]
            if changes.get("mix") is not None:
                sp["mix"] = max(0.0, min(100.0, float(changes["mix"])))
            if changes.get("enabled") is not None:
                sp["enabled"] = bool(changes["enabled"])
            if changes.get("open") is not None:
                sp["open"] = bool(changes["open"])
            self._apply_effects()
            self._save()
            return dict(sp)

    def get_mixer(self):
        with self._lock:
            return self._mixer_view(icons=True)

    def set_app_volume(self, app_id, changes):
        """Volume Mixer: one app's volume (0..1) and/or mute. Only a new app needing its own tap
        restarts the capture (a short gap); changing an already-tapped app is instant."""
        with self._lock:
            app = self.settings["mixer"]["apps"].setdefault(app_id, {"volume": 1.0, "muted": False})
            if "volume" in changes:
                app["volume"] = max(0.0, min(1.0, float(changes["volume"])))
            if "muted" in changes:
                app["muted"] = bool(changes["muted"])
            if app["volume"] >= 0.999 and not app["muted"] and app_id not in dict(self._tapped):
                self.settings["mixer"]["apps"].pop(app_id)  # back to normal and no tap: forget it
            self._save()
            if self._live is not None:
                if app_id in dict(self._tapped):
                    self._apply_mixer_gains()
                elif self._custom_groups() != self._tapped:
                    self._restart()
            self._mixer_version += 1
            return self._mixer_view(icons=False)

    def set_output(self, uid):
        """Make another device the system's default output; the capture follows it."""
        with self._lock:
            for d in list_output_devices():
                if d["uid"] == uid:
                    set_default_output(d["id"])
                    self._refresh_device()
                    self._sync_volume_from_device(force=True)
                    if self._live is not None:
                        self._restart()
                    return self.state()
            raise ValueError(f"no output device {uid!r}")

    def set_shortcuts(self, on):
        """Saves the switch only; src/app.py (un)registers the keys on the main thread."""
        with self._lock:
            self.settings["shortcuts"]["enabled"] = bool(on)
            self._save()
            return dict(self.settings["shortcuts"])

    def set_device_eq(self, on):
        with self._lock:
            de = self.settings["device_eq"]
            de["enabled"] = bool(on)
            if on:  # the EQ as it is now belongs to the output in use
                de["current"] = ""
                self._follow_device()
            self._save()
            return {"enabled": de["enabled"]}

    # ---------- from the menu-bar icon and keyboard shortcuts (the window re-reads its state) ----------

    def toggle_power(self):
        with self._lock:
            self._set_power(not self.settings["power"])
            self._outside += 1
            return self.settings["power"]

    def toggle_eq(self):
        with self._lock:
            self.set_eq({"enabled": not self.settings["eq"]["enabled"]})
            self._outside += 1
            return self.settings["eq"]["enabled"]

    def toggle_spatial(self):
        with self._lock:
            self.set_spatial({"enabled": not self.settings["spatial"]["enabled"]})
            self._outside += 1
            return self.settings["spatial"]["enabled"]

    def step_eq_preset(self, delta):
        """Next (+1) / previous (-1) preset of the EQ in use (Basic or Advanced), wrapping around.
        From "Manual", next = the first preset, previous = the last. Returns the preset's name."""
        with self._lock:
            kind = self.settings["eq"]["type"]
            items = self._preset_list(kind)
            ids = [p["id"] for p in items]
            current = self.settings["eq"][kind]["preset"]
            i = ids.index(current) if current in ids else (-1 if delta > 0 else 0)
            preset = items[(i + delta) % len(items)]
            self.select_eq_preset(kind, preset["id"])
            self._outside += 1
            return preset["name"]

    def quick_state(self):
        """What the menu-bar menu shows. No lock on purpose: the main thread calls this and must
        never wait behind an audio restart; reading a few dict values is atomic in Python."""
        s = self.settings
        return {"power": s["power"], "eq": s["eq"]["enabled"], "spatial": s["spatial"]["enabled"]}

    # ---------- internals: EQ per output device ----------

    def _eq_snapshot(self):
        return {k: copy.deepcopy(self.settings["eq"][k]) for k in EQ_STATE_KEYS}

    def _load_eq_snapshot(self, snap):
        """Put a device's saved EQ back, checked like values from the UI. A user preset deleted
        since then becomes "Manual" (its values are still there)."""
        eq = self.settings["eq"]
        if isinstance(snap.get("enabled"), bool):
            eq["enabled"] = snap["enabled"]
        if snap.get("type") in EQ_KINDS:
            eq["type"] = snap["type"]
        for kind in EQ_KINDS:
            saved = snap.get(kind)
            if not isinstance(saved, dict):
                continue
            try:
                values = _clean_values(kind, saved, {k: v for k, v in eq[kind].items() if k != "preset"})
            except (TypeError, ValueError, AttributeError):
                continue
            preset = saved.get("preset")
            if preset != "manual" and self._preset_values(kind, preset) is None:
                preset = "manual"
            eq[kind] = {"preset": preset, **values}

    def _follow_device(self):
        """EQ per output device (see the top of this file). Called whenever the device is re-read."""
        de = self.settings["device_eq"]
        uid, name = self._device["uid"], self._device["name"]
        if not de["enabled"] or not uid or is_eqmac_device(uid) or uid == de["current"]:
            return
        if de["current"]:  # keep the EQ for the device we are leaving
            old = de["devices"].setdefault(de["current"], {"name": ""})
            old["eq"] = self._eq_snapshot()
            saved = de["devices"].get(uid, {}).get("eq")
            if isinstance(saved, dict):
                self._load_eq_snapshot(saved)
        de["current"] = uid
        de["devices"][uid] = {"name": name, "eq": self._eq_snapshot()}
        self._apply_effects()
        self._save()
        self._outside += 1

    # ---------- internals: presets ----------

    def _preset_list(self, kind):
        items = [{"id": pid, "name": name, "builtin": True} for pid, (name, _) in BUILTIN_PRESETS[kind].items()]
        items += [{"id": p["id"], "name": p["name"], "builtin": False} for p in self.settings["user_presets"][kind]]
        return items

    def _preset_values(self, kind, preset_id):
        if preset_id in BUILTIN_PRESETS[kind]:
            return BUILTIN_PRESETS[kind][preset_id][1]
        for p in self.settings["user_presets"][kind]:
            if p["id"] == preset_id:
                return p["values"]
        return None

    def _eq_view(self):
        return {"eq": copy.deepcopy(self.settings["eq"]), "eq_presets": {k: self._preset_list(k) for k in EQ_KINDS}}

    # ---------- internals: volume mixer ----------

    def _refresh_apps(self):
        try:
            self._groups = app_groups()
        except Exception:  # listing processes must never break the audio
            return
        key = sorted((a, g["playing"]) for a, g in self._groups.items())
        if key != self._mixer_key:
            self._mixer_key = key
            self._mixer_version += 1

    def _app_gain(self, app_id):
        a = self.settings["mixer"]["apps"].get(app_id, {"volume": 1.0, "muted": False})
        return 0.0 if a["muted"] else a["volume"]

    def _custom_groups(self):
        """[(app_id, bundle_ids)] of running apps with a custom volume/mute: each gets its own tap."""
        out = []
        for app_id in sorted(self.settings["mixer"]["apps"]):
            g = self._groups.get(app_id)
            if g and (self._app_gain(app_id) < 0.999 or app_id in dict(self._tapped)):
                out.append((app_id, tuple(g["bundle_ids"])))
        return out

    def _apply_mixer_gains(self):
        if self._live is None:
            return
        self._live.set_tap_gain(0, 1.0)  # everything else
        for i, (app_id, _) in enumerate(self._tapped, start=1):
            self._live.set_tap_gain(i, self._app_gain(app_id))

    def _mixer_view(self, icons):
        apps = []
        for app_id, g in self._groups.items():
            custom = app_id in self.settings["mixer"]["apps"]
            if not (g["playing"] or (custom and g["is_app"])):
                continue
            a = self.settings["mixer"]["apps"].get(app_id, {"volume": 1.0, "muted": False})
            row = {"id": app_id, "name": g["name"], "volume": a["volume"], "muted": a["muted"], "playing": g["playing"]}
            if icons:
                row["icon"] = icon_data_url(app_id)
            apps.append(row)
        apps.sort(key=lambda r: (not r["playing"], r["name"].lower()))
        return {"open": self.settings["mixer"]["open"], "version": self._mixer_version, "apps": apps}

    # ---------- internals: audio ----------

    def _status_dict(self):
        dev = {k: self._device[k] for k in ("name", "uid", "icon")}
        return {"status": self._status, "error": self._error, "device": dev, "rate": self._rate}

    def _refresh_device(self):
        try:
            dev, name, uid = default_output_device()
            self._device = {"id": dev, "name": name, "uid": uid, "icon": transport_icon(dev)}
        except OSError:
            pass
        try:
            self._outputs = list_output_devices()
        except OSError:
            pass
        self._follow_device()

    def _sync_volume_from_device(self, force=False):
        """Follow the volume keys: if the hardware volume moved, the knob follows (and boost ends)."""
        dev = self._device["id"]
        if dev is None or is_eqmac_device(self._device["uid"]):
            return
        try:
            hw = device_volume(dev)
        except OSError:
            return
        v = self.settings["volume"]
        if hw is None:
            self._hw_volume = None
            return
        changed = self._hw_volume is None or abs(hw - self._hw_volume) > 0.004
        self._hw_volume = hw
        if force or changed or v["gain"] <= 1.0:
            if force or changed or abs(v["gain"] - hw) > 0.004:
                v["gain"] = hw
                self._apply_volume(write_hardware=False)

    def _apply_volume(self, write_hardware):
        v = self.settings["volume"]
        gain = v["gain"] if v["boost"] else min(1.0, v["gain"])
        soft = 1.0
        dev = self._device["id"]
        if write_hardware and self._audio and dev is not None and self._hw_volume is not None:
            try:
                set_device_volume(dev, min(1.0, gain))
                self._hw_volume = min(1.0, gain)
            except OSError:
                pass
        if self._hw_volume is None:  # no hardware volume: do it in software
            soft = min(1.0, gain)
        if self._live is not None:
            bal = v["balance"]
            self._live.bridge.set_output_gains([soft * min(1.0, 1.0 - bal), soft * min(1.0, 1.0 + bal)])
            self._live.bridge.set_width(v["width"])
        self._apply_effects()

    def _apply_effects(self):
        if self._chain is not None:
            self._chain.apply(self.settings)

    def _start(self):
        with self._lock:
            if self._live is not None:
                return
            self._last_attempt = time.monotonic()
            self._refresh_device()
            if not self._audio:
                self._status, self._error = "disabled", ""
                return
            try:
                real_output_device()
            except OutputUnavailable:
                self._status, self._error = "eqmac", ""
                return
            except OSError as e:
                self._status, self._error = "error", str(e)
                return
            # Permission first: without it a muted tap means total silence (see permission.py).
            perm = audio_capture_permission()
            if perm == "denied":
                self._status, self._error = "denied", ""
                return
            self._probing = perm == "unknown"  # not asked yet: run unmuted & silent while macOS asks
            self._refresh_apps()
            tapped = [] if self._probing else self._custom_groups()
            self._status = "starting"
            try:
                chain = EffectChain(self.settings)
                live = LiveAudio(mute="unmuted" if self._probing else "muted", effects=[chain],
                                 output_volume=0.0 if self._probing else 1.0, apps=[list(b) for _, b in tapped])
                live.__enter__()
            except Exception as e:  # report it in the UI, keep the app alive, retry later
                self._status, self._error = "error", str(e)
                return
            self._live, self._chain, self._tapped = live, chain, tapped
            self._rate = live.rate
            self._status, self._error = ("permission" if self._probing else "waiting"), ""
            self._apply_volume(write_hardware=False)
            self._apply_mixer_gains()

    def _stop_audio(self):
        if self._live is not None:
            live, self._live, self._chain, self._tapped = self._live, None, None, []
            live.__exit__(None, None, None)
        self._rate = None

    def _restart(self):
        self._stop_audio()
        self._start()

    def _watch(self):
        tick = 0
        while not self._stop.wait(1.0):
            tick += 1
            try:
                with self._lock:
                    self._watch_tick(tick)
            except Exception:  # one surprise must not stop the watcher: it keeps the sound following
                traceback.print_exc()

    def _watch_tick(self, tick):
        if tick % 3 == 0 or self._live is None:
            self._refresh_device()
        self._refresh_apps()
        if not self.settings["power"]:
            return
        if self._live is None:
            if self._status == "denied" and audio_capture_permission() == "denied":
                return  # wait until the user allows XEQ in System Settings
            if self._audio and time.monotonic() - self._last_attempt >= RETRY_SECONDS:
                self._start()
            return
        if self._probing:  # macOS is asking the user right now
            perm = audio_capture_permission()
            if perm == "allowed":
                self._restart()  # now for real: muted taps, effects heard
            elif perm == "denied":
                self._stop_audio()
                self._status, self._error = "denied", ""
            return
        try:
            _, _, uid = default_output_device()
            rate = nominal_rate(self._live.tap.aggregate_id)
        except OSError:
            return
        # Compare with the device the capture plays to, not self._device: that one was
        # already re-read above every 3rd tick, which would hide a device change
        if uid != self._live.tap.output_uid or is_eqmac_device(uid) or rate != self._rate:
            self._restart()
        elif self._custom_groups() != self._tapped:  # a custom app started, or got a new helper
            self._restart()

    # ---------- settings ----------

    def _load(self):
        try:
            with open(self._path) as f:
                s = _merge(DEFAULTS, json.load(f))
        except (OSError, ValueError):
            return copy.deepcopy(DEFAULTS)
        if s["eq"]["type"] not in EQ_KINDS:  # e.g. "basic" from before it was removed
            s["eq"]["type"] = "advanced"
        if s["spatial"]["preset"] not in PRESETS:  # a room that no longer exists
            s["spatial"]["preset"] = DEFAULT_PRESET
        s["volume"]["boost"] = True  # the Boost checkbox was removed: boost is always available
        return s

    def _save(self):
        """Debounced: a knob drag sends many changes, write once it settles."""
        if self._save_timer is not None:
            self._save_timer.cancel()
        self._save_timer = threading.Timer(0.5, self._save_now)
        self._save_timer.daemon = True
        self._save_timer.start()

    def _save_now(self, timeout=-1):
        locked = self._lock.acquire(timeout=timeout)
        try:
            data = json.dumps(self.settings, indent=2)
        finally:
            if locked:
                self._lock.release()
        os.makedirs(os.path.dirname(self._path), exist_ok=True)
        tmp = self._path + ".tmp"
        with open(tmp, "w") as f:
            f.write(data)
        os.replace(tmp, self._path)
