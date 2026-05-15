# desktop-keyboard

A lightweight on-screen keyboard for X11 / [i3](https://i3wm.org/), built with
Python 3 + GTK 3 (PyGObject). It sends keystrokes via `xdotool` and supports
voice dictation through [`nerd-dictation`](https://github.com/ideasman42/nerd-dictation).

Designed for touchscreen laptops and tablets running a tiling WM, where you
want a tap-able keyboard that floats above your tiled windows without stealing
focus — or that docks like a second panel and reserves screen space.

## Features

- **Three modes**, cycled from a key on the keyboard:
  - `streamlined` — compact 5-row qwerty (Esc/Tab/Ctrl-C/🎤/mode · letters · Shift/Space/Enter/Backspace)
  - `full` — 7 rows: F1–F12, number/symbol row, brackets, Caps, modifiers (Ctrl/Super/Alt), arrows
  - `controls` — a docked strut bar (reserves screen space like a panel)
- **Floating, focus-free input** — keyboard modes are override-redirect windows
  that bypass the WM, sit above tiled windows, and never take focus.
- **One-shot modifiers** — Shift/Ctrl/Alt/Super arm for the next keystroke;
  Caps is sticky.
- **Push-to-talk and toggle dictation** via `nerd-dictation` + Vosk.
- **Per-key tap debounce** — collapses bounced/double-delivered touchscreen
  taps so a single press emits a single character.
- **Single-instance** — re-running the command toggles visibility instead of
  launching a second copy.

## Requirements

- X11 (not Wayland) with a WM that honors `_NET_WM_STRUT_PARTIAL` (tested on i3)
- Python 3 with PyGObject (`gi`): GTK 3, Gdk 3, GdkX11 3
- `xdotool`
- `libX11`
- Optional, for voice dictation: [`nerd-dictation`](https://github.com/ideasman42/nerd-dictation)
  with a Vosk model. Paths are configurable at the top of `osk.py`
  (`NERD_DICTATION`, `NERD_PYTHON`, `NERD_MODEL`).

On Arch/Manjaro:

```sh
sudo pacman -S python-gobject gtk3 xdotool libx11
```

On Debian/Ubuntu:

```sh
sudo apt install python3-gi gir1.2-gtk-3.0 xdotool libx11-6
```

## Usage

```sh
python3 osk.py
```

Run it again (e.g. bind to a key) to toggle the keyboard's visibility.

### i3 binding

Add to `~/.config/i3/config` (adjust the path):

```
bindsym $mod+F1 exec --no-startup-id python3 /path/to/desktop-keyboard/osk.py
```

No `for_window` / `no_focus` rules are needed: the keyboard is an
override-redirect window, so i3 never manages it.

## Layout customization

Key tables live in `layouts.py` as `STREAMLINED`, `FULL`, and `CONTROLS`.
Each key is a dict:

```python
{"label": str, "send": (kind, payload), "weight": float}
```

where `kind` is one of `char`, `key`, `mod`, `action`, `i3`, or `ptt`.
`SHIFT_MAP` defines shifted symbols.

## License

[GPL-3.0-or-later](LICENSE).
