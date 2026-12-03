"""Volume Mixer: which apps are making sound, grouped per app, with name + icon.

Core Audio lists every process that uses audio (kAudioHardwarePropertyProcessObjectList). Many apps
play through helper processes (Chrome Helper, Discord Helper (Renderer), ...). A helper is grouped
under the app whose bundle folder contains it (".../Opera GX.app/Contents/Frameworks/.../Opera
Helper.app" -> Opera GX); NSWorkspace lists helpers as running apps too, so only regular/accessory
apps can own a group. Each group with a custom volume
gets its own tap (capture.SystemTap(apps=...)), and its gain is set in the native helper.

Safari & co. play through the shared "com.apple.WebKit.GPU" process: it shows up as its own row
("Web content (Safari)") because Core Audio can't tell which app it plays for.
"""

import base64
import os
import struct

import AppKit
import CoreAudio as CA

from coreaudio_util import _data_size, get_property, get_string

SPECIAL_NAMES = {
    "com.apple.WebKit.GPU": "Web content (Safari)",
    "com.apple.WebKit.WebContent": "Web content (Safari)",
}
HIDDEN = {"com.apple.audio.Core-Audio-Driver-Service.helper", "systemsoundserverd", "com.apple.CoreSpeech"}
_icon_cache = {}


def _u32(obj, sel):
    return struct.unpack("<I", get_property(obj, sel, 4))[0]


def audio_processes():
    """[{obj, pid, bundle_id, playing}] for every process Core Audio knows (except us)."""
    size = _data_size(CA.kAudioObjectSystemObject, CA.kAudioHardwarePropertyProcessObjectList)
    raw = get_property(CA.kAudioObjectSystemObject, CA.kAudioHardwarePropertyProcessObjectList, size)
    objs = struct.unpack(f"<{len(raw) // 4}I", raw)  # count what came back: a process can quit in between
    me = os.getpid()
    out = []
    for o in objs:
        try:
            pid = struct.unpack("<i", get_property(o, CA.kAudioProcessPropertyPID, 4))[0]
            bid = get_string(o, CA.kAudioProcessPropertyBundleID)
            playing = bool(_u32(o, CA.kAudioProcessPropertyIsRunningOutput))
        except (OSError, ValueError):
            continue
        if pid != me and bid and bid not in HIDDEN:
            out.append({"obj": o, "pid": pid, "bundle_id": bid, "playing": playing})
    return out


def _running_apps():
    """{bundle_id: NSRunningApplication} for real apps (Dock or menu-bar apps, not helpers/daemons)."""
    apps = {}
    for app in AppKit.NSWorkspace.sharedWorkspace().runningApplications():
        bid = app.bundleIdentifier()
        if bid and app.activationPolicy() != AppKit.NSApplicationActivationPolicyProhibited:
            apps[str(bid)] = app
    return apps


def _bundle_path(app):
    url = app.bundleURL() if app is not None else None
    return str(url.path()) if url is not None else None


def _owner(process, running, roots):
    """The app a process plays for: the outermost running app whose bundle folder contains the
    process's bundle (helpers live inside their app), else the process itself if it is an app,
    else the app with the longest bundle-ID prefix, else the process itself."""
    bid = process["bundle_id"]
    if bid in SPECIAL_NAMES:
        return bid
    path = _bundle_path(AppKit.NSRunningApplication.runningApplicationWithProcessIdentifier_(process["pid"]))
    if path:
        owners = [(len(root), app_id) for app_id, root in roots.items() if path.startswith(root + "/")]
        if owners:
            return min(owners)[1]
    if bid in running:
        return bid
    prefixes = [a for a in running if bid.startswith(a + ".")]
    return max(prefixes, key=len) if prefixes else bid


def icon_data_url(app_id, running=None):
    """A small PNG of the app's icon as a data: URL (cached)."""
    if app_id in _icon_cache:
        return _icon_cache[app_id]
    url = ""
    try:
        running = running if running is not None else _running_apps()
        app = running.get(app_id)
        image = app.icon() if app is not None else None
        if image is None:
            path = AppKit.NSWorkspace.sharedWorkspace().URLForApplicationWithBundleIdentifier_(app_id)
            image = AppKit.NSWorkspace.sharedWorkspace().iconForFile_(path.path()) if path else None
        if image is not None:
            size = AppKit.NSMakeSize(32, 32)
            rep = AppKit.NSBitmapImageRep.alloc().initWithBitmapDataPlanes_pixelsWide_pixelsHigh_bitsPerSample_samplesPerPixel_hasAlpha_isPlanar_colorSpaceName_bytesPerRow_bitsPerPixel_(
                None, 64, 64, 8, 4, True, False, AppKit.NSDeviceRGBColorSpace, 0, 0)
            rep.setSize_(size)
            AppKit.NSGraphicsContext.saveGraphicsState()
            AppKit.NSGraphicsContext.setCurrentContext_(AppKit.NSGraphicsContext.graphicsContextWithBitmapImageRep_(rep))
            image.drawInRect_fromRect_operation_fraction_(AppKit.NSMakeRect(0, 0, 32, 32), AppKit.NSZeroRect, AppKit.NSCompositingOperationCopy, 1.0)
            AppKit.NSGraphicsContext.restoreGraphicsState()
            png = rep.representationUsingType_properties_(AppKit.NSBitmapImageFileTypePNG, None)
            url = "data:image/png;base64," + base64.b64encode(bytes(png)).decode()
    except Exception:  # an icon is cosmetic; never let it break the mixer
        url = ""
    _icon_cache[app_id] = url
    return url


def app_groups():
    """{app_id: {"name", "bundle_ids": [...], "playing": bool, "is_app": bool}} for everything using
    audio now. is_app=False: a background service (shown only while it plays)."""
    running = _running_apps()
    roots = {a: r.rstrip("/") for a, r in ((a, _bundle_path(app)) for a, app in running.items()) if r}
    procs = audio_processes()
    owners = [_owner(p, running, roots) for p in procs]
    # A helper whose folder macOS won't tell us goes where another process with the same bundle ID went.
    known = {p["bundle_id"]: o for p, o in zip(procs, owners) if o != p["bundle_id"]}
    groups = {}
    for p, app_id in zip(procs, owners):
        app_id = known.get(p["bundle_id"], app_id)
        g = groups.setdefault(app_id, {"name": None, "bundle_ids": [], "playing": False,
                                       "is_app": app_id in running or app_id in SPECIAL_NAMES})
        if p["bundle_id"] not in g["bundle_ids"]:
            g["bundle_ids"].append(p["bundle_id"])
        g["playing"] |= p["playing"]
    for app_id, g in groups.items():
        app = running.get(app_id)
        g["name"] = SPECIAL_NAMES.get(app_id) or (str(app.localizedName()) if app is not None else app_id.split(".")[-1])
        g["bundle_ids"].sort()
    return groups
