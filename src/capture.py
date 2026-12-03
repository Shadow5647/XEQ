"""System-audio capture with a Core Audio process tap (macOS 14.2+).

The recipe:
    CATapDescription(stereoGlobalTapButExcludeProcesses: [ourselves])
      -> AudioHardwareCreateProcessTap
      -> private aggregate device = real output device + the tap
A small native IOProc (native/tapbridge.m) runs on the aggregate and drives AVAudioEngine,
so no Python runs on the real-time audio thread.

Safety: the tap and the aggregate are *private*, so they belong to this process
and macOS removes them when it exits, even after a crash. SystemTap also
destroys them explicitly on exit.

Mute behaviour (what happens to the ORIGINAL sound while we tap it):
    "unmuted"  apps still play normally; we only listen (step 1: measuring)
    "muted"    apps are silenced at the speakers; only what WE play is heard (step 2+)
"""

import struct
import uuid

import CoreAudio as CA

from coreaudio_util import CAPTURE_NAME, _data_size, default_output_device, is_eqmac_device

MUTE = {"unmuted": CA.CATapUnmuted, "muted": CA.CATapMuted, "muted-when-tapped": CA.CATapMutedWhenTapped}


def _key(k):
    return k.decode() if isinstance(k, bytes) else k


def own_process_object():
    """AudioObjectID of this Python process, so the tap can exclude our own output."""
    import os
    addr = CA.AudioObjectPropertyAddress(CA.kAudioHardwarePropertyTranslatePIDToProcessObject,
                                         CA.kAudioObjectPropertyScopeGlobal, CA.kAudioObjectPropertyElementMain)
    pid = struct.pack("<i", os.getpid())
    status, n, data = CA.AudioObjectGetPropertyData(CA.kAudioObjectSystemObject, addr, 4, pid, 4, None)
    if status != 0:
        raise OSError(f"translate PID to process object: OSStatus {status}")
    return struct.unpack("<I", bytes(data[:4]))[0]


class OutputUnavailable(RuntimeError):
    """The default output can't be captured (today: it is eqMac's virtual device)."""


def real_output_device():
    """(id, name, uid) of the default output; refuses eqMac's virtual device."""
    dev, name, uid = default_output_device()
    if is_eqmac_device(uid):
        raise OutputUnavailable(f"the default output is eqMac's device ({name}). "
                                "Quit eqMac first, so the real speakers/headphones become the default output.")
    return dev, name, uid


class SystemTap:
    """Context manager: stereo taps of the system audio (minus us) + one private aggregate device.

        with SystemTap(mute="unmuted") as tap:
            tap.aggregate_id   # the native helper runs its IOProc on this

    `apps` (Volume Mixer): a list of bundle-ID groups, e.g. [["com.spotify.client"],
    ["com.google.Chrome", "com.google.Chrome.helper"]]. Each group gets its own tap = its own input
    stream so it can have its own gain; tap 0 is everything else. Taps select apps by bundle ID
    (CATapDescription.bundleIDs), so they also catch processes that start later.

    The aggregate's input streams: first the output device's own inputs, if it has any (a USB
    headset's microphone), then one stream per tap. `first_tap_stream` = where the taps start.
    """

    def __init__(self, mute="unmuted", name=CAPTURE_NAME, apps=()):
        if mute not in MUTE:
            raise ValueError(f"mute must be one of {list(MUTE)}")
        self.mute = mute
        self.name = name
        self.apps = [list(g) for g in apps if g]
        self.tap_ids = []
        self.aggregate_id = None
        self.output_uid = None  # the real device we play to (the watcher compares it with the default)
        self.first_tap_stream = 0

    @property
    def tap_id(self):
        """The global tap (stream 0)."""
        return self.tap_ids[0] if self.tap_ids else None

    def _create_tap(self, desc):
        desc.setName_(self.name)
        desc.setPrivate_(True)
        desc.setMuteBehavior_(MUTE[self.mute])
        status, tap_id = CA.AudioHardwareCreateProcessTap(desc, None)
        if status != 0:
            raise OSError(f"AudioHardwareCreateProcessTap failed: OSStatus {status}")
        self.tap_ids.append(tap_id)
        return str(desc.UUID().UUIDString())

    def __enter__(self):
        out_id, _, out_uid = real_output_device()
        self.output_uid = out_uid
        self.first_tap_stream = _data_size(out_id, CA.kAudioDevicePropertyStreams, CA.kAudioObjectPropertyScopeInput) // 4

        try:
            everything = CA.CATapDescription.alloc().initStereoGlobalTapButExcludeProcesses_([own_process_object()])
            if self.apps:
                everything.setBundleIDs_([b for g in self.apps for b in g])  # exclusive tap: excluded too
            tap_uids = [self._create_tap(everything)]
            for group in self.apps:
                one_app = CA.CATapDescription.alloc().initStereoMixdownOfProcesses_([])
                one_app.setBundleIDs_(group)
                one_app.setProcessRestoreEnabled_(True)
                tap_uids.append(self._create_tap(one_app))
        except BaseException:
            self.__exit__(None, None, None)
            raise

        aggregate = {
            _key(CA.kAudioAggregateDeviceNameKey): self.name,
            _key(CA.kAudioAggregateDeviceUIDKey): f"{self.name}-{uuid.uuid4()}",
            _key(CA.kAudioAggregateDeviceMainSubDeviceKey): out_uid,
            _key(CA.kAudioAggregateDeviceIsPrivateKey): True,
            _key(CA.kAudioAggregateDeviceIsStackedKey): False,
            _key(CA.kAudioAggregateDeviceTapAutoStartKey): True,
            _key(CA.kAudioAggregateDeviceSubDeviceListKey): [{_key(CA.kAudioSubDeviceUIDKey): out_uid}],
            _key(CA.kAudioAggregateDeviceTapListKey): [{
                _key(CA.kAudioSubTapDriftCompensationKey): True,
                _key(CA.kAudioSubTapUIDKey): uid,
            } for uid in tap_uids],
        }
        status, self.aggregate_id = CA.AudioHardwareCreateAggregateDevice(aggregate, None)
        if status != 0:
            self.__exit__(None, None, None)
            raise OSError(f"AudioHardwareCreateAggregateDevice failed: OSStatus {status}")
        return self

    def __exit__(self, *exc):
        if self.aggregate_id:
            CA.AudioHardwareDestroyAggregateDevice(self.aggregate_id)
            self.aggregate_id = None
        for tap_id in self.tap_ids:
            CA.AudioHardwareDestroyProcessTap(tap_id)
        self.tap_ids = []
        return False
