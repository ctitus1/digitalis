"""Which panels there are, with their names and widths, and the user's own from quick.local.py."""
from __future__ import annotations

import ctypes
import json
import signal
import sys

from common.panels import BAR_PANELS, HOVER_WORDS

from .base import LOCAL_PANEL, MEDIA_PARTS, OWN_NOTE, own_fault, own_note, Panel, Part, Unread
from .ui import note
from .media import Media
from .audio import Audio
from .display import Display
from .network import Network
from .bluetooth import Bluetooth
from .power import Power
from .clock import Calendar
from .system import System
from .ai import AI
from .lighting import Lighting
from .screens import Screens

# load_local_panel adds the user's own panel to these.
BAR_ORDER = [p.name for p in BAR_PANELS]
TITLE = {p.name: p.title for p in BAR_PANELS}
WIDTH = {p.name: p.width for p in BAR_PANELS}
PANELS = {p.name: p for p in (Audio, Display, Network, Bluetooth, Power, Calendar, Media, System, AI, Lighting, Screens)}


def names() -> dict:
    """Return the names that a quick.local.py runs with: every name in the modules of the panels.

    Their imports are included, such as Panel, Seg, Reader, out, G, labels, Gtk and json. A name has
    to mean the same in all of these modules (tests/quick/test_local.py).
    """
    found = {k: v for k, v in vars(sys.modules["__main__"]).items() if k in ("__name__", "__file__")}
    for mod in [m for n, m in sys.modules.items() if n.startswith(f"{__package__}.")]:
        found.update((k, v) for k, v in vars(mod).items() if not k.startswith("__"))
    # BAR_ORDER as a tuple: load_local_panel adds to the list.
    found.update(ctypes=ctypes, BAR_ORDER=tuple(BAR_ORDER))
    return found


class Faulty(Panel):
    """The user's own panel while its file has a mistake: it says which."""
    name, word, said = "local", "", ""

    def build(self) -> None:
        self.body.append(note(self.said, bad=True))
        self.body.append(note("After the repair, restart the panels. The others still work."))

    def refresh(self) -> None:
        self.sub("left out")


def stand_in(e: BaseException, what: str = "") -> None:
    """Put the reason in the place of the user's own panel."""
    Faulty.said = own_fault(e, what)
    TITLE.setdefault("local", "LOCAL")
    WIDTH["local"] = 400
    PANELS["local"] = Faulty


LOAD_S = 5                     # the longest that quick.local.py can take
TRIES = 2                      # after so many starts that it ended, it is left out


def tries_before() -> int:
    """Return how many starts in a row this very file has ended, as with os._exit()."""
    try:
        was = json.loads(OWN_NOTE.read_text())
        return int(was.get("tries", 0)) if was["file"] == LOCAL_PANEL.stat().st_mtime_ns else 0
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return 0


def load_local_panel() -> None:
    """Run quick.local.py, if there is one, and add what it defines. It can define either or both.

    - `Local` is a Panel with a `title`, the `word` that its readout on the bar begins with
      (custom/local) and a `width` (400 without one). It gets the name "local", after MEDIA.
    - `MediaLocal` is a Part for the MEDIA panel. lib/digitalis/media.py reads its `player` without
      running the file, and starts that player while nothing plays.

    A file that fails, ends the program or takes longer than LOAD_S is left out, and its panel says
    why. See docs/guides/extend.md.
    """
    if not LOCAL_PANEL.is_file():
        OWN_NOTE.unlink(missing_ok=True)
        return

    def late(*_a) -> None:
        raise Unread(f"it wasn't done after {LOAD_S} s")
    BAR_ORDER.insert(BAR_ORDER.index("media") + 1, "local")
    kept = signal.signal(signal.SIGALRM, late)
    try:
        if (tries := tries_before()) >= TRIES:
            raise Unread("it ended the panels each time that they started")
        own_note(tries=tries + 1)
        signal.alarm(LOAD_S)
        run_local_panel()
        OWN_NOTE.unlink(missing_ok=True)
    except (Exception, SystemExit) as e:  # noqa: BLE001 - the user's file must not take the panels down
        stand_in(e)
        if tries >= TRIES:
            own_note(tries=tries, why=str(e))
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, kept)
    if "local" not in PANELS:                         # the file has only a MediaLocal
        BAR_ORDER.remove("local")


def run_local_panel() -> None:
    own = names()
    exec(compile(LOCAL_PANEL.read_text(), str(LOCAL_PANEL), "exec"), own)  # noqa: S102 - the user's own file
    cls, part = own.get("Local"), own.get("MediaLocal")
    if cls is None and part is None:
        raise Unread("it defines neither Local(Panel) nor MediaLocal(Part)")
    if part is not None:
        if not (isinstance(part, type) and issubclass(part, Part)):
            raise Unread("its MediaLocal isn't a Part")
        MEDIA_PARTS.append(part)
    if cls is None:
        return
    if not (isinstance(cls, type) and issubclass(cls, Panel)):
        raise Unread("its Local isn't a Panel")
    cls.name = "local"
    TITLE["local"] = str(getattr(cls, "title", "") or "LOCAL").upper()
    if word := str(getattr(cls, "word", "") or "").strip():
        HOVER_WORDS[word] = "local"
    WIDTH["local"] = int(getattr(cls, "width", 400))
    PANELS["local"] = cls
