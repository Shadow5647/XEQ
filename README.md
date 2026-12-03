# XEQ

A system-wide equalizer for macOS that lives in the menu bar. Every app's sound goes through it:

- **Volume / Balance / Boost** (up to 200 %, with a limiter), live visualizer, **Stereo Width**
- **Volume Mixer**: a volume and mute per app
- **Equalizer**: 10-band "Basic" with 22 presets, parametric "Advanced" with a response graph; your own presets
- **Spatial Audio**: room reverb, 12 rooms
- Output picker, **open at login**, **keyboard shortcuts**, **EQ per output device** (headphones and speakers keep their own EQ)

Version 0.1. Written in Python on Apple's public APIs (Core Audio process taps, AVAudioEngine).

## Requirements

- A Mac with **Apple silicon** (M1 or newer). Intel Macs are not supported
- **macOS 14.2 or newer** (the system-audio capture API appeared in 14.2)
- **Python 3.11**. Tested with the python.org installer (`/Library/Frameworks/Python.framework/Versions/3.11`)
- **Xcode Command Line Tools** (`xcode-select --install`), for the small native part
- Quit **eqMac** (or any other app that takes over the sound output) before turning XEQ on

## Install

```sh
git clone https://github.com/Shadow5647/XEQ.git ~/XEQ
cd ~/XEQ
/Library/Frameworks/Python.framework/Versions/3.11/bin/python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
scripts/build_app.sh            # builds XEQ.app and copies it to /Applications (about 1 minute)
open /Applications/XEQ.app
```

The repository is private: you need an invitation from its owner to clone it.

`build_app.sh` builds in `~/Library/Caches/XEQ-build`, signs the app ad hoc (no Apple developer account
needed), quits a running XEQ, and replaces `/Applications/XEQ.app`. An app built on your own Mac opens
without the "unidentified developer" warning.

## First start

1. XEQ shows an icon in the menu bar (four little faders). Click it to show or hide the window
2. Turn XEQ on with the switch at the top of the window
3. macOS asks to allow **Screen & System Audio Recording** for XEQ: allow it. XEQ needs it to route the
   apps' sound through its effects. Nothing is recorded or saved. If you said no: System Settings →
   Privacy & Security → Screen & System Audio Recording → turn XEQ on
4. Problems show as a red **ERROR** in the box at the bottom right: point at it to read the reason

When XEQ is off or quits, the apps play normally again.

## Using it

- **Window**: `×` (or Esc, ⌘W) hides it, XEQ keeps working. Quit from the menu-bar icon's right-click menu (or ⌘Q)
- **Settings**: the coloured dot at the top right: theme colour, Open at login, Keyboard shortcuts, EQ per output device
- **Value boxes**: click one to reset it (volume 100 %, balance centre…)

| Shortcut (works in every app) | Action |
|---|---|
| ⌃⌥⌘X | show / hide XEQ |
| ⌃⌥⌘P | XEQ on / off |
| ⌃⌥⌘E | Equalizer on / off |
| ⌃⌥⌘] / ⌃⌥⌘[ | next / previous EQ preset |
| ⌃⌥⌘S | Spatial Audio on / off |

## Update

```sh
cd ~/XEQ && git pull && .venv/bin/python -m pip install -r requirements.txt && scripts/build_app.sh
```

Each build gets a new ad-hoc signature, so macOS asks for the recording permission again.

## Uninstall

1. Right-click the menu-bar icon → Quit XEQ (if "Open at login" is on, untick it first)
2. Delete `/Applications/XEQ.app` and `~/Library/Application Support/XEQ`
3. Optional: remove XEQ from System Settings → Privacy & Security → Screen & System Audio Recording

## Notes for scripted or assisted installs

Follow **Install** above, with these rules:

- **Check first**: `uname -m` must print `arm64`, `sw_vers -productVersion` must be 14.2 or newer. If not,
  stop and tell the user XEQ can't run on this Mac
- **Python 3.11**: if `/Library/Frameworks/Python.framework/Versions/3.11/bin/python3` is missing, ask the
  user to install Python 3.11 from python.org (it needs their password), or ask before using another
  Python 3.11 (Homebrew's `python@3.11` should work but is untested). Don't use `sudo` yourself
- **Command Line Tools**: if `clang` is missing, ask the user to run `xcode-select --install`
- **Before `scripts/build_app.sh`**, tell the user it installs into `/Applications` and quits a running XEQ
- **Check the code before building** (no sound is played; each must print `ALL PASSED`):
  `.venv/bin/python tests/check_effects.py`, `tests/check_spatial.py`, `tests/check_controller.py`
- If the build fails, read `~/Library/Caches/XEQ-build/build.log`
- **Never play sound through the speakers, restart `coreaudiod`, or change the Mac's volume** to test
  XEQ: let the user turn it on and listen. The macOS permission prompt must be answered by the user
- Settings file: `~/Library/Application Support/XEQ/settings.json`

## Development

```
src/        the app (Python): app.py window + JS API, menubar.py, controller.py state and audio lifecycle,
            capture.py process taps, live.py audio engine, effects.py / spatial.py effects, mixer.py,
            hotkeys.py shortcuts, login.py open at login
native/     tapbridge.m: the real-time audio callback (Python can't run on the audio thread)
ui/         the window's web UI (plain HTML/CSS/JS); mock.js = fake API for running it in a browser
tests/      offline checks, no sound played
scripts/    build_native.sh, build_app.sh, make_icon.py, ui_snapshot.py
```

```sh
scripts/build_native.sh                          # once, and after editing native/
.venv/bin/python src/app.py --start-off          # run from source (--no-audio = UI only, --debug = Web Inspector)
.venv/bin/python tests/check_effects.py          # each test must print ALL PASSED
.venv/bin/python tests/check_spatial.py
.venv/bin/python tests/check_controller.py
.venv/bin/python scripts/ui_snapshot.py out/ui.png "eq=expert"   # render the UI offscreen with mock data
```

Rules: test the audio path without sound (apps unmuted, XEQ's output at -80 dB, compare levels); tests
must never call `set_device_volume` (it changes the Mac's real volume); don't restart `coreaudiod`.
Quitting must go through one `Controller.shutdown()` on the main thread (every quit path is listed in
`src/app.py`), and the main thread must never wait for the controller's lock.

## Credits

Some parts come from [eqMac](https://github.com/bitgapp/eqMac) by Bitgapp (Apache License 2.0): UI
icons and the 22 EQ presets. Details in `ui/NOTICE`, licence in `ui/LICENSE-eqMac.txt`. XEQ is not
affiliated with or endorsed by eqMac. XEQ's own code has no open-source licence yet.
