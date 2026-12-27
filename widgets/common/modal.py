#!/usr/bin/python3
"""Keep the keys and the shortcuts with what is in front.

Hyprland runs its shortcuts before a layer gets a key, and can leave focus on a window that is out
of sight. sync() therefore sets a submap (modal, void or the default) and two window tags.

A layer holds the keyboard while it is mapped in EXCLUSIVE mode. A window has focus while it is
Hyprland's active window, which it can remain under such a layer. A holder is a process whose layer
holds the keyboard; it has a record in $XDG_RUNTIME_DIR/digitalis/modal.d.

    modal.py watch      sync on Hyprland's events until Hyprland ends (`digitalis modal`)
    modal.py [sync]     sync once and print the submap

How it works: docs/develop/keyboard-focus.md
Why: docs/decisions/0004-modal-submap.md and docs/decisions/0022-late-windows.md
"""
from __future__ import annotations

import atexit
import contextlib
import fcntl
import math
import os
import re
import select
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path

try:
    from common import env as _env
except ImportError:                     # run as a script: widgets/ is the package root
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from common import env as _env
from common import hypr as _hypr, procs, runfiles  # noqa: E402

RUN = _env.runtime_dir()
HOLDERS = RUN / "modal.d"
RELEASE = ".release"                    # notice: every holder closes (`digitalis modal release`)
OPENED = ".opened"                      # notice: the session was unlocked (lib/digitalis/lock.py)
SUBMAP, VOID = "modal", "void"
BACK = ".back"                          # the submap of the user's own that one of these came over
# From a key that locks until the lock screen has the keyboard. Only `digitalis lock` and
# config/hypr/scripts/lockkeys.sh end it; sync() leaves it alone.
LOCKING = "locking"
UNDER, BEHIND = "digitalis-under", "digitalis-behind"
BUSY = "busy"                           # sync() didn't get the lock in time
UNKNOWN = "?"                           # Hyprland didn't answer sync()
OWED = (SUBMAP, BUSY, UNKNOWN)          # after these, stray focus still has to be moved
THAW_CLASS = "digitalis-thaw"           # widgets/thaw's 10 ms window: it changes nothing in front
# WORKAROUND(hyprland 0.53, docs/decisions/0004-modal-submap.md): when a layer unmaps, the window
# under the pointer gets focus if the pointer moved within the last 0.5 s.
FOLLOW_S = 0.6
SETTLE_S = 0.05                         # for the frame with the new keyboard mode to reach Hyprland


# How long a release after a change of view waits for Hyprland to see ON_DEMAND. It sees it with a
# frame, and that took up to 0.9 s on a busy computer and on a virtual graphics card.
SEEN_S = 1.5


def hypr(command: str, timeout: float = 2.0) -> str:
    """Send one request and return the answer. More patient than hypr.request."""
    return _hypr.request(command, timeout)


def _batch(*requests: str) -> list:
    """Return the answers to several JSON requests, sent in one round trip."""
    return _hypr.answers(*requests, timeout=2.0)


_ME: tuple = (0, "")


def _me() -> str:
    global _ME
    if _ME[0] != os.getpid():
        _ME = (os.getpid(), f"{os.getpid()}.{procs.born('self')}")
    return _ME[1]


def _alive(token: str) -> bool:
    """Return whether the process that wrote this record still runs. PIDs are reused.

    A zombie doesn't count. Its layer's closelayer event can arrive before its parent reaps it.
    """
    pid, _, start = token.partition(".")
    f = procs.stat(pid) if pid.isdigit() else []
    return bool(f) and f[procs.BORN] == start and f[procs.STATE] not in ("Z", "X")


def _lock(f, seconds: float) -> bool:
    """Take the lock on the records, or return False after `seconds`.

    Always set a limit: the process that has the lock can be stopped, or waiting for Hyprland.
    """
    end = time.monotonic() + seconds
    while True:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except BlockingIOError:
            if time.monotonic() >= end:
                return False
            time.sleep(0.01)


def _front_window(mon: dict, clients: list, front) -> str | None:
    """Return the window that Hyprland would focus on a switch to workspace `front`, or None.

    The order is that of CMonitor::changeWorkspace: fullscreen, last focused there, under the
    pointer, last used.
    """
    there = [c for c in clients if (c.get("workspace") or {}).get("id") == front and c.get("mapped", True)
             and not c.get("hidden") and (c.get("class") or c.get("title")) and c.get("class") != THAW_CLASS]
    if not there:
        return None
    full = next((c["address"] for c in there if c.get("fullscreen")), None)
    if full:
        return full
    wss, cur = _batch("workspaces", "cursorpos")
    last = next((w.get("lastwindow") for w in wss if w.get("id") == front), None)
    if any(c["address"] == last for c in there):
        return last
    x, y = cur.get("x", -1), cur.get("y", -1)
    for c in sorted(there, key=lambda c: (not c.get("floating"), c.get("focusHistoryID", 0))):
        (cx, cy), (w, h) = c["at"], c["size"]
        if cx <= x < cx + w and cy <= y < cy + h:
            return c["address"]
    return min(there, key=lambda c: c.get("focusHistoryID", 1 << 30))["address"]


def _wanted(held: bool, dim: bool, refocus: bool = False) -> tuple[str, list[str], str | None]:
    """Return the submap, the commands that set the tags for what is in front, and a window to focus.

    Args:
        dim: Tag the window behind the holder, so that its border goes out.
        refocus: Name the window that is to get the focus if a hidden one has it. See LEFT_BEHIND.
    """
    mons, clients, act, fall = _batch("monitors", "clients", "activewindow", "getoption input:special_fallthrough")
    front = {m["id"]: (m.get("specialWorkspace") or {}).get("id") or (m.get("activeWorkspace") or {}).get("id") for m in mons}
    # Tag all workspaces of a screen with an open special workspace, not only the visible one.
    # Tagged after a switch, windows would slide in bright and then dim.
    covered = {m["id"] for m in mons if (m.get("specialWorkspace") or {}).get("id")}
    addr = act.get("address") if isinstance(act, dict) else None
    stale = bool(addr) and not act.get("pinned") and not fall.get("int") \
        and (act.get("workspace") or {}).get("id") != front.get(act.get("monitor"))
    cmds, to = [], None
    for c in clients:
        tags = {t.rstrip("*") for t in c.get("tags") or []}
        a = c["address"]
        under = c.get("mapped", True) and not c.get("pinned") and c.get("monitor") in covered \
            and ((c.get("workspace") or {}).get("id") or 0) > 0
        behind = dim and a == addr
        for tag, want in ((UNDER, under), (BEHIND, behind)):
            if want and tag not in tags:
                cmds.append(f"dispatch tagwindow +{tag} address:{a}")
            elif tag in tags and not want:
                cmds.append(f"dispatch tagwindow -{tag} address:{a}")
    if stale and refocus and not held:
        # Focus stayed on a hidden window. Move it to where a workspace switch would have put it.
        # With no window in front, leave it: the void submap absorbs the keys.
        m = next((m for m in mons if m["id"] == act.get("monitor")), None)
        to = _front_window(m, clients, front.get(m["id"])) if m else None
        stale = not to
    # An empty scratchpad or drop-down takes no key either, but Esc puts it away.
    over = next(((m.get("specialWorkspace") or {}).get("id") for m in mons if m.get("focused")), None)
    stale = stale or bool(over) and not any((c.get("workspace") or {}).get("id") == over for c in clients)
    return (SUBMAP if held else VOID if stale else "default"), cmds, to


