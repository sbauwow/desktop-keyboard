#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 sbauwow
"""Desktop on-screen keyboard. X11 + GTK3, sends via xdotool, mic via nerd-dictation.

Two window styles, picked per mode:

* Keyboard modes (streamlined, full): override-redirect floating panel that
  bypasses the WM and sits above tiled windows. Doesn't take focus.
* Controls mode: managed `_NET_WM_WINDOW_TYPE_DOCK` with `_NET_WM_STRUT_PARTIAL`
  so i3 reserves screen space at the bottom — terminals tile above it like a
  second polybar.

Window type can't change after creation, so cycling into/out of controls
destroys and rebuilds the window. `OSKApp` owns the state and the current
window; `OSKWindow` is the rebuildable view.

Single-instance: a PID file at /tmp/desktop-keyboard.pid lets a second
invocation send SIGUSR1 to toggle visibility, then exit.
"""

import ctypes
import os
import signal
import subprocess
import sys
import time
import warnings
from dataclasses import dataclass, field

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("GdkX11", "3.0")
from gi.repository import Gdk, GdkX11, GLib, Gtk  # noqa: E402

from layouts import CONTROLS, FULL, SHIFT_MAP, STREAMLINED  # noqa: E402

MODE_CYCLE = ("streamlined", "full", "controls")
LAYOUTS = {
    "streamlined": STREAMLINED,
    "full": FULL,
    "controls": CONTROLS,
}
HEIGHTS = {
    "streamlined": 320,
    "full": 430,
    "controls": 90,
}
# Modes that dock (reserve screen space). All others float (override-redirect).
DOCK_MODES = {"controls"}

NERD_DICTATION = os.path.expanduser("~/nerd-dictation/nerd-dictation")
NERD_PYTHON = os.path.expanduser("~/nerd-dictation/.venv/bin/python")
NERD_MODEL = os.path.expanduser("~/nerd-dictation/model/en")
PIDFILE = "/tmp/desktop-keyboard.pid"

# Touchscreen taps on this override-redirect window often arrive twice for one
# physical press (digitizer contact bounce, or touch + emulated-pointer double
# delivery with multidevice on). A spurious re-press of the same key while it
# is still held, or within DEBOUNCE_S of the last emit, is dropped.
DEBOUNCE_S = 0.18
# Press-and-hold auto-repeat, like a held physical key: emit once on press,
# then if still held wait REPEAT_DELAY_S before repeating every
# REPEAT_INTERVAL_S until release. This is the intended way to type a run of
# the same character (hold the key) instead of tapping repeatedly — which is
# what makes touchscreen bounce produce duplicates.
REPEAT_DELAY_S = 0.4
REPEAT_INTERVAL_S = 0.11


CSS = b"""
window.osk {
    background-color: #0F0F0F;
    border-top: 2px solid #2C2C2C;
}
button.osk-key {
    background-image: none;
    background-color: #1c1c1c;
    color: #d4dce6;
    border: 1px solid #2C2C2C;
    border-radius: 6px;
    padding: 4px 0;
    font-family: "JetBrainsMono Nerd Font", monospace;
    font-size: 14px;
    min-height: 42px;
    box-shadow: none;
    text-shadow: none;
}
button.osk-key:hover { background-color: #262626; }
button.osk-key:active { background-color: #00b4d8; color: #0F0F0F; }
button.osk-key.armed { background-color: #00b4d8; color: #0F0F0F; }
button.osk-key.mic-on { background-color: #ff3d3d; color: #0F0F0F; }
button.osk-key.ptt-listen { background-color: #ff3d3d; color: #0F0F0F; }
"""


# ---------- _NET_WM_STRUT_PARTIAL via ctypes ----------
# GDK 3 in PyGObject doesn't expose XChangeProperty, so call libX11 directly.
_libX11 = ctypes.CDLL("libX11.so.6")
_libX11.XOpenDisplay.restype = ctypes.c_void_p
_libX11.XOpenDisplay.argtypes = [ctypes.c_char_p]
_libX11.XInternAtom.restype = ctypes.c_ulong
_libX11.XInternAtom.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int]
_libX11.XChangeProperty.restype = ctypes.c_int
_libX11.XChangeProperty.argtypes = [
    ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_ulong,
    ctypes.c_int, ctypes.c_int,
    ctypes.POINTER(ctypes.c_ubyte),  # data: const unsigned char *
    ctypes.c_int,
]
_libX11.XFlush.argtypes = [ctypes.c_void_p]
_libX11.XSync.argtypes = [ctypes.c_void_p, ctypes.c_int]
_libX11.XCloseDisplay.argtypes = [ctypes.c_void_p]


