"""The manifest of templates, the user's own ones included, and how each running app learns of a change.

The user's are in ~/.config/digitalis/templates: a manifest.toml in the format of
templates/manifest.toml, and the templates it names. A file there with the name of a built-in
template is used in its place.

Nothing here raises for a mistake of the user's. It becomes a Fault, and that entry or file is left
out, so the rest of the desktop changes its colours all the same.

Guide: docs/guides/theme-an-app.md
"""
from __future__ import annotations

import fnmatch
import json
import os
import re
import signal
import sys
import threading
from pathlib import Path
from typing import NamedTuple

from .base import CURRENT, HOME, REPO, RUN, STATE_DIR, TEMPLATES, Fail, near, write_atomic
from .palette import read_toml
from .proc import WIDGET_ONLY, WITHIN

OWN = STATE_DIR / "templates"
OWN_MANIFEST = OWN / "manifest.toml"
KEYS = ("src", "out", "about", "with", "app", "reload")
# What a program may be sent. signal_pids holds each back from one that isn't ready for it.
SIGNALS = ("SIGUSR1", "SIGUSR2", "SIGHUP")
WATCHES = "watches"
COMMAND_S = 5.0                      # how long a command of the user's may take
COMM = 15                            # the kernel keeps this much of a program's name
# In a file's first 400 characters. backup_once and the uninstaller know Digitalis's files by it.
MARK = "DIGITALIS"


class Fault(NamedTuple):
    """A mistake in a file of the user's, and where it is."""
    what: str
    path: Path
    line: int = 0


class Entry(NamedTuple):
    """One [[t]] of a manifest."""
    srcs: tuple[str, ...]
    out: str
    tokens: dict
    app: str = ""                    # the process that reads the file
    # WATCHES, a signal, a command as a tuple, or "" if it reads the file only as it starts
    reload: str | tuple = ""
    own: bool = False


def expand(p: str) -> Path:
    return Path(p.replace("@current", str(CURRENT)).replace("~", str(HOME), 1))


def entry(item: dict, own: bool = False) -> Entry:
    srcs, how = item["src"], item.get("reload", "")
    return Entry((srcs,) if isinstance(srcs, str) else tuple(srcs), item["out"], item.get("with", {}), item.get("app", "")[:COMM],
                 how if isinstance(how, str) else tuple(how), own)


def wrong(item: object, desktops: list[str]) -> str:
    """Return what is wrong with an entry of the user's manifest, or "".

    desktops: the files that Digitalis itself writes, as patterns of [[file]].
    """
    if not isinstance(item, dict):
        return "an entry starts with [[t]], in two pairs of brackets"
    for key in item:
        if key not in KEYS:
            return f"there's no key {key!r}.{near(key, KEYS) or f' An entry takes {', '.join(KEYS)}'}"
    srcs, out, app, how = (item.get(k, "") for k in ("src", "out", "app", "reload"))
    if "\0" in "".join(s for v in (srcs, out, how) for s in (v if isinstance(v, list) else [v]) if isinstance(s, str)):
        return "a name can't have the character \\u0000 in it"
    srcs = [srcs] if isinstance(srcs, str) else srcs
    if not isinstance(srcs, list) or not srcs or not all(isinstance(s, str) and s for s in srcs):
        return "src has to name a template, or a list of them"
    for src in srcs:
        if src.startswith(("/", "~")) or ".." in Path(src).parts:
            return f"src {src!r} has to be in the folder templates"
        if not source(src).is_file():
            return f"there's no template {src!r} in {OWN}"
    if not isinstance(out, str) or not out.startswith(("~/", "@current/")) or ".." in Path(out).parts or out.endswith("/"):
        return "out has to be a file in your home folder, and start with ~/ or @current/"
    path = expand(out)
    if path.is_relative_to(REPO) or path.is_relative_to(STATE_DIR) and not path.is_relative_to(CURRENT) or any(fnmatch.fnmatch(out, p) for p in desktops):
        return f"{out} is one of Digitalis's own files. Take another name for out"
    if not isinstance(item.get("with", {}), dict):
        return "with has to be a table, as in with = { name = \"value\" }"
    if not isinstance(app, str) or "/" in app:
        return "app has to be the name of the process, as ps -e shows it"
    if isinstance(how, list):
        return "" if how and all(isinstance(a, str) for a in how) and how[0] else "a command in reload is a list of strings, the program first"
    if how and how != WATCHES and how not in SIGNALS:
        return f"reload can be \"{WATCHES}\", {', '.join(SIGNALS)}, or a command as a list, as in [\"makoctl\", \"reload\"]"
    if how in SIGNALS and not app:
        return f"reload = \"{how}\" needs app, the process that gets it"
    return ""


