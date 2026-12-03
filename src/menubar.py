"""XEQ's menu-bar icon, like eqMac's: left click shows/hides the window right under the icon, right
click (or Ctrl-click) opens a small menu:

    Show XEQ               ⌃⌥⌘X
    Turn Off               ⌃⌥⌘P
    ─────────────────────────────
    ✓ Equalizer            ⌃⌥⌘E
      Next EQ Preset       ⌃⌥⌘]
      Previous EQ Preset   ⌃⌥⌘[
    ✓ Spatial Audio        ⌃⌥⌘S
    ─────────────────────────────
    Quit XEQ

The keys are the global keyboard shortcuts (src/hotkeys.py): both run MenuBar.perform(name). The
menu shows them only while the shortcuts are on. After an action the icon shows a short text for
a moment ("EQ Off", the new preset's name...), since the window is usually hidden then.

Everything here runs on the main thread (create it with AppHelper.callAfter). Controller calls go
to one worker thread, in order: the controller's lock can be held for a while by an audio restart,
and the main thread must never wait for it (menus and the window would freeze).
"""

import queue
import threading
import traceback

import AppKit
import objc
from PyObjCTools import AppHelper

import hotkeys

FLASH_SECONDS = 1.6
MENU_KEY_MASK = AppKit.NSEventModifierFlagControl | AppKit.NSEventModifierFlagOption | AppKit.NSEventModifierFlagCommand


def _template_icon():
    """4 EQ fader slots with caps, drawn in black; macOS tints template images for the menu bar."""
    img = AppKit.NSImage.alloc().initWithSize_((18, 18))
    img.lockFocus()
    AppKit.NSColor.blackColor().set()
    for x, cap in ((3.5, 10.5), (7.5, 5.5), (11.5, 12.5), (15.5, 7.5)):
        AppKit.NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(((x - 0.75, 2.5), (1.5, 13)), 0.75, 0.75).fill()
        AppKit.NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(((x - 2.25, cap - 1.5), (4.5, 3)), 1, 1).fill()
    img.unlockFocus()
    img.setTemplate_(True)
    return img


