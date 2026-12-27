"""Keep Waybar running (`digitalis bar`).

Hyprland starts this supervisor at login, not Waybar itself. The supervisor starts Waybar again
when it ends or locks up. It also restarts the session's watch, which restarts the supervisor.
Waybar's errors go to RUN/waybar.log, and the supervisor's own to RUN/bar.log.

With `digitalis bar off`, there is no Waybar but the user's own, which is never touched.

Design: docs/decisions/0026-when-waybar-hangs.md
"""
from __future__ import annotations

import contextlib
import os
import re
import select
import shutil
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

from .base import CONF, REPO, RUN, SELF, Fail, hw, usage
from .proc import gone, have, notify, open_log, osd_say, pids_of, running_pid, single_instance, spawn, stop_all, stop_proc
from .hypr import hypr_json, in_hyprland, ipc
from .state import load_state, state_change, theme_lock
from .palette import load_palette, palette_builder
from .own_parts import bar_extra, bar_own, bar_own_px, hold_bar
from .looks import GTK_STOCK, gtk_tool, interface_now
from .peek import REMAP_FLAG, REMAP_LIB
from .kbd import kbd_present
from .claude import claude_present

from common import procs             # base has put widgets/ on sys.path
from common.runfiles import is_bar


def bars() -> list[int]:
    """Return the processes of the bar, without a Waybar of the user's own."""
    return [pid for pid in pids_of("waybar") if is_bar(pid)]


def bar_strays() -> list[int]:
    """Return the processes that a Waybar left behind when it crashed or was killed.

    These are its modules' commands: `digitalis waybar ...`, their `playerctl --follow`, and own.sh.
    A helper is a stray if only helpers stand between it and init. One run by hand has a shell
    above it, and one in use has Waybar.
    """
    # WORKAROUND(waybar 0.15, docs/decisions/0026-when-waybar-hangs.md): Waybar ends its modules'
    # commands on a reload or a normal exit, but not when it crashes. playerctl never notices the
    # closed pipe, because GLib ignores SIGPIPE.
    seen: dict[int, tuple[int, bool]] = {}           # pid: (parent, is a helper)
    for p in procs.everyone():
        stat, argv = procs.stat(p), procs.argv(p) or [""]
        if not stat:
            continue
        name, rest = os.path.basename(argv[0]), " ".join(argv[1:])
        helper = (name == "playerctl" and "--follow" in argv
                  or name == "sh" and argv[1:2] == ["-c"] and ("playerctl --follow" in rest or "digitalis waybar " in rest
                                                               or "StatusNotifierWatcher" in rest)
                  or name == "sh" and argv[1:2] == [f"{REPO}/widgets/bar/own.sh"]
                  or name == "dbus-monitor" and "StatusNotifierWatcher" in rest
                  or name in ("tail", "gnutail") and f"{RUN}/" in rest      # only the bar's files, not a user's own log
                  or name.startswith("python") and "waybar" in argv[2:3] and argv[1].endswith("/digitalis"))
        seen[p] = (int(stat[procs.PARENT]), helper)
    strays = []
    for pid, (parent, helper) in seen.items():
        # up through helpers only, until init or something that isn't one
        while helper and parent > 1 and parent in seen:
            parent, helper = seen[parent]
        if helper and parent <= 1:
            strays.append(pid)
    return strays


REMAP_SRC = REPO / "widgets" / "bar" / "waybar-remap.c"


def remap_lib() -> Path | None:
    """Return the bar's remap shim, or None if there is none.

    Build it with the system's C compiler if it is missing or older than its source, which takes up
    to 60 s. widgets/bar/waybar-remap.c says what it does. The bar also runs without it, but then
    stays hidden behind a fullscreen window after a peek (Super+Z), until that window leaves.
    """
    try:
        if REMAP_LIB.exists() and REMAP_LIB.stat().st_mtime >= REMAP_SRC.stat().st_mtime:
            return REMAP_LIB
    except OSError:
        return None
    cc = shutil.which("cc") or shutil.which("gcc")
    if cc:
        tmp = REMAP_LIB.with_name(REMAP_LIB.name + ".tmp")
        try:
            REMAP_LIB.parent.mkdir(parents=True, exist_ok=True)
            r = subprocess.run([cc, "-shared", "-fPIC", "-O2", "-Wall", "-o", str(tmp), str(REMAP_SRC)],
                               capture_output=True, text=True, timeout=60)
            if r.returncode == 0 and tmp.exists():
                os.replace(tmp, REMAP_LIB)
                return REMAP_LIB
            why = r.stderr.strip()[-500:]
        except (OSError, subprocess.SubprocessError) as e:
            why = str(e)
        print("digitalis: The bar's own part for fullscreen windows wasn't built.\n  Without it, a bar that Super+Z showed over a "
              f"fullscreen window\n  can't come back until that window leaves fullscreen.\n  {why}", file=sys.stderr)
        tmp.unlink(missing_ok=True)
    return REMAP_LIB if REMAP_LIB.exists() else None


