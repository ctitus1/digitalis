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

from .base import HOME, RUN, SELF, Fail, NoSuch, near, usage
from .gpu import app_gpu_env
from .proc import elsewhere, lock_age, notify, outside, spawn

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
    "night": "night:cmd_night",
    "text": "comfort:cmd_text", "pointer": "comfort:cmd_pointer", "motion": "comfort:cmd_motion",
    "update": "update:cmd_update", "notifications": "notes:cmd_notifications", "dnd": "notes:cmd_dnd",
    "version": "status:cmd_version", "autostart": "autostart:cmd_autostart",
}

# Other words for a command. They are only suggested, never run.
SAID = {"mode": "theme", "colour": "theme", "color": "theme", "wallpaper": "wall", "effect": "fx", "lighting": "kbd", "keyboard": "kbd",
        "screenshot": "shot", "record": "shot", "console": "hud", "clipboard": "clip", "shortcuts": "keys", "performance": "perf",
        "screen": "display", "font": "text", "fontsize": "text", "mouse": "pointer", "animations": "motion", "nightlight": "night",
        "bluelight": "night", "redshift": "night", "sunset": "night",
        "suspend": "sleep", "help": "help", "manual": "docs", "man": "docs", "upgrade": "update", "pull": "update",
        "notification": "notifications", "notify": "notifications", "quiet": "dnd", "about": "version",
        "startup": "autostart", "login": "autostart"}

# These take no arguments. Anything after them is refused, not ignored.
NO_ARGS = ("menu", "power", "llm", "emoji", "keys", "win", "bootseq", "status", "peek", "btop", "lock", "sleep", "drift", "version")


ASKS_HELP = ("-h", "--help")
ASKS_VERSION = ("-V", "--version")
# Nobody waits for these: the bar, the watch or a login runs them, so a failure is no card.
UNASKED = ("waybar", "bar", "drift", "idle", "lockart", "session", "render")
SAY_IT = ("lock", "sleep")                      # these show a card of their own if they fail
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
    try:
        cols = os.get_terminal_size(sys.stdout.fileno()).columns
    except (OSError, ValueError):           # a file or a pipe
        cols = 0
    cols = cols if cols >= COLS_MIN else 0
    if words and words != ["all"] and (len(words) > 1 or words[0] not in (*COMMANDS, "help")) and not as_json and not words[0].startswith("-"):
        if len(words) > 1 and words[0] in COMMANDS and commands.forms(" ".join(words)):
            print(commands.usage_text(" ".join(words)))         # as in `help wall playlist`
            return
        # a typing mistake first: `wal` is wall, and not all that has "wal" in its text
        close = len(words) == 1 and (words[0] in SAID or near(words[0], COMMANDS))
        if not close and (found := commands.about(words, cols)):
            print(found)
            return
        if len(words) > 1 and min(map(len, words)) > 2:
            raise NoSuch(f"No command is about {' '.join(words)!r}.\n  digitalis help all lists them, and Super+Shift+T finds settings.")
    if len(words) > 1:
        usage("help")
    name = "" if words in ([], ["all"]) else words[0] if words == ["help"] else known(words[0])
    if as_json:
        import json
        print(json.dumps(commands.records(name), ensure_ascii=False, indent=1))
        return
    print(commands.help_of(name, cols) if name else commands.help_all(cols) if words else commands.help_common(cols))


def command(argv: list[str]) -> int:
    """Run one command line, or show its help. Return the exit status."""
    if not argv or argv[0] in ASKS_HELP or argv[0] == "help":
        show_help([] if not argv or argv[0] in ASKS_HELP or argv[1:2] and argv[1] in ASKS_HELP else argv[1:])
        return 0
    name, args = known("version" if argv[0] in ASKS_VERSION else argv[0]), argv[1:]
    if args and args[0] in ASKS_HELP:
        show_help([name])
        return 0
    if args and name in NO_ARGS:            # `digitalis power off` must not open the menu
        usage(name)
    if os.environ.pop("DIGITALIS_RELAYED", None) is None and outside():
        from .relay import relayed          # late: a key press comes from the desktop
        if (status := relayed([name, *args])) is not None:
            return status
    module, _, fn = COMMANDS[name].partition(":")
    run = getattr(importlib.import_module(f"digitalis.{module}"), fn)
    gc.freeze()                 # what is loaded stays, so the collector needn't look at it
    gc.enable()                 # bin/dg turned it off
    run(args)
    return 0


def unseen(argv: list[str]) -> bool:
    """Return whether nobody sees what this prints: a key, a menu row or a click on the bar started it."""
    if not argv or argv[0] in (*UNASKED, *SAY_IT) or argv[:2] in (["brightness", "dim"], ["brightness", "restore"]) or outside():
        return False
    try:
        where = os.readlink("/proc/self/fd/2")
    except OSError:
        return False
    return where == os.devnull or where.endswith("/digitalis/waybar.log")


def show(argv: list[str], text: str) -> None:
    """Show why a command failed as a notification, if its words would reach nobody."""
    if not unseen(argv):
        return
    import re
    first, _, rest = text.replace(f"{HOME}/", "~/").partition("\n")
    title, more = re.match(r"(.+?)(?:[.:]\s+(.*)|[.:]?$)", first + " ").groups()
    notify(title.strip(), "\n".join(filter(None, [(more or "").strip(), *(line.strip() for line in rest.splitlines())])), tag="digitalis-failed")


def watch_again(argv: list[str]) -> None:
    """Start the session's watch if it has ended, as after `killall python3`. It then starts the rest.

    The bar's supervisor does that too, but both can be gone.
    """
    if not argv or argv[0] in UNASKED or outside():
        return
    # Nobody has the lock, but somebody had it: the watch has run. Not while the session ends.
    if (RUN / "idle.lock").exists() and lock_age("idle") is None and lock_age("session-end") is None and not elsewhere():
        spawn(sys.executable, SELF, "idle", "watch", log=RUN / "idle.log")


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
        watch_again(argv)
        return rc
    except Fail as e:
        print(f"digitalis: {e}", file=sys.stderr)
        show(argv, str(e))
        drop_output()
        return e.status
    except BrokenPipeError:                 # the reader has ended, as after `| head`
        drop_output()
        return 0
    except KeyboardInterrupt:
        return 130
    except SystemExit as e:
        if e.code == 2:                     # usage()
            show(argv, f"digitalis {' '.join(argv)} makes no sense.\ndigitalis help {argv[0]} has its forms.")
        raise
    except OSError as e:                    # a full disk, or a folder that belongs to root
        if e.errno not in CANT_WRITE:
            raise
        where = str(e.filename or "")       # write_atomic writes to a .dgtmp file beside it
        where = os.path.dirname(where) if where.endswith(".dgtmp") else where
        why = f"Couldn't save or open a file. {e.strerror}." + (f"\n  {where}" if where else "")
        print(f"digitalis: {why}", file=sys.stderr)
        show(argv, why)
        drop_output()
        return 1
    except Exception as e:
        show(argv, f"digitalis {' '.join(argv)} failed.\n{type(e).__name__}: {e}")
        raise
