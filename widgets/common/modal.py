#!/usr/bin/env python3
"""digitalis-modal: the keyboard and the binds belong to what is in front.

Three states of Hyprland's binds (config/hypr/binds.conf), from what is in front:

modal   one of our layers holds the keyboard exclusively: a menu, the launcher, the overview, the
        console, the capture overlay, the password prompt, a bar panel you type in. Hyprland gives
        it the keys but runs its own binds first, on the window behind (Super+Q closed it,
        Super+drag moved windows under a menu, Super+3 switched the desktop under it). In this
        submap only the binds marked universal (`u`) exist: the menus' own keys, hardware keys,
        lock and power, screenshots, notifications, mode and effect keys. Every other key goes to
        the layer; a Super combo that gets there does nothing (GTK's text fields would type the
        letter), nor does Super with a click or the wheel. The window behind loses its lit border
        (tagged digitalis-behind: templates/hyprland-colors.conf), as it has lost the keyboard.
void    no layer of ours holds it, but the active window isn't in front: a scratchpad or the
        drop-down opened with nothing on it while the pointer rested on the bar (Hyprland lets go
        of the keyboard only with no surface under the pointer), or one closed over an empty
        desktop the same way. Keys would reach that window behind; here they reach nothing, only
        the universal binds work, and each key taken checks the state again, so the submap never
        outlives its cause by more than a key.
default everything else.

And windows behind an open scratchpad or drop-down are tagged digitalis-under, which dims them
(rules.conf): dim_special would dim the bar with them, and the bar stays in front.

A process says when one of its windows holds the keyboard by setting the keyboard mode through
keyboard() (instead of Gtk4LayerShell.set_keyboard_mode): a window holds it while it is mapped
with the mode EXCLUSIVE, as Hyprland sees it. A process holding the keyboard has a file in
$XDG_RUNTIME_DIR/digitalis/modal.d/ (its PID and start time); sync() sets the submap and the tags
from those files and Hyprland's state, under a lock, so two processes changing at once can't
leave it wrong. `modal.py watch` (started with the session, `digitalis modal`) runs it on every
Hyprland event that can change what is in front, and drops the files of processes that died
holding the keyboard. Super+Ctrl+Escape leaves either submap by hand, should anything keep it.

In a widget, the submap and the tags are set on a thread of their own (sync takes a lock other
processes share and asks Hyprland three things): the keyboard mode changes at once, the binds catch
up a moment later, and a compositor that is slow to answer never holds up the widget's drawing.
The watcher follows Hyprland for as long as it runs, reconnecting if its socket drops, and ends
with the Hyprland it was started for.
"""
from __future__ import annotations

import atexit
import fcntl
import os
import socket
import sys
import threading
import time
from pathlib import Path

try:
    from common import env as _env
except ImportError:                     # run as a script (`modal.py watch`): widgets/ is the package root
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from common import env as _env

RUN = _env.runtime_dir()
HOLDERS = RUN / "modal.d"
SUBMAP, VOID = "modal", "void"
UNDER, BEHIND = "digitalis-under", "digitalis-behind"
BUSY = "busy"                           # sync() couldn't have the lock in time (another holds it)
THAW_CLASS = "digitalis-thaw"           # widgets/thaw's 10 ms window: nothing in front changes for it


