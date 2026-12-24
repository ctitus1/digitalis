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
    before dg.sh hid it. This returns as soon as the window is asked, and a forked child goes on.
    docs/reference/windows.md#closing says which apps are asked to quit, and how.
    """
    back = ""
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


def quit_left_behind(addr: str, pid: int, cls: str) -> None:
    """Wait until a window has closed. Then ask its program to quit, if that stays without one."""
    if ours_process(pid):
        return
    end = time.monotonic() + STILL_OPEN_S
    while (now := windows_now()) is None or any(c.get("address") == addr for c in now):
        if time.monotonic() > end:
            return                               # it asks something, or refused to close
        time.sleep(0.05)
    if not left_without_window(pid, 1.5):        # one that is ending gets the time for it
        return
    family, flatpak = proc_family(pid), flatpak_instance(pid)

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
    if cls == "steam" or proc_comm(pid) == "steamwebhelper":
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


def left_without_window(pid: int, wait: float) -> bool:
    """Return whether a process still runs without a window after `wait` seconds.

    Return False as soon as it has ended or has a window. Without an answer from Hyprland, return
    False too: only a program that is known to have no window is asked to quit.
    """
    end = time.monotonic() + wait
    while True:
        try:
            if Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0] == "Z":
                return False
        except (OSError, IndexError):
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
    try:
        argv = Path(f"/proc/{pid}/cmdline").read_bytes().split(b"\0")
    except OSError:
        return True
    name = Path(argv[0].decode(errors="ignore")).name
    return name in ("Hyprland", "Hyprland-wrapped", "Xwayland", "digitalis", "dg") or any(a.startswith(str(REPO).encode() + b"/") for a in argv)


def proc_comm(pid: int) -> str:
    try:
        return Path(f"/proc/{pid}/comm").read_text().strip()
    except OSError:
        return ""


def proc_family(pid: int) -> set[int]:
    """Return `pid` and every process under it. A player or a tray icon can belong to a child."""
    kids: dict[int, list[int]] = {}
    for d in os.listdir("/proc"):
        if d.isdigit():
            with contextlib.suppress(OSError, IndexError, ValueError):
                kids.setdefault(int(Path(f"/proc/{d}/stat").read_bytes().rsplit(b")", 1)[1].split()[1]), []).append(int(d))
    family, todo = set(), [pid]
    while todo:
        p = todo.pop()
        if p not in family:
            family.add(p)
            todo += kids.get(p, [])
    return family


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
    for d in os.listdir("/proc"):
        if d.isdigit():
            with contextlib.suppress(OSError):
                argv = Path(f"/proc/{d}/cmdline").read_bytes()
                if b"/steamapps/common/" in argv or b"SteamLaunch" in argv:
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
