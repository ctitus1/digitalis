#!/usr/bin/env python3
"""digitalis-keys: the keybind cheat sheet (Super+/).

Every bind with a description, live from Hyprland, grouped by the sections of binds.conf: the action
on the left, its key caps on the right. Type to filter, arrows or the wheel/touchpad to move (the
list glides to the selection), Enter or a click runs the bind, Esc or Super+/ closes it.

It is drawn on the card every menu uses (widgets/menu/card.py). The resident menu (widgets/menu)
shows it from this module, so Super+/ opens in a frame; run as a program, this file is the same
sheet on its own, which is what `digitalis keys` falls back to while the menu isn't running.

On its own it is one at a time: the first thing it does is take a lock (RUN/keys.only) and write its
pid; a second copy, started by a second Super+/ before the first had got that far, finds the lock
held and closes the first instead of opening beside it. (Not RUN/keys.lock: `digitalis keys` holds
that one while it starts us and hands it down, and a second lock on the same file would find it
taken.) Started without a terminal, its errors go to RUN/keys.log.
Signals: SIGTERM close
"""
from __future__ import annotations

import fcntl
import json
import os
import re
import signal
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "menu"))
import card  # noqa: E402  (widgets/menu/card.py: the card, and GTK with it)
from card import GLib, Gtk  # noqa: E402
from common import env as _env  # noqa: E402  (card.py has put widgets/ on the path)

HOME = Path.home()
CONF = Path(os.environ.get("XDG_CONFIG_HOME", HOME / ".config"))
CURRENT = CONF / "digitalis" / "current"
REPO = Path(os.environ.get("DIGITALIS_REPO", Path(__file__).resolve().parents[2]))
RUN = _env.runtime_dir()

MODS = ((64, "Super"), (4, "Ctrl"), (8, "Alt"), (1, "Shift"))
KEY_NAMES = {
    "Return": "Enter", "slash": "/", "grave": "`", "Escape": "Esc", "Print": "PrtSc", "Space": "Space",
    "space": "Space", "Tab": "Tab", "bracketleft": "[", "bracketright": "]", "left": "←", "right": "→",
    "up": "↑", "down": "↓", "comma": ",", "period": ".", "Caps_Lock": "Caps", "mouse:272": "Left drag",
    "mouse:273": "Right drag", "mouse_down": "Wheel ↓", "mouse_up": "Wheel ↑", "AudioRaiseVolume": "Vol +",
    "AudioLowerVolume": "Vol −", "AudioMute": "Mute", "AudioMicMute": "Mic mute", "MonBrightnessUp": "Bright +",
    "MonBrightnessDown": "Bright −", "AudioPlay": "Play", "AudioPause": "Pause", "AudioNext": "Next",
    "AudioPrev": "Prev", "Page_Up": "PgUp", "Page_Down": "PgDn", "Delete": "Del", "Insert": "Ins",
    "Home": "Home", "End": "End", "BackSpace": "Backspace", "minus": "−", "equal": "=", "semicolon": ";",
    "apostrophe": "'", "backslash": "\\", "Super_L": "Super", "Super_R": "Super",
}
# a heading's name, without a note in brackets after it ("hardware keys (swayosd draws the OSD)")
SECTION_RE = re.compile(r"^#\s*──\s*(.+?)\s*(?:\(.*\)\s*)?─")
HINTS = (("ENTER", "RUN"), ("↑ ↓", "MOVE"), ("PGUP PGDN", "PAGE"), ("ESC", "CLOSE"))
BIND_RE = re.compile(r"^\s*bind[a-z]*d[a-z]*\s*=\s*[^,]*,[^,]*,\s*([^,]+?)\s*,")


hypr = card.hypr


def sections() -> dict[str, str]:
    """description -> section heading, from the comments in binds.conf (and the plugin binds)."""
    out: dict[str, str] = {}
    for f in (REPO / "config" / "hypr" / "binds.conf", CURRENT / "plugins.conf"):
        sec = "more"
        try:
            lines = f.read_text().splitlines()
        except OSError:
            continue
        for line in lines:
            if m := SECTION_RE.match(line):
                sec = m.group(1)
            elif m := BIND_RE.match(line):
                out.setdefault(m.group(1), sec)
    return out


def caps(b: dict) -> list[str]:
    mods = [n for bit, n in MODS if b.get("modmask", 0) & bit]
    key = b.get("key", "")
    key = KEY_NAMES.get(key.removeprefix("XF86")) or KEY_NAMES.get(key) or KEY_NAMES.get(key.lower()) \
        or (key if len(key) > 1 else key.upper())
    # a modifier tapped on its own (Super for the launcher) reads "Super", not "Super + Super"
    return mods if key in mods else mods + [key]


