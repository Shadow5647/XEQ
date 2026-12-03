"""py2app recipe for XEQ.app. Run scripts/build_app.sh (it builds the native helper and icon first)."""
import glob
import os
import sys

from setuptools import setup

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "src"))
from controller import APP_NAME, APP_VERSION  # noqa: E402

OPTIONS = {
    "iconfile": "assets/XEQ.icns",
    "arch": "arm64",
    # packages with data files or compiled parts are copied as folders (not zipped)
    "packages": ["webview", "numpy", "bottle", "proxy_tools",
                 # PyObjC as folders too: pywebview loads objc/_objc's file with ctypes, which a zip breaks
                 "objc", "Foundation", "AppKit", "CoreFoundation", "WebKit", "AVFoundation",
                 "CoreAudio", "Quartz", "Security", "ServiceManagement"],
    "includes": ["capture", "controller", "coreaudio_util", "effects", "eq_presets", "hotkeys", "live",
                 "login", "menubar", "mixer", "paths", "permission", "spatial", "spectrum", "tapbridge"],
    "excludes": ["tkinter", "unittest", "pydoc", "test"],
    "plist": {
        "CFBundleName": APP_NAME,
        "CFBundleDisplayName": APP_NAME,
        "CFBundleIdentifier": "app.xeq.XEQ",
        "CFBundleShortVersionString": APP_VERSION,
        "CFBundleVersion": APP_VERSION,
        "LSUIElement": True,                 # menu-bar app: no Dock icon
        "LSMinimumSystemVersion": "14.2",    # process taps
        "NSAudioCaptureUsageDescription": (
            "XEQ runs the sound of your apps through its equalizer, volume mixer and spatial audio. "
            "Nothing is recorded or saved."),
        "NSHumanReadableCopyright": "XEQ 0.1. UI icons and EQ presets from eqMac (Apache-2.0).",
    },
}

setup(
    name=APP_NAME,
    app=["src/app.py"],
    data_files=[("ui", sorted(glob.glob("ui/*"))), ("native", ["native/build/libtapbridge.dylib"])],
    options={"py2app": OPTIONS},
)
