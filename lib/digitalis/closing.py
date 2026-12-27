"""Close a window (Super+Q), and quit the program that would stay on without one."""
from __future__ import annotations

import contextlib
import json
import os
import re
import signal
import sys
import time
from pathlib import Path

from .base import REPO, usage
from .proc import sh
from .hypr import dispatch, hypr_alive, hypr_ipc, hypr_json, windows_now

from common import procs                 # base has put widgets/ on sys.path

CLOSE_WAIT_S = 5.0              # s to wait for the windows when the session ends


def wait_closed(clients: list[dict], seconds: float) -> list[dict]:
    """Wait up to `seconds` until these windows have closed. Return those that are still open.

    While Hyprland doesn't answer they count as open, unless it has ended itself. Otherwise a stall
    could end the session over an app that asks "Save changes?".
    """
    end = time.monotonic() + seconds
    while True:
        now = windows_now()
        if now is None and not hypr_alive():
            return []
        still = {c.get("address") for c in now} if now is not None else None
        rest = [c for c in clients if still is None or c.get("address") in still]
        if not rest or time.monotonic() >= end:
            return rest
        time.sleep(0.05)


def close_windows(clients: list[dict], wait: float = 5.0) -> list[dict]:
    """Ask these windows to close, as their close buttons do. Return those that stay open.

    This waits up to `wait` seconds. An app that stays most often asks whether to save.
    """
    for c in clients:
        dispatch("closewindow", f"address:{c['address']}")
    return wait_closed(clients, wait)


def end_windows(clients: list[dict], grace: float = 2.0) -> list[dict]:
    """End the processes of these windows, and return the windows that are left.

    They get SIGTERM, and SIGKILL after `grace` seconds.
    """
    rest = clients
    for sig, pause in ((signal.SIGTERM, grace), (signal.SIGKILL, 1.0)):
        if not rest:
            break
        for pid in {c.get("pid", 0) for c in rest}:
            if pid > 1 and pid != os.getpid():
                with contextlib.suppress(OSError):
                    os.kill(pid, sig)
        rest = wait_closed(rest, pause)
    return rest


def cmd_close(args: list[str]) -> None:
    """Handle `digitalis close`: close a window, and quit an app that would stay in the tray.

    The window is the focused one or ADDRESS. `close --after ADDRESS PID [CLASS [WORKSPACE]]` is for
    a window that config/hypr/scripts/dg.sh has already asked to close. WORKSPACE is where it was
    before dg.sh hid it. `close --tray NAME` is for the Quit that the bar adds to an icon's menu
    (widgets/bar/waybar-remap.c). NAME is the program's name on the session bus. This returns as soon as the window is asked, and a forked child goes on.
    docs/reference/windows.md#closing says which apps are asked to quit, and how.
    """
    back = ""
    if args[:1] == ["--tray"]:
        if len(args) != 2:
            usage("close --tray")
        return quit_from_tray(args[1])
    if args[:1] == ["--after"]:
        if len(args) not in (3, 4, 5) or not args[2].isdigit():
            usage("close --after")
        addr, pid, cls = args[1], int(args[2]), (args[3] if len(args) >= 4 else "")
        back = args[4] if len(args) == 5 else ""
    else:
        if len(args) > 1:
            usage("close")
        if args:
            want = args[0].removeprefix("address:")
            c = next((x for x in hypr_json("clients") or [] if x.get("address") == want), None)
        else:
            c = hypr_json("activewindow")
        if not c or not c.get("address"):
            return
        addr, pid, cls = c["address"], int(c.get("pid") or 0), c.get("class") or ""
        if cls in CLOSE_HIDE:
            ws = c.get("workspace") or {}
            back = str(ws.get("name") if (ws.get("id") or 0) < 0 else ws.get("id") or "")
            with contextlib.suppress(OSError):   # no answer: Hyprland may have done it, so go on
                hypr_ipc(f"[[BATCH]]dispatch closewindow address:{addr} ; dispatch movetoworkspacesilent {CLOSE_HIDE_WS},address:{addr}")
        else:
            dispatch("closewindow", f"address:{addr}")
    if pid <= 1 or pid == os.getpid() or os.fork():
        return                                   # the caller is done, and the child goes on
    os.setsid()
    try:
        if back and not hidden_gone(addr, back):
            return
        quit_left_behind(addr, pid, cls)
    except Exception as e:  # noqa: BLE001 (such as an odd answer from D-Bus)
        print(f"digitalis: Lost track of an app that was asked to close. It may still be running.\n  {type(e).__name__}: {e}", file=sys.stderr, flush=True)
    os._exit(0)


