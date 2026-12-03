"""Check the controller's logic without sound: EQ per output device, preset stepping, the
menu-bar/shortcut toggles, and settings files from older versions.

No audio at all: Controller(audio=False), the output devices are fakes (headphones / speakers), and
set_device_volume is blocked (the Volume knob would change the Mac's real volume).

    .venv/bin/python tests/check_controller.py      # must print ALL PASSED
"""
import copy
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
import controller as C  # noqa: E402

checks = []


def check(name, ok, detail=""):
    checks.append(bool(ok))
    print(f"{'PASS' if ok else 'FAIL'}  {name}{': ' + str(detail) if detail else ''}")


# ---------- fake devices, real volume blocked ----------

DEVICES = {"phones": (11, "Headphones"), "speakers": (22, "MacBook Speakers")}
current = {"uid": "phones"}


def fake_default_output():
    dev, name = DEVICES[current["uid"]]
    return dev, name, current["uid"]


def blocked(*_):
    raise AssertionError("set_device_volume must not be called in tests")


C.default_output_device = fake_default_output
C.list_output_devices = lambda: [{"id": d, "name": n, "uid": u, "icon": "speaker"} for u, (d, n) in DEVICES.items()]
C.transport_icon = lambda dev: "headphones"
C.device_volume = lambda dev: None
C.set_device_volume = blocked
C.set_default_output = blocked


def switch_to(uid):
    current["uid"] = uid
    c._refresh_device()  # what the 1 s watcher does


tmp = tempfile.mkdtemp()
path = os.path.join(tmp, "settings.json")
c = C.Controller(settings_path=path, audio=False)
c._refresh_device()

# ---------- EQ per output device ----------

check("per-device EQ is off by default", c.settings["device_eq"]["enabled"] is False)
c.select_eq_preset("advanced", "rock")
switch_to("speakers")
check("off: switching outputs keeps the EQ", c.settings["eq"]["advanced"]["preset"] == "rock")
switch_to("phones")

before = c._outside
c.set_device_eq(True)
check("on: the EQ as it is belongs to the output in use", c.settings["device_eq"]["current"] == "phones")
c.select_eq_preset("advanced", "bass-booster")
switch_to("speakers")
check("a device seen for the first time keeps the EQ as it is",
      c.settings["eq"]["advanced"]["preset"] == "bass-booster", c.settings["eq"]["advanced"]["preset"])
c.select_eq_preset("advanced", "flat")
c.set_eq({"enabled": False, "type": "expert"})
switch_to("phones")
eq = c.settings["eq"]
check("back on the headphones: their EQ comes back (preset, values, on, tab)",
      eq["advanced"]["preset"] == "bass-booster" and eq["enabled"] and eq["type"] == "advanced"
      and eq["advanced"]["bands"] == list(C.BUILTIN_PRESETS["advanced"]["bass-booster"][1]["bands"]),
      f'{eq["advanced"]["preset"]}, enabled={eq["enabled"]}, type={eq["type"]}')
switch_to("speakers")
eq = c.settings["eq"]
check("and the speakers' EQ comes back too", eq["advanced"]["preset"] == "flat" and not eq["enabled"] and eq["type"] == "expert")
check("the window is told (outside counter)", c._outside > before, f"{before} -> {c._outside}")
check("the window never gets the saved EQs", set(c.state()["device_eq"]) == {"enabled"}, c.state()["device_eq"])

# a deleted user preset in a device's saved EQ becomes "Manual" (its values stay)
c.set_eq({"type": "advanced"})
c.set_eq_values("advanced", {"bands": [5.0] * 10})
c.save_eq_preset("advanced", "Mine")
mine = c.settings["eq"]["advanced"]["preset"]
switch_to("phones")
c.delete_eq_preset("advanced", mine)
switch_to("speakers")
a = c.settings["eq"]["advanced"]
check("deleted preset -> Manual, values kept", a["preset"] == "manual" and a["bands"] == [5.0] * 10, a["preset"])

