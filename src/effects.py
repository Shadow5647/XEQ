"""The effect chain, in order:  EQ (Advanced | Expert) -> Spatial Audio -> Boost -> Limiter.
(Stereo Width happens before all of this, in the native helper.)

Each class only wraps AVAudio nodes and turns settings (plain dicts, see controller.DEFAULTS) into
node parameters. LiveAudio attaches/connects `EffectChain.nodes`; Balance and the Volume Mixer
gains live in the native helper (tapbridge), not here.

Equalizers: "Basic" (internal "advanced") = AVAudioUnitEQ with 10 parametric bands at 32 Hz ..
16 kHz, bandwidth 0.5 octave, + global gain, like eqMac's open-source app (Apache-2.0).
"Advanced" (internal "expert") = up to 16 freely placed bands.
"""

import math

import AVFoundation as AV

from spatial import SpatialAudio

FREQUENCIES = [32, 64, 125, 250, 500, 1000, 2000, 4000, 8000, 16000]
GRAPHIC_BANDWIDTH = 0.5  # octaves, as eqMac
GAIN_RANGE = 24.0
EXPERT_MAX_BANDS = 16
FILTERS = {
    "peak": AV.AVAudioUnitEQFilterTypeParametric,
    "low-shelf": AV.AVAudioUnitEQFilterTypeLowShelf,
    "high-shelf": AV.AVAudioUnitEQFilterTypeHighShelf,
    "low-pass": AV.AVAudioUnitEQFilterTypeLowPass,
    "high-pass": AV.AVAudioUnitEQFilterTypeHighPass,
    "band-pass": AV.AVAudioUnitEQFilterTypeBandPass,
    "notch": AV.AVAudioUnitEQFilterTypeBandStop,
}
BOOST_MAX = 6.0  # eqMac: volume knob 1..2 maps to 1x..6x gain (+15.6 dB)
PEAK_LIMITER = (0x61756678, 0x6C6D7472, 0x6170706C, 0, 0)  # 'aufx' 'lmtr' 'appl' (Apple AUPeakLimiter)


def q_to_octaves(q):
    """Bandwidth in octaves for a filter Q (what AVAudioUnitEQ wants)."""
    q = max(0.1, min(30.0, float(q)))
    return (2 / math.log(2)) * math.asinh(1 / (2 * q))


def clamp_gain(g):
    return max(-GAIN_RANGE, min(GAIN_RANGE, float(g)))


def boost_db(gain):
    """Volume knob value above 1.0 (0..2 scale) -> extra gain in dB."""
    if gain <= 1.0:
        return 0.0
    factor = 1.0 + (min(gain, 2.0) - 1.0) * (BOOST_MAX - 1.0)
    return 20 * math.log10(factor)


def _graphic_eq():
    eq = AV.AVAudioUnitEQ.alloc().initWithNumberOfBands_(len(FREQUENCIES))
    for band, f in zip(eq.bands(), FREQUENCIES):
        band.setFilterType_(AV.AVAudioUnitEQFilterTypeParametric)
        band.setFrequency_(f)
        band.setBandwidth_(GRAPHIC_BANDWIDTH)
        band.setGain_(0.0)
        band.setBypass_(False)
    return eq


class Equalizers:
    """Advanced and Expert in a row; only the selected one is active (the other is bypassed)."""

    def __init__(self):
        self.advanced = _graphic_eq()
        self.expert = AV.AVAudioUnitEQ.alloc().initWithNumberOfBands_(EXPERT_MAX_BANDS)
        for band in self.expert.bands():
            band.setBypass_(True)

    @property
    def nodes(self):
        return [self.advanced, self.expert]

    def apply(self, eq):
        for name in ("advanced", "expert"):
            getattr(self, name).setBypass_(not (eq["enabled"] and eq["type"] == name))
        self._apply_advanced(eq["advanced"])
        self._apply_expert(eq["expert"])

    def _apply_advanced(self, a):
        for band, g in zip(self.advanced.bands(), a["bands"]):
            band.setGain_(clamp_gain(g))
        self.advanced.setGlobalGain_(clamp_gain(a["global"]))

    def _apply_expert(self, x):
        bands = x["bands"][:EXPERT_MAX_BANDS]
        for i, node_band in enumerate(self.expert.bands()):
            if i >= len(bands):
                node_band.setBypass_(True)
                continue
            b = bands[i]
            node_band.setFilterType_(FILTERS.get(b["type"], FILTERS["peak"]))
            node_band.setFrequency_(max(20.0, min(20000.0, float(b["freq"]))))
            node_band.setGain_(clamp_gain(b["gain"]))
            node_band.setBandwidth_(q_to_octaves(b.get("q", 1.0)))
            node_band.setBypass_(not b.get("on", True))
        self.expert.setGlobalGain_(clamp_gain(x.get("global", 0.0)))


class Booster:
    """Volume above 100 %: extra gain, with Apple's peak limiter so it never clips."""

    def __init__(self):
        self.gain = AV.AVAudioUnitEQ.alloc().initWithNumberOfBands_(0)
        self.limiter = AV.AVAudioUnitEffect.alloc().initWithAudioComponentDescription_(PEAK_LIMITER)

    @property
    def nodes(self):
        return [self.gain, self.limiter]

    def apply(self, db):
        self.gain.setGlobalGain_(db)
        self.gain.setBypass_(db <= 0)
        self.limiter.setBypass_(db <= 0)


class EffectChain:
    """What LiveAudio runs: `nodes` in order, `reapply()` after every engine start."""

    def __init__(self, settings):
        self.eq = Equalizers()
        sp = settings["spatial"]
        self.spatial = SpatialAudio(sp["preset"], sp["mix"], sp["enabled"])
        self.booster = Booster()
        self.settings = settings
        self.apply(settings)

    @property
    def nodes(self):
        return [*self.eq.nodes, self.spatial.node, *self.booster.nodes]

    def apply(self, settings):
        self.settings = settings
        self.eq.apply(settings["eq"])
        sp = settings["spatial"]
        if self.spatial.preset != sp["preset"]:
            self.spatial.preset = sp["preset"]
        self.spatial.mix = sp["mix"]
        self.spatial.enabled = sp["enabled"]
        v = settings["volume"]
        self.booster.apply(boost_db(v["gain"]) if v["boost"] else 0.0)

    def reapply(self):
        """Engine start resets some AU state (the reverb preset for sure): set everything again."""
        self.spatial.reapply()
        self.apply(self.settings)
