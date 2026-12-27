"""What is drawn on a screenshot before it is taken: arrows, boxes, words and black bars.

The overlay and the saved picture are drawn by the same code, so they look the same.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import cairo
import gi

gi.require_version("Pango", "1.0")
gi.require_version("PangoCairo", "1.0")
from gi.repository import Pango, PangoCairo  # noqa: E402

# Sizes in logical px. A white edge keeps a mark legible on any picture.
LINE, EDGE, HEAD, TEXT = 4.0, 1.5, 20.0, 20.0


@dataclass
class Mark:
    """One mark. Its places are in the pixels of the frozen screen, of which `k` make a logical px."""
    screen: str
    tool: str                    # arrow, box, text or hide
    x0: float
    y0: float
    x1: float
    y1: float
    k: float
    text: str = ""

    def layout(self, cr: cairo.Context, font: str, text: str) -> Pango.Layout:
        lay = PangoCairo.create_layout(cr)
        desc = Pango.FontDescription.from_string(font)
        desc.set_weight(Pango.Weight.BOLD)
        desc.set_absolute_size(TEXT * self.k * Pango.SCALE)
        lay.set_font_description(desc)
        lay.set_text(text, -1)
        return lay

    def bounds(self, font: str) -> tuple[float, float, float, float]:
        """Return the (x, y, w, h) that hold all of it."""
        pad = (HEAD + EDGE) * self.k
        if self.tool == "text":
            cr = cairo.Context(cairo.ImageSurface(cairo.FORMAT_A8, 1, 1))
            w, h = self.layout(cr, font, self.text or " ").get_pixel_size()
            return self.x0 - pad, self.y0 - pad, w + 2 * pad, h + 2 * pad
        x, y = min(self.x0, self.x1), min(self.y0, self.y1)
        return x - pad, y - pad, abs(self.x1 - self.x0) + 2 * pad, abs(self.y1 - self.y0) + 2 * pad

    def parts(self, font: str) -> list[tuple]:
        """Return the (x, y, w, h) to draw it in: for a box its four sides, as a large picture for
        each frame of a drag is slow."""
        x, y, w, h = self.bounds(font)
        w, h, x, y = math.ceil(x + w) - math.floor(x), math.ceil(y + h) - math.floor(y), math.floor(x), math.floor(y)
        d = math.ceil(2 * (HEAD + EDGE) * self.k)
        if self.tool != "box" or min(w, h) <= 2 * d:
            return [(x, y, w, h)]
        return [(x, y, w, d), (x, y + h - d, w, d), (x, y + d, d, h - 2 * d), (x + w - d, y + d, d, h - 2 * d)]

    def draw(self, cr: cairo.Context, red: tuple, font: str, caret: bool = False) -> None:
        """Draw it on a context whose unit is one pixel of the screen. caret: its text is being typed."""
        k, x0, y0, x1, y1 = self.k, self.x0, self.y0, self.x1, self.y1
        cr.save()
        cr.new_path()
        cr.set_line_join(cairo.LINE_JOIN_ROUND)
        if self.tool == "hide":
            # Solid, on whole pixels. What a blur or a mosaic covers can be worked out again.
            x, y = math.floor(min(x0, x1)), math.floor(min(y0, y1))
            cr.rectangle(x, y, math.ceil(max(x0, x1)) - x, math.ceil(max(y0, y1)) - y)
            cr.set_source_rgb(0, 0, 0)
            cr.fill()
        elif self.tool == "box":
            cr.rectangle(min(x0, x1), min(y0, y1), abs(x1 - x0), abs(y1 - y0))
            for width, rgb in ((LINE + 2 * EDGE, (1, 1, 1)), (LINE, red)):
                cr.set_source_rgb(*rgb)
                cr.set_line_width(width * k)
                cr.stroke_preserve()
        else:
            if self.tool == "arrow":
                self.arrow(cr)
            else:
                cr.move_to(x0, y0)
                lay = self.layout(cr, font, self.text)
                PangoCairo.layout_path(cr, lay)
                if caret:
                    at = lay.get_cursor_pos(len(self.text.encode()))[0]
                    cr.rectangle(x0 + at.x / Pango.SCALE + k, y0 + at.y / Pango.SCALE, 2 * k, at.height / Pango.SCALE)
            cr.set_source_rgb(1, 1, 1)
            cr.set_line_width(2 * EDGE * k)
            cr.stroke_preserve()
            cr.set_source_rgb(*red)
            cr.fill()
        cr.restore()

    def arrow(self, cr: cairo.Context) -> None:
        """Trace an arrow that points at (x1, y1). A short one has a small head."""
        dx, dy = self.x1 - self.x0, self.y1 - self.y0
        long = math.hypot(dx, dy) or 1.0
        cr.save()
        cr.translate(self.x0, self.y0)
        cr.rotate(math.atan2(dy, dx))
        head = min(HEAD * self.k, long * 0.6)
        wide, half = head * 0.55, min(LINE * self.k, head * 0.4) / 2
        cr.move_to(0, -half)
        for x, y in ((long - head, -half), (long - head, -wide), (long, 0), (long - head, wide), (long - head, half), (0, half)):
            cr.line_to(x, y)
        cr.close_path()
        cr.restore()


def paint(rgb: bytes, w: int, h: int, x: int, y: int, marks: list[Mark], red: tuple, font: str) -> bytes:
    """Return a cropped picture (packed RGB) with the marks on it. (x, y) is its place on the screen."""
    import numpy as np
    surface = cairo.ImageSurface(cairo.FORMAT_RGB24, w, h)
    px = np.ndarray((h, surface.get_stride() // 4, 4), np.uint8, surface.get_data())
    px[:, :w, 2::-1] = np.frombuffer(rgb, np.uint8).reshape(h, w, 3)     # cairo keeps B, G, R, x here
    surface.mark_dirty()
    cr = cairo.Context(surface)
    cr.translate(-x, -y)
    for m in marks:
        m.draw(cr, red, font)
    surface.flush()
    return px[:, :w, 2::-1].tobytes()