# WORKAROUND(steam, docs/decisions/0016-closing-steam.md): a window that is asked to close shows
# empty for up to 2 s. Hide it on a workspace of its own meanwhile. If it is still open after
# CLOSE_HIDE_BACK seconds, show it again. Keep in step with config/hypr/scripts/dg.sh.
CLOSE_HIDE = ("steam",)
CLOSE_HIDE_WS = "special:digitalis-closing"
CLOSE_HIDE_BACK = 4.0


def hidden_gone(addr: str, back: str) -> bool:
    """Return whether a hidden window has closed, and show it again if it hasn't.

    It has CLOSE_HIDE_BACK seconds. back: The workspace it was on, an ID or the name of a special
    workspace. It also gets focus there. This blocks until Hyprland has said that the window is
    there or closed.
    """
    end = time.monotonic() + CLOSE_HIDE_BACK
    while time.monotonic() < end:
        now = windows_now()
        if now is not None and not any(c.get("address") == addr for c in now):
            return True
        time.sleep(0.05)
    pause = 0.2
    while True:                                  # no limit: given up on, the window would stay hidden
        if (now := windows_now()) is not None:
            c = next((x for x in now if x.get("address") == addr), None)
            if c is None:
                return True
            if (c.get("workspace") or {}).get("name") != CLOSE_HIDE_WS:
                return False
            with contextlib.suppress(OSError):
                hypr_ipc(f"[[BATCH]]dispatch movetoworkspacesilent {back},address:{addr} ; dispatch focuswindow address:{addr}")
        elif not hypr_alive():
            return True
        time.sleep(pause)
        pause = min(5.0, pause * 1.5)


# Seconds after which a window that is still open has refused to close.
STILL_OPEN_S = 10.0
# Seconds after which a program that hasn't even read the request counts as hung.
HUNG_S = 5.0


def quit_left_behind(addr: str, pid: int, cls: str) -> None:
    """Wait until a window has closed. Then ask its program to quit, if that stays without one."""
    if ours_process(pid):
        return
    hung_at, end = time.monotonic() + HUNG_S, time.monotonic() + STILL_OPEN_S
    unread = True
    while (now := windows_now()) is None or any(c.get("address") == addr for c in now):
        if time.monotonic() > end:
            return                               # it asks something, or refused to close
        if unread and time.monotonic() > hung_at - 2:
            unread = deaf(pid)                   # for the last 2 s, without a pause
            if unread and time.monotonic() > hung_at:
                return say_hung(addr, cls)
            time.sleep(0.2)
        time.sleep(0.05)
    if not left_without_window(pid, 1.5):        # one that is ending gets the time for it
        return
    family, flatpak = procs.family(pid), flatpak_instance(pid)

    # A Flatpak's names on the bus belong to its proxy, which is no child of the app.
    def its_own(owner: int) -> bool:
        return owner in family or bool(flatpak) and flatpak_instance(owner) == flatpak
    for name, owner in bus_names("org.mpris.MediaPlayer2.").items():
        if its_own(owner) and name != "org.mpris.MediaPlayer2.playerctld":
            obj = (name, "/org/mpris/MediaPlayer2", "org.mpris.MediaPlayer2")
            r = sh("busctl", "--user", "get-property", *obj, "CanQuit", capture=True, timeout=2)
            if r and r.stdout.strip() == "b true":
                sh("busctl", "--user", "call", *obj, "Quit", timeout=2)
                return
    if cls == "steam" or procs.name(pid) == "steamwebhelper":
        if not steam_game_running():             # Steam would end the game too
            sh("steam", "-shutdown", timeout=20)
        return
    for service, path in tray_items():
        if its_own(bus_pid(service)):
            if tray_quit(service, path) and not left_without_window(pid, 3.0):
                return                           # it has ended, or asks something in a window
            if not left_without_window(pid, 0):
                return
            # End the process that had the window, even if a helper has the tray icon. Electron and
            # Chromium shut down cleanly on SIGTERM.
            with contextlib.suppress(OSError):
                os.kill(pid, signal.SIGTERM)
            return


