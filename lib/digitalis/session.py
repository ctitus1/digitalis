"""The start of a session, and its end: log out, restart and shut down."""
from __future__ import annotations

import contextlib
import os
import re
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

from .base import CONF, RUN, SELF, Fail, usage
from .proc import (
    all_of, copies, gone, in_session, notify, pids_named, running_pid, sh, single_instance, spawn, starting, stop_all,
    terminal,
)
from .services import SERVICES, SUPERVISORS
from .hypr import dispatch, hypr_alive, hypr_ipc, hypr_json, hyprctl, hyprland_version, windows_now
from .state import DRIFT_MODE, load_state, state_change, theme_lock
from .gpu import app_gpu_env
from .residents import service
from .looks import apply_font_rendering, give_buttons_back
from .render import render_all
from .switch import drift_start
from .autostart import autostart, autostart_end
from .bar import bar_restart, bar_strays
from .closing import CLOSE_WAIT_S, close_windows, end_windows, wait_closed
from common import procs
from common.labels import and_list

# The restart or shutdown comes at most this many seconds after it is scheduled.
SESSION_END_MARGIN = 6
# How long the login's programs take turns in all (wait_turn). The session's watch starts what is
# missing after 20 s.
TURNS_S = 12.0
# How long to wait for a password or another answer.
ASKS_S = 60.0
# How long to wait for apps that ask about unsaved work: finding a name and a folder takes a while.
WINDOWS_S = 180.0
CHOICES = "power-wait"                               # the menu that confirm_end opens
SESSION_END = {"logout": None, "reboot": ["systemctl", "reboot"],
               "firmware": ["systemctl", "reboot", "--firmware-setup"], "poweroff": ["systemctl", "poweroff"]}


def app_name(c: dict) -> str:
    """Return the name of a window's app as the menus show it (org.gnome.Nautilus is Files)."""
    from common.apps import app_name as named      # late: it loads gi
    name = named(c.get("initialClass") or c.get("class") or "")
    return name[:1].upper() + name[1:] or c.get("title") or "A window"


def in_sight(rest: list[dict]) -> bool:
    """Return whether one of these windows is on a workspace that a screen shows. True without an answer."""
    screens = hypr_json("monitors")
    if not isinstance(screens, list):
        return True
    shown = {(m.get(k) or {}).get("id") for m in screens for k in ("activeWorkspace", "specialWorkspace")}
    return any((c.get("workspace") or {}).get("id") in shown for c in rest)


def close_choices(closed, answered: threading.Event) -> None:
    """Close confirm_end's choices once the windows they are about have closed, unless one is picked."""
    from .menus import menu_ask
    while not answered.wait(0.25):
        if closed():
            with contextlib.suppress(Fail):
                if menu_ask({"op": "state"}).get("name") == CHOICES:
                    menu_ask({"op": "close"})