# What a shortcut may do while the window with the focus is out of sight: nothing that acts on it.
FREE = frozenset(("exec", "execr", "workspace", "focusworkspaceoncurrentmonitor", "togglespecialworkspace", "focusmonitor",
                  "movecurrentworkspacetomonitor", "moveworkspacetomonitor", "swapactiveworkspaces", "renameworkspace",
                  "global", "pass", "dpms", "exit", "forcerendererreload"))
ON_WINDOW = re.compile(r"(?:dg\.sh|digitalis)\s+(?:close|snap|equalize|take)\b")
BITS = ((64, "SUPER"), (4, "CTRL"), (8, "ALT"), (1, "SHIFT"), (2, "CAPS"), (16, "MOD2"), (32, "MOD3"), (128, "MOD5"))
FLAGS = (("locked", "l"), ("release", "r"), ("longPress", "o"), ("repeat", "e"), ("non_consuming", "n"))


def _free(b: dict) -> bool:
    """Return whether a bind, as `hyprctl -j binds` has it, leaves the window with the focus alone."""
    arg = b.get("arg") or ""
    return (not b.get("mouse") and not b.get("catch_all") and bool(b.get("key") or b.get("keycode")) and b.get("dispatcher") in FREE
            and not ON_WINDOW.search(arg) and all(d in FREE for d in re.findall(r"\bhyprctl\b[^;&|]*?\bdispatch\s+([\w:]+)", arg)))


def _bind(b: dict, dispatcher: str, arg: str, flags: str) -> str:
    """Return the request for a bind on the keys of another one."""
    mods = " ".join(name for bit, name in BITS if b.get("modmask", 0) & bit)
    # A "#" would begin a comment, and Hyprland takes "##" for one that doesn't.
    return f"keyword bind{flags} {mods}, {b.get('key') or 'code:%d' % b['keycode']}, {dispatcher}, {arg.replace('#', '##')}"


def _universal(b: dict) -> bool:
    return str(b.get("submap_universal")).lower() == "true"


def _void_binds(binds: list[dict]) -> list[str]:
    """Return the requests that give the submap `void` the shortcuts it lacks, the user's own too.

    They are read from the live ones, so a key that was replaced or taken off is so in here as well.
    A reload drops them, and the next sync() brings them back. A universal bind needs no copy: it
    would run twice.
    """
    def line(b: dict) -> str:
        return _bind(b, b["dispatcher"], b.get("arg") or "", "".join(letter for field, letter in FLAGS if b.get(field)))
    there = {line(b) for b in binds if b.get("submap") == VOID}
    lacking = [line(b) for b in binds if not b.get("submap") and not _universal(b) and _free(b)]
    return [ln for ln in dict.fromkeys(lacking) if ln not in there]


LOCKS = re.compile(r"(?:\b(?:digitalis|dg\.sh)\s+(?:lock|sleep)|/lock\.sh(?:\s+bound)?|\bloginctl\s+lock-sessions?)\s*$")
LOCK_KEYS = "~/.config/hypr/scripts/lockkeys.sh"


def before_lock(command: str) -> None:
    """Enter LOCKING if this command locks. Call it before the layer that starts the command lets go of the keyboard."""
    if LOCKS.search(command):
        with contextlib.suppress(OSError):              # the command does it as well, later
            hypr(f"[[BATCH]]dispatch exec {LOCK_KEYS};dispatch submap {LOCKING}", 1.0)


def _lock_binds(binds: list[dict]) -> list[str]:
    """Return the requests that let a lock key of the user's own enter LOCKING with the key press, as Super+L does.

    The command does it as well, some 10 ms later. But when Hyprland has stood still, it reads all the
    keys that waited before it hears of that, and a password can be among them.
    """
    keys = lambda b: (b.get("submap"), b.get("modmask"), b.get("key"), b.get("keycode"), b.get("release"), b.get("longPress"))
    guarded = {keys(b) for b in binds if b.get("dispatcher") == "submap"}
    out = []
    for b in binds:
        if b.get("dispatcher") == "exec" and LOCKS.search(b.get("arg") or "") and not b.get("submap") and not b.get("catch_all") and keys(b) not in guarded:
            guarded.add(keys(b))
            # Without p: Hyprland doesn't tell which have it, and in an app that has the shortcuts for itself the guard alone would run.
            flags = "u" * _universal(b) + "r" * bool(b.get("release")) + "o" * bool(b.get("longPress"))
            out += [_bind(b, "exec", LOCK_KEYS, flags), _bind(b, "submap", LOCKING, flags)]     # the last: Hyprland looks no further
    return out


def _guard_lock_keys() -> None:
    with contextlib.suppress(ValueError):               # no answer: the command alone guards it
        if lacking := _lock_binds(_batch("binds")[0]):
            hypr("[[BATCH]]" + ";".join(lacking))


def _fill_void() -> None:
    """Bring the binds of `void` up to date. Call it before the submap is entered."""
    lacking = _void_binds(_batch("binds")[0])
    # In one request each time, so that nobody else's `keyword bind` lands in this submap. A batch
    # would cut a command at its ";", so such a one is sent alone.
    into, out = "keyword submap " + VOID, "keyword submap reset"
    if plain := [ln for ln in lacking if ";" not in ln]:
        hypr("[[BATCH]]" + ";".join([into, *plain, out]))
    if odd := [ln for ln in lacking if ";" in ln]:
        for request in (into, *odd, out):
            hypr(request)


def _record(holding: bool | None, covers: bool = False, since: int = 0, kind: str = "modal") -> None:
    """Write this process's record (True), remove it (False) or leave it alone (None).

    Line 1 is the process name, with "(covers)" if only covering windows hold the keyboard.
    Line 2 is the kind, modal or system, after the time it took the keyboard (time.monotonic_ns,
    which processes can compare). lib/digitalis/residents.py reads both lines.
    The rename keeps other processes from reading half a record.
    """
    mine = HOLDERS / _me()
    if holding is True:
        tmp = HOLDERS / f".{mine.name}.tmp"
        name = procs.name("self") + (" (covers)" if covers else "")
        tmp.write_text(f"{name}\n{since or time.monotonic_ns()} {kind}\n")
        os.replace(tmp, mine)
    elif holding is False:
        mine.unlink(missing_ok=True)


def _read(name: str) -> tuple[str, int, str] | None:
    """Return (name, since, kind) from a record, or None if there is none."""
    try:
        lines = (HOLDERS / name).read_text().splitlines()
        since, _, kind = (lines[1] if len(lines) > 1 else "0").partition(" ")
        return (lines[0] if lines else "", int(since), kind or "modal")
    except (OSError, ValueError):
        return None


