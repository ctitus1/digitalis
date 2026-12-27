"""Keep a pinned window from ending the session when its screen goes.

Hyprland 0.53 ends if the screen of a pinned window is unplugged or switched off: a film in
Picture-in-Picture on the TV, and the cable pulled. No program hears of it before that, so on a
screen that can go no window stays pinned. It gets the tag TAG instead, and this thread of the session's
watch takes it along to each workspace that its screen shows. The built-in screen only goes when
Digitalis switches it off, and display.conf says so first. There a window is pinned as Hyprland does it.

Design: docs/decisions/0036-pinned-windows.md
"""
from __future__ import annotations

import fcntl

from .base import CURRENT, RUN
from .proc import say

from common import hypr                         # base puts widgets/ on sys.path
from common.hw import PANEL_CONNECTORS

TAG = "pinned"
# WORKAROUND(hyprland 0.53, docs/decisions/0036-pinned-windows.md): it crashes when the screen of a pinned window goes.
LOOK = {b"openwindow", b"pin", b"movewindowv2", b"monitoraddedv2", b"monitorremovedv2", b"moveworkspacev2"}
FOLLOW = {b"workspacev2", b"changefloatingmode", b"fullscreen"}      # only while a window has the tag


def fate(text: str) -> dict[str, str]:
    """Return what display.conf makes of each port that it names: "off", "mirror:PORT" or "on"."""
    out = {}
    for line in text.splitlines():
        port, _, rule = line.partition("monitor = ")[2].partition(", ")
        if rule:
            out[port] = "off" if rule == "disable" else f"mirror:{src}" if (src := rule.partition(", mirror, ")[2]) else "on"
    return out


def tagged(c: dict) -> bool:
    return TAG in (c.get("tags") or [])


def steps(clients: list[dict], monitors: list[dict], rules: dict[str, str]) -> list[str]:
    """Return what to tell Hyprland. `rules` is what display.conf says (fate)."""
    by_id, out = {m["id"]: m for m in monitors}, []
    for c in clients:
        m, on = by_id.get(c.get("monitor")), f"address:{c['address']}"
        if m is None or not (c.get("pinned") or tagged(c)):
            continue
        safe = m["name"].startswith(PANEL_CONNECTORS) and rules.get(m["name"], "on") == "on"
        if not c.get("floating"):               # a tile isn't pinned, as with Hyprland's own
            out.append(f"dispatch tagwindow -{TAG} {on}")
        elif c.get("pinned"):
            if tagged(c):                       # Super+O on one that has the tag: no longer pinned
                out += [f"dispatch pin {on}", f"dispatch tagwindow -{TAG} {on}"]
            elif not safe:
                out += [f"dispatch pin {on}", f"dispatch tagwindow +{TAG} {on}"]
        elif c.get("fullscreen"):               # when it is a window again
            continue
        elif safe:
            out += [f"dispatch tagwindow -{TAG} {on}", f"dispatch pin {on}"]
        elif c["workspace"]["id"] != (ws := m["activeWorkspace"])["id"]:
            out += [f"dispatch movetoworkspacesilent {ws['id'] if ws['id'] > 0 else 'name:' + ws['name']},{on}",
                    f"dispatch alterzorder top,{on}"]
    return out


def settle() -> list[dict]:
    """Tell Hyprland what is due for all windows, and return them. display.conf already says which screens go off."""
    # `pin` switches between the two, so two programs at once would undo each other.
    with open(RUN / "pins.lock", "w") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        clients, monitors = hypr.answers("clients", "monitors", timeout=5)     # busy while it sets a mode
        if any(c.get("pinned") or tagged(c) for c in clients):
            try:
                rules = fate((CURRENT / "display.conf").read_text())
            except OSError:
                rules = {}
            if todo := steps(clients, monitors, rules):
                hypr.batch(*todo, timeout=5)
    return clients


class Pins:
    def __init__(self) -> None:
        self.any = False                        # a window is pinned or has the tag

    def run(self) -> None:
        """Follow Hyprland's events. This is the thread's whole work, until Hyprland ends."""
        try:
            self.look()
        except (OSError, ValueError, KeyError) as e:
            say(f"pinned windows: {type(e).__name__}: {e}")
        hypr.follow(self.heard, self.look, "pinned windows")

    def heard(self, line: bytes) -> None:
        event = line.partition(b">>")[0]
        if event in LOOK or self.any and event in FOLLOW:
            self.look()

    def look(self) -> None:
        self.any = any(c.get("pinned") or tagged(c) for c in settle())
