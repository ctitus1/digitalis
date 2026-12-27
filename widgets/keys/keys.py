#!/usr/bin/python3
"""digitalis-keys: the cheat sheet, every shortcut with a description, read live from Hyprland.

Shortcuts with one description share a row: several ways to do one thing (Super+Q, Alt+F4), or a
family, which does one thing for each key (Super+1 to 0). Enter runs a shortcut or opens the family.
Typing also finds the members of a family.

The menu process shows menu() from this module. Run as a program, it is the same sheet in a process
of its own, which `digitalis keys` uses while the menus aren't running. SIGTERM closes it, SIGUSR2
reads the colours again. Started without a terminal, it logs to RUN/keys.log.
"""
from __future__ import annotations

import contextlib
import fcntl
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "menu"))
import card  # also loads GTK and puts widgets/ on the path
from card import GLib, Gtk  # noqa: E402
from common import env as _env
from common import binds, hypr, layout, modal, procs, resident  # noqa: E402

HOME = Path.home()
CONF = Path(os.environ.get("XDG_CONFIG_HOME", HOME / ".config"))
CURRENT = CONF / "digitalis" / "current"
REPO = Path(os.environ.get("DIGITALIS_REPO", Path(__file__).resolve().parents[2]))
RUN = _env.runtime_dir()

# Which member of a family a shortcut is, by its key. See one_of().
WAYS = {"left": "left", "right": "right", "up": "up", "down": "down", "AudioRaiseVolume": "up", "AudioLowerVolume": "down",
        "MonBrightnessUp": "up", "MonBrightnessDown": "down"}
# What the row of a family says, and what stands there for each member.
NAMED = {
    "the window that way": {"left": "the window on the left", "right": "the window on the right", "up": "the window above", "down": "the window below"},
    "a half: same arrow again to maximise": {"left": "the left half", "right": "the right half", "up": "the top half", "down": "the bottom half"},
}
# More words that find a row: older names, those of other desktops, and what people open its menu for.
OLD_WORDS = {
    "go to a workspace": "virtual desktop switch new add empty", "centre a floating window": "center middle", "launcher": "apps start menu search run dmenu rofi", "clipboard history": "paste old older earlier previous win v",
    "web browser": "internet online website chrome chromium edge firefox safari", "files": "my computer this pc explorer finder file manager usb stick drive eject trash bin deleted", "task manager (btop)": "processes system monitor slow lag what is using memory", "reload Hyprland's settings": "refresh config", "window options": "menu title bar", "next workspace": "virtual desktop switch", "previous workspace": "virtual desktop switch",
    "terminal": "ghostty", "drop-down terminal": "show hide", "overview: every window on this workspace": "show hide hidden lost all mission control task view expose activities windows",
    "emoji": "picker", "system console": "show hide dashboard hud slow lag using memory fan noise hot heat loud", "bar over a fullscreen window": "show hide peek", "clear all notifications": "dismiss close",
    "bring back the last notification": "restore missed earlier history notifications", "next mode": "switch theme", "Digitalis menu": "open", "wallpaper on or off": "turn",
    "next wallpaper": "switch", "wallpaper manager": "open", "next screen effect": "switch", "screen effect off": "turn",
    "window gaps": "turn on off", "performance mode": "turn on off slow lag laggy stutter", "close the window and its tray icon": "quit app program kill force exit hangs frozen alt f4",
    "fullscreen": "enter exit window", "maximise": "window restore size maximize zoom", "float or tile": "window tiled floating toggle",
    "go to the window that way": "focus above below", "snap to a half: same arrow again to maximise": "move window top bottom tile split side screen two windows by",
    "move the window that way": "swap above below", "resize the window": "make narrower wider shorter taller",
    "even out the tiles": "tiled windows", "flip the split: side by side or stacked": "turn vertical horizontal orientation toggle", "tab group": "make break up tabbed stacking stacked layout container",
    "keep a window on every workspace": "pin unpin sticky always on top all desktops", "keep its own size inside the tile": "window fill",
    "move a window": "with the pointer", "resize a window": "with the pointer", "take the window to a workspace": "move send container desktop virtual",
    "scratchpad": "show hide hidden lost minimised minimized", "send the window to the scratchpad or back": "move take out bring minimise minimize hide restore", "put the window in the drop-down or back": "move take out bring",
    "what the second screen shows": "choose arrangement display monitor tv mirror duplicate extend projector external", "screenshot or recording": "open capture tool stop",
    "screenshot of a selection": "take stop recording snip region area", "screenshot of the window": "take", "screenshot of the whole screen": "take pointer",
    "record the screen": "start stop recording video capture screencast", "pick a colour off the screen": "copy hex code color picker dropper", "lock": "screen", "Power menu": "open log out sign out restart reboot shut down turn off sleep suspend",
    "last window: hold Alt for more": "next switch alt tab", "the other way round": "previous window",
    "take the window to the next workspace": "move send", "take the window to the previous workspace": "move send",
    "back to the last workspace": "previous before back and forth",
    "this cheat sheet": "help shortcuts keys",
    "keyboard stuck? Take it back": "from an open menu", "replay the start-up check": "sequence", "volume": "turn", "mute": "unmute sound",
    "mute the microphone": "unmute", "screen brightness": "turn", "next track": "play song music skip", "previous track": "play song music back", "stop playback": "media",
}
HINTS = (("ENTER", "RUN"), ("↑ ↓", "MOVE"), ("PGUP PGDN", "PAGE"), ("ESC", "CLOSE"))
MOST_WAYS = 3                # different ways to do one thing, shown on its row