def _hypr_dir() -> Path:
    sig = os.environ.get("HYPRLAND_INSTANCE_SIGNATURE", "")
    return Path(os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")) / "hypr" / sig


def _hypr_socket(name: str) -> str:
    return str(_hypr_dir() / name)


def hypr(command: str, timeout: float = 2.0) -> str:
    """One request; `timeout` is for the whole answer, not for each piece of it."""
    end = time.monotonic() + timeout
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
        s.settimeout(timeout)
        s.connect(_hypr_socket(".socket.sock"))
        s.sendall(command.encode())
        out = b""
        while True:
            s.settimeout(max(0.01, end - time.monotonic()))
            chunk = s.recv(65536)
            if not chunk:
                break
            out += chunk
    return out.decode(errors="replace")


def _proc(pid: int) -> tuple[str, str] | None:
    """(state, start time) from /proc/PID/stat: field 3 and field 22 (PIDs are reused)."""
    try:
        stat = Path(f"/proc/{pid}/stat").read_text()
        rest = stat[stat.rindex(")") + 2:].split()
        return rest[0], rest[19]
    except (OSError, ValueError, IndexError):
        return None


def _me() -> str:
    me = _proc(os.getpid())
    return f"{os.getpid()}.{me[1] if me else None}"


def _alive(token: str) -> bool:
    """The process that wrote this holder file is still running. A zombie isn't: a holder killed
    outright has closed its windows (the kernel closed its Wayland socket) before its parent has
    reaped it, and the watcher hears of the closed layer in that moment."""
    pid, _, start = token.partition(".")
    p = _proc(int(pid)) if pid.isdigit() else None
    return p is not None and p[1] == start and p[0] not in ("Z", "X")


def _lock(f, seconds: float) -> bool:
    """The holders' lock, waited for up to `seconds` (one stuck in another process must not stall
    this one: a stopped `modal.py sync`, a holder waiting on a Hyprland that doesn't answer)."""
    end = time.monotonic() + seconds
    while True:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except BlockingIOError:
            if time.monotonic() >= end:
                return False
            time.sleep(0.01)


def _batch(*requests: str) -> list:
    """Several JSON requests in one round trip."""
    import json
    txt = hypr("[[BATCH]]" + ";".join(f"j/{r}" for r in requests))
    dec, i, out = json.JSONDecoder(), 0, []
    while len(out) < len(requests):
        while i < len(txt) and txt[i].isspace():
            i += 1
        obj, i = dec.raw_decode(txt, i)
        out.append(obj)
    return out


def _wanted(held: bool) -> tuple[str, list[str]]:
    """The submap and the tag changes for what is in front now."""
    mons, clients, act, fall = _batch("monitors", "clients", "activewindow", "getoption input:special_fallthrough")
    front = {m["id"]: (m.get("specialWorkspace") or {}).get("id") or (m.get("activeWorkspace") or {}).get("id") for m in mons}
    covered = {(m.get("activeWorkspace") or {}).get("id") for m in mons if (m.get("specialWorkspace") or {}).get("id")}
    addr = act.get("address") if isinstance(act, dict) else None
    stale = bool(addr) and not act.get("pinned") and not fall.get("int") \
        and (act.get("workspace") or {}).get("id") != front.get(act.get("monitor"))
    cmds = []
    for c in clients:
        tags = {t.rstrip("*") for t in c.get("tags") or []}
        a = c["address"]
        under = c.get("mapped", True) and not c.get("pinned") and (c.get("workspace") or {}).get("id") in covered
        behind = held and a == addr
        for tag, want in ((UNDER, under), (BEHIND, behind)):
            if want and tag not in tags:
                cmds.append(f"dispatch tagwindow +{tag} address:{a}")
            elif tag in tags and not want:
                cmds.append(f"dispatch tagwindow -{tag} address:{a}")
    return (SUBMAP if held else VOID if stale else "default"), cmds


def _record(holding: bool | None) -> None:
    mine = HOLDERS / _me()
    if holding is True:
        mine.write_text(Path(f"/proc/{os.getpid()}/comm").read_text().strip() + "\n")
    elif holding is False:
        mine.unlink(missing_ok=True)


def sync(holding: bool | None = None, wait: float = 2.0) -> str:
    """Record whether this process holds the keyboard (None: leave it as it is) and set the submap
    and the tags from every holder still alive and Hyprland's state. Returns the submap, or BUSY
    when the lock couldn't be had within `wait` seconds (the record is made all the same: whoever
    holds the lock, or the watcher's next look, sees it)."""
    HOLDERS.mkdir(parents=True, exist_ok=True, mode=0o700)
    with open(HOLDERS / ".lock", "a") as lock:
        if not _lock(lock, wait):
            _record(holding)
            return BUSY
        _record(holding)
        held = False
        for f in HOLDERS.iterdir():
            if f.name.startswith("."):
                continue
            if _alive(f.name):
                held = True
            else:
                f.unlink(missing_ok=True)                    # its process is gone
        try:
            want, cmds = _wanted(held)
            now = hypr("submap").strip()
            if want != now:
                cmds.append(f"dispatch submap {'reset' if want == 'default' else want}")
            if cmds:
                hypr("[[BATCH]]" + ";".join(cmds))
            return want
        except (OSError, ValueError, KeyError, TypeError) as e:
            print(f"modal: Hyprland: {e!r}", file=sys.stderr, flush=True)
            return "?"


# ── in a widget ──────────────────────────────────────────────────────────────────────────────
_modes: dict = {}          # window -> the keyboard mode it was given
_held = False


class _Syncer:
    """sync() on a thread of its own, for a widget: the last request wins (only where things end up
    matters), and one that found the lock taken is tried again a moment later."""

    def __init__(self) -> None:
        self.cv = threading.Condition()
        self.pending = False
        self.holding: bool | None = None       # what to record with the next sync (None: nothing)
        self.thread: threading.Thread | None = None

    def request(self, holding: bool | None = None) -> None:
        with self.cv:
            if holding is not None:
                self.holding = holding
            self.pending = True
            if self.thread is None:
                self.thread = threading.Thread(target=self.run, daemon=True, name="modal-sync")
                self.thread.start()
            self.cv.notify()

    def run(self) -> None:
        while True:
            with self.cv:
                while not self.pending:
                    self.cv.wait()
                holding, self.holding, self.pending = self.holding, None, False
            try:
                got = sync(holding, wait=0.5)
            except OSError as e:
                print(f"modal: {e!r}", file=sys.stderr, flush=True)
                got = None
            if got == BUSY:
                time.sleep(0.1)
                self.request()                 # the record is made; the submap still to set


_syncer = _Syncer()


def _update(*_a) -> None:
    global _held
    from gi.repository import Gtk4LayerShell as LayerShell
    now = any(w.get_mapped() and m == LayerShell.KeyboardMode.EXCLUSIVE for w, m in _modes.items())
    if now != _held:
        _held = now
        _syncer.request(now)


def _super_combo(_c, keyval, _code, state) -> bool:
    """A Super combo that reached the layer is one of Hyprland's binds put aside (Super+Q, Super+1):
    it does nothing here either. GTK's text fields ignore Super and would type the letter."""
    from gi.repository import Gdk
    return bool(state & Gdk.ModifierType.SUPER_MASK) and keyval not in (Gdk.KEY_Super_L, Gdk.KEY_Super_R)


def keyboard(win, mode) -> None:
    """Gtk4LayerShell.set_keyboard_mode, and the submap kept in step: use it for every window that
    may hold the keyboard exclusively."""
    from gi.repository import Gtk4LayerShell as LayerShell
    if not _modes:
        _syncer.request()              # a widget starting: holders left by one that died go now
    LayerShell.set_keyboard_mode(win, mode)
    if win not in _modes:
        from gi.repository import Gtk
        keys = Gtk.EventControllerKey()            # before the window's own and its text fields'
        keys.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        keys.connect("key-pressed", _super_combo)
        win.add_controller(keys)
        win.connect("map", _update)
        win.connect("unmap", _update)
        win.connect("destroy", lambda w: (_modes.pop(w, None), _update()))
    _modes[win] = mode
    _update()


def _bye() -> None:
    """The process is ending: its record goes now, here (the sync thread may not get to it), and
    the submap with it."""
    if _held or _syncer.pending or (HOLDERS / _me()).exists():
        try:
            sync(False, wait=0.5)
        except OSError:
            pass


atexit.register(_bye)


# ── the watcher ──────────────────────────────────────────────────────────────────────────────
# what can change what is in front (a layer closing: one whose process died, too)
EVENTS = (b"closelayer>>", b"configreloaded>>", b"activespecialv2>>", b"workspacev2>>", b"activewindowv2>>",
          b"openwindow>>", b"closewindow>>", b"movewindowv2>>", b"focusedmonv2>>", b"monitoraddedv2>>",
          b"monitorremovedv2>>", b"pin>>")


def _follow() -> None:
    """One connection to the event socket: sync() once per burst of events that matter. Returns
    when the socket closes."""
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.connect(_hypr_socket(".socket2.sock"))
    print(f"modal: watching, {sync()}", file=sys.stderr, flush=True)
    thaw: set[bytes] = set()                     # thaw's windows: their opening and closing change nothing
    buf = b""
    with s:
        while chunk := s.recv(65536):
            buf += chunk
            *lines, buf = buf.split(b"\n")
            due = False
            for ln in lines:
                if ln.startswith(b"openwindow>>") and ln.split(b",", 3)[2:3] == [THAW_CLASS.encode()]:
                    thaw.add(ln[12:].split(b",", 1)[0])
                elif ln.startswith(b"closewindow>>") and ln[13:].strip() in thaw:
                    thaw.discard(ln[13:].strip())
                elif ln.startswith(b"movewindowv2>>") and ln[14:].split(b",", 1)[0] in thaw:
                    pass                                 # (thaw sends its window to the workspace it wakes)
                elif ln.startswith(EVENTS):
                    due = True
            if due:
                sync()


def _gone() -> bool:
    """The Hyprland we were started for has ended (its command socket takes no connection)."""
    for _ in range(3):                           # a busy compositor may refuse one
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
                s.settimeout(2)
                s.connect(_hypr_socket(".socket.sock"))
            return False
        except OSError:
            time.sleep(0.5)
    return True


def watch() -> None:
    """sync() on every Hyprland event that can change what is in front, once per burst; for as long
    as the Hyprland it was started for runs (a dropped connection is made again)."""
    pidfile = RUN / "modal.pid"
    RUN.mkdir(parents=True, exist_ok=True, mode=0o700)
    pidfile.write_text(str(os.getpid()))
    try:
        while True:
            try:
                _follow()
            except (OSError, ValueError) as e:
                print(f"modal: {e!r}", file=sys.stderr, flush=True)
            if _gone():
                print("modal: Hyprland has gone: leaving", file=sys.stderr, flush=True)
                return
            time.sleep(1.0)
    finally:
        try:
            if pidfile.read_text().strip() == str(os.getpid()):
                pidfile.unlink()
        except OSError:
            pass


if __name__ == "__main__":
    if sys.argv[1:] == ["watch"]:
        watch()
    elif sys.argv[1:] in ([], ["sync"]):
        print(sync())
    else:
        sys.exit("usage: modal.py [sync | watch]")