def quit_from_tray(service: str) -> None:
    """Quit the program behind a tray icon whose own menu has no way to.

    Its windows are asked to close first, so that it can ask whether to save. If one stays open, so
    does the program.
    """
    pid = bus_pid(service)
    if pid <= 1 or ours_process(pid):
        return
    family, flatpak = procs.family(pid), flatpak_instance(pid)
    now = windows_now()
    if now is None:
        return                                   # it may have a window with unsaved work
    if close_windows([c for c in now if c.get("pid") in family or flatpak and flatpak_instance(c.get("pid") or 0) == flatpak], STILL_OPEN_S):
        return
    if flatpak:                                  # the icon's process is its D-Bus proxy, not the app
        sh("flatpak", "kill", flatpak, timeout=5)
        return
    if not left_without_window(pid, 0):
        return                                   # it has ended with its window, or opened another
    with contextlib.suppress(OSError):
        os.kill(pid, signal.SIGTERM)
    if left_without_window(pid, HUNG_S) and offer_kill(procs.name(pid)):
        with contextlib.suppress(OSError):
            os.kill(pid, signal.SIGKILL)


def deaf(pid: int) -> bool:
    """Return whether a process has something from the compositor or the X server that it hasn't read.

    One that shows a question goes on reading, so this tells it from one that hangs. `ss` has the bytes
    waiting in each socket, and "users" with the process at its end.
    """
    r = sh("ss", "-xpnH", capture=True, timeout=2)
    lines = [ln.split() for ln in (r.stdout if r else "").splitlines()]
    # state type: Netid State Recv-Q Send-Q Local-Address Port Peer-Address Port Process
    display = {f[5] for f in lines if len(f) > 5 and re.search(r"/(wayland-\d+|X\d+)$", f[4])}
    return any(len(f) > 8 and f[2] != "0" and f"pid={pid}," in f[8] and f[7] in display for f in lines)


def say_hung(addr: str, cls: str) -> None:
    """Offer to end a program that hangs, and do it on a click."""
    from common.apps import app_name                 # late: only this needs it
    title = next((c.get("title") for c in windows_now() or [] if c.get("address") == addr), "")
    if offer_kill(title if cls.startswith("steam_app_") and title else app_name(cls)):      # that class is a number
        dispatch("killwindow", f"address:{addr}")


def offer_kill(name: str) -> bool:
    """Say that a program hangs. Return whether it is to be ended."""
    from common import notify as cards               # late: only this needs them
    return cards.ask(f"{name[:1].upper() + name[1:40] or 'The app'} isn't answering", "Click to force it to quit. Anything unsaved in it is lost.",
                     (("default", "Force quit"),), subject="Windows", tag="digitalis-hung", expire_ms=20000, wait=25) == "default"


def left_without_window(pid: int, wait: float) -> bool:
    """Return whether a process still runs without a window after `wait` seconds.

    Return False as soon as it has ended or has a window. Without an answer from Hyprland, return
    False too: only a program that is known to have no window is asked to quit.
    """
    end = time.monotonic() + wait
    while True:
        if (procs.stat(pid) or "Z")[procs.STATE] == "Z":
            return False
        now = windows_now()
        if any(c.get("pid") == pid for c in now or []):
            return False
        if time.monotonic() >= end:
            return now is not None
        time.sleep(0.1)


def ours_process(pid: int) -> bool:
    """Return whether a process is part of the desktop, and so must not be asked to quit.

    One that can't be read counts as part of it.
    """
    argv = procs.argv(pid)
    return not argv or os.path.basename(argv[0]) in ("Hyprland", "Hyprland-wrapped", "Xwayland", "digitalis", "dg") \
        or any(a.startswith(f"{REPO}/") for a in argv)