def _others() -> list[tuple[str, int, str]]:
    """Return the records of the other processes that hold the keyboard."""
    out = []
    try:
        names = [f.name for f in HOLDERS.iterdir()]
    except OSError:
        return out
    for n in names:
        if n.startswith(".") or n == _me() or not _alive(n):
            continue
        if (got := _read(n)) is not None:
            out.append(got)
    return out


def held_elsewhere() -> bool:
    """Return whether another process holds the keyboard. Hover panels stay closed then."""
    return bool(_others())


def refused() -> bool:
    """Return whether a system layer (the password prompt) holds the keyboard.

    Ask this before opening a layer.
    """
    return any(kind == "system" for _n, _s, kind in _others())


def _own_submap(now: str = "default") -> list[str]:
    """Note the user's submap that is left, "default" for none. Return the command that goes back to the one noted before."""
    try:
        was = (HOLDERS / BACK).read_text()
    except OSError:
        was = ""
    if now != "default":
        (HOLDERS / BACK).write_text(now)
    elif was:
        (HOLDERS / BACK).unlink(missing_ok=True)
    return [f"dispatch submap {was}"] if was else []


def sync(holding: bool | None = None, wait: float = 2.0, covers: bool = False, refocus: bool = False) -> str:
    """Set the submap and the tags from all records and Hyprland's state.

    Blocks for up to `wait`, then up to 2 s for each of 2 to 4 requests. Widgets use _Syncer.
    `holding` and `covers` go to _record() first, `refocus` to _wanted().

    Returns:
        The submap, BUSY without the lock, or UNKNOWN if Hyprland didn't answer. The record is
        written in each case.
    """
    HOLDERS.mkdir(parents=True, exist_ok=True, mode=0o700)
    with open(HOLDERS / ".lock", "a") as lock:
        if not _lock(lock, wait):
            _record(holding, covers)
            return BUSY
        _record(holding, covers)
        held = dim = False
        for f in HOLDERS.iterdir():
            if f.name.startswith("."):
                continue
            if _alive(f.name):
                held = True
                try:
                    dim = dim or "(covers)" not in f.read_text()
                except OSError:
                    dim = True
            else:
                f.unlink(missing_ok=True)
        try:
            want, cmds, to = _wanted(held, dim, refocus)
            now = hypr("submap").strip()
            if want == VOID and now != LOCKING:
                _fill_void()
            # A submap of the user's own stays while nothing here needs another, and comes back after it.
            if want != now and now != LOCKING:
                if want == "default" and now in (SUBMAP, VOID):
                    cmds += ["dispatch submap reset", *_own_submap()]     # reset first: a reload may have dropped theirs
                elif want != "default":
                    if now not in (SUBMAP, VOID):
                        _own_submap(now)
                    cmds.append(f"dispatch submap {want}")
            if cmds:
                hypr("[[BATCH]]" + ";".join(cmds))
            if to:                                   # a switch made since _wanted() looked stays
                focus_in_front(to)
            return want
        except (OSError, ValueError, KeyError, TypeError) as e:
            print(f"modal: Hyprland: {e!r}", file=sys.stderr, flush=True)
            return UNKNOWN


# ── in a widget ──────────────────────────────────────────────────────────────────────────────
_modes: dict = {}          # window -> its keyboard mode
_covering: set = set()     # windows given covers=True
_closers: dict = {}        # window -> its close function
_system: set = set()       # windows given system=True
_stay: set = set()         # windows given front=False
_inert: set = set()        # mapped windows without pointer input
_letting: dict = {}        # window -> number of its latest let_go()
_moved: dict = {}          # window -> time.monotonic() of the pointer's last move
_active: dict = {}         # window -> time.monotonic() when it last got the keys
_at: dict = {}             # window -> the pointer's last position on it
_held = (False, False)     # (holding, only covering windows), as last recorded
_since = 0                 # when this process took the keyboard (time.monotonic_ns)
_turn = 0
_watch = None              # the file monitor on HOLDERS; False if it failed


class _Syncer:
    """Runs sync() for a widget on a thread of its own, so that a slow Hyprland can't stop drawing.

    Only the last request counts. One that got no lock, or no answer from Hyprland, is repeated.
    Otherwise a layer has the keys, and the shortcuts still act on the windows behind it.
    """

    def __init__(self) -> None:
        self.cv = threading.Condition()
        self.pending = False
        self.thread: threading.Thread | None = None

    def request(self) -> None:
        with self.cv:
            self.pending = True
            if self.thread is None:
                self.thread = threading.Thread(target=self.run, daemon=True, name="modal-sync")
                self.thread.start()
            self.cv.notify()

    def run(self) -> None:
        again = None                           # s until the last one is repeated
        while True:
            with self.cv:
                self.cv.wait_for(lambda: self.pending, again)
                self.pending = False
            try:
                got = sync(wait=0.5)
            except OSError as e:
                print(f"modal: {e!r}", file=sys.stderr, flush=True)
                got = None
            # The record is written, but the submap isn't set yet.
            if got == BUSY:
                again = 0.1
            elif got == UNKNOWN and not _hypr.gone():
                again = min(2.0, 2 * (again or 0.05))
            else:
                again = None


_syncer = _Syncer()


def _fronts() -> tuple[dict, str | None]:
    """Return {screen: (special workspace or 0, workspace)} and the focused screen."""
    mons = _hypr.answers("monitors")[0]
    return ({m.get("name"): ((m.get("specialWorkspace") or {}).get("id") or 0, (m.get("activeWorkspace") or {}).get("id"))
             for m in mons}, next((m.get("name") for m in mons if m.get("focused")), None))


class _Front(threading.Thread):
    """Watches one hold of the keyboard for a change of what the holder's screen shows.

    It has its own thread and event connection for as long as the hold lasts. Each hold has its own
    object, so a thread that ends late can't change what the next hold knows.
    """
    EVENTS = (b"workspacev2>>", b"activespecialv2>>", b"moveworkspacev2>>", b"monitorremovedv2>>")
    ESCAPE = b"custom>>digitalis:escape"

    def __init__(self, mon: str | None) -> None:
        super().__init__(daemon=True, name="modal-front")
        self.mon = mon
        self.on: str | None = None             # the screen with the focus, last as it let go
        self.moved = False                     # the view changed during this hold: let_go() needs to know
        self.over = False
        self.ev: _hypr.Events | None = None
        with contextlib.suppress(OSError):     # now, not on the thread: the submap must come later
            self.ev = _hypr.Events()
        self.start()

    def stop(self) -> None:
        self.over = True                           # first: follow() reads it after it sets self.ev
        if (ev := self.ev) is not None:
            ev.stop()

    def run(self) -> None:
        start: list = []                           # what the screen showed when the hold began
        pause = 0.1
        while not self.over:
            try:
                self.follow(start)
                if not self.over:
                    self.moved = True
                    from gi.repository import GLib
                    GLib.idle_add(_front_moved, self)
                return
            except (OSError, ValueError, AttributeError, TypeError) as e:
                if self.over:
                    return
                print(f"modal: events: {e!r}", file=sys.stderr, flush=True)
            if _hypr.gone():
                return
            time.sleep(pause)
            pause = min(2.0, pause * 2)

    def follow(self, start: list) -> None:
        """Return when the screen shows something new or the hold ends.

        Raises OSError if the connection drops. The next call then finds what was missed.
        """
        ev = self.ev
        if ev is None:
            self.ev = ev = _hypr.Events()
        try:
            if self.over:
                return
            fronts, focused = _fronts()            # after connecting, so that no change is missed
            self.mon, self.on = self.mon or focused, focused
            if not start:
                start.append(fronts.get(self.mon))
            while fronts.get(self.mon) == start[0]:
                while not any(ln.startswith(self.EVENTS) for ln in self.lines(ev)):
                    pass
                fronts = _fronts()[0]
        finally:
            self.ev = None
            ev.close()

    def lines(self, ev: _hypr.Events) -> list[bytes]:
        """Return the next events. An Escape among them closes a holder that doesn't get the keys yet."""
        got = list(ev.lines())
        for ln in got:
            if ln.startswith(b"focusedmonv2>>") and not self.over:
                self.on = ln[14:].rpartition(b",")[0].decode(errors="replace")
        if any(ln.startswith(self.ESCAPE) for ln in got):
            from gi.repository import GLib
            GLib.idle_add(_early_escape, self, time.monotonic())
        return got


