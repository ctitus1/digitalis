"""Idle times: `digitalis idle`, and hypridle's configuration from the settings."""
from __future__ import annotations

import fcntl
import signal
import sys

from .base import REPO, RUN, SELF, backup_once, Fail, hw, on_ac, usage, write_atomic
from .proc import pids_of, spawn, stop_all, stop_proc, tell
from .state import IDLE_CONF, IDLE_DEFAULT, IDLE_LOCK, IDLE_SLEEP, IDLE_STEPS, Unread, idle_settings, load_state, state_change


def in_words(step: str) -> str:
    """Return '5 min' for 5m and '1 h' for 1h."""
    return f"{step[:-1]} {'min' if step[-1] == 'm' else 'h'}"


def cmd_idle(args: list[str]) -> None:
    """Handle `digitalis idle`: show or set when the computer dims, locks and sleeps.

    `apply` writes hypridle's configuration, and starts hypridle and the session's watch again.
    Login runs it too. `watch` is that watch.
    """
    if args == ["watch"]:
        from .watch import idle_watch     # late: it loads most of the package
        return idle_watch()
    if len(args) == 2 and args[0] == "awake" and args[1] in ("on", "off"):
        return stay_awake(args[1] == "on")
    idle, steps = None, IDLE_STEPS
    if len(args) == 2 and args[0] in steps and args[1] in steps[args[0]]:
        with state_change() as st:
            idle = st["idle"] = {**IDLE_DEFAULT, **(st.get("idle") or {}), args[0]: args[1]}
    elif args and args != ["apply"]:
        usage(f"idle {args[0]}" if args[0] in (*steps, "awake") else "idle")
    elif not args:
        idle = idle_settings()
        if load_state()["stay_awake"]:
            print("Staying awake until you log out or run: digitalis idle awake off")
        times = ("never lock" if idle["lock"] == "never" else f"lock after {in_words(idle['lock'])}") + ", " + (
            "never sleep" if idle["sleep"] == "never" else f"sleep after {in_words(idle['sleep'])}")
        if not hw().batteries():             # then only these times count: hold_awake
            print(times[:1].upper() + times[1:])
            return
        now = ["", " (now)"] if on_ac() else [" (now)", ""]
        print(f"On battery{now[0]}: {times}\nPlugged in{now[1]}: {'stay awake' if idle['ac'] == 'awake' else 'the same'}")
        return
    RUN.mkdir(parents=True, exist_ok=True)
    with open(RUN / "idle-apply.lock", "w") as f:
        # One at a time, each with the settings of that moment. Two at once would leave two copies
        # of hypridle, which dim, lock and sleep twice.
        fcntl.flock(f, fcntl.LOCK_EX)
        try:
            idle = idle_settings(sure=True)
        except Unread as e:
            if idle is None:                 # otherwise the new setting is known from above
                print(f"digitalis: {e}", file=sys.stderr)
        try:
            if idle or not IDLE_CONF.exists():
                write_idle_conf(idle or IDLE_DEFAULT)
        finally:
            # Start hypridle even if its configuration couldn't be written: without it nothing
            # locks. Leave the watch running until it is back, because the guard (guard.py) locks
            # before a sleep meanwhile. start_hypridle needs this lock, so it starts no second one.
            for pid in pids_of("hypridle"):
                stop_proc(pid, 1.0)          # it has ended before the next one starts
            spawn("hypridle")
            # After a new setting, the watch only reads the settings again. Replace it for `apply`,
            # which means a new session or new code, or if it isn't ready for the signal.
            if args == ["apply"] or not tell("idle", signal.SIGUSR1):
                stop_all("idle", 1.0)
                spawn(sys.executable, SELF, "idle", "watch", log=RUN / "idle.log")


def stay_awake(on: bool) -> None:
    """Keep the computer from dimming, locking and sleeping by itself until the next login, or stop that.

    The times stay as they are. The watch does it (hold_awake), and hypridle runs on.
    """
    with state_change() as st:
        st["stay_awake"] = on
    if not tell("idle", signal.SIGUSR1):             # it isn't ready for the signal, or not there
        stop_all("idle", 1.0)
        spawn(sys.executable, SELF, "idle", "watch", log=RUN / "idle.log")
    print("Staying awake until you log out or run: digitalis idle awake off" if on else "The lock and sleep times count again")


def timers(idle: dict) -> dict[str, int]:
    """Return the seconds without input until each step: dim, lock, off (the screens) and sleep.

    0 is never. It never sleeps before the screens are off.
    """
    lock = IDLE_LOCK.get(idle["lock"], 300)
    t = {"dim": max(60, lock - 60) if lock else 0, "lock": lock, "off": lock + 60 if lock else 0,
         "sleep": IDLE_SLEEP.get(idle["sleep"], 1800)}
    if t["sleep"] and t["off"]:
        t["sleep"] = max(t["sleep"], t["off"] + 60)
    return t


def write_idle_conf(idle: dict) -> None:
    """Write hypridle's configuration for these times. Raise Fail if the template can't be read."""
    try:
        template = (REPO / "config" / "hypr" / "hypridle.conf").read_text()
    except OSError as e:
        raise Fail(f"hypridle's template couldn't be read, so it keeps the times it had.\n  {e.filename}: {e.strerror}") from None
    t = timers(idle)
    out, keep = [], True
    for line in template.splitlines():
        if line.startswith("#@ "):
            keep = bool(t.get(line[3:].split(":")[0].strip(), 1))
            continue
        if keep:
            for k, v in t.items():
                line = line.replace("{" + k + "}", str(v))
            out.append(line)
    text = "\n".join(out).replace("hypridle template.", "hypridle, generated by `digitalis idle`.", 1) + "\n"
    if IDLE_CONF.is_symlink() and str(IDLE_CONF.resolve()).startswith(str(REPO)):
        IDLE_CONF.unlink()               # a link to the template, from an older version
    backup_once(IDLE_CONF)               # keeps the user's own as .pre-digitalis
    if IDLE_CONF.is_symlink():
        IDLE_CONF.unlink()
    write_atomic(IDLE_CONF, text)
