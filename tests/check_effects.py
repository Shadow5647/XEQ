"""Measure the effect chain offline (no sound): a click goes through EffectChain, we read the
frequency response from its FFT and check each EQ/boost setting does what it claims.

    .venv/bin/python tests/check_effects.py      # must print ALL PASSED
"""
import copy
import os
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
import AVFoundation as AV  # noqa: E402

from controller import DEFAULTS  # noqa: E402
from effects import EffectChain, FREQUENCIES  # noqa: E402
from offline import buffer_to_numpy  # noqa: E402

SR, N = 48000, 32768
FMT = AV.AVAudioFormat.alloc().initStandardFormatWithSampleRate_channels_(SR, 2)


def response(settings, amp=0.25):
    """dB gain at each frequency in FREQUENCIES (+ peak of the output for a click of `amp`)."""
    chain = EffectChain(settings)
    e = AV.AVAudioEngine.alloc().init()
    e.enableManualRenderingMode_format_maximumFrameCount_error_(AV.AVAudioEngineManualRenderingModeOffline, FMT, 4096, None)
    player = AV.AVAudioPlayerNode.alloc().init()
    e.attachNode_(player)
    prev = player
    for node in chain.nodes:
        e.attachNode_(node)
        e.connect_to_format_(prev, node, FMT)
        prev = node
    e.connect_to_format_(prev, e.mainMixerNode(), FMT)
    buf = AV.AVAudioPCMBuffer.alloc().initWithPCMFormat_frameCapacity_(FMT, N)
    buf.setFrameLength_(N)
    for c in range(2):
        x = np.frombuffer(buf.floatChannelData()[c].as_buffer(N), dtype=np.float32)
        x[:] = 0
        x[100] = amp
    e.startAndReturnError_(None)
    chain.reapply()
    player.scheduleBuffer_completionHandler_(buf, None)
    player.play()
    out = AV.AVAudioPCMBuffer.alloc().initWithPCMFormat_frameCapacity_(FMT, 4096)
    chunks = []
    while sum(len(c) for c in chunks) < N:
        e.renderOffline_toBuffer_error_(4096, out, None)
        chunks.append(buffer_to_numpy(out)[:, 0].copy())
    e.stop()
    y = np.concatenate(chunks)[:N]
    spec = np.abs(np.fft.rfft(y)) / amp
    freqs = np.fft.rfftfreq(N, 1 / SR)
    db = {f: 20 * np.log10(spec[np.argmin(abs(freqs - f))] + 1e-12) for f in FREQUENCIES + [1000]}
    return db, float(np.abs(y).max())


def settings(**changes):
    s = copy.deepcopy(DEFAULTS)
    s["spatial"]["enabled"] = False
    for path, value in changes.items():
        node = s
        keys = path.split("__")
        for k in keys[:-1]:
            node = node[k]
        node[keys[-1]] = value
    return s


checks = []


def check(name, ok, detail):
    checks.append(ok)
    print(f"{'PASS' if ok else 'FAIL'}  {name}: {detail}")


flat, _ = response(settings())
check("flat chain is transparent", all(abs(v) < 0.2 for v in flat.values()), {f: round(v, 2) for f, v in flat.items()})

bands = [0.0] * 10
bands[5] = 9.0
db, _ = response(settings(eq__type="advanced", eq__advanced__bands=bands))
check("advanced band 1 kHz +9", 8 < db[1000] < 10 and abs(db[32]) < 1, f"1 kHz {db[1000]:.1f}, 32 Hz {db[32]:.1f}")

db, _ = response(settings(eq__type="advanced", eq__advanced__global=-6.0))
check("advanced global -6", all(abs(v + 6) < 0.3 for v in db.values()), f"{db[1000]:.1f} dB")

bands = [12.0] * 3 + [0.0] * 7
db, _ = response(settings(eq__type="advanced", eq__enabled=False, eq__advanced__bands=bands))
check("EQ switch off = bypass", all(abs(v) < 0.2 for v in db.values()), f"64 Hz {db[64]:.1f}")

xb = [{"type": "peak", "freq": 1000, "gain": 6.0, "q": 1.0, "on": True}]
db, _ = response(settings(eq__type="expert", eq__expert__bands=xb))
check("expert peak 1 kHz +6 (Q 1)", 5.5 < db[1000] < 6.5 and abs(db[64]) < 0.5, f"1 kHz {db[1000]:.1f}, 64 Hz {db[64]:.1f}")

xb = [{"type": "high-pass", "freq": 200, "gain": 0.0, "q": 0.7, "on": True}]
db, _ = response(settings(eq__type="expert", eq__expert__bands=xb))
check("expert high-pass 200 Hz cuts 32 Hz", db[32] < -20 and abs(db[4000]) < 1, f"32 Hz {db[32]:.1f}, 4 kHz {db[4000]:.1f}")

