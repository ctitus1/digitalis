"""What the user adds to a file that Digitalis writes: notifications and the bar.

    ~/.config/mako/local                 options and sections of mako, put into its config
    ~/.config/digitalis/bar.local.json   the clock's format, readings of one's own, and options, a place or false
                                         (hidden) for the bar's modules, or "only" those to keep

Both are read when the templates are filled, and checked first. mako doesn't start with a mistake in
its config, and Waybar can end on one. So a faulty file is left out whole, and reported.

Guide: docs/guides/settings.md
"""
from __future__ import annotations

import fnmatch
import html
import json
import os
import re
import shlex
import subprocess
import sys
from pathlib import Path

from .base import CONF, HOME, REPO, RUN, STATE_DIR, TEMPLATES, Fail, hw, near, write_atomic
from .own import OWN, Fault
from .proc import have

from common import cards                             # base puts widgets/ on sys.path
from common.panels import CLOCK_MARK, OWN_MARK
from common.protocol import BAR_OWN

MAKO_LOCAL = CONF / "mako" / "local"
BAR_LOCAL = STATE_DIR / "bar.local.json"
BAR_FILES = ("waybar-config.jsonc", "waybar-style.css", "waybar-colors.css")
# There while the bar runs without the user's additions, because it ended twice with them. A file
# that the user has changed since is tried again (bar_held).
BAR_HELD = RUN / "own-bar.held"


# ───────────────────────────────────────────────────────────── notifications
def directional(value: str) -> tuple[int, int, int, int] | None:
    """Return mako's one to four numbers as top, right, bottom, left, or None."""
    try:
        n = [int(v) for v in value.split(",")]
    except ValueError:
        return None
    return {1: lambda a: (a, a, a, a), 2: lambda a, b: (a, b, a, b), 3: lambda a, b, c: (a, b, c, b),
            4: lambda a, b, c, d: (a, b, c, d)}.get(len(n), lambda *_a: None)(*n)


_checked: dict[str, str] = {}


def mako_objects(text: str) -> str:
    """Return what mako says against a config, or "". It is asked once for each text."""
    if text not in _checked:
        try:
            # mako has no option that only checks. It reads its config before it looks for the bus,
            # and ends where there is none.
            r = subprocess.run(["mako", "-c", "/dev/stdin"], input=text, capture_output=True, text=True, errors="replace", timeout=2,
                               env={"PATH": os.environ.get("PATH", "/usr/bin"), "HOME": str(HOME),
                                    "DBUS_SESSION_BUS_ADDRESS": "unix:path=/nonexistent"})
            said = r.stderr.strip().splitlines()
        except (OSError, subprocess.SubprocessError):
            said = []
        _checked[text] = "\n".join(said[:-1]) if said and said[-1] == "Failed to parse config" else ""
    return _checked[text]


def mako_fault(said: str, path: Path) -> Fault:
    """Return mako's words as a fault: the reason of the first error, and its line."""
    at = re.search(r"\[[^\]\s]*:(\d+)\] (.*)", said)
    why = said.splitlines()[0] if not at or not said.startswith("[") else at[2]
    return Fault(f"Your settings for notifications are left out. mako says: {why}. It wants option=value, without a space or a comment. man 5 mako has them all",
                 path, int(at[1]) if at else 0)


def mako_tokens(fill) -> tuple[dict[str, str], list[Fault]]:
    """Return the tokens of templates/mako that depend on ~/.config/mako/local, and what is wrong with it.

    fill: replaces the tokens in a text, or raises Fail. So a colour there can be {{primary}}.
    """
    text, faults = "", []
    if MAKO_LOCAL.exists():
        try:
            text = fill(MAKO_LOCAL.read_text())
        except (OSError, ValueError, Fail) as e:
            faults = [Fault(f"Your settings for notifications are left out: {getattr(e, 'strerror', None) or e}", MAKO_LOCAL)]
        if text and have("mako") and (said := mako_objects(text)):
            text, faults = "", [mako_fault(said, MAKO_LOCAL)]
    lines = text.splitlines()
    first = next((i for i, line in enumerate(lines) if line.startswith("[")), len(lines))
    top = dict(line.split("=", 1) for line in lines[:first] if "=" in line and not line.startswith("#"))
    stay = top.get("default-timeout")
    # Above, the cards start under the top right window's title bar, because a critical card stays
    # and would cover its close button.
    # WORKAROUND(mako 1.10): at the bottom it leaves out the lowest card's own margin.
    edge = "40,0,0,0" if (where := top.get("anchor", "top-right")).startswith("top") else \
        f"0,0,{(directional(top.get('margin', '10')) or (10,) * 4)[2]},0" if where.startswith("bottom") else "0"
    return {"cards.edge": edge, "cards.apps": str(cards.APPS), "cards.ours": stay or str(cards.OURS), "cards.click": stay or str(cards.CLICK),
            # The user's time counts for Digitalis's cards too, which otherwise ask for the time to read them.
            # The kernel names only a screen that is connected at this moment. Without a name, the cards would come up
            # over the slides (DisplayWatch.cards), so take the one that nearly every built-in screen has.
            "cards.fixed": "1" if stay else "0", "cards.panel": hw().panel_port() or "eDP-1",
            "cards.own": "\n".join(lines[:first]), "cards.own_sections": "\n".join(lines[first:])}, faults


