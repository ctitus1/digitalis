"""The settings, in state.json and themes.json: checked when read, with one writer at a time."""
from __future__ import annotations

import contextlib
import fcntl
import itertools
import json
import os
import re
import sys
import time
from pathlib import Path

from .base import CONF, RUN, STATE_DIR, Fail, write_atomic
from .proc import gone

from common.labels import BUILTIN_MODES, FX_ANIMATED, FX_NAMES, FX_ORDER, MODE_ALIASES  # noqa: F401 (others take them from here; base puts widgets/ on sys.path)
from common.settings import DEFAULT_STATE, IDLE_DEFAULT, IDLE_LOCK, IDLE_SLEEP, IDLE_STEPS, clean, own_colour  # noqa: F401 (the same)

STATE_FILE = STATE_DIR / "state.json"
THEMES_FILE = STATE_DIR / "themes.json"     # the custom hue, IRIDIUM's hue and the saved modes

# IRIDIUM, the mode whose hue moves by itself. `digitalis drift` (iridium.py) moves it, and
# themes.json keeps the hue. Its colours are built from that hue, like a custom mode's.
DRIFT_MODE = "rainbow"
THEME_WORDS = {"custom", "toggle", "reload", "hue", "save", "remove", "list", "next", "prev", "preview", "live"}   # not mode names
KBD_EFFECTS = ("flow", "solid", "breathe", "rainbow", "heat", "wave", "music", "keys")   # backgrounds first, then what is drawn over them
KBD_ALIASES = {"theme": "solid", "pulse": "breathe", "audio": "music", "default": "flow", "stock": "flow", "cpu": "heat"}


def kbd_layers(spec: str) -> list[str]:
    """Return the layers of 'flow+music' in drawing order, as kbd.py reads them. "off" has none."""
    names = {KBD_ALIASES.get(n, n) for n in str(spec).replace(",", "+").lower().split("+") if n}
    return [n for n in KBD_EFFECTS if n in names]


# ───────────────────────────────────────────────────────────── state / palette
READ_AGAIN_S = 1.0           # s to retry a file that can't be read, before Unread


class Unread(Fail):
    """A settings file exists but can't be read, for example because of a disk error."""


def read_json(path: Path, sure: bool = False) -> object:
    """Return what a settings file holds, or None if it doesn't exist or isn't JSON.

    sure: Set this if the answer decides something that lasts, such as a file, the mode or the idle
    lock. A file that exists but can't be read is then retried for READ_AGAIN_S (this blocks), and
    after that raises Unread. Otherwise it counts as None, and the caller shows the defaults.
    """
    end = time.monotonic() + READ_AGAIN_S
    while True:
        try:
            return json.loads(path.read_text())
        except (FileNotFoundError, ValueError):
            return None
        except OSError as e:
            if not sure:
                return None
            if time.monotonic() >= end:
                raise Unread(f"Couldn't read {path.name}. Nothing changed.\n  {path}: {e.strerror or e}") from e
        time.sleep(0.05)


def load_state(sure: bool = False) -> dict:
    """Return the settings, checked by common/settings.py, so that a damaged file stops nothing.

    An unknown mode becomes the default. sure: as for read_json.
    """
    st = clean(read_json(STATE_FILE, sure))
    if st["mode"] not in (*BUILTIN_MODES, "custom"):
        # If themes.json can't be read, keep the name of a saved mode. Raising here would block
        # every other setting too.
        with contextlib.suppress(Unread):
            if st["mode"] not in load_themes(sure)["saved"]:
                st["mode"] = DEFAULT_STATE["mode"]
    return st


def broken(path: Path) -> ValueError | None:
    """Return why a settings file holds no settings, as words that follow its name.

    Return None if it does, doesn't exist or can't be read.
    """
    try:
        held = json.loads(path.read_text())
    except OSError:
        return None
    except ValueError as e:
        return ValueError(f"isn't valid JSON ({e})")
    return None if isinstance(held, dict) else ValueError("holds no settings (they stand between { and })")


