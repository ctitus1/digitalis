"""A mode switch: prepare everything slow, then recolour every surface in the same moment.

apply_mode is the only way into a new mode. The caller holds theme_lock.

Design: docs/decisions/0010-mode-switch-order.md, docs/develop/mode-switch.md#a-mode-switch
"""
from __future__ import annotations

import contextlib
import json
import re
import signal
import sys
import threading
import time
from pathlib import Path

from .base import CURRENT, RUN, SELF, Fail
from .proc import elsewhere, have, pids_named, running_pid, sh, signal_pids, signal_user_cava, spawn, tell
from .services import SERVICES
from .hypr import hypr_ipc, in_hyprland
from .state import DRIFT_MODE, Unread, fragment_lock, load_state, state_change
from .palette import load_palette
from .looks import (
    apply_btop, apply_cursor, apply_editor_scheme, gtk_looks, interface_confirm, interface_now, interface_set, title_bars_on, write_looks,
)
from .lock import LOCK_DIR, lock_art, lock_build_later
from .effects import perf_border, shader_again
from .own import apps_of, commands_of, entries, run_commands, signals_of
from .render import build_context, fill, render_all, write_held

from common.protocol import BAR_MODE, BAR_REC

# ───────────────────────────────────────────────────────────── reload fan-out
def themed_apps() -> tuple[str, ...]:
    """Return the processes to look for before a change of colours: `app` in the manifests, and the bar."""
    return ("waybar", *apps_of(entries()[0]))


# The wallpaper and the keyboard first: they crossfade together.
WIDGETS_THEMED = tuple(sorted((s.name for s in SERVICES if s.restyle), key=lambda name: name not in ("wall", "kbd")))


def reload_apps(pids: dict[str, list[int]], btop: bool) -> None:
    """Send each running program the signal that its entry in the manifest names, without waiting for it."""
    for app, sig in signals_of(entries()[0]):
        if app == "cava":
            signal_user_cava(pids[app])              # in a terminal: reloads its colours only
        elif app != "btop" or btop:
            signal_pids(pids[app], sig)


def tell_bar(pids: dict[str, list[int]]) -> None:
    """Signal Waybar to draw the mode tab and the recording dot again.

    Everything else follows by itself: Waybar reloads its style when style.css changes. Never send
    it a full reload here, which rebuilds the bar and can change its height.
    """
    signal_pids(pids["waybar"], signal.SIGRTMIN + BAR_MODE)
    signal_pids(pids["waybar"], signal.SIGRTMIN + BAR_REC)


def tell_ours() -> None:
    """Signal the widgets to read palette.json again and restyle."""
    for name in WIDGETS_THEMED:
        tell(name, signal.SIGUSR2)


def reload_everything(pids: dict[str, list[int]]) -> list[threading.Thread]:
    """Reload the programs that need more than a signal, and return the threads to wait for.

    These are mako and Terminator. Each may block for a while, so they run side by side. The
    terminals get their signal earlier, and the widgets, the mode tab and Hyprland later.
    """
    # mako isn't timed to the bar. It makes the cards on the screen again and fades them in over
    # 0.1 s, and no delay lined that up (docs/decisions/0010-mode-switch-order.md).
    work = []
    if have("makoctl"):
        work.append(threading.Thread(target=sh, args=("makoctl", "reload")))
    if pids.get("terminator"):
        work.append(threading.Thread(target=terminator_reload))
    for t in work:
        t.start()
    # The user's commands aren't in the list: no switch waits for them.
    run_commands(commands_of(entries()[0], pids))
    # Never restart the volume card (widgets/osd) here, or a key pressed meanwhile shows nothing.
    # It watches palette.json, and so follows the hue slider too.
    return work


def border_fade() -> dict | None:
    """Return Hyprland's animation for border colours, or None if it is off or unknown."""
    try:
        for group in json.loads(hypr_ipc("j/animations")):
            for a in group if isinstance(group, list) else ():
                if isinstance(a, dict) and a.get("name") == "border":
                    return a if a.get("enabled") else None
    except (OSError, ValueError, TypeError):
        pass
    return None