def confirm_end(how: str, rest: list[dict], timeout: float = WINDOWS_S) -> str:
    """Wait for windows that didn't close, with a notification that names their apps.

    Return "closed" as soon as none of them is left, and "force" if the user chooses to end them.
    "" keeps the session: a dismissal, no answer in `timeout` seconds, or no way to ask. Ending an
    app loses its unsaved work, so a click on the notification only opens the choices.
    """
    verb = {"logout": "Log out", "poweroff": "Shut down", "firmware": "Restart to UEFI setup"}.get(how, "Restart")
    event = {"logout": "Logout", "poweroff": "Shutdown"}.get(how, "Restart")
    result = {"logout": "you're logged out", "poweroff": "the computer shuts down"}.get(how, "the computer restarts")
    names = sorted({app_name(c) for c in rest})
    listed = and_list(names)
    it = "it" if len(names) == 1 else "them"
    if len(listed) <= 26:
        title, which = f"{event} is waiting for {listed}", ""
    elif len(names) == 1:
        title, which = f"{event} is waiting for an app", (names[0] if len(names[0]) <= 40 else names[0][:39] + "…") + "\n"
    else:
        title, which = f"{event} is waiting for {len(names)} apps", (listed if len(names) < 4 else and_list([*names[:2], f"{len(names) - 2} more"])) + "\n"
    body = f"{which}Save or close {it}, and {result}.\nClick for other choices. Right-click to stay."
    try:                                             # not notify-send -A: see widgets/common/notify.py
        from common import notify as cards
    except Exception as e:  # noqa: BLE001 (no way to ask is a no)
        print(f"digitalis: can't ask: {e}", file=sys.stderr)
        return ""
    closed = lambda: not wait_closed(rest, 0)
    if not in_sight(rest):                           # its question would wait on the scratchpad, unseen
        dispatch("focuswindow", f"address:{rest[0]['address']}")
    while True:
        said = cards.ask(title, body, subject="Power", urgency="critical", tag="digitalis-power",
                         expire_ms=int(timeout * 1000), wait=timeout + 5, over=closed)
        if closed():
            return "closed"
        if said != "default":
            return ""
        # Which window comes to the front is the one that is still open now.
        left = wait_closed(rest, 0)
        first = app_name(left[0]) if left else listed
        from .menus import menu_pick                 # late: it loads much, and only this needs it
        answered = threading.Event()
        threading.Thread(target=close_choices, args=(closed, answered), daemon=True).start()
        try:
            pick = menu_pick("POWER", [{"glyph": "󰖯", "label": f"Show {first}"}, {"glyph": "󰜺", "label": "Keep working"},
                                       {"glyph": "󰐥", "label": f"{verb} anyway"}],
                             name=CHOICES, lead=f"{event} is waiting for {listed}\n{verb} anyway, and unsaved work is lost.")
        except Fail as e:
            print(f"digitalis: {e}", file=sys.stderr)
            return ""
        finally:
            answered.set()
        if closed():
            return "" if pick == 1 else "closed"
        if pick == 2:
            return "force"
        if pick == 1:
            return ""
        if pick == 0 and left:
            dispatch("focuswindow", f"address:{left[0]['address']}")


def close_all(how: str, clients: list[dict], say) -> bool:
    """Close every window before the session ends. Return False if the session is to stay.

    Windows that opened while it waited for the others are asked to close as well, once.
    """
    rest = close_windows(clients, CLOSE_WAIT_S)
    for late in (False, True):
        if rest:
            say("still open: " + ", ".join(sorted({str(c.get("class")) for c in rest})))
            answer = confirm_end(how, rest)
            if not answer:
                say("not confirmed: the session stays")
                return False
            if answer == "force":
                if rest := end_windows(rest):
                    say("would not end: " + ", ".join(sorted({str(c.get("class")) for c in rest})))
                return True
            say("they have closed")
        if late or not rest:
            return True
        now = windows_now()
        if now is None and hypr_alive():
            say("Hyprland doesn't say what is open: the session stays")
            return False
        rest = close_windows(now or [], CLOSE_WAIT_S)
    return True


def start_entry(name: str) -> tuple[str, str]:
    """Find what the computer can start by a part of its name, or by its number. Return (number, why not)."""
    try:
        r = subprocess.run(["efibootmgr"], capture_output=True, text=True, errors="replace", timeout=10, env={**os.environ, "LC_ALL": "C"})
    except FileNotFoundError:
        return "", "efibootmgr isn't installed. It lists what this computer can start: sudo apt install efibootmgr."
    except (OSError, subprocess.TimeoutExpired):
        return "", "efibootmgr doesn't answer."
    # Boot0000* Windows Boot Manager<Tab>HD(…: a star is on an entry that is switched on.
    there = {m[1]: m[2].strip() for m in re.finditer(r"^Boot([0-9A-F]{4})\*? ([^\t\n]*)", r.stdout, re.M)}
    if r.returncode or not there:
        return "", "This computer's firmware has no list of systems to start. It may start in the old BIOS way."
    if name.upper() in there:
        return name.upper(), ""
    found = [n for n, label in there.items() if name.casefold() in label.casefold()]
    if len(found) == 1:
        return found[0], ""
    if not found:
        return "", f"Nothing called {name} can be started here. There is {and_list(list(dict.fromkeys(there.values())))}."
    return "", f"More than one is called {name}: {and_list([f'{there[n]} ({n})' for n in found])}. Use the number."


