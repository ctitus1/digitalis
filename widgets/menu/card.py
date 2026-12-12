"""The menu card: one look and one set of keys for every menu (templates/menu.css).

A graphite card on a lightly dimmed screen: the mode's slanted tab and a mono status in the head, a
search line, rows under section headings (a glyph or an icon, the label, and on the right key caps,
a note or a tag), and a foot with where you are and the keys that work. widgets/menu/menu.py shows
it for the launcher, the CLI's menus, the clipboard and the emoji picker; widgets/keys/keys.py for
the cheat sheet when that runs on its own.

Keys, the same everywhere: type to filter, Up / Down (wrapping), PgUp / PgDn, Ctrl+Home / Ctrl+End,
Tab / Shift+Tab, Enter to pick, Esc to close, Ctrl+Tab for the next tab of a menu that has tabs.
The search field is a real text field (Ctrl+A, Ctrl+V, Ctrl+Backspace, Home / End).
Mouse: a moving pointer takes the selection with it, a click picks, a click on the dim closes.
"""
from __future__ import annotations

import ctypes
import os
import sys
import time
from collections import OrderedDict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # widgets/: common
from common import env as _env  # noqa: E402  (first: gtk4-layer-shell must load before GTK)

_env.preload_layer_shell()

import gi  # noqa: E402

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, Gio, GLib, Gtk, Pango  # noqa: E402
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # widgets/: common
from common import modal  # noqa: E402  (a layer holding the keyboard puts Hyprland's binds aside)

try:
    gi.require_version("Gtk4LayerShell", "1.0")
    from gi.repository import Gtk4LayerShell as LayerShell  # noqa: E402
except (ValueError, ImportError):
    LayerShell = None

CONF = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
CSS = CONF / "digitalis" / "current" / "menu.css"
TRACE = bool(os.environ.get("DIGITALIS_MENU_TRACE"))    # print each opening's timings to stderr (RUN/menu.log)

ROW = 32                     # a row's height (menu.css .menu-list row)
PAGE = 32                    # rows put in the list at a time: a long one (1,900 emoji) is built as it is reached
ROW_CACHE = 400              # rows kept for menus that are made anew each time (Card.row_for)
FADE_TOP, FADE_BOTTOM = 12, 28   # menu.css .menu-fade: the glide stops a selected row clear of them
SEARCH_GLYPH = "\uf002"      # Nerd Font magnifier
MORE_GLYPH = "\uf054"        # chevron: this row opens another menu
CHECK_GLYPH = "\uf00c"       # check: the choice that is on now
HINTS = (("ENTER", "SELECT"), ("↑ ↓", "MOVE"), ("ESC", "CLOSE"))


@dataclass(eq=False)
class Item:
    """One row. `text` is what typing is matched against (built from the rest when left empty)."""
    label: str
    section: str = ""
    caps: tuple = ()             # key caps, right-aligned
    hint: str = ""               # a dim note on the right ("3 windows", "4.7 GiB")
    sub: str = ""                # dim text after the label
    glyph: str = ""              # a Nerd Font glyph in the left column
    emoji: str = ""              # or an emoji there
    icon: object = None          # or an icon (a Gio.Icon, or an icon name)
    current: bool = False        # the choice that is on now: accent text and a check
    accent: str = ""             # a colour mode's row: its glyph and name in this, the mode's own accent
    more: bool = False           # opens another menu: a chevron, and the card stays up for it
    text: str = ""
    data: object = None
    row: object = field(default=None, repr=False)     # its widget, built when first shown

    def __post_init__(self) -> None:
        if not self.text:          # (the parts there are, one space apart: "firefox", not "firefox   ")
            self.text = " ".join(filter(None, (self.label, self.sub, self.section, self.hint, *self.caps))).lower()


@dataclass(eq=False)
class Menu:
    tag: str
    items: list
    status: str = ""             # head, right: a short state in mono, as on the panels
    status_mode: bool = False    # the status names the mode (◢ SODIUM): drawn as the bar's mode tab
    note: str = ""               # foot, left: what the menu is about (the window's name)
    lead: str = ""               # a question, in place of the search line (the menu then has no filter)
    placeholder: str = "Search"
    noun: tuple = ()             # ("bind", "binds"): the count beside the search field
    hints: tuple = HINTS
    width: int = 600
    rows: float = 14.5           # most rows shown before it scrolls (a half row says "more")
    fill: bool = False           # as tall as allowed whatever the rows (the cheat sheet)
    rank: Callable | None = None     # (item, words) -> score or None: best first while typing
    extra: Callable | None = None    # (query) -> rows made from what was typed ("Run …")
    empty: tuple = ("Nothing here", "")          # shown when the menu has no rows at all
    nomatch: tuple = ("No match", "Try another word")
    modes: tuple = ()            # a tabbed menu's tab names, and which one this is
    mode: int = 0
    select: int = 0              # the row selected on opening
    name: str = ""               # which menu it is: asking for the open one again closes it