def source(name: str) -> Path:
    """Return the file of a template: the user's of that name, or else the built-in one."""
    mine = OWN / name
    return mine if mine.is_file() else TEMPLATES / name


def line_of(text: str, n: int) -> int:
    """Return the line on which entry n of a manifest begins, or 0."""
    starts = [i for i, line in enumerate(text.splitlines(), 1) if re.match(r"\s*\[\[\s*t\s*\]\]", line)]
    return starts[n] if n < len(starts) else 0


def own_entries(desktops: list[str]) -> tuple[list[Entry], list[Fault]]:
    """Return the entries of the user's manifest that are right, and what is wrong with the others."""
    if not OWN_MANIFEST.exists():
        return [], []
    try:
        text, items = OWN_MANIFEST.read_text(), read_toml(OWN_MANIFEST).get("t", [])
    except OSError as e:
        return [], [Fault(f"Your templates are left out: {e.strerror or e}.", OWN_MANIFEST)]
    except ValueError as e:                          # its message ends with the place
        at = re.search(r"line (\d+)", str(e))
        return [], [Fault(f"Your templates are left out, because their manifest can't be read: {e}.", OWN_MANIFEST, int(at[1]) if at else 0)]
    good, faults = [], []
    for n, item in enumerate(items if isinstance(items, list) else [None]):
        if why := wrong(item, desktops):
            faults.append(Fault(f"One of your templates is left out: {why}{'' if why.endswith('?') else '.'}", OWN_MANIFEST, line_of(text, n)))
        else:
            good.append(entry(item, own=True))
    return good, faults


def entries() -> tuple[list[Entry], list[Fault]]:
    """Return every entry, and the faults of the user's. The user's replaces a built-in one with the same `out`.

    Raise Fail if the built-in manifest can't be read.
    """
    try:
        manifest = read_toml(TEMPLATES / "manifest.toml")
        built = [entry(item) for item in manifest["t"]]
    except (OSError, ValueError, KeyError) as e:
        raise Fail(f"Couldn't read templates/manifest.toml, so the colours stay as they are.\n  {e}") from None
    mine, faults = own_entries([f["path"] for f in manifest.get("file", ()) if f["path"].startswith("@current")])
    taken = {expand(e.out) for e in mine}
    return [e for e in built if expand(e.out) not in taken] + mine, faults


def replaced() -> list[str]:
    """Return what of the user's stands in for something built in: names of templates, and outputs."""
    built = [entry(item) for item in read_toml(TEMPLATES / "manifest.toml")["t"]]
    outs = {e.out for e in entries()[0] if e.own}
    return sorted({s for e in built for s in e.srcs if (OWN / s).is_file()} | {e.out for e in built if e.out in outs})


def own_sources() -> list[Path]:
    """Return the user's templates, with their manifest."""
    return [f for f in OWN.rglob("*") if f.is_file()] if OWN.is_dir() else []


# ───────────────────────────────────────────────────────────── telling the apps
def watched(e: Entry) -> bool:
    """Return whether a running program reads this file again by itself, as soon as it changes."""
    return e.reload == WATCHES


