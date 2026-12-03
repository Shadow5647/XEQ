"""A maths model of AVAudioUnitEQ's filters (the RBJ "Audio EQ Cookbook" biquads), so we can know
the EQ's frequency response without rendering audio. Used for:
    - tests/check_effects.py compares this model with Apple's measured response
ui/components.js has the same formulas for drawing the Advanced EQ curve.
(Lives in tests/: only the tests use it now.)

A band: {"type": "peak"|"low-shelf"|"high-shelf"|"low-pass"|"high-pass"|"band-pass"|"notch",
         "freq": Hz, "gain": dB, "bw": octaves (peak/band-pass/notch), "on": bool}
"""

import math

import numpy as np

SR = 48000.0
GRID = np.geomspace(20, 20000, 240)


def _coeffs(band, sr=SR):
    t, f0, g = band["type"], band["freq"], band.get("gain", 0.0)
    A = 10 ** (g / 40)
    w0 = 2 * math.pi * min(f0, sr * 0.49) / sr
    cw, sw = math.cos(w0), math.sin(w0)
    bw = band.get("bw", 1.0)
    alpha_bw = sw * math.sinh(math.log(2) / 2 * bw * w0 / sw)
    alpha_q = sw / (2 * 0.7071)  # shelves and plain low/high-pass: Q = 1/sqrt(2)
    if t == "peak":
        b = [1 + alpha_bw * A, -2 * cw, 1 - alpha_bw * A]
        a = [1 + alpha_bw / A, -2 * cw, 1 - alpha_bw / A]
    elif t in ("low-shelf", "high-shelf"):
        s = 1 if t == "low-shelf" else -1
        sq = 2 * math.sqrt(A) * alpha_q
        b = [A * ((A + 1) - s * (A - 1) * cw + sq), s * 2 * A * ((A - 1) - s * (A + 1) * cw),
             A * ((A + 1) - s * (A - 1) * cw - sq)]
        a = [(A + 1) + s * (A - 1) * cw + sq, -s * 2 * ((A - 1) + s * (A + 1) * cw),
             (A + 1) + s * (A - 1) * cw - sq]
    elif t == "low-pass":
        b = [(1 - cw) / 2, 1 - cw, (1 - cw) / 2]
        a = [1 + alpha_q, -2 * cw, 1 - alpha_q]
    elif t == "high-pass":
        b = [(1 + cw) / 2, -(1 + cw), (1 + cw) / 2]
        a = [1 + alpha_q, -2 * cw, 1 - alpha_q]
    elif t == "band-pass":
        b = [alpha_bw, 0.0, -alpha_bw]
        a = [1 + alpha_bw, -2 * cw, 1 - alpha_bw]
    elif t == "notch":
        b = [1.0, -2 * cw, 1.0]
        a = [1 + alpha_bw, -2 * cw, 1 - alpha_bw]
    else:
        return None
    return b, a


def response_db(bands, freqs=GRID, sr=SR, global_db=0.0):
    """Total gain in dB at `freqs` for a list of bands (bypassed bands skipped)."""
    z = np.exp(-1j * 2 * np.pi * np.asarray(freqs) / sr)
    h = np.ones(len(freqs), dtype=complex)
    for band in bands:
        if not band.get("on", True):
            continue
        c = _coeffs(band, sr)
        if c is None:
            continue
        b, a = c
        h *= (b[0] + b[1] * z + b[2] * z * z) / (a[0] + a[1] * z + a[2] * z * z)
    return 20 * np.log10(np.abs(h) + 1e-12) + global_db