def bar_theme() -> str | None:
    """Return the GTK theme that the bar keeps through mode switches, or None.

    That is Digitalis-panels, whose colours waybar.css defines for the mode. It is None if the user
    has set another theme: the bar then follows it as any app does. widgets/bar/waybar-remap.c says
    why the bar doesn't follow the modes' own themes.
    """
    try:
        name = gtk_tool().write_panels(palette_builder())     # reads one line of each part if it is there
    except Exception:  # noqa: BLE001 - a bar that follows the desktop's theme is still a bar
        return None
    now = interface_now(("gtk-theme",)).get("gtk-theme", "")
    return name if name and (now.startswith(gtk_tool().PREFIX) or now in ("", *GTK_STOCK)) else None


# `idle apply` replaces the watch, so it may be away for a moment.
WATCH_BACK_S = 3.0


def keep_watch_until(pid: int) -> None:
    """Wait for that process to end, and meanwhile start the session's watch again if it ends.

    The watch starts everything else again, hypridle and this supervisor included. Without this,
    one kill of the watch would leave any later crash unrepaired until the next login. The kernel
    reports both ends through pidfds, so nothing is polled.
    """
    fds: dict[str, int] = {}
    pause, seen = WATCH_BACK_S, 0.0                  # longer after each start that doesn't hold
    try:
        try:
            fds["bar"] = os.pidfd_open(pid)
        except OSError:                              # it has ended already, or the kernel has no pidfds
            while not gone(pid):
                time.sleep(0.5)
            return
        while True:
            watch = running_pid("idle")
            if watch and "watch" not in fds:
                with contextlib.suppress(OSError):
                    fds["watch"], seen = os.pidfd_open(watch), time.monotonic()
            # Without a watch to wait for, give one a moment to come.
            ready = select.select(list(fds.values()), [], [], None if "watch" in fds else pause)[0]
            if fds["bar"] in ready:
                return
            if "watch" in fds:
                os.close(fds.pop("watch"))
                if time.monotonic() - seen > 60:
                    pause = WATCH_BACK_S
            elif in_hyprland() and not running_pid("idle"):
                print(f"{time.strftime('%H:%M:%S')} the session's watch has gone: starting it again", file=sys.stderr, flush=True)
                spawn(sys.executable, SELF, "idle", "watch", log=RUN / "idle.log")
                pause = min(pause * 2, 300.0)
    finally:
        for fd in fds.values():
            os.close(fd)


SCREENS = (b"monitoradded>>", b"monitorremoved>>", b"configreloaded>>")
# STUCK_S: how long the main thread stands still, or works without a rest, before it is stuck.
# LOOK_S: how long to look for that after the screens change.
STUCK_S, LOOK_S = 3.0, 12.0


def standing(pid: int) -> str:
    """Return the main thread's processor time if it waits for a thread or a process, else "".

    If that text stays the same, the process is standing still. A healthy bar with nothing to do
    waits for an event instead.
    """
    try:
        if not re.search("futex|do_wait", Path(f"/proc/{pid}/task/{pid}/wchan").read_text()):
            return ""
        return " ".join(procs.stat(f"{pid}/task/{pid}")[procs.USER:procs.SYSTEM + 1])
    except OSError:
        return ""


def worked(pid: int) -> tuple[float, float, float]:
    """Return how long the main thread has run, that plus its time in the queue, and the clock.

    All are in seconds; the clock is time.monotonic. The second one keeps pace with the clock in a
    thread that never rests, even if other programs keep the machine busy.
    """
    try:
        ran, queued = (int(x) / 1e9 for x in Path(f"/proc/{pid}/task/{pid}/schedstat").read_text().split()[:2])
    except (OSError, ValueError):                    # it has ended, or the kernel doesn't count this
        ran = queued = 0.0
    return ran, ran + queued, time.monotonic()


def bar_missing() -> bool:
    """Return whether a screen has no bar, leaving out screens that mirror another.

    False also if Hyprland doesn't answer.
    """
    layers, screens = hypr_json("layers"), hypr_json("monitors")
    if not isinstance(layers, dict) or not isinstance(screens, list):
        return False
    return any(m.get("mirrorOf") in (None, "", "none") and not any(
        x.get("namespace") == "waybar" and is_bar(x.get("pid") or 0)
        for lv in (layers.get(m.get("name"), {}).get("levels") or {}).values() for x in lv) for m in screens)