# ───────────────────────────────────────────────────────────── the bar
DATE, TIME = "{0:L%a %d %b}", "{0:L%H:%M}"                 # as templates/waybar-config.jsonc has them
# What a date or a time can be made of: a letter that Waybar's library and strftime both know.
LETTERS = re.compile(r"(?:[^%{}]|%[aAbBcCdDeFgGHIjmMnprRSTuUVwWxXyYzZ%])*")
SECONDS = re.compile(r"%[ScrTX]")
STRING = r'"(?:\\.|[^"\\])*"'


def read_jsonc(text: str) -> dict:
    """Return a JSON object with // comments and trailing commas. Raise ValueError if it isn't one."""
    text = re.sub(rf"({STRING})|//[^\n]*", lambda m: m[1] or "", text)
    got = json.loads(re.sub(rf"({STRING})|,(?=\s*[\]}}])", lambda m: m[1] or "", text))
    if not isinstance(got, dict):
        raise ValueError("it has to be an object in braces")
    if half := re.search("[\ud800-\udfff]", json.dumps(got, ensure_ascii=False)):
        raise ValueError(f"\\u{ord(half[0]):x} is half of a character. Write the character itself")
    return got


LOCAL = "custom/local"                               # the reading that local.json gives
OWN_NAME = re.compile(r"custom/[a-zA-Z][\w-]*")


def module_wrong(name: str, value: object, there: list[str]) -> str:
    """Return what is wrong with one key of bar.local.json, or "". there: the modules on the bar, with the user's."""
    if value is False and name in there:
        return ""
    if name in there and not isinstance(value, dict):
        return f"{name!r} takes an object with its options, or false to hide it"
    if name not in there:
        if not OWN_NAME.fullmatch(name):
            return f"the bar has no {name!r}.{near(name, there)} A reading of your own is called custom/NAME"
        return f"the bar has no {name!r}.{near(name, there)} For a reading of your own, it needs an exec, the command that prints it"
    if "exec" in value and not (isinstance(value["exec"], str) and value["exec"].strip()):
        return f"exec of {name!r} is the command that prints it, as one string"
    every = value.get("interval", 1)
    if every != "once" and (isinstance(every, bool) or not isinstance(every, (int, float)) or every <= 0):
        return f"interval of {name!r} is a number of seconds above 0, and {json.dumps(every)} isn't"
    if not isinstance(value.get("label", ""), str):
        return f"label of {name!r} is a word, as in \"DISK\""
    if "after" in value and "before" in value:
        return f"{name!r} can be after another part or before it, and not both"
    for side in ("after", "before"):
        if side in value and (value[side] == name or value[side] not in there):
            return f"{side} of {name!r} names another part of the bar, and {value[side]!r} isn't one.{near(str(value[side]), there)}"
    if name == "clock":
        for part in ("date", "time"):
            form = value.get(part, "")
            if not isinstance(form, str) or not LETTERS.fullmatch(form) or len(form) > 80:
                return f"{part!r} of the clock is written as for the command date, as in \"%H:%M:%S\", and {form!r} isn't"
    return ""


def clock_module(module: dict, mine: dict) -> dict:
    """Return the clock's module with the user's `date` and `time` put into its two formats."""
    forms = {part: mine[part] for part in ("date", "time") if part in mine}
    rest = {k: v for k, v in mine.items() if k not in forms}
    out = dict(module)
    for key in ("format", "format-alt"):
        text = str(out.get(key, ""))
        for part, usual in (("date", DATE), ("time", TIME)):
            if part in forms:
                text = text.replace(usual, f"{{0:L{html.escape(forms[part], quote=False)}}}" if forms[part] else "")
        out[key] = re.sub(r"<span[^<>]*></span>", "", text)     # what is left of an empty date
    out.update(rest)
    if SECONDS.search(str(out["format"])) and "interval" not in rest:
        out["interval"] = 1
    for key in ("format", "format-alt"):
        out[key] = CLOCK_MARK + str(out[key]).strip()
    return out


