"""How the overview is drawn: the cards, the strip of workspaces, the search line and the hints.

overview.py says what they do, cards.py where they are.
"""
from __future__ import annotations

import math
from typing import TYPE_CHECKING

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Gsk", "4.0")
gi.require_version("Graphene", "1.0")
from gi.repository import Gdk, Gio, GLib, Graphene, Gsk, Gtk, Pango  # noqa: E402

try:                                    # GLib 2.80 moved Gio's Unix parts here; the old names warn
    gi.require_version("GioUnix", "2.0")
    from gi.repository import GioUnix  # noqa: E402
    DesktopAppInfo = GioUnix.DesktopAppInfo
except (ValueError, ImportError):
    DesktopAppInfo = Gio.DesktopAppInfo

from common.paint import rect, rgba  # noqa: E402
from cards import DESK_GAP, EDGE_X, HINTS, TOP, Card, Desk, now  # noqa: E402

if TYPE_CHECKING:
    from overview import Overview

LIFT, RING = 3, 3                         # px the lit card grows on each side; gap to its frame
TAN20 = math.tan(math.radians(20))        # the 20° cut of every tab


def face(family: str, style: str) -> str:
    """Return a Pango font string, with a comma after the family.

    Without the comma, Pango reads "Barlow Semi Condensed SemiBold" as the family "Barlow Semi",
    which isn't installed, and draws in the fallback font.
    """
    return f"{family}, {style}"


def mix(a: str | None, b: str | None, k: float, alpha: float = 1.0) -> Gdk.RGBA:
    """Return colour a, moved by the share k towards b, with the opacity alpha."""
    ca, cb = rgba(a), rgba(b)
    k = max(0.0, min(1.0, k))
    ca.red, ca.green, ca.blue = (ca.red + (cb.red - ca.red) * k, ca.green + (cb.green - ca.green) * k,
                                 ca.blue + (cb.blue - ca.blue) * k)
    ca.alpha = max(0.0, min(1.0, alpha))
    return ca


def rrect(x: float, y: float, w: float, h: float, r: float) -> Gsk.RoundedRect:
    # Return rr itself. init_from_rect() returns a struct that rr owns: once rr is gone, that is
    # garbage, and a clip made from it hides everything.
    rr = Gsk.RoundedRect()
    rr.init_from_rect(rect(x, y, w, h), r)
    return rr


class Spoken(Gtk.Widget):
    """A card or a tile for screen readers. It has a place, a name and the focus, and draws nothing."""

    def __init__(self, role: Gtk.AccessibleRole):
        super().__init__(accessible_role=role, focusable=True, can_target=False)
        self.name = ""

    def call(self, name: str) -> None:
        if name != self.name:
            self.name = name
            self.update_property([Gtk.AccessibleProperty.LABEL], [name])


