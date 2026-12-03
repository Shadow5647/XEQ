"""Small CoreAudio helpers (device lookup) on top of pyobjc's CoreAudio bindings.

pyobjc calling notes (found by testing, pyobjc 13.1):
- AudioObjectGetPropertyData(obj, address, 0, objc.NULL, size, None) -> (status, size, bytes)
  The qualifier argument must be objc.NULL (None raises "converting to a C array").
- Properties that return a CFStringRef come back as 8 raw pointer bytes;
  objc.objc_object(c_void_p=ptr) turns them into a Python-usable string.
"""

import struct

import CoreAudio as CA
import objc

GLOBAL = CA.kAudioObjectPropertyScopeGlobal


def get_property(obj_id, selector, size, scope=GLOBAL, element=0):
    addr = CA.AudioObjectPropertyAddress(selector, scope, element)
    status, n, data = CA.AudioObjectGetPropertyData(obj_id, addr, 0, objc.NULL, size, None)
    if status != 0:
        raise OSError(f"CoreAudio property {selector:#x} on object {obj_id}: OSStatus {status}")
    return bytes(data[:n])


def get_string(obj_id, selector):
    ptr = struct.unpack("<Q", get_property(obj_id, selector, 8))[0]
    return str(objc.objc_object(c_void_p=ptr))


def default_output_device():
    """Return (device_id, name, uid) of the system's default output device."""
    raw = get_property(CA.kAudioObjectSystemObject, CA.kAudioHardwarePropertyDefaultOutputDevice, 4)
    dev = struct.unpack("<I", raw)[0]
    return dev, get_string(dev, CA.kAudioObjectPropertyName), get_string(dev, CA.kAudioDevicePropertyDeviceUID)


def is_eqmac_device(uid):
    """eqMac's virtual devices use UIDs starting with 'EQM' (e.g. EQMOutputCapture)."""
    return uid.startswith("EQM")


CAPTURE_NAME = "XEQ-Capture"  # our own private aggregate (capture.SystemTap); its UID starts with this


def is_own_device(uid):
    """XEQ's capture device: macOS lists it among our devices while XEQ is on. Never an output choice."""
    return uid.startswith(CAPTURE_NAME + "-")


# ---------------- output devices (for the Outputs dropdown and the Volume knob) ----------------

OUTPUT = CA.kAudioObjectPropertyScopeOutput
# kAudioDevicePropertyTransportType four-char codes -> icon names used by the UI
TRANSPORTS = {
    "blue": "bluetooth", "blea": "bluetooth", "bltn": "speaker", "usb ": "usb", "hdmi": "hdmi",
    "dprt": "hdmi", "airp": "airplay", "thun": "usb", "pci ": "usb", "1394": "usb",
}


def _u32(obj_id, selector, scope=GLOBAL, element=0):
    return struct.unpack("<I", get_property(obj_id, selector, 4, scope, element))[0]


def _has(obj_id, selector, scope=GLOBAL, element=0):
    return bool(CA.AudioObjectHasProperty(obj_id, CA.AudioObjectPropertyAddress(selector, scope, element)))


def _data_size(obj_id, selector, scope=GLOBAL):
    addr = CA.AudioObjectPropertyAddress(selector, scope, CA.kAudioObjectPropertyElementMain)
    status, size = CA.AudioObjectGetPropertyDataSize(obj_id, addr, 0, objc.NULL, None)
    return size if status == 0 else 0


def set_property(obj_id, selector, data, scope=GLOBAL, element=0):
    addr = CA.AudioObjectPropertyAddress(selector, scope, element)
    status = CA.AudioObjectSetPropertyData(obj_id, addr, 0, objc.NULL, len(data), data)
    if status != 0:
        raise OSError(f"set CoreAudio property {selector:#x} on object {obj_id}: OSStatus {status}")


def transport_icon(device_id):
    try:
        code = _u32(device_id, CA.kAudioDevicePropertyTransportType)
    except OSError:
        return "speaker"
    return TRANSPORTS.get(code.to_bytes(4, "big").decode("latin-1"), "speaker")


def list_output_devices():
    """Real output devices the user can pick: [{id, name, uid, icon}]. Skips eqMac's virtual
    devices, our own capture device, Apple's hidden aggregates and anything without output streams."""
    size = _data_size(CA.kAudioObjectSystemObject, CA.kAudioHardwarePropertyDevices)
    raw = get_property(CA.kAudioObjectSystemObject, CA.kAudioHardwarePropertyDevices, size)
    ids = struct.unpack(f"<{len(raw) // 4}I", raw)  # count what came back: a device can leave in between
    out = []
    for dev in ids:
        try:
            if _data_size(dev, CA.kAudioDevicePropertyStreams, OUTPUT) == 0:
                continue
            if _has(dev, CA.kAudioDevicePropertyIsHidden) and _u32(dev, CA.kAudioDevicePropertyIsHidden):
                continue
            name, uid = get_string(dev, CA.kAudioObjectPropertyName), get_string(dev, CA.kAudioDevicePropertyDeviceUID)
        except OSError:
            continue
        if is_eqmac_device(uid) or is_own_device(uid) or name.startswith("CADefaultDeviceAggregate"):
            continue
        out.append({"id": dev, "name": name, "uid": uid, "icon": transport_icon(dev)})
    return out


def set_default_output(device_id):
    set_property(CA.kAudioObjectSystemObject, CA.kAudioHardwarePropertyDefaultOutputDevice,
                 struct.pack("<I", device_id))
    set_property(CA.kAudioObjectSystemObject, CA.kAudioHardwarePropertyDefaultSystemOutputDevice,
                 struct.pack("<I", device_id))


def _volume_elements(dev):
    """Which elements carry the output volume: the main one, or one per channel (e.g. Bluetooth)."""
    if _has(dev, CA.kAudioDevicePropertyVolumeScalar, OUTPUT, 0):
        return [0]
    return [el for el in (1, 2) if _has(dev, CA.kAudioDevicePropertyVolumeScalar, OUTPUT, el)]


def device_volume(dev):
    """Hardware output volume 0..1, or None if the device has no volume control."""
    els = _volume_elements(dev)
    if not els:
        return None
    vals = [struct.unpack("<f", get_property(dev, CA.kAudioDevicePropertyVolumeScalar, 4, OUTPUT, el))[0] for el in els]
    return max(vals)


def set_device_volume(dev, value):
    """Set the hardware output volume (what the volume keys change). False if not supported."""
    els = _volume_elements(dev)
    for el in els:
        set_property(dev, CA.kAudioDevicePropertyVolumeScalar, struct.pack("<f", max(0.0, min(1.0, value))), OUTPUT, el)
    return bool(els)
