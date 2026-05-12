#!/usr/bin/env python3
"""Desktop on-screen keyboard. X11 + GTK3, sends via xdotool, mic via nerd-dictation.

Window does NOT take input focus, so xdotool delivers to whatever app the user
was last typing into. Toggle visibility via SIGUSR1 (kill -USR1 <pid>) so a
single i3 keybind can show/hide the same instance.
"""

import os
import signal
import subprocess
import sys

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GLib, Gtk  # noqa: E402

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

NERD_DICTATION = os.path.expanduser("~/nerd-dictation/nerd-dictation")
NERD_PYTHON = os.path.expanduser("~/nerd-dictation/.venv/bin/python")
NERD_MODEL = os.path.expanduser("~/nerd-dictation/model/en")
PIDFILE = "/tmp/desktop-keyboard.pid"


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


class OSK(Gtk.Window):
    def __init__(self):
        super().__init__(type=Gtk.WindowType.TOPLEVEL)
        self.get_style_context().add_class("osk")
        self.set_title("DesktopOSK")
        self.set_role("DesktopOSK")
        # No focus, no taskbar, always on top, sticky across workspaces.
        self.set_accept_focus(False)
        self.set_focus_on_map(False)
        self.set_skip_taskbar_hint(True)
        self.set_skip_pager_hint(True)
        self.set_keep_above(True)
        self.set_decorated(False)
        # UTILITY (not DOCK): i3 will manage placement via for_window rules,
        # and keep_above actually raises this above tiled windows. DOCK-type
        # windows are ignored by i3 and end up under the tiling layer.
        self.set_type_hint(Gdk.WindowTypeHint.UTILITY)
        self.stick()
        self.set_resizable(False)
        # WM_CLASS for i3/xdotool targeting. set_wmclass is deprecated in GTK3
        # but is the only reliable way to set both res_name and res_class
        # before realize. Suppress the warning rather than the call.
        import warnings
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", DeprecationWarning)
            self.set_wmclass("DesktopOSK", "DesktopOSK")

        self.mode = "streamlined"      # cycles through MODE_CYCLE
        self.armed_mods: set[str] = set()
        self.shift_held = False
        self.caps_held = False
        self.mic_proc: subprocess.Popen | None = None
        self.mic_active = False
        self.ptt_active = False

        self.outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        self.outer.set_margin_top(6)
        self.outer.set_margin_bottom(6)
        self.outer.set_margin_start(6)
        self.outer.set_margin_end(6)
        self.add(self.outer)

        self._render()
        self._size_to_monitor()
        self.connect("realize", self._on_realize)

    # ---------- layout ----------
    def _render(self):
        for child in self.outer.get_children():
            self.outer.remove(child)
        rows = LAYOUTS[self.mode]
        for row in rows:
            box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
            box.set_homogeneous(False)
            for key in row:
                btn = self._make_key(key)
                box.pack_start(btn, True, True, 0)
            self.outer.pack_start(box, True, True, 0)
        self.outer.show_all()

    def _make_key(self, key) -> Gtk.Button:
        btn = Gtk.Button(label=self._label_for(key))
        btn.get_style_context().add_class("osk-key")
        btn.set_can_focus(False)
        kind, payload = key["send"]
        weight = key.get("weight", 1.0)
        btn.set_size_request(int(56 * weight), -1)
        if kind == "ptt":
            # Push-to-talk: dictate while held, stop on release. Distinct from
            # the toggle mic in streamlined/full modes.
            btn.connect("button-press-event", self._on_ptt_press)
            btn.connect("button-release-event", self._on_ptt_release)
        else:
            btn.connect("clicked", self._on_press, kind, payload, key)
        if kind == "mod" and payload in self.armed_mods:
            btn.get_style_context().add_class("armed")
        if kind == "action" and payload == "mic" and self.mic_active:
            btn.get_style_context().add_class("mic-on")
        if kind == "ptt" and self.ptt_active:
            btn.get_style_context().add_class("ptt-listen")
        return btn

    def _label_for(self, key) -> str:
        kind, payload = key["send"]
        if kind != "char":
            return key["label"]
        ch = payload
        # If the label is a multi-char display name (e.g. "Space"), keep it.
        if len(key["label"]) > 1 and key["label"] != ch:
            return key["label"]
        shifted = self.shift_held or self.caps_held
        if shifted and ch.isalpha():
            return ch.upper()
        if self.shift_held and ch in SHIFT_MAP:
            return SHIFT_MAP[ch]
        return ch

    # ---------- input dispatch ----------
    def _on_press(self, _btn, kind, payload, _key):
        if kind == "i3":
            subprocess.Popen(["i3-msg", payload])
            return
        if kind == "char":
            text = payload
            if (self.shift_held or self.caps_held) and text.isalpha():
                text = text.upper()
            elif self.shift_held and text in SHIFT_MAP:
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

    def _send_char(self, text: str):
        # If a non-shift modifier is armed, send as a key combo, not literal text.
        mods = [m for m in self.armed_mods if m not in {"shift", "caps"}]
        if mods:
            combo = "+".join(mods + [text])
            subprocess.Popen(["xdotool", "key", "--clearmodifiers", combo])
        else:
            subprocess.Popen(["xdotool", "type", "--clearmodifiers", "--", text])

    def _send_key(self, keysym: str):
        mods = [m for m in self.armed_mods if m not in {"shift", "caps"}]
        if "+" in keysym:
            combo = keysym
        elif mods:
            combo = "+".join(mods + [keysym])
        else:
            combo = keysym
        if self.shift_held and "+" not in keysym and not keysym.startswith("shift"):
            combo = "shift+" + combo
        subprocess.Popen(["xdotool", "key", "--clearmodifiers", combo])

    def _toggle_mod(self, mod: str):
        if mod == "caps":
            self.caps_held = not self.caps_held
        elif mod == "shift":
            self.shift_held = not self.shift_held
            if self.shift_held:
                self.armed_mods.add("shift")
            else:
                self.armed_mods.discard("shift")
        else:
            if mod in self.armed_mods:
                self.armed_mods.discard(mod)
            else:
                self.armed_mods.add(mod)
        self._render()

    def _consume_oneshot(self):
        # Modifiers (except caps) clear after one keystroke, like a real OSK.
        if self.shift_held:
            self.shift_held = False
        for m in list(self.armed_mods):
            if m != "caps":
                self.armed_mods.discard(m)
        self._render()

    # ---------- actions ----------
    def _action(self, name: str):
        if name == "mode":
            i = MODE_CYCLE.index(self.mode)
            self.mode = MODE_CYCLE[(i + 1) % len(MODE_CYCLE)]
            self._render()
            self._size_to_monitor()
        elif name == "hide":
            self.hide()
        elif name == "mic":
            self._toggle_mic()

    # ---------- push-to-talk ----------
    def _on_ptt_press(self, _btn, _event):
        if self.ptt_active:
            return False
        if not os.path.exists(NERD_PYTHON) or not os.path.exists(NERD_DICTATION):
            self._notify("nerd-dictation not installed at ~/nerd-dictation")
            return False
        self.mic_proc = subprocess.Popen(
            [NERD_PYTHON, NERD_DICTATION, "begin",
             "--vosk-model-dir", NERD_MODEL])
        self.ptt_active = True
        self._render()
        return False

    def _on_ptt_release(self, _btn, _event):
        if not self.ptt_active:
            return False
        subprocess.Popen([NERD_PYTHON, NERD_DICTATION, "end"])
        self.ptt_active = False
        self._render()
        return False

    def _toggle_mic(self):
        if not os.path.exists(NERD_PYTHON) or not os.path.exists(NERD_DICTATION):
            self._notify("nerd-dictation not installed at ~/nerd-dictation")
            return
        if self.mic_active:
            subprocess.Popen([NERD_PYTHON, NERD_DICTATION, "end"])
            self.mic_active = False
        else:
            self.mic_proc = subprocess.Popen(
                [NERD_PYTHON, NERD_DICTATION, "begin",
                 "--vosk-model-dir", NERD_MODEL])
            self.mic_active = True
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
        height = HEIGHTS[self.mode]
        # Lift above polybar (40px tall, anchored at bottom).
        polybar_offset = 40
        self.set_default_size(width, height)
        self.resize(width, height)
        self.move(geom.x, geom.y + geom.height - height - polybar_offset)

    def _on_realize(self, *_):
        # Bypass the WM entirely (i3 was unmapping the window into Withdrawn state
        # despite the floating/no_focus rules). Override-redirect is the standard
        # pattern for system-tray-style floating panels (trayer, stalonetray).
        gw = self.get_window()
        if gw is not None:
            gw.set_override_redirect(True)
        self._size_to_monitor()


def main():
    # PID file so SIGUSR1 from i3 can toggle a single instance.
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

    win = OSK()
    win.show_all()
    win.present_with_time(0)

    def _show():
        win.show_all()
        win.present_with_time(0)
        gw = win.get_window()
        if gw is not None:
            gw.raise_()
        return False

    def _toggle(_signum, _frame):
        GLib.idle_add(lambda: (win.hide() if win.is_visible() else _show()) or False)
    signal.signal(signal.SIGUSR1, _toggle)

    def _quit(*_):
        try:
            os.unlink(PIDFILE)
        except OSError:
            pass
        Gtk.main_quit()
    win.connect("destroy", _quit)
    signal.signal(signal.SIGTERM, lambda *_: _quit())

    Gtk.main()


if __name__ == "__main__":
    main()