def own_reading(name: str, value: dict, local: dict) -> dict:
    """Return the module for a reading of the user's own. local: that of custom/local, whose look it takes.

    It prints plain text, for the `label`, or JSON as local.json has it. Its command runs in own.sh,
    which lets it give way.
    """
    mine = {k: v for k, v in value.items() if k != "label"}
    json_said = mine.get("return-type") == "json"
    out = {"tooltip": False, "hide-empty-text": True, "escape": not json_said}
    if name == LOCAL + "-exec":
        out = {k: v for k, v in local.items() if k not in ("exec", "restart-interval")}
        json_said = mine.get("return-type", "json") == "json"
    if "label" in value or json_said:
        shape = local["format"].removeprefix(OWN_MARK)
        out["format"] = shape.replace("{alt}", html.escape(value["label"]).replace("{", "{{").replace("}", "}}")) if value.get("label") else shape
    out.update(mine)
    out["format"] = OWN_MARK + str(out.get("format", "{}")).removeprefix(OWN_MARK)
    # Waybar runs a command again and again with an interval or a signal, and otherwise reads its lines.
    again = "interval" in mine or "signal" in mine and "restart-interval" not in mine
    out.setdefault(*("signal", BAR_OWN) if again else ("restart-interval", 5))
    out["exec"] = f"exec {shlex.quote(str(REPO / 'widgets/bar/own.sh'))} {'once' if again else 'stream'} {shlex.quote(mine['exec'])}"
    return out


def not_there() -> list[tuple[str, str]]:
    """Return (reading, program) for each reading of the user's own whose command begins with a program that isn't there."""
    out = []
    for name, value in bar_mine().items():
        words = value["exec"].split() if isinstance(value, dict) and isinstance(value.get("exec"), str) else []
        if words and re.fullmatch(r"[\w./~+-]+", words[0]):              # no quotes and no variable: the shell's own words
            r = subprocess.run(["/bin/sh", "-c", 'command -v "$1"', "sh", os.path.expanduser(words[0])], capture_output=True, check=False)
            if r.returncode:
                out.append((name, words[0]))
    return out


def bar_mine() -> dict:
    """Return what bar.local.json holds, or {} if it can't be read or the bar runs without it."""
    try:
        return read_jsonc(BAR_LOCAL.read_text()) if BAR_LOCAL.exists() and not bar_held() else {}
    except (OSError, ValueError):
        return {}


def not_kept(only: object, built: list[str], groups: dict[str, list[str]]) -> tuple[set[str], list[tuple[str, str]]]:
    """Return the parts that `only` of bar.local.json hides, and what is wrong with it, each with the word in question.

    built: the names of all parts. groups: the parts inside each group. A group stays with any of
    its parts, and brings all of them if it is named itself. If no name is right, nothing is hidden.
    A reading of the user's own is never in the result.
    """
    if not isinstance(only, list) or not only or not all(isinstance(n, str) for n in only):
        return set(), [('only is a list of the parts to keep, as in ["custom/ws*", "clock"]', "only")]
    wrong = [(f"only names parts of the bar, and {n!r} isn't one.{near(n, built)}", n) for n in only if not fnmatch.filter(built, n)]
    keep = {b for n in only for b in fnmatch.filter(built, n)}
    for group, parts in groups.items():
        if group in keep:
            keep.update(parts)
        elif keep.intersection(parts):
            keep.add(group)
    return set(built) - keep - {LOCAL} if keep else set(), wrong


def own_names() -> list[str]:
    """Return the names of the user's own modules, right or wrong, without custom/."""
    mine = bar_mine()
    found = [k + "-exec" if k == LOCAL else k for k, v in mine.items() if OWN_NAME.fullmatch(k) and isinstance(v, dict) and "exec" in v]
    return [k.removeprefix("custom/") for k in found]


# The groups of the bar whose first part has the line in front. Without that part, the next one has it.
GROUPS = (("custom/media-prev", "custom/media-play", "custom/media-next", "custom/media"), ("custom/claude", "custom/ollama"),
          ("bluetooth", "custom/net"), ("pulseaudio", "custom/brt", "custom/kbd", "custom/screens", "battery"), ("tray", "custom/more"))