_front: _Front | None = None                       # the present hold, or the last one


_handing_over = False


def _holding() -> list:
    from gi.repository import Gtk4LayerShell as LayerShell
    return [w for w, m in _modes.items() if w.get_mapped() and m == LayerShell.KeyboardMode.EXCLUSIVE]


def _give_way(why: str) -> None:
    """Close this process's layers that hold the keyboard, each as Esc would.

    why: "newer" (another process took the keyboard), "moved" (its screen shows something else),
    "escape" (pressed before the layer had the keys) or "release" (Super+Ctrl+Escape, which closes
    system layers too).
    """
    from gi.repository import GLib
    for w in _holding():
        cb = _closers.get(w)
        if cb is None or (w in _system and why != "release") or (w in _stay and why == "moved"):
            continue
        print(f"modal: {why}: closing", file=sys.stderr, flush=True)
        GLib.idle_add(_close, cb, why == "newer")


def _close(cb: Callable, handing_over: bool) -> bool:
    global _handing_over
    _handing_over = handing_over
    try:
        cb()
    finally:
        _handing_over = False
    return False


def handing_over() -> bool:
    """Return whether a window's `close` is running because another card opens.

    That one dims the screen too. If this one's dimming went at once, the screen would flash between them.
    """
    return _handing_over


def _front_moved(hold: _Front) -> bool:
    if not hold.over and _held[0]:
        _give_way("moved")
    return False


def _early_escape(hold: _Front, pressed: float) -> bool:
    """Close a holder whose layer got no keys when Escape was pressed: the window behind had it."""
    if not hold.over and _held[0] and not any(w.is_active() and _active.get(w, 0.0) <= pressed for w in _holding()):
        _give_way("escape")
    return False


def _take_back() -> None:
    """Take the keyboard again after an unlock, for layers that hold it but don't get the keys.

    Don't use keyboard() here: _modes, the record and the submap have to stay as they are.
    """
    # WORKAROUND(hyprland 0.53, docs/decisions/0004-modal-submap.md): after an unlock, only a layer
    # under the pointer gets the keyboard back. One that becomes EXCLUSIVE anew gets it in any case.
    from gi.repository import Gtk4LayerShell as LayerShell
    for w in _holding():
        if w.is_active():
            continue

        def again(w=w) -> bool:
            if w in _holding():                    # not released meanwhile
                LayerShell.set_keyboard_mode(w, LayerShell.KeyboardMode.EXCLUSIVE)
                w.queue_draw()
            return False
        LayerShell.set_keyboard_mode(w, LayerShell.KeyboardMode.ON_DEMAND)
        w.queue_draw()
        after_frame(w, again)


def _on_holders(_mon, f, _other, event) -> None:
    """Handle a new file in HOLDERS: a notice, or a process that took the keyboard later."""
    from gi.repository import Gio
    if event != Gio.FileMonitorEvent.CREATED:
        return
    name = f.get_basename() or ""
    if name == RELEASE:
        _give_way("release")
    elif name == OPENED:
        _take_back()
    elif _held[0] and not name.startswith(".") and name != _me():
        got = _read(name)
        if got is not None and got[1] > _since and _alive(name):
            _give_way("newer")


def _watch_holders() -> None:
    """Watch HOLDERS for other holders and notices.

    Without inotify (128 instances for each user by default) the widget works, but doesn't give way.
    Don't retry: GIO keeps its first answer for the life of the process.
    """
    global _watch
    if _watch is None:
        from gi.repository import Gio, GLib
        try:
            HOLDERS.mkdir(parents=True, exist_ok=True, mode=0o700)
            _watch = Gio.File.new_for_path(str(HOLDERS)).monitor_directory(Gio.FileMonitorFlags.NONE, None)
        except (GLib.Error, OSError) as e:
            print(f"modal: can't watch {HOLDERS}: {e}", file=sys.stderr, flush=True)
            _watch = False
            return
        _watch.connect("changed", _on_holders)


def _update(*_a) -> None:
    """Record whether this process holds the keyboard now, and request a sync.

    The record is written here and not on the sync thread, so that an older holder closes at once.
    """
    global _held, _since, _front
    holding = _holding()
    now = (bool(holding), bool(holding) and all(w in _covering for w in holding))
    if now == _held:
        return
    took = now[0] and not _held[0]
    _held = now
    if took:                                       # before the record, which others answer with the submap
        from gi.repository import Gtk4LayerShell as LayerShell
        mon = LayerShell.get_monitor(holding[0])
        _front = _Front(mon.get_connector() if mon is not None else None)
    try:
        if now[0]:
            if took:
                _since = time.monotonic_ns()
            _record(True, now[1], _since, "system" if any(w in _system for w in holding) else "modal")
        else:
            _record(False)
    except OSError as e:
        print(f"modal: {HOLDERS}: {e!r}", file=sys.stderr, flush=True)
    if not now[0] and _front is not None:
        _front.stop()
    _syncer.request()


def _super_combo(_c, keyval, _code, state) -> bool:
    """Consume a Super combination that got to the layer. A GTK text field would type its letter."""
    from gi.repository import Gdk
    return bool(state & Gdk.ModifierType.SUPER_MASK) and keyval not in (Gdk.KEY_Super_L, Gdk.KEY_Super_R)


def _input(win, on: bool) -> None:
    """Let the whole surface take pointer input, or none of it."""
    surf = win.get_surface()
    if surf is None:
        return
    try:
        import cairo
        surf.set_input_region(cairo.Region(cairo.RectangleInt(0, 0, 1 << 15, 1 << 15) if on else cairo.RectangleInt(0, 0, 0, 0)))
    except (ImportError, TypeError, ValueError) as e:      # without pycairo, the hidden layer takes clicks
        print(f"modal: input region: {e!r}", file=sys.stderr, flush=True)


def inert(win) -> None:
    """Take pointer input away from a mapped window until it holds the keyboard again."""
    _inert.add(win)
    _input(win, False)


