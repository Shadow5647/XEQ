"""Measure the Spatial Audio effect: checked by numbers, not by ear.

Run from the project folder:  .venv/bin/python tests/check_spatial.py

Feeds a single click (made on the fly, see make_click) through the effect and measures:
  - mix 0 % and effect OFF  -> output = input (no echo)
  - mix 100 %               -> every preset adds a reverb tail
  - RT60 per preset         -> time for the echo to fade by 60 dB (bigger room = longer)
  - mix sweep               -> more mix = louder echo, quieter direct sound
"""

import os
import sys
import tempfile
import wave

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

from spatial import PRESETS, SpatialAudio, preset_label  # noqa: E402
from offline import render  # noqa: E402

CLICK_AT = 0.1  # seconds, where the click is


def make_click(path, rate=44100, seconds=4.0, level=29490):
    """A 16-bit stereo WAV that is silent except one sample (the click) at CLICK_AT."""
    frames = np.zeros((int(rate * seconds), 2), dtype="<i2")
    frames[int(CLICK_AT * rate)] = level
    with wave.open(path, "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(frames.tobytes())


IMPULSE = os.path.join(tempfile.mkdtemp(), "click.wav")
make_click(IMPULSE)


def db(x):
    return 10 * np.log10(max(x, 1e-20))


def measure(spatial, tail=3.0):
    y, sr = render(IMPULSE, spatial, tail=tail)
    mono = y.mean(axis=1)
    peak_at = int(np.argmax(np.abs(mono)))
    click = int(CLICK_AT * sr)
    direct = mono[click: click + int(0.002 * sr)]          # first 2 ms after the click
    after = mono[click + int(0.005 * sr):]                  # everything from 5 ms on = echo
    return {
        "sr": sr,
        "latency_ms": (peak_at - click) / sr * 1000,
        "direct_db": db(np.sum(direct ** 2)),
        "tail_db": db(np.sum(after ** 2)),
        "rt60": rt60(mono[click:], sr),
    }


def rt60(ir, sr):
    """Schroeder backward integration; fit -5..-25 dB (T20) and extrapolate to 60 dB."""
    energy = np.cumsum((ir ** 2)[::-1])[::-1]
    if energy[0] <= 0:
        return float("nan")
    edc = 10 * np.log10(energy / energy[0] + 1e-20)
    i5, i25 = np.argmax(edc <= -5), np.argmax(edc <= -25)
    if i25 <= i5:
        return float("nan")
    t = np.arange(len(edc)) / sr
    slope = np.polyfit(t[i5:i25], edc[i5:i25], 1)[0]  # dB per second
    return -60.0 / slope if slope < 0 else float("nan")


def main():
    failures = []

    def check(ok, msg):
        print(f"  {'PASS' if ok else 'FAIL'}  {msg}")
        if not ok:
            failures.append(msg)

    print("1) Dry sound (no echo expected)")
    dry = measure(SpatialAudio("cathedral", mix=0))
    off = measure(SpatialAudio("cathedral", mix=100, enabled=False))
    wet = measure(SpatialAudio("cathedral", mix=100))
    print(f"     latency of the chain: {dry['latency_ms']:.2f} ms")
    check(dry["tail_db"] < dry["direct_db"] - 60, f"mix 0 %: echo {dry['tail_db'] - dry['direct_db']:.0f} dB below the click")
    check(off["tail_db"] < off["direct_db"] - 60, f"effect OFF: echo {off['tail_db'] - off['direct_db']:.0f} dB below the click")
    check(wet["tail_db"] > dry["tail_db"] + 60, f"mix 100 %: echo is {wet['tail_db'] - dry['tail_db']:.0f} dB louder than dry")

    print("\n2) Every preset at mix 100 %")
    print(f"     {'preset':16s} {'RT60 (s)':>9s} {'echo (dB)':>10s}")
    results = {}
    for name in PRESETS:
        m = measure(SpatialAudio(name, mix=100), tail=6.0)
        results[name] = m
        print(f"     {preset_label(name):16s} {m['rt60']:9.2f} {m['tail_db']:10.1f}")
    check(all(m["tail_db"] > dry["tail_db"] + 40 for m in results.values()), "every preset adds an echo")
    rts = [round(m["rt60"], 2) for m in results.values()]
    check(len(set(rts)) >= len(rts) - 2, f"presets sound different ({len(set(rts))} distinct RT60 values of {len(rts)})")
    check(results["cathedral"]["rt60"] > results["small-room"]["rt60"] * 2,
          f"cathedral ({results['cathedral']['rt60']:.2f} s) fades much slower than small room ({results['small-room']['rt60']:.2f} s)")

    print("\n3) Dry/Wet Mix sweep (Medium Hall)")
    sweep = [(mix, measure(SpatialAudio("medium-hall", mix=mix))) for mix in (0, 25, 50, 75, 100)]
    for mix, m in sweep:
        print(f"     mix {mix:3d} %   direct {m['direct_db']:6.1f} dB   echo {m['tail_db']:7.1f} dB")
    echoes = [m["tail_db"] for _, m in sweep]
    directs = [m["direct_db"] for _, m in sweep]
    check(all(b > a for a, b in zip(echoes, echoes[1:])), "echo gets louder as mix goes up")
    check(all(b < a for a, b in zip(directs[:-1], directs[1:-1])), "direct sound gets quieter as mix goes up (0 -> 75 %)")

    print(f"\n{'ALL PASSED' if not failures else f'{len(failures)} FAILED'}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
