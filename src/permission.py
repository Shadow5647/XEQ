"""May XEQ record system audio? (macOS "Screen & System Audio Recording" permission.)

There is no public API to ask. A process tap without permission simply delivers silence, and with
the apps muted that means NO sound at all. So before muting anything we check, read-only, with
TCC's TCCAccessPreflight (private TCC.framework, the same check audio tools like AudioCap use):

    "allowed"  -> go ahead
    "denied"   -> don't touch the sound; show the problem and a way to open System Settings
    "unknown"  -> not asked yet: macOS asks when a tap first runs (controller starts an unmuted
                  probe so nothing goes silent while the question is on screen)

If TCC can't be loaded, we report "allowed" and behave as before.
"""

import ctypes
import subprocess

_SERVICE = b"kTCCServiceAudioCapture"
_UTF8 = 0x08000100
_SETTINGS_URL = "x-apple.systempreferences:com.apple.preference.security?Privacy_ScreenCapture"

try:
    _cf = ctypes.cdll.LoadLibrary("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
    _cf.CFStringCreateWithCString.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_uint32]
    _cf.CFStringCreateWithCString.restype = ctypes.c_void_p
    _tcc = ctypes.cdll.LoadLibrary("/System/Library/PrivateFrameworks/TCC.framework/Versions/A/TCC")
    _tcc.TCCAccessPreflight.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    _tcc.TCCAccessPreflight.restype = ctypes.c_int
    _service = _cf.CFStringCreateWithCString(None, _SERVICE, _UTF8)  # kept for the app's lifetime
except (OSError, AttributeError):
    _tcc = None


def audio_capture_permission():
    if _tcc is None:
        return "allowed"
    result = _tcc.TCCAccessPreflight(_service, None)
    return {0: "allowed", 1: "denied"}.get(result, "unknown")


def open_privacy_settings():
    """System Settings > Privacy & Security > Screen & System Audio Recording."""
    subprocess.Popen(["open", _SETTINGS_URL])