class View(Gtk.Widget):
    def __init__(self, app: "Overview"):
        super().__init__()
        self.app = app
        self.set_focusable(True)                # it has the focus while no card or tile is lit
        # Never drawn: do_snapshot() doesn't ask its children. See speak().
        self.lists = []
        for name in ("Windows", "Workspaces"):
            box = Gtk.Fixed(accessible_role=Gtk.AccessibleRole.LIST, can_target=False)
            box.update_property([Gtk.AccessibleProperty.LABEL], [name])
            box.set_parent(self)
            self.lists.append(box)
        self.spoken: dict = {}                  # Card or Desk -> its Spoken
        self.speak_src = 0
        self.announced = ""
        self.layouts: dict = {}
        self.icon_cache: dict = {}
        self.warming: list[str] = []
        self.warm_src = 0
        # Icons from before the user changed the icon theme. They are drawn until warm() has looked
        # them up again, so that no frame is without. A mode doesn't change it: env.steady_icons().
        self.stale: dict = {}
        Gtk.IconTheme.get_for_display(Gdk.Display.get_default()).connect("changed", self.icons_changed)

    def do_size_allocate(self, w: int, h: int, _baseline: int) -> None:
        for box in self.lists:
            box.measure(Gtk.Orientation.HORIZONTAL, -1)     # GTK warns about an allocation without it
            box.allocate(w, h, -1, None)

    def speak_soon(self) -> None:
        if not self.speak_src:
            self.speak_src = GLib.idle_add(self.speak, priority=GLib.PRIORITY_LOW)

    def speak(self) -> bool:
        """Keep what a screen reader finds in step: a list of the windows and one of the workspaces.

        The lit card or tile has GTK's focus, so its name is read out.
        """
        app, self.speak_src = self.app, 0
        there = {}
        if app.state == "open":
            for c in app.visible_cards():
                where = f", {c.ws_label.capitalize() if c.ws < 0 else f'workspace {c.ws}'}" if app.filter or c.ws != app.view_ws else ""
                there[c] = (0, c.title + where, c.t)
            for d in app.desks:
                n = len(app.desk_cards(d.ws))
                there[d] = (1, "New workspace" if d.new else f"{d.label.capitalize()}{f' on {d.on}' if d.on else ''}, "
                                                             f"{n or 'no'} window{'s' * (n != 1)}", d.pos.b)
        lit = app.dsel or app.sel
        if lit not in there:
            self.grab_focus()                   # before its child goes: the window would get no keys
        for k in [k for k in self.spoken if k not in there]:
            self.lists[isinstance(k, Desk)].remove(self.spoken.pop(k))
        for k, (which, name, r) in there.items():
            x, y, w, h = r or (0, 0, 0, 0)
            it = self.spoken.get(k)
            if it is None:
                it = self.spoken[k] = Spoken(Gtk.AccessibleRole.LIST_ITEM)
                self.lists[which].put(it, x, y)
            else:
                self.lists[which].move(it, x, y)
            it.set_size_request(int(w), int(h))
            it.call(name)
        if lit in there and not self.spoken[lit].has_focus():
            self.spoken[lit].grab_focus()
        say = ". ".join(filter(None, app.empty_txt)) if there and app.empt.b else ""
        if say != self.announced:
            self.announced = say
            if say:
                self.announce(say, Gtk.AccessibleAnnouncementPriority.MEDIUM)
        return False

    def icons_changed(self, _theme) -> None:
        self.stale = {**self.stale, **self.icon_cache}
        self.icon_cache.clear()
        self.warm(list(self.stale))

    def layout(self, txt: str, font: str, width: float = 0, spacing: float = 0, start: bool = False) -> tuple:
        """Return txt laid out on one line, as (layout, width, height). The result is cached.

        Text beyond `width` is cut with an ellipsis at the end, or at the start with `start`.
        """
        key = (txt, font, int(width), spacing, start)
        if key not in self.layouts:
            lay = self.create_pango_layout(txt)
            lay.set_font_description(Pango.FontDescription.from_string(font))
            lay.set_single_paragraph_mode(True)
            if width:
                lay.set_width(int(width) * Pango.SCALE)
                lay.set_ellipsize(Pango.EllipsizeMode.START if start else Pango.EllipsizeMode.END)
                # Right-to-left text would start at the far end of the width, away from its icon.
                # Pango swaps LEFT and RIGHT for it.
                if Pango.find_base_dir(txt, -1) == Pango.Direction.RTL:
                    lay.set_alignment(Pango.Alignment.RIGHT)
            if spacing:
                al = Pango.AttrList()
                al.insert(Pango.attr_letter_spacing_new(int(spacing * Pango.SCALE)))
                lay.set_attributes(al)
            ext = lay.get_pixel_extents()[1]
            if len(self.layouts) > 256:
                self.layouts.clear()
            self.layouts[key] = (lay, ext.width, ext.height)
        return self.layouts[key]

    def text(self, s: Gtk.Snapshot, lay, x: float, y: float, color: Gdk.RGBA) -> None:
        s.save()
        s.translate(Graphene.Point().init(x, y))
        s.append_layout(lay, color)
        s.restore()

    def icon(self, cls: str):
        """Return the app's icon from its desktop file or the icon theme, or None.

        This can take long. While drawing, use icon_ready().
        """
        if cls in self.icon_cache:
            return self.icon_cache[cls]
        theme = Gtk.IconTheme.get_for_display(self.get_display())
        gicon = None
        names = [cls, cls.lower(), cls.split(".")[-1].lower()]
        if cls == "digitalis.wallpaper":           # the wallpaper manager; the others are terminals
            names.insert(0, "preferences-desktop-wallpaper")
        elif cls == "digitalis.screens":
            names.insert(0, "video-display")
        elif cls.startswith("digitalis."):
            names.insert(0, "com.mitchellh.ghostty")
        for name in names:
            try:
                info = DesktopAppInfo.new(f"{name}.desktop")
            except TypeError:
                info = None
            if info and info.get_icon():
                gicon = info.get_icon()
                break
        if gicon is None:
            for hits in DesktopAppInfo.search(cls) or []:
                for did in hits:
                    info = DesktopAppInfo.new(did)
                    if info and info.get_icon() and cls.lower() in (info.get_startup_wm_class() or did).lower():
                        gicon = info.get_icon()
                        break
                if gicon:
                    break
        # Without an icon of its own, an app gets the generic one that app lists show.
        names += [n for n in ("application-x-executable", "application-default-icon") if gicon is None]
        paint = None
        try:
            if gicon is not None:
                paint = theme.lookup_by_gicon(gicon, 32, 2, Gtk.TextDirection.NONE, 0)
            elif any(theme.has_icon(n) for n in names):
                paint = theme.lookup_icon(next(n for n in names if theme.has_icon(n)), None, 32, 2,
                                          Gtk.TextDirection.NONE, 0)
        except (TypeError, GLib.Error):
            paint = None
        self.icon_cache[cls] = paint
        return paint

    def icon_ready(self, cls: str):
        """Return the icon if it has been looked up. If not, have it done from idle.

        For now, return the one from before a change of theme, or None. The first lookups read
        the desktop files and the icon theme, about 130 ms for a few apps. No frame can wait for
        that.
        """
        if cls in self.icon_cache:
            return self.icon_cache[cls]
        self.warm([cls])
        return self.stale.get(cls)

    def warm(self, classes) -> None:
        """Look up these apps' icons ahead of the frames that draw them, one for each idle turn.

        Pictures that arrive go first, because the opening waits for them.
        """
        for cls in classes:
            if cls not in self.icon_cache and cls not in self.warming:
                self.warming.append(cls)
        if self.warming and not self.warm_src:
            self.warm_src = GLib.idle_add(self.warm_one, priority=GLib.PRIORITY_LOW)

    def warm_one(self) -> bool:
        if self.warming:
            self.icon(self.warming.pop(0))
            self.queue_draw()
        if self.warming:
            return True
        self.warm_src = 0
        return False

    @staticmethod
    def cover(s: Gtk.Snapshot, tex: Gdk.Texture, flip: bool, ground: str | None, x: float, y: float, w: float, h: float,
              a: float) -> None:
        """Draw a texture over the whole rectangle in its own shape, with the overflow cut off.

        A picture from before a resize is then cropped, never stretched. With `ground`, nothing in it
        is darker than that colour, so what a terminal hasn't drawn looks like its empty lines.
        """
        tw, th = max(tex.get_width(), 1), max(tex.get_height(), 1)
        k = max(w / tw, h / th)
        dw, dh = tw * k, th * k
        cut = dw - w > .5 or dh - h > .5          # usually the same shape: no clip
        if cut:
            s.push_clip(rect(x, y, w, h))
        if a < .999:
            s.push_opacity(a)
        if ground:
            s.push_blend(Gsk.BlendMode.LIGHTEN)
            s.append_color(rgba(ground), rect(x, y, w, h))
            s.pop()
        if flip:
            s.save()
            s.translate(Graphene.Point().init(0, 2 * y + h))
            s.scale(1, -1)
        s.append_scaled_texture(tex, Gsk.ScalingFilter.TRILINEAR, rect(x + (w - dw) / 2, y + (h - dh) / 2, dw, dh))
        if flip:
            s.restore()
        if ground:
            s.pop()
        if a < .999:
            s.pop()
        if cut:
            s.pop()

    def picture(self, s: Gtk.Snapshot, c: Card, x: float, y: float, w: float, h: float) -> None:
        """Draw the card's picture. One taken again after a resize fades in over the first."""
        if c.old is not None and c.pic_a < .999:
            self.cover(s, *c.old, x, y, w, h, 1.0)
        if c.pic_a > .004:
            self.cover(s, c.tex, c.flip, c.ground, x, y, w, h, c.pic_a)

    def body(self, s: Gtk.Snapshot, c: Card, x: float, y: float, w: float, h: float, p: dict,
             fill: float = 1.0) -> None:
        """Draw a card's face: its picture, or its app's icon until the picture comes.

        `fill` is the opacity of the card's own colour underneath. It follows the backdrop. On the
        first and last frames, a see-through window then shows what is behind it, as the real one
        does.
        """
        s.push_rounded_clip(rrect(x, y, w, h, 3))
        if fill > .002:
            s.append_color(rgba(p["bg_alt"], fill), rect(x, y, w, h))
        # No icon under a finished picture, or under the last one while the next fades in.
        # Nor right after the opening: it would only flash up before a late picture.
        ic = self.icon_ready(c.cls) if (c.tex is None or (c.pic_a < .999 and c.old is None)) and now() >= c.icon_at else None
        if ic is not None:
            z = min(64, w * .3, h * .3)
            s.save()
            s.translate(Graphene.Point().init(x + (w - z) / 2, y + (h - z) / 2))
            ic.snapshot(s, z, z)
            s.restore()
        if c.tex is not None:
            self.picture(s, c, x, y, w, h)
            veil = c.veil.at(now())
            if veil > .002:
                s.append_color(rgba(p["bg"], veil), rect(x, y, w, h))
        s.pop()

    @staticmethod
    def outline(s: Gtk.Snapshot, x: float, y: float, w: float, h: float, t: float, c: Gdk.RGBA, r: float = 0) -> None:
        """Draw a frame of thickness t just inside the rectangle, with corners of radius r."""
        s.append_border(rrect(x, y, w, h, r), [t, t, t, t], [c, c, c, c])

    @staticmethod
    def tab(s: Gtk.Snapshot, x: float, y: float, w: float, h: float, c: Gdk.RGBA) -> float:
        """Draw the slanted tab of the panels, cut at 20° on the right.

        Return how far the cut reaches past w.
        """
        sl = h * TAN20
        pb = Gsk.PathBuilder.new()
        pb.move_to(x, y)
        pb.line_to(x + w + sl, y)
        pb.line_to(x + w, y + h)
        pb.line_to(x, y + h)
        pb.close()
        s.append_fill(pb.to_path(), Gsk.FillRule.WINDING, c)
        return sl

    def hint_line(self, s: Gtk.Snapshot, p: dict, entries: tuple, W: float, mid: float, a: float) -> None:
        """Draw the hints, each a key in a chip and its word, centred on W at the height `mid`.

        If they don't fit, those with the highest rank are left out first.
        """
        kf, wf = face(p["mono"], "7.125"), face(p["font"], "SemiBold 7.5")      # 9.5 and 10 px, as in the menus
        pad, gap, between, ch = 5, 6, 16, 16

        def measure(es: list) -> list:
            out, x = [], 0.0
            for key, word, _rank in es:
                kl = self.layout(key, kf)
                wl = self.layout(word, wf, spacing=1.5)
                kw = kl[1] + 2 * pad
                out.append((x, kl, kw, wl))
                x += kw + gap + wl[1] + between
            return out + [x - between]

        es = list(entries)
        placed = measure(es)
        while placed[-1] > W - 2 * EDGE_X and len(es) > 1:
            es.remove(max(es, key=lambda e: e[2]))
            placed = measure(es)
        x0 = (W - placed[-1]) / 2
        for x, kl, kw, wl in placed[:-1]:
            x += x0
            self.outline(s, x, mid - ch / 2, kw, ch, 1, rgba(p["border_strong"], a), 2)
            self.text(s, kl[0], x + pad, mid - kl[2] / 2, rgba(p["fg_dim"], a))
            # As on the capture toolbar and in the menus: muted is only for what is off.
            self.text(s, wl[0], x + kw + gap, mid - wl[2] / 2, rgba(p["fg_dim"], a))

    def strip(self, s: Gtk.Snapshot, p: dict, lab: float) -> None:
        """Draw the workspaces along the bottom, each as a miniature of its windows.

        The one on the screen is underlined. The name of the one in the grid is bright. The one
        under the pointer or the keys has the accent frame.
        """
        app = self.app
        acc, disp, ui = p["primary"], p["font"], p["ui"]
        tgt = app.drag["target"] if app.drag else None
        font = face(disp, "SemiBold 8.25")             # 11 px, a label as in the panels
        # Full names only if every tile has room for its own. Otherwise numbers on all of them.
        room = app.desks[0].pos.b[2] + DESK_GAP - 12      # where the tiles are going: no flip on the way
        short = max((self.layout(d.label, font, spacing=2)[1] for d in app.desks if not d.new), default=0) > room
        s.push_opacity(lab)
        rise = 10 * (1 - lab)
        tile_w = app.desks[0].pos.b[2]
        for d in app.desks_out + app.desks:
            x, y, w, h = d.r
            if w < 7:                          # it just joined: too thin for its 3 px corners
                continue
            y += rise
            viewing = not d.new and not app.filter and d.ws == app.view_ws
            s.push_rounded_clip(rrect(x, y, w, h, 3))
            s.append_color(rgba(p["bg_alt"], .97), rect(x, y, w, h))
            if d.new:
                pl, pw, ph = self.layout("+", face(ui, "Light 24"))
                self.text(s, pl, x + (w - pw) / 2, y + (h - ph) / 2, rgba(p["fg_dim"]))
            else:
                mx, my, mw, mh = d.screen
                sc = min(w / max(mw, 1), h / max(mh, 1))
                ox, oy = x + (w - mw * sc) / 2 - mx * sc, y + (h - mh * sc) / 2 - my * sc
                for c in app.desk_cards(d.ws):
                    rx, ry, rw, rh = c.real
                    wx, wy, ww, wh = ox + rx * sc, oy + ry * sc, max(1.0, rw * sc), max(1.0, rh * sc)
                    s.append_color(rgba(p["overlay"]), rect(wx, wy, ww, wh))
                    if c.tex is not None:
                        self.picture(s, c, wx, wy, ww, wh)
                    self.outline(s, wx, wy, ww, wh, 1, rgba(p["border"], .9))
            if d is tgt:
                # Dropping here moves the card in. The tint goes over the windows already there.
                s.append_color(rgba(p.get("primary_soft") or p["overlay"], .55 * d.hov), rect(x, y, w, h))
            s.pop()
            self.outline(s, x, y, w, h, 1, rgba(p["border"]), 3)
            if d.hov > .01:
                g = app.whole(RING)
                self.outline(s, x - g, y - g, w + 2 * g, h + 2 * g, 2, rgba(acc, .95 * d.hov), 3 + g)
            if d.current:
                s.append_color(rgba(acc), rect(x + w * .3, y + h + 5, w * .4, 2))
            if d.first and d.on:
                # Another screen's workspaces, with its name over them.
                sl, _w, sh = self.layout(d.on, face(p["mono"], "8.5"))
                self.text(s, sl, x, y - 8 - sh, rgba(p["fg_dim"]))
            if d is tgt:
                names = ("NEW WORKSPACE", "NEW") if d.new else (f"MOVE TO {d.short}", f"TO {d.short}")
            else:
                names = ("NEW", "NEW") if d.new else (d.label, d.short)
            label = names[1] if short or self.layout(names[0], font, spacing=2)[1] > room else names[0]
            ll, lw, lh = self.layout(label, font, spacing=2)
            grown = min(1.0, w / max(tile_w, 1.0)) ** 2     # a joining tile's name comes in as it grows
            # The name of the drop target is in primary_text, because primary is for lines.
            self.text(s, ll, x + (w - lw) / 2, y + h + 10,
                      rgba(p["primary_text"] if d is tgt else p["fg"] if viewing else p["fg_dim"], grown))
        s.pop()

    def do_snapshot(self, s: Gtk.Snapshot) -> None:
        app = self.app
        p = app.pal
        W, H = self.get_width(), self.get_height()
        bg = app.bg
        if bg > .002:
            s.append_color(rgba(p["bg"], .985 * bg), rect(0, 0, W, H))
        lab = app.lab
        ui, disp = p["ui"], p["font"]
        acc = p["primary"]
        sel = app.sel if app.dsel is None else None     # no card is lit while the keys are on the strip
        shadow = p.get("shadow") or "#000000"           # the menu card's shadow (menu.css)
        if lab > .01 and app.desks and app.mon:
            self.strip(s, p, lab)
        drag = app.drag
        dc = drag["card"] if drag else None
        tgt = drag["target"] if drag else None
        for c in app.draw_order():
            if c.r is None or c.a < .004:
                continue
            if c is dc:
                # the slot it was lifted from
                if c.t is not None and lab > .01:
                    sx, sy, sw, sh = c.t
                    s.append_color(rgba(p["bg_alt"], .45 * lab), rect(sx, sy, sw, sh))
                    self.outline(s, sx, sy, sw, sh, 1, rgba(p["border_strong"], .7 * lab), 3)
                continue
            x0, y0, w0, h0 = c.r
            a = c.a * c.d                  # a closed one fades from where dim left it
            # Every card has a soft shadow. The lit one lifts by the same few pixels at any size, so
            # that its frame never reaches the title.
            x, y, w, h = app.lifted(c)
            if lab > .01:
                s.append_outset_shadow(rrect(x, y, w, h, 3), rgba(shadow, (.30 + .25 * c.hov) * a * lab),
                                       0, 3 + 6 * c.hov, 0, 12 + 16 * c.hov)
            if c.hov > .01 and lab > .01:
                # lit: an accent frame just outside the picture
                g = app.whole(RING)
                self.outline(s, x - g, y - g, w + 2 * g, h + 2 * g, 2, rgba(acc, .95 * c.hov * lab * a), 3 + g)
            if a < .999:
                s.push_opacity(a)
            self.body(s, c, x, y, w, h, p, bg)
            if lab > .01:
                # a hairline frame, fading in with the grid
                self.outline(s, x, y, w, h, 1, rgba(p["border_strong"], lab * .9), 3)
                if c is tgt:
                    # Dropping here swaps the two. SWAP stands at the top, because the card in hand
                    # covers the middle.
                    s.push_rounded_clip(rrect(x, y, w, h, 3))
                    s.append_color(rgba(p.get("primary_soft") or p["overlay"], .45 * c.hov), rect(x, y, w, h))
                    s.pop()
                    sl, sw, sh = self.layout("SWAP", face(disp, "SemiBold 8.625"), spacing=3)
                    bw, bh = sw + 28, 28
                    cut = bh * TAN20
                    bx, by = x + (w - bw - cut) / 2, y + 16
                    self.tab(s, bx, by, bw, bh, rgba(p["primary_fill"], c.hov))
                    self.text(s, sl, bx + 14 + cut / 2, by + (bh - sh) / 2, rgba(p["on_primary"], c.hov))
                # the close button (shown on the lit card): a small square, two strokes
                if c is sel and c.hov > .05 and app.pointer and drag is None:
                    bx, by, bs = app.close_box(c)
                    hot = app.hot                  # the pointer is on it
                    ba = c.hov * lab
                    s.push_rounded_clip(rrect(bx, by, bs, bs, 3))
                    s.append_color(mix(p["overlay"], p["primary_fill"], hot, .96 * ba), rect(bx, by, bs, bs))
                    s.pop()
                    self.outline(s, bx, by, bs, bs, 1, mix(p["border_strong"], acc, hot, ba), 3)
                    s.save()
                    s.translate(Graphene.Point().init(bx + bs / 2, by + bs / 2))
                    s.rotate(45)
                    ink = mix(p["fg"], p["on_primary"], hot, ba)
                    s.append_color(ink, rect(-5.5, -.75, 11, 1.5))
                    s.append_color(ink, rect(-.75, -5.5, 1.5, 11))
                    s.restore()
            if lab > .01 and c.t is not None and not c.slot:
                if c is sel:
                    # Too many cards for titles: the lit one's, under them all.
                    tl, tw, th = self.layout(c.title, face(ui, "Medium 9.75"), min(W - 2 * EDGE_X, 700))
                    self.text(s, tl, (W - tw) / 2, H - app.grid_bottom + 3, rgba(p["fg"], lab * a))
            elif lab > .01:
                # The label, placed by the card at rest and not as it lifts: the workspace if the
                # grid mixes them, the icon and the title.
                ly = y0 + h0 + 13               # clear of the frame at full lift
                tx = x0
                if app.filter or c.ws != app.view_ws:
                    wl, ww, wh = self.layout(c.ws_label, face(disp, "SemiBold 8.25"), spacing=1.5)
                    chip_w = max(18, ww + 10)
                    s.append_color(rgba(p["bg_alt"], lab), rect(tx, ly, chip_w, 18))
                    self.outline(s, tx, ly, chip_w, 18, 1, rgba(p["border"], lab * .9), 2)
                    self.text(s, wl, tx + (chip_w - ww) / 2, ly + (18 - wh) / 2, rgba(p["fg_dim"], lab))
                    tx += chip_w + 8
                ic = self.icon_ready(c.cls)
                if ic is not None:
                    s.save()
                    s.translate(Graphene.Point().init(tx, ly + 1))
                    ic.snapshot(s, 16, 16)
                    s.restore()
                    tx += 22
                # Lay the title out for the width that the card is going to. That's one layout for
                # the card, not one for each frame of its flight.
                room = (max(c.t[2], c.slot) if c.t is not None else w0) - (tx - x0)
                if room > 24:
                    # One weight for all: a bolder title on the lit card would jump wider.
                    tl, tw, th = self.layout(c.title, face(ui, "Medium 9.75"), room)      # 13 px, as in a title bar
                    self.text(s, tl, tx, ly + (18 - th) / 2, mix(p["fg_dim"], p["fg"], c.hov, lab))
            if a < .999:
                s.pop()
        if drag is not None:
            # the card in hand, over everything
            x, y, w, h = app.drag_rect(now())
            s.append_outset_shadow(rrect(x, y, w, h, 4), rgba(shadow, .55), 0, 14, 0, 34)
            s.push_opacity(.82 if tgt is not None else .97)       # translucent over a target
            self.body(s, dc, x, y, w, h, p)
            self.outline(s, x, y, w, h, 1, rgba(acc, .9), 3)
            s.pop()
        if lab > .01:
            fa = lab * app.fa
            if fa > .01 and app.typed:
                kl, kw, kh = self.layout("SEARCH", face(disp, "SemiBold 8.25"), spacing=2)
                # A long search is cut at its start, because its end is what was typed last.
                fl, fw, fh = self.layout(app.typed, face(ui, "Medium 10.5"), W - 2 * EDGE_X - kw - 38, start=True)
                bw = kw + fw + 38
                bx, by = (W - bw) / 2, 26
                s.append_color(rgba(p["bg_alt"], .95 * fa), rect(bx, by, bw, 32))
                s.append_color(rgba(acc, fa), rect(bx, by + 30, bw, 2))
                self.text(s, kl, bx + 12, by + (32 - kh) / 2, rgba(p["fg_dim"], fa))
                self.text(s, fl, bx + 26 + kw, by + (32 - fh) / 2, rgba(p["fg"], fa))
            ea = lab * app.ea
            if ea > .01:
                # The same style as an empty menu (menu.css .menu-empty).
                mid = (TOP + H - app.grid_bottom) / 2
                for txt, font, ink, y in ((app.empty_txt[0], face(ui, "10.125"), "fg", mid - 20), (app.empty_txt[1], face(ui, "9"), "fg_dim", mid + 4)):
                    el, ew, _h = self.layout(txt, font)
                    self.text(s, el, (W - ew) / 2, y, rgba(p[ink], ea))
            # One hint line at a time: one fades out, then the next fades in.
            if app.hints_was is not None and app.ha < .5:
                self.hint_line(s, p, app.hints_was, W, H - HINTS / 2, lab * (1 - 2 * app.ha))
            else:
                self.hint_line(s, p, app.hints, W, H - HINTS / 2, lab * (2 * app.ha - 1 if app.hints_was is not None else app.ha))