def keyboard(win, mode, covers: bool = False, close=None, *, system: bool = False, front: bool = True) -> None:
    """Set the keyboard mode of a layer that can be EXCLUSIVE. The submap follows a moment later.

    Use this and never Gtk4LayerShell.set_keyboard_mode, or the shortcuts still act on windows.

    Args:
        covers: The window shows a picture of the screen, so the border behind it stays lit.
        close: Closes the window as Esc would. Without it, the window never gives way.
        system: Give way only to Super+Ctrl+Escape, and make refused() true for other widgets.
        front: False if the window handles a change of workspace itself.
    """
    from gi.repository import Gtk4LayerShell as LayerShell
    if not _modes:
        _syncer.request()              # at a widget's start: remove the records of dead processes
    if close is not None:
        _closers[win] = close
        _watch_holders()
    if system:
        _system.add(win)
    if not front:
        _stay.add(win)
    if mode == LayerShell.KeyboardMode.EXCLUSIVE:
        _letting.pop(win, None)                    # cancels a let_go() under way
        if win in _inert:
            _inert.discard(win)
            _input(win, True)
    LayerShell.set_keyboard_mode(win, mode)
    if win not in _modes:
        from gi.repository import Gtk
        keys = Gtk.EventControllerKey()            # before the window's own and its text fields'
        keys.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        keys.connect("key-pressed", _super_combo)
        win.add_controller(keys)
        motion = Gtk.EventControllerMotion()       # for rest_s()
        motion.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        motion.connect("enter", lambda c, x, y: _at.__setitem__(c.get_widget(), (x, y)))
        motion.connect("motion", _pointer_moved)
        win.add_controller(motion)
        # GTK's inspector (Ctrl+Shift+I or D) asks first, in a window that would stay on the
        # desktop. Refuse it.
        win.connect("enable-debugging", lambda w, _t: w.stop_emission_by_name("enable-debugging") or True)
        win.connect("notify::is-active", lambda w, _p: _active.__setitem__(w, time.monotonic()) if w.is_active() else None)
        win.connect("map", _update)
        win.connect("unmap", _update)
        win.connect("destroy", lambda w: (_modes.pop(w, None), _closers.pop(w, None), _letting.pop(w, None), _active.pop(w, None),
                                          _moved.pop(w, None), _at.pop(w, None), _covering.discard(w), _inert.discard(w),
                                          _system.discard(w), _stay.discard(w), _update()))
    _modes[win] = mode
    (_covering.add if covers else _covering.discard)(win)
    _update()


def _pointer_moved(c, x: float, y: float) -> None:
    """Note when the pointer last moved over a window. Ignore an event at the same position.

    GTK repeats the position when something changes under a resting pointer, and Hyprland sends one
    when a surface maps. Hyprland doesn't count those as moves, and they would delay the unmap.
    """
    w = c.get_widget()
    if _at.get(w) != (x, y):
        _at[w] = (x, y)
        _moved[w] = time.monotonic()


def rest_s(win) -> float:
    """Return how many seconds a window must stay mapped after its release. See FOLLOW_S."""
    return max(0.0, _moved.get(win, 0.0) + FOLLOW_S - time.monotonic())


def _in_sight(win: dict, mons: list) -> bool:
    """Return whether a window is on the workspace in front on its screen, or pinned."""
    m = next((m for m in mons if m["id"] == win.get("monitor")), {})
    front = (m.get("specialWorkspace") or {}).get("id") or (m.get("activeWorkspace") or {}).get("id")
    return bool(win.get("pinned")) or front is not None and (win.get("workspace") or {}).get("id") == front


def focus_is_right(act: dict, mons: list) -> bool:
    """Return whether the window with the focus can keep it after a layer has let go of the keyboard.

    It is in sight, on the screen with the focus or on the one that had it as the layer let go. Hyprland can have
    focused the pointer's screen meanwhile. See _Stays.
    """
    m = next((m for m in mons if m["id"] == act.get("monitor")), {})
    return _in_sight(act, mons) and (act.get("pinned") or m.get("focused") or _front is not None and m.get("name") == _front.on)


def _target() -> str | None:
    """Return the window to focus on the focused screen, or None to leave focus alone.

    Not on the closing layer's screen: the user may have gone to another one meanwhile.
    """
    mons, act, clients = _batch("monitors", "activewindow", "clients")
    m = next((x for x in mons if x.get("focused")), None)
    if not m:
        return None
    if isinstance(act, dict) and act.get("address") and focus_is_right(act, mons):
        return None
    front = (m.get("specialWorkspace") or {}).get("id") or (m.get("activeWorkspace") or {}).get("id")
    return _front_window(m, clients, front)


def focus_in_front(addr: str) -> None:
    """Focus a window, but leave every screen showing what it shows. Blocks for up to 12 s.

    Focusing a window on a hidden workspace shows that workspace. A switch made after the window
    was chosen would be undone.
    """
    # One request, so that nothing can happen between the two looks and the focus. Hyprland does it even if
    # nobody waits for the answer. So wait for longer than it stands still, or the view stays changed.
    was, now = _hypr.ask("j/monitors", f"dispatch focuswindow address:{addr}", "j/monitors", timeout=10.0)
    after, cmds = {m["name"]: m for m in now}, []
    for m in was:
        (ws, ws2), (sp, sp2) = ((m[k], after.get(m["name"], m)[k]) for k in ("activeWorkspace", "specialWorkspace"))
        # A named workspace has a negative ID, which the dispatcher would take for a step back.
        if ws["id"] != ws2["id"]:
            cmds.append(f"dispatch workspace {ws['id'] if ws['id'] > 0 else 'name:' + ws['name']}")
        if sp["id"] != sp2["id"]:                  # shows a hidden one, hides a visible one
            cmds.append(f"dispatch togglespecialworkspace {(sp['name'] or sp2['name']).removeprefix('special:')}")
    on, on2 = (next((m["name"] for m in mons if m["focused"]), None) for mons in (was, now))
    if on and on != on2:
        cmds.append(f"dispatch focusmonitor {on}")
    if cmds:
        hypr("[[BATCH]]" + ";".join(cmds))


def view_moved() -> bool:
    """Return whether the screen shows something else than when this process took the keyboard."""
    return _front is not None and _front.moved


def focus_until(target: Callable[[], str | None], still: Callable[[], bool] = lambda: True) -> None:
    """Focus the window that target() names until it names none, for up to SEEN_S. Blocks.

    Hyprland refuses the focus until it has seen ON_DEMAND. target() chooses again each time, because
    the user may have switched again. Stops early if still() is false. The time in which Hyprland
    stands still and answers nothing doesn't count, because it sees no frame then either.
    """
    end = time.monotonic() + SEEN_S
    while time.monotonic() < end and still():
        time.sleep(0.02)
        try:
            if not (want := target()):
                break
            focus_in_front(want)
        except OSError:
            if _hypr.gone():
                raise
            end = time.monotonic() + SEEN_S


