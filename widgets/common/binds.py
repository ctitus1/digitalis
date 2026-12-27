"""Shortcuts as people read them: from binds.conf, with the names of keys, grouped into rows.

The cheat sheet (widgets/keys) and the docs (tools/docs) both group with this, so they have the
same rows. now() gives the key that does something at the moment, for a text that names one. No GTK.
"""
from __future__ import annotations

import os
import re
from pathlib import Path
from typing import NamedTuple

REPO = Path(os.environ.get("DIGITALIS_REPO", Path(__file__).resolve().parents[2]))

MODIFIERS = {"$MOD": "Super", "SUPER": "Super", "CTRL": "Ctrl", "ALT": "Alt", "SHIFT": "Shift"}
MODS = ((64, "Super"), (4, "Ctrl"), (8, "Alt"), (1, "Shift"))       # Hyprland's bits, in reading order
DIGITS = {f"code:{10 + i}": str((i + 1) % 10) for i in range(10)}    # their places, which are the same on every keyboard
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
    "slash": Name("/", "/", "slash"), "grave": Name("`", "`", "backtick grave"), "code:49": Name("`", "`", "backtick grave left of 1"), "backslash": Name("\\", "\\", "backslash"),
    "comma": Name(",", ",", "comma"), "period": Name(".", ".", "period dot full stop"), "semicolon": Name(";", ";", "semicolon"),
    "apostrophe": Name("'", "'", "apostrophe quote"), "equal": Name("=", "=", "equals"), "minus": Name("−", "-", "minus"),
    "bracketleft": Name("[", "[", "left bracket"), "bracketright": Name("]", "]", "right bracket"),
    "mouse:272": Name("Left drag", "left drag", "mouse left button"), "mouse:273": Name("Right drag", "right drag", "mouse right button"),
    "mouse:274": Name("Middle", "middle button", "mouse middle button"),
    # Hyprland names the wheel by what the page does: mouse_down is the wheel turned up, away from you.
    "mouse_up": Name("Wheel ↓", "scroll down", "mouse wheel down scroll"), "mouse_down": Name("Wheel ↑", "scroll up", "mouse wheel up scroll"),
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
    key = DIGITS.get(key, key.removeprefix("XF86"))
    return Stroke(tuple(m for _bit, m in MODS if m in held and m != name(key).cap), key)


def pressed(b: dict) -> Stroke:
    """Return the stroke of one entry of `hyprctl -j binds`. A key bound by its place (code:49) comes without a name."""
    key = b.get("key") or (f"code:{b['keycode']}" if b.get("keycode") else "")
    return stroke({n for bit, n in MODS if b.get("modmask", 0) & bit}, key)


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


class Line(NamedTuple):
    """One `bind` or `unbind` line of a file, outside every submap, with its variables filled in."""
    flags: str | None        # the letters after `bind`, None for `unbind`
    mask: int                # the modifiers as Hyprland's bits
    key: str                 # as written
    does: str                # its description, else what it runs
    dispatcher: str
    file: Path
    line: int
    held: str = ""           # the modifiers as written

    @property
    def chord(self) -> tuple[int, str, bool]:
        """What is pressed. Capitals don't matter, nor does whether a digit or the key left of 1 has its name or its place."""
        key = self.key.lower()
        return self.mask, {"grave": "code:49"}.get(key, DIGITS.get(key, key)), "r" in (self.flags or "")

    @property
    def written(self) -> str:
        """The chord as `unbind` takes it."""
        return f"{' '.join(m.upper() for bit, m in MODS if self.mask & bit)}, {self.key}"


BITS = ((1, "SHIFT"), (2, "CAPS"), (4, "CTRL"), (4, "CONTROL"), (8, "ALT"), (8, "MOD1"), (16, "MOD2"), (32, "MOD3"),
        (64, "SUPER"), (64, "WIN"), (64, "LOGO"), (64, "MOD4"), (64, "META"), (128, "MOD5"))      # as Hyprland finds them in a text


def lines(file: Path, known: dict[str, str], deep: int = 4) -> list[Line]:
    """Return the bind and unbind lines of a file and of those that it sources, in order.

    `known` has the variables so far, such as {"mod": "SUPER"}, and gets those of this file.
    """
    try:
        text = file.read_text(errors="replace").replace("\0", "")      # a file that a full disk cut can have some
    except OSError:
        return []
    return lines_of(text, file, known, deep)


