"""What a drag shows: the zone that a drop takes, the split on offer and the strip of layouts.

zones.py decides when and which.
"""
from __future__ import annotations

import math
from typing import TYPE_CHECKING

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Gsk", "4.0")
gi.require_version("Graphene", "1.0")
from common.keep import keep  # noqa: E402 - keeps a frame tick after an error in it
from gi.repository import Gdk, Graphene, Gsk, Gtk, Pango  # noqa: E402

if TYPE_CHECKING:
    from zones import Zones

T = 1 / 3
# The layouts of the strip: (fx, fy, fw, fh) of each cell, as fractions of the usable area.
LAYOUTS = [
    [(0, 0, .5, 1), (.5, 0, .5, 1)],
    [(0, 0, T, 1), (T, 0, 2 * T, 1)],
    [(0, 0, 2 * T, 1), (2 * T, 0, T, 1)],
    [(0, 0, T, 1), (T, 0, T, 1), (2 * T, 0, T, 1)],
    [(0, 0, .5, .5), (.5, 0, .5, .5), (0, .5, .5, .5), (.5, .5, .5, .5)],
    [(0, 0, 1, .5), (0, .5, 1, .5)],
    [(T / 2, 0, 2 * T, 1)],
    [(0, 0, 1, 1)],
]
TW, TH, TG, TPAD = 78, 50, 10, 10                       # layout strip: tile size, gap, padding
HINT_STEPS = 12                                         # steps of the hold's progress line, each one a redraw


def rgba(hexs: str, a: float = 1.0) -> Gdk.RGBA:
    c = Gdk.RGBA()
    c.parse(hexs or "#888888")
    c.alpha = max(0.0, min(1.0, a))
    return c


def rect(x: float, y: float, w: float, h: float) -> Graphene.Rect:
    return Graphene.Rect().init(x, y, max(0.0, w), max(0.0, h))


def frac_label(f: tuple) -> str:
    fx, fy, fw, fh = f
    if fw > .99 and fh > .99:
        return "FILL"
    size = {.25: "¼", .5: "½", round(T, 3): "⅓", round(2 * T, 3): "⅔", round(T / 2, 3): "⅙"}.get(round(fw * fh, 3), "")
    h = "" if fw > .99 else "LEFT" if fx < .01 else "RIGHT" if fx + fw > .99 else "CENTRE"
    v = "" if fh > .99 else "TOP" if fy < .01 else "BOTTOM"
    return " ".join(p for p in (v, h, size) if p)