def let_go(win, done=None, moved: bool = False) -> None:
    """Release the keyboard for a closing window, then call done() on the main loop.

    Call it with the window invisible but mapped, and unmap it in done(). That comes once the frame
    is out and a pointer that moved over the window has rested. keyboard(EXCLUSIVE) cancels both.

    Args:
        moved: The caller knows that the view changed. _front may not know it yet.
    """
    from gi.repository import GLib
    from gi.repository import Gtk4LayerShell as LayerShell
    global _turn
    _turn += 1
    turn = _letting[win] = _turn
    moved = (moved or view_moved()) and win in _holding()

    def finish() -> bool:
        if _letting.get(win) == turn:
            del _letting[win]
            if done is not None:
                done()
        return False

    def settle() -> bool:
        if _letting.get(win) != turn:
            return False
        LayerShell.set_keyboard_mode(win, LayerShell.KeyboardMode.NONE)    # first: the keyboard is free if the rest fails
        _modes[win] = LayerShell.KeyboardMode.NONE
        _update()
        win.queue_draw()                           # the mode goes out with a frame
        GLib.timeout_add(int(max(SETTLE_S, rest_s(win)) * 1000), finish)
        return False

    # WORKAROUND(hyprland 0.53, docs/decisions/0004-modal-submap.md): on a change from EXCLUSIVE to
    # NONE, Hyprland can focus its previous window and show that window's workspace. Go through
    # ON_DEMAND, with a frame for each mode. An empty input region alone doesn't help: GTK doesn't
    # commit it for an invisible window.
    inert(win)
    LayerShell.set_keyboard_mode(win, LayerShell.KeyboardMode.ON_DEMAND)
    _modes[win] = LayerShell.KeyboardMode.ON_DEMAND
    _update()
    win.queue_draw()
    if not moved:
        after_frame(win, settle)
        return
    # The view changed during the hold, but Hyprland kept focus on the old window. Focus the window
    # in front while the mode is ON_DEMAND, or NONE would bring the old workspace back.
    due = [2]                                      # settle() waits for the frame and for this focus

    def ready(*_a) -> bool:
        due[0] -= 1
        if due[0] == 0:
            settle()
        return False
    after_seen(win, ready)

    def work() -> None:
        try:
            focus_until(_target, lambda: _letting.get(win) == turn)
        except Exception as e:  # noqa: BLE001  the release must go on whatever fails
            print(f"modal: handing back: {e!r}", file=sys.stderr, flush=True)
        finally:
            GLib.idle_add(ready)
    threading.Thread(target=work, daemon=True, name="modal-let-go").start()


def after_seen(win, fn) -> None:
    """Call fn() once Hyprland has shown a frame with the window's present mode, or after SEEN_S.

    The first paint can belong to the frame that was under way, and the second one takes the mode out.
    GTK paints a third time only when Hyprland has shown the second.
    """
    win.queue_draw()
    after_frame(win, fn, int(SEEN_S * 1000), paints=3)


def after_frame(win, fn, wait_ms: int = 100, paints: int = 2) -> None:
    """Call fn() on the main loop once a whole new frame of the window is out, or after wait_ms.

    Wait for two paints: the first can belong to the frame that was under way.
    """
    from gi.repository import GLib
    clock, st = win.get_frame_clock(), {"frames": 0, "done": False, "id": 0}

    def fire() -> bool:
        if not st["done"]:
            st["done"] = True
            if st["id"]:
                clock.disconnect(st["id"])
            GLib.idle_add(fn)
        return False

    def painted(_clock) -> None:
        st["frames"] += 1
        if st["frames"] >= paints:
            fire()
        else:
            win.queue_draw()                       # asks for a frame even if nothing changed
    if clock is not None:
        st["id"] = clock.connect("after-paint", painted)
    GLib.timeout_add(wait_ms, fire)


def _bye() -> None:
    """Remove this process's record at exit. The sync thread may not get to it."""
    if _held[0] or _syncer.pending or (HOLDERS / _me()).exists():
        try:
            sync(False, wait=0.5)
        except OSError:
            pass


atexit.register(_bye)


# ── the watcher ──────────────────────────────────────────────────────────────────────────────
# The events that can change what is in front. A holder that dies closes its layer. The custom
# event comes from guard.conf, for each key that the void submap absorbs.
EVENTS = (b"closelayer>>", b"configreloaded>>", b"activespecialv2>>", b"workspacev2>>", b"activewindowv2>>",
          b"openwindow>>", b"closewindow>>", b"movewindowv2>>", b"focusedmonv2>>", b"monitoraddedv2>>",
          b"monitorremovedv2>>", b"pin>>", b"custom>>digitalis:modal-sync")

# The layers that take the keyboard. The overview is left out: it focuses a window of its own choice.
TAKERS = tuple(b"digitalis-" + n for n in (b"menu", b"keys", b"quick", b"hud", b"snap", b"auth"))

# WORKAROUND(hyprland 0.53, docs/decisions/0004-modal-submap.md): when a special workspace is
# put away or a screen goes, focus can stay on a window that is out of sight. Typed keys then
# reach nothing until the pointer moves.
LEFT_BEHIND = (b"activespecialv2>>", b"monitorremovedv2>>")

# A window that opened on a special workspace this shortly before it was put away wasn't seen there.
LATE_GRACE_S = 0.15
# A launch belongs to a special workspace that was visible from this long before it to this long
# after it. A wrapper can start the app late, and the watcher can hear of the workspace late.
LATE_BEFORE_S, LATE_AFTER_S = 0.5, 0.3
LATE_KEEP = ("digitalis.dropdown", THAW_CLASS)   # they belong where they open
_TICK = os.sysconf("SC_CLK_TCK")


def _boot() -> float:
    """Return CLOCK_BOOTTIME, the clock of a process's start time in /proc."""
    return time.clock_gettime(time.CLOCK_BOOTTIME)


def _launched(pid: int) -> float | None:
    """Return when Hyprland launched the app that `pid` belongs to (_boot's clock), or None.

    Hyprland gives a launch a token in the environment, and child processes inherit it. The first
    process with the same token started with the launch. None: no token, so the launch didn't
    choose the window's workspace.
    """
    born, token = None, None
    while pid > 1:
        try:
            env = Path(f"/proc/{pid}/environ").read_bytes().split(b"\0")
        except OSError:
            break
        mine = next((e for e in env if e.startswith(b"HL_INITIAL_WORKSPACE_TOKEN=")), None)
        if mine is None or token not in (None, mine):
            break
        if not (f := procs.stat(pid)):
            break
        token, born, pid = mine, int(f[procs.BORN]) / _TICK, int(f[procs.PARENT])
    return born


def _still(command: str, warps) -> list[str]:
    """Return the commands that do this one and leave the pointer alone. warps: cursor:no_warps as it is.

    focuswindow and focusmonitor alone take the pointer along.
    """
    nw = int(warps.get("int", 0)) if isinstance(warps, dict) else 0
    return ["keyword cursor:no_warps 1", f"dispatch {command}", f"keyword cursor:no_warps {nw}"]