def menu(raw: str | None = None) -> card.Menu:
    """The sheet as a menu: one row per bind, in the order and under the headings of binds.conf.
    `raw` is Hyprland's answer to j/binds when the caller has already asked."""
    try:
        binds = [b for b in json.loads(hypr("j/binds") if raw is None else raw) if b.get("has_description")]
    except (OSError, ValueError) as e:
        print("keys: reading the binds:", repr(e), file=sys.stderr, flush=True)
        binds = []
    sec = sections()
    order = {s: i for i, s in enumerate(dict.fromkeys(sec.values()))}
    binds.sort(key=lambda b: order.get(sec.get(b["description"], "more"), 99))   # stable: keeps file order
    items = []
    for b in binds:
        # binds.conf writes them in lower case; shown, they start with a capital like all UI text
        text = b["description"]
        items.append(card.Item(label=text[:1].upper() + text[1:], section=sec.get(text, "more"),
                               caps=tuple(caps(b)), data=b))
    return card.Menu(tag="KEYS", items=items, name="keys", noun=("bind", "binds"), hints=HINTS, width=720,
                     fill=True, placeholder="Search a key, an action or a section",
                     empty=("No binds found", "Only binds with a description (bindd) show here"),
                     nomatch=("No match", "Try a key, an action or a section"))


def run_bind(b: dict, done=None) -> None:
    """Run a picked bind, once the sheet is off the screen. A mouse bind can't be run: say how."""
    if b.get("mouse"):
        hold = " + ".join(caps(b)[:-1])
        try:
            subprocess.Popen(["notify-send", "-a", "digitalis", "Mouse binding",
                              f"Hold {hold} and drag with the {'left' if b['key'].endswith('272') else 'right'} button"],
                             env=_env.child_env(), cwd=HOME, stdin=subprocess.DEVNULL)
        except OSError as e:
            print("keys: notify-send:", repr(e), file=sys.stderr, flush=True)
        if done:
            done()
        return

    def dispatch() -> bool:
        try:
            hypr(f"dispatch {b['dispatcher']} {b.get('arg', '')}".rstrip())
        except OSError as e:                       # finish all the same: never linger hidden
            print(f"keys: {b.get('dispatcher')}:", repr(e), file=sys.stderr, flush=True)
        if done:
            done()
        return False
    # let focus return to the window the action is meant for, then run it
    GLib.timeout_add(120, dispatch)


class Keys(Gtk.Application):
    """The sheet on its own (the menu isn't running)."""

    def __init__(self) -> None:
        super().__init__(application_id=None)
        self.connect("activate", self.build)

    def build(self, _app) -> None:
        self.win = card.Window(self, "digitalis-keys", self.picked, self.quit, plain="--window" in sys.argv)
        self.win.show(menu())
        card.unix_signal(signal.SIGTERM, self.quit)

    def picked(self, it, _query, _shift) -> None:
        self.win.hide()
        run_bind(it.data, self.quit)


def log_errors() -> None:
    """Started by a keybind there is nowhere for errors to be read: they go to RUN/keys.log (this
    run's only). Started in a terminal, they stay there."""
    try:
        if os.isatty(2):
            return
    except OSError:
        pass
    try:
        fd = os.open(RUN / "keys.log", os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
        os.dup2(fd, 2)                             # GTK's own warnings too
        os.close(fd)
    except OSError:
        pass


def only_one() -> int | None:
    """The lock that makes the sheet one at a time, held until the process ends, with our pid
    written at once; None when another sheet holds it. That one was started a moment ago by the
    same key (its pid file wasn't there yet for `digitalis keys` to find), so this press was the
    second: it closes the first, as a second press does."""
    fd = os.open(RUN / "keys.only", os.O_RDWR | os.O_CREAT | os.O_CLOEXEC, 0o644)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        os.close(fd)
        for _ in range(20):                        # its pid is written right after its lock
            try:
                pid = int((RUN / "keys.pid").read_text())
                # a pid left by a sheet that was killed may be some other program's by now
                if b"keys.py" in Path(f"/proc/{pid}/cmdline").read_bytes():
                    os.kill(pid, signal.SIGTERM)
                    break
            except (OSError, ValueError):
                pass
            time.sleep(0.01)
        return None
    (RUN / "keys.pid").write_text(str(os.getpid()))
    return fd


def drop_pid() -> None:
    """A pid file left behind would point the next Super+/ at whatever process reuses the number."""
    pf = RUN / "keys.pid"
    try:
        if pf.read_text().strip() == str(os.getpid()):
            pf.unlink()
    except OSError:
        pass


def main() -> None:
    RUN.mkdir(parents=True, exist_ok=True, mode=0o700)
    lock = only_one()
    if lock is None:
        return
    log_errors()
    # a SIGTERM before GTK is up (the second press came that fast) still tidies the pid file
    signal.signal(signal.SIGTERM, lambda *_: (drop_pid(), os._exit(0)))
    try:
        Keys().run([])
    finally:
        drop_pid()
        os.close(lock)


if __name__ == "__main__":
    main()
