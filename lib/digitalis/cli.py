"""The command line: which function answers a command, its help, and the exit status.

What each command takes and does is the table in commands.py. A key press starts this module afresh,
so it imports no more than it needs to find the handler.
"""
from __future__ import annotations

import errno
import gc
import importlib
import os
import sys

from .base import Fail, NoSuch, near, usage
from .gpu import app_gpu_env

# command -> "module:function", called with the arguments after the command. The names are text, so
# that a key press imports only the module it needs. docs/decisions/0003-python-from-the-checkout.md
COMMANDS = {
    "theme": "theme:cmd_theme", "fx": "effects:cmd_fx", "perf": "effects:cmd_perf", "wall": "wall:cmd_wall",
    "hud": "residents:cmd_hud", "kbd": "kbd:cmd_kbd", "menu": "menus:cmd_menu", "power": "menus:cmd_power",
    "clip": "menus:cmd_clip", "shot": "residents:cmd_shot", "waybar": "bar_modules:cmd_waybar", "bar": "bar:cmd_bar",
    "peek": "peek:cmd_peek", "osd": "residents:cmd_osd", "thaw": "residents:cmd_thaw", "auth": "residents:cmd_auth",
    "bootseq": "bootseq:cmd_bootseq", "status": "status:cmd_status", "session": "session:cmd_session",
    "render": "render:cmd_render", "apply": "looks:cmd_apply", "gpus": "gpu:cmd_gpus",
    "display": "display:cmd_display", "keys": "menus:cmd_keys", "win": "menus:cmd_win",
    "launcher": "menus:cmd_launcher", "emoji": "menus:cmd_emoji", "menus": "menus:cmd_menus", "llm": "menus:cmd_llm",
    "btop": "windows:cmd_btop", "media": "media:cmd_media", "agent": "windows:cmd_agent",
    "claude-usage": "claude:cmd_claude_usage", "gaps": "effects:cmd_gaps", "snap": "windows:cmd_snap",
    "equalize": "windows:cmd_equalize", "overview": "residents:cmd_overview",
    "brightness": "brightness:cmd_brightness", "idle": "idle:cmd_idle", "quick": "residents:cmd_quick",
    "zones": "residents:cmd_zones", "cursor": "looks:cmd_cursor", "lock": "lock:cmd_lock", "sleep": "lock:cmd_sleep",
    "lockart": "lock:cmd_lockart", "modal": "residents:cmd_modal", "close": "closing:cmd_close",
    "drift": "iridium:cmd_drift", "games": "games:cmd_games", "docs": "docs:cmd_docs", "doctor": "doctor:cmd_doctor",
    "update": "update:cmd_update",
}

# Other words for a command. They are only suggested, never run.
SAID = {"mode": "theme", "colour": "theme", "color": "theme", "wallpaper": "wall", "effect": "fx", "lighting": "kbd", "keyboard": "kbd",
        "screenshot": "shot", "record": "shot", "console": "hud", "clipboard": "clip", "shortcuts": "keys", "performance": "perf",
        "screen": "display", "suspend": "sleep", "help": "help", "manual": "docs", "man": "docs", "upgrade": "update", "pull": "update"}

# These take no arguments. Anything after them is refused, not ignored.
NO_ARGS = ("menu", "power", "clip", "llm", "emoji", "keys", "win", "bootseq", "status", "peek", "btop", "lock", "sleep", "drift")


ASKS_HELP = ("-h", "--help")
COLS_MIN = 20           # a narrower window gets the text for a file


def known(name: str) -> str:
    """Return the name of a command, or raise NoSuch with the one it is nearly."""
    if name not in COMMANDS:
        raise NoSuch(f"There's no command called {name!r}.{near(name, SAID | {c: c for c in COMMANDS})}\n"
                     "  digitalis help lists the common ones, digitalis help all the rest.")
    return name


def show_help(words: list[str]) -> None:
    """Print the examples, `all` commands or one of them, for the window or as records."""
    from . import commands                  # late: a key press never needs the table
    as_json = "--json" in words
    words = [w for w in words if w != "--json"]
    if len(words) > 1:
        usage("help")
    name = "" if words in ([], ["all"]) else words[0] if words == ["help"] else known(words[0])
    if as_json:
        import json
        print(json.dumps(commands.records(name), ensure_ascii=False, indent=1))
        return
    try:
        cols = os.get_terminal_size(sys.stdout.fileno()).columns
    except (OSError, ValueError):           # a file or a pipe
        cols = 0
    cols = cols if cols >= COLS_MIN else 0
    print(commands.help_of(name, cols) if name else commands.help_all(cols) if words else commands.help_common(cols))


def command(argv: list[str]) -> int:
    """Run one command line, or show its help. Return the exit status."""
    if not argv or argv[0] in ASKS_HELP or argv[0] == "help":
        show_help([] if not argv or argv[0] in ASKS_HELP or argv[1:2] and argv[1] in ASKS_HELP else argv[1:])
        return 0
    name, args = known(argv[0]), argv[1:]
    if args and args[0] in ASKS_HELP:
        show_help([name])
        return 0
    if args and name in NO_ARGS:            # `digitalis power off` must not open the menu
        usage(name)
    module, _, fn = COMMANDS[name].partition(":")
    run = getattr(importlib.import_module(f"digitalis.{module}"), fn)
    gc.freeze()                 # what is loaded stays, so the collector needn't look at it
    gc.enable()                 # bin/dg turned it off
    run(args)
    return 0


CANT_WRITE = (errno.ENOSPC, errno.EDQUOT, errno.EROFS, errno.EACCES, errno.EPERM)


def drop_output() -> None:
    """Discard output that can't be written, because the reader has ended or the disk is full.

    Otherwise Python tries again as it exits, with a message and an exit status of its own.
    """
    try:
        if sys.stdout:
            sys.stdout.flush()
    except OSError:
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())


def main(argv: list[str]) -> int:
    # Started by a widget: put back the value of the session that widget_env has set aside.
    if "DIGITALIS_GDK_DISABLE" in os.environ:
        os.environ["GDK_DISABLE"] = os.environ.pop("DIGITALIS_GDK_DISABLE")
    if "DIGITALIS_SESSION" in os.environ and "__NV_PRIME_RENDER_OFFLOAD" not in os.environ:
        # Started before cmd_session gave these to Hyprland, as the bar is.
        os.environ.update(app_gpu_env())
    try:
        rc = command(argv)
        if sys.stdout:
            sys.stdout.flush()              # here, or a closed pipe shows only as Python exits
        return rc
    except Fail as e:
        print(f"digitalis: {e}", file=sys.stderr)
        drop_output()
        return e.status
    except BrokenPipeError:                 # the reader has ended, as after `| head`
        drop_output()
        return 0
    except KeyboardInterrupt:
        return 130
    except OSError as e:                    # a full disk, or a folder that belongs to root
        if e.errno not in CANT_WRITE:
            raise
        where = str(e.filename or "")       # write_atomic writes to a .dgtmp file beside it
        where = os.path.dirname(where) if where.endswith(".dgtmp") else where
        print(f"digitalis: Couldn't save or open a file. {e.strerror}." + (f"\n  {where}" if where else ""), file=sys.stderr)
        drop_output()
        return 1
