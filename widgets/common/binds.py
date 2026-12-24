"""Shortcuts as people read them: from binds.conf, with the names of keys, grouped into rows.

The cheat sheet (widgets/keys) and the docs (tools/docs) both group with this, so they have the
same rows. No GTK.
"""
from __future__ import annotations

import re
from typing import NamedTuple

MODIFIERS = {"$MOD": "Super", "SUPER": "Super", "CTRL": "Ctrl", "ALT": "Alt", "SHIFT": "Shift"}
MODS = ((64, "Super"), (4, "Ctrl"), (8, "Alt"), (1, "Shift"))       # Hyprland's bits, in reading order
MOST_KEYS = 6                # of a family. More are written as a run: 1 … 0


class Name(NamedTuple):
    cap: str                 # on a key cap of the cheat sheet
    text: str                # in a sentence and on a page
    search: str = ""         # what else people type for it


KEYS = {
    "Return": Name("Enter", "Enter", "return"), "Escape": Name("Esc", "Esc", "escape"), "Print": Name("PrtSc", "Print Screen", "print screen"),
    "space": Name("Space", "Space"), "Tab": Name("Tab", "Tab"), "BackSpace": Name("Backspace", "Backspace"), "Caps_Lock": Name("Caps", "Caps Lock", "caps lock"),
    "Delete": Name("Del", "Del", "delete"), "Insert": Name("Ins", "Ins", "insert"), "Home": Name("Home", "Home"), "End": Name("End", "End"),
    "Page_Up": Name("PgUp", "PgUp", "page up"), "Page_Down": Name("PgDn", "PgDn", "page down"),
    "Super_L": Name("Super", "Super"), "Super_R": Name("Super", "Super"),
    "left": Name("←", "Left", "left arrow"), "right": Name("→", "Right", "right arrow"),
    "up": Name("↑", "Up", "up arrow"), "down": Name("↓", "Down", "down arrow"),
    "slash": Name("/", "/", "slash"), "grave": Name("`", "`", "backtick grave"), "backslash": Name("\\", "\\", "backslash"),
    "comma": Name(",", ",", "comma"), "period": Name(".", ".", "period dot full stop"), "semicolon": Name(";", ";", "semicolon"),
    "apostrophe": Name("'", "'", "apostrophe quote"), "equal": Name("=", "=", "equals"), "minus": Name("−", "-", "minus"),
    "bracketleft": Name("[", "[", "left bracket"), "bracketright": Name("]", "]", "right bracket"),
    "mouse:272": Name("Left drag", "left drag", "mouse left button"), "mouse:273": Name("Right drag", "right drag", "mouse right button"),
    "mouse:274": Name("Middle", "middle button", "mouse middle button"),
    "mouse_down": Name("Wheel ↓", "scroll down", "mouse wheel down scroll"), "mouse_up": Name("Wheel ↑", "scroll up", "mouse wheel up scroll"),
    "AudioRaiseVolume": Name("Vol +", "Volume up", "volume up louder"), "AudioLowerVolume": Name("Vol −", "Volume down", "volume down quieter"),
    "AudioMute": Name("Mute", "Mute"), "AudioMicMute": Name("Mic mute", "Microphone mute", "microphone"),
    "MonBrightnessUp": Name("Bright +", "Brightness up", "brightness up"), "MonBrightnessDown": Name("Bright −", "Brightness down", "brightness down"),
    "AudioPlay": Name("Play", "Play"), "AudioPause": Name("Pause", "Pause"), "AudioStop": Name("Stop", "Stop"), "AudioNext": Name("Next", "Next"),
    "AudioPrev": Name("Prev", "Previous", "previous"), "PowerOff": Name("Power", "Power", "power button"),
}


class Stroke(NamedTuple):
    """What is pressed for one bind. A modifier tapped on its own is a key without mods."""
    mods: tuple[str, ...]    # ("Super", "Shift")
    key: str                 # Hyprland's name for it, without XF86


