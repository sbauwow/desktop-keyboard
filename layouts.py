# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 sbauwow
"""Key-table definitions for the desktop OSK.

Each key is a dict:
  {"label": str, "send": ("char"|"key"|"mod"|"action"|"i3"|"ptt", payload),
   "weight": float}

"char"  : insert literal text via `xdotool type`
"key"   : press a named X11 keysym via `xdotool key`
"mod"   : sticky modifier (ctrl/alt/shift/super) — armed for next non-mod key
"action": built-in (mode toggle, mic toggle, hide)
"i3"    : run `i3-msg <payload>` (workspace/focus navigation)
"ptt"   : push-to-talk mic — payload is informational ("mic")
"""

# Boox-buddy parity: 3 letter rows + special row + bottom row.
STREAMLINED = [
    [
        {"label": "Esc",   "send": ("key", "Escape"),   "weight": 1.5},
        {"label": "Tab",   "send": ("key", "Tab"),      "weight": 1.5},
        {"label": "C-c",   "send": ("key", "ctrl+c"),   "weight": 1.5},
        {"label": "🎤",    "send": ("action", "mic"),   "weight": 1.5},
        {"label": "ABC/123","send": ("action", "mode"), "weight": 2.0},
        {"label": "—",     "send": ("action", "hide"),  "weight": 1.0},
    ],
    [{"label": c, "send": ("char", c), "weight": 1.0}
        for c in "qwertyuiop"],
    [{"label": c, "send": ("char", c), "weight": 1.0}
        for c in "asdfghjkl"],
    [{"label": c, "send": ("char", c), "weight": 1.0}
        for c in "zxcvbnm"],
    [
        {"label": "Shift", "send": ("mod", "shift"),    "weight": 1.5},
        {"label": "Space", "send": ("char", " "),       "weight": 5.0},
        {"label": "⏎",     "send": ("key", "Return"),   "weight": 1.5},
        {"label": "⌫",     "send": ("key", "BackSpace"),"weight": 1.5},
        {"label": "Del",   "send": ("key", "Delete"),   "weight": 1.5},
    ],
]

# Full mode: function row + numbers + qwerty + symbols + modifiers/arrows.
FULL = [
    [
        {"label": "Esc", "send": ("key", "Escape"),   "weight": 1.0},
        {"label": "🎤",  "send": ("action", "mic"),   "weight": 1.0},
        {"label": "F1",  "send": ("key", "F1"),       "weight": 0.8},
        {"label": "F2",  "send": ("key", "F2"),       "weight": 0.8},
        {"label": "F3",  "send": ("key", "F3"),       "weight": 0.8},
        {"label": "F4",  "send": ("key", "F4"),       "weight": 0.8},
        {"label": "F5",  "send": ("key", "F5"),       "weight": 0.8},
        {"label": "F6",  "send": ("key", "F6"),       "weight": 0.8},
        {"label": "F7",  "send": ("key", "F7"),       "weight": 0.8},
        {"label": "F8",  "send": ("key", "F8"),       "weight": 0.8},
        {"label": "F9",  "send": ("key", "F9"),       "weight": 0.8},
        {"label": "F10", "send": ("key", "F10"),      "weight": 0.8},
        {"label": "F11", "send": ("key", "F11"),      "weight": 0.8},
        {"label": "F12", "send": ("key", "F12"),      "weight": 0.8},
        {"label": "ABC", "send": ("action", "mode"),  "weight": 1.2},
        {"label": "—",   "send": ("action", "hide"),  "weight": 1.0},
    ],
    [{"label": c, "send": ("char", c), "weight": 1.0}
        for c in "`1234567890-="]
    + [{"label": "⌫", "send": ("key", "BackSpace"), "weight": 1.5}],
    [{"label": "Tab", "send": ("key", "Tab"), "weight": 1.5}]
    + [{"label": c, "send": ("char", c), "weight": 1.0}
        for c in "qwertyuiop[]\\"],
    [{"label": "Caps", "send": ("mod", "caps"), "weight": 1.7}]
    + [{"label": c, "send": ("char", c), "weight": 1.0}
        for c in "asdfghjkl;'"]
    + [{"label": "⏎", "send": ("key", "Return"), "weight": 2.0}],
    [{"label": "Shift", "send": ("mod", "shift"), "weight": 2.2}]
    + [{"label": c, "send": ("char", c), "weight": 1.0}
        for c in "zxcvbnm,./"]
    + [{"label": "Shift", "send": ("mod", "shift"), "weight": 2.2}],
    [
        {"label": "Ctrl",  "send": ("mod", "ctrl"),    "weight": 1.3},
        {"label": "Super", "send": ("mod", "super"),   "weight": 1.3},
        {"label": "Alt",   "send": ("mod", "alt"),     "weight": 1.3},
        {"label": "Space", "send": ("char", " "),      "weight": 6.0},
        {"label": "Alt",   "send": ("mod", "alt"),     "weight": 1.3},
        {"label": "←",     "send": ("key", "Left"),    "weight": 1.0},
        {"label": "↓",     "send": ("key", "Down"),    "weight": 1.0},
        {"label": "↑",     "send": ("key", "Up"),      "weight": 1.0},
        {"label": "→",     "send": ("key", "Right"),   "weight": 1.0},
    ],
]

# Display-mode parity with boox-buddy BuddyControls — a single always-on
# row of high-frequency keys: app/workspace nav, arrows, Enter, push-to-talk.
CONTROLS = [
    [
        {"label": "◀ App",   "send": ("i3", "focus prev"),     "weight": 1.2},
        {"label": "App ▶",   "send": ("i3", "focus next"),     "weight": 1.2},
        {"label": "WS ◀",    "send": ("i3", "workspace prev"), "weight": 1.0},
        {"label": "WS ▶",    "send": ("i3", "workspace next"), "weight": 1.0},
        {"label": "Esc",     "send": ("key", "Escape"),        "weight": 0.9},
        {"label": "Tab",     "send": ("key", "Tab"),           "weight": 0.9},
        {"label": "←",       "send": ("key", "Left"),          "weight": 0.9},
        {"label": "↓",       "send": ("key", "Down"),          "weight": 0.9},
        {"label": "↑",       "send": ("key", "Up"),            "weight": 0.9},
        {"label": "→",       "send": ("key", "Right"),         "weight": 0.9},
        {"label": "⏎ Enter", "send": ("key", "Return"),        "weight": 1.4},
        {"label": "⌫",       "send": ("key", "BackSpace"),     "weight": 1.0},
        {"label": "● Talk",  "send": ("ptt", "mic"),           "weight": 1.6},
        {"label": "ABC",     "send": ("action", "mode"),       "weight": 1.0},
        {"label": "—",       "send": ("action", "hide"),       "weight": 0.8},
    ],
]


# Shift-mapped versions of the symbol/number row in full mode.
SHIFT_MAP = {
    "`": "~", "1": "!", "2": "@", "3": "#", "4": "$", "5": "%",
    "6": "^", "7": "&", "8": "*", "9": "(", "0": ")", "-": "_", "=": "+",
    "[": "{", "]": "}", "\\": "|", ";": ":", "'": "\"",
    ",": "<", ".": ">", "/": "?",
}