def run_first(cmd: list[str], say) -> str:
    """Run what has to work before the session ends, such as a choice for the next start. Return "" if it did, else why not.

    It may ask for a password, so it comes while every window is still open, and it has ASKS_S for
    an answer. Then it is ended, and the prompt closes. What it says last is the reason.
    """
    say(f"first: {' '.join(cmd)}")
    name, said = os.path.basename(cmd[0]), []
    try:
        p = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, errors="replace", start_new_session=True)
    except OSError as e:
        return f"{name} can't be started: {e.strerror}."

    def listen() -> None:
        for ln in p.stderr:
            if ln.strip():
                said.append(ln.strip())
                say(f"{name}: {ln.strip()}")
    ear = threading.Thread(target=listen, daemon=True)
    ear.start()
    for _ in range(2):
        try:
            code = p.wait(ASKS_S)
        except subprocess.TimeoutExpired:
            # pkexec can be ended while it waits for the password. After that it is root's: let it finish.
            with contextlib.suppress(PermissionError, ProcessLookupError):
                os.killpg(p.pid, signal.SIGTERM)
                return f"{name} had no answer in {ASKS_S:g} seconds."
            continue
        say(f"it ended with {code}")
        if code == 0:
            return ""
        ear.join(1)                                  # something it left behind may hold the pipe open
        # pkexec's own status, also when a script ends with it. A shell has the same two for a program it can't run.
        if code in (126, 127) and (any("as another user" in ln for ln in said) or not said and (code == 126 or name == "pkexec")):
            return "The password wasn't given."
        why = re.sub(r"^(line )?\d+: ", "", said[-1].removeprefix(f"{cmd[0]}: ")) if said else ""      # a shell puts the script first
        why = why if len(why) <= 200 else why[:199] + "…"
        return f"{name}: {why}{'' if why[-1] in '.!?…' else '.'}" if why else f"{name} failed (status {code})."
    return f"{name} doesn't end."


def stop_residents() -> None:
    """End what services.py lists, supervisors first, because they would start the rest again.

    logind leaves a session's processes running after a logout, and they would keep their locks for
    the next login. The keyboard lighting is left alone: ending it writes to the keyboard, and it
    ends by itself.
    """
    # All at once first: the bar's and the watch start each other again, within 1 to 3 s.
    for pid in [p for name in SUPERVISORS for p in all_of(name)]:
        with contextlib.suppress(OSError):
            os.kill(pid, signal.SIGTERM)
    for name in SUPERVISORS:
        stop_all(name, 2.0)
    rest = [s for s in SERVICES if s.name not in SUPERVISORS and s.name != "kbd"]
    ours = [s.name for s in rest if s.script]
    pids = [p for there in copies(*ours).values() for p in there]
    pids += [p for n in ours if (p := running_pid(n)) and p not in pids]
    pids += [p for ps in pids_named(*(s.name for s in rest if not s.script)).values() for p in ps
             if in_session(p)] + bar_strays()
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


def compositor() -> list[int]:
    """Return the PIDs of this session's Hyprland, of its watchdog and of its Xwayland, in the order to end them.

    Another Hyprland of the user's, a nested one for example, isn't among them.
    """
    try:
        lock = Path(os.environ["XDG_RUNTIME_DIR"], "hypr", os.environ["HYPRLAND_INSTANCE_SIGNATURE"], "hyprland.lock")
        pid = int(lock.read_text().split()[0])
        if procs.name(pid) != "Hyprland":
            return []                                # an old lock: the PID is another program's
        parent = int(procs.stat(pid)[procs.PARENT])
        watched = procs.name(parent) == "start-hyprland"
        below = [int(p) for f in Path(f"/proc/{pid}/task").glob("*/children") for p in f.read_text().split()]
    except (OSError, KeyError, ValueError, IndexError):
        return []
    return [*([parent] if watched else []), *(p for p in below if procs.name(p) == "Xwayland"), pid]


