"""Show the bar over a fullscreen window for a while (Super+Z), and find the layer it is on.

The bar lives on the bottom layer, and a fullscreen window covers all layers but the overlay.
A peek moves the bar there, and back as soon as nothing covers it: over the overlay layer, the
title-bar plugin loses the end of a drag. The process of the first press stays to watch for that,
and takes later presses as SIGUSR1.

Design: docs/decisions/0014-bar-over-fullscreen.md
"""
from __future__ import annotations

import json
import os
import select
import signal
import time
from pathlib import Path

from .base import RUN, usage
from .proc import gone, running_pid, single_instance, tell
from .hypr import fullscreen_on, hypr_ipc

from common import hypr as ipc      # base has put widgets/ on sys.path
from common.runfiles import is_bar

REMAP_LIB = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "digitalis" / "waybar-remap.so"
REMAP_FLAG = RUN / "bar-remap"


def remap_in(pid: int) -> bool:
    """Return whether that Waybar has loaded the remap shim (widgets/bar/waybar-remap.c)."""
    try:
        return REMAP_LIB.name in Path(f"/proc/{pid}/maps").read_text()
    except OSError:
        return False


def covered(name: str | None = None) -> str | None:
    """Return the name of the focused (or named) screen if a fullscreen window covers its bar.

    None if nothing covers it, or if Hyprland doesn't answer. Windows on the scratchpad and the
    drop-down terminal count too.
    """
    try:
        mon = next(m for m in json.loads(hypr_ipc("j/monitors")) if (m.get("name") == name if name else m.get("focused")))
        if fullscreen_on(mon, json.loads(hypr_ipc("j/clients"))):
            return mon.get("name")
    except (OSError, ValueError, StopIteration, TypeError):
        pass
    return None


OVERLAY = 3                                    # as `hyprctl layers` numbers them


def bar_surfaces(pid: int | None = None) -> list[tuple[int, int, str]]:
    """Return (pid, layer, address) of each of Waybar's surfaces, or of those of one process.

    There is one for each screen. A reload makes new ones, often with the same address, and
    Hyprland gives the surfaces that are closing the pid -1. The pid comes from Hyprland because
    the forks of Waybar's helpers are named waybar too.
    """
    out = []
    try:
        for mon in json.loads(hypr_ipc("j/layers")).values():
            for lvl, ls in (mon.get("levels") or {}).items():
                for ls_ in ls:
                    if ls_.get("namespace") == "waybar":
                        out.append((int(ls_.get("pid") or 0), int(lvl), str(ls_.get("address"))))
    except (OSError, ValueError, TypeError, AttributeError):
        pass
    return [x for x in out if x[0] > 1 and (is_bar(x[0]) if pid is None else x[0] == pid)]


def bar_surface() -> tuple[int, int, str] | None:
    found = bar_surfaces()
    return found[0] if found else None


def bar_to(pid: int, overlay: bool, wait: float = 0.5) -> bool:
    """Move the bar to the overlay layer or back, and return whether Hyprland has it there.

    That takes about 3 ms. SIGUSR1 toggles Waybar between its two modes (waybar-config.jsonc), so it
    is sent only if the bar is on the other layer. A reload can then never reverse the meaning.
    """
    t0 = time.monotonic()
    sent = False
    while time.monotonic() - t0 < wait:
        if gone(pid):
            return False
        now = bar_surfaces(pid)
        if now and all((x[1] == OVERLAY) == overlay for x in now):
            return True
        if now and not sent and all((x[1] == OVERLAY) != overlay for x in now):
            try:
                os.kill(pid, signal.SIGUSR1)
            except OSError:
                return False
            sent = True
        time.sleep(0.003)
    return False


def cmd_peek(args: list[str]) -> None:
    """Handle `digitalis peek`: show the bar over a fullscreen window, or put it back.

    The bar goes back by itself once nothing covers it. With no fullscreen window, it only
    makes sure that the bar is on its own layer and visible.
    """
    if args:
        usage("peek")
    if pid := running_pid("peek"):
        try:
            os.kill(pid, signal.SIGUSR1)                         # the process that watches moves the bar
        except OSError:
            pass
        return
    bar = bar_surface()
    if not bar:
        return
    wb = bar[0]
    mon = covered()
    if not mon:
        if bar[1] == OVERLAY:
            bar_to(wb, False)
        elif bar_to(wb, True):
            bar_to(wb, False)
        return
    flips: list[int] = []
    done: list[int] = []
    wake_r, wake_w = os.pipe()
    os.set_blocking(wake_w, False)
    signal.set_wakeup_fd(wake_w)                                 # a signal ends the select() below at once
    signal.signal(signal.SIGUSR1, lambda *_: flips.append(1))
    signal.signal(signal.SIGTERM, lambda *_: done.append(1))
    signal.signal(signal.SIGHUP, lambda *_: done.append(1))
    # The handlers are set by now, so a second press can signal this process from here on.
    if not single_instance("peek"):
        end = time.monotonic() + 0.5
        while not tell("peek", signal.SIGUSR1) and time.monotonic() < end:
            time.sleep(0.01)                                     # the other one is about to write its PID
        return
    faded = False                                                # hidden by Hyprland, back on its own layer
    if not bar_to(wb, True):
        return
    try:
        ev = ipc.Events()
        while not done:
            ready, _, _ = select.select([ev.sock, wake_r], [], [], 2.0)      # 2 s: how soon it sees that Waybar has ended
            if wake_r in ready:
                os.read(wake_r, 64)
            while flips:
                flips.pop()
                if gone(wb):
                    return                                       # a new bar starts on its own layer
                if not any(x[1] == OVERLAY for x in bar_surfaces(wb)):
                    if bar_to(wb, True):
                        faded = False
                elif remap_in(wb):
                    # WORKAROUND(hyprland 0.53, docs/decisions/0014-bar-over-fullscreen.md): a layer
                    # that moves under a fullscreen window becomes invisible, and stays so behind a
                    # translucent one. While the flag exists, the shim maps the bar afresh instead.
                    try:
                        REMAP_FLAG.touch()
                        faded = not bar_to(wb, False)
                    finally:
                        REMAP_FLAG.unlink(missing_ok=True)
                elif bar_to(wb, False):
                    faded = True
            if ev.sock in ready:
                ev.lines(0)                                      # OSError if Hyprland has ended
                time.sleep(0.05)                                 # let the announced change settle
                while ev.lines(0):
                    pass
                if covered(mon) != mon:
                    break
            if gone(wb):
                return
    except OSError:
        pass
    if not gone(wb):
        if any(x[1] == OVERLAY for x in bar_surfaces(wb)):
            bar_to(wb, False)                                    # nothing covers it, so it stays visible
        # Without the shim, the bar is still hidden. Up and back shows it again.
        elif faded and not done and bar_to(wb, True):
            bar_to(wb, False)