def hypr_settle(written: list[Path]) -> bool:
    """Return whether Hyprland still needs a reload after a switch's keywords.

    A keyword can't replace the title bars' buttons, only add one, and it can't change the
    session's environment or the keyboard layout. `written` tells whether the last two changed.
    """
    return title_bars_on() or any(p in written for p in (CURRENT / "env.conf", CURRENT / "input.conf"))


def terminator_reload() -> None:
    """Reload Terminator over D-Bus, the only way it reads its config again after its start.

    One process holds all of its windows.
    """
    r = sh("busctl", "--user", "list", "--acquired", "--no-legend", capture=True, timeout=2)
    for line in r.stdout.splitlines() if r else ():
        name = line.split(maxsplit=1)[0] if line.strip() else ""
        if name.startswith("net.tenshu.Terminator2"):
            sh("busctl", "--user", "call", name, "/net/tenshu/Terminator2", name, "reload_configuration", timeout=2)
BAR_STEADY_S = 0.35                          # when a switch gives the bar its hover fade back
# Waybar needs about 55 ms to show a new style file, Hyprland one frame. The borders, the pointer,
# the widgets and the mode tab's name wait this long, so that they change with the bar.
BORDERS_AFTER_S = 0.05


def btop_reloads() -> bool:
    """Return whether btop reads its config again on SIGUSR2. Versions before 1.3 end on it."""
    r = sh("btop", "--version", capture=True)
    v = re.search(r"(\d+)\.(\d+)", re.sub(r"\x1b\[[0-9;]*m", "", r.stdout)) if r else None
    return bool(v) and (int(v.group(1)), int(v.group(2))) >= (1, 3)


def apply_mode(want: str, hypr: bool = True) -> None:
    """Render and save a mode, and recolour every surface. The caller holds theme_lock.

    With `hypr` False, Hyprland isn't reloaded even if something needs it (IRIDIUM). This blocks
    until every surface has its colours, usually under half a second. It sends no notification,
    because the whole screen shows the change. In a try elsewhere(), it only writes the files.
    """
    if elsewhere():
        write_looks(want, load_palette(sure=True)["mode"][want])       # first: the render names the icons and the pointer
        render_all(want, quiet=True, apply=False)
        with state_change() as st:
            st["mode"] = want
        print("This home isn't the one of a running desktop, so only the files were written, with the GTK theme, icons and pointer.\n"
              "  GNOME's settings select those three at the next login there.", file=sys.stderr)
        return
    # 1. Everything slow, which shows nothing yet. `held` gets the files that programs watch.
    held: list = []
    written = render_all(want, quiet=True, looks=False, held=held, bar_fade="0ms")
    pal = load_palette(sure=True)
    m = pal["mode"][want]
    changes, prune = gtk_looks(want, m, interface_now())
    with state_change() as st:
        st["mode"] = want
    if not m.get("drift"):
        lock_art(m)                              # after the save: the drawing reads the mode
    ctx = build_context(pal, want)
    keywords = hypr_colour_keywords(ctx) if in_hyprland() else []
    settle = hypr and in_hyprland() and hypr_settle(written)
    fade = border_fade() if keywords and hypr else None
    if fade and not (fade.get("overridden") and fade.get("speed")):
        fade = None                              # inherited: no keyword could give it back
    if fade:
        # The 300 ms fade of the borders is meant for a change of focus. Switch it off here, so that
        # the borders change in one frame. The reload brings it back, or the `finally` below.
        keywords.insert(0, "keyword animation border,0")
    apply_btop()
    pids = pids_named(*themed_apps())
    btop = bool(pids.get("btop")) and btop_reloads()      # starts `btop --version`, so not later
    # 2. The moment. The terminals come first because they take longest to repaint, then GTK apps,
    # the files that programs watch, and the signals. The fastest wait for BORDERS_AFTER_S.
    t0 = time.monotonic()
    reload_apps(pids, btop)
    work = [interface_set(changes), threading.Thread(target=apply_editor_scheme, args=(want,))]
    work[-1].start()
    try:
        ours = [h for h in held if h[0] == CURRENT / "palette.json"]       # the widgets read this one
        write_held([h for h in held if h not in ours])
        work += reload_everything(pids)

        def hyprland() -> None:                  # and the bar's tab, the widgets and the pointer
            tell_bar(pids)
            with contextlib.suppress(OSError):
                write_held(ours)
            tell_ours()
            if keywords:
                with fragment_lock(), contextlib.suppress(OSError):
                    # Without a reload to follow, the screen shader has to be read again here, or it
                    # keeps the old mode's tints.
                    hypr_ipc("[[BATCH]]" + " ; ".join(perf_keywords(keywords, ctx) + ([] if settle else shader_again())))
            apply_cursor(m)
        work.append(threading.Timer(max(0.0, t0 + BORDERS_AFTER_S - time.monotonic()), hyprland))
        work[-1].start()
        for t in work:
            if t:
                t.join(5)
        interface_confirm(changes)
    finally:
        # Even after a failure above, give the borders and the bar their fades back.
        if want != DRIFT_MODE or settle:
            # 3. All surfaces show the new colours by now (about 0.25 s). The reload stalls the
            # compositor for some 10 ms. config-only leaves the screens as they are.
            time.sleep(max(0.0, t0 + BAR_STEADY_S - time.monotonic()))
            if settle:
                with contextlib.suppress(OSError):
                    hypr_ipc("reload config-only")
        if fade and not (border_fade() or {}).get("enabled"):
            try:                                 # there was no reload, or it failed
                hypr_ipc(f"keyword animation border,1,{fade['speed']:g},{fade['bezier']}" + (f",{fade['style']}" if fade.get("style") else ""))
            except OSError:
                pass
        if want != DRIFT_MODE:
            # The bar's colours have changed without its hover fade (render_all). Bring that back.
            with contextlib.suppress(Fail, OSError):
                render_all(want, quiet=True, only={"waybar-style.css"})
    if prune:
        prune()
    if want == DRIFT_MODE:
        drift_start()


