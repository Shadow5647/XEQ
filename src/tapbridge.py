"""Python side of the native real-time helper (native/tapbridge.m).

Build it once with scripts/build_native.sh. Python never touches audio samples:
the helper's IOProc moves them tap -> AVAudioEngine (manual rendering, realtime)
-> speakers, and Python only reads the counters and peak meters.

Order (the helper checks the first two):
    1. engine.enableManualRenderingMode(.realtime, format, maxFrames)
    2. TapBridge(engine, aggregate_id)      installs the input block
    3. connect the graph, engine.prepare(), engine.start()
    4. bridge.start()                       audio starts flowing
    ...
    bridge.close() (stops the IOProc), then engine.stop()
"""

import ctypes
import os

import numpy as np
import objc

from paths import NATIVE_LIB as LIB_PATH  # project: native/build/, built app: Contents/Resources/native/

ERRORS = {
    -1: "the engine is not in manual rendering realtime mode",
    -2: "the engine format must be deinterleaved Float32 with 1-8 channels",
    -3: "could not install the engine input block",
    -4: "a device stream is not Float32 PCM",
    -5: "already started",
}


class Stats(ctypes.Structure):
    _fields_ = [
        ("callbacks", ctypes.c_uint64),
        ("frames", ctypes.c_uint64),
        ("render_errors", ctypes.c_uint64),
        ("input_short", ctypes.c_uint64),
        ("in_peak", ctypes.c_float),   # captured system audio, since the last read
        ("out_peak", ctypes.c_float),  # what we sent to the speakers, since the last read
        ("last_error", ctypes.c_int32),
    ]


_lib = None


def _load():
    global _lib
    if _lib is None:
        if not os.path.exists(LIB_PATH):
            raise SystemExit("error: native helper not built. Run: scripts/build_native.sh")
        lib = ctypes.cdll.LoadLibrary(LIB_PATH)
        lib.tb_new.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.POINTER(ctypes.c_int32)]
        lib.tb_new.restype = ctypes.c_void_p
        lib.tb_start.argtypes = [ctypes.c_void_p]
        lib.tb_start.restype = ctypes.c_int32
        lib.tb_stop.argtypes = [ctypes.c_void_p]
        lib.tb_stop.restype = None
        lib.tb_stats.argtypes = [ctypes.c_void_p, ctypes.POINTER(Stats)]
        lib.tb_stats.restype = None
        lib.tb_free.argtypes = [ctypes.c_void_p]
        lib.tb_free.restype = None
        lib.tb_set_stream_gain.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_float]
        lib.tb_set_stream_gain.restype = None
        lib.tb_set_output_gain.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_float]
        lib.tb_set_output_gain.restype = None
        lib.tb_read_recent.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_float), ctypes.c_uint32]
        lib.tb_read_recent.restype = ctypes.c_uint32
        lib.tb_set_width.argtypes = [ctypes.c_void_p, ctypes.c_float]
        lib.tb_set_width.restype = None
        _lib = lib
    return _lib


def _describe(code):
    return ERRORS.get(code, f"OSStatus {code}")


class TapBridge:
    def __init__(self, engine, device_id):
        lib = _load()
        err = ctypes.c_int32(0)
        self._engine = engine  # keep the engine alive as long as the bridge
        self._h = lib.tb_new(objc.pyobjc_id(engine), device_id, ctypes.byref(err))
        if not self._h:
            raise OSError(f"tapbridge: {_describe(err.value)}")

    def start(self):
        status = _lib.tb_start(self._h)
        if status != 0:
            raise OSError(f"tapbridge start: {_describe(status)}")

    def stats(self):
        s = Stats()
        _lib.tb_stats(self._h, ctypes.byref(s))
        return s

    def set_stream_gain(self, index, gain):
        """Gain of the aggregate's input stream `index` (LiveAudio.set_tap_gain: which one is a tap)."""
        _lib.tb_set_stream_gain(self._h, index, float(gain))

    def set_output_gains(self, gains):
        """Balance / software volume: one gain per output channel (left, right)."""
        for i, g in enumerate(gains):
            _lib.tb_set_output_gain(self._h, i, float(g))

    def set_width(self, width):
        """Stereo Width: 0 = mono, 1 = unchanged, 2 = extra wide (mid/side, before the effects)."""
        _lib.tb_set_width(self._h, float(width))

    def read_recent(self, n=4096):
        """The last n output samples (mono float32, oldest first), for the spectrum analyzer.
        Just after the start the helper has fewer: it copies them to the front, and they move to
        the end here (silence before them), so the length stays n."""
        out = np.zeros(n, dtype=np.float32)
        got = _lib.tb_read_recent(self._h, out.ctypes.data_as(ctypes.POINTER(ctypes.c_float)), n)
        return out if got >= n else np.roll(out, n - got)

    def close(self):
        """Stops the real-time callback (synchronously) and frees the helper."""
        if self._h:
            _lib.tb_free(self._h)
            self._h = None
