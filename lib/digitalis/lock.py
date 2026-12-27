"""Lock the screen whatever fails, sleep only behind a lock, and draw the lock screen's pictures.

cmd_lock supervises the lock screens, and cmd_sleep locks before it suspends. Only Hyprland knows
whether the session is locked (session_locked). Nothing on the way to a lock may stop it: not the
pictures, the log or a full disk.

Design: docs/decisions/0017-three-lock-screens.md, docs/develop/lock-and-sleep.md
"""
from __future__ import annotations

import contextlib
import fcntl
import hashlib
import json
import os
import select
import shlex
import shutil
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path

from .base import CONF, CURRENT, REPO, RUN, SELF, Fail, usage
from .proc import WIDGET_ONLY, in_session, notify, outside, pids_named, running_pid, script_pids, sh, single_instance, spawn
from .hypr import dispatch, find_desktop, hypr_alive, hypr_ipc, hypr_json, in_hyprland
from .state import BUILTIN_MODES, DRIFT_MODE, load_state
from .palette import load_palette, palette_builder
from .gpu import widget_env

from common import sleeping         # base has put widgets/ on sys.path

# ───────────────────────────────────────────────────────────── the lock screen's pictures
# boot/lock.py draws one folder of pictures for each set of colours.
LOCK_DIR = CURRENT / "lock"
LOCK_FILES = ("bg.png", "rain.json", "head.png", "logo.png", "theme.json")
LOCK_KEEP = 3                                   # sets kept for custom hues, beside the built-in modes'
LOCK_DRIFT = 30                                 # IRIDIUM has one set for this many degrees
LOCK_DRIFT_KEEP = 3                             # and keeps this many
_lock_src = None


def lock_mode(m: dict) -> dict:
    """Return the colours for a mode's lock screen. IRIDIUM's hue is rounded to LOCK_DRIFT degrees.

    With its exact hue, no lock would ever find its pictures built.
    """
    if not m.get("drift"):
        return m
    q = round(m["hue"] / LOCK_DRIFT) * LOCK_DRIFT % 360
    return {**palette_builder().custom_mode(DRIFT_MODE, q),
            **{k: m[k] for k in ("label", "glyph", "drift") if k in m}, "hue": q}


def lock_key(m: dict) -> str:
    """Return the name of a mode's pictures: a hash of its colours and of the code that draws them.

    IRIDIUM's begin with an i, because they are counted apart (LOCK_DRIFT_KEEP).
    """
    global _lock_src
    if _lock_src is None:
        h = hashlib.sha1()
        for f in ("generate.py", "lock.py"):
            h.update((REPO / "boot" / f).read_bytes())
        _lock_src = h.hexdigest()
    key = hashlib.sha1((json.dumps(lock_mode(m), sort_keys=True) + _lock_src).encode()).hexdigest()[:16]
    return "i" + key[1:] if m.get("drift") else key


def lock_art(m: dict, build: bool = True) -> bool:
    """Return whether the pictures for these colours are built. If not, `build` has them drawn in the background.

    This never raises, because a mode switch must not fail over pictures.
    """
    try:
        d = LOCK_DIR / lock_key(m)
        if all((d / f).is_file() for f in LOCK_FILES):
            os.utime(d)                           # marks it as used last, for the pruning
            return True
        if build:
            lock_build_later()
    except Exception:  # noqa: BLE001
        pass
    return False


def lock_build_later() -> None:
    """Draw the pictures in the background: half a second, at the lowest priority."""
    RUN.mkdir(parents=True, exist_ok=True)
    spawn("nice", "-n", "19", sys.executable, SELF, "lockart", "build", log=RUN / "lockart.log")


