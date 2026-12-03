"""Spatial Audio: Apple's built-in reverb, AVAudioUnitReverb, with two controls:

    Environment  -> a room preset (AVAudioUnitReverbPreset number)
    Dry/Wet Mix  -> 0..100 %   (0 = original sound only, 100 = room sound only)

This module only wraps the effect node. Whoever owns the AVAudioEngine attaches
`SpatialAudio.node` and connects it into the signal chain.

IMPORTANT (measured, tests/check_spatial.py): AVAudioEngine resets the
reverb's factory preset when the engine starts. A preset loaded before start() is
silently lost and every preset then sounds the same. So the engine owner must call
`reapply()` after every engine start/restart. Changing presets while running is fine.
"""

import AVFoundation as AV

# Apple's factory presets (AVAudioUnitReverbPreset values), without 1 (Medium Room).
PRESETS = {
    "small-room": 0,
    "large-room": 2,
    "medium-hall": 3,
    "large-hall": 4,
    "plate": 5,
    "medium-chamber": 6,
    "large-chamber": 7,
    "cathedral": 8,
    "large-room-v2": 9,
    "medium-hall-v2": 10,
    "medium-hall-v3": 11,
    "large-hall-v2": 12,
}

# Echo length (RT60, seconds) measured for each preset (a click, mix 100 %; tests/check_spatial.py).
DECAY_SECONDS = {
    "small-room": 0.33, "plate": 0.32, "large-room-v2": 0.78, "medium-hall-v2": 1.14,
    "medium-hall-v3": 1.55, "large-room": 1.91, "medium-chamber": 2.01, "large-chamber": 2.16,
    "large-hall": 2.54, "large-hall-v2": 2.63, "medium-hall": 2.79, "cathedral": 7.52,
}

# Defaults.
DEFAULT_PRESET = "medium-hall"
DEFAULT_MIX = 50.0


def preset_label(name):
    """Human label: 'medium-hall-v2' -> 'Medium Hall v2'."""
    words = name.split("-")
    return " ".join(w if w.startswith("v") and w[1:].isdigit() else w.capitalize() for w in words)


class SpatialAudio:
    """One AVAudioUnitReverb with an Environment preset and a Dry/Wet mix."""

    def __init__(self, preset=DEFAULT_PRESET, mix=DEFAULT_MIX, enabled=True):
        self.node = AV.AVAudioUnitReverb.alloc().init()
        self._preset = None
        self.preset = preset
        self.mix = mix
        self.enabled = enabled

    @property
    def preset(self):
        return self._preset

    @preset.setter
    def preset(self, name):
        if name not in PRESETS:
            raise ValueError(f"unknown preset {name!r}; choose one of: {', '.join(PRESETS)}")
        # Loading a factory preset keeps the current wetDryMix (tested).
        self.node.loadFactoryPreset_(PRESETS[name])
        self._preset = name

    @property
    def mix(self):
        return float(self.node.wetDryMix())

    @mix.setter
    def mix(self, value):
        self.node.setWetDryMix_(max(0.0, min(100.0, float(value))))

    @property
    def enabled(self):
        return not self.node.bypass()

    @enabled.setter
    def enabled(self, on):
        # Bypass = effect switched off, sound passes through untouched.
        self.node.setBypass_(not on)

    def reapply(self):
        """Push preset + mix + on/off into the node again. Call after every engine start."""
        mix, enabled = self.mix, self.enabled
        self.node.loadFactoryPreset_(PRESETS[self._preset])
        self.mix = mix
        self.enabled = enabled

    def __repr__(self):
        state = "on" if self.enabled else "off"
        return f"SpatialAudio({preset_label(self.preset)}, mix={self.mix:.0f}%, {state})"