def lines_of(text: str, file: Path, known: dict[str, str], deep: int = 4) -> list[Line]:
    """Return the bind and unbind lines of a file's text, as lines() does."""
    found, submap = [], ""
    for n, raw in enumerate(text.splitlines(), 1):
        name_, eq, value = re.split(r"(?<!#)#(?!#)", raw, maxsplit=1)[0].partition("=")
        name_, value = name_.strip(), value.strip()
        if not eq:
            continue
        if name_.startswith("$"):
            known[name_[1:]] = value
            continue
        for var in sorted(known, key=len, reverse=True):
            value = value.replace(f"${var}", known[var])
        if name_ == "submap":
            submap = "" if value == "reset" else value
        elif name_ == "source" and deep:
            path = Path(os.path.expanduser(value))
            path = path if path.is_absolute() else file.parent / value
            for f in sorted(path.parent.glob(path.name)) if value and path.name else ():
                found += lines(f, known, deep - 1)
        elif not submap and (m := re.fullmatch(r"(un)?bind([a-z]*)", name_)):
            flags = None if m[1] else m[2]
            part = [f.strip() for f in value.split(",", 4 if "d" in m[2] else 3)] + [""] * 5
            told = part.pop(2) if flags and "d" in flags else ""
            mask = sum({bit for bit, word in BITS if word in part[0].upper()})
            found.append(Line(flags, mask, part[1], told or f"{part[2]} {part[3]}".strip(), part[2], file, n, part[0]))
    return found


def moved(old: str, mine: str, new: str) -> list[str]:
    """Return the lines for local.conf that do there what an edit of binds.conf did.

    `old` is binds.conf before the edit, `mine` with it, and `new` the one that local.conf comes after.
    """
    def chords(text: str) -> dict[tuple, list[tuple[Line, str]]]:
        rows, there = text.splitlines(), {}
        for b in lines_of(text, Path(), {}, 0):
            if b.flags is not None:
                there.setdefault(b.chord[:2], []).append((b, re.sub(r"\s+", " ", rows[b.line - 1]).strip().replace("$mod", "SUPER")))
        return there
    before, after, now = chords(old), chords(mine), chords(new)
    out: list[str] = []
    for c in dict.fromkeys([*before, *after]):
        if [row for _b, row in before.get(c, ())] != (rows := [row for _b, row in after.get(c, ())]):
            # An unbind takes every line of its key, so those that weren't edited come again too.
            out += [*dict.fromkeys(f"unbind = {b.written}" for b, _row in now.get(c, ())), *rows]
    return out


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


# ── the key that does something now
class Live:
    """The keys as they are bound now, asked for by the ones that binds.conf gives them.

    raw: Hyprland's answer to j/binds. None, if there was none: then the built-in keys are given.
    """

    def __init__(self, raw: list[dict] | None) -> None:
        self.live = None if raw is None else [b for b in raw if not b.get("submap")]

    def stroke(self, *caps: str) -> Stroke | None:
        """Return what is pressed now for the built-in shortcut with these caps, or None if nothing is.

        Another bind does the same if it has the same description or the same command.
        """
        b = built_in().get(caps)
        if b is None or self.live is None:
            return b and b.stroke
        what = (b.dispatcher, plain(b.argument))
        # A family, such as the ten workspaces, shares a description, which then says too little.
        alone = all((x.dispatcher, plain(x.argument)) == what for x in built_in().values() if x.action == b.action)
        same = [pressed(x) for x in self.live if alone and x.get("description") == b.action
                or (x.get("dispatcher"), plain(x.get("arg") or "")) == what]
        return b.stroke if b.stroke in same else next(iter(same), None)

    def caps(self, *caps: str) -> list[str]:
        """Return the key caps for a menu's row, [] if no key does it."""
        s = self.stroke(*caps)
        return [*s.mods, name(s.key).cap] if s else []

    def text(self, *caps: str) -> str:
        """Return the shortcut as in a sentence, such as Super+T, or ""."""
        s = self.stroke(*caps)
        return "+".join([*s.mods, name(s.key).text]) if s else ""


def now(timeout: float = 0.3) -> Live:
    """Ask Hyprland. This blocks for the answer, a few milliseconds."""
    from . import hypr, layout      # late: the docs read binds.conf without them
    got = hypr.get("binds", timeout) if os.environ.get("HYPRLAND_INSTANCE_SIGNATURE") else None
    return Live(layout.fit(got, layout.now(timeout)) if isinstance(got, list) else None)


_built_in: tuple[int, dict[tuple[str, ...], Bind]] = (0, {})


def built_in() -> dict[tuple[str, ...], Bind]:
    """Return the shortcuts of binds.conf by their caps, such as ("Super", "T").

    A program that stays reads the file again after an update.
    """
    global _built_in
    file = REPO / "config/hypr/binds.conf"
    try:
        if (stamp := file.stat().st_mtime_ns) != _built_in[0]:
            found: dict[tuple[str, ...], Bind] = {}
            for b in read(file.read_text()):
                found.setdefault((*b.stroke.mods, name(b.stroke.key).cap), b)
            _built_in = stamp, found
    except OSError:                     # an update is replacing it: what was read before will do
        pass
    return _built_in[1]


def plain(command: str) -> str:
    """Return a command in one spelling: `$dg X`, `$menus X` and the scripts behind them are `digitalis X`."""
    command = {"$launcher": "$menus launcher", "$lock": "$dg lock"}.get(command.strip().removesuffix(" bound"), command)
    command = re.sub(r"^\S*/lock\.sh\b.*", "digitalis lock", command)
    return re.sub(r"^(?:\$dg|\$menus|\S*/(?:dg|menu)\.sh|\S*/?digitalis)(?=\s)", "digitalis", command.strip())