def lock_build() -> bool:
    """Draw the pictures for the present mode unless they exist, and return whether they do.

    One build runs at a time. The others wait and then look again, so after many mode switches only
    the pictures that are still wanted are drawn.
    """
    RUN.mkdir(parents=True, exist_ok=True)
    with open(RUN / "lockart.lock", "w") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        mode = load_state()["mode"]
        m = load_palette()["mode"][mode]
        if lock_art(m, build=False):
            return True
        key = lock_key(m)
        final, tmp = LOCK_DIR / key, LOCK_DIR / f".{key}.{os.getpid()}"
        cols = RUN / f"lockart.{os.getpid()}.json"     # palette.json may change meanwhile
        try:
            LOCK_DIR.mkdir(parents=True, exist_ok=True)
            cols.write_text(json.dumps({**lock_mode(m), "name": mode}))
            r = subprocess.run([sys.executable, str(REPO / "boot" / "lock.py"), "render", "--colors", str(cols),
                                "--out", str(tmp)],
                               stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, timeout=120)
            if r.returncode == 0 and all((tmp / x).is_file() for x in LOCK_FILES):
                shutil.rmtree(final, ignore_errors=True)
                tmp.rename(final)                 # whole, or not there at all
        except (OSError, subprocess.TimeoutExpired) as e:
            print(f"digitalis: The lock screen's pictures weren't drawn.\n  {e}", file=sys.stderr)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
            cols.unlink(missing_ok=True)
        # The mode may have changed meanwhile. That switch started a build of its own, which waits
        # for this lock, so use what fits the present mode, or nothing.
        now = load_palette()["mode"][load_state()["mode"]]
        ok = lock_art(now, build=False)
        try:
            dirs = sorted((d for d in LOCK_DIR.iterdir() if d.is_dir() and d.name != lock_key(now)),
                          key=lambda d: d.stat().st_mtime, reverse=True)
            # Never remove a built-in mode's pictures, or the next lock in it shows another mode's.
            pinned = {lock_key(m2) for b, m2 in load_palette()["mode"].items() if b in BUILTIN_MODES and not m2.get("drift")}
            sets = [d for d in dirs if not d.name.startswith((".", "i")) and d.name not in pinned]
            drift = [d for d in dirs if d.name.startswith("i")]
            for d in dirs:
                if (d.name.startswith(".") and time.time() - d.stat().st_mtime > 600 or d in sets[LOCK_KEEP - 1:]
                        or d in drift[LOCK_DRIFT_KEEP - 1:]):
                    shutil.rmtree(d, ignore_errors=True)
        except OSError:
            pass
        return ok


# Exit codes of widgets/lock/lock.py: a password unlocked; another lock screen holds the session.
LOCK_OPENED, LOCK_TAKEN = 0, 3
HYPRLOCK_CONF = CONF / "hypr" / "hyprlock-safe.conf"      # needs no other file
LOCKER = [sys.executable, str(REPO / "widgets" / "lock" / "lock.py")]
# Times in seconds. How long a lock screen has to get the lock, which takes about 0.5.
LOCK_UP_S = 10.0
# For hyprlock where nobody can tell whether it works: enough to type a password.
LOCK_TRY_S = 60.0
LOCK_OUT_S = 1.0            # for hyprlock to end, and Hyprland to notice
LOCK_BEAT_S = 15.0          # of silence, twice in a row: the lock screen hangs
LOCK_STALE_S = 1.0          # between two looks at a `digitalis lock` that doesn't end
LOCK_AGAIN_S = 2.0          # until the next round, doubling up to 30
LOCKDEAD_MS = 1000          # ms, Hyprland's default for misc:lockdead_screen_delay
# `digitalis sleep` waits this long for the lock, which is two lock screens' turns.
SLEEP_LOCK_S = 25.0
SLEEP_HOLD_S = 4.0          # and for a password that is just unlocking (at most 3)


LOGIND = ("org.freedesktop.login1", "/org/freedesktop/login1", "org.freedesktop.login1.Manager")
LOGIND_SESSION = ("org.freedesktop.login1", "/org/freedesktop/login1/session/auto", "org.freedesktop.login1.Session")


def session_locked() -> bool | None:
    """Return whether Hyprland holds the session locked, or None if it doesn't answer.

    Only this says what a wake-up will show. A lock screen's process doesn't prove it, and logind's
    LockedHint stays set when a lock screen dies. Never take None for a yes or a no.
    """
    now = hypr_json("locked")
    return now["locked"] if isinstance(now, dict) and isinstance(now.get("locked"), bool) else None


def lock_pids() -> list[int]:
    """Return the processes of all lock screens in this session, visible or not.

    `--ready` leaves out a preview of widgets/lock, and boot/lock.py.
    """
    return script_pids("lock", "--ready") + [p for p in pids_named("hyprlock")["hyprlock"] if in_session(p)]


def end_lock_screens(but: int = 0) -> None:
    """Kill every lock screen except `but`, the one that Hyprland has given the lock to.

    One can be left without its supervisor. It would stay after the unlock, and as long as it runs,
    lock_orphaned doesn't notice a later lock that has lost its own.
    """
    for pid in lock_pids():
        if pid != but:
            with contextlib.suppress(OSError):
                os.kill(pid, signal.SIGKILL)         # killing one never opens the session