# bad data in a saved device EQ is ignored, never crashes
c.settings["device_eq"]["devices"]["phones"]["eq"] = {"enabled": "yes", "type": "weird", "advanced": {"bands": "x"}, "expert": 3}
switch_to("phones")
check("broken saved EQ: ignored safely", c.settings["eq"]["type"] in C.EQ_KINDS)

# eqMac's device and an empty UID never take part
DEVICES["EQMOutputCapture"] = (33, "eqMac")
switch_to("EQMOutputCapture")
check("eqMac's device is skipped", c.settings["device_eq"]["current"] == "phones")

# turning it off: nothing follows the device any more
c.set_device_eq(False)
c.select_eq_preset("advanced", "rock")
switch_to("speakers")
check("off again: EQ stays when the output changes", c.settings["eq"]["advanced"]["preset"] == "rock")

# ---------- preset stepping (keyboard shortcut / menu) ----------

c.set_eq({"type": "advanced"})
ids = [p["id"] for p in c._preset_list("advanced")]
c.select_eq_preset("advanced", ids[0])
name = c.step_eq_preset(1)
check("next preset", c.settings["eq"]["advanced"]["preset"] == ids[1], name)
c.step_eq_preset(-1)
c.step_eq_preset(-1)
check("previous from the first wraps to the last", c.settings["eq"]["advanced"]["preset"] == ids[-1])
c.step_eq_preset(1)
check("next from the last wraps to the first", c.settings["eq"]["advanced"]["preset"] == ids[0])
c.set_eq_values("advanced", {"global": -1.0})
c.step_eq_preset(1)
check("from Manual, next = the first preset", c.settings["eq"]["advanced"]["preset"] == ids[0])
c.set_eq_values("advanced", {"global": -1.0})
c.step_eq_preset(-1)
check("from Manual, previous = the last preset", c.settings["eq"]["advanced"]["preset"] == ids[-1])
c.set_eq({"type": "expert"})
xids = [p["id"] for p in c._preset_list("expert")]
c.select_eq_preset("expert", xids[0])
c.step_eq_preset(1)
check("steps the EQ in use (Advanced tab)", c.settings["eq"]["expert"]["preset"] == xids[1])

# ---------- toggles ----------

n = c._outside
eq_on = c.settings["eq"]["enabled"]
check("toggle EQ", c.toggle_eq() == (not eq_on) and c.toggle_eq() == eq_on)
sp_on = c.settings["spatial"]["enabled"]
check("toggle Spatial", c.toggle_spatial() == (not sp_on) and c.toggle_spatial() == sp_on)
pw = c.settings["power"]
check("toggle power (no audio here)", c.toggle_power() == (not pw) and c.toggle_power() == pw)
check("each toggle tells the window", c._outside == n + 6, f"{n} -> {c._outside}")
check("quick_state for the menu", c.quick_state() == {"power": pw, "eq": eq_on, "spatial": sp_on}, c.quick_state())
c.set_shortcuts(False)
check("shortcuts switch saved in settings", c.settings["shortcuts"] == {"enabled": False})

# ---------- settings files ----------

c._save_now()
with open(path) as f:
    saved = json.load(f)
check("saved: shortcuts + device EQs", saved["shortcuts"]["enabled"] is False and "phones" in saved["device_eq"]["devices"])
again = C.Controller(settings_path=path, audio=False)
check("loaded back the same", again.settings["device_eq"] == c.settings["device_eq"])

old = copy.deepcopy(C.DEFAULTS)  # a settings file from before these features
for k in ("shortcuts", "device_eq"):
    old.pop(k)
old_path = os.path.join(tmp, "old.json")
with open(old_path, "w") as f:
    json.dump(old, f)
o = C.Controller(settings_path=old_path, audio=False)
check("older settings file: new keys get their defaults",
      o.settings["shortcuts"] == {"enabled": True} and o.settings["device_eq"] == {"enabled": False, "current": "", "devices": {}})

print("ALL PASSED" if all(checks) else f"{checks.count(False)} FAILED")
sys.exit(0 if all(checks) else 1)