def set_bottom_strut(xid: int, bottom: int, x_start: int, x_end: int) -> None:
    """Reserve `bottom` px at the bottom of the screen, spanning x_start..x_end."""
    dpy = _libX11.XOpenDisplay(None)
    if not dpy:
        return
    try:
        cardinal = _libX11.XInternAtom(dpy, b"CARDINAL", 0)
        partial_atom = _libX11.XInternAtom(dpy, b"_NET_WM_STRUT_PARTIAL", 0)
        legacy_atom = _libX11.XInternAtom(dpy, b"_NET_WM_STRUT", 0)
        partial = (ctypes.c_long * 12)(
            0, 0, 0, bottom,
            0, 0, 0, 0,
            0, 0, x_start, x_end,
        )
        _libX11.XChangeProperty(
            dpy, xid, partial_atom, cardinal, 32, 0,  # PropModeReplace=0
            ctypes.cast(partial, ctypes.POINTER(ctypes.c_ubyte)), 12,
        )
        legacy = (ctypes.c_long * 4)(0, 0, 0, bottom)
        _libX11.XChangeProperty(
            dpy, xid, legacy_atom, cardinal, 32, 0,
            ctypes.cast(legacy, ctypes.POINTER(ctypes.c_ubyte)), 4,
        )
        # Sync flushes and waits for any X errors so they surface here rather
        # than later (and don't kill the process via Xlib's default handler).
        _libX11.XSync(dpy, 0)
    finally:
        _libX11.XCloseDisplay(dpy)


# ---------- state ----------
@dataclass
class State:
    mode: str = "streamlined"
    armed_mods: set = field(default_factory=set)
    shift_held: bool = False
    caps_held: bool = False
    mic_proc: object = None  # subprocess.Popen | None
    mic_active: bool = False
    ptt_active: bool = False
    visible: bool = True