def cover_handover(on: bool) -> None:
    """Show Hyprland's "lock screen died" picture, not the desktop, while the lock changes hands.

    Hyprland gives a new lock lockdead_screen_delay ms to draw, and shows the desktop meanwhile.
    That is right for an open session, but not for one that is locked already.
    """
    with contextlib.suppress(OSError):
        hypr_ipc(f"keyword misc:lockdead_screen_delay {0 if on else LOCKDEAD_MS}")


def hold_keys() -> None:
    """Keep what is typed from the window behind until the lock is up, for one that no key asked for.

    scripts/lock.sh has done that for a key, and says so. By now the user may have taken the keys back.
    """
    if os.environ.pop("DIGITALIS_KEYS", ""):
        return
    with contextlib.suppress(OSError):
        hypr_ipc("dispatch submap locking")
        spawn(str(CONF / "hypr/scripts/lockkeys.sh"))


def free_keys() -> None:
    """Leave the submap `locking`, which holds back the keys until the lock is up.

    The event makes the modal watcher set the right submap. scripts/lockkeys.sh does the same 2 s
    after the key, in case this never runs.
    """
    with contextlib.suppress(OSError):
        if hypr_ipc("submap").strip() == "locking":
            hypr_ipc("[[BATCH]]dispatch submap reset;dispatch event digitalis:modal-sync")


def keys_back(had: str) -> None:
    """Give the keyboard back after an unlock. `had` is the window that had focus before the lock.

    After an unlock, Hyprland focuses only what is under the pointer: another window, or nothing if
    that is the bar (docs/decisions/0004-modal-submap.md). A menu or panel that was open takes the
    keyboard back by itself, because widgets/common/modal.py watches `.opened`. Otherwise focus the
    window `had`, or the one used last of those in front on the focused screen. The pointer doesn't
    move.
    """
    holders = RUN / "modal.d"
    with contextlib.suppress(OSError):
        (holders / ".opened").unlink(missing_ok=True)
        (holders / ".opened").touch()
    if any(holders.glob("[0-9]*")):
        return
    front = {(m.get("specialWorkspace") or {}).get("id") or (m.get("activeWorkspace") or {}).get("id"): m.get("focused")
             for m in hypr_json("monitors") or ()}
    warps = (hypr_json("getoption cursor:no_warps") or {}).get("int")
    there = [c for c in hypr_json("clients") or () if c.get("mapped") and not c.get("hidden")
             and (c.get("workspace") or {}).get("id") in front and (c["address"] == had or front[c["workspace"]["id"]])]
    if there and warps is not None:
        last = min(there, key=lambda c: (c["address"] != had, c.get("focusHistoryID", 1 << 30)))
        with contextlib.suppress(OSError):
            hypr_ipc(f"[[BATCH]]keyword cursor:no_warps 1;dispatch focuswindow address:{last['address']};"
                     f"keyword cursor:no_warps {warps}")


def lock_orphaned() -> bool:
    """Return whether the session is locked and no lock screen runs, so nobody can type a password.

    `digitalis lock` replaces a lock screen that dies. This is for when both were killed.
    """
    return session_locked() is True and not lock_pids()


def lock_art_args() -> list[str]:
    """Return lock.py's --art for the present mode, or nothing. Never raises, and never waits.

    If the mode's pictures aren't drawn yet, use the newest ones and start drawing.
    """
    def whole(d: Path) -> bool:
        return all((d / f).is_file() for f in LOCK_FILES)
    try:
        d = LOCK_DIR / lock_key(load_palette()["mode"][load_state()["mode"]])
        if whole(d):
            return ["--art", str(d)]
        built = sorted((x for x in LOCK_DIR.glob("[!.]*") if x.is_dir() and whole(x)),
                       key=lambda x: x.stat().st_mtime, reverse=True) if LOCK_DIR.is_dir() else []
        lock_build_later()                          # for the next lock
        # Prefer the same kind: IRIDIUM at another hue rather than another mode.
        same = [x for x in built if x.name.startswith("i") == d.name.startswith("i")]
        if built:
            return ["--art", str((same or built)[0])]
    except Exception as e:  # noqa: BLE001
        print(f"digitalis: The lock screen comes up without its pictures.\n  {e}", file=sys.stderr)
    return []


def away() -> bool:
    """Return whether the lock has to be asked of the desktop. A session whose Hyprland answers is the desktop.

    outside() alone says yes there too, if Hyprland's hyprland.lock is gone. Each `digitalis lock`
    would then ask for another one, and none would lock.
    """
    return outside() and not (in_hyprland() and os.environ.get("WAYLAND_DISPLAY") and hypr_alive())