def session_end(how: str, first: list[str] | None = None, into: str = "") -> None:
    """Log out, restart or shut down.

    `first` is a command to run before anything closes, and `into` what the computer starts next, just
    once. If either fails, the session stays as it is.
    Every window closes before Hyprland exits, and Hyprland exits before the computer restarts, or
    one of them crashes: docs/decisions/0007-end-of-session.md. The steps are in
    docs/develop/architecture.md#the-end-of-the-session.

    The first call only starts a process for it. The session goes on if anyone says no.
    """
    if how not in SESSION_END:
        usage("session end")
    if os.environ.get("DIGITALIS_SESSION_END") != how:
        # Go on in a process of its own: the terminal or menu that asked is about to close.
        RUN.mkdir(parents=True, exist_ok=True)
        spawn(sys.executable, SELF, "session", "end", how, *(["--into", into] if into else ()), *(["--", *first] if first else ()), env={"DIGITALIS_SESSION_END": how}, log=RUN / "session-end.log")
        return
    if not single_instance("session-end"):
        notify("The session is already ending", "It goes on when you've given the password, or when the app that asks about unsaved work has closed.",
               tag="digitalis-power", subject="Power")
        return
    say = lambda text: print(f"{time.strftime('%H:%M:%S')} {text}", file=sys.stderr, flush=True)
    why = ""
    if into:
        number, why = start_entry(into)
        first = ["pkexec", "efibootmgr", "--quiet", "--bootnext", number]
    if first and (why := why or run_first(first, say)):
        say(f"{why} The session stays")
        notify("Nothing was closed", f"{why} Your session stays open.", urgency="critical", tag="digitalis-power", subject="Power")
        return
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
    if not close_all(how, clients or [], say):
        hyprctl("reload")                            # turns the animations on again
        ran = f"{os.path.basename(first[0])} had run already, so what it set stays set." if first else ""
        notify("Your session stays open", ran or "Apps that have closed stay closed.", tag="digitalis-power", subject="Power")
        return
    time.sleep(0.3)                                  # Hyprland drops the windows when it next draws
    cmd = SESSION_END[how]
    if cmd:
        # WORKAROUND(hyprland 0.53, docs/decisions/0007-end-of-session.md): if logind ends
        # the session while Hyprland runs, start-hyprland crashes. So schedule the restart, end
        # Hyprland, and then run the command again without a delay, which replaces the schedule. If
        # something blocks the restart, systemd refuses here, before anything has ended.
        try:
            r = subprocess.run([*cmd, f"--when=+{SESSION_END_MARGIN}s"], stdin=subprocess.DEVNULL,
                               stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, timeout=ASKS_S)
        except subprocess.TimeoutExpired:        # it asked for a password: somebody else is logged in
            r = subprocess.CompletedProcess(cmd, 1, "", "no answer")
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
    say("stopping the programs that started at login")
    autostart_end()
    say("stopping the session's daemons")
    stop_residents()
    give_buttons_back()
    sh("systemctl", "--user", "stop", *(f"xdg-desktop-portal{x}.service" for x in ("", "-hyprland", "-gtk", "-gnome")), timeout=5)
    # They outlive the session. In the next one, GNOME's too, each app would wait 25 s for every answer.
    # The next login's units would also get these variables, and the portal would start against a dead socket.
    # GNOME's apps would type past IBus with this session's GTK_IM_MODULE.
    sh("systemctl", "--user", "unset-environment", "WAYLAND_DISPLAY", "HYPRLAND_INSTANCE_SIGNATURE", "GTK_IM_MODULE", timeout=5)
    say("exit")
    pids = compositor()
    # WORKAROUND(aquamarine 0.10, docs/decisions/0007-end-of-session.md): Hyprland crashes in its own exit handlers, and Ubuntu
    # reports an "internal error" at the next login. Nothing is left to save or to close here, so end it. The watchdog goes first, or it
    # would start Hyprland again. Xwayland goes before Hyprland, which starts it with -core: it would crash on the lost connection.
    for pid in pids:
        with contextlib.suppress(OSError):
            os.kill(pid, signal.SIGKILL)
    if not pids:
        dispatch("exit")
    if cmd:
        end = time.monotonic() + SESSION_END_MARGIN
        while time.monotonic() < end and not all(gone(p) for p in pids):
            time.sleep(0.05)
        say("Hyprland has gone" if all(gone(p) for p in pids) else "Hyprland still there")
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