# ---------- window ----------
class OSKWindow(Gtk.Window):
    def __init__(self, state: State, app: "OSKApp"):
        # POPUP windows are override-redirect from creation, so GDK tracks
        # their position correctly. Setting override-redirect *after* realize
        # on a TOPLEVEL leaves GDK's cached window origin at (0,0), which
        # mis-translates screen coords during touch hit-testing.
        # Dock mode still needs the WM to honor _NET_WM_STRUT, so it stays
        # TOPLEVEL.
        is_dock_mode = state.mode in DOCK_MODES
        super().__init__(
            type=Gtk.WindowType.TOPLEVEL if is_dock_mode
            else Gtk.WindowType.POPUP
        )
        self.state = state
        self.app = app
        # Press-and-hold auto-repeat / debounce bookkeeping. Kept on the
        # window (not per-button) so it survives _render() rebuilding buttons.
        self._held = False
        self._last_key = None       # (kind, payload) of the active press
        self._last_fire = 0.0       # monotonic time of last emit
        self._repeat_source = None  # GLib timeout id while repeating
        self.connect("destroy", lambda *_: self._stop_repeat())
        self.get_style_context().add_class("osk")
        self.set_title("DesktopOSK")
        self.set_role("DesktopOSK")
        self.set_accept_focus(False)
        self.set_focus_on_map(False)
        self.set_skip_taskbar_hint(True)
        self.set_skip_pager_hint(True)
        self.set_decorated(False)
        self.set_resizable(False)
        self.stick()

        if self._is_dock():
            # i3 must manage this so it honors the strut. DOCK type + strut is
            # the polybar pattern; do NOT set override-redirect.
            self.set_type_hint(Gdk.WindowTypeHint.DOCK)
        else:
            # Floating panel above tiled windows; bypass WM in _on_realize.
            self.set_type_hint(Gdk.WindowTypeHint.UTILITY)
            self.set_keep_above(True)

        with warnings.catch_warnings():
            warnings.simplefilter("ignore", DeprecationWarning)
            self.set_wmclass("DesktopOSK", "DesktopOSK")

        self.outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        self.outer.set_margin_top(6)
        self.outer.set_margin_bottom(6)
        self.outer.set_margin_start(6)
        self.outer.set_margin_end(6)
        self.add(self.outer)

        self._render()
        self._size_to_monitor()
        self.connect("realize", self._on_realize)

    def _is_dock(self) -> bool:
        return self.state.mode in DOCK_MODES

    # ---------- layout ----------
    def _render(self):
        for child in self.outer.get_children():
            self.outer.remove(child)
        for row in LAYOUTS[self.state.mode]:
            box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
            box.set_homogeneous(False)
            for key in row:
                box.pack_start(self._make_key(key), True, True, 0)
            self.outer.pack_start(box, True, True, 0)
        self.outer.show_all()

    def _make_key(self, key) -> Gtk.Button:
        btn = Gtk.Button(label=self._label_for(key))
        btn.get_style_context().add_class("osk-key")
        btn.set_can_focus(False)
        kind, payload = key["send"]
        weight = key.get("weight", 1.0)
        btn.set_size_request(int(56 * weight), -1)
        # On override-redirect X11 windows, GTK's touch->pointer emulation is
        # unreliable: touch events arrive as GdkEventTouch and never synthesize
        # the press+release pair that `clicked` requires. GestureMultiPress
        # fires uniformly for mouse and touch, so we dispatch on press.
        btn.add_events(
            Gdk.EventMask.BUTTON_PRESS_MASK
            | Gdk.EventMask.BUTTON_RELEASE_MASK
            | Gdk.EventMask.TOUCH_MASK
        )
        gesture = Gtk.GestureMultiPress.new(btn)
        gesture.set_touch_only(False)
        gesture.set_button(0)
        # BUBBLE (default) matches GtkButton's own internal click gesture so we
        # share its hit-test resolution. CAPTURE fired during the root->target
        # capture pass and dispatched on the wrong key after mode rebuilds.
        gesture.set_propagation_phase(Gtk.PropagationPhase.BUBBLE)
        btn._osk_gesture = gesture  # keep alive with the widget
        if kind == "ptt":
            gesture.connect("pressed", self._on_ptt_pressed)
            gesture.connect("released", self._on_ptt_released)
            gesture.connect("cancel", self._on_ptt_cancel)
        else:
            gesture.connect("pressed", self._on_pressed, kind, payload, key)
            gesture.connect("released", self._on_key_released)
            gesture.connect("cancel", self._on_key_cancel)
        if kind == "mod" and payload in self.state.armed_mods:
            btn.get_style_context().add_class("armed")
        if kind == "action" and payload == "mic" and self.state.mic_active:
            btn.get_style_context().add_class("mic-on")
        if kind == "ptt" and self.state.ptt_active:
            btn.get_style_context().add_class("ptt-listen")
        return btn

    def _label_for(self, key) -> str:
        kind, payload = key["send"]
        if kind != "char":
            return key["label"]
        ch = payload
        if len(key["label"]) > 1 and key["label"] != ch:
            return key["label"]
        shifted = self.state.shift_held or self.state.caps_held
        if shifted and ch.isalpha():
            return ch.upper()
        if self.state.shift_held and ch in SHIFT_MAP:
            return SHIFT_MAP[ch]
        return ch

    # ---------- input dispatch ----------
    def _on_pressed(self, _gesture, _n_press, _x, _y, kind, payload, key):
        # Drop a spurious re-press of the same key: while it is still held
        # (bounce arriving before release), or within DEBOUNCE_S of the last
        # emit (bounce arriving just after release). This state lives on the
        # window so it survives _render() rebuilding the buttons.
        now = time.monotonic()
        same = (kind, payload) == self._last_key
        if same and (self._held or now - self._last_fire < DEBOUNCE_S):
            return
        self._stop_repeat()
        self._held = True
        self._last_key = (kind, payload)
        self._last_fire = now
        self._dispatch(kind, payload, key)
        # Auto-repeat only plain char/key presses with no modifier armed.
        # With a modifier/shift, _consume_oneshot() re-renders and destroys
        # this gesture, so "released" would never fire to stop the repeat.
        if kind in ("char", "key") \
                and not self.state.armed_mods and not self.state.shift_held:
            self._repeat_source = GLib.timeout_add(
                int(REPEAT_DELAY_S * 1000),
                self._begin_repeat, kind, payload, key)

    def _dispatch(self, kind, payload, _key):
        if kind == "i3":
            subprocess.Popen(["i3-msg", payload])
            return
        if kind == "char":
            text = payload
            if (self.state.shift_held or self.state.caps_held) and text.isalpha():
                text = text.upper()
            elif self.state.shift_held and text in SHIFT_MAP:
                text = SHIFT_MAP[text]
            self._send_char(text)
            self._consume_oneshot()
        elif kind == "key":
            self._send_key(payload)
            self._consume_oneshot()
        elif kind == "mod":
            self._toggle_mod(payload)
        elif kind == "action":
            self._action(payload)

    # ---------- press-and-hold auto-repeat ----------
    def _begin_repeat(self, kind, payload, key):
        # Initial hold delay elapsed: emit once, then switch to the fast
        # repeat interval. Returns False so this one-shot delay source ends.
        if not self._held:
            self._repeat_source = None
            return False
        self._dispatch(kind, payload, key)
        self._repeat_source = GLib.timeout_add(
            int(REPEAT_INTERVAL_S * 1000),
            self._do_repeat, kind, payload, key)
        return False

    def _do_repeat(self, kind, payload, key):
        if not self._held:
            self._repeat_source = None
            return False
        self._dispatch(kind, payload, key)
        return True  # keep firing until release

    def _stop_repeat(self):
        if self._repeat_source is not None:
            GLib.source_remove(self._repeat_source)
            self._repeat_source = None

    def _on_key_released(self, _gesture, _n_press, _x, _y):
        self._held = False
        self._stop_repeat()

    def _on_key_cancel(self, _gesture, _sequence):
        # Touch sequence cancelled (finger slid off, grab broken) — treat as
        # release so a held key doesn't repeat forever.
        self._held = False
        self._stop_repeat()

    def _send_char(self, text: str):
        mods = [m for m in self.state.armed_mods if m not in {"shift", "caps"}]
        if mods:
            combo = "+".join(mods + [text])
            subprocess.Popen(["xdotool", "key", "--clearmodifiers", combo])
        else:
            subprocess.Popen(["xdotool", "type", "--clearmodifiers", "--", text])

    def _send_key(self, keysym: str):
        mods = [m for m in self.state.armed_mods if m not in {"shift", "caps"}]
        if "+" in keysym:
            combo = keysym
        elif mods:
            combo = "+".join(mods + [keysym])
        else:
            combo = keysym
        if self.state.shift_held and "+" not in keysym \
                and not keysym.startswith("shift"):
            combo = "shift+" + combo
        subprocess.Popen(["xdotool", "key", "--clearmodifiers", combo])

    def _toggle_mod(self, mod: str):
        if mod == "caps":
            self.state.caps_held = not self.state.caps_held
        elif mod == "shift":
            self.state.shift_held = not self.state.shift_held
            if self.state.shift_held:
                self.state.armed_mods.add("shift")
            else:
                self.state.armed_mods.discard("shift")
        else:
            if mod in self.state.armed_mods:
                self.state.armed_mods.discard(mod)
            else:
                self.state.armed_mods.add(mod)
        self._render()

    def _consume_oneshot(self):
        # Only re-render if a one-shot modifier was actually cleared.
        # Rebuilding the buttons on *every* keypress destroyed the gesture
        # mid-press (defeating debounce and making hold-to-repeat impossible).
        changed = False
        if self.state.shift_held:
            self.state.shift_held = False
            changed = True
        for m in list(self.state.armed_mods):
            if m != "caps":
                self.state.armed_mods.discard(m)
                changed = True
        if changed:
            self._render()

    # ---------- actions ----------
    def _action(self, name: str):
        if name == "mode":
            self.app.cycle_mode()
        elif name == "hide":
            self.app.toggle_visible()
        elif name == "mic":
            self._toggle_mic()

    # ---------- push-to-talk ----------
    def _on_ptt_pressed(self, _gesture, _n_press, _x, _y):
        if self.state.ptt_active:
            return
        if not os.path.exists(NERD_PYTHON) or not os.path.exists(NERD_DICTATION):
            self._notify("nerd-dictation not installed at ~/nerd-dictation")
            return
        self.state.mic_proc = subprocess.Popen(
            [NERD_PYTHON, NERD_DICTATION, "begin",
             "--vosk-model-dir", NERD_MODEL])
        self.state.ptt_active = True
        self._render()

    def _on_ptt_released(self, _gesture, _n_press, _x, _y):
        self._end_ptt()

    def _on_ptt_cancel(self, _gesture, _sequence):
        # Touch sequence canceled (finger left the widget, system grab, etc.).
        # End dictation so we don't leave a stuck mic process.
        self._end_ptt()

    def _end_ptt(self):
        if not self.state.ptt_active:
            return
        subprocess.Popen([NERD_PYTHON, NERD_DICTATION, "end"])
        self.state.ptt_active = False
        self._render()

    def _toggle_mic(self):
        if not os.path.exists(NERD_PYTHON) or not os.path.exists(NERD_DICTATION):
            self._notify("nerd-dictation not installed at ~/nerd-dictation")
            return
        if self.state.mic_active:
            subprocess.Popen([NERD_PYTHON, NERD_DICTATION, "end"])
            self.state.mic_active = False
        else:
            self.state.mic_proc = subprocess.Popen(
                [NERD_PYTHON, NERD_DICTATION, "begin",
                 "--vosk-model-dir", NERD_MODEL])
            self.state.mic_active = True
        self._render()

    @staticmethod
    def _notify(msg: str):
        subprocess.Popen(["notify-send", "DesktopOSK", msg])

    # ---------- sizing & placement ----------
    def _size_to_monitor(self):
        display = Gdk.Display.get_default()
        monitor = display.get_primary_monitor() or display.get_monitor(0)
        geom = monitor.get_geometry()
        width = geom.width
        height = HEIGHTS[self.state.mode]
        self.set_default_size(width, height)
        self.resize(width, height)
        # Anchor flush to the bottom of the primary monitor.
        y = geom.y + geom.height - height
        self.move(geom.x, y)

    def _on_realize(self, *_):
        gw = self.get_window()
        if gw is None:
            return
        # Let multiple input devices (touch + mouse) target this window
        # concurrently. Without this, simultaneous touchpoints from a
        # touchscreen can be dropped on override-redirect windows.
        gw.set_support_multidevice(True)
        if self._is_dock():
            display = Gdk.Display.get_default()
            monitor = display.get_primary_monitor() or display.get_monitor(0)
            geom = monitor.get_geometry()
            xid = GdkX11.X11Window.get_xid(gw)
            set_bottom_strut(
                xid,
                bottom=HEIGHTS[self.state.mode],
                x_start=geom.x,
                x_end=geom.x + geom.width - 1,
            )
        # else: POPUP window is already override-redirect from creation;
        # GDK's position cache is correct without any post-realize toggling.
        self._size_to_monitor()