def in_the_desktop(what: str) -> None:
    """Have the running desktop do `digitalis lock` or `sleep`, which was asked for from outside it.

    A lock screen started from here would miss its display, and end with the ssh connection.
    Raise Fail unless Hyprland says within SLEEP_LOCK_S that the session is locked.
    """
    no = "The screen wasn't locked." if what == "lock" else "The computer wasn't put to sleep."
    if not find_desktop():
        raise Fail(f"{no} No Digitalis desktop of yours is running.\n  loginctl lock-session ID locks another one. loginctl lists them.")
    if what == "sleep" or session_locked() is not True:
        dispatch("exec", f"{shlex.quote(sys.executable)} {shlex.quote(SELF)} {what}")
    end = time.monotonic() + SLEEP_LOCK_S
    while session_locked() is not True:
        if time.monotonic() >= end:
            raise Fail(f"{no} Hyprland hadn't said that it's locked after {SLEEP_LOCK_S:g} seconds.\n  Log: {Path(os.environ['XDG_RUNTIME_DIR'], 'digitalis', 'lock.log')}")
        time.sleep(0.05)
    print("The screen is locked." if what == "lock" else "The screen is locked, and the computer goes to sleep.")


def cmd_lock(_: list[str]) -> None:
    """Handle `digitalis lock`: lock the screen, and stay until the session is open again.

    It ends only when a lock screen reports a right password, when Hyprland says that nothing is
    locked, or when Hyprland has ended. If no lock screen came up, a notification says so. No answer
    from Hyprland is none of these.

    Each round tries the lock screens of lock_screens in turn. A new one can take over from one that
    died, because hyprland.conf sets misc:allow_session_lock_restore.
    """
    if away():
        return in_the_desktop("lock")
    stale, look = None, time.monotonic() + LOCK_STALE_S
    try:
        while not single_instance("lock"):
            # Another supervisor is enough if the session is locked. Holding opening.lock makes sure
            # that no password is just unlocking it.
            if (f := sleeping.hold(shared=True)) is not None:
                with f:
                    if session_locked() is True:
                        return
            if not hypr_alive():
                return
            # The session is open, so the other one is just ending, unless it's stopped and never will.
            if time.monotonic() >= look:
                keeper, look = running_pid("lock"), time.monotonic() + LOCK_STALE_S
                stale = sleeping.retire(stale, {keeper} if keeper else set(), ([b"lock"],))
            time.sleep(0.05)
    except OSError:                                # no room for its files: lock all the same
        pass
    log = lock_log()

    def say(what: str) -> None:
        if log is not None:
            with contextlib.suppress(OSError):
                log.write(f"{time.strftime('%F %T')} {what}\n".encode())
    end_recording()
    screens, pause = lock_screens(say), LOCK_AGAIN_S
    died = session_locked() is not False           # the lock of a lock screen that died
    # Ask for the focused window only if Hyprland has just answered. The lock must not wait for it.
    had = "" if died else (hypr_json("activewindow") or {}).get("address", "")
    if not died:
        hold_keys()
    try:
        while (done := lock_round(screens, log, say, died)) is not True:
            now = session_locked()
            if done == THEIRS:
                if now is False:                   # it has had its password
                    return
            elif now is False or now is None and not in_hyprland():    # nobody to ask
                free_keys()                        # not at every end: Super+L may have been pressed again
                notify("The screen is not locked" if now is False else "The screen may not be locked",
                       "Don't leave it yet. Lock it again. If it still won't lock, save your work and log out."
                       + ("\nlock.log has the details." if log is not None else ""),
                       urgency="critical", tag="digitalis-lock", subject="Lock screen")
                raise Fail(f"The screen {'is not' if now is False else 'may not be'} locked.\n  Log: {RUN / 'lock.log'}")
            if not hypr_alive():
                return
            say(f"again in {pause:g} s")
            time.sleep(pause)
            pause = min(pause * 2, 30.0)
            if done == THEIRS and session_locked() is False:
                return
            died = done != THEIRS
    finally:
        cover_handover(False)
        if session_locked() is False:
            keys_back(had)
            end_lock_screens()
        # lock.py clears logind's LockedHint when it unlocks, but not when it dies. The wallpaper
        # and the password prompt hold back while it is set.
        sh("busctl", "call", *LOGIND_SESSION, "SetLockedHint", "b", "false", timeout=3)


