"""What the panels share: paths, settings files, and programs and reads off the UI thread."""
from __future__ import annotations

import os
import re
import subprocess
import threading
from pathlib import Path

from gi.repository import GLib

from common import env as _env
from common.current import CONF, CURRENT, PALETTE, STATE, STATE_FILE, THEMES, Cached, colours as palette_mode, state  # noqa: F401
from common.hypr import request as hypr  # noqa: F401 (for the panels)
from common.jobs import Latest, launch, out  # noqa: F401
from common.resident import GLibUnix, signal_add as unix_signal_add  # noqa: F401

HOME = Path.home()
REPO = Path(os.environ.get("DIGITALIS_REPO", Path(__file__).resolve().parents[3]))
DG = str(REPO / "bin" / "dg")             # bin/digitalis, from its bytecode cache
RUN = _env.runtime_dir()
SOCK = RUN / "quick.sock"
CLAUDE_CACHE = RUN / "claude-usage.json"       # Claude's plan limits. See common/claudeuse.py


# nmcli in English, because Network.explain reads its messages. C.UTF-8 and not C, because an SSID
# or a password can be UTF-8.
NMCLI = {"LC_ALL": "C.UTF-8"}


def run(*cmd: str, timeout: float = 40, stdin: str | None = None, env: dict | None = None) -> tuple[bool, str]:
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, input=stdin,
                           env=_env.child_env(env))
        return r.returncode == 0, (r.stderr or r.stdout).strip()
    except (OSError, subprocess.SubprocessError) as e:
        return False, str(e)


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
