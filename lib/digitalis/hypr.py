"""Requests to Hyprland for the commands, over widgets/common/hypr.py."""
from __future__ import annotations

import os
import re
from pathlib import Path

from .proc import elsewhere, sh

from common import hypr as ipc      # base, through proc, puts widgets/ on sys.path


def hypr_ipc(command: str, timeout: float = 2) -> str:
    """Send one request and return the answer. Raise OSError if there is none within `timeout` s.

    On a busy GPU, Hyprland can take 3 s to answer. It then still does what it was asked.
    """
    return ipc.request(command, timeout=timeout)


def hypr_json(what: str, timeout: float = 2):
    """Return an answer read as JSON, or None if there is none within `timeout` s."""
    return ipc.get(what, timeout=timeout)


def dispatch(dispatcher: str, arg: str = "") -> bool:
    """Run a dispatcher. Return False if Hyprland can't be reached or doesn't answer in time."""
    try:
        hypr_ipc(f"dispatch {dispatcher} {arg}".rstrip())
        return True
    except OSError:
        return False


def in_hyprland() -> bool:
    return bool(os.environ.get("HYPRLAND_INSTANCE_SIGNATURE"))


def hyprctl(*args: str) -> None:
    if in_hyprland():
        sh("hyprctl", *args)


def hypr_alive() -> bool:
    """Return whether the Hyprland of this process still runs. Outside Hyprland, return True."""
    return not in_hyprland() or not ipc.gone()


def find_desktop() -> bool:
    """From outside(), have this process talk to the user's running Hyprland. False if there is none.

    A program that has to run in the session is then started by it: dispatch("exec", …).
    """
    if elsewhere():                              # a try in another home must not reach the account's desktop
        return False
    os.environ.setdefault("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")
    was = os.environ.pop("HYPRLAND_INSTANCE_SIGNATURE", None)
    # The oldest that answers: a nested one was started from within it.
    for sock in sorted(Path(os.environ["XDG_RUNTIME_DIR"], "hypr").glob("*/.socket.sock"), key=lambda p: p.stat().st_ctime):
        os.environ["HYPRLAND_INSTANCE_SIGNATURE"] = sock.parent.name
        # One that has ended refuses at once, and one that waits for the GPU answers later.
        if ipc.get("version", timeout=10):
            return True
    if was is None:
        os.environ.pop("HYPRLAND_INSTANCE_SIGNATURE", None)
    else:
        os.environ["HYPRLAND_INSTANCE_SIGNATURE"] = was
    return False


def fullscreen_on(mon: dict, clients: list[dict]) -> bool:
    """Return whether a fullscreen window is visible on a screen.

    It can be on the workspace or on a special workspace over it. A maximised window doesn't count,
    because the bar stays visible beside it.
    """
    shown = {(mon.get("activeWorkspace") or {}).get("id"), (mon.get("specialWorkspace") or {}).get("id") or None} - {None}
    return any((c.get("workspace") or {}).get("id") in shown and int(c.get("fullscreen") or 0) >= 2
               and c.get("mapped", True) for c in clients)


def windows_now() -> list[dict] | None:
    """Return every window, or None if Hyprland didn't answer.

    Don't treat None as "no windows": callers end programs and the session when none is left.
    """
    now = hypr_json("clients")
    return now if isinstance(now, list) else None


def hyprland_version() -> tuple[int, int, int] | None:
    """Return the version of the running Hyprland as (0, 53, 3), or None if it didn't answer."""
    v = hypr_json("version")
    return tuple(int(x) for x in re.findall(r"\d+", v.get("version", ""))[:3]) or None if isinstance(v, dict) else None
