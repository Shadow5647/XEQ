"""Render the UI to a PNG offscreen, with WebKit (the engine the app window uses) and the mock API.
No window appears and no sound is touched. Used to check the design without a screen.

    .venv/bin/python scripts/ui_snapshot.py out/ui.png
    .venv/bin/python scripts/ui_snapshot.py out/ui-menu.png "menu=1&preset=plate&mix=70"

The second argument is mock options (see ui/mock.js). JS errors are printed and make it exit 1.
"""

import json
import os
import sys

import AppKit
import Foundation
import WebKit
from PyObjCTools import AppHelper

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
UI = os.path.join(ROOT, "ui", "index.html")
WIDTH = 400

CATCH_ERRORS = """
window.__errors = [];
window.addEventListener('error', e => window.__errors.push(String(e.message) + ' @' + e.lineno));
window.addEventListener('unhandledrejection', e => window.__errors.push('promise: ' + String(e.reason)));
const _ce = console.error; console.error = (...a) => { window.__errors.push(a.join(' ')); _ce(...a); };
// Offscreen WebKit does not run CSS transitions/animations, so show their end state.
document.addEventListener('DOMContentLoaded', () => {
  const s = document.createElement('style');
  s.textContent = '*, *::before, *::after { transition: none !important; animation: none !important; }';
  document.head.append(s);
});
"""

MEASURE = """
(() => {
  const els = [document.getElementById('app'), ...document.querySelectorAll('.select-box:not([hidden]), .dropdown-section:not([hidden])')];
  const h = Math.max(...els.map(e => e.getBoundingClientRect().bottom));
  return JSON.stringify({h: Math.ceil(h), errors: window.__errors});
})()
"""


def main():
    out = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, "out", "ui.png"))
    opts = sys.argv[2] if len(sys.argv) > 2 else ""
    result = {"code": 1}

    app = AppKit.NSApplication.sharedApplication()
    app.setActivationPolicy_(AppKit.NSApplicationActivationPolicyProhibited)

    config = WebKit.WKWebViewConfiguration.alloc().init()
    script = WebKit.WKUserScript.alloc().initWithSource_injectionTime_forMainFrameOnly_(
        CATCH_ERRORS, WebKit.WKUserScriptInjectionTimeAtDocumentStart, True)
    config.userContentController().addUserScript_(script)
    frame = Foundation.NSMakeRect(0, 0, WIDTH, 900)
    webview = WebKit.WKWebView.alloc().initWithFrame_configuration_(frame, config)
    window = AppKit.NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(
        frame, AppKit.NSWindowStyleMaskBorderless, AppKit.NSBackingStoreBuffered, False)
    window.setContentView_(webview)

    def fail(msg):
        print(f"error: {msg}", file=sys.stderr)
        AppHelper.stopEventLoop()

    def saved(image, error):
        if image is None:
            return fail(f"snapshot failed: {error}")
        rep = AppKit.NSBitmapImageRep.imageRepWithData_(image.TIFFRepresentation())
        png = rep.representationUsingType_properties_(AppKit.NSBitmapImageFileTypePNG, None)
        os.makedirs(os.path.dirname(out), exist_ok=True)
        png.writeToFile_atomically_(out, True)
        print(f"saved {out} ({int(rep.pixelsWide())}x{int(rep.pixelsHigh())} px)")
        if result["code"] != 2:
            result["code"] = 0
        AppHelper.stopEventLoop()

    def measured(value, error):
        if error is not None:
            return fail(f"measure: {error}")
        info = json.loads(value)
        for e in info["errors"]:
            print(f"JS error: {e}", file=sys.stderr)
            result["code"] = 2
        webview.setFrameSize_(Foundation.NSMakeSize(WIDTH, info["h"]))
        AppHelper.callLater(0.4, lambda: webview.takeSnapshotWithConfiguration_completionHandler_(None, saved))

    class Nav(AppKit.NSObject):
        def webView_didFinishNavigation_(self, wv, nav):
            AppHelper.callLater(1.0, lambda: wv.evaluateJavaScript_completionHandler_(MEASURE, measured))

        def webView_didFailNavigation_withError_(self, wv, nav, err):
            fail(f"navigation: {err}")

    nav = Nav.alloc().init()
    webview.setNavigationDelegate_(nav)
    url = Foundation.NSURL.URLWithString_(Foundation.NSURL.fileURLWithPath_(UI).absoluteString() + "#mock&" + opts)
    webview.loadFileURL_allowingReadAccessToURL_(url, Foundation.NSURL.fileURLWithPath_(os.path.dirname(UI)))
    AppHelper.callLater(15, lambda: fail("timeout"))
    AppHelper.runConsoleEventLoop(installInterrupt=True)
    return result["code"]


if __name__ == "__main__":
    sys.exit(main())
