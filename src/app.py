"""XEQ: the app window (pywebview + the web UI in ui/), driving src/controller.py.

    .venv/bin/python src/app.py              # normal: captures system audio while ON
    .venv/bin/python src/app.py --no-audio   # UI only, never touches the sound (development)
    .venv/bin/python src/app.py --start-off  # open with the switch OFF: sound unchanged until you turn it on
    .venv/bin/python src/app.py --debug      # + Web Inspector (right click > Inspect)

Quit eqMac first. XEQ lives in the menu bar: the window's x button only hides the window (the sound
keeps going through XEQ); Quit from the menu-bar icon's right-click menu stops the capture, and the
apps play normally again. scripts/build_app.sh turns this into dist/XEQ.app.

Keys in the window: Esc and Cmd+W hide it (like x), Cmd+Q quits. Global shortcuts: src/hotkeys.py.
Every way of quitting ends in ONE controller.shutdown() on the main thread, then os._exit:
    menu-bar Quit, Ctrl+C, SIGTERM -> window closes -> webview.start() returns -> main()
    Cmd+Q in the window            -> pywebview stops the run loop -> webview.start() returns -> main()
    macOS quits us (log out, app menu's Quit) -> NSApplicationWillTerminateNotification -> Quitter
"""

import argparse
import os
import pathlib
import signal
import sys
import threading
import time

import AppKit
import webview
from PyObjCTools import AppHelper

import hotkeys
import login
import menubar
from controller import APP_NAME, Controller
from paths import UI_INDEX
from permission import open_privacy_settings

# A file:// URL makes pywebview load the page directly (a plain path would start a local HTTP server).
UI_URL = pathlib.Path(UI_INDEX).resolve().as_uri()
WIDTH = 400
BACKGROUND = "#17181a"  # = --bg in ui/style.css


class Api:
    """Everything here is callable from JavaScript as window.pywebview.api.<name>(...).
    Names starting with "_" are not exposed by pywebview."""

    def __init__(self, controller):
        self._c = controller
        self._window = None
        self._menubar = None

    def get_state(self):
        return self._c.state()

    def get_levels(self, spectrum=False):
        return self._c.levels(spectrum=bool(spectrum))

    def set_power(self, on):
        return self._c.set_power(on)

    def set_theme(self, accent):
        return self._c.set_theme(accent)

    def set_open(self, section, is_open):
        self._c.set_open(section, is_open)

    def set_volume(self, changes):
        return self._c.set_volume(changes)

    def set_eq(self, changes):
        return self._c.set_eq(changes)

    def set_eq_values(self, kind, values):
        return self._c.set_eq_values(kind, values)

    def select_eq_preset(self, kind, preset_id):
        return self._c.select_eq_preset(kind, preset_id)

    def save_eq_preset(self, kind, name):
        return self._c.save_eq_preset(kind, name)

    def delete_eq_preset(self, kind, preset_id):
        return self._c.delete_eq_preset(kind, preset_id)

    def set_spatial(self, changes):
        allowed = {k: changes[k] for k in ("enabled", "preset", "mix", "open") if k in changes}
        return self._c.set_spatial(allowed)

    def get_mixer(self):
        return self._c.get_mixer()

    def set_app_volume(self, app_id, changes):
        return self._c.set_app_volume(app_id, changes)

    def set_output(self, uid):
        return self._c.set_output(uid)

    # ---------- settings menu (the colour button): login, shortcuts, EQ per output device ----------

    def get_settings(self):
        """Asked when the menu opens: macOS keeps the login item, so it can change behind our back."""
        keys = (self._menubar.shortcut_view() if self._menubar is not None else
                [{"keys": k, "text": t, "ok": True} for k, t in hotkeys.describe()])
        try:
            login_state = login.status()
        except Exception as e:  # never break the menu over this
            login_state = {"available": False, "enabled": False, "approval": False, "error": str(e)}
        s = self._c.settings
        return {"login": login_state, "shortcuts": {"enabled": s["shortcuts"]["enabled"], "keys": keys},
                "device_eq": {"enabled": s["device_eq"]["enabled"]}}

    def set_login(self, on):
        try:
            login.set_enabled(bool(on))
        except (OSError, RuntimeError) as e:
            out = self.get_settings()
            out["login"]["error"] = str(e)
            return out
        return self.get_settings()

    def set_shortcuts(self, on):
        self._c.set_shortcuts(on)
        if self._menubar is not None:
            _on_main_thread(self._menubar.applyShortcuts)  # Carbon: main thread only
        return self.get_settings()

    def set_device_eq(self, on):
        self._c.set_device_eq(on)
        return self.get_settings()

    def open_privacy_settings(self):
        open_privacy_settings()

    def fit_height(self, height):
        """The window follows the content height, but never taller than the screen (then it scrolls)."""
        if self._window is not None:
            screen = AppKit.NSScreen.mainScreen()
            limit = int(screen.visibleFrame().size.height) - 8 if screen is not None else 2000
            self._window.resize(WIDTH, max(120, min(int(height), limit)))
            if self._menubar is not None:  # keep the top edge under the menu-bar icon
                AppHelper.callAfter(self._menubar.place)

    def minimize(self):
        if self._window is not None:
            self._window.minimize()

    def quit(self):
        """The window's x button (and Esc): hide to the menu bar (XEQ keeps working). Quit is in the icon's menu."""
        if self._menubar is not None:
            AppHelper.callAfter(self._menubar.hide)
        elif self._window is not None:
            self._window.destroy()


