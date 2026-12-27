"""SCREENS: how the screens lie, what each shows, and the choice of Super+P."""
from __future__ import annotations

import json

from common import arrange
from common.labels import SEP

from .core import bg, DG, last_line, out, Reader, run
from .ui import G, box, item, Keyed, note, section, Seg, set_item
from .base import Panel, Unread
from .screenmap import ScreenMap, shows

# The choices of Super+P, shorter than on its card (DISPLAY_ROWS in widgets/osd/osd.py).
CHOICES = (("panel", "LAPTOP ONLY"), ("mirror", "DUPLICATE"), ("extend", "EXTEND"), ("external", "SECOND ONLY"))
LAPTOP = "\U000f0322"


def tag(row: dict, rows: list[dict]) -> str:
    """Return what a screen shows, in few words."""
    v = row["now"]
    if v["as"] == "off":
        return "off"
    if of := shows(rows, v):
        return "shows " + next(r["name"] for r in rows if r["key"] == of)
    w, h, hz = arrange.mode(v["res"])
    return f"{w} × {h}" + (f"{SEP}{hz:.0f} Hz" if hz else "")


class Screens(Panel):
    name = "screens"
    ahead = True
    interval = 2500

    def build(self) -> None:
        self.map = ScreenMap(112, self.open_window)
        self.map.add_css_class("lead")
        self.list = Keyed(box(True))
        self.mode = Seg(list(CHOICES), self.set_mode, name="What the second screen shows")
        self.mode_row = section("SECOND SCREEN")
        self.mode_err = note(bad=True)
        self.reader = Reader(lambda: out(DG, "display", "json"), self.reading("read", self.show))
        for w in (self.map, self.list.holder, self.mode_row, self.mode, self.mode_err):
            self.body.append(w)
        self.foot("Arrange and set up", self.open_window)

    def opened(self) -> None:
        self.expect("read")
        self.refresh()

    def refresh(self) -> None:
        self.reader()

    def show(self, said: str) -> None:
        try:
            d = json.loads(said)
        except ValueError:
            return self.fail(Unread("Digitalis can't list the screens"))
        rows = d["screens"]
        on = [r for r in rows if r["now"]["as"] != "off"]
        self.sub(f"{len(on)} screens on" if len(on) != 1 else "1 screen on")
        self.map.show(rows, {r["key"]: r["now"] for r in rows})
        by_key = {r["key"]: r for r in rows}

        def make(key: str):
            row, _t = item("", "", tag_cls="reading", action=lambda: self.open_window(key))
            return row, row

        def fill(key: str, row) -> None:
            r = by_key[key]
            glyph = LAPTOP if r["internal"] else G["hdmi"]
            set_item(row, glyph, r["name"], tag(r, rows), tag_cls="")
        self.list.sync(list(by_key), make, fill)
        # Super+P is for a laptop with another screen. Between two choices of single screens, none is lit.
        second = len(rows) > 1 and any(r["internal"] for r in rows)
        self.mode_row.set_visible(second)
        self.mode.set_visible(second)
        self.mode.display("" if any((r["set"] or {}).get("as") for r in rows) else d["mode"])
        return None

    def set_mode(self, mode: str) -> None:
        self.reader.stale()

        def done(res) -> None:
            ok, said = res if isinstance(res, tuple) else (False, str(res))
            self.mode_err.set_text("" if ok else last_line(said))
            self.mode_err.set_visible(not ok)
            self.mode.settle()
            self.reader.stale()
            self.refresh()
        bg(lambda: run(DG, "display", mode), done)

    def open_window(self, key: str = "") -> None:
        self.open_app(DG, "display", "open", *([key] if key else []))
