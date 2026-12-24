"""The start of a session, and its end: log out, restart and shut down."""
from __future__ import annotations

import contextlib
import os
import signal
import subprocess
import sys
import time

from .base import RUN, SELF, Fail, usage
from .proc import (
    copies, gone, in_session, notify, pids_named, running_pid, sh, signal_proc, single_instance, spawn, stop_all, terminal,
)
from .services import SERVICES, SUPERVISORS
from .hypr import dispatch, hypr_alive, hypr_ipc, hyprctl, hyprland_version, windows_now
from .state import DEFAULT_STATE, DRIFT_MODE, load_state, state_change, theme_lock
from .gpu import app_gpu_env
from .residents import cmd_hud, cmd_modal, cmd_overview, cmd_quick, cmd_shot, cmd_thaw, cmd_zones
from .looks import apply_font_rendering
from .render import render_all
from .switch import drift_start
from .wall import cmd_wall
from .kbd import kbd_probe, kbd_run
from .menus import cmd_menus
from .bar import bar_strays
from .closing import CLOSE_WAIT_S, close_windows, end_windows

from common.protocol import BAR_KBD

# The restart or shutdown comes at most this many seconds after it is scheduled.
SESSION_END_MARGIN = 6
SESSION_END = {"logout": None, "reboot": ["systemctl", "reboot"],
               "firmware": ["systemctl", "reboot", "--firmware-setup"], "poweroff": ["systemctl", "poweroff"]}


def app_name(c: dict) -> str:
    """Return the name of a window's app as the menus show it (org.gnome.Nautilus is Files)."""
    from common.apps import app_name as named      # late: it loads gi
    name = named(c.get("initialClass") or c.get("class") or "")
    return name[:1].upper() + name[1:] or c.get("title") or "A window"


def and_list(names: list[str]) -> str:
    """Return 'Files', 'Files and GIMP' or 'Files, GIMP and Text Editor'."""
    return " and ".join(filter(None, (", ".join(names[:-1]), names[-1])))


def confirm_end(how: str, rest: list[dict], timeout: float = 60.0) -> bool:
    """Ask whether to go on although some windows didn't close.

    Return True only if the user clicks the notification. This blocks for about `timeout` seconds at
    most. A dismissal, no answer or no way to ask is a no, because ending an app that has a question
    open loses its work.
    """
    verb = {"logout": "Log out", "poweroff": "Shut down", "firmware": "Restart to UEFI setup"}.get(how, "Restart")
    event = {"logout": "Logout", "poweroff": "Shutdown"}.get(how, "Restart")
    result = {"logout": "logs out anyway", "poweroff": "shuts down anyway", "firmware": "opens UEFI setup"}.get(how, "restarts anyway")
    names = sorted({app_name(c) for c in rest})
    listed = and_list(names)
    if len(listed) <= 26:
        title, who = f"{event} is waiting for {listed}", "It" if len(names) == 1 else "They"
    elif len(names) == 1:
        title, who = f"{event} is waiting for an app", names[0] if len(names[0]) <= 40 else names[0][:39] + "…"
    else:
        title, who = f"{event} is waiting for {len(names)} apps", listed if len(names) < 4 else and_list([*names[:2], f"{len(names) - 2} more"])
    body = (f"{who} may have unsaved work.\nRight-click to keep working.\n"
            f"Left-click {result}. Unsaved work is lost.\n"
            f"With no answer in {timeout:g} seconds, it's called off.")
    try:                                             # not notify-send -A: see widgets/common/notify.py
        from common import notify as cards
    except Exception as e:  # noqa: BLE001 (no way to ask is a no)
        print(f"digitalis: can't ask: {e}", file=sys.stderr)
        return False
    return cards.ask(title, body, (("default", f"{verb} anyway"),), subject="Power", urgency="critical",
                     tag="digitalis-power", expire_ms=int(timeout * 1000), wait=timeout + 5) == "default"


