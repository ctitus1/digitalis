"""The manager's own widgets: pictures cut from strips, tiles, and what fades or measures a pane."""
from __future__ import annotations

from gi.repository import Gdk, Graphene, Gsk, Gtk

from common import labels
from manage.base import FADE, FX_ASPECT, FX_MIN, GLYPH, GROUP_OF, SEP, TILE_H, TILE_W, box, lbl, trough


class StripView(Gtk.Widget):
    """A picture cut from a strip of frames side by side, scaled to cover its box.

    It shows one frame at rest and all in turn while it plays (STRIP_FPS), or a glyph before its
    picture is in. It is w x h; with `aspect`, at least w wide and as tall as that shape needs.
    """
    __gtype_name__ = "DgWallStrip"

    def __init__(self, w: int, h: int, glyph: str = "", aspect: float | None = None):
        super().__init__()
        self.aspect = aspect
        self.min_w = w
        self.set_size_request(w, -1 if aspect else h)
        self.set_overflow(Gtk.Overflow.HIDDEN)
        self.add_css_class("wm-pic")
        self.tex, self.n, self.i, self.rest = None, 1, 0, 0
        self.glyph = lbl(glyph, "wm-pic-glyph", 0.5)
        self.glyph.set_parent(self)

    def do_size_allocate(self, w: int, h: int, baseline: int) -> None:
        if self.glyph is not None:
            self.glyph.allocate(w, h, baseline, None)

    def do_get_request_mode(self):
        return Gtk.SizeRequestMode.HEIGHT_FOR_WIDTH if self.aspect else Gtk.SizeRequestMode.CONSTANT_SIZE

    def do_measure(self, orientation, for_size):
        m = self.glyph.measure(orientation, -1) if self.glyph is not None else (0, 0)
        if self.aspect and orientation == Gtk.Orientation.VERTICAL:
            h = round(max(for_size if for_size > 0 else 0, self.min_w) / self.aspect)
            h = max(h, m[0])
            return h, h, -1, -1
        return m[0], m[1], -1, -1

    def do_dispose(self) -> None:
        if self.glyph is not None:
            self.glyph.unparent()
            self.glyph = None
        Gtk.Widget.do_dispose(self)

    def set_strip(self, tex, n: int) -> None:
        if tex is self.tex:
            return
        self.tex, self.n = tex, max(1, n)
        self.rest = min(self.n - 1, self.n // 4)          # a quarter in, like a poster
        self.i = self.rest
        if self.glyph is not None:
            self.glyph.set_visible(tex is None)
        self.queue_draw()

    def fail(self) -> None:
        """Show an empty box, without the glyph."""
        if self.glyph is not None and self.tex is None:
            self.glyph.set_visible(False)

    def step(self, playing: bool) -> None:
        i = (self.i + 1) % self.n if playing else self.rest
        if i != self.i:
            self.i = i
            self.queue_draw()

    def do_snapshot(self, snap) -> None:
        if self.tex is None:
            if self.glyph is not None:
                self.snapshot_child(self.glyph, snap)
            return
        w, h = self.get_width(), self.get_height()
        fw, fh = self.tex.get_width() / self.n, self.tex.get_height()
        s = max(w / fw, h / fh)
        dw, dh = fw * s, fh * s
        ox, oy = (w - dw) / 2, (h - dh) / 2
        snap.push_clip(Graphene.Rect().init(0, 0, w, h))
        snap.append_scaled_texture(self.tex, Gsk.ScalingFilter.TRILINEAR,
                                   Graphene.Rect().init(ox - self.i * dw, oy, dw * self.n, dh))
        snap.pop()


class Fade(Gtk.Widget):
    """The fade at an edge of a pane that goes on: its ground over the last FADE px.

    It lies over the pane and takes no pointer. It must not ask for a layout, because show_if() runs
    during one.
    """
    __gtype_name__ = "DgWallFade"

    def __init__(self, top: bool, ground):
        super().__init__(can_target=False, valign=Gtk.Align.START if top else Gtk.Align.END)
        self.top, self.ground, self.on = top, ground, False
        self.set_size_request(-1, FADE)

    def show_if(self, on: bool) -> None:
        if on != self.on:
            self.on = on
            self.queue_draw()

    def do_snapshot(self, snap) -> None:
        if not self.on:
            return
        full = self.ground()
        clear_ = Gdk.RGBA(red=full.red, green=full.green, blue=full.blue, alpha=0)
        stops = []
        for at, c in ((0.0, full if self.top else clear_), (1.0, clear_ if self.top else full)):
            stop = Gsk.ColorStop()
            stop.offset, stop.color = at, c
            stops.append(stop)
        w, h = self.get_width(), self.get_height()
        snap.append_linear_gradient(Graphene.Rect().init(0, 0, w, h), Graphene.Point().init(0, 0),
                                    Graphene.Point().init(0, h), stops)


def faded(sc: Gtk.ScrolledWindow, ground) -> Gtk.Overlay:
    """Return a scrolled pane with a Fade at each end. ground() gives the colour behind it."""
    ov = Gtk.Overlay(child=sc, vexpand=True)
    ends = [Fade(True, ground), Fade(False, ground)]
    for f in ends:
        ov.add_overlay(f)
    adj = sc.get_vadjustment()

    def look(*_a) -> None:
        v = adj.get_value()
        ends[0].show_if(v > adj.get_lower() + 0.5)
        ends[1].show_if(v + adj.get_page_size() < adj.get_upper() - 0.5)
    adj.connect("changed", look)
    adj.connect("value-changed", look)
    return ov


class WidthWatch(Gtk.Widget):
    """One child, and a call of on_width(w) after its allocation when its width has changed.

    With min_w it asks for no more than that, so the space around can shrink below what the child
    needs in its present layout. Until the child is laid out again, it gets its own minimum and the
    part past the edge is clipped.
    """
    __gtype_name__ = "DgWallWidthWatch"

    def __init__(self, child: Gtk.Widget, on_width, min_w: int | None = None):
        super().__init__()
        self.child, self.on_width, self.min_w, self.last = child, on_width, min_w, -1
        if min_w is not None:
            self.set_overflow(Gtk.Overflow.HIDDEN)
        child.set_parent(self)

    def do_get_request_mode(self):
        return self.child.get_request_mode() if self.child is not None else Gtk.SizeRequestMode.CONSTANT_SIZE

    def _wide(self, w: int) -> int:
        """Return the width to lay the child out at: w, or its own minimum if that is more."""
        return w if self.min_w is None or w < 0 else max(w, self.child.measure(Gtk.Orientation.HORIZONTAL, -1)[0])

    def do_measure(self, orientation, for_size):
        if self.child is None:
            return 0, 0, -1, -1
        if orientation == Gtk.Orientation.VERTICAL:
            m = self.child.measure(orientation, self._wide(for_size))
        else:
            m = self.child.measure(orientation, for_size)
            if self.min_w is not None:
                return min(m[0], self.min_w), max(min(m[0], self.min_w), m[1]), -1, -1
        return m[0], m[1], m[2], m[3]

    def do_size_allocate(self, w: int, h: int, baseline: int) -> None:
        if self.child is None:
            return
        cw = self._wide(w)
        ch = max(h, self.child.measure(Gtk.Orientation.VERTICAL, cw)[0]) if cw != w else h
        self.child.allocate(cw, ch, baseline, None)
        if w != self.last:
            self.last = w
            self.on_width(w)

    def do_dispose(self) -> None:
        if self.child is not None:
            self.child.unparent()
            self.child = None
        Gtk.Widget.do_dispose(self)


def counted(word: str, count: Gtk.Label, cls: str) -> Gtk.Box:
    """Return a pane's heading: its word and a count, on one baseline in the middle of the line."""
    line = box(spacing=0, cls=cls)
    line.set_baseline_position(Gtk.BaselinePosition.CENTER)
    for w in (lbl(word, "wm-sec flat"), count):
        w.set_valign(Gtk.Align.BASELINE_FILL)
        line.append(w)
    return line


def empty_note(msg: str, sub: str, *actions: Gtk.Widget) -> Gtk.Box:
    """Return what an empty pane shows: a title, a line on what to do about it, and buttons."""
    b = box(True, 0, "wm-empty")
    b.set_valign(Gtk.Align.CENTER)
    b.set_vexpand(True)
    b.set_hexpand(True)
    for text, cls in ((msg, "msg"), (sub, "hint")):
        w = lbl(text, cls, 0.5, wrap=True)
        w.set_justify(Gtk.Justification.CENTER)
        w.set_visible(bool(text))
        b.append(w)
    for a in actions:
        a.set_halign(Gtk.Align.CENTER)
        b.append(a)
    return b


def say_empty(b: Gtk.Box, msg: str, sub: str) -> None:
    """Set the two texts of an empty_note."""
    m = b.get_first_child()
    for w, text in ((m, msg), (m.get_next_sibling(), sub)):
        w.set_text(text)
        w.set_visible(bool(text))


def draw_progress(_area, cr, w: int, h: int, frac: float, rgba, empty=None) -> None:
    """Draw the theme's progress bar: slanted segments, lit up to `frac` (0 to 1).

    The others are drawn in `empty` (trough()), or in a faint `rgba` without it.
    """
    n, gap, cut = 16, 2.0, h * 0.36
    seg = (w - cut - gap * (n - 1)) / n
    for i in range(n):
        x = i * (seg + gap)
        if (i + 1) / n <= frac + 1e-6 or empty is None:
            cr.set_source_rgba(rgba.red, rgba.green, rgba.blue, 1.0 if (i + 1) / n <= frac + 1e-6 else 0.18)
        else:
            cr.set_source_rgba(empty.red, empty.green, empty.blue, 1.0)
        cr.move_to(x + cut, 0)
        cr.line_to(x + cut + seg, 0)
        cr.line_to(x + seg, h)
        cr.line_to(x, h)
        cr.close_path()
        cr.fill()


def cut_tip(w: Gtk.Widget, _x, _y, _kb, tip: Gtk.Tooltip, text: str) -> bool:
    """Show a tooltip with the whole text, unless the label already says it (in any case)."""
    label = w if isinstance(w, Gtk.Label) else w.get_child()
    if not text or not isinstance(label, Gtk.Label) or (
            not label.get_layout().is_ellipsized() and label.get_text().casefold() == text.casefold()):
        return False
    tip.set_text(text)
    return True


def cut_name(w: Gtk.Widget, name: Gtk.Label, text) -> None:
    """Give a tile, row or chip a tooltip of text(), only while its label is cut or says less.

    A tooltip text of its own comes first.
    """
    w.set_has_tooltip(True)
    w.connect("query-tooltip", lambda w, x, y, kb, tip: not w.get_tooltip_text() and cut_tip(name, x, y, kb, tip, text()))


# ───────────────────────────────────────────────────────────── tiles
class Tile(Gtk.Box):
    """A tile of the library: a picture, a name and a line of facts.

    The picture plays while hovered or picked. The import's progress and errors are drawn on it. It
    is exactly w x h (size), because FlowBox measures a row for the size it is given.
    """

    def __init__(self, key: str, kind: str, w: int = TILE_W, h: int = TILE_H):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.add_css_class("wm-tile")
        self.key, self.kind = key, kind
        self.pic = StripView(w, h, GLYPH.get(kind, ""))
        ov = Gtk.Overlay()
        ov.set_child(self.pic)
        self.badge = lbl("", "wm-badge")
        self.badge.set_halign(Gtk.Align.START)
        self.badge.set_valign(Gtk.Align.END)
        self.badge.set_visible(False)
        ov.add_overlay(self.badge)
        self.append(ov)
        self.prog = Gtk.DrawingArea(content_height=6)
        self.prog.add_css_class("wm-progress")
        self.prog.set_visible(False)
        self.frac = 0.0
        self.prog.set_valign(Gtk.Align.END)
        self.prog.set_draw_func(lambda a, cr, w, h: draw_progress(a, cr, w, h, self.frac, a.get_color(), trough()))
        ov.add_overlay(self.prog)                       # over the picture's lower edge, so all tiles are one height
        top = box(spacing=6)
        self.name = lbl("", "wm-tile-name", 0.0, ellipsize=True)
        self.on = lbl(GLYPH["check"], "wm-on")
        self.on.update_property([Gtk.AccessibleProperty.LABEL], ["on the wallpaper"])
        self.on.set_visible(False)
        cut_name(self, self.name, self.name.get_text)
        top.append(self.name)
        top.append(self.on)
        self.append(top)
        self.meta = lbl("", "wm-tile-meta", 0.0, ellipsize=True)
        self.append(self.meta)
        self.round = 12 if kind == "scene" else 14       # px of padding and border, both sides
        self.set_size_request(w + self.round, -1)
        self.set_hexpand(False)                          # the name's label expands inside it, not the tile
        self.set_halign(Gtk.Align.START)
        self.sig = None
        self.asked: tuple | None = None                  # the picture it has or waits for (Manager.picture_of)
        self.named: tuple | None = None                  # what `words` were made of
        self.words = ""                                  # what the search looks in, folded
        self.hover = False
        motion = Gtk.EventControllerMotion()
        motion.connect("enter", lambda *_: setattr(self, "hover", True))
        motion.connect("leave", lambda *_: setattr(self, "hover", False))
        self.add_controller(motion)

    def size(self, w: int, h: int) -> None:
        self.pic.set_size_request(w, h)
        self.set_size_request(w + self.round, -1)

    def fill(self, fam: str, var: str, meta: str, state: str = "ready", stage: str = "", p: float = 0.0,
             err: str = "", current: bool = False) -> None:
        sig = (fam, var, meta, state, stage, round(p, 2), err, current)
        if sig == self.sig:
            return
        self.sig = sig
        self.name.set_text(f"{fam}{SEP}{var}" if fam else var)
        self.on.set_visible(current)
        if state == "importing":
            words = {"copy": "COPYING", "probe": "READING", "proxy": "CONVERTING", "thumbs": "PREVIEWS",
                     "bake": "PREPARING"}.get(stage, "IMPORTING")
            pct = f" {round(p * 100)}%" if stage in ("proxy", "bake") else ""
            self.badge.set_visible(False)
            self.prog.set_visible(True)
            self.frac = p if stage in ("proxy", "bake") else {"copy": 0.05, "probe": 0.1, "thumbs": 0.95}.get(stage, 0.0)
            self.prog.queue_draw()
            self.meta.set_text(words + pct)
            self.meta.remove_css_class("bad")
        elif state in ("error", "missing"):
            self.badge.set_text("FAILED" if state == "error" else "MISSING")
            self.badge.add_css_class("bad")
            self.badge.set_visible(True)
            self.prog.set_visible(False)
            self.meta.set_text(err or meta)             # the whole reason is in the pane beside it
            (self.meta.add_css_class if err else self.meta.remove_css_class)("bad")
        else:
            self.badge.set_visible(False)
            self.prog.set_visible(False)
            self.meta.set_text(meta)
            self.meta.remove_css_class("bad")
        self.meta.set_visible(bool(self.meta.get_text()))   # a scene has none


class AddTile(Gtk.Box):
    """The last tile of VIDEOS and MODELS, which opens the file chooser."""

    def __init__(self, kind: str, w: int = TILE_W):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.add_css_class("wm-tile")
        self.key, self.kind = "+add", kind
        inner = box(True, 2, "wm-addtile")
        inner.set_size_request(w, 64)
        self.inner = inner
        inner.set_valign(Gtk.Align.START)
        g = lbl(GLYPH["add"], "glyph", 0.5)
        g.set_vexpand(True)
        g.set_valign(Gtk.Align.END)
        inner.append(g)
        w = lbl("ADD FILES…", "word", 0.5)
        w.set_vexpand(True)
        w.set_valign(Gtk.Align.START)
        inner.append(w)
        self.append(inner)
        self.set_hexpand(False)
        self.set_halign(Gtk.Align.START)
        self.hover = False

    def size(self, w: int, _h: int = 0) -> None:
        self.inner.set_size_request(w, 64)


# More words that the search finds an effect by: its technique's own name.
ALIASES = {"mosh": "datamosh", "slit": "slit-scan", "sort": "pixel-sort", "paint": "kuwahara oil brush", "react": "reaction-diffusion",
           "ferro": "ferrofluid", "trace": "graticule oscilloscope", "normals": "isophotes", "dither": "blue noise bayer ink",
           "scan": "lidar", "tube": "crt", "tunnel": "feedback echo", "plate": "emboss", "cells": "voronoi", "wax": "subsurface"}


class FxTile(Gtk.Button):
    """An effect in the picker: the picked clip or model drawn in it, and its name."""

    def __init__(self, lid: str, meta, on_pick):
        super().__init__()
        self.add_css_class("wm-fx-tile")
        self.lid = lid
        self.title = getattr(meta, "name", "") or labels.look_name(lid)
        music = getattr(meta, "param", lambda _n: None)("react") is not None
        self.words = " ".join((lid, self.title, str(getattr(meta, "group", "") or GROUP_OF.get(lid, "")),
                               getattr(meta, "about", ""), ALIASES.get(lid, ""), "music" if music else "")).lower()
        b = box(True, 0)
        # As wide as its column, at the shape of the renders.
        self.pic = StripView(FX_MIN - 12, 0, GLYPH["fx"], aspect=FX_ASPECT)
        self.pic.set_hexpand(True)
        b.append(self.pic)
        name = lbl(self.title.upper(), "wm-fx-name", 0.0, ellipsize=True)
        b.append(name)
        if getattr(meta, "error", ""):
            self.add_css_class("broken")
        cut_name(self, name, lambda: self.title)
        self.set_child(b)
        self.set_cursor_from_name("pointer")
        self.connect("clicked", lambda *_: on_pick(lid))
        self.usable = not getattr(meta, "error", "")
        self.update_property([Gtk.AccessibleProperty.LABEL],
                             [f"{labels.EFFECT} {self.title}" + (", can follow the music" if music else "")])

    def fail(self) -> None:
        """Show the empty box, and say in the tooltip that the effect can still be picked."""
        self.pic.fail()
        if self.usable:
            self.set_tooltip_text(f"{self.title}: no preview, but you can still pick it")
            self.update_property([Gtk.AccessibleProperty.DESCRIPTION], ["It has no preview, but you can still pick it."])
