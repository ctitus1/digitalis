"""The arrangement of the screens, drawn to scale: in SCREENS on the bar, and larger in its window, where they can be moved."""
from __future__ import annotations

from collections.abc import Callable

import gi
from gi.repository import Gdk, Gtk, Pango

from common import arrange
from common.labels import PANEL_MS, SEP

from .core import PALETTE, palette_mode
from .ui import hex_rgb, name_it

gi.require_version("PangoCairo", "1.0")
from gi.repository import PangoCairo  # noqa: E402

PULL = 14                # px on the map: this near, a dragged screen lines up
STEP = 10                # logical px that an arrow key moves a screen
EDGE = 3                 # px between two screens on the map
BESIDE_W, BESIDE_H = 176, 52     # px: a screen without a place of its own, in the window


def shows(rows: list[dict], v: dict) -> str:
    """Return the key of the screen whose picture these settings show, or "" for one of its own."""
    key = v["as"][7:] if v["as"].startswith("mirror:") else ""
    return key if any(r["key"] == key for r in rows) else ""


class ScreenMap(Gtk.DrawingArea):
    """A picture of the screens. With `move`, each can be dragged, and moved with the arrow keys.

    Then the ones that mirror another or are off stand below the rest, to be picked like them. Without
    it, a mirror is a second sheet behind the screen it shows.

    `pick` gets the key of a screen that is pressed. `move` gets the new places, all of them.
    """

    def __init__(self, height: int, pick: Callable[[str], None] | None = None,
                 move: Callable[[dict[str, arrange.Rect]], None] | None = None):
        super().__init__(content_height=height, hexpand=True, accessible_role=Gtk.AccessibleRole.IMG)
        self.add_css_class("screens-map")
        name_it(self, "Arrangement of the screens")
        self.pick, self.move = pick, move
        self.rows: list[dict] = []
        self.now: dict[str, dict] = {}                  # each screen's settings as they are to be drawn
        self.rects: dict[str, arrange.Rect] = {}        # where each belongs, in logical px
        self.at: dict[str, tuple[float, ...]] = {}      # where each is drawn meanwhile
        self.start: dict[str, tuple[float, ...]] = {}
        self.beside: list[str] = []                     # the screens without a place of their own
        self.began = self.tick = 0
        self.picked = self.over = ""
        self.view = (1.0, 0.0, 0.0)                     # scale and offset. Kept during a drag
        self.held: tuple | None = None                  # (key, its rectangle at the start)
        self.set_draw_func(self.draw)
        if pick:
            motion = Gtk.EventControllerMotion()
            motion.connect("motion", lambda _c, x, y: self.hover(self.hit(x, y)))
            motion.connect("leave", lambda _c: self.hover(""))
            self.add_controller(motion)
            drag = Gtk.GestureDrag()
            drag.connect("drag-begin", self.grab_it)
            drag.connect("drag-update", self.drag)
            drag.connect("drag-end", self.drop)
            self.add_controller(drag)
        if move:
            self.set_focusable(True)
            self.connect("state-flags-changed", lambda *_: self.queue_draw())      # the focus ring
            keys = Gtk.EventControllerKey()
            keys.connect("key-pressed", self.key)
            self.add_controller(keys)

    # what it shows -----------------------------------------------------------------
    def show(self, rows: list[dict], now: dict[str, dict], picked: str = "") -> None:
        """Draw these screens with these settings, and slide each to its new place."""
        self.rows, self.now, self.picked = rows, now, picked
        if self.held:
            return
        lit = {r["key"]: now[r["key"]] for r in rows if not shows(rows, now[r["key"]]) and now[r["key"]]["as"] != "off"}
        self.beside = [r["key"] for r in rows if r["key"] not in lit] if self.move else []
        rects = arrange.arrange(lit)
        if rects != self.rects:
            known = set(self.rects) == set(rects) and self.get_mapped()
            self.start, self.rects = {k: self.at.get(k, r) for k, r in rects.items()}, rects
            self.at = dict(self.start if known else rects)
            if known and Gtk.Settings.get_default().get_property("gtk-enable-animations"):
                self.began = 0
                if not self.tick:
                    self.tick = self.add_tick_callback(self.slide)
            else:
                self.at = dict(rects)
        self.queue_draw()

    def slide(self, _w: Gtk.Widget, clock: Gdk.FrameClock) -> bool:
        t = clock.get_frame_time()
        self.began = self.began or t
        p = min(1.0, (t - self.began) / (PANEL_MS * 1000))
        ease = 1 - (1 - p) ** 3
        self.at = {k: tuple(a + (b - a) * ease for a, b in zip(self.start.get(k, r), r, strict=True)) for k, r in self.rects.items()}
        self.queue_draw()
        if p < 1:
            return True
        self.tick = 0
        return False

    def fit(self, w: int, h: int) -> None:
        """Set the scale at which all of it fits, in the middle, with room around for a drop."""
        if self.held or not self.at:
            return
        pad = min(40, w // 10) if self.move else 6
        h -= (BESIDE_H + 12) * bool(self.beside)
        x0, y0 = min(r[0] for r in self.at.values()), min(r[1] for r in self.at.values())
        x1, y1 = max(r[0] + r[2] for r in self.at.values()), max(r[1] + r[3] for r in self.at.values())
        # One screen alone isn't drawn as large as the map: a second one comes beside it.
        k = min((w - 2 * pad) / (x1 - x0), (h - 2 * pad) / (y1 - y0), h * 0.62 / min(r[3] for r in self.at.values()) if self.move else 9)
        self.view = (k, (w - (x1 - x0) * k) / 2 - x0 * k, (h - (y1 - y0) * k) / 2 - y0 * k)

    def draw(self, _a: Gtk.DrawingArea, cr, w: int, h: int) -> None:
        self.fit(w, h)
        c = palette_mode()
        k, ox, oy = self.view
        order = sorted(self.at, key=lambda key: (self.held is not None and key == self.held[0], key == self.picked))
        for key in order:
            row = next((r for r in self.rows if r["key"] == key), None)
            if row is None:
                continue
            x, y, rw, rh = (v * k for v in self.at[key])
            box = (round(x + ox) + EDGE / 2, round(y + oy) + EDGE / 2, round(rw) - EDGE, round(rh) - EDGE)
            copies = [] if self.move else [r for r in self.rows if shows(self.rows, self.now[r["key"]]) == key]
            for i in range(len(copies), 0, -1):          # a mirror shows as a second sheet behind
                off = i * 4
                cr.rectangle(box[0] + off + .5, box[1] + off + .5, box[2] - 1, box[3] - 1)
                cr.set_source_rgb(*hex_rgb(c.get("surface", "#262322")))
                cr.fill_preserve()
                cr.set_source_rgb(*hex_rgb(c.get("border_strong", "#4a4644")))
                cr.set_line_width(1)
                cr.stroke()
            self.screen(cr, box, c, row, [f"+ {r['name']}" for r in copies])
        for key, box in self.beside_boxes(w, h).items():
            row, of = next(r for r in self.rows if r["key"] == key), shows(self.rows, self.now[key])
            self.screen(cr, box, c, row, ["shows " + next(r["name"] for r in self.rows if r["key"] == of) if of else "off"])

    def beside_boxes(self, w: int, h: int) -> dict[str, tuple[float, ...]]:
        """Return where each screen without a place of its own is drawn: in a row along the bottom."""
        n = len(self.beside)
        wide = min(BESIDE_W, (w - 28) // max(1, n) - 8)
        left = (w - n * (wide + 8) + 8) // 2
        return {k: (left + i * (wide + 8), h - BESIDE_H - 12, wide, BESIDE_H) for i, k in enumerate(self.beside)}

    def screen(self, cr, box: tuple, c: dict, row: dict, more: list[str]) -> None:
        x, y, w, h = box
        on, over = row["key"] == self.picked, row["key"] == self.over
        cr.rectangle(x + .5, y + .5, w - 1, h - 1)
        cr.set_source_rgb(*hex_rgb(c.get("primary_soft" if on else "active" if over else "overlay", "#332f2d")))
        cr.fill_preserve()
        cr.set_source_rgb(*hex_rgb(c.get("primary" if on else "border_strong", "#4a4644")))
        cr.set_line_width(1)
        cr.stroke()
        # The bar, along the screen's top edge as it hangs.
        cr.rectangle(x + 1, y + 1, w - 2, 3)
        cr.set_source_rgb(*hex_rgb(c.get("primary_fill" if on else "border_strong", "#4a4644")))
        cr.fill()
        if on and self.move and self.has_visible_focus():
            cr.rectangle(x - 2.5, y - 2.5, w + 5, h + 5)
            cr.set_source_rgb(*hex_rgb(c.get("border_focus", "#888888")))
            cr.stroke()
        v = self.now[row["key"]]
        rw, rh, hz = arrange.mode(v["res"])
        big = bool(self.move)
        lines = [(row["name"], "fg" if not on else "primary_text", 13 if big else 11, True)]
        lines += [(text, "fg_dim", 11 if big else 10, False) for text in more]
        if rw and big and row["key"] not in self.beside:
            lines.append((f"{rw} × {rh}" + (f"{SEP}{hz:.0f} Hz" if hz else ""), "fg_dim", 11, False))
        made, fonts = [], PALETTE.get().get("fonts") or {}
        for text, colour, px, bold in lines:
            lay = self.create_pango_layout(text)
            f = Pango.FontDescription()
            f.set_family(fonts.get("ui" if bold else "mono", "sans"))
            f.set_weight(Pango.Weight.SEMIBOLD if bold else Pango.Weight.NORMAL)
            f.set_absolute_size(px * Pango.SCALE)
            lay.set_font_description(f)
            if colour == "fg_dim" and SEP in text and lay.get_pixel_size()[0] > w - 12:       # the size alone, and not half a rate
                lay.set_text(text.partition(SEP)[0], -1)
            lay.set_width(max(1, int(w - 12)) * Pango.SCALE)
            lay.set_ellipsize(Pango.EllipsizeMode.END)
            lay.set_alignment(Pango.Alignment.CENTER)
            made.append((lay, lay.get_pixel_size()[1], colour))
        while made and sum(m[1] for m in made) + 3 * (len(made) - 1) > h - 10:
            made.pop()
        ty = y + (h - sum(m[1] for m in made) - 3 * (len(made) - 1)) / 2 + 1
        for lay, lh, colour in made:
            cr.set_source_rgb(*hex_rgb(c.get(colour, "#cccccc")))
            cr.move_to(x + 6, round(ty))
            PangoCairo.show_layout(cr, lay)
            ty += lh + 3

    # the pointer and the keys --------------------------------------------------------
    def hit(self, x: float, y: float) -> str:
        self.fit(self.get_width(), self.get_height())     # a press can come before the next frame
        for key, (bx, by, bw, bh) in self.beside_boxes(self.get_width(), self.get_height()).items():
            if bx <= x < bx + bw and by <= y < by + bh:
                return key
        k, ox, oy = self.view
        inside = [key for key, r in self.at.items() if r[0] <= (x - ox) / k < r[0] + r[2] and r[1] <= (y - oy) / k < r[1] + r[3]]
        return self.picked if self.picked in inside else inside[0] if inside else ""

    def hover(self, key: str) -> None:
        if key != self.over and not self.held:
            self.over = key
            self.set_cursor_from_name(("grab" if self.move and len(self.rects) > 1 and key in self.rects else "pointer") if key else None)
            self.queue_draw()

    def grab_it(self, _g: Gtk.GestureDrag, x: float, y: float) -> None:
        if key := self.hit(x, y):
            self.picked = key
            self.pick(key)
            if self.move and len(self.rects) > 1 and key in self.rects:
                self.held = (key, self.rects[key])
                self.set_cursor_from_name("grabbing")
        if self.move:
            self.grab_focus()

    def drag(self, _g: Gtk.GestureDrag, dx: float, dy: float) -> None:
        if self.held:
            key, r = self.held
            k = self.view[0]
            self.at[key] = (r[0] + dx / k, r[1] + dy / k, r[2], r[3])
            self.queue_draw()

    def drop(self, _g: Gtk.GestureDrag, dx: float, dy: float) -> None:
        if not self.held:
            return
        (key, r), self.held = self.held, None
        self.set_cursor_from_name("grab")
        if abs(dx) + abs(dy) < 4:                        # a click
            self.at[key] = r
            self.queue_draw()
            return
        k = self.view[0]
        self.put(key, (round(r[0] + dx / k), round(r[1] + dy / k), r[2], r[3]), round(PULL / k))

    def put(self, key: str, r: arrange.Rect, pull: int = 0) -> None:
        others = {o: x for o, x in self.rects.items() if o != key}
        spot = arrange.snap(r, others.values(), pull)
        self.move(arrange.settle({**self.rects, key: spot}, key))

    def key(self, _c: Gtk.EventControllerKey, val: int, _code: int, mods: Gdk.ModifierType) -> bool:
        if mods & Gdk.ModifierType.CONTROL_MASK:          # Ctrl+Enter is APPLY
            return False
        if val in (Gdk.KEY_space, Gdk.KEY_Return, Gdk.KEY_KP_Enter) and len(self.rows) > 1:
            keys = [r["key"] for r in self.rows]
            self.pick(keys[(keys.index(self.picked) + 1) % len(keys)] if self.picked in keys else keys[0])
            return True
        step = {Gdk.KEY_Left: (-1, 0), Gdk.KEY_Right: (1, 0), Gdk.KEY_Up: (0, -1), Gdk.KEY_Down: (0, 1)}.get(val)
        r = self.rects.get(self.picked)
        if step is None or r is None or len(self.rects) < 2:
            return False
        if mods & Gdk.ModifierType.SHIFT_MASK:            # to the other side of its neighbour
            far = 100_000
            self.put(self.picked, (r[0] + step[0] * far, r[1] + step[1] * far, r[2], r[3]) if step[0] else (r[0], r[1] + step[1] * far, r[2], r[3]), far * 2)
            return True
        self.put(self.picked, (r[0] + step[0] * STEP, r[1] + step[1] * STEP, r[2], r[3]))
        return True
