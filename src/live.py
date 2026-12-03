"""Live system audio: all apps -> our effects -> speakers, in real time.

    with LiveAudio(mute="muted", effects=[SpatialAudio("cathedral", 40)]) as live:
        live.stats()   # peaks + counters from the native helper

Pieces:
    SystemTap   process tap + private aggregate (tap = input, real speakers = output)
    AVAudioEngine in manual rendering REALTIME mode at the aggregate's sample rate:
        inputNode -> effect nodes ... -> mainMixer
    TapBridge   native IOProc on the aggregate that drives the engine

The aggregate only starts running once some app plays sound (tap auto-start), and then
keeps running; while everything is silent there are no callbacks at all (that's fine).

AVAudioEngine never opens a hardware device itself, so it does not create its
default input+output aggregate (which would open the Bluetooth mic and drop
AirPods-style headsets into 16 kHz call mode).
"""

import struct

import AVFoundation as AV
import CoreAudio as CA

from capture import SystemTap
from coreaudio_util import get_property
from tapbridge import TapBridge

MAX_FRAMES = 4096


def nominal_rate(device_id):
    return struct.unpack("<d", get_property(device_id, CA.kAudioDevicePropertyNominalSampleRate, 8))[0]


class LiveAudio:
    """effects: objects with `.nodes` (list of AVAudioNodes, in order) or a single `.node`,
    and `.reapply()` (called after engine start). The native helper is `self.bridge`."""

    def __init__(self, mute="muted", effects=(), output_volume=1.0, channels=2, apps=()):
        self.mute = mute
        self.apps = apps  # Volume Mixer: bundle-ID groups with their own tap (see SystemTap)
        self.effects = list(effects)
        self.output_volume = output_volume
        self.channels = channels
        self.tap = None
        self.engine = None
        self.bridge = None
        self.rate = None

    def __enter__(self):
        self.tap = SystemTap(mute=self.mute, apps=self.apps).__enter__()
        try:
            self._start()
        except BaseException:
            self.__exit__(None, None, None)
            raise
        return self

    def _start(self):
        self.rate = nominal_rate(self.tap.aggregate_id)
        fmt = AV.AVAudioFormat.alloc().initStandardFormatWithSampleRate_channels_(self.rate, self.channels)
        engine = AV.AVAudioEngine.alloc().init()
        ok, err = engine.enableManualRenderingMode_format_maximumFrameCount_error_(
            AV.AVAudioEngineManualRenderingModeRealtime, fmt, MAX_FRAMES, None)
        if not ok:
            raise OSError(f"enableManualRenderingMode: {err.localizedDescription() if err else '?'}")
        self.engine = engine
        self.bridge = TapBridge(engine, self.tap.aggregate_id)
        for i in range(self.tap.first_tap_stream):  # the output device's own inputs (a headset mic)
            self.bridge.set_stream_gain(i, 0.0)     # are in the aggregate too: never play them

        chain = [engine.inputNode()]
        for fx in self.effects:
            for node in getattr(fx, "nodes", None) or [fx.node]:
                engine.attachNode_(node)
                chain.append(node)
        chain.append(engine.mainMixerNode())
        for a, b in zip(chain, chain[1:]):
            engine.connect_to_format_(a, b, fmt)
        engine.mainMixerNode().setOutputVolume_(self.output_volume)

        engine.prepare()
        ok, err = engine.startAndReturnError_(None)
        if not ok:
            raise OSError(f"engine start: {err.localizedDescription() if err else '?'}")
        for fx in self.effects:
            fx.reapply()  # engine start resets AVAudioUnitReverb's preset
        self.bridge.start()

    def stats(self):
        return self.bridge.stats()

    def set_tap_gain(self, k, gain):
        """Volume Mixer: gain of tap k (0 = everything else, 1.. = the `apps` groups in order)."""
        self.bridge.set_stream_gain(self.tap.first_tap_stream + k, gain)

    def __exit__(self, *exc):
        if self.bridge is not None:
            self.bridge.close()  # real-time callback stopped when this returns
            self.bridge = None
        if self.engine is not None:
            self.engine.stop()
            self.engine = None
        if self.tap is not None:
            self.tap.__exit__(None, None, None)
            self.tap = None
        return False