def stop_residents() -> None:
    """End what the session started, supervisors first, because they would start the rest again.

    logind leaves a session's processes running after a logout, and they would keep their locks for
    the next login. The keyboard lighting is left alone: ending it writes to the keyboard, and it
    ends by itself.
    """
    for name in SUPERVISORS:
        stop_all(name, 2.0)
    pids = [p for there in copies(*(s.name for s in SERVICES if s.name not in ("kbd", *SUPERVISORS))).values() for p in there]
    for f in RUN.glob("*.pid"):
        if f.stem not in ("kbd", "session-end", *SUPERVISORS) and (pid := running_pid(f.stem)):
            pids += [pid] if pid not in pids else []
    found = pids_named("waybar", "hypridle", "mako")
    pids += [p for ps in found.values() for p in ps if in_session(p)] + bar_strays()
    for pid in pids:
        with contextlib.suppress(OSError):
            os.kill(pid, signal.SIGTERM)
    end = time.monotonic() + 3.0
    while time.monotonic() < end and not all(gone(p) for p in pids):
        time.sleep(0.05)
    # Waybar can leave its tray watcher behind, which waits on D-Bus and never ends.
    for pid in bar_strays():
        with contextlib.suppress(OSError):
            os.kill(pid, signal.SIGTERM)


