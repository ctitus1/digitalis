"""The session's watch: it restarts what has ended, and follows power, screens and edits."""
from __future__ import annotations

import contextlib
import fcntl
import errno
import fnmatch
import glob
import json
import os
import re
import signal
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

from .base import CONF, CURRENT, HOME, RUN, SELF, Fail, hw, on_ac, write_atomic
from .proc import (
    found_again, have, in_session, notify, pids_named, pids_of, reap, running_pid, say, sh, signal_pids, single_instance, spawn, starting,
)
from .services import SERVICE, SERVICES
from .hypr import hypr_alive, hypr_ipc, hyprland_version, in_hyprland
from .state import IDLE_CONF, fragment_lock, idle_settings, load_state
from .residents import service, stock_agent_up
from .display import DisplayWatch, write_display_conf
from .effects import write_ghostty_smear
from .iridium import drift_keep
from .lock import lock_orphaned
from .guard import Guard
from .unseen import Unseen
from .games import games_watch
from .claude import UsageKeeper
from .kbd import kbd_present

from common import sleeping         # base puts widgets/ on sys.path


def start_hypridle() -> None:
    """Start hypridle, unless it runs or `digitalis idle` is just starting it.

    Two of them would dim, lock and sleep twice.
    """
    with open(RUN / "idle-apply.lock", "w") as f, contextlib.suppress(BlockingIOError):
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if IDLE_CONF.exists() and not pids_of("hypridle"):
            spawn("hypridle")


def start_bar() -> None:
    spawn(sys.executable, SELF, "bar")


# WORKAROUND(hyprland 0.53, docs/develop/architecture.md#the-sessions-watch): Hyprland's display
# backend fills the log in memory, even with logging off.
def trim_hypr_log(limit: int = 4 << 20, keep: int = 1 << 20) -> None:
    """Free the memory of Hyprland's log, once it takes up `limit` bytes.

    The last `keep` bytes stay. With logging on, someone reads the log, so it is left alone.
    """
    sig = os.environ.get("HYPRLAND_INSTANCE_SIGNATURE")
    if not sig:
        return
    log = Path(os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")) / "hypr" / sig / "hyprland.log"
    try:
        st = log.stat()
        if st.st_blocks * 512 < limit or st.st_size <= keep:
            return
        r = sh("hyprctl", "getoption", "debug:disable_logs", capture=True)
        if not r or "int: 1" not in r.stdout:
            return
        import ctypes
        libc = ctypes.CDLL(None, use_errno=True)
        libc.fallocate.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_longlong, ctypes.c_longlong]
        fd = os.open(log, os.O_WRONLY)
        try:
            # Hyprland keeps the file open and writes at its own offset. So punch a hole and keep
            # the size: FALLOC_FL_KEEP_SIZE | FALLOC_FL_PUNCH_HOLE.
            libc.fallocate(fd, 0x1 | 0x2, 0, st.st_size - keep)
        finally:
            os.close(fd)
    except (OSError, AttributeError):
        pass


WATCHED = tuple(s.name for s in SERVICES if s.watched)
# Seconds that a program must have run to be started again at once. One that never came up at
# login is started after the same time.
RESIDENT_SETTLED = 20.0
# Seconds between starts that don't hold. The last one repeats.
RESIDENT_AGAIN = (60.0, 300.0, 900.0, 1800.0)
THAW_FIXED = (0, 55)         # FIXED_IN in widgets/thaw/thaw.py: not needed from here on

# A line for each start after a death. `digitalis doctor` reads it, and it outlives the session.
STARTS = Path(os.environ.get("XDG_STATE_HOME") or HOME / ".local" / "state") / "digitalis" / "events.jsonl"
STARTS_MOST = 64 << 10       # bytes. The older half goes then


