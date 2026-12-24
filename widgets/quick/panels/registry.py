"""Which panels there are, with their names and widths, and the user's own from quick.local.py."""
from __future__ import annotations

import ctypes
import sys

from common.panels import BAR_PANELS, HOVER_WORDS

from .base import LOCAL_PANEL, MEDIA_PARTS, Panel, Part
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

# load_local_panel adds the user's own panel to these.
BAR_ORDER = [p.name for p in BAR_PANELS]
TITLE = {p.name: p.title for p in BAR_PANELS}
WIDTH = {p.name: p.width for p in BAR_PANELS}
PANELS = {p.name: p for p in (Audio, Display, Network, Bluetooth, Power, Calendar, Media, System, AI, Lighting)}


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


def load_local_panel() -> None:
    """Run quick.local.py, if there is one, and add what it defines. It can define either or both.

    - `Local` is a Panel with a `title`, the `word` that its readout on the bar begins with
      (custom/local) and a `width` (400 without one). It gets the name "local", after MEDIA.
    - `MediaLocal` is a Part for the MEDIA panel. lib/digitalis/media.py reads its `player` without
      running the file, and starts that player while nothing plays.

    A file that fails is left out, and quick.log has the error. See docs/guides/extend.md.
    """
    if not LOCAL_PANEL.is_file():
        return
    try:
        own = names()
        exec(compile(LOCAL_PANEL.read_text(), str(LOCAL_PANEL), "exec"), own)  # noqa: S102 - the user's own file
        cls, part = own.get("Local"), own.get("MediaLocal")
        if cls is None and part is None:
            raise TypeError("it defines neither Local(Panel) nor MediaLocal(Part)")
        if part is not None:
            if not (isinstance(part, type) and issubclass(part, Part)):
                raise TypeError("its MediaLocal isn't a Part")
            MEDIA_PARTS.append(part)
        if cls is None:
            return
        if not (isinstance(cls, type) and issubclass(cls, Panel)):
            raise TypeError("its Local isn't a Panel")
        cls.name = "local"
        TITLE["local"] = str(getattr(cls, "title", "") or "LOCAL").upper()
        WIDTH["local"] = int(getattr(cls, "width", 400))
        if word := str(getattr(cls, "word", "") or "").strip():
            HOVER_WORDS[word] = "local"
        PANELS["local"] = cls
        BAR_ORDER.insert(BAR_ORDER.index("media") + 1, "local")
    except Exception as e:  # noqa: BLE001 - the user's file must not take the panels down
        print(f"quick: {LOCAL_PANEL}: {e!r}", file=sys.stderr, flush=True)