def drop_lost_plugins() -> None:
    """Empty the plugins.conf of install/plugins.sh if apt has removed the plugins since.

    Hyprland would otherwise cover the bar with 24 errors, for the settings of a plugin that isn't there.
    """
    conf = CONF / "hypr/plugins.conf"
    try:
        text = conf.read_text()
    except OSError:
        return
    named = [line.split("=", 1)[1].strip() for line in text.splitlines() if line.startswith("plugin =")]
    if "written by install/plugins.sh" in text and not conf.is_symlink() and not all(Path(p).exists() for p in named):
        conf.write_text("# written by install/plugins.sh\n")


def tell_started(changed: list[Path]) -> None:
    """Have mako and the bar take their files, if the login has changed them.

    Hyprland starts both at the same moment as `digitalis session`, so they have read the ones from before.
    """
    if CONF / "mako/config" in changed and pids_named("mako")["mako"]:
        sh("makoctl", "reload")
    if CONF / "waybar/config.jsonc" in changed:
        bar_restart()


def cmd_session(args: list[str]) -> None:
    """Handle `digitalis session`, which Hyprland runs once at login, and `session end HOW [--into NAME | -- COMMAND]`.

    Render the files, then start the programs that stay. The order matters where a comment says so.
    """
    if args[:1] == ["end"] and (len(args) == 2 or args[2:3] == ["--"] and len(args) > 3):
        return session_end(args[1], args[3:])
    if args[:3] == ["end", "reboot", "--into"] and len(args) == 4 and args[3].strip():
        return session_end("reboot", into=args[3].strip())
    if args:
        usage("session")
    def afresh() -> None:                        # what somebody wanted only for that session
        with state_change() as s:
            s["perf"] = s["perf_game"] = s["stay_awake"] = False
    with theme_lock():
        begin(afresh)
        # Read the mode here, under the lock: a switch that had it may have changed the mode.
        # This also writes the fragments for effects, performance mode and gaps.
        changed: list[Path] = []
        begin(lambda: render_all(load_state(sure=True)["mode"], quiet=True, wrote=changed))
    begin(tell_started, changed)
    st = load_state()
    # For every app that Hyprland starts from now on. A reload of its config keeps them.
    for k, v in app_gpu_env().items():
        os.environ[k] = v
        hyprctl("keyword", "env", f"{k},{v}")
    begin(drop_lost_plugins)
    hyprctl("reload")
    begin(check_hyprland)
    begin(apply_font_rendering)                  # before a GTK widget starts
    if st["mode"] == DRIFT_MODE:
        begin(drift_start)
    if st.get("bootseq", True):                  # before the others: it is on the screen while they start
        begin(terminal, SELF, "bootseq", cls="digitalis.boot")
    asked: list[str] = []
    end = time.monotonic() + TURNS_S
    for s in SERVICES:
        if s.at == "session" and (not s.setting or st[s.setting]):
            wait_turn(asked, end)
            begin(service, s.name)
            asked.append(s.name)
    begin(autostart)


def wait_turn(asked: list[str], end: float) -> None:
    """Wait until fewer of the programs `asked` for are starting than there are processors, or until `end`.

    Each needs about half a second of a processor before it answers. All at once, on two processors,
    the launcher is ready as late as the last of them.
    """
    most = max(2, os.process_cpu_count() or 2)
    while len(asked) >= most and time.monotonic() < end:
        if sum(starting(n) and not running_pid(n) for n in asked) < most:
            return
        time.sleep(0.02)


def begin(fn, *args, **kw) -> None:
    """Run one part of the login. If it fails, say so and return, so that the others still start."""
    try:
        fn(*args, **kw)
    except Exception as e:  # noqa: BLE001
        print(f"digitalis: {e}" if isinstance(e, Fail) else f"digitalis: {' '.join([getattr(fn, '__name__', str(fn)), *map(str, args)])}: {type(e).__name__}: {e}",
              file=sys.stderr, flush=True)