def record_start(name: str, tries: int) -> None:
    """Add a line to STARTS: when, which program, and how many starts since it last ran a while."""
    with contextlib.suppress(OSError, ValueError):           # a full disk mustn't stop it
        STARTS.parent.mkdir(parents=True, exist_ok=True)
        if STARTS.exists() and STARTS.stat().st_size > STARTS_MOST:
            write_atomic(STARTS, STARTS.read_text()[-STARTS_MOST // 2:].partition("\n")[2])
        with open(STARTS, "a") as f:
            f.write(json.dumps({"at": time.strftime("%FT%T%z"), "name": name, "start": tries}) + "\n")


class Ends:
    """Notices from the kernel that a program has ended, so that it is soon back."""
    SETTLE = 1.0             # s in which a restart brings it back by itself

    def __init__(self) -> None:
        self.at: dict[str, tuple[int, int]] = {}         # name: its PID, and a pidfd
        self.due: float | None = None

    @property
    def fds(self) -> list[int]:
        return [fd for _pid, fd in self.at.values()]

    def forget(self, name: str) -> None:
        if name in self.at:
            os.close(self.at.pop(name)[1])

    def follow(self, name: str, pid: int | None) -> None:
        if pid and (name not in self.at or self.at[name][0] != pid):
            self.forget(name)
            with contextlib.suppress(OSError):           # it has just ended: the next round sees that
                self.at[name] = (pid, os.pidfd_open(pid))

    def read(self, ready: list) -> None:
        """Note which programs have ended. `ready` is what select() returned."""
        for name in [n for n, (_pid, fd) in self.at.items() if fd in ready]:
            self.forget(name)
            self.due = self.due or time.monotonic() + self.SETTLE

    def fire(self, look) -> None:
        if self.due is not None and time.monotonic() >= self.due:
            self.due = None
            look()


class Watch:
    """What the watch holds and has seen.

    Change it in place, and never pass it on as the result of a round. If a step raised, the result
    would be lost, and the next round would start a second systemd-inhibit beside the one that still
    runs.
    """

    def __init__(self, inhibit, ac_awake: bool | None = None) -> None:
        self.inhibit = inhibit
        self.ac_awake = ac_awake                 # the setting: awake while plugged in. None: not read
        self.hold = self.keyhold = None          # systemd-inhibit, for idle and for the power key
        self.warned: int | None = None           # the last battery warning, in percent
        self.smear_ac: bool | None = None        # on_ac() when the smear was last set
        self.up_since: dict[str, float] = {}     # those that run, and since when
        self.again: dict[str, tuple[int, float]] = {}    # those that don't: starts so far, next one
        self.stopped: tuple[int, int] | None = None      # a stopped `digitalis lock` (sleeping.retire)
        self.ends = Ends()
        self.usage = UsageKeeper()
        self.said: dict[str, str] = {}           # the last error of each step, as logged

    def step(self, what: str, fn) -> None:
        """Run one part of a round. Log its failure once, and go on with the next part."""
        try:
            fn()
            self.said.pop(what, None)
        except Exception as e:  # noqa: BLE001
            # Whatever it is: without the watch, the power key turns the computer off and nothing
            # is started again.
            why = f"{what}: {e}" if isinstance(e, Fail) else f"{what}: {type(e).__name__}: {e}"
            if self.said.get(what) != why:
                self.said[what] = why
                say(why)


def keep_residents(w: Watch) -> None:
    """Start again what has ended.

    Not what was stopped on purpose (stopped_mark) or isn't wanted (resident_wanted). One that had
    run for a while is started at once, and one that never came up at login a moment later. Starts
    that don't hold come further and further apart (RESIDENT_AGAIN) but never end: without hypridle
    nothing locks the screen.
    """
    for name in WATCHED:
        w.step(name, lambda name=name: keep_resident(w, name))


def keep_resident(w: Watch, name: str) -> None:
    now = time.monotonic()
    if resident_up(name):
        if now - w.up_since.setdefault(name, now) >= RESIDENT_SETTLED:
            w.again.pop(name, None)
        # The password prompt counts as up while its supervisor runs, also without a PID file.
        w.ends.follow(name, resident_pid(name) or found_again(name))
        return
    since = w.up_since.pop(name, None)
    if not resident_wanted(name) or (RUN / f"{name}.off").exists():     # the mark last: a start removes it
        w.again.pop(name, None)
        return
    if pid := found_again(name):
        say(f"{name} runs as {pid}, but its PID file was lost: written again")
        w.up_since[name] = now if since is None else since
        w.ends.follow(name, pid)
        return
    if name not in w.again:
        settled = since is not None and now - since >= RESIDENT_SETTLED
        w.again[name] = (0, now if settled else now + RESIDENT_SETTLED)
    tries, due = w.again[name]
    if now < due:
        return
    w.again[name] = (tries + 1, now + RESIDENT_AGAIN[min(tries, len(RESIDENT_AGAIN) - 1)])
    say(f"{name} has gone: starting it again" + (f" (start {tries + 1})" if tries else ""))
    record_start(name, tries + 1)
    try:
        service(name)
    except SystemExit as e:
        if e.code in (0, None):          # SIGTERM to the watch itself: let it end
            raise
        raise Fail(f"exit {e.code}") from None


def resident_pid(name: str) -> int | None:
    """Return its process ID. hypridle writes no PID file."""
    if name == "hypridle":
        return next(filter(in_session, pids_named(name)[name]), None)
    return running_pid(name)


def resident_up(name: str) -> bool:
    """Return whether it runs or is starting.

    The password prompt also counts while its supervisor or hyprpolkitagent runs.
    """
    return bool(resident_pid(name)) or starting(name) or name == "auth" and (bool(running_pid("auth-watch")) or stock_agent_up())


def resident_wanted(name: str) -> bool:
    """Return whether its setting is on, and this Hyprland or computer has a use for it."""
    setting = SERVICE[name].setting
    if setting and not load_state(sure=True)[setting]:
        return False
    if name == "thaw":
        v = hyprland_version()
        return bool(v) and v[:2] < THAW_FIXED
    return name != "kbd" or kbd_present()


# From this percentage down: the urgency, and what to do. At 2 % UPower acts (hybrid sleep).
BATTERY_WARN = ((5, "critical", "Save your work and plug in now."), (10, "critical", "Time to find the charger."), (20, "normal", ""))


# The kernel's word for a battery that has stopped running down -> title and icon.
BATTERY_SAVED = {"Charging": ("Charging", "battery-good-charging"), "Not charging": ("Plugged in", "battery-good"),
                 "Full": ("Battery full", "battery-full")}


def battery_now() -> tuple[int, str] | None:
    """Return the charge of all batteries in percent, and the kernel's status. None without one."""
    return hw().battery()


def battery_step(pct: int, discharging: bool, warned: int | None) -> tuple[int | None, tuple | None]:
    """Return the threshold last warned about, and the row of BATTERY_WARN to show now.

    Either can be None. Each threshold warns once on the way down. Charging clears them.
    """
    if not discharging:
        return None, None
    due = next((row for row in BATTERY_WARN if pct <= row[0]), None)
    if due and (warned is None or due[0] < warned):
        return due[0], due
    return warned, None


def battery_warn(warned: int | None) -> int | None:
    """Warn when the battery runs low, and return the new threshold.

    Nothing else does under Hyprland. In GNOME it is the settings daemon.
    """
    b = battery_now()
    if not b:
        return None
    new, due = battery_step(b[0], b[1] == "Discharging", warned)
    if due:
        _, urgency, todo = due
        notify(f"Battery at {b[0]}%", todo, icon="battery-caution", urgency=urgency, tag="digitalis-battery", subject="Battery")
    elif warned is not None and new is None:      # replace the warning, which stays otherwise
        title, icon = BATTERY_SAVED.get(b[1], ("Battery", "battery-good"))
        notify(title, f"{b[0]}%", icon=icon, tag="digitalis-battery", subject="Battery")
    return new


class HyprConfigWatch:
    """Reload Hyprland once after the user saves a file of its configuration.

    Hyprland's own reload is off (misc:disable_autoreload), because it also reacts to the colour
    files that Digitalis writes many times a second. Each reload stalls the screen for 55 to 70 ms.
    Watched are hyprland.conf, all that it sources, and the targets of links, except
    ~/.config/digitalis/current. The watches are on folders, so they last when an editor replaces a
    file.
    """
    MASK = 0x8 | 0x40 | 0x80 | 0x200           # IN_CLOSE_WRITE, IN_MOVED_FROM, IN_MOVED_TO, IN_DELETE
    IN_IGNORED = 0x8000
    SETTLE = 0.25
    SOURCE = re.compile(r"^\s*source\s*=\s*(.+)$")

    def __init__(self) -> None:
        self.fd = -1
        self.names: dict[int, set[bytes]] = {}  # watch descriptor -> names that count in the folder
        self.due: float | None = None
        self.stale = False                      # a watched folder has gone: watch again, no reload
        self.short = False                      # the kernel had no watch left for a folder: retry
        self.arm()

    @classmethod
    def files(cls) -> set[Path]:
        """Return hyprland.conf and what it sources, but nothing in CURRENT.

        Globs, ~ and relative paths are read as Hyprland reads them. A link adds its target.
        """
        main = CONF / "hypr" / "hyprland.conf"
        seen: set[Path] = set()
        todo = [main]
        while todo and len(seen) < 200:
            p = todo.pop()
            if p in seen:
                continue
            seen.add(p)
            try:
                lines = p.read_text(errors="ignore").splitlines()
            except OSError:
                continue
            for line in lines:
                m = cls.SOURCE.match(line.split("#", 1)[0])
                if m:
                    raw = os.path.expandvars(os.path.expanduser(m.group(1).strip()))
                    path = raw if os.path.isabs(raw) else str(p.parent / raw)
                    # Keep a pattern too: a file that matches it later counts.
                    todo += [Path(g) for g in sorted(glob.glob(path))] + [Path(path)]
        out = set()
        for p in seen:
            if p.is_relative_to(CURRENT) or p.resolve().is_relative_to(CURRENT.resolve()):
                continue
            out.add(p)
            if p.is_symlink():
                out.add(p.resolve())
        return out

    def arm(self) -> None:
        """Watch the files that the configuration names now. Call this again before each reload.

        There may be a new `source =` line. It keeps the descriptor, and inotify returns the same
        watch for a folder that has one. So no save is missed.
        """
        try:
            import ctypes
            libc = ctypes.CDLL(None, use_errno=True)
            if self.fd < 0:
                self.fd = libc.inotify_init1(os.O_NONBLOCK | os.O_CLOEXEC)
            if self.fd < 0:
                return
            by_dir: dict[Path, set[bytes]] = {}
            for p in self.files():
                by_dir.setdefault(p.parent, set()).add(os.fsencode(p.name))
            had, self.names, self.short = self.names, {}, False
            for d, names in by_dir.items():
                wd = libc.inotify_add_watch(self.fd, os.fsencode(d), self.MASK)
                if wd < 0:                      # ENOENT is no fault: the folder may not exist
                    self.short = self.short or ctypes.get_errno() in (errno.ENOSPC, errno.ENOMEM)
                else:
                    self.names.setdefault(wd, set()).update(names)
            for wd in had.keys() - self.names.keys():
                libc.inotify_rm_watch(self.fd, wd)
        except (OSError, AttributeError):
            pass
        if self.fd >= 0 and not self.names:     # keep no descriptor. watch_round's caller retries
            os.close(self.fd)
            self.fd = -1

    def ours(self, wd: int, name: bytes) -> bool:
        return any(name == n or (glob.has_magic(n) and fnmatch.fnmatchcase(name, n)) for n in self.names.get(wd, ()))

    def read(self) -> None:
        """Read the events that wait. One for a file of the user sets the time of the reload."""
        try:
            buf = os.read(self.fd, 65536)
        except BlockingIOError:
            return
        except OSError:
            buf = b""
        i = 0
        while i + 16 <= len(buf):                # struct inotify_event: wd, mask, cookie, len, name
            wd = int.from_bytes(buf[i:i + 4], sys.byteorder, signed=True)
            mask = int.from_bytes(buf[i + 4:i + 8], sys.byteorder)
            n = int.from_bytes(buf[i + 12:i + 16], sys.byteorder)
            name = buf[i + 16:i + 16 + n].rstrip(b"\0")
            if mask & self.IN_IGNORED:           # not for a watch that arm() has removed
                self.stale = self.stale or wd in self.names
            elif self.ours(wd, name):
                self.due = time.monotonic() + self.SETTLE
            i += 16 + n

    def fire(self) -> None:
        """Reload Hyprland, SETTLE seconds after the last save.

        Watch the files first. One that the configuration has just named could be saved again right
        after Hyprland has read it.
        """
        if self.due is None:
            if self.stale:
                self.stale = False
                self.arm()
            return
        if time.monotonic() < self.due:
            return
        self.due, self.stale = None, False
        self.arm()
        try:
            hypr_ipc("reload")
        except OSError:
            pass


class RouteWatch:
    """Notices from the kernel that a route has changed, for what waits for a network.

    At login, Wi-Fi comes up some seconds after the desktop.
    """
    SETTLE = 1.0                                 # s: the name servers come after the route
    ROUTES = 0x40 | 0x400                        # RTMGRP_IPV4_ROUTE, RTMGRP_IPV6_ROUTE

    def __init__(self) -> None:
        self.due: float | None = None
        self.sock: socket.socket | None = None
        with contextlib.suppress(OSError):       # refused: the round every 30 s has to do
            self.sock = socket.socket(socket.AF_NETLINK, socket.SOCK_RAW | socket.SOCK_NONBLOCK, socket.NETLINK_ROUTE)
            self.sock.bind((0, self.ROUTES))

    @property
    def fd(self) -> int:
        return self.sock.fileno() if self.sock else -1

    def read(self) -> None:
        with contextlib.suppress(OSError):       # nothing left, or more than the socket held
            while self.sock and self.sock.recv(65536):
                pass
        self.due = self.due or time.monotonic() + self.SETTLE

    def fire(self, look) -> None:
        if self.due is not None and time.monotonic() >= self.due:
            self.due = None
            look()


def watch_round(w: Watch) -> None:
    """Do one round of the watch: every check once, each by itself."""
    w.step("Hyprland's log", trim_hypr_log)
    w.step("power key", lambda: hold_power_key(w))
    w.step("charger", lambda: hold_awake(w))
    w.step("cursor smear", lambda: smear_follows(w))
    w.step("battery", lambda: setattr(w, "warned", battery_warn(w.warned)))
    if in_hyprland():
        keep_residents(w)
        w.step("lock screen", lambda: keep_lock(w))
        w.step("iridium", lambda: keep_drift(w))
        w.step("games", games_watch)
        w.step("Claude usage", w.usage.look)
    reap()


def keep_drift(w: Watch) -> None:
    """Keep IRIDIUM's motion running while that is the mode. If it dies, it is back in a second."""
    drift_keep()
    w.ends.follow("drift", running_pid("drift"))


def keep_lock(w: Watch) -> None:
    """Put a lock screen up if the session is locked without one.

    Otherwise nobody could type the password. `digitalis lock` does that itself. One that is stopped
    gets ended, and the next round starts another.
    """
    orphaned = lock_orphaned()
    keeper = running_pid("lock") if orphaned else None
    w.stopped = sleeping.retire(w.stopped, {keeper} if keeper else set(), ([b"lock"],))
    if orphaned and not keeper:
        spawn(sys.executable, SELF, "lock")
        say("locked, with no lock screen: putting one up")


def hold_power_key(w: Watch) -> None:
    if in_hyprland() and (w.keyhold is None or w.keyhold.poll() is not None):
        w.keyhold = w.inhibit("handle-power-key", "the power key opens the power menu")


def hold_awake(w: Watch) -> None:
    """Hold off dimming, locking and sleep while the computer is plugged in, if the settings say so.

    This is a step of its own, so that an error elsewhere can't keep the hold when the charger is
    unplugged. The laptop would then never lock on battery.
    """
    if w.ac_awake is None:                       # after Unread, the next round retries, and it locks
        w.ac_awake = idle_settings(sure=True)["ac"] == "awake"
    # Not while the screen is locked: hypridle turns it off a minute after its lock time, and it
    # shouldn't light the room all night.
    want = w.ac_awake and on_ac() and bool(hw().batteries()) and not running_pid("lock")
    if want and (w.hold is None or w.hold.poll() is not None):
        w.hold = w.inhibit("idle", "plugged in: no dim, lock or sleep")
        # The screen may have dimmed just before. Light it now, not at the next key.
        spawn(sys.executable, SELF, "brightness", "restore")
    elif not want and w.hold is not None:
        w.hold.kill()
        w.hold.wait()
        w.hold = None


def smear_follows(w: Watch) -> None:
    """Set Ghostty's cursor smear when the charger comes or goes."""
    if w.smear_ac == (now := on_ac()):
        return
    with fragment_lock():
        changed = write_ghostty_smear()
    w.smear_ac = now
    if changed:
        signal_pids(pids_named("ghostty")["ghostty"], signal.SIGUSR2)


# Seconds between rounds, with the power events of udevadm and without.
WATCH_S, WATCH_POLL_S = 30.0, 5.0


def idle_watch() -> None:
    """Run the session's watch until Hyprland ends.

    logind wouldn't end it at a logout. A round (watch_round) comes every WATCH_S seconds and after
    a power event. Between rounds it waits for the end of a program, an edit of Hyprland's
    configuration, a screen, a route, and SIGUSR1 from `digitalis idle`. Two threads run beside it:
    the sleep guard (guard.py) and Steam's windows (unseen.py). For as long as it lives it holds
    logind's action on the power key, which would turn the computer off.
    docs/develop/architecture.md#the-sessions-watch
    """
    import select
    if not single_instance("idle", wait=2.0):    # `idle apply` may have just ended the last one
        return
    # setpriv ends the helpers with this process, however that ends. Without it they are ended in
    # the `finally` below, which SIGKILL skips.
    tied = ["setpriv", "--pdeathsig", "KILL"] if have("setpriv") else []

    def inhibit(what: str, why: str):
        try:
            return subprocess.Popen([*tied, "systemd-inhibit", f"--what={what}", "--who=digitalis", f"--why={why}",
                                     "--mode=block", *tied, "sleep", "infinity"],
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError:
            return None                      # no systemd-inhibit: logind acts as it is set up
    w = Watch(inhibit)
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    # SIGUSR1: `digitalis idle` has changed the settings. The signal's byte ends the wait below, and
    # a round reads them.
    nudge, told = os.pipe2(os.O_NONBLOCK | os.O_CLOEXEC)
    signal.signal(signal.SIGUSR1, lambda *_: None)
    signal.set_wakeup_fd(told, warn_on_full_buffer=False)
    try:
        mon = subprocess.Popen([*tied, "udevadm", "monitor", "--udev", "--subsystem-match=power_supply"],
                               stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    except OSError:
        mon = None
    conf = HyprConfigWatch() if in_hyprland() else None
    screens = DisplayWatch() if in_hyprland() else None
    routes = RouteWatch() if in_hyprland() else None
    # The guard sends a zero byte: no round, but look after its hold.
    guard = Guard(tied, lambda: os.write(told, b"\0")) if in_hyprland() else None
    if guard:
        threading.Thread(target=guard.run, daemon=True).start()
    unseen = Unseen() if in_hyprland() else None
    if unseen:
        threading.Thread(target=unseen.run, daemon=True).start()
    next_round = 0.0
    try:
        while True:
            if time.monotonic() >= next_round:
                if not hypr_alive():
                    break
                watch_round(w)
                if conf and (conf.fd < 0 or conf.short):     # no inotify then, or too few watches
                    w.step("config watch", conf.arm)
                if screens and screens.fd < 0:
                    screens.connect()
                next_round = time.monotonic() + (WATCH_S if mon else WATCH_POLL_S)
            fds = [nudge] + ([mon.stdout] if mon else []) + ([conf.fd] if conf and conf.fd >= 0 else []) \
                + ([screens.fd] if screens and screens.fd >= 0 else []) + ([routes.fd] if routes and routes.fd >= 0 else []) \
                + w.ends.fds
            wait = next_round - time.monotonic()
            for x in (conf, screens, routes, w.ends):
                if x and x.due is not None:
                    wait = min(wait, x.due - time.monotonic())
            if guard and guard.hold:
                w.step("sleep guard", guard.free)
                wait = min(wait, 2.0)
            ready = select.select(fds, [], [], max(0.0, wait))[0]
            if nudge in ready and os.read(nudge, 4096).strip(b"\0"):
                # Not in the handler: a read that is under way would put the old value back.
                w.ac_awake = None
                next_round = 0.0
            if mon and mon.stdout in ready:
                if not os.read(mon.stdout.fileno(), 65536):
                    mon = None               # udevadm has ended: poll from now on
                time.sleep(0.3)              # the adapter and the battery report in a burst
                next_round = 0.0             # a round now
            if conf:
                try:
                    if conf.fd in ready:
                        conf.read()
                    conf.fire()
                except Exception as e:  # noqa: BLE001 (log it, and go on)
                    say(f"config watch: {type(e).__name__}: {e}")
            if screens:
                try:
                    if screens.fd in ready:
                        screens.read()
                        if screens.fd < 0 and not hypr_alive():
                            break
                    screens.fire()
                except Exception as e:  # noqa: BLE001 (the same)
                    say(f"screen watch: {type(e).__name__}: {e}")
            if routes:
                if routes.fd in ready:
                    routes.read()
                routes.fire(lambda: w.step("Claude usage", w.usage.look))
            w.ends.read(ready)
            if w.ends.due is not None and not hypr_alive():      # they ended with Hyprland
                break
            w.ends.fire(lambda: (keep_residents(w), w.step("iridium", lambda: keep_drift(w))))
    finally:
        if unseen:
            unseen.stop()
        try:                             # the next login must not start with the panel off
            if not hypr_alive():         # not for a watch that is only being replaced
                write_display_conf(load_state(), outs=[])
        except Exception:  # noqa: BLE001
            pass
        for proc in (w.hold, w.keyhold, mon):
            if proc and proc.poll() is None:
                proc.kill()
