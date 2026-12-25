"""`digitalis theme`: pick a mode or a hue, and keep saved modes."""
from __future__ import annotations

import contextlib
import os
import re
import sys
import time

from .base import NoSuch, near, number, usage
from .state import (
    BUILTIN_MODES, MODE_ALIASES, THEME_WORDS, all_modes, load_state, load_themes, name_free, next_mode, own_colour,
    save_themes, set_custom, theme_lock, theme_queue,
)
from .palette import load_palette, mode_name, palette_builder
from .render import _rgb
from .switch import apply_mode
from .live import LiveHue, theme_live


def short_name(raw: str) -> tuple[str, bool]:
    """Return a custom mode's name for some text, and whether it had to be cut.

    A name has at most 14 characters, as many as the mode tab on the bar shows.
    """
    whole = re.sub(r"[^a-z0-9-]+", "-", raw.strip().lower()).strip("-")
    name = whole[:14].strip("-")
    return name, name != whole


def theme_name(raw: str) -> str:
    name = short_name(raw)[0]
    if not name_free(name):
        raise NoSuch(f"A mode can't be called {raw!r}.\n  " + (
            "A mode that comes with Digitalis has that name." if name in (*BUILTIN_MODES, *MODE_ALIASES) else
            "Digitalis uses that word itself." if name in THEME_WORDS or name.startswith(("custom-", "rainbow-")) else
            "A name needs a letter from a to z or a digit."))
    return name


def mode_hue(mode: str) -> int:
    pb = palette_builder()
    return round(pb.hex_to_oklch(load_palette()["mode"][mode]["anchor"])[2]) % 360


# A burst of picks has ended when none has come for this long. Quick presses are 0.1 to 0.25 s
# apart, and each pick arrives 0.05 to 0.3 s after its key.
THEME_QUIET_S = 0.3
THEME_GATHER_S = 0.8      # but wait for that no longer than this


def background(args: list[str], form: str) -> tuple[list[str], dict]:
    """Take --ground and --strength out of the arguments, and return the rest and their values."""
    rest, given, todo = [], {}, list(args)
    while todo:
        word = todo.pop(0)
        key = {"--ground": "ground", "--strength": "strength"}.get(word)
        if key is None:
            rest.append(word)
            continue
        value = number(todo)
        if value is None or key in given:
            usage(form, "--ground takes a hue from 0 to 359, --strength a number from 0 to 100.")
        if key == "strength" and not 0 <= value <= 100:
            usage(form, f"--strength goes from 0 to 100, not {todo[0]}. More would cost the text its contrast.")
        given[key] = value
        todo.pop(0)
    return rest, given


def colour_of(hue: float, given: dict) -> dict:
    """Return the colour with this hue. A strength alone is for a background in the accent's hue."""
    return own_colour({"hue": hue, **({"ground": hue} if given else {}), **given})


def said(colour: dict) -> str:
    """Return a colour's background in words, or "" if it follows the accent."""
    return f"background {colour['ground']} at {colour['strength']}%" if "ground" in colour else ""