class View(Gtk.Widget):
    """The overlay of a drag: the preview of a zone, the hint of a split, the strip of layouts.

    The screen's edges show nothing until the pointer takes a zone there.
    """

    def __init__(self, app: Zones):
        super().__init__()
        self.app = app
        self.m: dict | None = None
        self.zone: dict | None = None
        self.strip_open = False
        self.hover: tuple | None = None
        self.r: list[float] | None = None          # rectangle of the preview, animated, on this screen
        self.a = 0.0                               # preview opacity
        self.sa = 0.0                              # strip open amount
        self.ha = 0.0                              # opacity of the split hint and the LAYOUTS tab
        self.on = False
        self.last = 0.0
        self.key = None                            # what update() showed last; a change redraws
        self.hint: dict | None = None              # the split a hold leads to: target frame, half, progress
        self.fading: dict | None = None            # the last zone, drawn while it fades out
        self.layouts: dict[tuple, tuple] = {}      # (text, font, spacing) -> (layout, w, h)
        # The tick runs from the start of a drag until the overlay has faded: begin() adds it and
        # on_tick() ends it. GTK's frame clock would call it 60 times a second for a hidden window.
        self.tick_id = 0
        self.sc = 1.0                              # device pixels in a logical one (do_snapshot)

    def begin(self) -> None:
        self.on = True
        self.fading = None
        self.r = None
        self.a = self.sa = self.ha = 0.0
        self.last = 0.0
        self.key = None
        if not self.tick_id:
            self.tick_id = self.add_tick_callback(keep(self.on_tick))
        self.queue_draw()

    def end(self) -> None:
        """Start fading, at the end of a drag. on_tick() then hides the window."""
        self.on = False
        self.fading = self.zone
        self.zone = None
        self.hint = None
        self.queue_draw()

    def update(self, m: dict, zone: dict | None, strip: bool, hover: tuple | None, frame: list[float],
               hint: dict | None = None) -> None:
        if self.m is None or self.m["name"] != m["name"]:
            self.r = None
        was_hint = self.hint
        self.m, self.zone, self.strip_open, self.hover = m, zone, strip, hover
        self.hint = hint
        if zone and (self.r is None or self.a < .05):
            if was_hint and zone["how"] == "split":
                # The hold is complete, so the preview begins where the hint was.
                x, y, w, h = zone["rect"]
                self.r = [x - m["x"], y - m["y"], w, h]
            else:
                # A new zone grows from the frame of the dragged window.
                self.r = [frame[0] - m["x"], frame[1] - m["y"], frame[2], frame[3]]
        # The progress line moves in HINT_STEPS steps, so there is one redraw for each step.
        key = (m["name"], zone and (zone["label"], tuple(zone["rect"]), zone.get("sub")), strip, hover,
               hint and (hint["rect"], int(hint["prog"] * HINT_STEPS)))
        if key != self.key:
            self.key = key
            self.queue_draw()

    def on_tick(self, _w, clock) -> bool:
        if not self.get_mapped():
            if self.on:
                return True                            # shown a moment ago, and maps soon
            self.app.win.set_visible(False)            # the drag ended before it mapped
            self.tick_id = 0
            return False
        t = clock.get_frame_time() / 1e6
        dt = min(0.05, t - self.last) if self.last else 1 / 60
        self.last = t
        ease = lambda tau: 1 - math.exp(-dt / tau)  # noqa: E731

        def toward(v: float, tgt: float, tau: float, eps: float = 2e-3) -> float:
            # Ends exactly on the target once within eps. An ease alone stops a little short, and
            # edges on fractional pixels look blurred.
            v += (tgt - v) * ease(tau)
            return tgt if abs(tgt - v) < eps else v
        was = (self.ha, self.a, self.sa, self.r)
        self.ha = toward(self.ha, 1.0 if self.on else 0.0, 0.08)
        self.a = toward(self.a, 1.0 if self.zone else 0.0, 0.06)
        self.sa = toward(self.sa, 1.0 if self.strip_open and self.on else 0.0, 0.07)
        if self.zone and self.m:
            x, y, w, h = self.zone["rect"]
            tgt = [x - self.m["x"], y - self.m["y"], w, h]
            if self.r is None:
                self.r = tgt
            self.r = [toward(a, b, 0.055, 0.25) for a, b in zip(self.r, tgt, strict=True)]
        # Redraw only while something moves.
        if (self.ha, self.a, self.sa, self.r) != was:
            self.queue_draw()
        if not self.on and self.ha == 0.0 and self.a == 0.0 and self.sa == 0.0:
            self.fading = None
            self.app.win.set_visible(False)                     # faded out
            self.tick_id = 0
            return False
        return True

    # drawing ------------------------------------------------------------------
    def layout(self, txt: str, font: str, spacing: float = 0, maxw: float = 0) -> tuple:
        """Return (layout, width, height) of a text, kept for the next frame. It is cut at maxw px.

        A font is "Family, Style Size". Without the comma, Pango reads the last words of "Barlow
        Semi Condensed" as a width, finds no such family and takes another one.
        """
        key = (txt, font, spacing, round(maxw))
        if key not in self.layouts:
            lay = self.create_pango_layout(txt)
            lay.set_font_description(Pango.FontDescription.from_string(font))
            if maxw > 0:
                lay.set_width(int(maxw * Pango.SCALE))
                lay.set_ellipsize(Pango.EllipsizeMode.END)
            if spacing:
                al = Pango.AttrList()
                al.insert(Pango.attr_letter_spacing_new(int(spacing * Pango.SCALE)))
                lay.set_attributes(al)
            ext = lay.get_pixel_extents()[1]
            if len(self.layouts) > 64:
                self.layouts.clear()
            self.layouts[key] = (lay, ext.width, ext.height)
        return self.layouts[key]

    def text(self, s: Gtk.Snapshot, txt: str, font: str, color: Gdk.RGBA, x: float, y: float,
             spacing: float = 0, center: bool = True, maxw: float = 0) -> tuple[float, float]:
        lay, w, h = self.layout(txt, font, spacing, maxw)
        s.save()
        s.translate(Graphene.Point().init(x - (w / 2 if center else 0), y - h / 2))
        s.append_layout(lay, color)
        s.restore()
        return w, h

    def snap(self, x: float, y: float, w: float, h: float) -> tuple[float, float, float, float]:
        """Return a rectangle on whole device pixels, or its edges would be blurred at 1.25."""
        sc = self.sc
        x0, y0 = round(x * sc) / sc, round(y * sc) / sc
        return x0, y0, round((x + w) * sc) / sc - x0, round((y + h) * sc) / sc - y0

    def frame(self, s: Gtk.Snapshot, x: float, y: float, w: float, h: float, t: float, c: Gdk.RGBA) -> None:
        """Draw an outline inside the rectangle, `t` px wide and at least one device pixel."""
        x, y, w, h = self.snap(x, y, w, h)
        t = max(1, round(t * self.sc)) / self.sc
        s.append_color(c, rect(x, y, w, t))
        s.append_color(c, rect(x, y + h - t, w, t))
        s.append_color(c, rect(x, y + t, t, h - 2 * t))
        s.append_color(c, rect(x + w - t, y + t, t, h - 2 * t))

    def fill(self, s: Gtk.Snapshot, c: Gdk.RGBA, x: float, y: float, w: float, h: float) -> None:
        s.append_color(c, rect(*self.snap(x, y, w, h)))

    def do_snapshot(self, s: Gtk.Snapshot) -> None:
        if not self.m:
            return
        surf = self.get_native().get_surface() if self.get_native() else None
        self.sc = (surf.get_scale() if surf is not None and hasattr(surf, "get_scale") else self.get_scale_factor()) or 1.0
        p = self.app.pal
        acc, fill, face = p["primary"], p["primary_fill"], p["font"]
        W = self.get_width()
        rt = self.m.get("reserved", [0, 0, 0, 0])[1]

        # A split on offer, for a floating window that isn't held long enough yet. The target is
        # outlined and its nearest half tinted, fainter than in the preview that follows. The chip
        # says what to do, and the line in it how long that takes.
        if self.hint and self.ha > .01:
            a = self.ha
            fx, fy, fw, fh = self.hint["frame"]
            self.frame(s, fx - self.m["x"], fy - self.m["y"], fw, fh, 2, rgba(acc, .3 * a))
            x, y, w, h = self.hint["rect"]
            x, y = x - self.m["x"], y - self.m["y"]
            self.fill(s, rgba(acc, .08 * a), x, y, w, h)
            self.frame(s, x, y, w, h, 1, rgba(acc, .45 * a))
            font = f"{face}, SemiBold 10.5"
            _l, tw0, th0 = self.layout("HOLD TO SPLIT", font, 2.5, w - 48)
            cw, ch = tw0 + 20, th0 + 10
            cx, cy = round(x + w / 2 - cw / 2), round(y + h / 2 - ch / 2)
            self.fill(s, rgba(p["bg_alt"], .985 * a), cx, cy, cw, ch)
            self.frame(s, cx, cy, cw, ch, 1, rgba(p["border_strong"], a))
            self.text(s, "HOLD TO SPLIT", font, rgba(p["fg"], a), cx + cw / 2, cy + ch / 2 - 1,
                      spacing=2.5, maxw=w - 48)
            step = int(self.hint["prog"] * HINT_STEPS) / HINT_STEPS
            self.fill(s, rgba(fill, a), cx, cy + ch - 2, cw * step, 2)
        # The window that a split preview would split, outlined.
        if self.zone and self.zone.get("frame") and self.a > .01:
            fx, fy, fw, fh = self.zone["frame"]
            self.frame(s, fx - self.m["x"], fy - self.m["y"], fw, fh, 2, rgba(acc, .55 * self.a))

        # The preview of the zone.
        if self.r and self.a > .01:
            x, y, w, h = self.r
            a = self.a
            self.fill(s, rgba(acc, .12 * a), x, y, w, h)
            self.frame(s, x, y, w, h, 1, rgba(acc, .75 * a))
            L, t = min(26, w / 4, h / 4), 3
            br = rgba(fill, a)
            for cx, cy, sx, sy in ((x, y, 1, 1), (x + w, y, -1, 1), (x, y + h, 1, -1), (x + w, y + h, -1, -1)):
                self.fill(s, br, cx if sx > 0 else cx - L, cy if sy > 0 else cy - t, L, t)
                self.fill(s, br, cx if sx > 0 else cx - t, cy if sy > 0 else cy - L, t, L)
            z = self.zone or self.fading
            if z:
                lab, sub = z["label"], z.get("sub", "")
                mx, my = x + w / 2, y + h / 2
                tw = self.layout(lab, f"{face}, SemiBold 15")[1] + len(lab) * 2.5
                th = 30
                sl = th * math.tan(math.radians(20))          # the 20° cut of each tab
                pb = Gsk.PathBuilder.new()
                x0 = mx - tw / 2 - 16
                pb.move_to(x0, my - th / 2)
                pb.line_to(x0 + tw + 32 + sl, my - th / 2)
                pb.line_to(x0 + tw + 32, my + th / 2)
                pb.line_to(x0, my + th / 2)
                pb.close()
                s.append_fill(pb.to_path(), Gsk.FillRule.WINDING, rgba(fill, a))
                self.text(s, lab, f"{face}, SemiBold 15", rgba(p["on_primary"], a),
                          mx + sl / 2, my, spacing=2.5)
                if sub:
                    # What the drop does (SPLIT, FLOAT), on a chip that is readable over any window.
                    font = f"{face}, SemiBold 10.5"
                    _l, sw0, sh0 = self.layout(sub, font, 2.5, w - 48)
                    cw, ch = sw0 + 20, sh0 + 8
                    cx, cy = mx + sl / 2 - cw / 2, my + th / 2 + 6
                    self.fill(s, rgba(p["bg_alt"], .985 * a), cx, cy, cw, ch)
                    self.frame(s, cx, cy, cw, ch, 1, rgba(p["border_strong"], a))
                    self.text(s, sub, font, rgba(p["fg"], a), mx + sl / 2, cy + ch / 2,
                              spacing=2.5, maxw=w - 48)

        # The strip of layouts.
        sx, sy, sw, sh = self.app.strip_geom(self.m) if self.app.mons else (0, 0, 0, 0)
        if self.sa > .01:
            a = self.sa
            yo = sy - 8 * (1 - a)
            self.fill(s, rgba(p["bg_alt"], .985 * a), sx, yo, sw, sh)
            self.frame(s, sx, yo, sw, sh, 1, rgba(p["border_strong"], a))
            self.fill(s, rgba(fill, a), sx, yo, sw, 2)
            for i, cells in enumerate(LAYOUTS):
                tx, ty = sx + TPAD + i * (TW + TG), yo + TPAD
                hot_tile = self.hover and self.hover[0] == i
                # Each tile is the whole screen, in the mode's darkest colour, with the cells of the
                # layout on it. So the centred column reads as a part of a screen, and not as a
                # narrower tile.
                self.fill(s, rgba(p["bg"], a), tx, ty, TW, TH)
                for j, (fx, fy, fw, fh) in enumerate(cells):
                    cx, cy, cw, ch = tx + fx * TW + 1.5, ty + fy * TH + 1.5, fw * TW - 3, fh * TH - 3
                    hot = hot_tile and self.hover[1] == j
                    self.fill(s, rgba(fill if hot else p["active"], a), cx, cy, cw, ch)
                    self.frame(s, cx, cy, cw, ch, 1, rgba(acc if hot_tile else p["border_strong"],
                                                          a * (.9 if hot_tile else 1)))
        if self.ha > .01 and self.sa < .99 and self.app.mons:
            # Closed, a small tab under the bar shows that there is a strip. It fades as that opens.
            a = self.ha * (1 - self.sa)
            tw2, th2 = 92, 16
            x0, y0 = (W - tw2) / 2, rt               # against the bar: lower, it hung over the title bars
            self.fill(s, rgba(p["bg_alt"], .985 * a), x0, y0, tw2, th2)
            self.fill(s, rgba(acc, a), x0, y0, tw2, 2)
            self.text(s, "LAYOUTS", f"{face}, SemiBold 9.5", rgba(p["fg_dim"], a),
                      W / 2, y0 + th2 / 2 + 1, spacing=2.5)
