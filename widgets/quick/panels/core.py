"""What the panels share: paths, settings files, and programs and reads off the UI thread."""
from __future__ import annotations

import json
import os
import re
import subprocess
import threading
from pathlib import Path

import gi
from gi.repository import GLib

from common import env as _env
from common.hypr import request as hypr  # noqa: F401 (for the panels)
from common.settings import clean

# GLib 2.80 moved its Unix helpers to GLibUnix. The old names print a warning.
try:
    gi.require_version("GLibUnix", "2.0")
    from gi.repository import GLibUnix  # noqa: E402
    unix_signal_add = GLibUnix.signal_add
except (ValueError, ImportError):
    unix_signal_add = GLib.unix_signal_add

HOME = Path.home()
CONF = Path(os.environ.get("XDG_CONFIG_HOME", HOME / ".config"))
CURRENT = CONF / "digitalis" / "current"
STATE = CONF / "digitalis" / "state.json"
REPO = Path(os.environ.get("DIGITALIS_REPO", Path(__file__).resolve().parents[3]))
DG = str(REPO / "bin" / "dg")             # bin/digitalis, from its bytecode cache
RUN = _env.runtime_dir()
SOCK = RUN / "quick.sock"
CLAUDE_CACHE = RUN / "claude-usage.json"       # Claude's plan limits. See common/claudeuse.py


# nmcli in English, because Network.explain reads its messages. C.UTF-8 and not C, because an SSID
# or a password can be UTF-8. Every program here starts with child_env (common/env.py). Without it,
# a terminal would pass on this widget's graphics variables, such as the Intel-only Vulkan driver.
NMCLI = {"LC_ALL": "C.UTF-8"}


def out(*cmd: str, timeout: float = 8, stdin: str | None = None, env: dict | None = None) -> str:
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, input=stdin,
                              env=_env.child_env(env)).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def run(*cmd: str, timeout: float = 40, stdin: str | None = None, env: dict | None = None) -> tuple[bool, str]:
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, input=stdin,
                           env=_env.child_env(env))
        return r.returncode == 0, (r.stderr or r.stdout).strip()
    except (OSError, subprocess.SubprocessError) as e:
        return False, str(e)


def launch(*cmd: str) -> bool:
    """Start a program and return whether it started. A thread waits for its exit.

    Without the thread, it would stay a zombie, because nothing else here waits for it.
    """
    try:
        p = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             start_new_session=True, env=_env.child_env())
    except OSError:
        return False
    threading.Thread(target=p.wait, daemon=True).start()
    return True


def bg(fn, done=None) -> None:
    """Run fn on a thread. Pass its result, or its exception, to `done` on the UI thread."""
    def work():
        try:
            res = fn()
        except Exception as e:  # noqa: BLE001 - shown in the panel, never fatal
            res = e
        if done:
            GLib.idle_add(lambda: (done(res), False)[1])
    threading.Thread(target=work, daemon=True).start()


class Latest:
    """Applies the newest value on a thread and drops the ones in between.

    A slider's drag sends dozens of changes, which would queue up behind the pointer. `failed` gets
    each result on the UI thread: the exception, or None if the value was applied.
    """

    def __init__(self, apply, failed=None):
        self.apply, self.val, self.busy, self.failed = apply, None, False, failed
        self.lock = threading.Lock()

    def __call__(self, v) -> None:
        with self.lock:
            self.val = v
            if self.busy:
                return
            self.busy = True
        threading.Thread(target=self._drain, daemon=True).start()

    def _drain(self) -> None:
        while True:
            with self.lock:
                v, self.val = self.val, None
                if v is None:
                    self.busy = False
                    return
            err = None
            try:
                self.apply(v)
            except Exception as e:  # noqa: BLE001 - said under the control when someone listens
                err = e
            if self.failed:
                GLib.idle_add(lambda e=err: (self.failed(e), False)[1])


class Reader:
    """Reads on a thread, one read at a time, and shows only results that are still valid.

    A call during a read asks for one more read after it. stale() marks the running read as out of
    date, because a command has just changed what it reads. Its result is dropped and read again.
    """

    def __init__(self, read, show):
        self.read, self.show = read, show
        self.busy, self.again, self.gen = False, None, 0

    def __call__(self, *args) -> None:
        if self.busy:
            # One more, not one for each call. An argument is a flag, such as "scan", and stays set.
            self.again = args if self.again is None else tuple(a or b for a, b in zip(args, self.again, strict=False))
            return
        self.busy = True
        gen = self.gen
        bg(lambda: self.read(*args), lambda res: self._done(gen, args, res))

    def stale(self) -> None:
        self.gen += 1

    def _done(self, gen: int, args: tuple, res) -> None:
        self.busy = False
        again, self.again = self.again, None
        if gen == self.gen:
            self.show(res)
        elif again is None:
            again = args
        if again is not None:
            self(*again)


ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]|[\x00-\x08\x0b-\x1f]")


def last_line(text: str, limit: int = 96) -> str:
    """Return what a failed command said, in one line of at most `limit` characters.

    That is the last line that isn't indented, because `digitalis` indents the details under its
    message. Colour codes and a prefix such as "Error:" are removed. A single sentence loses its
    full stop.
    """
    said = [ln.rstrip() for ln in ANSI.sub("", text or "").splitlines() if ln.strip()]
    lines = [ln for ln in said if not ln[0].isspace()] or [ln.strip() for ln in said]
    line = re.sub(r"^(Error|error|Failed|Warning|digitalis):\s*", "", lines[-1]) if lines else ""
    line = line[:1].upper() + line[1:]
    return (line if ". " in line else line.rstrip(".")) if len(line) <= limit else line[:limit - 1].rstrip() + "…"


class Cached:
    """A JSON file, parsed only after a change. get() costs one stat, so drawing can call it."""

    def __init__(self, path: Path):
        self.path, self.key, self.val = path, None, {}

    def get(self) -> dict:
        try:
            st = self.path.stat()
        except OSError:
            return {}
        key = (st.st_mtime_ns, st.st_size, st.st_ino)
        if key != self.key:
            try:
                val = json.loads(self.path.read_text())
            except (OSError, ValueError):          # in the middle of a write: keep the last good one
                return self.val
            self.key, self.val = key, val if isinstance(val, dict) else {}
        return self.val


PALETTE = Cached(CURRENT / "palette.json")
STATE_FILE = Cached(STATE)


def state() -> dict:
    return clean(STATE_FILE.get())


def read(p: Path, default: str = "") -> str:
    try:
        return p.read_text().strip()
    except OSError:
        return default


def palette_mode() -> dict:
    pal = PALETTE.get()
    modes = pal.get("modes") or {}
    return modes.get(clean(STATE_FILE.get(), mode=pal.get("mode"))["mode"]) or modes.get("orange") or {}
