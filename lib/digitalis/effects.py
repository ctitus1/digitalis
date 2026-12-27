"""Screen effects, performance mode and window gaps: a setting and a Hyprland fragment for each.

hyprland.conf sources the fragments from current/. They are written under fragment_lock, from the
state as it is read there, because another command may have changed it in the meantime.
"""
from __future__ import annotations

import signal

from .base import CURRENT, NoSuch, hw, near, on_ac, usage, write_atomic
from .proc import notify, pids_named, signal_pids, signal_proc, tell
from .hypr import hyprctl
from .state import FX_ANIMATED, FX_NAMES, FX_ORDER, fragment_lock, load_state, state_change
from .palette import bar_mode, load_palette

from common.protocol import BAR_MODE, BAR_PERF


# ───────────────────────────────────────────────────────────── fx + perf
def write_fx(fx: str) -> None:
    lines = ["# DIGITALIS generated: screen shader state"]
    if fx in FX_ORDER and fx != "off":
        shader = CURRENT / "shaders" / f"{fx}.frag"
        lines.append(f"decoration:screen_shader = {shader}")
        if fx in FX_ANIMATED:
            lines.append("debug:damage_tracking = 0")
    write_atomic(CURRENT / "fx.conf", "\n".join(lines) + "\n")


def shader_again() -> list[str]:
    """Return the keywords that make Hyprland read the screen effect's shader again.

    A mode switch needs them, because the effects are tinted with the accent. The list is empty
    without an effect or in performance mode. Call this and send them under one fragment_lock, or
    they can bring back an effect that was just switched off.
    """
    st = load_state()
    fx = st["fx"]
    if fx not in FX_ORDER or fx == "off" or st["perf"]:
        return []
    return [f"keyword decoration:screen_shader {CURRENT / 'shaders' / f'{fx}.frag'}"]


PERF_CONF = """# DIGITALIS generated: perf mode (games / sims)
animations:enabled = false
decoration:blur:enabled = false
decoration:shadow:enabled = false
decoration:dim_inactive = false
decoration:screen_shader =
debug:damage_tracking = 2
general:col.active_border = {border}
"""


def perf_border(m: dict) -> str:
    """Return performance mode's border: one flat accent instead of a gradient."""
    return f"rgb({m['primary'].lstrip('#')})"


def still() -> bool:
    """Return whether GNOME's settings ask for less motion. The widgets ask GTK (widgets/common/motion.py)."""
    from .looks import interface_now                    # late: most commands here don't ask
    return interface_now(("enable-animations",)).get("enable-animations") == "false"


def write_perf(on: bool, mode: str | None = None) -> bool:
    """Write what performance mode, or GNOME's setting for less motion, changes in Hyprland. Return whether that is new."""
    if on:
        pal = load_palette(sure=True)["mode"][mode or load_state(sure=True)["mode"]]
        text = PERF_CONF.format(border=perf_border(pal))
    else:
        text = "# DIGITALIS generated: perf mode off\n" + ("animations:enabled = false\n" if still() else "")
    changed = write_atomic(CURRENT / "perf.conf", text)
    write_ghostty_smear(on)
    return changed


def write_ghostty_smear(perf: bool | None = None) -> bool:
    """Write Ghostty's include file for the cursor smear, and return whether it changed.

    The smear runs while the charger is in and performance mode is off. With it, Ghostty redraws a
    focused window every 8 ms, which keeps the integrated GPU at its top clock. Without a graphics
    driver the processor draws each of those frames. templates/
    ghostty-pace.css, loaded with it, halves the frames that GTK shows of that. An empty
    custom-shader clears the list from Ghostty's own config, which comes first.

    After a change, the caller sends SIGUSR2 to every Ghostty.
    """
    if perf is None:
        perf = load_state(sure=True)["perf"]
    calm = not perf and still()
    slow = hw().no_driver()
    on = not (perf or calm or slow) and on_ac()
    why = ("on" if on else "off (performance mode)" if perf else "off (less motion)" if calm else "off (no graphics driver)" if slow
           else "off (on battery)")
    return write_atomic(CURRENT / "ghostty-smear",
                        f"# DIGITALIS generated: Ghostty's cursor smear {why}\n"
                        + (f"gtk-custom-css = ?{CURRENT / 'ghostty-pace.css'}\n" if on else "custom-shader =\n"))


# windows edge to edge, with square corners
NO_GAPS = {"general:gaps_in": "0", "general:gaps_out": "0", "decoration:rounding": "0"}


def write_gaps(on: bool) -> None:
    """Write what `digitalis gaps off` sets. With the gaps on there is nothing: the user's values hold, or hyprland.conf's."""
    lines = [f"# DIGITALIS generated: gaps {'on' if on else 'off'} (digitalis gaps toggle)"]
    lines += [] if on else [f"{k} = {v}" for k, v in NO_GAPS.items()]
    write_atomic(CURRENT / "gaps.conf", "\n".join(lines) + "\n")


