"""The size of text and of the pointer, and whether things move (`digitalis text`, `pointer`, `motion`).

These are GNOME's settings, which other programs follow too, so Digitalis keeps no copy. Its widgets hear
of a change through GTK. The panels' process has Hyprland follow (widgets/quick/panels/app.py).
"""
from __future__ import annotations

import signal

from .base import Fail, NoSuch, usage
from .effects import write_perf
from .hypr import hyprctl, in_hyprland
from .looks import CURSOR_SIZE, CURSOR_SIZES, IFACE, cursor_scale, cursor_size, interface_now, make_cursor
from .proc import pids_named, sh, signal_pids
from .render import TEXT_SIZES, render_all
from .state import fragment_lock, load_state, theme_lock

# Percent. GNOME takes 50 to 300, but its own windows stop fitting.
TEXT_LIMITS = (80, 200)


def gnome_set(key: str, value: str) -> None:
    r = sh("gsettings", "set", IFACE, key, value)
    if r is None or r.returncode:
        raise Fail(f"GNOME's setting {key} couldn't be set, so nothing changed. Try it by hand:\n  gsettings set {IFACE} {key} {value}")


def text_size(now: dict | None = None) -> int:
    """Return the size of text in percent. `now` is an answer of interface_now, to ask only once."""
    try:
        return round(float((interface_now(("text-scaling-factor",)) if now is None else now).get("text-scaling-factor", "1")) * 100)
    except ValueError:
        return 100


def motion(now: dict | None = None) -> bool:
    return (interface_now(("enable-animations",)) if now is None else now).get("enable-animations") != "false"


def number(word: str, now: int, step: int, limits: tuple[int, int], unit: str) -> int:
    """Return the size that a word asks for: a number, larger, smaller or default."""
    low, high = limits
    if word in ("larger", "smaller"):
        return max(low, min(high, now + (step if word == "larger" else -step)))
    word = word.removesuffix("%").removesuffix("px")
    if not word.isdecimal() or not low <= int(word) <= high:
        raise NoSuch(f"The size is a number from {low} to {high} {unit}, not {word!r}.")
    return int(word)


def cmd_text(args: list[str]) -> None:
    """Handle `digitalis text`. `follow` gives the notifications and Qt programs the size of GNOME's setting."""
    if len(args) > 1:
        usage("text")
    if args and args[0] != "follow":
        want = 100 if args[0] == "default" else number(args[0], text_size(), 10, TEXT_LIMITS, "percent")
        gnome_set("text-scaling-factor", str(want / 100))
    if args:
        with theme_lock():
            wrote = render_all(load_state(sure=True)["mode"], quiet=True, only=set(TEXT_SIZES))
        if any(p.parent.name == "mako" for p in wrote):
            sh("makoctl", "reload")
    if args != ["follow"]:
        print(f"{text_size()}%")


def cursor_most(outs: list[dict] | None = None) -> int:
    """Return the largest size of the pointer that these screens can show. A larger one looks the same."""
    return CURSOR_SIZES[1] // cursor_scale(outs)


def cmd_pointer(args: list[str]) -> None:
    """Handle `digitalis pointer`: how large the pointer is."""
    if len(args) > 1:
        usage("pointer")
    if args:
        want = CURSOR_SIZE if args[0] == "default" else number(args[0], cursor_size(), 8, (CURSOR_SIZES[0], cursor_most()), "pixels")
        make_cursor(want)
        gnome_set("cursor-size", str(want))
    print(cursor_size())


def cmd_motion(args: list[str]) -> None:
    """Handle `digitalis motion`. `follow` has Hyprland and Ghostty do what GNOME's setting says."""
    word = args[0] if args else ""
    if len(args) > 1 or word not in ("", "on", "off", "toggle", "follow"):
        usage("motion")
    if word not in ("", "follow"):
        gnome_set("enable-animations", str(not motion() if word == "toggle" else word == "on").lower())
    if word:
        with fragment_lock():
            perf = load_state(sure=True)["perf"]
            if write_perf(perf) and in_hyprland():
                hyprctl("reload")
                signal_pids(pids_named("ghostty")["ghostty"], signal.SIGUSR2)    # reads ghostty-smear again
    if word != "follow":
        print("on" if motion() else "off")