def apps_of(found: list[Entry]) -> tuple[str, ...]:
    """Return the processes that the entries name."""
    return tuple(dict.fromkeys(e.app for e in found if e.app))


def signals_of(found: list[Entry]) -> list[tuple[str, signal.Signals]]:
    """Return each process with the signal that it gets, once."""
    return list(dict.fromkeys((e.app, signal.Signals[e.reload]) for e in found if isinstance(e.reload, str) and e.reload in SIGNALS))


def commands_of(found: list[Entry], pids: dict[str, list[int]]) -> list[tuple[str, ...]]:
    """Return the user's commands to run, each once. One whose app isn't running isn't needed.

    None at all if one of them has started this process.
    """
    if WITHIN in os.environ:
        return []
    return list(dict.fromkeys(e.reload for e in found if e.own and isinstance(e.reload, tuple) and (not e.app or pids.get(e.app))))


# command: why it failed the last time, for `digitalis doctor`
FAILED = RUN / "own-commands.json"
_failed = threading.Lock()
_said: set[Fault] = set()


def say_faults(faults: list[Fault]) -> None:
    """Print each fault once. IRIDIUM's process meets the same ones every few seconds."""
    for f in faults:
        if f not in _said:
            _said.add(f)
            print(f"digitalis: {f.what}\n  {f.path}" + (f", line {f.line}" if f.line else ""), file=sys.stderr, flush=True)


def failures() -> dict[str, str]:
    """Return the user's commands that failed the last time they ran, with the reason."""
    try:
        said = json.loads(FAILED.read_text())
    except (OSError, ValueError):
        return {}
    return said if isinstance(said, dict) else {}


def run_command(cmd: tuple[str, ...]) -> str:
    """Run a command of the user's and return why it failed, or "". No shell sees it.

    After COMMAND_S, it is killed with all that it has started.
    """
    # Late, as in run_commands: only for a user who has a command.
    import subprocess
    import tempfile
    argv = [str(HOME) + a[1:] if a == "~" or a.startswith("~/") else a.replace("@current", str(CURRENT)) for a in cmd]
    # Its errors go to a file: with a pipe, something it leaves running would keep this waiting.
    with tempfile.TemporaryFile() as err:
        try:
            p = subprocess.Popen(argv, cwd=HOME, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=err, start_new_session=True,
                                 env={k: v for k, v in os.environ.items() if k not in WIDGET_ONLY} | {WITHIN: "1"})
        except (OSError, ValueError) as e:
            return f"it couldn't be started: {getattr(e, 'strerror', None) or e}"
        try:
            rc = p.wait(COMMAND_S)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(p.pid, signal.SIGKILL)
            except OSError:
                pass
            p.wait()
            return f"it took longer than {COMMAND_S:g} seconds and was stopped"
        if not rc:
            return ""
        err.seek(max(0, err.seek(0, 2) - 2000))
        said = err.read().decode(errors="replace").strip().splitlines()
    return said[-1][:200] if said else f"it ended with status {rc}"


def run_commands(cmds: list[tuple[str, ...]]) -> list[threading.Thread]:
    """Run the user's commands side by side, and return their threads.

    Nothing has to wait for them: Python does before it ends.
    """
    import shlex

    def one(cmd: tuple[str, ...]) -> None:
        why, name = run_command(cmd), shlex.join(cmd)
        if why:
            print(f"digitalis: Your command {name} failed: {why}.\n  {OWN_MANIFEST}", file=sys.stderr, flush=True)
        with _failed:
            was = failures()
            now = {k: v for k, v in was.items() if k != name} | ({name: why} if why else {})
            if now != was:
                try:
                    write_atomic(FAILED, json.dumps(now, indent=1))
                except OSError:
                    pass
    threads = [threading.Thread(target=one, args=(cmd,)) for cmd in cmds]
    for t in threads:
        t.start()
    return threads