def end_stuck(pid: int, ended: threading.Event, stuck_s: float = STUCK_S, look_s: float = LOOK_S, step: float = 0.5) -> bool:
    """Kill that Waybar if it locks up in the next look_s seconds, and return whether it did.

    A busy bar isn't stuck: it has to use stuck_s seconds of processor time without a rest while
    a screen has no bar. A start takes 0.2 s. `ended` is set just before the kill, so that the
    supervisor doesn't count it as a crash.
    """
    # WORKAROUND(waybar 0.15, docs/decisions/0026-when-waybar-hangs.md): Waybar can lock up for good
    # when a screen comes or goes, and then no screen gets a bar. It stands still while it waits for
    # a module's command that missed its signal, or it asks Hyprland without end and uses a whole
    # core. In the second case, another screen's frozen bar can stay for half a minute.
    end, was, since = time.monotonic() + look_s, "", 0.0
    last = worked(pid)
    start = last[0]                                  # its processor time when it was last seen well
    while (now := time.monotonic()) < end or was or last[0] > start:
        if gone(pid):
            return False
        got, work = standing(pid), worked(pid)
        if not got or got != was:
            was, since = got, now
        if work[1] - last[1] < 0.8 * (work[2] - last[2]) or not bar_missing():
            start = work[0]
        last = work
        if got and now - since >= stuck_s or last[0] - start >= stuck_s:
            print(f"{time.strftime('%H:%M:%S')} waybar has locked up: starting it again", file=sys.stderr, flush=True)
            ended.set()
            with contextlib.suppress(OSError):
                os.kill(pid, signal.SIGKILL)         # its main thread reacts to nothing milder
            return True
        time.sleep(step)
    return False


# open files: 49 at the start, and about 600 after 25 screens have gone
FULL = 600


def end_full(pid: int, ended: threading.Event) -> bool:
    """End that Waybar if it holds more than FULL files, and return whether it did.

    `ended` is set just before, so that the supervisor doesn't count it as a crash.
    """
    # WORKAROUND(waybar 0.15, docs/decisions/0026-when-waybar-hangs.md): Waybar leaves some 20 files
    # open each time a screen goes, and ends at 1024, the limit of a login. Don't raise the limit:
    # with about 1,000 pipes held, the kernel gives all new pipes of this user 8 KB, not 64.
    try:
        if len(os.listdir(f"/proc/{pid}/fd")) <= FULL:
            return False
        ended.set()
        os.kill(pid, signal.SIGTERM)
    except OSError:                                  # it has ended
        return False
    print(f"{time.strftime('%H:%M:%S')} waybar holds files of screens that have gone: starting it again", file=sys.stderr, flush=True)
    return True


def watch_screens(ended: threading.Event) -> None:
    """Run end_stuck() after each change of the screens, then end_full(). Never returns."""
    changed = threading.Event()
    threading.Thread(target=ipc.follow, args=(lambda ln: ln.startswith(SCREENS) and changed.set(), changed.set, "bar"),
                     daemon=True, name="screens").start()
    while True:
        changed.wait()
        changed.clear()
        for pid in bars()[:1]:
            # Also with another change due: a screen that comes and goes every few seconds leaves the most files.
            if not end_stuck(pid, ended):
                end_full(pid, ended)


def absent_readouts() -> set[str]:
    """Return the readings that this machine has nothing for, by their names in common/tabs.py.

    A bar that is short of room then doesn't count on the room of these.
    """
    there = {"kbd": kbd_present, "brt": lambda: hw().backlight(), "llm": lambda: have("ollama"), "claude": claude_present,
             "igpu": lambda: hw().display_gpu(), "dgpu": lambda: hw().discrete_gpu(), "temp": lambda: hw().cpu_temp_input()}
    gone = set()
    for part, ask in there.items():
        try:
            if not ask():
                gone.add(part)
        except Exception:  # noqa: BLE001 - unknown, so its room is kept
            pass
    return gone


def await_config(seconds: float = 15.0) -> None:
    """Wait until the bar's config is rendered. The style and the colours are written before it.

    At a first login, `digitalis session` renders it while this starts. Without its own config, Waybar
    takes the one in /etc/xdg for as long as it runs.
    """
    end = time.monotonic() + seconds
    while not (CONF / "waybar/config.jsonc").exists() and time.monotonic() < end:
        time.sleep(0.05)