def cmd_theme(args: list[str]) -> None:
    want = args[0].lower() if args else "reload"        # the bar writes SODIUM
    want = MODE_ALIASES.get(want, want)
    args, given = background(args, f"theme {want}") if want in ("hue", "save") else (args, {})
    if want == "list":
        if len(args) != 1:
            usage("theme", "digitalis theme list shows the modes.")
        st = load_state()
        th = load_themes()
        own, pal = {**th["saved"], "custom": th}, load_palette()["mode"]
        tty = sys.stdout.isatty()                 # then show each name in its mode's accent
        for m in all_modes():
            name = f"{mode_name(pal[m]):<18}"
            if tty:
                name = "\x1b[38;2;{};{};{}m{}\x1b[0m".format(*_rgb(pal[m]["primary_text"]), name)
            print(f"{'*' if m == st['mode'] else ' '} {m:<16} {name} {pal[m]['anchor']}  hue {mode_hue(m)}  {said(own.get(m, {}))}".rstrip())
        return
    # Check the arguments before writing anything, and before waiting for the lock.
    hue = number(args, 2 if want == "save" else 1)
    if want in ("preview", "hue") and (hue is None or len(args) != 2):
        usage(f"theme {want}")
    if want == "save" and (len(args) not in (2, 3) or (len(args) == 3 and hue is None)):
        usage("theme save")
    if want == "remove":                     # by its name on the bar, or the one it was saved with
        saved = load_themes()["saved"]
        old = next((n for n in (args[1], args[1].lower(), short_name(args[1])[0]) if n in saved), "") if len(args) == 2 else ""
        if len(args) != 2:
            usage("theme remove")
        if not old:
            raise NoSuch(f"There's no saved mode called {args[1]!r}.{near(args[1], saved)}\n  Yours: {', '.join(saved)}" if saved else
                         "You haven't saved a mode yet.\n  digitalis theme save NAME keeps the custom colour as one.")
    if want in ("custom", "toggle", "next", "prev", "reload") and len(args) > 1:
        usage("theme", "digitalis theme list shows the modes.")
    name = theme_name(args[1]) if want == "save" else ""
    if want not in THEME_WORDS and (len(args) > 1 or want not in all_modes()):
        if want.startswith("-") or len(args) > 1:
            usage("theme", "digitalis theme list shows the modes.")
        words = [w for w in (*MODE_ALIASES, *all_modes(), *THEME_WORDS) if w not in ("live", "preview")]
        raise NoSuch(f"There's no mode called {want!r}.{near(want, words)}\n  digitalis theme list shows them all.")
    if want == "live":                       # the moving slider: hues on stdin
        if len(args) != 1:
            usage("theme live")
        theme_live()
        return
    if want == "preview":                    # one such step, for scripts
        live = LiveHue()
        # Does nothing if another change is being applied.
        if live.fast(round(hue) % 360):
            live.apps(round(hue) % 360)
        return
    if want not in ("hue", "save", "remove"):
        with theme_queue() as q:
            q.append([want, os.getpid(), time.monotonic()])
    asked = time.monotonic()
    # `free`: no other change was running, so this pick doesn't belong to a burst.
    with theme_lock(wait=False) as free, (contextlib.nullcontext() if free else theme_lock()):
        st = load_state(sure=True)           # under the lock, so that two toggles step twice
        th = load_themes(sure=True)
        if want == "hue":                    # the slider has settled: one full switch
            set_custom(th, colour_of(hue, given))
            save_themes(th)
            apply_mode("custom")
            print(f"custom {th['hue']}")
        elif want == "save":                 # save the custom colour, or HUE, under a name
            if name in th["saved"] and short_name(args[1])[1]:       # a longer name, cut to this one
                raise NoSuch(f"You already have a mode called {name}. Nothing changed.\n"
                             "  Names are cut to 14 characters, and that is what is left of this one.")
            th["saved"][name] = own_colour(th) if hue is None and not given else colour_of(th["hue"] if hue is None else hue, given)
            save_themes(th)
            apply_mode(name)
            print(name)
        elif want == "remove":
            gone_ = th["saved"].pop(old, None)
            if gone_ and st["mode"] == old:  # it was in use: keep its colour as the custom one
                set_custom(th, gone_)
            save_themes(th)
            if st["mode"] == old:
                apply_mode("custom")
            print(f"Deleted {old}")
        else:
            # Apply all picks that came while the lock was taken in one switch. The first process to
            # get the lock takes them, and the others find none left. After a wait for a switch,
            # more presses are probably on their way, so gather until they pause. A wait of a few ms
            # was only a step of IRIDIUM or of the slider.
            burst = not free and time.monotonic() - asked > 0.1
            end = time.monotonic() + (THEME_GATHER_S if burst else 0)
            while (now := time.monotonic()) < end:
                with theme_queue() as q:
                    last = max((w[2] for w in q), default=0.0)
                if now - last >= THEME_QUIET_S:
                    break
                time.sleep(min(end, last + THEME_QUIET_S) - now)
            with theme_queue() as q:
                picks, q[:] = list(q), []
            mode = st["mode"]
            for w, _pid, _at in picks:
                if w in ("toggle", "next", "prev"):
                    mode = next_mode(mode, th["saved"], -1 if w == "prev" else 1)
                elif w in (*BUILTIN_MODES, *th["saved"], "custom"):
                    mode = w
            if picks:
                apply_mode(mode)
            print(mode)