def _on_main_thread(fn, timeout=2.0):
    """Run fn on the main thread and wait for it (up to `timeout`). Only from other threads."""
    done = threading.Event()

    def run():
        try:
            fn()
        finally:
            done.set()
    AppHelper.callAfter(run)
    done.wait(timeout)


def _is_cmd_w(event):
    """Command+W and no other modifier. Key code 13 = the W key, whatever the layout (Thai too)."""
    mods = AppKit.NSEventModifierFlagCommand | AppKit.NSEventModifierFlagControl | AppKit.NSEventModifierFlagOption | AppKit.NSEventModifierFlagShift
    return (event is not None and event.type() == AppKit.NSEventTypeKeyDown
            and event.modifierFlags() & mods == AppKit.NSEventModifierFlagCommand and event.keyCode() == 13)


class Quitter(AppKit.NSObject):
    """macOS is quitting us (log out, restart, the app menu's Quit = NSApp.terminate:). AppKit would
    call exit() right after this notification, skipping main()'s shutdown: do it here instead."""

    def willTerminate_(self, notification):
        self.controller.shutdown()
        sys.stdout.flush()
        sys.stderr.flush()
        os._exit(0)


def main():
    p = argparse.ArgumentParser(description=f"{APP_NAME}: system-wide equalizer, mixer and Spatial Audio")
    p.add_argument("--no-audio", action="store_true", help="UI only: never capture or change the sound")
    p.add_argument("--start-off", action="store_true", help="open with the switch OFF (sound unchanged)")
    p.add_argument("--debug", action="store_true", help="enable the Web Inspector")
    args = p.parse_args()

    controller = Controller(audio=not args.no_audio)
    if args.start_off:
        controller.settings["power"] = False
    api = Api(controller)
    window = webview.create_window(
        APP_NAME, url=UI_URL, js_api=api,
        width=WIDTH, height=420, resizable=False, frameless=True, easy_drag=False,
        background_color=BACKGROUND,
    )
    api._window = window
    # No "closed" event handler: pywebview runs those on a new thread, which raced with the main
    # thread's shutdown below and could deadlock while audio was running. One place only.
    # Ctrl+C / kill: close the window the normal way (stops the capture first).
    # Python runs signal handlers only when the main thread runs Python code, but the main thread
    # sits in Cocoa's run loop (C code). So a helper thread pokes the main thread twice a second.
    signal.signal(signal.SIGINT, lambda *_: window.destroy())
    signal.signal(signal.SIGTERM, lambda *_: window.destroy())

    # Cmd+W: pywebview would ask the (closable, button hidden) window to close, which quits XEQ.
    # Hide it instead, like the x button. A local monitor sees our own key presses before pywebview
    # does (no permission needed); returning None swallows the press. NOT a "closing" handler that
    # looks at NSApp.currentEvent(): that still says Cmd+W long after, and blocked a later log-out.
    def on_key(event):
        if _is_cmd_w(event) and api._menubar is not None:
            api._menubar.hide()
            return None
        return event
    key_monitor = AppKit.NSEvent.addLocalMonitorForEventsMatchingMask_handler_(AppKit.NSEventMaskKeyDown, on_key)  # noqa: F841 (kept alive)

    quitter = Quitter.alloc().init()
    quitter.controller = controller
    AppKit.NSNotificationCenter.defaultCenter().addObserver_selector_name_object_(
        quitter, "willTerminate:", AppKit.NSApplicationWillTerminateNotification, None)

    def poke_main_thread():
        while True:
            time.sleep(0.5)
            AppHelper.callAfter(lambda: None)

    def add_menubar():
        api._menubar = menubar.install(window, controller)

    # pywebview centres and shows the window itself once the page is ready; move it under the
    # menu-bar icon after that (doing it earlier gets undone)
    window.events.shown += lambda: AppHelper.callAfter(lambda: api._menubar and api._menubar.show())

    def begin():
        threading.Thread(target=poke_main_thread, name="signal-poke", daemon=True).start()
        AppHelper.callAfter(add_menubar)
        controller.begin()

    webview.start(begin, debug=args.debug)  # returns when the window has closed
    controller.shutdown()                    # stop the capture: apps play normally again
    # Leave now. Never wait for leftover threads (pywebview API calls, timers): a stuck one would
    # keep a frozen app alive. Any tap/aggregate left is private and macOS removes it with us.
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(0)


if __name__ == "__main__":
    sys.exit(main())