def lines_moved(text: str) -> str:
    """Return Waybar's style with the line of each group in front of the first part that isn't hidden."""
    mine = bar_mine()
    parts = [p for g in GROUPS for p in g]
    hidden = {p for p in parts if mine.get(p) is False}
    if "only" in mine:
        hidden |= not_kept(mine["only"], [*parts, "group/more"], {"group/more": ["custom/more"]})[0]
    for first, *others in GROUPS:
        if first in hidden and (heir := next((p for p in others if p not in hidden), "")):
            css = lambda p: "#" + p.replace("/", "-")
            text = re.sub(rf"{css(first)}(?=[^{{}}]*\{{\s*margin-left: 4px)", css(heir), text)
    return text


def bar_style(text: str) -> str:
    """Return Waybar's style with every rule for custom/local extended to the user's other readings."""
    text, names = lines_moved(text), own_names()
    return re.sub(r"#custom-local((?:[.:][\w-]+)*)(?=\s*[,{])", lambda m: m[0] + "".join(f", #custom-{n}{m[1]}" for n in names), text) if names else text


def objection(name: str, text: str) -> str:
    """Return why a program would refuse this text of the user's, or "". Asked for those that end on a mistake."""
    if name == "mako" and have("mako"):
        return " ".join(mako_objects(text).splitlines()[:1])
    if name == "waybar-config.jsonc":
        try:
            read_jsonc(text)
        except ValueError as e:
            return str(e)
    return ""


def bar_held() -> bool:
    """Return whether the bar goes without the user's additions for now (hold_bar)."""
    try:
        since = BAR_HELD.stat().st_mtime
    except OSError:
        return False
    mine = bar_own()
    return bool(mine) and max(f.stat().st_mtime for f in mine) <= since


def bar_own() -> list[Path]:
    """Return the user's files that change the bar."""
    return [f for f in (BAR_LOCAL, *(OWN / name for name in BAR_FILES)) if f.is_file()]


def hold_bar() -> bool:
    """Have the bar go without the user's additions, and return whether there were any in use."""
    if not bar_own() or bar_held():
        return False
    write_atomic(BAR_HELD, "The bar ended twice with your additions to it. Change one of them, and it's tried again.\n")
    BAR_HELD.touch()
    return True


def bar_config(text: str) -> tuple[str, list[Fault]]:
    """Return Waybar's config with ~/.config/digitalis/bar.local.json in it, and what is wrong with that.

    Without that file the text is returned as it is.
    """
    if not BAR_LOCAL.exists() or bar_held():
        gone = BAR_LOCAL.is_symlink() and not BAR_LOCAL.exists()
        return text, [Fault(f"Your settings for the bar are left out: the link leads to {os.readlink(BAR_LOCAL)}, and nothing is there", BAR_LOCAL)] if gone else []
    try:
        mine = read_jsonc(BAR_LOCAL.read_text())
    except (OSError, ValueError) as e:
        why = getattr(e, "strerror", None) or getattr(e, "msg", "").removesuffix(" starting at") or e
        comma = "A comma may be missing at the end of the line before. " if "',' delimiter" in str(why) else ""
        return text, [Fault(f"All of your settings for the bar are left out until this is right: {why}. {comma}Then run digitalis bar restart",
                            BAR_LOCAL, getattr(e, "lineno", 0))]
    config = read_jsonc(text)
    lists = [k for k in ("modules-left", "modules-center", "modules-right") if isinstance(config.get(k), list)]
    holders = [(config, k) for k in lists]
    groups = [name for k in lists for name in config[k] if name.startswith("group/") and name in config]
    holders += [(config[name], "modules") for name in groups]
    built = {name for holder, k in holders for name in holder[k]}
    # An exec for custom/local would take the place of local.json. It's a reading beside it instead.
    keys = {name: name + "-exec" if name == LOCAL and isinstance(value, dict) and "exec" in value else name for name, value in mine.items()}
    new = [keys[name] for name, value in mine.items() if keys[name] not in built and OWN_NAME.fullmatch(name) and isinstance(value, dict) and "exec" in value]
    there = [*built, *new]
    faults, hidden, last = [], set(), LOCAL
    lines = BAR_LOCAL.read_text().splitlines()

    def wrong(why: str, word: str) -> None:
        """Add a fault at the first line that has this word."""
        faults.append(Fault(f"One of your settings for the bar is left out: {why}", BAR_LOCAL,
                            next((i for i, line in enumerate(lines, 1) if json.dumps(word) in line), 0)))

    def put(name: str, at: str, step: int) -> None:
        """Move a module beside another one, in whichever part of the bar that is."""
        for holder, k in holders:
            holder[k] = [n for n in holder[k] if n != name]
        holder, k = next((h for h in holders if at in h[0][h[1]]), (config, "modules-left"))
        i = holder[k].index(at) + step if at in holder[k] else len(holder[k])
        holder[k] = [*holder[k][:i], name, *holder[k][i:]]
    if "only" in mine:
        hidden, bad = not_kept(mine.pop("only"), there, {name: config[name]["modules"] for name in groups})
        hidden -= {*new}
        for why, word in bad:
            wrong(why, word)
    good = {}
    for key, value in mine.items():
        if why := module_wrong(keys[key], value, there):
            wrong(why, key)
        else:
            good[keys[key]] = value
    for name, value in good.items():
        if value is False:
            hidden.add(name)
            continue
        options = {k: v for k, v in value.items() if k not in ("after", "before")}
        module = config.get(name, {})
        config[name] = clock_module(module, options) if name == "clock" else own_reading(name, options, config[LOCAL]) if name in new else {**module, **options}
        if name in new:
            put(name, last, 1)
            last = name
    for name, value in good.items():                 # once all are there, so that one can stand beside another
        for side in ("after", "before"):
            if value and side in value:
                put(name, value[side], side == "after")
    for holder, k in holders:
        holder[k] = [n for n in holder[k] if n not in hidden]
    said = "// DIGITALIS generated, with what ~/.config/digitalis/bar.local.json changes. Edit that one.\n"
    return said + json.dumps(config, indent=2, ensure_ascii=False) + "\n", faults