xb = [{"type": "low-shelf", "freq": 150, "gain": 8.0, "q": 0.7, "on": True}]
db, _ = response(settings(eq__type="expert", eq__expert__bands=xb))
check("expert low shelf +8", db[32] > 6.5 and abs(db[8000]) < 1, f"32 Hz {db[32]:.1f}, 8 kHz {db[8000]:.1f}")

db, peak = response(settings(volume__gain=1.5, volume__boost=True), amp=0.05)
check("boost 150% = +10.9 dB on a quiet click", 10 < db[1000] < 12, f"{db[1000]:.1f} dB")

_, peak = response(settings(volume__gain=2.0, volume__boost=True), amp=0.9)
check("boost 200% on a loud click stays below 0 dBFS (limiter)", peak <= 1.0, f"peak {peak:.3f}")

# The maths model (eq_model) must match Apple's EQ, since the UI's EQ curve uses the same maths.
from eq_model import response_db  # noqa: E402
from effects import GRAPHIC_BANDWIDTH, q_to_octaves  # noqa: E402

cases = [
    ("graphic bass +12", settings(eq__type="advanced", eq__advanced__bands=[12.0] * 3 + [0.0] * 7),
     [{"type": "peak", "freq": f, "gain": 12.0 if i < 3 else 0.0, "bw": GRAPHIC_BANDWIDTH} for i, f in enumerate(FREQUENCIES)]),
    ("peak 1 kHz +6 Q 2", settings(eq__type="expert", eq__expert__bands=[{"type": "peak", "freq": 1000, "gain": 6.0, "q": 2.0}]),
     [{"type": "peak", "freq": 1000, "gain": 6.0, "bw": q_to_octaves(2.0)}]),
    ("low shelf 150 +8", settings(eq__type="expert", eq__expert__bands=[{"type": "low-shelf", "freq": 150, "gain": 8.0, "q": 0.7}]),
     [{"type": "low-shelf", "freq": 150, "gain": 8.0}]),
    ("high-pass 200", settings(eq__type="expert", eq__expert__bands=[{"type": "high-pass", "freq": 200, "gain": 0.0, "q": 0.7}]),
     [{"type": "high-pass", "freq": 200}]),
]
for name, s, model_bands in cases:
    measured, _ = response(s)
    model = response_db(model_bands, freqs=list(measured))
    worst = max(abs(m - measured[f]) for f, m in zip(measured, model) if measured[f] > -40)
    check(f"model matches Apple's EQ: {name}", worst < 1.0, f"worst difference {worst:.2f} dB")

# "How loud each Hz" (spectrum.py): a known sine must read its level in the right band.
from spectrum import octave_levels, third_levels  # noqa: E402

t = np.arange(8192) / 44100
sine = 0.5 * np.sin(2 * np.pi * 1000 * t)  # -6.02 dBFS
lv = octave_levels(sine, 44100)
check("spectrum: 1 kHz sine at -6 dBFS reads -6 in the 1k band", abs(lv[5] + 6.02) < 0.5 and max(lv[:4] + lv[7:]) < -40,
      f"1k {lv[5]} dB, others max {max(lv[:4] + lv[7:])} dB")
th = third_levels(sine, 44100)
check("spectrum: 1/3-octave band at 1 kHz reads -6", abs(max(th) + 6.02) < 0.7, f"max {max(th)} dB")
from spectrum import VISUAL, visual_levels  # noqa: E402
vis = visual_levels(sine, 44100)
peak_bar = int(np.argmax(vis))
check("visualizer: 24 bars, the 1 kHz sine peaks in the bar around 1 kHz at -6 dB",
      len(vis) == 24 and 0.85 < VISUAL[peak_bar] / 1000 < 1.15 and abs(vis[peak_bar] + 6.02) < 1.0,
      f"bar {peak_bar} ({VISUAL[peak_bar]:.0f} Hz) = {vis[peak_bar]} dB")
check("spectrum: silence reads the floor", max(octave_levels(np.zeros(8192), 44100)) <= -99, "")

# Just after the start the helper holds fewer samples than asked: it copies them to the front.
import ctypes  # noqa: E402

import tapbridge  # noqa: E402


class FakeLib:
    def tb_read_recent(self, _h, dst, n):
        have = np.arange(1, 1001, dtype=np.float32)  # 1000 samples so far
        ctypes.memmove(dst, have.ctypes.data, have.nbytes)
        return len(have)


tapbridge._lib = FakeLib()
bridge = object.__new__(tapbridge.TapBridge)
bridge._h = 1
x = bridge.read_recent(8192)
check("analyzer: just after the start, the samples there are come last, silence before them",
      len(x) == 8192 and not x[:-1000].any() and list(x[-1000:]) == list(range(1, 1001)),
      f"{len(x)} samples, the last one = {x[-1]:.0f} (should be 1000)")

print("ALL PASSED" if all(checks) else f"{checks.count(False)} FAILED")
sys.exit(0 if all(checks) else 1)
