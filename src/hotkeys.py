"""Global keyboard shortcuts: they work in any app, also while XEQ's window is hidden.

Carbon's RegisterEventHotKey (public, still the standard way on macOS 27), called with ctypes:
pyobjc has no Carbon wrapper. Unlike NSEvent's global monitors it needs no Accessibility or Input
Monitoring permission, and the key press is not passed on to the app in front.

All keys use Control + Option + Command, which apps and macOS almost never use, so nothing is
taken away from other apps. Key codes are physical key positions (kVK_ANSI_*), so they work with any
keyboard layout, Thai included.

Main thread only: register/unregister there, and the handler is called there (Cocoa's run loop
dispatches the Carbon event). The handler must return quickly: see app.py for what it starts.
"""

import ctypes
import traceback
from ctypes import CFUNCTYPE, POINTER, Structure, byref, c_int32, c_uint32, c_ulong, c_void_p

_carbon = ctypes.CDLL("/System/Library/Frameworks/Carbon.framework/Carbon")


def _fourcc(s):
    return int.from_bytes(s.encode("ascii"), "big")


class EventHotKeyID(Structure):
    _fields_ = [("signature", c_uint32), ("id", c_uint32)]


class EventTypeSpec(Structure):
    _fields_ = [("eventClass", c_uint32), ("eventKind", c_uint32)]


# OSStatus handler(EventHandlerCallRef, EventRef, void *userData)
HANDLER = CFUNCTYPE(c_int32, c_void_p, c_void_p, c_void_p)

_carbon.GetApplicationEventTarget.restype = c_void_p
_carbon.GetApplicationEventTarget.argtypes = []
_carbon.InstallEventHandler.restype = c_int32
_carbon.InstallEventHandler.argtypes = [c_void_p, HANDLER, c_ulong, POINTER(EventTypeSpec), c_void_p, POINTER(c_void_p)]
_carbon.RegisterEventHotKey.restype = c_int32
_carbon.RegisterEventHotKey.argtypes = [c_uint32, c_uint32, EventHotKeyID, c_void_p, c_uint32, POINTER(c_void_p)]
_carbon.UnregisterEventHotKey.restype = c_int32
_carbon.UnregisterEventHotKey.argtypes = [c_void_p]
_carbon.GetEventParameter.restype = c_int32
_carbon.GetEventParameter.argtypes = [c_void_p, c_uint32, c_uint32, c_void_p, c_ulong, c_void_p, c_void_p]

K_EVENT_CLASS_KEYBOARD = _fourcc("keyb")
K_EVENT_HOT_KEY_PRESSED = 5
K_EVENT_PARAM_DIRECT_OBJECT = _fourcc("----")
TYPE_EVENT_HOT_KEY_ID = _fourcc("hkid")
EVENT_NOT_HANDLED = -9874
SIGNATURE = _fourcc("XEQk")

# Carbon modifier bits (Events.h)
CMD, SHIFT, OPTION, CONTROL = 1 << 8, 1 << 9, 1 << 11, 1 << 12
MODIFIERS = CONTROL | OPTION | CMD
MODIFIER_TEXT = "⌃⌥⌘"

# name: (virtual key code, key as shown in a menu, what it does). Order = menu order.
SHORTCUTS = {
    "window": (0x07, "x", "Show / hide XEQ"),
    "power": (0x23, "p", "Turn XEQ on / off"),
    "eq": (0x0E, "e", "Equalizer on / off"),
    "next": (0x1E, "]", "Next EQ preset"),
    "previous": (0x21, "[", "Previous EQ preset"),
    "spatial": (0x01, "s", "Spatial Audio on / off"),
}
_NAMES = list(SHORTCUTS)


def describe():
    """[(keys as text, what it does)] for the UI, e.g. ("⌃⌥⌘X", "Show / hide XEQ")."""
    return [(MODIFIER_TEXT + key.upper(), text) for _, key, text in SHORTCUTS.values()]


class HotKeys:
    """on_press(name) is called on the main thread when one of SHORTCUTS is pressed."""

    def __init__(self, on_press):
        self._on_press = on_press
        self._refs = {}
        self._target = _carbon.GetApplicationEventTarget()
        self._handler = HANDLER(self._handle)  # keep a reference: the C side only has a pointer
        spec = EventTypeSpec(K_EVENT_CLASS_KEYBOARD, K_EVENT_HOT_KEY_PRESSED)
        ref = c_void_p()
        status = _carbon.InstallEventHandler(self._target, self._handler, 1, byref(spec), None, byref(ref))
        if status != 0:
            raise OSError(f"InstallEventHandler: OSStatus {status}")

    @property
    def enabled(self):
        return bool(self._refs)

    def enable(self):
        """Register every shortcut. Returns the names another app already holds (those are skipped)."""
        self.disable()
        taken = []
        for i, name in enumerate(_NAMES, start=1):
            code = SHORTCUTS[name][0]
            ref = c_void_p()
            status = _carbon.RegisterEventHotKey(code, MODIFIERS, EventHotKeyID(SIGNATURE, i), self._target, 0, byref(ref))
            if status == 0:
                self._refs[name] = ref
            else:
                taken.append(name)
        return taken

    def disable(self):
        for ref in self._refs.values():
            _carbon.UnregisterEventHotKey(ref)
        self._refs = {}

    def _handle(self, _call_ref, event, _user_data):
        key = EventHotKeyID()
        status = _carbon.GetEventParameter(event, K_EVENT_PARAM_DIRECT_OBJECT, TYPE_EVENT_HOT_KEY_ID, None,
                                           ctypes.sizeof(key), None, byref(key))
        if status != 0 or key.signature != SIGNATURE or not 1 <= key.id <= len(_NAMES):
            return EVENT_NOT_HANDLED
        try:
            self._on_press(_NAMES[key.id - 1])
        except Exception:  # an exception must never cross back into C
            traceback.print_exc()
        return 0