def end_recording() -> None:
    """Stop a recording, which would go on under the lock screen. Never waits for an answer."""
    with contextlib.suppress(OSError), socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
        s.setblocking(False)
        s.connect(str(RUN / "snap.sock"))
        s.send(b"stop")


def lock_log():
    """Return lock.log, opened unbuffered, or None if it can't be written.

    A lock screen that writes to a full disk fails at its first line, so the lock goes on without a
    log.
    """
    try:
        f = open(RUN / "lock.log", "ab", buffering=0)
        f.write(f"{time.strftime('%F %T')} lock\n".encode())
        return f
    except OSError:
        return None


def lock_screens(say) -> list[tuple[list[str], dict]]:
    """Return the command and environment of each lock screen, in the order they are tried.

    The second is the first without GPU, pictures or rain. hyprlock needs neither GTK nor Python.
    """
    base = {k: v for k, v in os.environ.items() if k not in WIDGET_ONLY}
    try:
        env = {**base, **widget_env()}
    except Exception as e:  # noqa: BLE001 - lock, whichever GPU draws it
        say(f"{type(e).__name__}: {e}")
        env = base
    return [([*LOCKER, *lock_art_args()], env), ([*LOCKER, "--plain"], {**env, "GSK_RENDERER": "cairo"}),
            (["hyprlock", "-c", str(HYPRLOCK_CONF)], base)]


THEIRS, HUNG = "somebody else's", "hung"


def lock_round(screens, log, say, died: bool) -> bool | str:
    """Try each lock screen, and return True once one has unlocked the session.

    False if none did. THEIRS, a string, if another program's lock screen holds the session.

    Args:
        died: The session is still locked by a lock screen that died.
    """
    for cmd, env in screens:
        ours = cmd[0] != "hyprlock"
        say(" ".join(cmd[1:] if ours else cmd))
        # Set this each time: a reload of Hyprland's config resets it, and a killed `digitalis lock`
        # may have left it on.
        cover_handover(died or session_locked() is not False)
        rc = lock_run(cmd, env, log if log is not None else subprocess.DEVNULL, say, ours)
        say(f"ended ({rc})")
        if rc == LOCK_OPENED and (ours or not still_locked()):
            return True
        locked = session_locked()
        if ours and rc == HUNG and locked is False:
            return True                            # it hung just after it had unlocked
        # lock.py returns LOCK_TAKEN for any lock that it didn't get. Another program holds it only
        # if Hyprland says locked, and that isn't the lock of one that died.
        if ours and rc == LOCK_TAKEN and not died and locked is True:
            return THEIRS
        died = died or locked is not False
    return False


def still_locked() -> bool:
    """Return whether the session is still locked after hyprlock has ended well.

    hyprlock also does that if another lock screen holds the session. Ask twice, because Hyprland
    may not have heard of the unlock yet.
    """
    if session_locked() is not True:
        return False
    time.sleep(LOCK_OUT_S)
    return session_locked() is True


def lock_run(cmd: list[str], env: dict, out, say, ours: bool) -> int | str:
    """Run one lock screen until it ends, and return its exit status or a word for what went wrong.

    One that doesn't come up, or hangs, is killed so that the next has its turn. widgets/lock
    reports through --ready: once when it has the lock, then every second from its main loop.
    Silence counts only while Hyprland answers, because Hyprland may be what it waits for.

    The last argument says whether it is widgets/lock and not hyprlock.
    """
    # For hyprlock there is only Hyprland's word that the session is locked. If it was locked
    # before, one that hangs looks like one that works, so there it gets LOCK_TRY_S to type a
    # password and is then replaced. It can also unlock after a sleep with a password typed before
    # it (docs/decisions/0017-three-lock-screens.md).
    pipe, late = None, False
    t0, before = time.monotonic(), None if ours else session_locked()
    try:
        pipe = os.pipe() if ours else None
        try:
            p = subprocess.Popen([*cmd, "--ready", str(pipe[1])] if pipe else cmd, env=env, stdin=subprocess.DEVNULL,
                                 stdout=out if ours else subprocess.DEVNULL, stderr=out, pass_fds=pipe[1:] if pipe else ())
        finally:
            if pipe:
                os.close(pipe[1])
    except OSError as e:
        if pipe:
            os.close(pipe[0])
        return f"not started: {e.strerror}"
    up, silent = False, 0
    if ours:
        with open(pipe[0], "rb", buffering=0) as f:
            while silent < (2 if up else 1):
                beat = select.select([f], [], [], LOCK_BEAT_S if up else LOCK_UP_S)[0]
                if not beat:
                    silent = silent + 1 if session_locked() is not None else 0
                    beat = select.select([f], [], [], 0)[0]     # asking took a moment, so look again
                if beat:
                    if not f.read(64):               # it has ended, or is about to
                        return p.wait()
                    if not up:
                        free_keys()
                        end_lock_screens(but=p.pid)
                    up, silent = True, 0
    else:
        while p.poll() is None:
            now = session_locked()
            if now is False:
                before = False
            elif now and before is False:
                return p.wait()
            if late:
                break
            late = time.monotonic() - t0 >= (LOCK_UP_S if now is False else LOCK_TRY_S)
            with contextlib.suppress(subprocess.TimeoutExpired):
                # Late, it may have been up unnoticed and be ending just now, so give it longer.
                p.wait(LOCK_OUT_S if late else 0.1)
        if p.returncode is not None:
            return p.returncode
    why = HUNG if up else "not up"
    say(why)
    p.kill()
    p.wait()
    return why