# What REST and RIGHT_MOST in widgets/common/tabs.py count for the clock as it comes, in px.
CLOCK_PX = 110
# What is kept free for a module that only a config of the user's has.
MODULE_PX = 120


def clock_px(form: str, font: str) -> float:
    """Return the width of the clock in this format of Waybar's, on the widest of days."""
    import cairo                                     # late, with Pango: only for a clock of the user's own
    import gi
    from datetime import datetime, timedelta
    gi.require_version("Pango", "1.0")
    gi.require_version("PangoCairo", "1.0")
    from gi.repository import Pango, PangoCairo
    layout = PangoCairo.create_layout(cairo.Context(cairo.ImageSurface(cairo.FORMAT_ARGB32, 4, 4)))
    layout.set_font_description(Pango.FontDescription.from_string(font))
    widest = 0.0
    for day in range(0, 366, 5):                     # each month and each day of the week
        at = datetime(2026, 1, 1, 20, 48, 58) + timedelta(days=day)
        ok, attrs, text, _accel = Pango.parse_markup(re.sub(r"\{0?(?::L?([^{}]*))?\}", lambda m, at=at: at.strftime(m[1] or "%c"), form), -1, "\0")
        if ok:
            layout.set_text(text, -1)
            layout.set_attributes(attrs)
            widest = max(widest, layout.get_size()[0] / Pango.SCALE)
    return widest


def is_own(module: object) -> bool:
    return isinstance(module, dict) and str(module.get("format", "")).startswith(OWN_MARK)


def bar_own_px() -> float:
    """Return the px to keep for the readings in bar.local.json until the bar has shown them. 0 without any."""
    try:
        config = read_jsonc((CONF / "waybar" / "config.jsonc").read_text()) if BAR_LOCAL.exists() else {}
    except (OSError, ValueError):
        return 0.0
    return float(MODULE_PX * sum(is_own(config.get(n)) for k in ("modules-left", "modules-right") for n in config.get(k, ()) if n != LOCAL))


def bar_extra(font: str) -> float:
    """Return how many px wider the user's additions make the right side of the bar. 0 without any."""
    if not bar_own() or bar_held():
        return 0.0
    try:
        now = read_jsonc((CONF / "waybar" / "config.jsonc").read_text())
        was = read_jsonc((TEMPLATES / "waybar-config.jsonc").read_text())
        there = [n for k in ("modules-left", "modules-right") for n in was[k]]
        names = [n for k in ("modules-left", "modules-right") for n in now.get(k, ()) if n not in there and not is_own(now.get(n))]
        return clock_px(str(now["clock"]["format"]), font) - CLOCK_PX + MODULE_PX * len(names)
    except Exception as e:  # noqa: BLE001 - the bar asks for its real widths once room is short
        print(f"digitalis: The width of your clock couldn't be measured: {e}", file=sys.stderr)
        return 0.0
