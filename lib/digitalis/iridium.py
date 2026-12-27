"""IRIDIUM's glide round the spectrum (`digitalis drift`).

This process runs while IRIDIUM is the mode. drift_start starts it, and the session's watch starts
it again if it ends (drift_keep).
"""
from __future__ import annotations

import contextlib
import json
import signal
import sys
import time

from .base import Fail
from .proc import running_pid, single_instance
from .hypr import fullscreen_on, hypr_alive, hypr_ipc, in_hyprland
from .state import DRIFT_MODE, Unread, fragment_lock, load_state, load_themes, theme_lock
from .palette import load_palette
from .looks import DRIFT_GTK, apply_gtk_theme
from .effects import shader_again
from .render import QT_SRCS, render_all
from .switch import apply_mode, drift_start
from .live import LiveHue

from common.hypr import dark          # base has put widgets/ on sys.path

DRIFT_PERIOD = 120.0                                # s for a full turn, so 3 degrees a second
DRIFT_FAST = 0.2                                    # s between two hues for the quick surfaces
DRIFT_APPS = 1.0                                    # s between two for terminals, Neovim and mako
DRIFT_FULL = 30.0                                   # s between two renders of every file: prompt, Qt, GTK's css


def drift_held() -> str | None:
    """Return why the hue should stand still now, or None.

    It moves on battery, in games and under fullscreen windows too. It stands still only while
    nobody can see it: the screen is locked, or all screens are off.
    """
    if running_pid("lock"):
        return "locked"
    try:
        mons = json.loads(hypr_ipc("j/monitors"))
    except (OSError, ValueError):
        return "no Hyprland"
    if dark(mons):
        return "screen off"
    return None


def fullscreen_any() -> bool:
    """Return whether a screen shows a fullscreen window. A maximised one doesn't count."""
    try:
        clients = json.loads(hypr_ipc("j/clients"))
        return any(fullscreen_on(m, clients) for m in json.loads(hypr_ipc("j/monitors")))
    except (OSError, ValueError, KeyError, TypeError):
        return False


def drift_glide() -> None:
    """Turn the hue until another mode is picked. Each kind of surface follows at its own pace.

    The quick surfaces take each degree (LiveHue.fast), the terminals every DRIFT_APPS seconds, GTK
    and Qt apps every DRIFT_GTK degrees. Every DRIFT_FULL seconds, all files are written.
    """
    if not single_instance("drift"):
        return
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    live = LiveHue(DRIFT_MODE)
    hue = float(load_themes(sure=True)["rainbow"])
    last = apps_at = full_at = time.monotonic()
    gtk_q = None
    gtk_wait = 0.0                              # after a fullscreen window was seen: when to look again
    said: set[str] = set()                      # unexpected errors already in the log
    while True:
        now = time.monotonic()
        try:
            if live.gone or load_state(sure=True)["mode"] != DRIFT_MODE:
                return
        except Unread:
            continue
        if held := drift_held():
            if held == "no Hyprland" and not (in_hyprland() and hypr_alive()):
                return                          # Hyprland has ended; the next login starts another
            last = now
            time.sleep(1.0)
            continue
        hue = (hue + 360.0 / DRIFT_PERIOD * min(now - last, 1.0)) % 360.0    # no jump after a stall
        last = now
        h = int(hue) % 360
        try:
            if h != live.fast_hue:
                live.fast(h)
            if now - full_at >= DRIFT_FULL and fullscreen_any():
                # The files of programs that aren't on the screen wait until the game or film ends.
                full_at = now
            elif now - full_at >= DRIFT_FULL:
                with theme_lock(wait=False) as mine:
                    if mine and live._ours():
                        # Never reload Hyprland here. It stutters, leaves DRM blobs behind
                        # (display_blobs in status.py), and drops the binds and options set at run
                        # time.
                        apply_mode(DRIFT_MODE, hypr=False)
                        full_at = apps_at = now
                        live.apps_hue = h
                        gtk_q = round(h / DRIFT_GTK) * DRIFT_GTK % 360
            elif now - apps_at >= DRIFT_APPS and h != live.apps_hue and live.apps(h):
                apps_at = now
            q = round(h / DRIFT_GTK) * DRIFT_GTK % 360
            # GTK apps also wait while something is fullscreen: each step costs every one of them a
            # whole new theme, unseen. Looking takes two requests to Hyprland, so do it every 2 s.
            if q != gtk_q and now >= gtk_wait and fullscreen_any():
                gtk_wait = now + 2.0
            elif q != gtk_q and now >= gtk_wait:
                with theme_lock(wait=False) as mine:
                    if mine and live._ours():
                        apply_gtk_theme(DRIFT_MODE, load_palette(sure=True)["mode"][DRIFT_MODE])
                        drift_shader()
                        # qt6ct applies a change 3 s after the last one in its folder, so Qt apps
                        # can't follow more often than this step (about every 5 s).
                        render_all(DRIFT_MODE, quiet=True, only=QT_SRCS, live=True)
                        gtk_q = q
        except Fail as e:
            print(f"{time.strftime('%H:%M:%S')} drift: {e}", file=sys.stderr, flush=True)
            time.sleep(0.5)
        except Exception as e:  # noqa: BLE001 - go on, or the colours would stand still
            # Log each error only once.
            if (why := f"{type(e).__name__}: {e}") not in said:
                said.add(why)
                print(f"{time.strftime('%H:%M:%S')} drift: {why}", file=sys.stderr, flush=True)
            time.sleep(0.5)
        time.sleep(max(0.0, DRIFT_FAST - (time.monotonic() - now)))


def drift_shader() -> None:
    """Draw the screen effect's shader again in the present hue, and have Hyprland load it.

    Hyprland compiles it each time, so this comes with a GTK step and not with each degree.
    """
    if not in_hyprland() or not shader_again():
        return
    render_all(DRIFT_MODE, quiet=True, only={f"shaders/{load_state()['fx']}.frag"}, live=True)
    with fragment_lock(), contextlib.suppress(OSError):
        for k in shader_again():
            hypr_ipc(k)


def drift_keep() -> None:
    """Start the glide again if it has ended while IRIDIUM is the mode, for the session's watch."""
    if load_state()["mode"] == DRIFT_MODE and not drift_held():
        drift_start()


def cmd_drift(_: list[str]) -> None:
    drift_glide()