def preparing_for_sleep() -> bool | None:
    """Return whether logind says that the computer is about to sleep, or None without an answer."""
    r = sh("busctl", "get-property", *LOGIND, "PreparingForSleep", capture=True, timeout=2)
    return {"b true": True, "b false": False}.get(r.stdout.strip()) if r else None


def cmd_sleep(_: list[str]) -> None:
    """Handle `digitalis sleep`: lock, then suspend, but only once Hyprland says that it is locked.

    From before that check until logind has announced the sleep, this holds opening.lock, so that no
    password can unlock the session in between (common/sleeping.py). The session's guard holds it
    from then on. If the lock can't be confirmed, the computer stays awake and says so.
    """
    if away():
        return in_the_desktop("sleep")
    before = sleeping.slept()
    try:
        if not single_instance("sleep"):
            return
        hold = sleeping.hold(SLEEP_HOLD_S, shared=True)
    except OSError as e:
        not_asleep(f"The lock can't be held shut on the way to sleep ({e.strerror}).")
    if hold is None or sleeping.slept_since(before):
        return                                       # a password is unlocking, or it has just slept
    with hold:
        end, asked = time.monotonic() + SLEEP_LOCK_S, False
        while session_locked() is not True:
            if not asked:
                asked = spawn(sys.executable, SELF, "lock")
            if time.monotonic() >= end:
                not_asleep(f"Hyprland hadn't said that the screen was locked after {SLEEP_LOCK_S:g} seconds.")
            time.sleep(0.05)
        ask_sleep()


def not_asleep(why: str) -> None:
    notify("The computer is still awake",
           "The lock couldn't be confirmed, so it didn't sleep.\nBefore you leave, lock it and see that it does.",
           urgency="critical", tag="digitalis-lock", subject="Lock screen")
    raise Fail("The computer is still awake, because the lock couldn't be confirmed.\n"
               f"  Before you leave, lock it and see that it does.\n  Reason: {why}\n  Log: {RUN / 'lock.log'}")


def ask_sleep() -> None:
    """Suspend through logind, which tells every program first and then answers."""
    try:
        r = subprocess.run(["systemctl", "suspend"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                           stderr=subprocess.PIPE, text=True, errors="replace", timeout=30)
        why = r.stderr.strip() or "systemd refused, and gave no reason." if r.returncode else ""
    except subprocess.TimeoutExpired:
        why = ""                                     # slow to answer: it sleeps when it can
    except OSError as e:
        why = str(e)
    if why:
        notify("The computer didn't go to sleep", why.splitlines()[-1], urgency="critical", tag="digitalis-power", subject="Power")
        raise Fail("The computer didn't go to sleep.\n  " + why.replace("\n", "\n  "))


def cmd_lockart(args: list[str]) -> None:
    """Handle `digitalis lockart`: say whether the lock screen has the mode's pictures, or draw them.

    A mode switch runs `lockart build` in the background. Neither form locks the screen.
    """
    if args == ["build"]:
        if not lock_build():
            raise Fail("The lock screen's pictures weren't drawn. It locks without them.\n"
                       f"  python3 \"{REPO / 'boot' / 'lock.py'}\" render --out DIR shows why.")
    elif args:
        usage("lockart")
    mode = load_state()["mode"]
    d = LOCK_DIR / lock_key(load_palette()["mode"][mode])
    built = all((d / f).is_file() for f in LOCK_FILES)
    print(f"Lock screen pictures · {mode} · {'built' if built else 'not built'}\n  {d}")