def hypr_colour_keywords(ctx: dict) -> list[str]:
    """Return the Hyprland templates' colours as `keyword` commands for this palette.

    They do what a reload would, but keep the binds and options set at run time, and can go out many
    times a second. The title bars' buttons are left out: they are a list, which only a reload
    replaces. Pass the result through perf_keywords before sending it.
    """
    out = []
    for src in ("hyprland-colors.conf", "hypr-plugins.conf"):
        tmpl, rendered, _faults = fill(src, ctx)
        path: list[str] = []
        block: list[tuple[str, str]] = []          # a window rule's colours, until its name is known
        name = ""
        # Pair each rendered line with the template's. A token's value never holds a newline. Cut
        # comments from the rendered line: in the template, `mix(#000000,0.5)` isn't one.
        for raw, done in zip(tmpl.splitlines(), rendered.splitlines()):
            line = done.split("#", 1)[0].strip()
            if line.endswith("{"):
                path.append(line[:-1].strip())
                block, name = [], ""
            elif line == "}":
                if path and path[-1] == "windowrule":
                    out += [f"keyword windowrule[{name}]:{k} {v}" for k, v in block if name]
                path and path.pop()
            elif "=" in line and not line.startswith("$"):
                key, value = (x.strip() for x in line.split("=", 1))
                if path and path[-1] == "windowrule" and key == "name":
                    name = value
                elif "|hypr" in raw and key != "hyprbars-button":
                    if path and path[-1] == "windowrule":
                        block.append((key, value))
                    else:
                        out.append(f"keyword {':'.join([*path, key])} {value}")
    return out


def perf_keywords(keywords: list[str], ctx: dict) -> list[str]:
    """Return the keywords with the border that performance mode wants while it is on.

    Call this and send the result under one fragment_lock, or a game that starts in between gets
    its plain border overwritten. If the state can't be read, the border keyword is left out.
    """
    border = "keyword general:col.active_border "
    try:
        if not load_state(sure=True)["perf"]:
            return keywords
        flat = [border + perf_border(ctx)]
    except Unread:
        flat = []
    return [k for k in keywords if not k.startswith(border)] + flat


def drift_start() -> None:
    """Start IRIDIUM's glide unless it runs. The process holds a single-instance lock of its own."""
    if not running_pid("drift"):
        spawn(sys.executable, SELF, "drift", log=RUN / "drift.log")
        # Draw IRIDIUM's lock screen now, so that its first lock finds one (lock_art_args).
        if not any(LOCK_DIR.glob("i*")):
            lock_build_later()
