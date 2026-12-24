"""Requests to Hyprland for the commands, over widgets/common/hypr.py."""
from __future__ import annotations

import os
import re

from .proc import sh

from common import hypr as ipc      # base, through proc, puts widgets/ on sys.path


def hypr_ipc(command: str) -> str:
    """Send one request and return the answer. Raise OSError if there is none within 2 s."""
    return ipc.request(command, timeout=2)


def hypr_json(what: str):
    return ipc.get(what, timeout=2)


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