class MenuBar(AppKit.NSObject):
    def setupWithWindow_controller_(self, window, controller):
        self.window = window          # the pywebview window (window.native = its NSWindow)
        self.controller = controller
        self.item = AppKit.NSStatusBar.systemStatusBar().statusItemWithLength_(AppKit.NSVariableStatusItemLength)
        button = self.item.button()
        button.setImage_(_template_icon())
        button.setToolTip_("XEQ")
        button.setTarget_(self)
        button.setAction_("clicked:")
        button.sendActionOn_(AppKit.NSEventMaskLeftMouseUp | AppKit.NSEventMaskRightMouseUp)
        self.menu = AppKit.NSMenu.alloc().init()
        self.items = {
            "window": self._add("Show XEQ"),
            "power": self._add("Turn Off"),
        }
        self.menu.addItem_(AppKit.NSMenuItem.separatorItem())
        self.items |= {
            "eq": self._add("Equalizer"),
            "next": self._add("Next EQ Preset"),
            "previous": self._add("Previous EQ Preset"),
            "spatial": self._add("Spatial Audio"),
        }
        for name, item in self.items.items():
            item.setRepresentedObject_(name)
        self.menu.addItem_(AppKit.NSMenuItem.separatorItem())
        self._add("Quit XEQ", "quit:")
        self.flash_count = 0
        self.jobs = queue.Queue()
        threading.Thread(target=self._work, name="menu-actions", daemon=True).start()
        self.hotkeys = None
        self.taken = []               # shortcuts another app already holds
        try:
            self.hotkeys = hotkeys.HotKeys(self.perform)
        except OSError:
            traceback.print_exc()
        self.applyShortcuts()
        return self

    @objc.python_method
    def _add(self, title, action="menuAction:"):
        item = self.menu.addItemWithTitle_action_keyEquivalent_(title, action, "")
        item.setTarget_(self)
        return item

    # ---------- keyboard shortcuts ----------

    def applyShortcuts(self):
        """(Un)register the global shortcuts as settings["shortcuts"]["enabled"] says."""
        if self.hotkeys is None:
            return
        if self.controller.settings["shortcuts"]["enabled"]:
            self.taken = self.hotkeys.enable()
        else:
            self.hotkeys.disable()
            self.taken = []
        for name, item in self.items.items():
            on = self.hotkeys.enabled and name not in self.taken
            item.setKeyEquivalent_(hotkeys.SHORTCUTS[name][1] if on else "")
            item.setKeyEquivalentModifierMask_(MENU_KEY_MASK if on else 0)

    @objc.python_method
    def shortcut_view(self):
        """For the window: [{"keys", "text", "ok"}] (ok = False: another app holds those keys)."""
        return [{"keys": keys, "text": text, "ok": name not in self.taken}
                for name, (keys, text) in zip(hotkeys.SHORTCUTS, hotkeys.describe())]

    # ---------- actions (menu items and shortcuts) ----------

    @objc.python_method
    def perform(self, name):
        if name == "window":
            self.toggleWindow_(None)
        else:
            self.jobs.put(name)

    def menuAction_(self, sender):
        self.perform(sender.representedObject())

    @objc.python_method
    def _work(self):
        c = self.controller
        actions = {
            "power": lambda: "XEQ On" if c.toggle_power() else "XEQ Off",
            "eq": lambda: "EQ On" if c.toggle_eq() else "EQ Off",
            "spatial": lambda: "Spatial On" if c.toggle_spatial() else "Spatial Off",
            "next": lambda: c.step_eq_preset(1),
            "previous": lambda: c.step_eq_preset(-1),
        }
        while True:
            name = self.jobs.get()
            try:
                text = actions[name]()
            except Exception:
                traceback.print_exc()
                continue
            AppHelper.callAfter(self.flash, text)

    @objc.python_method
    def flash(self, text):
        """Show `text` next to the icon for a moment."""
        button = self.item.button()
        button.setTitle_(" " + text)
        button.setImagePosition_(AppKit.NSImageLeft)
        self.flash_count += 1
        mine = self.flash_count

        def clear():
            if mine == self.flash_count:  # not replaced by a newer one
                button.setTitle_("")
                button.setImagePosition_(AppKit.NSImageOnly)
        AppHelper.callLater(FLASH_SECONDS, clear)

    # ---------- clicks ----------

    def clicked_(self, sender):
        event = AppKit.NSApp.currentEvent()
        right = event is not None and (event.type() == AppKit.NSEventTypeRightMouseUp
                                       or event.modifierFlags() & AppKit.NSEventModifierFlagControl)
        if right:
            state = self.controller.quick_state()
            on = AppKit.NSControlStateValueOn
            self.items["window"].setTitle_("Hide XEQ" if self.visible() else "Show XEQ")
            self.items["power"].setTitle_("Turn Off" if state["power"] else "Turn On")
            self.items["eq"].setState_(on if state["eq"] else AppKit.NSControlStateValueOff)
            self.items["spatial"].setState_(on if state["spatial"] else AppKit.NSControlStateValueOff)
            self.item.setMenu_(self.menu)            # pop the menu under the icon...
            self.item.button().performClick_(None)
            self.item.setMenu_(None)                 # ...then back to plain clicks
        else:
            self.toggleWindow_(None)

    def toggleWindow_(self, sender):
        if self.visible():
            self.hide()
        else:
            self.show()

    def quit_(self, sender):
        self.window.destroy()  # webview.start() returns, then app.main() stops the audio and exits

    # ---------- window ----------

    def visible(self):
        native = self.window.native
        return bool(native is not None and native.isVisible())

    def hide(self):
        if self.window.native is not None:
            self.window.native.orderOut_(None)

    def show(self):
        """Put the window right under the menu-bar icon and bring it forward, on the Space the user
        is looking at, also over a full-screen app. Without that behaviour it stayed on the Space
        where it first opened: invisible from other Spaces (and WebKit then slows its timers)."""
        native = self.window.native
        if native is None:
            return
        native.setCollectionBehavior_(AppKit.NSWindowCollectionBehaviorMoveToActiveSpace
                                      | AppKit.NSWindowCollectionBehaviorFullScreenAuxiliary)
        self.place()
        native.makeKeyAndOrderFront_(None)
        AppKit.NSApp.activateIgnoringOtherApps_(True)

    def place(self):
        """Top edge right under the menu-bar icon, horizontally inside the screen (also after a resize)."""
        native = self.window.native
        if native is None:
            return
        icon = self.item.button().window()
        if icon is not None:
            spot = icon.frame()
            screen = (icon.screen() or AppKit.NSScreen.mainScreen()).visibleFrame()
            width = native.frame().size.width
            x = spot.origin.x + spot.size.width / 2 - width / 2
            x = max(screen.origin.x + 8, min(x, screen.origin.x + screen.size.width - width - 8))
            native.setFrameTopLeftPoint_((x, spot.origin.y - 4))


_keep = []  # the status item must stay referenced, or it disappears


def install(window, controller):
    bar = MenuBar.alloc().init().setupWithWindow_controller_(window, controller)
    _keep.append(bar)
    return bar