def session_end(how: str) -> None:
    """Log out, restart or shut down.

    Every window closes before Hyprland exits, and Hyprland exits before the computer restarts. In
    any other order Hyprland 0.53 or its watchdog crashes: docs/decisions/0007-end-of-session.md
    docs/develop/architecture.md#the-end-of-the-session has the steps.

    The first call only starts a process for it. The session goes on if the user doesn't confirm, if
    Hyprland doesn't answer, or if systemd refuses.
    """
    if how not in SESSION_END:
        usage("session end")
    if os.environ.get("DIGITALIS_SESSION_END") != how:
        # Go on in a process of its own: the terminal or menu that asked is about to close.
        RUN.mkdir(parents=True, exist_ok=True)
        spawn(sys.executable, SELF, "session", "end", how, env={"DIGITALIS_SESSION_END": how}, log=RUN / "session-end.log")
        return
    if not single_instance("session-end"):
        return
    say = lambda text: print(f"{time.strftime('%H:%M:%S')} {text}", file=sys.stderr, flush=True)
    say(f"{how}: closing the windows")
    with contextlib.suppress(OSError):
        hypr_ipc("keyword animations:enabled 0")     # or a closed window lives until its fade ends
    for _ in range(3):
        if (clients := windows_now()) is not None or not hypr_alive():
            break
    else:
        say("Hyprland doesn't say what is open: the session stays")
        hyprctl("reload")                            # turns the animations on again
        notify("Nothing was closed", "Hyprland didn't say which windows are open, so your session stays open.",
               urgency="critical", tag="digitalis-power", subject="Power")
        return
    rest = close_windows(clients or [], CLOSE_WAIT_S)
    if rest:
        say("still open: " + ", ".join(sorted({str(c.get("class")) for c in rest})))
        if not confirm_end(how, rest):
            say("not confirmed: the session stays")
            hyprctl("reload")                        # turns the animations on again
            return
        if rest := end_windows(rest):
            say("would not end: " + ", ".join(sorted({str(c.get("class")) for c in rest})))
    time.sleep(0.3)                                  # Hyprland drops the windows when it next draws
    cmd = SESSION_END[how]
    if cmd:
        # WORKAROUND(hyprland 0.53, docs/decisions/0007-end-of-session.md): if logind ends
        # the session while Hyprland runs, start-hyprland crashes. So schedule the restart, end
        # Hyprland, and then run the command again without a delay, which replaces the schedule. If
        # something blocks the restart, systemd refuses here, before anything has ended.
        r = subprocess.run([*cmd, f"--when=+{SESSION_END_MARGIN}s"], stdin=subprocess.DEVNULL,
                           stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
        if r.returncode:
            say(f"{' '.join(cmd)}: {r.stderr.strip()}")
            if how == "firmware":            # systemctl sets the firmware's flag before it asks
                sh("busctl", "call", "org.freedesktop.login1", "/org/freedesktop/login1",
                   "org.freedesktop.login1.Manager", "SetRebootToFirmwareSetup", "b", "false", timeout=5)
            hyprctl("reload")                        # turns the animations on again
            notify("The system refused to " + {"poweroff": "shut down", "firmware": "restart to UEFI setup"}.get(how, "restart"),
                   "Your session is still open, but apps may have closed. session-end.log has the details.",
                   urgency="critical", tag="digitalis-power", subject="Power")
            return
        say(f"{' '.join(cmd)} in {SESSION_END_MARGIN} s at the latest")
    say("stopping the session's daemons")
    stop_residents()
    sh("systemctl", "--user", "stop", "xdg-desktop-portal-hyprland.service", timeout=5)
    # Otherwise the next login's units get these, and the portal starts against a dead socket.
    sh("systemctl", "--user", "unset-environment", "WAYLAND_DISPLAY", "HYPRLAND_INSTANCE_SIGNATURE", timeout=5)
    say("exit")
    compositor = [p for ps in pids_named("Hyprland", "start-hyprland").values() for p in ps if in_session(p)]
    dispatch("exit")
    if cmd:
        end = time.monotonic() + SESSION_END_MARGIN
        while time.monotonic() < end and not all(gone(p) for p in compositor):
            time.sleep(0.05)
        say("Hyprland has gone" if all(gone(p) for p in compositor) else "Hyprland still there")
        subprocess.run([*cmd], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


# The series that config/ is written for, as Ubuntu 26.04 has it. The pages take it from here.
# docs/decisions/0001-ubuntus-hyprland.md
HYPRLAND_TESTED = (0, 53)


def check_hyprland() -> None:
    """Warn if this Hyprland isn't of the series that the configuration is written for.

    cmd_session calls it once per login. docs/develop/upgrading.md has what other versions change.
    """
    v = hyprland_version()
    if v and v[:2] != HYPRLAND_TESTED:
        have_v, want = ".".join(map(str, v)), ".".join(map(str, HYPRLAND_TESTED))
        title = f"Digitalis isn't tested on Hyprland {have_v}"
        print(f"digitalis: {title}. It's written for {want}.\n  hyprctl configerrors lists what it objects to.", file=sys.stderr)
        notify(title, f"It's written for {want}. Some shortcuts or effects may not work; hyprctl configerrors lists what it objects to.",
               tag="digitalis-version", subject="Hyprland")


def cmd_session(args: list[str]) -> None:
    """Handle `digitalis session`, which Hyprland runs once at login, and `session end HOW`.

    Render the files, then start the programs that stay. The order matters where a comment says so.
    """
    if args[:1] == ["end"] and len(args) == 2:
        return session_end(args[1])
    if args:
        usage("session")
    def no_perf() -> None:                       # never start in performance mode
        with state_change() as s:
            s["perf"] = s["perf_game"] = False
    with theme_lock():
        begin(no_perf)
        # Read the mode here, under the lock: a switch that had it may have changed the mode.
        # This also writes the fragments for effects, performance mode and gaps.
        begin(lambda: render_all(load_state(sure=True)["mode"], quiet=True))
    st = load_state()
    # For every app that Hyprland starts from now on. A reload of its config keeps them.
    for k, v in app_gpu_env().items():
        os.environ[k] = v
        hyprctl("keyword", "env", f"{k},{v}")
    hyprctl("reload")
    begin(check_hyprland)
    begin(cmd_thaw, ["start"])                   # before the first change of workspace
    begin(cmd_modal, ["start"])                  # before a menu can take the keyboard
    if st["mode"] == DRIFT_MODE:
        begin(drift_start)
    if st.get("wall_on", True):
        begin(cmd_wall, ["start"])
    begin(apply_font_rendering)                  # before the GTK widgets below start
    # These stay hidden until a key or the bar asks for them, and then only have to show.
    begin(cmd_quick, ["start"])
    begin(cmd_hud, ["start"])
    begin(cmd_shot, ["start"])
    begin(cmd_overview, ["start"])
    begin(cmd_menus, ["start"])
    if st.get("zones", True):
        begin(cmd_zones, ["start"])
    if st.get("kbd_on"):
        begin(kbd_begin, st)
    if st.get("bootseq", True):
        begin(terminal, SELF, "bootseq", cls="digitalis.boot")


def kbd_begin(st: dict) -> None:
    if kbd_probe().get("writable"):
        kbd_run(st.get("kbd", DEFAULT_STATE["kbd"]))
        signal_proc("waybar", signal.SIGRTMIN + BAR_KBD)   # the bar may have asked before it was up


def begin(fn, *args, **kw) -> None:
    """Run one part of the login. If it fails, say so and return, so that the others still start."""
    try:
        fn(*args, **kw)
    except Exception as e:  # noqa: BLE001
        print(f"digitalis: {e}" if isinstance(e, Fail) else f"digitalis: {getattr(fn, '__name__', fn)}: {type(e).__name__}: {e}",
              file=sys.stderr, flush=True)