def flatpak_instance(pid: int) -> str:
    """Return the ID of the running Flatpak that a process belongs to, or "" if there is none.

    Flatpak puts the same /.flatpak-info into the sandbox of an app and into that of its D-Bus
    proxy.
    """
    with contextlib.suppress(OSError):
        m = re.search(r"(?m)^instance-id=(\S+)", Path(f"/proc/{pid}/root/.flatpak-info").read_text(errors="replace"))
        return m.group(1) if m else ""
    return ""


def steam_game_running() -> bool:
    """Return whether a game that Steam started runs. If Hyprland doesn't answer, return True.

    Native games and those under Proton both run under Steam's reaper.
    """
    if any("/steamapps/common/" in a or "SteamLaunch" in a for p in procs.everyone() for a in procs.argv(p)):
        return True
    now = windows_now()
    return now is None or any(str(c.get("class", "")).startswith("steam_app_") for c in now)


def bus_names(prefix: str) -> dict[str, int]:
    """Return the names on the session bus that start with `prefix`, each with its process ID."""
    r = sh("busctl", "--user", "list", "--acquired", "--no-legend", capture=True, timeout=2)
    out = {}
    for line in (r.stdout if r else "").splitlines():
        f = line.split()
        if len(f) > 1 and f[0].startswith(prefix) and f[1].isdigit():
            out[f[0]] = int(f[1])
    return out


def bus_pid(name: str) -> int:
    r = sh("busctl", "--user", "call", "org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
           "GetConnectionUnixProcessID", "s", name, capture=True, timeout=2)
    try:
        return int(r.stdout.split()[1])
    except (AttributeError, IndexError, ValueError):
        return 0


def tray_items() -> list[tuple[str, str]]:
    """Return the tray's icons (StatusNotifierItem) as pairs of bus name and object path."""
    r = sh("busctl", "--user", "--json=short", "get-property", "org.kde.StatusNotifierWatcher", "/StatusNotifierWatcher",
           "org.kde.StatusNotifierWatcher", "RegisteredStatusNotifierItems", capture=True, timeout=2)
    try:
        items = json.loads(r.stdout)["data"]
    except (AttributeError, ValueError, KeyError, TypeError):
        return []
    out = []
    for it in items:
        service, slash, path = str(it).partition("/")
        out.append((service, "/" + path if slash else "/StatusNotifierItem"))
    return out


def tray_quit(service: str, path: str) -> bool:
    """Click Quit or Exit in a tray icon's menu. Return False if there is none or it fails."""
    r = sh("busctl", "--user", "--json=short", "get-property", service, path, "org.kde.StatusNotifierItem", "Menu",
           capture=True, timeout=2)
    try:
        menu = json.loads(r.stdout)["data"]
    except (AttributeError, ValueError, KeyError, TypeError):
        return False
    if not menu or menu == "/":
        return False
    iface = (service, menu, "com.canonical.dbusmenu")
    sh("busctl", "--user", "call", *iface, "AboutToShow", "i", "0", timeout=2)   # Qt fills its menu now
    r = sh("busctl", "--user", "--json=short", "--", "call", *iface, "GetLayout", "iias", "0", "-1", "1", "label",
           capture=True, timeout=2)                # without "--", busctl takes -1 for an option
    try:
        root = json.loads(r.stdout)["data"][1]   # (revision, (id, properties, children))
    except (AttributeError, ValueError, KeyError, TypeError, IndexError):
        return False
    found: list[int] = []

    def walk(node, depth: int = 0) -> None:
        nid, props, children = node
        label = (props.get("label") or {}).get("data", "") if isinstance(props, dict) else ""
        if re.fullmatch(r"(quit|exit)\b.*", str(label).replace("_", "").strip(), re.I):
            found.append(nid)
        for ch in children if depth < 4 else []:
            walk(ch.get("data") if isinstance(ch, dict) else ch, depth + 1)
    try:
        walk(root)
    except (ValueError, TypeError, AttributeError):
        return False
    if not found:
        return False
    r = sh("busctl", "--user", "--", "call", *iface, "Event", "isvu", str(found[-1]), "clicked", "s", "", "0",
           capture=True, timeout=2)
    return bool(r and r.returncode == 0)