def sections() -> dict[str, str]:
    """Return {description: section heading} from binds.conf and the shortcuts of the plugins."""
    out: dict[str, str] = {}
    for f in (REPO / "config" / "hypr" / "binds.conf", CURRENT / "plugins.conf"):
        try:
            text = f.read_text()
        except OSError:
            continue
        for b in binds.read(text):
            out.setdefault(b.action, b.section or "more")
    return out


def stroke(b: dict) -> binds.Stroke:
    return binds.pressed(b)


def words(b: dict) -> str:
    """Return more text that finds a shortcut by its keys.

    That is the chord as written (super+ctrl+g) and the name of a key whose cap shows a symbol.
    """
    s = stroke(b)
    arrow = "+".join([*s.mods, s.key]) if s.key in ("left", "right", "up", "down") else ""
    return " ".join(filter(None, ("+".join(caps(b)), arrow, binds.name(s.key).search))).lower()


def caps(b: dict) -> list[str]:
    s = stroke(b)
    return [*s.mods, binds.name(s.key).cap]


def row_caps(actions: list[list[dict]]) -> tuple:
    """Return a row's key caps, with card.OR and card.TO between them.

    actions: for each thing that the row does, the shortcuts that do it.
    """
    out: list[str] = []
    for part in binds.parts([[stroke(b) for b in ways] for ways in actions])[:MOST_WAYS]:
        names = [binds.name(k).cap for k in part.keys]
        out += [card.OR] * bool(out) + [*part.mods] * (not part.again)
        out += [names[0], card.TO, names[-1]] if part.run else names
    return tuple(out)


def one_of(label: str, way: str) -> str:
    """Return the name of a member: Go to workspace 7, Swap with the window above, Volume · up."""
    if way.isdigit() and "a workspace" in label:
        return label.replace("a workspace", f"workspace {way}")
    for all_of, each in NAMED.items():
        if all_of in label and way in each:
            return label.replace(all_of, each[way])
    return f"{label} · {way}"