class Card(Gtk.Box):
    """The card itself. Callbacks: picked(item, query, shift), closed(), mode(index)."""

    def __init__(self, picked: Callable, closed: Callable, mode: Callable | None = None) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.add_css_class("menu-card")
        self.picked, self.closed, self.mode_cb = picked, closed, mode
        self.menu: Menu | None = None
        self.shown: list[Item] = []          # the rows that match, best first
        self.listed: list[Item] = []         # the ones whose rows are in the list now: shown[lo:built]
        self.built = 0                       # where they end in shown
        self.lo = 0                          # and where they begin (past 0 only after a jump to far down)
        self.anim = None                     # (start, from, to) of the glide to the selection
        self.ptr = None                      # where the pointer was last seen over the list
        self.quiet = False                   # set_text() below must not count as typing
        self.sections = True                 # headings shown (not while a search ranks the rows)
        self.rows: OrderedDict = OrderedDict()   # what a row shows -> its widget, for reuse (row_for)

        head = Gtk.Box()
        head.add_css_class("menu-head")
        self.tab = Gtk.Label()
        self.tab.add_css_class("menu-tab")
        head.append(self.tab)
        self.status = Gtk.Label(hexpand=True, xalign=1.0)
        self.status.set_ellipsize(Pango.EllipsizeMode.END)
        self.status.add_css_class("menu-status")
        head.append(self.status)
        self.append(head)

        self.search = Gtk.Box()
        self.search.add_css_class("menu-search")
        glyph = Gtk.Label(label=SEARCH_GLYPH)
        glyph.add_css_class("menu-search-glyph")
        self.search.append(glyph)
        self.entry = Gtk.Text(hexpand=True)
        self.entry.add_css_class("menu-entry")
        self.entry.connect("changed", lambda *_: None if self.quiet else self.refilter())
        self.search.append(self.entry)
        self.count = Gtk.Label()
        self.count.add_css_class("menu-count")
        self.search.append(self.count)
        self.append(self.search)

        self.lead = Gtk.Label(xalign=0.0, wrap=True)
        self.lead.add_css_class("menu-lead")
        self.append(self.lead)

        self.list = Gtk.ListBox()
        self.list.add_css_class("menu-list")
        self.list.set_selection_mode(Gtk.SelectionMode.SINGLE)
        self.list.set_activate_on_single_click(True)
        self.list.set_can_focus(False)       # the keyboard stays in the search field, clicks included
        self.list.set_header_func(self.header)
        self.list.connect("row-activated", lambda _l, row: self.pick(row.item))
        self.empty = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
        self.empty.add_css_class("menu-empty")
        self.empty_msg = Gtk.Label(xalign=0.0)
        self.empty_msg.add_css_class("menu-empty-msg")
        self.empty_hint = Gtk.Label(xalign=0.0)
        self.empty_hint.add_css_class("menu-empty-hint")
        self.empty.append(self.empty_msg)
        self.empty.append(self.empty_hint)
        self.list.set_placeholder(self.empty)
        self.scroll = Gtk.ScrolledWindow()
        self.scroll.add_css_class("menu-scroll")
        self.scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.scroll.set_child(self.list)
        over = Gtk.Overlay()
        over.set_child(self.scroll)
        self.fades = {}
        for edge, align in (("top", Gtk.Align.START), ("bottom", Gtk.Align.END)):
            f = Gtk.Box(valign=align, can_target=False, visible=False)
            f.add_css_class("menu-fade")
            f.add_css_class(edge)
            over.add_overlay(f)
            self.fades[edge] = f
        adj = self.scroll.get_vadjustment()
        for sig in ("value-changed", "changed"):
            adj.connect(sig, lambda *_: self.edges())
        self.append(over)
        # the selection follows the pointer only when the pointer itself moves: a menu that opens
        # under a resting pointer, or scrolls under it, keeps the row the keyboard chose
        motion = Gtk.EventControllerMotion()
        motion.connect("motion", self.on_motion)
        motion.connect("leave", lambda *_: setattr(self, "ptr", None))
        self.scroll.add_controller(motion)

        self.foot = Gtk.Box()
        self.foot.add_css_class("menu-foot")
        self.modes = Gtk.Box()
        self.foot.append(self.modes)
        self.note = Gtk.Label(xalign=0.0, hexpand=True)
        self.note.set_ellipsize(Pango.EllipsizeMode.END)
        self.note.add_css_class("menu-note")
        self.foot.append(self.note)
        self.hints = Gtk.Box()
        self.foot.append(self.hints)
        self.append(self.foot)

    # showing a menu -------------------------------------------------------------
    def set_menu(self, menu: Menu, max_height: int) -> None:
        """Fill the card. Its height is settled here and kept while typing, so the card doesn't
        jump as the list filters: as tall as the rows it opens with, up to menu.rows of them."""
        old, self.menu = self.menu, menu
        self.anim, self.ptr = None, None
        self.tab.set_label(menu.tag)
        self.status.set_label(menu.status)
        (self.status.add_css_class if menu.status_mode else self.status.remove_css_class)("mode")
        self.lead.set_label(menu.lead)
        self.lead.set_visible(bool(menu.lead))
        self.search.set_visible(not menu.lead)
        self.entry.set_placeholder_text(menu.placeholder)
        self.quiet = True
        self.entry.set_text("")
        self.quiet = False
        self.note.set_label(menu.note)
        self.fill_foot(menu, old)
        self.set_size_request(menu.width, -1)
        self.refilter()
        if menu.items and 0 < menu.select < len(self.shown):
            self.select(self.shown[menu.select], glide=False)
        # the chrome around the list: head, search line or question, foot, and their hairlines
        chrome = 31 + 31 + (self.lead.measure(Gtk.Orientation.VERTICAL, menu.width)[1] if menu.lead else 39)
        cap = max(ROW * 3, max_height - chrome if menu.fill else min(max_height - chrome, int(ROW * menu.rows) + 12))
        nat = self.list.measure(Gtk.Orientation.VERTICAL, menu.width)[1] if self.shown else 96
        self.scroll.set_size_request(-1, cap if menu.fill or len(self.shown) > self.built else min(cap, nat))

    def fill_foot(self, menu: Menu, old: Menu | None) -> None:
        if old is None or old.hints != menu.hints:
            while (w := self.hints.get_first_child()) is not None:
                self.hints.remove(w)
            for key, word in menu.hints:
                for text, cls in ((key, "menu-key"), (word, "menu-keyword")):
                    w = Gtk.Label(label=text, valign=Gtk.Align.CENTER)
                    w.add_css_class(cls)
                    self.hints.append(w)
        if old is None or old.modes != menu.modes:
            while (w := self.modes.get_first_child()) is not None:
                self.modes.remove(w)
            for i, name in enumerate(menu.modes):
                b = Gtk.Button(label=name, valign=Gtk.Align.CENTER, focusable=False)
                b.add_css_class("menu-mode")
                b.connect("clicked", lambda _b, i=i: self.mode_cb and self.mode_cb(i))
                self.modes.append(b)
        w, i = self.modes.get_first_child(), 0
        while w is not None:
            (w.add_css_class if i == menu.mode else w.remove_css_class)("on")
            w, i = w.get_next_sibling(), i + 1

    def focus(self) -> None:
        if self.search.get_visible():
            self.entry.grab_focus_without_selecting()

    # rows -----------------------------------------------------------------------
    def build_row(self, it: Item) -> Gtk.ListBoxRow:
        row = Gtk.ListBoxRow(focusable=False)
        row.item = it
        box = Gtk.Box()
        if it.icon is not None:
            img = Gtk.Image.new_from_gicon(it.icon) if isinstance(it.icon, Gio.Icon) else Gtk.Image.new_from_icon_name(it.icon)
            img.set_pixel_size(20)
            img.add_css_class("menu-icon")
            box.append(img)
        elif it.glyph or it.emoji:
            g = Gtk.Label(label=it.glyph or it.emoji)
            g.add_css_class("menu-glyph" if it.glyph else "menu-emoji")
            box.append(g)
        name = Gtk.Label(label=it.label, xalign=0.0, hexpand=not it.sub)
        name.set_ellipsize(Pango.EllipsizeMode.END)
        name.add_css_class("menu-label")
        if it.accent:                # a mode, named as on the bar's tab: glyph and capitals in its own colour
            name.add_css_class("menu-mode")
            for w in (g, name) if it.glyph else (name,):
                w.set_markup(f'<span foreground="{GLib.markup_escape_text(it.accent)}">'
                             f'{GLib.markup_escape_text(w.get_label())}</span>')
        box.append(name)
        if it.sub:
            sub = Gtk.Label(label=it.sub, xalign=0.0, hexpand=True)
            sub.set_ellipsize(Pango.EllipsizeMode.END)
            sub.add_css_class("menu-sub")
            box.append(sub)
        if it.current:
            row.add_css_class("current")
            tag = Gtk.Label(label=CHECK_GLYPH)
            tag.add_css_class("menu-check")
            box.append(tag)
        if it.hint:
            hint = Gtk.Label(label=it.hint, xalign=1.0)
            hint.set_ellipsize(Pango.EllipsizeMode.END)
            hint.add_css_class("menu-hint")
            box.append(hint)
        if it.caps:
            caps = Gtk.Box(valign=Gtk.Align.CENTER)      # caps their own height, not the row's
            caps.add_css_class("menu-caps")
            for k in it.caps:
                cap = Gtk.Label(label=k)
                cap.add_css_class("menu-cap")
                caps.append(cap)
            box.append(caps)
        if it.more:
            more = Gtk.Label(label=MORE_GLYPH)
            more.add_css_class("menu-more")
            box.append(more)
        row.set_child(box)
        return row

    def header(self, row, before) -> None:
        sec = row.item.section if self.sections else ""
        if sec and (before is None or before.item.section != sec):
            h = Gtk.Label(label=sec.upper(), xalign=0.0)
            h.add_css_class("menu-section")
            if before is None:
                h.add_css_class("first")
            row.set_header(h)
        else:
            row.set_header(None)

    def row_for(self, it: Item) -> Gtk.ListBoxRow:
        """The row widget for an item: its own, or one that shows exactly the same, made before.
        The CLI's menus and the windows list are new items every time they open; a new widget
        for each of their rows every time made the resident menu's memory grow with each opening
        (GTK keeps what a widget leaves behind), where the launcher's, reused, stayed put. A row
        in the list already (two identical rows in one menu) is never taken twice."""
        if it.row is not None and it.row.get_parent() is None:
            it.row.item = it
            return it.row
        icon = it.icon.to_string() if isinstance(it.icon, Gio.Icon) else it.icon
        key = (it.label, it.sub, it.glyph, it.emoji, icon, it.caps, it.hint, it.current, it.accent, it.more)
        row = self.rows.get(key)
        if row is None or row.get_parent() is not None:
            row = self.build_row(it)
            self.rows[key] = row
        self.rows.move_to_end(key)
        while len(self.rows) > ROW_CACHE:
            old = next(iter(self.rows))
            if self.rows[old].get_parent() is not None:
                break                        # (in use: the cache may run over until it isn't)
            del self.rows[old]
        row.item, it.row = it, row
        return row

    def extend(self) -> None:
        """Put the next page of matching rows in the list."""
        for it in self.shown[self.built:self.built + PAGE]:
            self.list.append(self.row_for(it))
            self.listed.append(it)
        self.built = min(len(self.shown), self.built + PAGE)

    def prepend(self) -> None:
        """Put the page of matching rows before the first in the list (one entered far down: a
        jump). The view moves down with them once they are laid out, so what was on screen
        stays where it was."""
        if self.lo <= 0:
            return
        lo = max(0, self.lo - PAGE)
        items = self.shown[lo:self.lo]
        adj = self.scroll.get_vadjustment()
        before = adj.get_upper()
        for i, it in enumerate(items):
            self.list.insert(self.row_for(it), i)
        self.listed[0:0] = items
        self.lo = lo
        self.list.invalidate_headers()

        def grown(a) -> None:
            a.disconnect(hid[0])
            d = a.get_upper() - before
            a.set_value(a.get_value() + d)
            if self.anim:                    # a glide on its way: to the same rows as before
                t0, v0, v1 = self.anim
                self.anim = (t0, v0 + d, v1 + d)
        hid = [adj.connect("changed", grown)]

    def jump(self, j: int) -> None:
        """The list made anew around row j of a long one, two pages, instead of every row before it
        (1,900 emoji: a third of a second with every one of them in the list, laid out again on
        each frame after). Rows before them come back a page at a time when scrolled to."""
        for it in self.listed:
            self.list.remove(it.row)
        self.listed = []
        self.lo = self.built = max(0, min(j - PAGE // 2, len(self.shown) - 2 * PAGE))
        while j >= self.built:
            self.extend()
        self.list.invalidate_headers()

    def refilter(self) -> None:
        m = self.menu
        query = self.entry.get_text().strip()
        words = query.lower().split()
        if not words:
            shown = list(m.items)
        elif m.rank:
            scored = [(s, i, it) for i, it in enumerate(m.items) if (s := m.rank(it, words)) is not None]
            scored.sort(key=lambda t: (-t[0], t[1]))
            shown = [it for _, _, it in scored]
        else:
            shown = [it for it in m.items if all(w in it.text for w in words)]
        if m.extra and query:
            shown = m.extra(query, shown)
        # headings group a list that is in its own order; ranked by a search, it has none
        sections, self.sections = self.sections, not (words and m.rank)
        # before any row leaves the list: GTK leaves a row that is removed while selected marked as
        # selected, and select_row() then does nothing for it when it comes back (the rows are kept
        # and reused), so the list had no selection and Enter picked nothing
        self.list.unselect_all()
        first = shown[:PAGE]
        if self.lo == 0 and first == self.listed[:len(first)] and sections == self.sections:
            # the list already starts with these rows (the launcher opened again, a letter that
            # changed nothing): only what follows them goes
            for it in self.listed[len(first):]:
                self.list.remove(it.row)
            del self.listed[len(first):]
            self.shown, self.built = shown, len(first)
        else:
            self.shown, self.built, self.lo = shown, 0, 0
            # row by row, not remove_all(): that takes the list's placeholder out with the rows
            # (GTK 4.22), and "No app matches" was a blank card from the second search on
            for it in self.listed:
                self.list.remove(it.row)
            self.listed = []
            self.extend()
            self.list.invalidate_headers()
        self.scroll.get_vadjustment().set_value(0)
        n, total = len(shown), len(m.items)
        if words:
            self.count.set_label(f"{n} of {total}")
        else:
            self.count.set_label(f"{total} {m.noun[0] if total == 1 else m.noun[1]}" if m.noun else "")
        msg, hint = m.nomatch if (words and total) else m.empty
        self.empty_msg.set_label(msg)
        self.empty_hint.set_label(hint)
        self.empty_hint.set_visible(bool(hint))
        self.select(shown[0] if shown else None, glide=False)

    def edges(self) -> None:
        """A fade at each edge with more list beyond it; near the end, the next page of rows."""
        adj = self.scroll.get_vadjustment()
        top, bottom = adj.get_value(), adj.get_upper() - adj.get_page_size()
        self.fades["top"].set_visible(top > adj.get_lower() + 0.5 or self.lo > 0)
        self.fades["bottom"].set_visible(bottom - top > 0.5 or self.built < len(self.shown))
        if self.built < len(self.shown) and bottom - top < ROW * 6:
            GLib.idle_add(lambda: self.extend() and False)
        if self.lo > 0 and top - adj.get_lower() < ROW * 6:
            GLib.idle_add(lambda: self.prepend() and False)

    # selection ------------------------------------------------------------------
    def selected(self) -> Item | None:
        row = self.list.get_selected_row()
        return row.item if row is not None else None

    def select(self, it: Item | None, glide: bool = True) -> None:
        if it is None or it.row is None:
            self.list.unselect_all()
            return
        self.list.select_row(it.row)
        if self.list.get_selected_row() is not it.row:       # (a stale mark, as above: cleared, it takes)
            self.list.unselect_all()
            self.list.select_row(it.row)
        GLib.idle_add(self.glide_to, it.row, glide)

    def move(self, step: int, wrap: bool) -> None:
        n = len(self.shown)
        if not n:
            return
        cur = self.selected()
        i = self.shown.index(cur) if cur in self.shown else -1
        j = (i + step) % n if wrap and i >= 0 else max(0, min(n - 1, i + step))
        far = j >= self.built + 2 * PAGE or j < self.lo - 2 * PAGE
        if far:
            self.jump(j)                     # far: the rows around it, not all those before it
        while j >= self.built:
            self.extend()
        while j < self.lo:
            self.prepend()
        self.select(self.shown[j], glide=not far)

    def glide_to(self, row, glide: bool, tries: int = 0) -> bool:
        if row.get_parent() is None or row is not self.list.get_selected_row():
            return False                     # (gone, or another selected since)
        ok, rect = row.compute_bounds(self.list)
        if not ok or rect.get_height() <= 0:
            # a row just put in the list has no place yet: look again once a frame has laid it out
            if tries < 6:
                GLib.timeout_add(20, self.glide_to, row, glide, tries + 1)
            return False
        adj = self.scroll.get_vadjustment()
        top, page = adj.get_value(), adj.get_page_size()
        # clear of the fades (a row under one would look half gone), its section heading in view
        head = row.get_header()
        y0 = rect.get_y() - (head.get_height() + 6 if head is not None else FADE_TOP)
        y1 = rect.get_y() + rect.get_height() + FADE_BOTTOM
        if row.item is self.shown[0]:
            y0 = adj.get_lower()
        if row.item is self.shown[-1]:
            y1 = adj.get_upper()
        target = y0 if y0 < top else (y1 - page if y1 > top + page else top)
        target = max(adj.get_lower(), min(target, adj.get_upper() - page))
        if abs(target - top) < 0.5:
            return False
        if not glide:
            adj.set_value(target)
            return False
        start = self.anim is None
        self.anim = (time.monotonic(), adj.get_value(), target)
        if start:
            self.scroll.add_tick_callback(self.tick)
        return False

    def tick(self, _widget, _clock) -> bool:
        if self.anim is None:
            return GLib.SOURCE_REMOVE
        t0, a, b = self.anim
        u = min(1.0, (time.monotonic() - t0) / 0.16)
        e = 1.0 - (1.0 - u) ** 3                                                         # ease out
        self.scroll.get_vadjustment().set_value(a + (b - a) * e)
        if u >= 1.0:
            self.anim = None
            return GLib.SOURCE_REMOVE
        return GLib.SOURCE_CONTINUE

    def on_motion(self, _c, x: float, y: float) -> None:
        if self.ptr is None or (abs(x - self.ptr[0]) < 2 and abs(y - self.ptr[1]) < 2):
            self.ptr = self.ptr or (x, y)
            return
        self.ptr = (x, y)
        row = self.list.get_row_at_y(int(y + self.scroll.get_vadjustment().get_value()))
        if row is not None and row is not self.list.get_selected_row():
            self.list.select_row(row)

    # keys -----------------------------------------------------------------------
    def key(self, kv: int, state) -> bool:
        ctrl = bool(state & Gdk.ModifierType.CONTROL_MASK)
        shift = bool(state & Gdk.ModifierType.SHIFT_MASK)
        if kv == Gdk.KEY_Escape:
            self.closed()
            return True
        if kv in (Gdk.KEY_Tab, Gdk.KEY_ISO_Left_Tab) and ctrl:
            m = self.menu
            if m.modes and self.mode_cb:
                self.mode_cb((m.mode + (-1 if kv == Gdk.KEY_ISO_Left_Tab or shift else 1)) % len(m.modes))
            return True
        if ctrl and kv in (Gdk.KEY_Home, Gdk.KEY_KP_Home, Gdk.KEY_End, Gdk.KEY_KP_End):
            self.move(-len(self.shown) if kv in (Gdk.KEY_Home, Gdk.KEY_KP_Home) else len(self.shown), wrap=False)
            return True
        if ctrl and kv in (Gdk.KEY_n, Gdk.KEY_p, Gdk.KEY_j, Gdk.KEY_k):
            self.move(1 if kv in (Gdk.KEY_n, Gdk.KEY_j) else -1, wrap=True)
            return True
        steps = {Gdk.KEY_Down: 1, Gdk.KEY_Up: -1, Gdk.KEY_KP_Down: 1, Gdk.KEY_KP_Up: -1,
                 Gdk.KEY_Tab: 1, Gdk.KEY_ISO_Left_Tab: -1}
        pages = {Gdk.KEY_Page_Down: 1, Gdk.KEY_Page_Up: -1, Gdk.KEY_KP_Page_Down: 1, Gdk.KEY_KP_Page_Up: -1}
        if kv in steps:
            self.move(steps[kv], wrap=True)
            return True
        if kv in pages:
            page = max(1, int(self.scroll.get_vadjustment().get_page_size() // ROW) - 1)
            self.move(pages[kv] * page, wrap=False)
            return True
        if kv in (Gdk.KEY_Return, Gdk.KEY_KP_Enter, Gdk.KEY_ISO_Enter):
            it = self.selected()
            if it is not None:
                self.pick(it, shift)
            return True
        # typing after a click elsewhere on the card still lands in the search field
        if self.search.get_visible() and not self.entry.has_focus():
            self.entry.grab_focus_without_selecting()
        return False

    def pick(self, it: Item, shift: bool = False) -> None:
        self.picked(it, self.entry.get_text().strip(), shift)


class Window:
    """The card on its surface: a full-screen layer over everything, transparent but for a light
    dim, so a click outside the card closes the menu. The card hangs from one line (14 % down), so
    the search field is in the same place whichever menu is up, and a list grows downward."""

    def __init__(self, app: Gtk.Application, namespace: str, picked: Callable, closed: Callable,
                 mode: Callable | None = None, plain: bool = False) -> None:
        self.css = Gtk.CssProvider()
        self.css_stamp = None
        self.closed = closed
        self.trim_id = 0
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), self.css, Gtk.STYLE_PROVIDER_PRIORITY_USER)
        win = self.win = Gtk.Window(application=app)
        win.add_css_class("menu-win")
        win.set_decorated(False)
        self.layer = bool(LayerShell and LayerShell.is_supported() and not plain)
        if self.layer:
            LayerShell.init_for_window(win)
            LayerShell.set_namespace(win, namespace)
            LayerShell.set_layer(win, LayerShell.Layer.OVERLAY)
            for edge in (LayerShell.Edge.TOP, LayerShell.Edge.BOTTOM, LayerShell.Edge.LEFT, LayerShell.Edge.RIGHT):
                LayerShell.set_anchor(win, edge, True)
            LayerShell.set_exclusive_zone(win, -1)         # over the bar too, not pushed down by it
            modal.keyboard(win, LayerShell.KeyboardMode.EXCLUSIVE)
        self.card = Card(picked, closed, mode)
        self.card.set_halign(Gtk.Align.CENTER)
        self.card.set_valign(Gtk.Align.START)
        win.set_child(self.card)
        keys = Gtk.EventControllerKey()
        keys.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        keys.connect("key-pressed", lambda _c, kv, _code, state: self.card.key(kv, state))
        win.add_controller(keys)
        click = Gtk.GestureClick(button=0)
        click.connect("pressed", self.on_click)
        win.add_controller(click)

    def load_css(self) -> None:
        """Read the styles again if the file changed (a mode switch, the hue slider): checked when a
        menu opens, so nothing has to tell a resident menu about a switch."""
        try:
            st = CSS.stat()
            stamp = (st.st_mtime_ns, st.st_ino)
            if stamp != self.css_stamp:
                self.css.load_from_path(str(CSS))
                self.css_stamp = stamp
        except (OSError, GLib.Error) as e:
            print(f"menu: {CSS.name}: {e}", file=sys.stderr, flush=True)

    def monitor(self) -> Gdk.Monitor | None:
        """The monitor a menu opens on: the one Hyprland has focused."""
        import json
        mons = Gdk.Display.get_default().get_monitors()
        if mons.get_n_items() == 1:
            return mons.get_item(0)          # nothing to ask Hyprland (a round trip before every menu)
        try:
            name = next((m.get("name") for m in json.loads(hypr("j/monitors")) if m.get("focused")), None)
        except (OSError, ValueError, AttributeError, TypeError):
            name = None
        found = next((m for m in mons if m.get_connector() == name), None)
        return found or (mons.get_item(0) if mons.get_n_items() else None)

    def show(self, menu: Menu) -> None:
        t0 = time.time()
        self.load_css()
        if self.win.get_opacity() < 1.0:     # asked for during the start-up warm-up: that ends here
            self.win.set_visible(False)
            self.win.set_opacity(1.0)
            self.win.set_can_target(True)
            modal.keyboard(self.win, LayerShell.KeyboardMode.EXCLUSIVE)
        up = self.win.get_visible()
        mh = 1000
        if not up:
            mon = self.monitor()
            if mon is not None:
                mh = mon.get_geometry().height
                if self.layer:
                    LayerShell.set_monitor(self.win, mon)
            self.mh = mh
        top = int(self.mh * 0.14) if self.layer else 0
        self.card.set_margin_top(top)
        self.card.set_menu(menu, int(self.mh * 0.76))
        self.card.set_sensitive(True)
        t1 = time.time()
        if not up:
            self.win.remove_css_class("shown")
            self.win.present()
            GLib.idle_add(lambda: self.win.add_css_class("shown") and False)
        self.card.focus()
        if TRACE:
            # where an opening's time goes: filling the card, mapping the surface, the first frame
            t2 = time.time()
            clock = self.win.get_frame_clock()

            state = [0]                      # frames painted since

            def painted(_clock) -> None:
                state[0] += 1
                print(f"menu: {menu.tag} asked {t0:.3f} filled +{(t1 - t0) * 1000:.1f} presented +{(t2 - t0) * 1000:.1f} "
                      f"frame {state[0]} painted +{(time.time() - t0) * 1000:.1f} ms", file=sys.stderr, flush=True)
                if state[0] >= 2:
                    clock.disconnect(handler[0])
            handler = [clock.connect("after-paint", painted)] if clock is not None else [0]

    def hide(self) -> None:
        self.win.set_visible(False)
        self.win.remove_css_class("shown")
        if not self.trim_id:
            self.trim_id = GLib.timeout_add(2000, self.trim)

    def trim(self) -> bool:
        """A while after a menu closes, the memory its rows and frames freed goes back to the
        system (glibc keeps freed memory for reuse, and a resident menu's grew with every menu
        shown). Not while one is up again."""
        self.trim_id = 0
        if not self.win.get_visible():
            try:
                ctypes.CDLL("libc.so.6").malloc_trim(0)
            except (OSError, AttributeError):
                pass
        return False

    def warm(self, menu: Menu) -> None:
        """Draw a menu once where nobody sees it, at start-up: the first real opening would
        otherwise pay for GTK's first frame (the renderer, the fonts, the icons), 100 ms and more.
        Fully transparent, without the keyboard, and gone after two frames."""
        if not self.layer or self.win.get_visible():
            return
        modal.keyboard(self.win, LayerShell.KeyboardMode.NONE)
        self.win.set_opacity(0.0)
        self.win.set_can_target(False)
        self.mh = 1000
        self.card.set_menu(menu, 760)
        self.win.present()
        clock, state = self.win.get_frame_clock(), {"on": True, "frames": 0, "id": 0}

        def done() -> bool:
            if state["on"]:
                state["on"] = False
                if state["id"]:
                    clock.disconnect(state["id"])
                if self.win.get_opacity() < 1.0:     # (a real menu asked for meanwhile has taken over)
                    self.win.set_visible(False)
                    self.win.set_opacity(1.0)
                    self.win.set_can_target(True)
                    modal.keyboard(self.win, LayerShell.KeyboardMode.EXCLUSIVE)
            return False

        def painted(_clock) -> None:
            state["frames"] += 1
            if state["frames"] >= 2:
                done()
        if clock is not None:
            state["id"] = clock.connect("after-paint", painted)
        GLib.timeout_add(600, done)      # whatever happens to the frames, it never stays

    def on_click(self, _g, _n, x: float, y: float) -> None:
        w = self.win.pick(x, y, Gtk.PickFlags.DEFAULT)
        while w is not None and w is not self.card:
            w = w.get_parent()
        if w is None:
            self.closed()


def hypr(command: str, timeout: float = 1.0) -> str:
    """One request to Hyprland. Asked on the UI thread (the monitor a menu opens on, the windows,
    the binds), so `timeout` is for the whole answer, not each piece of it."""
    import socket
    sig = os.environ.get("HYPRLAND_INSTANCE_SIGNATURE", "")
    path = Path(os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")) / "hypr" / sig / ".socket.sock"
    end = time.monotonic() + timeout
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
        s.settimeout(timeout)
        s.connect(str(path))
        s.sendall(command.encode())
        out = b""
        while True:
            s.settimeout(max(0.01, end - time.monotonic()))
            chunk = s.recv(65536)
            if not chunk:
                break
            out += chunk
    return out.decode(errors="replace")


def unix_signal(sig: int, handler: Callable) -> None:
    """Run handler() on the main loop when the signal arrives (GLib moved this between releases)."""
    try:
        gi.require_version("GLibUnix", "2.0")
        from gi.repository import GLibUnix
        add = GLibUnix.signal_add
    except (ValueError, ImportError):
        add = GLib.unix_signal_add
    add(GLib.PRIORITY_DEFAULT, sig, lambda: (handler(), False)[1])
