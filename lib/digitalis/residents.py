"""Start, stop and restart the programs that stay, and the messages that show or hide a widget."""
from __future__ import annotations

import contextlib
import fcntl
import os
import signal
import subprocess
import sys
import time
from collections.abc import Callable
from importlib import import_module
from pathlib import Path

from common import procs
from common.panels import PANEL_NAMES

from .base import CONF, REPO, RUN, SELF, STATE_DIR, Fail, usage
from .proc import (
    all_of, fifo_say, found_again, gone, notify, once_started, ping, running_pid, send_word, sh, single_instance, spawn, start_daemon, starting_pid, stop_all,
    stop_proc, stopped_mark, tell,
)
from .hypr import hypr_alive, hypr_ipc
from .services import SERVICE
from .state import load_state, state_change
from .gpu import widget_env


def menu_tell(word: str) -> bool:
    """Send one word to the menus, such as launcher or close. Return False if they don't run."""
    return bool(running_pid("menu")) and fifo_say("menu.fifo", word)


def service(name: str, verb: str = "start", args: tuple[str, ...] | None = None) -> bool | None:
    """Start, stop or restart a program of services.py. False: it ran already, or another call is starting it.

    A start does nothing if it runs. After a stop, the session's watch leaves it stopped until a
    start. A program with a start function of its own can only be started here, without `args`. A
    supervisor without one, such as the lock's, can't be: it takes its own lock.

    args: The program gets these in place of the ones in services.py.
    """
    s = SERVICE[name]
    if verb != "start" and s.start or not (s.start or s.script.startswith("widgets/")):
        raise ValueError(f"{name} has its own way to {verb}")
    if s.start:
        module, _, fn = s.start.partition(":")
        return getattr(import_module(f".{module}", __package__), fn)()
    stopped_mark(name, verb == "stop")
    # The watch may be starting it at this moment: a stop then has to find that one too.
    if verb in ("stop", "restart") and not stop_all(name, s.stop_wait) and (pid := starting_pid(name, 5.0)):
        stop_proc(pid, s.stop_wait)
    if verb != "stop":
        return start_daemon(name, sys.executable, str(REPO / s.script), *(s.args if args is None else args),
                            env=widget_env() if s.draws else None, log=RUN / f"{name}.log")
    return None


def told_already() -> bool:
    """Return whether dg.sh or menu.sh has sent this key's word, and saw no sign of life."""
    return bool(os.environ.pop("DIGITALIS_TOLD", ""))


# How long a program may show no sign of life before it is ended: doing nothing, and in all. Time in
# which Hyprland stands still doesn't count, because a program waits for the same GPU then. After
# LOOK_MOST it is left alone in any case.
FROZEN_S, FROZEN_MOST, LOOK_MOST = 3.0, 10.0, 25.0


