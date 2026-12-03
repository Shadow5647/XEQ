"""How loud each frequency is right now: band levels from the most recent output samples.

The native helper keeps the last 16384 output samples (mono, what the speakers get:
tapbridge.read_recent). We take the newest 8192 (~0.19 s), apply a Hann window, FFT, and add up
the power in each band. Levels are dBFS, calibrated so a full-scale sine reads 0 dB.

    octave_levels(x, sr)  -> 10 values, one per Basic EQ slider (32 Hz .. 16 kHz)
    third_levels(x, sr)   -> 30 values, 1/3-octave bands 25 Hz .. 20 kHz (Advanced EQ graph)
    visual_levels(x, sr)  -> 24 values, log-spaced 32 Hz .. 16 kHz (the Visualizer)
"""

import numpy as np

from effects import FREQUENCIES

THIRDS = [1000.0 * 2 ** (k / 3) for k in range(-16, 14)]  # 24.8 Hz .. 20.2 kHz
VISUAL_BARS = 24
VISUAL_WIDTH = 9 / VISUAL_BARS  # octaves per bar: 32 Hz .. 16 kHz is 9 octaves
VISUAL = [32.0 * 2 ** (VISUAL_WIDTH * (i + 0.5)) for i in range(VISUAL_BARS)]
FLOOR = -100.0
_windows = {}


def _power_spectrum(x, sr):
    n = len(x)
    if n not in _windows:
        w = np.hanning(n)
        _windows[n] = (w, 2.0 / (n * np.sum(w * w)))
    w, norm = _windows[n]
    p = np.abs(np.fft.rfft(x * w)) ** 2 * norm  # mean-square contribution per bin
    return np.fft.rfftfreq(n, 1.0 / sr), p


def band_levels(x, sr, centers, width_octaves):
    """dBFS (sine-calibrated) of each band [c / 2^(w/2), c * 2^(w/2))."""
    if len(x) < 256:
        return [FLOOR] * len(centers)
    f, p = _power_spectrum(np.asarray(x, dtype=np.float64), sr)
    half = 2 ** (width_octaves / 2)
    out = []
    for c in centers:
        ms = p[(f >= c / half) & (f < c * half)].sum()
        out.append(round(max(FLOOR, 10 * np.log10(ms + 1e-20) + 3.0103), 1))
    return out


def octave_levels(x, sr):
    return band_levels(x, sr, FREQUENCIES, 1.0)


def third_levels(x, sr):
    return band_levels(x, sr, THIRDS, 1 / 3)


def visual_levels(x, sr):
    return band_levels(x, sr, VISUAL, VISUAL_WIDTH)