class _Under:
    """Focuses a window that opened under one of TAKERS, once that layer has closed.

    Not if another window got focus meanwhile, as one that was picked in a menu does.
    """
    # WORKAROUND(hyprland 0.53, docs/decisions/0004-modal-submap.md): a window that opens while a layer
    # has the keyboard, or is just giving it back, gets no focus, and nothing gives it any later.

    def __init__(self, active: str) -> None:
        self.active = active.removeprefix("0x").encode()     # the window with focus
        self.up = 0                              # how many of TAKERS are mapped
        self.new = b""                           # the last window that opened under them
        self.due = False

    def line(self, ln: bytes) -> None:
        word, _, arg = ln.partition(b">>")
        if word == b"openlayer" and arg in TAKERS:
            self.up += 1
        elif word == b"closelayer" and arg in TAKERS:
            self.up = max(0, self.up - 1)
            self.due = not self.up and bool(self.new)
        elif word == b"openwindow" and self.up and arg.split(b",", 3)[2:3] != [THAW_CLASS.encode()]:
            self.new = arg.split(b",", 1)[0]
        elif word == b"closewindow" and arg == self.new:
            self.new, self.due = b"", False
        elif word == b"activewindowv2" and arg and arg != self.active:
            self.active, self.new, self.due = arg, b"", False

    def act(self) -> None:
        """Focus the window that is due. Call it after each burst. It stays due if Hyprland doesn't answer."""
        if not self.due:
            return
        mons, clients, warps = _batch("monitors", "clients", "getoption cursor:no_warps")
        self.due, new, self.new = False, "0x" + self.new.decode(), b""
        front = next(((m.get("specialWorkspace") or {}).get("id") or m["activeWorkspace"]["id"] for m in mons if m.get("focused")), None)
        there = [c for c in clients if c["workspace"]["id"] == front]
        c = next((c for c in there if c["address"] == new), None)
        # Not a floating X11 window, which can be a tooltip or a menu, and nothing over a full screen.
        if c and not (c.get("xwayland") and c.get("floating")) and not any(o.get("fullscreen") for o in there):
            hypr("[[BATCH]]" + ";".join(_still(f"focuswindow address:{new}", warps)))


class _Stays:
    """Keeps the focus on the screen of the window that has the keys, when only Hyprland moved it to the pointer's screen."""
    # WORKAROUND(hyprland 0.53, docs/develop/keyboard-focus.md): when a layer closes or lets go of the keyboard,
    # Hyprland acts as if the mouse had moved (LayerSurface.cpp, onUnmap), and focuses the screen with the
    # pointer. The window keeps the keys, but the next shortcut and the next window go to the other screen.
    # A person who goes to an empty screen leaves the same events, but mostly the pointer has moved, by hand or
    # with the shortcut. It can rest there already, so the focus goes back only after a layer's end.

    NEXT_S = 1.5                                 # at most from that end to such a focus, mostly 0.5 s

    def __init__(self) -> None:
        self.rest: dict | None = None            # where the pointer was when the focus was last right
        self.due = True
        # When a layer last closed or let go of the keyboard: inf while one holds it.
        self.ended = -math.inf
        # When the cheat sheet last said that its shortcut goes to a workspace. One that is in sight already has no event.
        self.goes = -math.inf
        self.after = False                       # whether to give the next focus back

    def line(self, ln: bytes, now: float) -> None:
        if ln.startswith(b"focusedmonv2>>"):
            self.due, self.after = True, now < self.ended + self.NEXT_S and now >= self.goes + self.NEXT_S
        elif ln.startswith(b"closelayer>>"):
            self.ended = max(self.ended, now)
        elif ln.startswith(b"workspacev2>>"):
            self.ended = self.goes = -math.inf   # somebody goes to a workspace
        elif ln == b"custom>>digitalis:goes":
            self.goes = now
        elif ln == b"submap>>" + SUBMAP.encode():
            self.ended = math.inf
        elif ln.startswith(b"submap>>") and self.ended == math.inf:
            self.ended = now

    def act(self) -> None:
        """Give the focus back if a layer closed and the pointer hasn't moved. Call it after each burst. It stays due if Hyprland doesn't answer.

        The order of the events doesn't tell: on a busy computer, the submap changes only after the layer has let go.
        """
        if not self.due:
            return
        mons, act, at, lock, warps = _batch("monitors", "activewindow", "cursorpos", "locked", "getoption cursor:no_warps")
        self.due = False
        home = next((m for m in mons if m["id"] == act.get("monitor")), None)
        if lock.get("locked"):
            return                               # the lock screen has the keys, wherever Hyprland put it
        if home is None or home["focused"]:
            # Also after a shortcut to the other screen: that focuses a window there, or none.
            self.rest = at
        elif at == self.rest and self.after and _in_sight(act, mons):
            hypr("[[BATCH]]" + ";".join(_still(f"focusmonitor {home['name']}", warps)))
        else:
            self.rest = None


def _placed(sp: str) -> bool:
    """Return whether a line of the user's own puts windows on that special workspace."""
    def text(file: Path, deep: int = 4) -> str:
        try:
            said = re.sub(r"(?<!#)#(?!#).*", "", file.read_text(errors="replace"))
        except OSError:
            return ""
        for name in re.findall(r"^\s*source\s*=\s*(.*\S)", said, re.M) if deep else ():
            path = file.parent / os.path.expanduser(name)
            for f in path.parent.glob(path.name) if path.name else ():
                said += "\n" + text(f, deep - 1)
        return said
    conf = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "hypr/local.conf"
    return bool(re.search(rf"\bworkspace[\s=]+{re.escape(sp)}(?![\w-])", re.sub(r"(?m)^\s*bind.*togglespecialworkspace.*$", "", text(conf))))