def heard(name: str) -> bool:
    """Return whether a program takes the word that it was sent. If it hangs, end it and return False.

    A word waits until the program reads it. So one that is only busy must not get it again: the
    second one would close what the first one opened.
    """
    import select                                        # late, both: most commands never need them
    import socket

    def main_thread() -> list[str]:
        """Its state, and the processor time that it used. A thread beside it can work while it hangs."""
        f = procs.stat(f"{pid}/task/{pid}")
        return [f[procs.STATE], f[procs.USER], f[procs.SYSTEM]] if f else []

    pid, where = 0, SERVICE[name].socket
    with socket.socket(socket.AF_UNIX) as s, open(RUN / f"{name}.frozen", "w") as turn:
        asked, idle, busy, was, end = False, 0.0, 0.0, [], time.monotonic() + LOOK_MOST
        while idle < FROZEN_S and idle + busy < FROZEN_MOST:
            t = time.monotonic()
            try:
                if not asked:
                    s.settimeout(0.2)
                    s.connect(str(RUN / where))
                    s.sendall(ping(where))
                    asked = True
                if select.select([s], [], [], 0.2)[0]:
                    return True
            except (BlockingIOError, TimeoutError):      # its queue is full
                time.sleep(0.2)
            except OSError:                              # it has just ended
                return False
            took = time.monotonic() - t
            pid = pid or running_pid(name) or found_again(name) or 0
            if not pid:                                  # nothing tells which process it is
                return True
            try:
                fcntl.flock(turn, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:                      # another key sees to it
                return True
            if not (now := main_thread()):
                return False
            try:
                hypr_ipc("submap")                       # comes back once Hyprland goes on
            except OSError:
                if not hypr_alive() or time.monotonic() > end:
                    return True
                continue
            if now != was or now[0] == "D":
                busy += took
            else:
                idle += took
            was = now
        with open(RUN / f"{name}.log", "a") as log:
            print(f"digitalis: no sign of life for {idle + busy:.0f} s, so it is ended and started again", file=log)
        stop_all(name, 0.5)                              # it can't finish anything
        return False


def tell_or_start(name: str, tell_it: Callable[[], bool], args: tuple[str, ...]) -> None:
    """Tell a program what a key asks for, or start it with `args`, which do the same.

    One that hangs is ended first. The session's watch can start it in between. It then has none of
    `args`, so tell it after all.
    """
    if (told_already() or once_started(name, tell_it)) and heard(name):
        return
    if service(name, "start", args) is False:
        once_started(name, tell_it)


VERBS = ("start", "restart", "stop")


def cmd_zones(args: list[str]) -> None:
    """Handle `digitalis zones`: zones for a dragged window. on, off and toggle are the setting.

    The program runs either way, for the shortcuts and the edges of windows. It reads the setting again
    for the word "zones".
    """
    runs = load_state()["zones"]
    if not args:
        print("on" if runs else "off")
        return
    want = args[0]
    if want == "toggle":
        want = "off" if runs else "on"
    if len(args) > 1 or want not in ("on", "off", *VERBS):
        usage("zones")
    if want in VERBS:
        service("zones", want)
        return
    with state_change() as st:
        st["zones"] = want == "on"
    if not send_word("zones", "zones"):
        service("zones", "start")


def cmd_overview(args: list[str]) -> None:
    """Handle `digitalis overview`: a word on its socket, or start it with that word."""
    want = args[0] if args else "toggle"
    if len(args) > 1 or want not in ("toggle", "open", "close", *VERBS):
        usage("overview")
    if want in VERBS:
        service("overview", want)
    elif want == "close":
        send_word("overview", want)
    else:
        tell_or_start("overview", lambda: send_word("overview", want), ("--show",))


QUICK_PANELS = (*PANEL_NAMES, "local")       # local: the user's own, ~/.config/digitalis/quick.local.py


def cmd_quick(args: list[str]) -> None:
    """Handle `digitalis quick`: a word on the panels' socket.

    widgets/common/protocol.py lists the words. Without the program no panel is open, so `close` and
    `hush` don't start it.
    """
    want = args[0] if args else "audio"
    if want not in (*QUICK_PANELS, *VERBS, "close", "hush") or len(args) > (2 if want == "hush" else 1):
        usage("quick", " ".join(QUICK_PANELS))
    if want == "local" and not (STATE_DIR / "quick.local.py").is_file():
        raise Fail("There's no panel of your own yet. docs/guides/extend.md says how to make one.")
    if want in VERBS:
        service("quick", want)
    elif want == "close":
        quick_close()
    elif want == "hush":
        send_word("quick", f"hush {args[1] if len(args) > 1 else ''}")
    else:
        tell_or_start("quick", lambda: send_word("quick", f"toggle {want}"), ("--open", want))


def cmd_hud(args: list[str]) -> None:
    """Handle `digitalis hud`: show or hide the console, or start it if it doesn't run."""
    if args and (len(args) > 1 or args[0] not in VERBS):
        usage("hud")
    if args:
        service("hud", args[0])
    else:
        tell_or_start("hud", lambda: tell("hud", signal.SIGUSR1), ())


# How long `digitalis modal release` waits for a program to let go. A layer does so with its next
# frame, and that took up to 0.9 s on a busy computer. Time in which Hyprland stands still doesn't
# count: both wait for the GPU then. LET_GO_MOST ends it in any case.
LET_GO_S, LET_GO_MOST = 2.0, 15.0


def holders_since(asked: int) -> list[int]:
    """Return the processes that have held the keyboard since before `asked`, on the monotonic clock in ns.

    The name of a record has the process's start time, because a PID is used again. A record that is
    newer belongs to a menu that has just opened.
    """
    held = []
    for f in (RUN / "modal.d").glob("[0-9]*"):
        with contextlib.suppress(ValueError, OSError, IndexError):
            pid, _, start = f.name.partition(".")
            if int(pid) == os.getpid() or procs.born(pid) != start:
                continue
            since = (f.read_text().splitlines()[1:] or ["0"])[0].split()[0]
            if int(since) < asked and not gone(int(pid)):
                held.append(int(pid))
    return held


def cmd_modal(args: list[str]) -> None:
    """Handle `digitalis modal`: the watcher of the keyboard, and what can be done by hand.

    `status` and `sync` both set the submap again. `status` also lists who holds the keyboard.
    docs/develop/keyboard-focus.md
    """
    want = args[0] if args else "start"
    if len(args) > 1 or want not in (*VERBS, "status", "sync", "release"):
        usage("modal")
    script = REPO / "widgets" / "common" / "modal.py"
    if want == "release":
        # 1. Ask every holder to release the keyboard: a notice in modal.d, then each program's own
        #    word, for one that doesn't follow the notices.
        # 2. End a process that still holds it after LET_GO_S, with SIGKILL if its main loop hangs.
        asked = time.monotonic_ns()                  # the clock of the records
        with contextlib.suppress(OSError):
            notice = RUN / "modal.d" / ".release"
            notice.unlink(missing_ok=True)
            notice.touch()
        menu_tell("close")
        quick_close()
        sh(str(CONF / "hypr" / "scripts" / "dg.sh"), "overview", "close", timeout=2)
        waited = 0.0
        while (held := holders_since(asked)) and waited < LET_GO_S and time.monotonic_ns() - asked < LET_GO_MOST * 1e9:
            time.sleep(0.05)
            with contextlib.suppress(OSError):
                hypr_ipc("submap")                   # comes back once Hyprland goes on
                waited += 0.05
        for pid in held:
            print(f"digitalis: Process {pid} didn't let go of the keyboard, so it's being stopped.", file=sys.stderr)
            stop_proc(pid, timeout=1.0)
        sh(sys.executable, str(script), "sync", timeout=5)
        return
    if want in ("status", "sync"):
        r = subprocess.run([sys.executable, str(script), "sync"], capture_output=True, text=True)
        holders = sorted(f.name for f in (RUN / "modal.d").glob("[0-9]*"))
        print(f"Hyprland shortcuts · {r.stdout.strip() or r.stderr.strip()}")
        for h in holders:
            # The name, then the time and the kind (modal or system). See modal.py.
            try:
                name, _, more = (RUN / "modal.d" / h).read_text().strip().partition("\n")
                kind = more.partition(" ")[2]
                print(f"  Keyboard held by {name}{' (system)' if kind == 'system' else ''} (PID {h.split('.')[0]})")
            except OSError:
                pass
        print(f"Keyboard watcher · {'running' if running_pid('modal') else 'not running'}")
        return
    service("modal", want)


def cmd_osd(args: list[str]) -> None:
    """Handle `digitalis osd`: the card for volume, brightness, the microphone and Caps Lock.

    config/hypr/scripts/hwkeys.sh also starts it, if a key finds it missing.
    """
    want = args[0] if args else "start"
    if len(args) > 1 or want not in VERBS:
        usage("osd")
    service("osd", want)


def cmd_thaw(args: list[str]) -> None:
    """Handle `digitalis thaw`: the helper that wakes terminals after a change of workspace.

    It exits at once on a Hyprland that doesn't need it.
    docs/decisions/0006-waking-suspended-windows.md
    """
    want = args[0] if args else "start"
    if len(args) > 1 or want not in VERBS:
        usage("thaw")
    service("thaw", want)


def children(pid: int) -> list[int]:
    try:
        return [int(p) for p in Path(f"/proc/{pid}/task/{pid}/children").read_text().split()]
    except (OSError, ValueError):
        return []


def cmd_auth(args: list[str]) -> None:
    """Handle `digitalis auth`: the password prompt, a polkit agent.

    `watch` is its supervisor. `stock` goes back to hyprpolkitagent, which also takes over if the
    prompt can't register with polkitd.
    """
    want = args[0] if args else "start"
    if len(args) > 1 or want not in ("start", "restart", "stock", "watch"):
        usage("auth")
    if want == "watch":
        return auth_watch()
    if want in ("restart", "stock"):
        # Stop the supervisor too, and first. Between two tries it runs no agent, and would keep a
        # new supervisor out, or start its agent over the one that was asked for.
        watches = all_of("auth-watch")
        started = [p for watch in watches for p in children(watch)]
        for watch in watches:
            stop_proc(watch, 1.0)
        for p in {*all_of("auth"), *started}:
            stop_proc(p, 3.0)
    if want == "stock":
        sh("systemctl", "--user", "start", "hyprpolkitagent", timeout=10)
    else:
        auth_start()


def auth_start() -> None:
    """Start the prompt's supervisor in place of hyprpolkitagent, unless the prompt runs."""
    if running_pid("auth"):
        return
    # polkitd accepts one agent in a session, so stop the other one first.
    sh("systemctl", "--user", "stop", "hyprpolkitagent", timeout=10)
    RUN.mkdir(parents=True, exist_ok=True)
    # No widget_env here: it is for the agent. With it, this supervisor would load GTK 4 and the
    # Vulkan driver, 42 MB in place of 10.
    spawn(sys.executable, SELF, "auth", "watch", log=RUN / "auth.log")


AUTH_AGENT = [sys.executable, str(REPO / SERVICE["auth"].script)]
# Seconds before another try when neither agent starts. It doubles each time, up to 10 minutes.
AUTH_AGAIN_S = 30.0


# systemd calls hyprpolkitagent active as soon as it starts. It counts once it has stayed up this
# many seconds.
AUTH_SETTLE_S = 2.0


def stock_agent_up() -> bool:
    """Return whether hyprpolkitagent runs and stays up.

    This blocks for AUTH_SETTLE_S if it is active. The invocation ID must be the same at both looks.
    One that crashes is started again under a new ID.
    """
    def active() -> list[str]:
        r = sh("systemctl", "--user", "show", "-P", "ActiveState", "-P", "InvocationID", "hyprpolkitagent", capture=True)
        said = r.stdout.split() if r else []
        return said if len(said) == 2 and "active" in said else []
    first = active()
    if not first:
        return False
    time.sleep(AUTH_SETTLE_S)
    return active() == first


def auth_watch() -> None:
    """Keep a password prompt available for the whole session.

    Without an agent, pkexec and every other request for a password fail. Start the agent again
    after a crash. After three within a minute, start hyprpolkitagent. Return once that stays up. If
    neither starts, try again with growing pauses. Return if the agent was stopped on purpose (exit
    status 0), or if it has started hyprpolkitagent itself (3).
    """
    if not single_instance("auth-watch", wait=3.0):   # two would each start an agent
        return
    lock = open(RUN / "auth.lock", "a")              # the agent gets it, as from start_daemon
    with contextlib.suppress(OSError):
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    crashes: list[float] = []
    pause = AUTH_AGAIN_S
    while True:
        rc = subprocess.run(AUTH_AGENT, stdin=subprocess.DEVNULL, env={**os.environ, **widget_env()}, pass_fds=(lock.fileno(),)).returncode
        if rc == 0:                                  # stopped with SIGTERM
            return
        if rc != 3:                                  # 3: see fall_back in widgets/auth/auth.py
            now = time.monotonic()
            crashes = [t for t in crashes if now - t < 60] + [now]
            how = f"signal {-rc}" if rc < 0 else f"exit {rc}"
            print(f"auth: agent died ({how}), {'handing over' if len(crashes) >= 3 else 'restarting'}",
                  file=sys.stderr, flush=True)
            if len(crashes) < 3:
                time.sleep(0.5)
                continue
            crashes = []
            sh("systemctl", "--user", "start", "hyprpolkitagent", timeout=10)
        if stock_agent_up():
            if rc != 3:
                notify("The standard password prompt has taken over", "The Digitalis one stopped working.\nIt's tried again at your next login.",
                       tag="digitalis-auth", subject="Password prompt")
            return
        if pause == AUTH_AGAIN_S:
            notify("Apps can't ask for your password right now",
                   f"Digitalis tries again in {pause:g} seconds.\nauth.log has the details.",
                   urgency="critical", tag="digitalis-auth", subject="Password prompt")
        print(f"auth: no agent could start: ours again in {pause:g} s", file=sys.stderr, flush=True)
        time.sleep(pause)
        pause = min(pause * 2, 600.0)


def cmd_shot(args: list[str]) -> None:
    """Handle `digitalis shot`: a word on the capture toolbar's socket, or start it with that word.

    `stop` ends a recording. `quit` ends the program, which finishes a recording first.
    """
    want = args[0] if args else "ui"
    msgs = {"ui": "toggle shot", "region": "toggle shot area", "area": "toggle shot area", "screen": "screen",
            "full": "screen", "window": "window", "record": "toggle rec", "rec": "toggle rec", "stop": "stop"}
    if len(args) > 1 or (want not in msgs and want not in ("start", "restart", "quit")):
        usage("shot")
    if want in ("start", "restart", "quit"):
        service("snap", "stop" if want == "quit" else want)
    elif want == "stop":
        if send_word("snap", msgs[want]) and not heard("snap"):
            service("snap", "start")                 # it says where the film is
    else:
        tell_or_start("snap", lambda: send_word("snap", msgs[want]), ("--do", msgs[want]))


def quick_close() -> None:
    send_word("quick", "close")
