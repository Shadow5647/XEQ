"""Draw XEQ's app icon (our own design, flat like the app) and build assets/XEQ.icns.

    .venv/bin/python scripts/make_icon.py
"""
import os
import shutil
import subprocess

import AppKit

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
ASSETS = os.path.join(ROOT, "assets")


def color(hex_):
    r, g, b = (int(hex_[i:i + 2], 16) / 255 for i in (1, 3, 5))
    return AppKit.NSColor.colorWithSRGBRed_green_blue_alpha_(r, g, b, 1.0)


def rrect(x, y, w, h, r, fill):
    color(fill).set()
    AppKit.NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(((x, y), (w, h)), r, r).fill()


def draw_master(path, size=1024):
    rep = AppKit.NSBitmapImageRep.alloc().initWithBitmapDataPlanes_pixelsWide_pixelsHigh_bitsPerSample_samplesPerPixel_hasAlpha_isPlanar_colorSpaceName_bytesPerRow_bitsPerPixel_(
        None, size, size, 8, 4, True, False, AppKit.NSDeviceRGBColorSpace, 0, 0)
    AppKit.NSGraphicsContext.saveGraphicsState()
    AppKit.NSGraphicsContext.setCurrentContext_(AppKit.NSGraphicsContext.graphicsContextWithBitmapImageRep_(rep))
    # macOS icon grid: 824 px rounded square centred in 1024
    rrect(100, 100, 824, 824, 186, "#2c2d31")          # thin edge
    rrect(106, 106, 812, 812, 181, "#1c1d20")          # face (= the app's background family)
    bottom, top = 270, 754
    for cx, cap in ((287, 560), (437, 400), (587, 640), (737, 470)):
        rrect(cx - 20, bottom, 40, top - bottom, 20, "#34363b")         # fader slot
        rrect(cx - 20, bottom, 40, cap - bottom, 20, "#4dad82")         # loudness (theme green)
        rrect(cx - 78, cap - 34, 156, 68, 16, "#e6e7e9")                # DJ-style cap
        rrect(cx - 56, cap - 6, 112, 12, 6, "#1c1d20")                  # cap centre line
    AppKit.NSGraphicsContext.restoreGraphicsState()
    png = rep.representationUsingType_properties_(AppKit.NSBitmapImageFileTypePNG, None)
    png.writeToFile_atomically_(path, True)


def main():
    os.makedirs(ASSETS, exist_ok=True)
    master = os.path.join(ASSETS, "icon-1024.png")
    draw_master(master)
    iconset = os.path.join(ASSETS, "XEQ.iconset")
    shutil.rmtree(iconset, ignore_errors=True)
    os.makedirs(iconset)
    for pts in (16, 32, 128, 256, 512):
        for scale in (1, 2):
            px = pts * scale
            name = f"icon_{pts}x{pts}{'@2x' if scale == 2 else ''}.png"
            subprocess.run(["sips", "-z", str(px), str(px), master, "--out", os.path.join(iconset, name)],
                           check=True, capture_output=True)
    subprocess.run(["iconutil", "-c", "icns", iconset, "-o", os.path.join(ASSETS, "XEQ.icns")], check=True)
    shutil.rmtree(iconset)
    print("wrote assets/XEQ.icns and assets/icon-1024.png")


if __name__ == "__main__":
    main()