def write_bar() -> None:
    """Write Waybar's files again, with the user's latest changes. A failure leaves the old ones."""
    from .render import render_all               # late: the supervisor stays, and hardly ever needs it
    try:
        with theme_lock():
            render_all(load_state(sure=True)["mode"], quiet=True, only={"waybar-config.jsonc", "waybar-style.css"})
    except Fail as e:
        print(f"digitalis: {e}", file=sys.stderr, flush=True)


def bar_restart() -> None:
    """End the supervisor, then its Waybar, and start both again without waiting for them."""
    write_bar()
    stop_all("bar")
    for pid in bars():
        stop_proc(pid)
    spawn(sys.executable, SELF, "bar")


def cmd_bar(args: list[str]) -> None:
    """Handle `digitalis bar`: keep Waybar running, until it ends 5 times within 10 s of a start.

    A Waybar that is already running is adopted: the first round waits for it to exit. While the bar
    is off, the supervisor runs all the same, because it starts the session's watch again.
    """
    if args not in ([], ["restart"], ["on"], ["off"]):
        usage("bar")
    if args != ["off"] and not have("waybar"):
        raise Fail("waybar isn't installed, and it's what draws the bar.\n  sudo apt install waybar")
    if args == ["restart"] and not load_state(sure=True)["bar"]:
        raise Fail("The bar is off.\n  digitalis bar on")
    if args and args != ["restart"]:
        with state_change() as st:
            st["bar"] = args == ["on"]
        print(args[0])
    if args:
        return bar_restart()
    # Wait, because starting() in the watch or the doctor holds the lock for a moment.
    if not single_instance("bar", wait=0.2):
        return
    # Hyprland starts it at login, and gives it no log.
    if not os.isatty(2):
        with contextlib.suppress(OSError), open_log(RUN / "bar.log") as log:
            os.dup2(log.fileno(), 2)
    if not load_state()["bar"]:
        keep_watch_until(os.getpid())
    # The workspace tabs: a thread in this process follows Hyprland and writes what each tab shows,
    # and the bar's modules only follow those files (widgets/common/tabs.py).
    try:
        sys.path.insert(0, str(REPO / "widgets"))
        from common import tabs
        fonts = load_palette()["fonts"]
        if bar_own() and not (CONF / "waybar/config.jsonc").exists():
            write_bar()                          # never rendered yet, and the widths are in that file
        tabs.watch(fonts["display"], absent_readouts, bar_extra(f"{fonts['ui']} 13px"), bar_own_px(), osd_say)
    except Exception as e:  # noqa: BLE001 - a bar without tabs is still a bar
        print(f"digitalis: The bar's workspace tabs didn't start.\n  {e}", file=sys.stderr)
    ended = threading.Event()
    threading.Thread(target=watch_screens, args=(ended,), daemon=True, name="stuck").start()
    quick = 0
    while True:
        t0 = time.monotonic()
        for pid in bar_strays():
            try:
                os.kill(pid, signal.SIGTERM)
            except OSError:
                pass
        running = bars()
        if running:
            keep_watch_until(running[0])
        else:
            env, why = None, "waybar.log has the details."
            lib = remap_lib()
            if lib:
                env = dict(os.environ, LD_PRELOAD=" ".join(filter(None, (str(lib), os.environ.get("LD_PRELOAD")))))
                theme = bar_theme()
                # The shim sets this theme, and removes both variables from what Waybar starts.
                if theme:
                    env["DIGITALIS_GTK_THEME"] = theme
            REMAP_FLAG.unlink(missing_ok=True)
            await_config()
            try:
                with open(RUN / "waybar.log", "w") as log:
                    bar = subprocess.Popen(["waybar"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=log, env=env)
                keep_watch_until(bar.pid)
                bar.wait()
            except OSError as e:
                quick, why = 5, f"{e.strerror or e}."        # say so, and don't retry in a tight loop
        quick = quick + 1 if time.monotonic() - t0 < 10 and not ended.is_set() else 0
        ended.clear()
        if quick == 2 and hold_bar():
            write_bar()
            notify("The bar runs without your changes", "It ended twice with them. digitalis doctor\nnames the file, and waybar.log the reason.",
                   tag="digitalis-bar", subject="Bar")
        if quick >= 5:
            # The session's watch starts this supervisor again, after longer and longer pauses
            # (RESIDENT_AGAIN in watch.py).
            notify("The bar keeps stopping", f"It starts again after a pause, or now with digitalis bar restart.\n{why}",
                   tag="digitalis-bar", subject="Bar")
            return
        time.sleep(0.3)