class Bind(NamedTuple):
    stroke: Stroke
    action: str              # the text of `bindd`, as written
    section: str             # its heading, or ""
    dispatcher: str
    argument: str
    flags: str               # the letters after `bind`
    line: int


class Part(NamedTuple):
    """Keys that share their modifiers. A row has one, or several with "or" between them."""
    mods: tuple[str, ...]
    keys: tuple[str, ...]
    run: bool = False        # the two keys are the ends of a run: 1 … 0
    again: bool = False      # the part before has the same modifiers


def name(key: str) -> Name:
    """Return what a key is called. An unlisted one gets its own name in words: KP_Add is KP add."""
    if known := KEYS.get(key) or KEYS.get(key.lower()):
        return known
    if m := re.fullmatch(r"mouse:(\d+)", key):
        return Name(f"Button {int(m[1]) - 271}", f"Button {int(m[1]) - 271}")
    if len(key) == 1:
        return Name(key.upper(), key.upper())
    first, *rest = re.sub(r"(?<=[a-z])(?=[A-Z])|_", " ", key).split() or [key]
    words = " ".join([first[:1].upper() + first[1:], *(w.lower() for w in rest)])
    return Name(words, words)


def stroke(held: set[str], key: str) -> Stroke:
    """Return a stroke with its modifiers in the usual order."""
    key = key.removeprefix("XF86")
    return Stroke(tuple(m for _bit, m in MODS if m in held and m != name(key).cap), key)


def read(text: str) -> list[Bind]:
    """Return the binds of a Hyprland file that have a description and hold outside every submap."""
    found, section, submap = [], "", "reset"
    for n, line in enumerate(text.splitlines(), 1):
        # A heading: `# ── name ──`, with or without a note in brackets after the name.
        if m := re.match(r"#\s*──\s*(.+?)\s*(?:\(.*\)\s*)?─", line):
            section = m[1]
        elif m := re.match(r"\s*submap\s*=\s*(\w+)", line):
            submap = m[1]
        elif submap == "reset" and (m := re.match(r"\s*bind([a-z]*)\s*=\s*([^#]*)", line)) and "d" in m[1]:
            fields = [f.strip() for f in m[2].split(",", 4)]
            if len(fields) >= 4:
                held = {MODIFIERS.get(w.upper(), w) for w in fields[0].split()}
                found.append(Bind(stroke(held, fields[1]), fields[2], section, fields[3], "".join(fields[4:]), m[1], n))
    return found


def alike(binds: list, by) -> dict:
    """Return the binds in lists by `by(bind)`, in the order in which each first comes."""
    out: dict = {}
    for b in binds:
        out.setdefault(by(b), []).append(b)
    return out


def ways(strokes: list[Stroke]) -> list[Part]:
    """Return the ways to do one thing: Super Q or Alt F4.

    Three or more say the modifiers they share once.
    """
    return [Part(s.mods, (s.key,), again=i > 0 and len(strokes) > 2 and bool(s.mods) and s.mods == strokes[i - 1].mods)
            for i, s in enumerate(strokes)]


def parts(actions: list[list[Stroke]]) -> list[Part]:
    """Return the keys of one row, from the strokes of each thing its binds do.

    One thing is a list of ways. Several are a family with a key each, such as Super ← → ↑ ↓ or H K,
    and Super 1 … 0.
    """
    if len(actions) == 1:
        return ways(actions[0])
    first = [strokes[0] for strokes in actions]
    mods = first[0].mods
    if any(s.mods != mods for s in first):
        return ways(first)
    keys = tuple(s.key for s in first)
    more = tuple(s.key for strokes in actions for s in strokes[1:] if s.mods == mods)
    lead = Part(mods, keys) if len(keys) <= MOST_KEYS else Part(mods, (keys[0], keys[-1]), run=True)
    return [lead, *([Part(mods, more, again=True)] if more else [])]