def cmd_gaps(args: list[str]) -> None:
    """Handle `digitalis gaps`: switch the space between windows on or off, at once."""
    if not args:
        print("on" if load_state(sure=True)["gaps"] else "off")
        return
    want = args[0]
    if len(args) > 1 or want not in ("on", "off", "toggle"):
        usage("gaps")
    with state_change() as st:
        on = (not st["gaps"]) if want == "toggle" else want == "on"
        st["gaps"] = on
    with fragment_lock():
        now = load_state(sure=True)["gaps"]
        write_gaps(now)
        if now:                                               # only Hyprland's files know what they were
            hyprctl("reload")
        else:
            hyprctl("--batch", " ; ".join(f"keyword {k} {v}" for k, v in NO_GAPS.items()))
    print("on" if on else "off")


def cmd_fx(args: list[str]) -> None:
    if not args:
        print(load_state(sure=True)["fx"])
        return
    want = args[0]
    if len(args) > 1 or want not in (*FX_ORDER, "cycle"):
        if len(args) == 1 and not want.startswith("-"):
            names = {**{n: n for n in (*FX_ORDER, "cycle")}, **{name: i for i, name in FX_NAMES.items()}}
            *listed, last = (i if name.lower() == i else f"{i} ({name})" for i, name in FX_NAMES.items())
            raise NoSuch(f"There's no screen effect called {want!r}.{near(want, names)}\n  They are {', '.join(listed)} and {last}.")
        usage("fx")
    with state_change() as st:
        if want == "cycle":
            want = FX_ORDER[(FX_ORDER.index(st["fx"]) + 1) % len(FX_ORDER)] if st["fx"] in FX_ORDER else "off"
        st["fx"] = want
    write_atomic(*bar_mode(st["mode"], want))
    signal_proc("waybar", signal.SIGRTMIN + BAR_MODE)       # the mode tab has a class for the effect
    with fragment_lock():
        st = load_state(sure=True)
        now, perf = st["fx"], st["perf"]
        write_fx(now)
        if not perf:
            if now == "off":
                hyprctl("keyword", "decoration:screen_shader", "[[EMPTY]]")
                hyprctl("keyword", "debug:damage_tracking", "2")
            else:
                hyprctl("keyword", "debug:damage_tracking", "0" if now in FX_ANIMATED else "2")
                hyprctl("keyword", "decoration:screen_shader", str(CURRENT / "shaders" / f"{now}.frag"))
    if perf:
        title, body = (("Screen effect off", "It stays off when performance mode ends.") if want == "off" else
                       (f"{FX_NAMES[want]} is waiting", "It comes on when performance mode ends."))
        notify(title, body, tag="digitalis-fx", subject="Screen effect")
        return
    how = ""
    if want != "off":
        from common import binds                     # late: only for this text
        key = binds.now().text("Super", "Shift", "X")
        how = f"{key} turns it off." if key else ""
    notify("Screen effect off" if want == "off" else FX_NAMES[want], how, tag="digitalis-fx", subject="Screen effect")
    print(want)


def cmd_perf(args: list[str]) -> None:
    """Handle `digitalis perf`. game-start and game-end come from GameMode's hooks.

    The end of a game switches performance mode off only if a game switched it on.
    """
    if not args:
        print("on" if load_state(sure=True)["perf"] else "off")
        return
    want = args[0]
    if len(args) > 1 or want not in ("on", "off", "toggle", "game-start", "game-end"):
        usage("perf")
    with state_change() as st:
        was = st["perf"]
        if want == "game-start":
            on, st["perf_game"] = True, st["perf_game"] or not was
        elif want == "game-end":
            on, st["perf_game"] = was and not st["perf_game"], False
        else:
            on = (not was) if want == "toggle" else want == "on"
            st["perf_game"] = False                  # by hand, so the end of a game leaves it
        st["perf"] = on
    if want.startswith("game-") and on == was:
        print("on" if on else "off")
        return
    with fragment_lock():
        now = load_state(sure=True)["perf"]                   # another command may have changed it
        write_perf(now)
        signal_pids(pids_named("ghostty")["ghostty"], signal.SIGUSR2)    # reads ghostty-smear again
        hyprctl("reload")
        for name in ("wall", "kbd"):
            tell(name, signal.SIGUSR1 if now else signal.SIGUSR2)  # USR1 pauses, USR2 resumes
    signal_proc("waybar", signal.SIGRTMIN + BAR_PERF)
    if on:
        from common import binds                     # late: only for this text
        back = "It ends with the game." if want == "game-start" else f"{binds.now().text('Super', 'Shift', 'G') or 'The Digitalis menu'} brings them back."
    notify(f"Performance mode is {'on' if on else 'off'}", f"No blur, shadows or motion.\n{back}" if on else "",
           tag="digitalis-perf", subject="Performance mode")
    print("on" if on else "off")