class _Late:
    """Brings a window in front if it opened on a special workspace that was put away meanwhile.

    A window that was sent there stays, and all do where a rule of the user's own names the workspace. The event order tells when a
    special workspace was visible. Hyprland's later answer can't, because the window and the
    put-away arrive in one burst.
    """
    # WORKAROUND(hyprland 0.53, docs/decisions/0022-late-windows.md): Hyprland opens a window on the
    # workspace that was in front at the launch, even if that has been hidden since.

    def __init__(self, mons: list) -> None:
        self.shown = {m["name"]: (m.get("specialWorkspace") or {}).get("name") or "" for m in mons}
        self.spans: dict[str, list] = {}         # special workspace -> [[visible since, until or None]]
        for name in self.shown.values():
            if name:
                self.spans[name] = [[float("-inf"), None]]
        self.fresh: dict[bytes, tuple[str, float]] = {}    # opened on a visible one: (workspace, when)
        self.check: dict[bytes, str] = {}        # opened on a hidden one: its launch decides
        self.due: dict[bytes, str] = {}          # to move

    def _out_at(self, name: str, t: float) -> bool:
        return any(on <= t + LATE_AFTER_S and (off is None or off >= t - LATE_BEFORE_S)
                   for on, off in self.spans.get(name, ()))

    def line(self, ln: bytes, now: float) -> None:
        if ln.startswith(b"activespecialv2>>"):
            _id, name, mon = ln[17:].decode(errors="replace").split(",", 2)
            old = self.shown.get(mon, "")
            if old == name:
                return
            if old:
                for span in self.spans.get(old, [])[-1:]:
                    span[1] = now
                for a, (sp, at) in self.fresh.items():
                    if sp == old and now - at <= LATE_GRACE_S:
                        self.due[a] = sp
            if name:
                spans = self.spans.setdefault(name, [])
                spans.append([now, None])
                del spans[:-16]
            self.shown[mon] = name
        elif ln.startswith(b"openwindow>>"):
            addr, ws, cls = (ln[12:].split(b",", 3) + [b"", b""])[:3]
            ws = ws.decode(errors="replace")
            if not ws.startswith("special:") or cls.decode(errors="replace") in LATE_KEEP:
                return
            if ws in self.shown.values():
                self.fresh[addr] = (ws, now)
            else:
                self.check[addr] = ws

    def act(self) -> None:
        """Move the windows that are due in front and focus the last. Call it after each burst."""
        now = _boot()
        self.fresh = {a: v for a, v in self.fresh.items() if now - v[1] <= LATE_GRACE_S and a not in self.due}
        if not (self.due or self.check):
            return
        todo = [(a, sp, False) for a, sp in self.due.items()] + [(a, sp, True) for a, sp in self.check.items()]
        self.due, self.check = {}, {}
        mons, clients, warps = _batch("monitors", "clients", "getoption cursor:no_warps")
        by = {c["address"]: c for c in clients}
        cmds, last = [], None
        for a, sp, launch in todo:
            c = by.get("0x" + a.decode())
            m = next((m for m in mons if c and m["id"] == c.get("monitor")), None)
            if m is None or (c.get("workspace") or {}).get("name") != sp:
                continue                             # closed or moved meanwhile
            front = (m.get("specialWorkspace") or {}).get("name") or ""
            if front == sp:
                continue                             # visible again
            if launch:
                t = _launched(c.get("pid") or 0)
                if t is None or not self._out_at(sp, t):
                    continue                         # sent there
            if _placed(sp):
                continue
            to = front or str((m.get("activeWorkspace") or {}).get("id"))
            cmds.append(f"dispatch movetoworkspacesilent {to},address:{c['address']}")
            last = c["address"]
        if last:
            hypr("[[BATCH]]" + ";".join([*cmds, *_still(f"focuswindow address:{last}", warps)]))
            print(f"modal: {len(cmds)} window(s) opened on a special workspace that had gone: brought in front",
                  file=sys.stderr, flush=True)


class _Lives:
    """Follows the holders by pidfd.

    A process that dies after it took the keyboard and before its layer is up causes no event.
    """

    def __init__(self) -> None:
        self.fds: dict[str, int] = {}

    def look(self) -> bool:
        """Follow the present holders. Return whether one of them is dead already."""
        try:
            now = {f.name for f in HOLDERS.iterdir() if not f.name.startswith(".")}
        except OSError:
            now = set()
        for name in self.fds.keys() - now:
            os.close(self.fds.pop(name))
        for name in now - self.fds.keys():
            with contextlib.suppress(OSError, ValueError):
                self.fds[name] = os.pidfd_open(int(name.partition(".")[0]))
        dead = [name for name in now if not _alive(name)]
        for name in dead:                        # a dead one's pidfd would end every wait from here on
            if name in self.fds:
                os.close(self.fds.pop(name))
        return bool(dead)

    def gone(self) -> bool:
        return bool(self.fds) and bool(select.select([*self.fds.values()], [], [], 0)[0]) and self.look()

    def close(self) -> None:
        for fd in self.fds.values():
            os.close(fd)
        self.fds = {}


RETRIES = 6                  # after no answer: 0.1 s, doubled each time, up to 3.2 s


def _follow(owed: bool = False) -> None:
    """Sync at the start and once for each burst of events. OSError ends it.

    owed: Focus may be on a hidden window since an earlier connection. See LEFT_BEHIND.
    """
    ev, lives = _hypr.Events(), _Lives()
    try:
        _guard_lock_keys()
        mons, active = _batch("monitors", "activewindow")
        late, under, stays = _Late(mons), _Under(active.get("address", "")), _Stays()
        thaw: set[bytes] = set()                 # thaw's windows: ignore their events
        look: float | None = 0.0                 # when to sync next (time.monotonic); None: after an event
        tries = -1                               # syncs in a row without an answer; -1 before the first
        while True:
            lines = ev.lines(None if look is None else look - time.monotonic(), tuple(lives.fds.values()))
            now = _boot()
            for ln in lines:
                under.line(ln)
                stays.line(ln, now)
                try:
                    late.line(ln, now)
                except ValueError:
                    pass                                 # a line in another form than Hyprland 0.53's
                if ln.startswith(b"openwindow>>") and ln.split(b",", 3)[2:3] == [THAW_CLASS.encode()]:
                    thaw.add(ln[12:].split(b",", 1)[0])
                elif ln.startswith(b"closewindow>>") and ln[13:].strip() in thaw:
                    thaw.discard(ln[13:].strip())
                elif ln.startswith(b"movewindowv2>>") and ln[14:].split(b",", 1)[0] in thaw:
                    pass
                elif ln == b"submap>>" + SUBMAP.encode():
                    if lives.look():
                        look = 0.0
                elif ln.startswith(EVENTS):
                    look = 0.0
                    owed = owed or ln.startswith(LEFT_BEHIND)
                    if ln.startswith(b"configreloaded>>"):
                        _guard_lock_keys()
            if lives.gone():
                look = 0.0
            try:
                late.act()
                under.act()
                stays.act()
            except (OSError, ValueError, KeyError, TypeError) as e:
                print(f"modal: a window that opened out of sight or under a layer, or the focus as one closed: {e!r}", file=sys.stderr, flush=True)
            if look is None or time.monotonic() < look:
                continue
            got = sync(refocus=owed)
            lives.look()
            if tries < 0:
                print(f"modal: watching, {got}", file=sys.stderr, flush=True)
            # Keep `owed` while a layer holds the keyboard: it may close without moving focus, as
            # the capture overlay does when its screen goes. After no answer, set a time to look
            # again, because there may be no further event.
            owed = owed and got in OWED
            tries = max(tries, 0) + 1 if got in (UNKNOWN, BUSY) else 0
            look = time.monotonic() + 0.1 * 2 ** (tries - 1) if 0 < tries <= RETRIES else None
            if (under.due or stays.due) and look is None:
                look = time.monotonic() + 0.1
    finally:
        ev.close()
        lives.close()


def watch() -> None:
    """Sync on Hyprland's events until that Hyprland ends. Reconnect if the connection drops."""
    runfiles.write_pid("modal")
    again = False
    try:
        while True:
            try:
                _follow(again)
            except (OSError, ValueError) as e:
                print(f"modal: {e!r}", file=sys.stderr, flush=True)
            if _hypr.gone():
                print("modal: Hyprland has gone: leaving", file=sys.stderr, flush=True)
                return
            again = True
            time.sleep(1.0)
    finally:
        runfiles.drop_pid("modal")


if __name__ == "__main__":
    if sys.argv[1:] == ["watch"]:
        watch()
    elif sys.argv[1:] in ([], ["sync"]):
        print(sync())
    else:
        sys.exit("usage: modal.py [sync | watch]")