def rows(section: str, description: str, alike: list[dict]) -> list[card.Item]:
    """Return the row for the shortcuts of one description, and the rows of a family's members.

    Only typing shows a member's row. A row's data is its shortcut, or for a family its members'
    rows, which family() puts in a menu.
    """
    label = description[:1].upper() + description[1:]
    also = f"{section} {OLD_WORDS.get(description, '')}"
    actions = binds.alike(alike, lambda b: (b.get("dispatcher"), b.get("arg")))

    def row(name: str, ways: list[dict], under: str = "") -> card.Item:
        return card.Item(label=name, section=section, caps=row_caps([ways]), data=ways[0], under=under,
                         text=" ".join((name, also, *map(words, ways))).lower())
    if len(actions) == 1:
        return [row(label, alike)]
    members = [(one_of(label, arg if (arg or "").isdigit() else WAYS.get(stroke(ways[0]).key) or caps(ways[0])[-1]), ways)
               for (_, arg), ways in actions.items()]
    family = card.Item(label=label, section=section, caps=row_caps([*actions.values()]), more=True,
                       data=[row(name, ways) for name, ways in members], text=f"{label} {also} {'+'.join(stroke(alike[0]).mods)}".lower())
    return [family, *(row(name, ways, under=label) for name, ways in members)]


def menu(raw: str | None = None, names: tuple[str, str, str] | None = None) -> card.Menu:
    """Return the sheet as a menu, in the order and under the headings of binds.conf.

    raw: Hyprland's answer to j/binds, and names: the keyboard's layout (layout.now), if the caller
    has them. Otherwise this blocks for the requests.
    """
    try:
        there = [b for b in json.loads(hypr.request("j/binds") if raw is None else raw) if b.get("has_description")]
        found = layout.fit(there, layout.now() if names is None else names)
    except (OSError, ValueError) as e:
        print("keys: reading the binds:", repr(e), file=sys.stderr, flush=True)
        found = None
    empty = (("The shortcuts couldn't be read", "Close this, then press the key again.") if found is None else
             ("No shortcuts here", "The sheet lists the ones that have a description in Hyprland."))
    sec = sections()
    order = {s: i for i, s in enumerate(dict.fromkeys(sec.values()))}
    alike = binds.alike(found or [], lambda b: b["description"])
    named = sorted(alike, key=lambda d: order.get(sec.get(d, "more"), 99))       # sorted() keeps the file's order in a section
    return card.Menu(tag="CHEAT SHEET", items=[it for d in named for it in rows(sec.get(d, "more"), d, alike[d])], name="keys",
                     noun=("shortcut", "shortcuts"), hints=HINTS, width=720, fill=True, placeholder="What do you want to do?",
                     empty=empty, nomatch=("No shortcut for that", "The launcher finds things that have no key."))


def family(it: card.Item) -> card.Menu | None:
    """Return the menu that a family's row opens, or None for a row with one shortcut."""
    if not isinstance(it.data, list) or not isinstance(it.data[0], card.Item):
        return None
    return card.Menu(tag="CHEAT SHEET", items=it.data, name="keys-family", hints=(HINTS[0], *card.HINTS[1:]), width=720,
                     back=["menu", "keys"])


# These can go to a screen without a window. The `modal` watcher then leaves the focus there (_Stays in widgets/common/modal.py).
GOES = ("workspace", "focusmonitor")


def run_bind(b: dict, done=None) -> None:
    """Run a shortcut 0.12 s later, then call done(). For one with the mouse, say how to use it."""
    if b.get("mouse"):
        hold = "+".join(caps(b)[:-1])
        button = {"mouse:272": "left", "mouse:273": "right", "mouse:274": "middle"}.get(b["key"])
        try:
            subprocess.Popen(["notify-send", "-a", "Cheat sheet", "-h", "string:desktop-entry:digitalis", "--", "That one needs the mouse",
                              (f"Hold {hold} and drag" if hold else "Drag") + f" with the {button} button." if button else
                              f"Use {'+'.join(caps(b))}."],
                             env=_env.child_env(), cwd=HOME, stdin=subprocess.DEVNULL)
        except OSError as e:
            print("keys: notify-send:", repr(e), file=sys.stderr, flush=True)
        if done:
            done()
        return

    def dispatch() -> bool:
        try:
            hypr.request(f"dispatch {b['dispatcher']} {b.get('arg', '')}".rstrip())
        except OSError as e:                       # done() has to run, or the process stays, hidden
            print(f"keys: {b.get('dispatcher')}:", repr(e), file=sys.stderr, flush=True)
        if done:
            done()
        return False
    if b.get("dispatcher") in GOES:
        with contextlib.suppress(OSError):
            hypr.request("dispatch event digitalis:goes")
    # Wait until focus is back on the window that the shortcut is meant for.
    GLib.timeout_add(120, dispatch)