# ---------- controller ----------
class OSKApp:
    def __init__(self):
        self.state = State()
        self.win: OSKWindow | None = None
        self._build()
        # Re-fit to the panel when the screen geometry changes (e.g. the
        # display gets rotated by autorotate.py) so the keyboard keeps
        # spanning the new width and stays anchored to the bottom edge.
        screen = Gdk.Screen.get_default()
        if screen is not None:
            screen.connect("size-changed", self._on_screen_changed)

    def _on_screen_changed(self, _screen):
        if self.win is not None:
            self.win._size_to_monitor()

    def _build(self):
        # Tear down the old window BEFORE creating the new one. With two
        # override-redirect windows briefly stacked, X11 input routing can
        # latch onto the doomed window and deliver touches at the wrong
        # coordinates relative to the visible (new) layout.
        old = self.win
        self.win = None
        if old is not None:
            try:
                old.disconnect_by_func(self._on_destroy)
            except TypeError:
                pass
            old.destroy()
        self.win = OSKWindow(self.state, self)
        self.win.connect("destroy", self._on_destroy)
        if self.state.visible:
            self.win.show_all()
            self.win.present_with_time(0)
            gw = self.win.get_window()
            if gw is not None and not self.win._is_dock():
                gw.raise_()

    def cycle_mode(self):
        i = MODE_CYCLE.index(self.state.mode)
        self.state.mode = MODE_CYCLE[(i + 1) % len(MODE_CYCLE)]
        # Clear transient modifier state so a stuck Shift doesn't survive
        # a window rebuild.
        self.state.shift_held = False
        self.state.armed_mods = {m for m in self.state.armed_mods if m == "caps"}
        self._build()

    def toggle_visible(self):
        self.state.visible = not self.state.visible
        if self.state.visible:
            self.win.show_all()
            self.win.present_with_time(0)
            gw = self.win.get_window()
            if gw is not None and not self.win._is_dock():
                gw.raise_()
        else:
            # Hiding mid-hold means no "released" will arrive; stop any
            # in-flight auto-repeat so it can't run away while hidden.
            self.win._held = False
            self.win._stop_repeat()
            self.win.hide()

    def _on_destroy(self, *_):
        # Final window destroyed — clean up and exit.
        try:
            os.unlink(PIDFILE)
        except OSError:
            pass
        Gtk.main_quit()

    def quit(self):
        self._on_destroy()


def main():
    if os.path.exists(PIDFILE):
        try:
            old = int(open(PIDFILE).read().strip())
            os.kill(old, signal.SIGUSR1)
            sys.exit(0)
        except (OSError, ValueError):
            pass
    with open(PIDFILE, "w") as f:
        f.write(str(os.getpid()))

    css = Gtk.CssProvider()
    css.load_from_data(CSS)
    Gtk.StyleContext.add_provider_for_screen(
        Gdk.Screen.get_default(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

    app = OSKApp()

    def _toggle(_signum, _frame):
        GLib.idle_add(lambda: app.toggle_visible() or False)
    signal.signal(signal.SIGUSR1, _toggle)
    signal.signal(signal.SIGTERM, lambda *_: app.quit())

    Gtk.main()


if __name__ == "__main__":
    main()