def keep_broken(path: Path) -> None:
    """Copy a settings file that holds no settings to NAME.broken. Call this before every write.

    Such a file was read as the defaults, so the write would lose what is in it. Raise Fail if the
    copy can't be made, and don't write then.
    """
    if e := broken(path):
        kept = path.with_name(path.name + ".broken")
        import shutil
        try:
            shutil.copy2(path, kept)
        except OSError as why:
            raise Fail(f"{path.name} {e}, and a copy of it couldn't be kept. Nothing changed.\n"
                       f"  {path}\n  {kept}: {why.strerror or why}") from why
        print(f"digitalis: {path.name} {e}, so its settings are back to the defaults.\n  What was in it is kept as {kept}",
              file=sys.stderr, flush=True)


def own_file(path: Path) -> Path:
    """Return what to replace for a new version of a settings file: the file that a link of the user's leads to.

    A dotfiles manager keeps them in its own folder. A link that leads round in a circle is replaced.
    """
    if not path.is_symlink():
        return path
    try:
        return path.resolve(strict=True)
    except FileNotFoundError:
        return path.resolve()
    except (OSError, RuntimeError):
        return path


def save_state(st: dict) -> None:
    keep_broken(STATE_FILE)
    write_atomic(own_file(STATE_FILE), json.dumps(st, indent=2))


@contextlib.contextmanager
def state_change():
    """Read the settings, change them and save them in one step.

    Write `with state_change() as st:` and change `st`. A command that reads, works and then writes
    would undo what another one has set meanwhile. Keep slow work outside. An exception inside the
    block means that nothing is saved. Take it inside theme_lock, never the other way round:
    docs/develop/messages.md#change-a-setting
    """
    RUN.mkdir(parents=True, exist_ok=True)
    with open(RUN / "state.lock", "w") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        st = load_state(sure=True)
        yield st
        save_state(st)


@contextlib.contextmanager
def fragment_lock():
    """Let one process at a time write the files in current/ that follow state.json.

    These are gaps.conf, perf.conf, fx.conf, display.conf, gpu.conf and ghostty-smear. Inside the
    block, read the state, write the file and tell Hyprland, in this order. With a state from before
    the lock, a mode switch could write the old value over the one that a key has just set. Leave
    state_change() first. Lock order: docs/develop/messages.md#change-a-setting
    """
    RUN.mkdir(parents=True, exist_ok=True)
    with open(RUN / "fragments.lock", "w") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield


# Up to 16 characters, though a new name has at most 14: older names are longer.
THEME_NAME = re.compile(r"[a-z0-9]([a-z0-9-]{0,14}[a-z0-9])?$")


def name_free(name) -> bool:
    """Return whether a saved mode may have this name.

    Not allowed: the name or alias of a built-in mode, a word of `theme`, and the names of the GTK
    themes that the custom hue and IRIDIUM use (Digitalis-custom-b, Digitalis-rainbow-90).
    """
    return (isinstance(name, str) and bool(THEME_NAME.match(name)) and name not in BUILTIN_MODES
            and name not in MODE_ALIASES and name not in THEME_WORDS
            and not name.startswith(("custom-", "rainbow-")))


def load_themes(sure: bool = False) -> dict:
    """Return themes.json, checked: the custom hue, IRIDIUM's hue and the saved modes.

    The custom colour is what own_colour finds at the top, and each saved mode what it finds in its
    entry. A bad hue becomes the default. A saved entry without a hue, or with a name that name_free
    refuses, is skipped. sure: as for read_json.
    """
    th = read_json(THEMES_FILE, sure)
    th = th if isinstance(th, dict) else {}
    saved = th.get("saved")
    return {**(own_colour(th) or {"hue": 200}),
            "rainbow": own_colour({"hue": th.get("rainbow")}).get("hue", 25),       # IRIDIUM starts at red
            "saved": {k: c for k, v in (saved.items() if isinstance(saved, dict) else ()) if name_free(k) and (c := own_colour(v))}}