class Keys(Gtk.Application):
    """The sheet in a process of its own."""

    def __init__(self) -> None:
        super().__init__(application_id=None)
        self.connect("activate", self.build)

    def build(self, _app) -> None:
        _env.panel_theme()                   # the colours of menu.css
        sheet = menu()
        self.win = card.Window(self, "digitalis-keys", self.picked, self.close, plain="--window" in sys.argv,
                               back=lambda _step: self.win.show(sheet))
        self.win.show(sheet)
        resident.on_signal(signal.SIGTERM, self.close, stay=True)        # also for a second one
        resident.on_signal(signal.SIGUSR2, self.win.restyle, stay=True)     # a mode switch

    def close(self) -> None:
        """Hide the sheet, and quit once the keyboard is released (card.Window.hide).

        The PID file goes first: the next Super+/ has to open a new sheet, not close this one again.
        """
        drop_pid()
        self.win.hide(then=self.quit)

    def picked(self, it, _query, _shift) -> None:
        if more := family(it):
            self.win.show(more)
            return
        drop_pid()
        left = [2]                                 # the sheet hidden, and the shortcut run

        def one() -> None:
            left[0] -= 1
            if not left[0]:
                self.quit()
        modal.before_lock(it.data.get("arg") or "")
        self.win.hide(then=one)
        run_bind(it.data, one)


def log_errors() -> None:
    """Send stderr to RUN/keys.log, emptied first, unless it is a terminal."""
    try:
        if os.isatty(2):
            return
    except OSError:
        pass
    try:
        fd = os.open(RUN / "keys.log", os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
        os.dup2(fd, 2)                             # the file descriptor: GTK writes to it too
        os.close(fd)
    except OSError:
        pass


def only_one() -> int | None:
    """Take the lock for the only sheet and write the PID. Keep the result open until the end.

    None: another sheet has it, opened by the same key a moment ago. This press is then the second
    one, so that sheet gets SIGTERM.
    """
    # Not keys.lock: start_daemon() in lib/digitalis/proc.py holds that one and passes it down.
    fd = os.open(RUN / "keys.only", os.O_RDWR | os.O_CREAT | os.O_CLOEXEC, 0o644)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        os.close(fd)
        for _ in range(20):                        # its PID comes right after its lock
            try:
                pid = int((RUN / "keys.pid").read_text())
                # The number may belong to another program by now.
                if any("keys.py" in a for a in procs.argv(pid)):
                    os.kill(pid, signal.SIGTERM)
                    break
            except (OSError, ValueError):
                pass
            time.sleep(0.01)
        return None
    (RUN / "keys.pid").write_text(str(os.getpid()))
    return fd


def drop_pid() -> None:
    """Remove the PID file if it is this process's. The number can be used again."""
    pf = RUN / "keys.pid"
    try:
        if pf.read_text().strip() == str(os.getpid()):
            pf.unlink()
    except OSError:
        pass


def main() -> None:
    RUN.mkdir(parents=True, exist_ok=True, mode=0o700)
    if modal.refused():                            # never open over the password prompt
        return
    # A mode switch may signal as soon as there is a PID file. Ignore it until GTK has a handler.
    signal.signal(signal.SIGUSR2, signal.SIG_IGN)
    lock = only_one()
    if lock is None:
        return
    log_errors()
    # A SIGTERM can come before GTK is up. Remove the PID file then too.
    signal.signal(signal.SIGTERM, lambda *_: (drop_pid(), os._exit(0)))
    try:
        Keys().run([])
    finally:
        drop_pid()
        os.close(lock)


if __name__ == "__main__":
    main()
