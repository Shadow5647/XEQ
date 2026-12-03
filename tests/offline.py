"""Test helpers: run audio through effects OFFLINE (no speakers, nothing audible).

    render(path, spatial)   -> (samples[frames, 2], sample_rate) of a file through SpatialAudio
    buffer_to_numpy(buf)    -> AVAudioPCMBuffer as a numpy array [frames, channels]

Chain: file -> player -> converter (any format -> stereo) -> Spatial Audio -> main mixer.
"""

import os

import AVFoundation as AV
import numpy as np
from Foundation import NSURL

MAX_FRAMES = 4096


def fail(what, err):
    msg = err.localizedDescription() if err is not None else "unknown error"
    raise SystemExit(f"error: {what}: {msg}")


def buffer_to_numpy(buf):
    frames = buf.frameLength()
    channels = buf.floatChannelData()
    count = buf.format().channelCount()
    return np.stack([np.frombuffer(channels[c].as_buffer(frames), dtype=np.float32).copy()
                     for c in range(count)], axis=1)


def render(in_path, spatial, tail=3.0):
    """Process the file offline. Returns (samples[frames, 2], sample_rate)."""
    in_file, err = AV.AVAudioFile.alloc().initForReading_error_(NSURL.fileURLWithPath_(os.path.abspath(in_path)), None)
    if in_file is None:
        fail(f"cannot open {in_path}", err)
    sample_rate = max(44100.0, in_file.processingFormat().sampleRate())
    fmt = AV.AVAudioFormat.alloc().initStandardFormatWithSampleRate_channels_(sample_rate, 2)

    engine = AV.AVAudioEngine.alloc().init()
    player = AV.AVAudioPlayerNode.alloc().init()
    converter = AV.AVAudioMixerNode.alloc().init()  # mono/any rate -> stereo `fmt`
    for node in (player, converter, spatial.node):
        engine.attachNode_(node)
    engine.connect_to_format_(player, converter, in_file.processingFormat())
    engine.connect_to_format_(converter, spatial.node, fmt)
    engine.connect_to_format_(spatial.node, engine.mainMixerNode(), fmt)

    ok, err = engine.enableManualRenderingMode_format_maximumFrameCount_error_(
        AV.AVAudioEngineManualRenderingModeOffline, fmt, MAX_FRAMES, None)
    if not ok:
        fail("offline rendering mode", err)
    ok, err = engine.startAndReturnError_(None)
    if not ok:
        fail("starting engine", err)
    spatial.reapply()  # engine start resets the reverb preset
    player.scheduleFile_atTime_completionHandler_(in_file, None, None)
    player.play()

    seconds = in_file.length() / in_file.processingFormat().sampleRate()
    total = int((seconds + tail) * sample_rate)
    buf = AV.AVAudioPCMBuffer.alloc().initWithPCMFormat_frameCapacity_(
        engine.manualRenderingFormat(), engine.manualRenderingMaximumFrameCount())
    chunks = []
    while engine.manualRenderingSampleTime() < total:
        frames = min(buf.frameCapacity(), total - engine.manualRenderingSampleTime())
        status, err = engine.renderOffline_toBuffer_error_(frames, buf, None)
        if status != AV.AVAudioEngineManualRenderingStatusSuccess:
            fail(f"rendering (status {status})", err)
        chunks.append(buffer_to_numpy(buf))
    player.stop()
    engine.stop()
    return np.concatenate(chunks), sample_rate