def settle_names() -> None:
    """Rename each saved mode whose name now belongs to Digitalis, red to red-2 for example, and say so.

    An update can bring a built-in mode of that name. The present mode goes with it. Call this under
    theme_lock, which does it before anybody can pick the built-in one.
    """
    raw = read_json(THEMES_FILE)
    saved = raw.get("saved") if isinstance(raw, dict) else None
    lost = [n for n, v in saved.items() if n in (*BUILTIN_MODES, *MODE_ALIASES, *THEME_WORDS) and own_colour(v)] if isinstance(saved, dict) else []
    if not lost:
        return
    new = {}
    for name in lost:
        base = name[:12].strip("-")
        base += "-" if name_free(f"{base}-2") else ""        # rainbow- begins the name of a GTK theme
        new[name] = next(n for i in itertools.count(2) if name_free(n := f"{base}{i}") and n not in saved and n not in new.values())
    try:
        with state_change() as st:
            now = read_json(STATE_FILE)
            save_themes({**raw, "saved": {new.get(n, n): v for n, v in saved.items()}})
            if isinstance(now, dict) and now.get("mode") in lost:
                st["mode"] = new[now["mode"]]
    except (OSError, Fail):                                  # the next lock tries again
        return
    for old, name in new.items():
        print(f"Your saved mode {old} is called {name} now, because Digitalis has a {old} of its own.", file=sys.stderr, flush=True)


def set_custom(th: dict, colour: dict) -> None:
    """Make a colour the custom one. It keeps no background of the one before."""
    for k in ("ground", "strength"):
        th.pop(k, None)
    th.update(colour)


def save_themes(th: dict) -> None:
    keep_broken(THEMES_FILE)
    write_atomic(own_file(THEMES_FILE), json.dumps(th, indent=2))


@contextlib.contextmanager
def theme_lock(wait: bool = True):
    """Allow one change of theme at a time. Two at once would leave the desktop half in each mode.

    Yield True with the lock held, or False at once if `wait` is False and another process has it.
    The kernel releases the lock when the process ends.
    """
    RUN.mkdir(parents=True, exist_ok=True)
    with open(RUN / "theme.lock", "w") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | (0 if wait else fcntl.LOCK_NB))
        except OSError:
            yield False
            return
        settle_names()
        yield True


@contextlib.contextmanager
def theme_queue():
    """Yield the mode picks that wait for theme_lock, as a list to change in place.

    It is saved at the end. An entry is [word, pid, when], with `when` from time.monotonic(), which
    processes can compare. Picks of a process that has ended are dropped. Hold this only for the
    read and the write.
    """
    RUN.mkdir(parents=True, exist_ok=True)
    with open(RUN / "theme.queue.lock", "w") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        try:
            q = json.loads((RUN / "theme.queue").read_text())
        except (OSError, ValueError):
            q = []
        q = [[w[0], w[1], w[2] if len(w) > 2 and isinstance(w[2], (int, float)) else 0.0]
             for w in (q if isinstance(q, list) else [])
             if isinstance(w, list) and len(w) in (2, 3) and isinstance(w[0], str) and isinstance(w[1], int)
             and (w[1] == os.getpid() or not gone(w[1]))]
        yield q
        write_atomic(RUN / "theme.queue", json.dumps(q))


def all_modes() -> list[str]:
    return [*BUILTIN_MODES, *load_themes()["saved"], "custom"]


def next_mode(mode: str, saved: dict, step: int = 1) -> str:
    """Return the mode after this one in the order of Super+T.

    The built-in modes come first, then the saved ones. step: -1 for the one before. From "custom",
    which isn't in the cycle, that is the last mode, and 1 is the first.
    """
    modes = [*BUILTIN_MODES, *saved]
    if mode not in modes:
        return modes[0 if step > 0 else -1]
    return modes[(modes.index(mode) + step) % len(modes)]


IDLE_CONF = CONF / "hypr" / "hypridle.conf"


def idle_settings(sure: bool = False) -> dict:
    """Return the idle times.

    sure: as for read_json, and a file that isn't JSON raises Unread too. Its defaults would keep a
    plugged-in laptop unlocked.
    """
    st = load_state(sure)
    if sure and (e := broken(STATE_FILE)):
        raise Unread(f"{STATE_FILE.name} {e}, so the lock and sleep times stay as they are.\n  {STATE_FILE}")
    return {**IDLE_DEFAULT, **(st.get("idle") or {})}
