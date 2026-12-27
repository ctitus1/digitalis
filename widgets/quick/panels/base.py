"""Panel, which all panels are built on, and Part, a section of the user's own in MEDIA."""
from __future__ import annotations

import contextlib
import json
import shutil
import subprocess
import sys
import time
import traceback
from typing import TYPE_CHECKING

from gi.repository import GLib, Gtk

from .core import CONF, last_line, launch, RUN
from .ui import box, lbl, note, Page, press, Scroller, spacer

if TYPE_CHECKING:
    from .app import Quick


class Unread(Exception):
    """A reading that failed for a known reason. Its text is a sentence for the panel (fail)."""


def why(e: Exception) -> str:
    """Return a failed reading's reason for the user, or "" for an error of Python's own."""
    if isinstance(e, FileNotFoundError) and e.filename:
        return f"{e.filename}: not found"
    if isinstance(e, subprocess.TimeoutExpired):
        cmd = e.cmd if isinstance(e.cmd, str) else str(e.cmd[0])
        return f"{cmd.rsplit('/', 1)[-1]} didn't answer"
    if isinstance(e, GLib.Error):
        return last_line(e.message)
    if isinstance(e, OSError):
        return last_line(e.strerror or "")
    if isinstance(e, json.JSONDecodeError):
        return ""
    return last_line(str(e)) if type(e) in (Unread, RuntimeError, ValueError) else ""


class Panel:
    interval = 0          # ms between refreshes while open. 0: none
    # What the panel shows is current. A panel that reads on a thread still has its old values when
    # it opens. It names the readings it waits for with expect(), and Quick._drop waits for them.
    fresh = True
    # True: read_ahead() can run while the pointer rests on the module. See Quick._ahead_done. A
    # reading from the last FRESH_S counts as current.
    ahead = False
    FRESH_S = 1.0

    def __init__(self, app: "Quick"):
        self.app = app
        self.last_sub, self.sub_markup, self.sub_bad = "", False, False
        self.failed = ""         # the last failure, as printed to quick.log
        self.awaiting: set[str] = set()
        self.got_at: dict[str, float] = {}
        self.box = box(True, 0)
        # Longer names are cut. If the text set the width, the card would be off-centre under its module.
        self.page = Page(orientation=Gtk.Orientation.VERTICAL)
        self.box.set_layout_manager(self.page)
        self.body = box(True, 2, "quick-body")
        self.problem_note = note(bad=True)           # why the reading failed. See fail
        self.problem_note.add_css_class("lead")
        self.body.append(self.problem_note)
        # The body scrolls between the head and the foot if the screen is too low. See Quick.fit.
        self.scroller = Scroller(self.body)
        self.box.append(self.scroller)
        self.build()

    def build(self) -> None: ...

    def expect(self, *what: str) -> None:
        """Wait for these readings before the drop. got() reports each one.

        One from the last FRESH_S, read ahead during the rest, counts as in.
        """
        now = time.monotonic()
        self.awaiting = {w for w in what if now - self.got_at.get(w, -1e9) > self.FRESH_S}
        self.fresh = not self.awaiting

    def got(self, what: str) -> None:
        self.got_at[what] = time.monotonic()
        self.awaiting.discard(what)
        if not self.awaiting and not self.fresh:
            self.fresh = True
            self.app.panel_ready(self)

    def holds(self) -> bool:
        """Return whether the panel waits for an answer from the user, such as a pairing code.

        It then stays open, and no other panel replaces it. See Quick.stays and Quick.on_hover.
        """
        return False

    def reading(self, what: str, show):
        """Wrap a reading's `show` callback so that got(what) follows, also if it raises."""
        def fn(res) -> None:
            try:
                show(res)
            finally:
                self.got(what)
        return fn

    def opened(self) -> None:
        self.refresh()

    def refresh(self) -> None: ...

    def read_ahead(self) -> None:
        """Start the readings that the drop waits for. The panel is still closed. See `ahead`."""
        self.refresh()

    def closed(self) -> None: ...

    def foot(self, text: str, action, needs: str = "") -> None:
        """Add a footer that opens something, unless the program `needs` isn't installed."""
        if needs and shutil.which(needs) is None:
            return
        f = box()
        f.append(lbl(text))
        f.append(spacer())
        f.append(lbl("›"))
        self.box.append(press(f, action, "quick-foot"))

    def fail(self, e: Exception) -> None:
        """Show that a reading failed. sub() removes it at the next good one.

        The header has the same words each time, and the reason is the body's first line. The last
        good reading stays below. The error itself goes to quick.log once.
        """
        if (raw := f"{type(e).__name__}: {e}") != self.failed:
            self.failed = raw
            print(f"quick: {self.name}: {raw}", file=sys.stderr, flush=True)
        self.sub("Couldn't refresh", bad=True)
        text = why(e)
        self.problem_note.set_text(text)
        self.problem_note.set_visible(bool(text))

    def open_app(self, *cmd: str) -> None:
        self.app.close()
        launch(*cmd)

    def sub(self, text: str, markup: bool = False, bad: bool = False) -> None:
        """Set the header's status, as plain text or as Pango markup. `bad` is only for fail()."""
        self.last_sub, self.sub_markup, self.sub_bad = text, markup, bad     # for the next time that the panel opens
        if not bad and self.failed:
            self.failed = ""
            self.problem_note.set_visible(False)
        if self.app.current == self.name:
            self.show_sub()

    def show_sub(self) -> None:
        (self.app.sub.set_markup if self.sub_markup else self.app.sub.set_text)(self.last_sub)
        (self.app.sub.add_css_class if self.sub_bad else self.app.sub.remove_css_class)("bad")


class Part:
    """A section of the user's own in MEDIA: MediaLocal in quick.local.py.

    Its widgets go in `box`, below the panel's own. It is called when the panel opens, refreshes and
    closes. It mustn't change the header. A part that raises is left out from then on, and quick.log
    has the reason.
    """

    def __init__(self, panel: Panel):
        self.panel, self.app = panel, panel.app
        self.box = box(True, 2)
        self.build()

    def build(self) -> None: ...

    def opened(self) -> None:
        self.refresh()

    def refresh(self) -> None: ...

    def closed(self) -> None: ...

LOCAL_PANEL = CONF / "digitalis" / "quick.local.py"
# What is wrong with that file, for `digitalis doctor`: {"file": its time, "tries", "why", "line"}.
OWN_NOTE = RUN / "own-panel.json"
MEDIA_PARTS: list[type] = []


def own_note(**said) -> None:
    with contextlib.suppress(OSError):             # the panel matters more than its note
        OWN_NOTE.parent.mkdir(parents=True, exist_ok=True)
        OWN_NOTE.write_text(json.dumps({"file": LOCAL_PANEL.stat().st_mtime_ns, **said}))


def own_fault(e: BaseException, what: str = "") -> str:
    """Log an error in the user's own file and note it for the doctor. Return it as a sentence."""
    line = getattr(e, "lineno", 0) if isinstance(e, SyntaxError) else \
        next((f.lineno for f in reversed(traceback.extract_tb(e.__traceback__)) if f.filename == str(LOCAL_PANEL)), 0)
    why = str(e) if isinstance(e, Unread) else f"{type(e).__name__}: {e.msg if isinstance(e, SyntaxError) else e}".rstrip(": ")
    print(f"quick: {LOCAL_PANEL}: {what + ': ' if what else ''}{e!r}", file=sys.stderr, flush=True)
    own_note(why=why, line=line)
    return f"{LOCAL_PANEL.name} has a mistake{f' in line {line}' if line else ''}.\n{why}"
