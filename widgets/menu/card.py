"""The card that every menu is drawn on: rows with headings, one set of keys, one look (menu.css).

widgets/menu/menu.py uses it for the launcher and all menus, widgets/keys/keys.py for the cheat
sheet when that runs by itself. Card is the content, Window the layer it hangs on. A Menu and its
Items describe what to show.

Two rules hold everywhere:
- After every key the selected row is in view. See arm().
- The pointer selects a row only when it moves or the wheel turns, never by resting where a menu
  opens or the list scrolls.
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
# Before GTK: gtk4-layer-shell has to load first.
from common import env as _env

_env.preload_layer_shell()

import gi  # noqa: E402

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, Gio, GLib, Gtk, Pango  # noqa: E402
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # widgets/: common
from common import find, hypr  # noqa: E402
from common import modal, motion
from common import keep as keeping  # keeps a frame tick that raised once
from common import resident, sheets
from common.scrim import Scrim
import pictures

LayerShell = _env.layer_shell()

CONF = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
CSS = CONF / "digitalis" / "current" / "menu.css"
# Print the timings of each opening to stderr (RUN/menu.log).
TRACE = bool(os.environ.get("DIGITALIS_MENU_TRACE"))

SEP = " · "
ROW = 32                     # height of a row (menu.css .menu-list row)
PAGE = 32                    # rows added at a time: 1,900 emoji are built as reached
ROW_CACHE = 400              # rows kept for menus that are made anew (Card.row_for)
# Height of menu.css .menu-fade. A selected row stays clear of both.
FADE_TOP, FADE_BOTTOM = 12, 28
SEARCH_GLYPH = "\uf002"      # Nerd Font magnifier
MORE_GLYPH = "\uf054"        # chevron: the row opens another menu
PIN_GLYPH = "\U000f0403"     # a pin: the row is kept
DROP_GLYPH = "\uf00d"        # a cross: forget the row
CHECK_GLYPH = "\uf00c"       # check: the current choice
NO_ICON = "application-x-executable"     # for an app without an icon that can be drawn
DOUBLE = 0.4                 # s within which a second press belongs to the first
OUTSIDE = (-1.0, -1.0)       # the pointer isn't over the list
# Words among a row's caps: ("Super", "Q", OR, "Alt", "F4"), ("Super", "1", TO, "0").
OR, TO = "or", "…"
# Never shorten a cap or a mode's name of up to this many characters.
CAP_WHOLE = 16
TAG_MAX = 24                 # characters in the slanted tab, so that a status fits too
HINTS = (("ENTER", "SELECT"), ("↑ ↓", "MOVE"), ("ESC", "CLOSE"))
BACK_HINT = ("BKSP", "BACK")
FORGET_HINT = ("DEL", "FORGET")
KEEP_HINT = ("CTRL+S", "KEEP")


@dataclass(eq=False)
class Item:
    """One row. Typing is matched against `text`, which is built from the rest if left empty."""
    label: str
    section: str = ""
    caps: tuple = ()             # key caps on the right, with OR and TO as words
    hint: str = ""               # dim note on the right ("3 windows", "4.7 GiB")
    hint_mode: bool = False      # the note names a mode: draw it as the bar's mode tab
    sub: str = ""                # dim text after the label
    glyph: str = ""              # Nerd Font glyph in the left column
    emoji: str = ""              # or an emoji there
    icon: object = None          # or an icon (Gio.Icon or icon name)
    current: bool = False        # the current choice: accent text and a check
    mode: bool = False           # a colour mode's row, drawn as on the bar's tab
    accent: str = ""             # the mode's colour; "" is neutral
    more: bool = False           # opens another menu: a chevron, and the card stays
    counted: bool = True         # part of the count beside the search field
    about: str = ""              # one sentence for the foot while selected
    # The label of the row that leads here. Such a row shows only while typing, and not together
    # with that row.
    under: str = ""
    picture: tuple = ()          # a command that prints one, shown for the label
    size: tuple = (0, 0)         # its width and height
    text: str = ""
    also: tuple = ()             # other names, as good as the label in the launcher
    forget: list | None = None   # steps that Delete runs, which also take the row away
    keep: list | None = None     # what Ctrl+S has App.keep_row() do
    kept: bool = False
    data: object = None
    whole: bool = False          # changes the whole desktop at once
    guess: bool = False          # a near miss on such a row: Enter doesn't pick it
    row: object = field(default=None, repr=False)     # its widget, once built

    def __post_init__(self) -> None:
        if not self.text:          # only the parts there are, joined by one space
            caps = (k for k in self.caps if k not in (OR, TO))
            self.text = " ".join(filter(None, (self.label, self.sub, self.section, self.hint, *caps)))
        if self.under:             # so "mode argon" finds ARGON
            self.text += " " + self.under
            self.counted = False
        self.text = find.fold(self.text)

    @property
    def beside(self) -> str:
        """The dim text after the label. A row from another menu names it, unless that is plain."""
        said = self.under == self.section or self.label.startswith(self.under) or self.label.split()[:2] == self.under.split()[:2]
        return SEP.join(filter(None, ("" if said else self.under, self.sub)))

    @property
    def spoken(self) -> str:
        """The row as a screen reader says it."""
        caps = " ".join(k for k in self.caps if k != TO)
        return ", ".join(filter(None, (self.label, self.beside, "current" if self.current else "", self.hint, caps)))


@dataclass(eq=False)
class Menu:
    tag: str
    items: list
    status: str = ""             # head, right: a short state in mono
    status_mode: bool = False    # the status names a mode: draw it as the bar's mode tab
    note: str = ""               # foot, left, for rows without `about`
    # A question instead of the search field, so the menu has no filter. A second line is quieter.
    lead: str = ""
    placeholder: str = "Search"
    noun: tuple = ()             # ("bind", "binds"), for the count
    hits: tuple = ()             # the same for what a search finds, if not those
    hints: tuple = HINTS
    width: int = 600
    rows: float = 14.5           # most rows shown; the half row says that more follow
    fill: bool = False           # as tall as allowed, whatever the rows
    rank: Callable | None = None     # (item, words) -> score or None; best first
    # Called with the query and the matching rows. Returns the rows to show, with ones made from
    # what was typed, such as "Run ...".
    extra: Callable | None = None
    empty: tuple = ("Nothing here", "")          # title and hint when the menu has no rows
    nomatch: tuple = ("Nothing matches", "")
    modes: tuple = ()            # names of the tabs; `mode` is this menu's
    mode: int = 0
    select: int = 0              # index in items of the row selected on opening
    # The menu that led here, as a step ["menu", NAME, ARG, ...] for Backspace.
    back: list | None = None
    name: str = ""               # asking for the menu that is open closes it
    query: str = ""              # already typed, in another tab of this menu


def line(text: str) -> str:
    """Return the text on one line. A window's title or a copied name can have line breaks."""
    return " ".join(text.split()) if any(c in text for c in "\n\r\t\v\f\u2028\u2029") else text


def retyped(text: str) -> list[str]:
    """Return what the keys pressed for a text type on the keyboard's other layouts.

    With Hebrew left on, f i l e s is כןךקד. Layouts are the groups of the keymap.
    """
    display = Gdk.Display.get_default()
    out: dict[int, list] = {}
    for ch in text if display is not None else "":
        found, keys = display.map_keyval(Gdk.unicode_to_keyval(ord(ch)))
        if not found or not keys:        # none while the layouts are being changed
            return []
        key = keys[0]
        there = dict.fromkeys(range(4), ch) if ch == " " else {}
        ok, others, vals = display.map_keycode(key.keycode)
        if ok:
            there |= {k.group: chr(u) for k, v in zip(others, vals) if k.level == key.level and k.group != key.group and (u := Gdk.keyval_to_unicode(v))}
        for group in range(4):
            out.setdefault(group, []).append(there.get(group))
    said = ["".join(chars) for chars in out.values() if all(chars)]
    return [s for s in dict.fromkeys(said) if s != text]


def latin(kv: int, code: int) -> int:
    """Return what a key types on the first of the layouts that has it in ASCII, for Ctrl+N with Hebrew on."""
    if kv < 0x80 or not Gdk.keyval_to_unicode(kv):
        return kv
    ok, keys, vals = Gdk.Display.get_default().map_keycode(code)
    return next((v for k, v in zip(keys, vals) if k.level == 0 and 0x20 < v < 0x80), kv) if ok else kv


def drawable(icon) -> bool:
    """Return whether an icon can be drawn. The theme or the disk may not have it."""
    if isinstance(icon, Gio.FileIcon):
        return icon.get_file().query_exists(None)
    display = Gdk.Display.get_default()
    if display is None:
        return True
    theme = Gtk.IconTheme.get_for_display(display)
    return theme.has_gicon(icon) if isinstance(icon, Gio.Icon) else theme.has_icon(icon)


def short(cls: str, chars: int = -1, mode=Pango.EllipsizeMode.END, **kw) -> Gtk.Label:
    """Return a label that shortens. With chars=1 it asks for no width and takes what is left."""
    w = Gtk.Label(**kw)
    w.set_ellipsize(mode)
    w.set_max_width_chars(chars)
    w.add_css_class(cls)
    return w


class Card(Gtk.Box):
    """The card itself.

    Callbacks: picked(item, query, shift), closed(), mode(tab index), back(step of Menu.back),
    typed(query) after each change of the search, forget(item) for Delete, keep(item) for Ctrl+S.
    """

    def __init__(self, picked: Callable, closed: Callable, mode: Callable | None = None, back: Callable | None = None,
                 typed: Callable | None = None, forget: Callable | None = None, keep: Callable | None = None) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.add_css_class("menu-card")
        self.picked, self.closed, self.mode_cb, self.back_cb, self.typed_cb, self.forget_cb = picked, closed, mode, back, typed, forget
        self.keep_cb = keep
        self.left: dict[str, str] = {}       # menu name -> label of the row last picked in it
        self.returning = ""                  # the menu that Backspace asked for: open it on that row
        self.erasing = False                 # Backspace is held down
        self.hinted: tuple = ()              # the hints in the foot now
        self.menu: Menu | None = None
        self.shown: list[Item] = []          # the matching rows, best first
        self.listed: list[Item] = []         # those in the list now: shown[lo:built]
        self.built = 0
        self.lo = 0                          # above 0 only after a jump()
        self.anim = None                     # (start time, from, to) of the glide to the selection
        self.ptr = None                      # the pointer at its last counted move
        self.at = None                       # the pointer now, OUTSIDE, or None: never seen
        self.wheel = False                   # the wheel scrolls: the selection follows the pointer
        self.aim = None                      # (row, glide): bring this row into view after a layout
        self.anchor = None                   # (row, y): rows came in above it, move the view along
        self.watch = None                    # (frame clock, handler) while one of those waits (arm)
        self.first: Item | None = None       # the row that the last search chose
        self.spoken = None                   # the row that a screen reader heard of last
        self.quiet = False                   # True while set_text() must not count as typing
        self.sections = True                 # headings shown; not while a search ranks the rows
        self.paging: set = set()             # pages of rows due in an idle: "next", "before"
        self.rows: OrderedDict = OrderedDict()   # what a row shows -> its widget (row_for)
        self.pictures = pictures.Pictures(_env.child_env())

        head = Gtk.Box()
        head.add_css_class("menu-head")
        self.tab = Gtk.Label()
        self.tab.add_css_class("menu-tab")
        head.append(self.tab)
        self.status = short("menu-status", 1, hexpand=True, xalign=1.0)
        head.append(self.status)
        self.append(head)

        self.search = Gtk.Box()
        self.search.add_css_class("menu-search")
        glyph = Gtk.Label(label=SEARCH_GLYPH, accessible_role=Gtk.AccessibleRole.PRESENTATION)
        glyph.add_css_class("menu-search-glyph")
        self.search.append(glyph)
        # GTK gives a Gtk.Text no role of its own, and a screen reader would find no field here.
        self.entry = Gtk.Text(hexpand=True, accessible_role=Gtk.AccessibleRole.SEARCH_BOX)
        self.entry.add_css_class("menu-entry")
        self.entry.connect("changed", lambda *_: self.quiet or not self.search.get_visible() or self.search_for())
        self.entry.update_property([Gtk.AccessibleProperty.LABEL], ["Search"])
        # The right button and a mouse's back button go back. That also refuses GTK's own menu for
        # the search field, which key() refuses for the Menu key.
        for button in (3, 8):
            other = Gtk.GestureClick(button=button, propagation_phase=Gtk.PropagationPhase.CAPTURE)
            other.connect("pressed", lambda g, *_: (g.set_state(Gtk.EventSequenceState.CLAIMED), self.go_back()))
            self.add_controller(other)
        self.search.append(self.entry)
        self.count = Gtk.Label()
        self.count.add_css_class("menu-count")
        self.search.append(self.count)
        self.append(self.search)

        self.lead = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.lead.add_css_class("menu-lead")
        wraps = dict(xalign=0.0, wrap=True, wrap_mode=Pango.WrapMode.WORD_CHAR, max_width_chars=60)
        self.asks, self.asks_more = Gtk.Label(**wraps), Gtk.Label(**wraps)
        self.asks_more.add_css_class("menu-lead-more")
        self.lead.append(self.asks)
        self.lead.append(self.asks_more)
        self.append(self.lead)

        self.list = Gtk.ListBox()
        self.list.add_css_class("menu-list")
        self.list.set_selection_mode(Gtk.SelectionMode.SINGLE)
        self.list.set_activate_on_single_click(True)
        self.list.set_can_focus(False)       # the search field keeps focus, also on a click
        self.list.set_header_func(self.header)
        self.list.connect("row-activated", self.activated)
        self.list.connect("row-selected", self.explain)      # whatever selects it
        self.empty = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
        self.empty.add_css_class("menu-empty")
        self.empty_msg = Gtk.Label(**wraps)
        self.empty_msg.add_css_class("menu-empty-msg")
        self.empty_hint = Gtk.Label(**wraps)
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
        adj.connect("value-changed", lambda *_: (self.follow(), self.edges()))
        adj.connect("changed", lambda *_: self.edges())
        self.connect("realize", lambda *_: self.arm() if self.aim or self.anchor else None)
        self.connect("unrealize", lambda *_: self.disarm())
        self.append(over)
        # The selection follows the pointer only if that moves or the wheel turns. A menu that opens
        # under a resting pointer, or that keys scroll, keeps the row that was chosen.
        motion = Gtk.EventControllerMotion()
        motion.connect("enter", lambda _c, x, y: setattr(self, "at", (x, y)))
        motion.connect("motion", self.on_motion)
        motion.connect("leave", self.on_leave)
        self.scroll.add_controller(motion)
        press = Gtk.GestureClick(button=0, propagation_phase=Gtk.PropagationPhase.CAPTURE)
        press.connect("pressed", lambda _g, _n, x, y: setattr(self, "at", (x, y)))    # a touch comes without a motion
        self.scroll.add_controller(press)
        wheel = Gtk.EventControllerScroll(flags=Gtk.EventControllerScrollFlags.VERTICAL,
                                          propagation_phase=Gtk.PropagationPhase.CAPTURE)
        wheel.connect("scroll", self.on_wheel)
        self.scroll.add_controller(wheel)

        self.foot = Gtk.Box()
        self.foot.add_css_class("menu-foot")
        self.modes = Gtk.Box()
        self.foot.append(self.modes)
        self.note = short("menu-note", 1, xalign=0.0, hexpand=True)
        self.foot.append(self.note)
        self.hints = Gtk.Box()
        self.foot.append(self.hints)
        self.append(self.foot)

    # showing a menu -------------------------------------------------------------
    def set_menu(self, menu: Menu, max_height: int, max_width: int = 10000) -> None:
        """Fill the card with a menu.

        The height is set here and kept while typing, so that the card doesn't jump: as tall as its
        first rows, up to menu.rows of them. With tabs always that tall, so the tabs stay in place.
        """
        old, self.menu = self.menu, menu
        if here := {it.picture for it in menu.items if it.picture}:      # forget those that were deleted
            self.pictures.keep(here)
            for key in [k for k in self.rows if k[-1] and k[-1] not in here]:
                del self.rows[key]
        self.anim, self.ptr = None, None
        # Cut a long title here (menu.sock can send any). See the WORKAROUND in build_row.
        self.tab.set_label(menu.tag if len(menu.tag) <= TAG_MAX else menu.tag[:TAG_MAX - 1].rstrip() + "…")
        self.status.set_label(line(menu.status))
        (self.status.add_css_class if menu.status_mode else self.status.remove_css_class)("mode")
        asks, _, more = menu.lead.partition("\n")
        self.asks.set_label(asks)
        self.asks_more.set_label(more)
        self.asks_more.set_visible(bool(more))
        self.lead.set_visible(bool(menu.lead))
        self.search.set_visible(not menu.lead)
        self.entry.set_placeholder_text(menu.placeholder)
        self.quiet = True
        self.entry.set_text(menu.query)
        self.entry.set_position(-1)
        self.quiet = False
        self.fill_foot(menu, old)
        wide = min(sheets.px(menu.width), max_width)
        self.set_size_request(wide, -1)
        self.refilter()
        at = self.start(menu)
        if not menu.query and 0 < at < len(menu.items) and menu.items[at] in self.shown:
            j = self.shown.index(menu.items[at])
            self.reach(j)
            self.select(self.shown[j], glide=False)
        self.explain(self.list, self.list.get_selected_row())
        # What is around the list: head, search field or question, foot and their rules.
        chrome = 31 + 31 + (self.lead.measure(Gtk.Orientation.VERTICAL, wide)[1] if menu.lead else 39)
        cap = max(ROW * 3, max_height - chrome if menu.fill else min(max_height - chrome, int(ROW * menu.rows) + 12))
        nat = self.list.measure(Gtk.Orientation.VERTICAL, wide)[1] if self.shown else 96
        full = menu.fill or menu.modes or len(self.shown) > self.built
        self.scroll.set_size_request(-1, cap if full else min(cap, nat))

    def start(self, menu: Menu) -> int:
        """Return the index to open on: after Backspace, the row that led away."""
        to, self.returning = self.returning, ""
        if to and to == menu.name:
            for i, it in enumerate(menu.items):
                if it.label == self.left.get(to) and not it.under:
                    return i
        return menu.select

    def explain(self, _list, row) -> None:
        """Show in the foot what the selected row means, or what the menu is about."""
        about = row.item.about if row is not None else ""
        self.note.set_label(line(about or (self.menu.note if self.menu else "")))
        # The search field keeps the focus, so a screen reader has to hear of the row.
        if row is not None and row is not self.spoken and self.get_mapped():
            self.announce(line(row.item.spoken), Gtk.AccessibleAnnouncementPriority.MEDIUM)
        self.spoken = row

    def fill_foot(self, menu: Menu, old: Menu | None) -> None:
        hints = menu.hints
        # In place of the arrows: there is no room for all four.
        if menu.back and self.back_cb:
            hints = (*(h for h in hints[:-1] if h != HINTS[1]), BACK_HINT, hints[-1])
        if hints != self.hinted:
            self.hinted = hints
            while (w := self.hints.get_first_child()) is not None:
                self.hints.remove(w)
            for key, word in hints:
                pair = Gtk.Box()
                for text, cls in ((key, "menu-key"), (word, "menu-keyword")):
                    w = Gtk.Label(label=text, valign=Gtk.Align.CENTER)
                    w.add_css_class(cls)
                    pair.append(w)
                # The two that have no other place for the mouse are buttons.
                act = {"BKSP": self.go_back, "ESC": lambda: self.closed()}.get(key)
                if act:
                    pair = Gtk.Button(child=pair, focusable=False, valign=Gtk.Align.CENTER)
                    pair.update_property([Gtk.AccessibleProperty.LABEL], [word.capitalize()])
                    pair.connect("clicked", lambda _b, act=act: act())
                pair.add_css_class("menu-does")
                self.hints.append(pair)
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
            icon = it.icon if drawable(it.icon) else NO_ICON
            img = Gtk.Image.new_from_gicon(icon) if isinstance(icon, Gio.Icon) else Gtk.Image.new_from_icon_name(icon)
            img.set_pixel_size(20)
            img.add_css_class("menu-icon")
            box.append(img)
        elif it.glyph or it.emoji:
            g = Gtk.Label(label=it.glyph or it.emoji)
            g.add_css_class("menu-glyph" if it.glyph else "menu-emoji")
            box.append(g)
        name = short("menu-label", label=line(it.label), xalign=0.0, hexpand=not it.beside)
        if it.mode:
            # WORKAROUND(gtk 4.22, docs/develop/architecture.md#larger-widgets): a label that can
            # shorten miscounts letter-spaced capitals and cuts names that fit (ARG… for ARGON). Let
            # only long names shorten.
            if len(it.label) <= CAP_WHOLE:
                name.set_ellipsize(Pango.EllipsizeMode.NONE)
            for w in (g, name) if it.glyph else (name,):
                w.add_css_class("menu-mode")
                if it.accent and not it.current:     # the current one keeps the accent
                    w.set_markup(f'<span foreground="{GLib.markup_escape_text(it.accent)}">'
                                 f'{GLib.markup_escape_text(w.get_label())}</span>')
        box.append(name)
        if it.picture:
            wide, high = pictures.fit(*it.size, sheets.px(pictures.HIGH), sheets.px(pictures.WIDE))
            row.picture = Gtk.Picture(content_fit=Gtk.ContentFit.FILL, halign=Gtk.Align.START, valign=Gtk.Align.CENTER, hexpand=True,
                                      width_request=wide, height_request=high, accessible_role=Gtk.AccessibleRole.PRESENTATION)
            row.picture.add_css_class("menu-picture")
            row.add_css_class("tall")
            box.append(row.picture)
            name.set_visible(False)
        if it.beside:
            box.append(short("menu-sub", label=line(it.beside), xalign=0.0, hexpand=True))
        if it.current:
            row.add_css_class("current")
            tag = Gtk.Label(label=CHECK_GLYPH)
            tag.add_css_class("menu-check")
            box.append(tag)
        if it.hint:
            hint = short("menu-hint", label=line(it.hint), xalign=1.0)
            if it.hint_mode:
                hint.add_css_class("mode")
                if len(it.hint) <= CAP_WHOLE:
                    hint.set_ellipsize(Pango.EllipsizeMode.NONE)        # see the WORKAROUND above
            box.append(hint)
        if it.caps:
            caps = Gtk.Box(valign=Gtk.Align.CENTER)      # not as tall as the row
            caps.add_css_class("menu-caps")
            for k in it.caps:
                cap = short("menu-cap-word" if k in (OR, TO) else "menu-cap", label=line(k))
                if len(k) <= CAP_WHOLE:
                    cap.set_ellipsize(Pango.EllipsizeMode.NONE)
                caps.append(cap)
            box.append(caps)
        if it.more:
            more = Gtk.Label(label=MORE_GLYPH)
            more.add_css_class("menu-more")
            box.append(more)
        if it.keep:
            box.append(pin := self.act(row, PIN_GLYPH, "Kept. Let it go" if it.kept else "Keep", self.pin))
            if it.kept:
                pin.add_css_class("on")
        if it.forget:
            box.append(self.act(row, DROP_GLYPH, "Forget", self.forget))
        row.set_child(box)
        return row

    @staticmethod
    def act(row: Gtk.ListBoxRow, glyph: str, name: str, do: Callable) -> Gtk.Button:
        """Return a small button at the end of a row, which shows while the row is selected."""
        b = Gtk.Button(label=glyph, focusable=False, valign=Gtk.Align.CENTER)
        b.add_css_class("menu-act")
        b.update_property([Gtk.AccessibleProperty.LABEL], [name])
        b.connect("clicked", lambda _b: do(row.item))        # the row can show another item by then
        return b

    def header(self, row, before) -> None:
        sec = row.item.section if self.sections else ""
        if sec and (before is None or before.item.section != sec):
            h = short("menu-section", label=line(sec).upper(), xalign=0.0)
            if before is None:
                h.add_css_class("first")
            row.set_header(h)
        else:
            row.set_header(None)

    def row_for(self, it: Item) -> Gtk.ListBoxRow:
        """Return the widget for an item: its own, or one made earlier that shows the same.

        Lists such as the open windows are new items at each opening, and GTK keeps some memory of
        every widget. New ones each time would make this resident process grow. A widget that is in
        the list already is never used again.
        """
        if it.row is not None and it.row.get_parent() is None:
            return self.dress(it.row, it)
        icon = it.icon.to_string() if isinstance(it.icon, Gio.Icon) else it.icon
        key = (it.label, it.beside, it.glyph, it.emoji, icon, it.caps, it.hint, it.hint_mode, it.current, it.mode, it.accent, it.more, bool(it.forget), bool(it.keep), it.kept, it.picture)
        row = self.rows.get(key)
        if row is None or row.get_parent() is not None:
            row = self.build_row(it)
            self.rows[key] = row
        self.rows.move_to_end(key)
        while len(self.rows) > ROW_CACHE:
            old = next(iter(self.rows))
            if self.rows[old].get_parent() is not None:
                break                        # in use: let the cache run over
            del self.rows[old]
        return self.dress(row, it)

    @staticmethod
    def dress(row: Gtk.ListBoxRow, it: Item) -> Gtk.ListBoxRow:
        """Give the row to this item, with the parts that aren't drawn."""
        row.item, it.row = it, row
        row.update_property([Gtk.AccessibleProperty.LABEL], [line(it.spoken)])
        if it.about:
            row.update_property([Gtk.AccessibleProperty.DESCRIPTION], [line(it.about)])
        else:
            row.reset_property(Gtk.AccessibleProperty.DESCRIPTION)
        return row

    def extend(self) -> None:
        """Put the next page of matching rows in the list."""
        for it in self.shown[self.built:self.built + PAGE]:
            self.list.append(self.row_for(it))
            self.listed.append(it)
        self.built = min(len(self.shown), self.built + PAGE)

    def prepend(self) -> None:
        """Put the page of matching rows before the first one in the list. See jump().

        laid_out() moves the view along, so that nothing on screen moves.
        """
        if self.lo <= 0:
            return
        lo = max(0, self.lo - PAGE)
        items = self.shown[lo:self.lo]
        if self.anchor is None and self.listed:      # keep the row of an earlier page in this frame
            row = self.listed[0].row
            ok, rect = row.compute_bounds(self.list)
            if ok and rect.get_height() > 0:
                self.anchor = (row, rect.get_y())
        for i, it in enumerate(items):
            self.list.insert(self.row_for(it), i)
        self.listed[0:0] = items
        self.lo = lo
        self.list.invalidate_headers()
        self.arm()

    def jump(self, j: int) -> None:
        """Make the list anew with two pages around row j, instead of all rows before it.

        All 1,900 emoji would take a third of a second, and slow every frame after. Rows before
        these come back a page at a time.
        """
        self.list.unselect_all()             # before a selected row leaves: see refilter()
        self.anim = self.anchor = None       # a glide would end at a place in the old list
        for it in self.listed:
            self.list.remove(it.row)
        self.listed = []
        self.lo = self.built = max(0, min(j - PAGE // 2, len(self.shown) - 2 * PAGE))
        while j >= self.built:
            self.extend()
        self.list.invalidate_headers()

    def search_for(self) -> None:
        self.refilter()
        if self.typed_cb:
            self.typed_cb(self.entry.get_text().strip())

    def again(self, items: list | None = None) -> None:
        """Search once more, with these items if given. The selection stays, if it was moved."""
        if items is not None:
            self.menu.items = items
        if not self.entry.get_text().strip():
            return
        cur, moved = self.selected(), self.selected() is not self.first
        view = self.scroll.get_vadjustment().get_value()
        self.refilter()
        if moved and cur in self.shown:
            self.reach(self.shown.index(cur))
            self.select(cur, glide=False)
            self.scroll.get_vadjustment().set_value(view)

    def matches(self, query: str) -> tuple[list[Item], list[str]]:
        """Return the rows for what was typed, best first, and the words that they were found by.

        Nothing has all the words? Then look for what a question is about ("how do I ..."), for a
        word that is mistyped, and for the same keys on the keyboard's other layouts.
        """
        m = self.menu
        # Drop a row if the one that leads to it comes before it. "mode" finds only Mode, "argon" and
        # "mode argon" find ARGON. "night light" finds its own rows, and Comfort below them.
        def first(hits: list[Item]) -> list[Item]:
            leads, left = set(), []
            for it in hits:
                if it.under not in leads:
                    left.append(it)
                if (not it.under or it.more) and not hasattr(it, "app_id"):
                    leads.add(it.label)
            return left
        for words in (find.words(q) for q in (query, *retyped(query))):
            if not words:
                continue
            # "change colour" is in one description as it stands, but colour is the name of a row.
            best = (0.0, [], [])
            for these in filter(None, (words, find.subject(words)) if m.rank else ()):
                scored = [(s, i, it) for i, it in enumerate(m.items) if (s := m.rank(it, these)) is not None]
                scored.sort(key=lambda t: (-t[0], t[1]))
                if scored and (not best[1] or scored[0][0] > best[0] + 10):
                    best = (scored[0][0], scored, these)
            if best[1]:
                # Beside a good answer, a keyword that is only nearly right is noise: "pointer" for "printer".
                return first([it for s, _, it in best[1] if s >= 8 or best[0] < 50]), best[2]
            hits, these = find.sieve([it for it in m.items if it.counted] if m.rank else m.items, words, lambda it: it.text)
            if hits:
                for it in hits:
                    it.guess = it.whole and bool(m.rank)
                return first(sorted(hits, key=lambda it: it.guess)), these
        return [], find.words(query)

    def refilter(self) -> None:
        m = self.menu
        self.ptr = None                      # keep the best match until the pointer moves
        self.wheel = False
        self.anim = self.anchor = None
        query = self.entry.get_text().strip()
        shown, words = self.matches(query) if query else ([it for it in m.items if not it.under], [])
        if m.extra and query:
            shown = m.extra(query, shown)
        # Headings need the list's own order, which a ranked search doesn't keep.
        sections, self.sections = self.sections, not (words and m.rank)
        # Before any row leaves the list. GTK keeps a row marked as selected if it is removed while
        # selected, and select_row() then does nothing when that row is used again: no selection,
        # and Enter picks nothing.
        self.list.unselect_all()
        first = shown[:PAGE]
        if self.lo == 0 and first == self.listed[:len(first)] and sections == self.sections:
            # The list starts with these rows already. Remove only what follows them.
            for it in self.listed[len(first):]:
                self.list.remove(it.row)
            del self.listed[len(first):]
            self.shown, self.built = shown, len(first)
        else:
            self.shown, self.built, self.lo = shown, 0, 0
            # WORKAROUND(gtk 4.22, docs/develop/architecture.md#larger-widgets): `remove_all()`
            # also removes the placeholder, and "No app matches" would be a blank card from the
            # second search on.
            for it in self.listed:
                self.list.remove(it.row)
            self.listed = []
            self.extend()
            self.list.invalidate_headers()
        self.scroll.get_vadjustment().set_value(0)
        n, total = (sum(it.counted for it in its) for its in (shown, m.items))
        found = f"{n:,} of {total:,}" if words else None
        # The total has no rows from other menus, so count only what is shown.
        noun = m.noun
        if words and any(it.under for it in m.items):
            found, total = None, sum(it.counted or bool(it.under) for it in shown)
        if words and m.hits:
            found, total, noun = None, len(shown), m.hits
        self.count.set_label(found or (f"{total:,} {noun[total != 1]}" if noun else ""))
        msg, hint = m.nomatch if (words and m.items) else m.empty
        self.empty_msg.set_label(msg)
        self.empty_hint.set_label(hint)
        self.empty_hint.set_visible(bool(hint))
        self.first = best = self.best(words)
        if best is not None:
            self.reach(self.shown.index(best))
        self.select(best, glide=False)

    def best(self, words: list) -> Item | None:
        """Return the row that Enter picks after a search: the first, unless the list is grouped. None if all are guesses.

        A grouped list keeps its order, so prefer a row that has all the words whole: "rain" is not
        "rainbow". Among those, prefer a name that begins with the first word: "fullscreen" is not
        "Bar over a fullscreen window". Then comes a name with words that begin with those typed, or nearly.
        Punctuation at the end of a word doesn't count ("Move to workspace…").
        """
        if not (words and self.sections and any(it.section for it in self.shown)):
            return next((it for it in self.shown if not it.guess), None)

        def far(it: Item) -> int:
            text, name = it.text.split(), find.words(it.label)
            if set(words) <= {*text, *(w.strip(".:,?()") for w in text)}:
                return 0 if name and name[0].strip(".:,?()") == words[0] else 1
            return 2 + max(min((find.far(w, p) for p in name), default=3) for w in words)
        return min(self.shown, key=far, default=None)

    def edges(self) -> None:
        """Show a fade at an edge with more list beyond it, and ask for the next page near it."""
        adj = self.scroll.get_vadjustment()
        top, bottom = adj.get_value(), adj.get_upper() - adj.get_page_size()
        self.fades["top"].set_visible(top > adj.get_lower() + 0.5 or self.lo > 0)
        self.fades["bottom"].set_visible(bottom - top > 0.5 or self.built < len(self.shown))
        if self.aim is not None:             # laid_out() places the selected row before more come
            return
        # One page at a time each way. This runs on every frame of a glide, and all pages asked for
        # before the idle runs would be built at once, which stops the glide for a moment.
        if self.built < len(self.shown) and bottom - top < ROW * 6 and "next" not in self.paging:
            self.paging.add("next")
            GLib.idle_add(self.page, "next")
        if self.lo > 0 and top - adj.get_lower() < ROW * 6 and "before" not in self.paging:
            self.paging.add("before")
            GLib.idle_add(self.page, "before")
        self.look()

    def look(self) -> None:
        """Ask for the pictures of the rows in view that have none yet."""
        high = self.scroll.get_height()
        for it in self.listed:
            if not it.picture or it.row.picture.get_paintable() or not it.row.picture.get_visible():
                continue
            ok, rect = it.row.compute_bounds(self.scroll)
            if not ok or rect.get_height() <= 0 or rect.get_y() > high or rect.get_y() + rect.get_height() < 0:
                continue
            if it.picture not in self.pictures.have:
                self.pictures.ask(it.picture, pictures.fit(*it.size), self.look)
            elif made := self.pictures.have[it.picture]:
                # At the size of its place. The texture's own size, twice that, would widen the row.
                at = Gtk.Snapshot()
                made.snapshot(at, *it.row.picture.get_size_request())
                it.row.picture.set_paintable(at.to_paintable(None))
            else:                            # it can't be shown: its name will do
                it.row.picture.set_visible(False)
                it.row.picture.get_prev_sibling().set_visible(True)

    def page(self, which: str) -> bool:
        self.paging.discard(which)
        if which == "next" and self.built < len(self.shown):
            self.extend()
        elif which == "before" and self.lo > 0:
            self.prepend()
        return False

    # selection ------------------------------------------------------------------
    def selected(self) -> Item | None:
        row = self.list.get_selected_row()
        return row.item if row is not None else None

    def select(self, it: Item | None, glide: bool = True) -> None:
        if it is None or it.row is None:
            self.list.unselect_all()
            return
        self.list.select_row(it.row)
        if self.list.get_selected_row() is not it.row:       # a stale mark, see refilter()
            self.list.unselect_all()
            self.list.select_row(it.row)
        self.aim = (it.row, glide)
        self.arm()

    def move(self, step: int, wrap: bool) -> None:
        n = len(self.shown)
        if not n:
            return
        cur = self.selected()
        i = self.shown.index(cur) if cur in self.shown else -1
        j = (i + step) % n if wrap and i >= 0 else max(0, min(n - 1, i + step))
        self.select(self.shown[j], glide=not self.reach(j))

    def reach(self, j: int) -> bool:
        """Put row j in the list, with those between. Return whether jump() had to run."""
        far = j >= self.built + 2 * PAGE or j < self.lo - 2 * PAGE
        if far:
            self.jump(j)
        while j >= self.built:
            self.extend()
        while j < self.lo:
            self.prepend()
        return far

    # After every key the selected row has to be in view. GTK knows a row's place only after a
    # layout. Before, it gives an old one, because rows are used again. laid_out() therefore moves
    # the view right after the layout, before that frame is drawn.
    def arm(self) -> None:
        """Run laid_out() after the next layout. Without a surface, "realize" calls this again."""
        clock = self.get_frame_clock()
        if clock is None:
            return
        if self.watch is None:
            self.watch = (clock, clock.connect_after("layout", self.laid_out))
        clock.request_phase(Gdk.FrameClockPhase.LAYOUT)

    def disarm(self) -> None:
        if self.watch is not None:
            clock, handler = self.watch
            self.watch = None
            clock.disconnect(handler)

    def laid_out(self, clock) -> None:
        adj = self.scroll.get_vadjustment()
        if self.anchor is not None:          # rows came in above: keep what is on screen in place
            (row, y), self.anchor = self.anchor, None
            ok, rect = row.compute_bounds(self.list)
            if ok and row.get_parent() is not None and (d := rect.get_y() - y):
                if self.anim:                # a glide goes to the same rows as before
                    t0, v0, v1 = self.anim
                    self.anim = (t0, v0 + d, v1 + d)
                adj.set_value(adj.get_value() + d)
        if self.aim is not None:
            row, glide = self.aim[0], self.aim[1] and not motion.still()
            if row.get_parent() is None or row is not self.list.get_selected_row():
                self.aim = None              # removed, or another one was selected since
            elif (target := self.target(row)) is None:
                return                       # no place yet: look after the next layout
            elif abs(target - adj.get_value()) < 0.5:
                self.aim = None
                if not glide:
                    self.anim = None
            elif glide:
                self.aim = None
                start = self.anim is None
                self.anim = (time.monotonic(), adj.get_value(), target)
                if start:
                    self.scroll.add_tick_callback(keeping.keep(self.tick))
            else:
                self.anim = None
                adj.set_value(target)        # and look once more after that layout
                clock.request_phase(Gdk.FrameClockPhase.LAYOUT)
                return
        self.disarm()
        self.edges()

    def target(self, row) -> float | None:
        """Return the scroll position that shows the row whole, or None before it has a place."""
        ok, rect = row.compute_bounds(self.list)
        if not ok or rect.get_height() <= 0:
            return None
        adj = self.scroll.get_vadjustment()
        top, page = adj.get_value(), adj.get_page_size()
        # Clear of the fades, and with its heading. Under a fade it would look half hidden.
        head = row.get_header()
        y0 = rect.get_y() - (head.get_height() + 6 if head is not None else FADE_TOP)
        y1 = rect.get_y() + rect.get_height() + FADE_BOTTOM
        if row.item is self.shown[0]:
            y0 = adj.get_lower()
        if row.item is self.shown[-1]:
            y1 = adj.get_upper()
        target = y0 if y0 < top else (y1 - page if y1 > top + page else top)
        return max(adj.get_lower(), min(target, adj.get_upper() - page))

    def tick(self, _widget, _clock) -> bool:
        if self.anim is None:
            return GLib.SOURCE_REMOVE
        t0, a, b = self.anim
        u = min(1.0, (time.monotonic() - t0) / 0.16)
        e = 1.0 - (1.0 - u) ** 3
        self.scroll.get_vadjustment().set_value(a + (b - a) * e)
        if u >= 1.0:
            self.anim = None
            return GLib.SOURCE_REMOVE
        return GLib.SOURCE_CONTINUE

    def under(self) -> Gtk.ListBoxRow | None:
        """Return the row under the pointer, or None if there is none or it is off the list."""
        if self.at is None or not (0 <= self.at[0] < self.scroll.get_width() and 0 <= self.at[1] < self.scroll.get_height()):
            return None
        return self.list.get_row_at_y(int(self.at[1] + self.scroll.get_vadjustment().get_value()))

    def on_motion(self, _c, x: float, y: float) -> None:
        # With a button held, this can be outside the list.
        self.at = (x, y)
        if self.ptr is None or (abs(x - self.ptr[0]) < 2 and abs(y - self.ptr[1]) < 2):
            self.ptr = self.ptr or (x, y)
            return
        self.ptr = (x, y)
        row = self.under()
        if row is not None and row is not self.list.get_selected_row():
            self.list.select_row(row)

    def on_leave(self, _c) -> None:
        self.ptr, self.at = None, OUTSIDE

    def on_wheel(self, *_a) -> bool:
        # The wheel has the list now, not the last key.
        self.wheel, self.anim, self.aim = True, None, None
        return False

    def follow(self) -> None:
        """Select the row under the pointer after the wheel moved the list. Keys go on from there.

        On a heading, that is the first row below it.
        """
        if not self.wheel or self.at is None:
            return
        row = self.under()
        if row is None and self.at != OUTSIDE:
            row = self.list.get_row_at_y(int(self.at[1] + self.scroll.get_vadjustment().get_value()) + ROW)
        if row is not None and row is not self.list.get_selected_row():
            self.list.select_row(row)

    def activated(self, _list, row) -> None:
        """Pick the clicked row, unless the button was released off it.

        GTK reports the row that was pressed, wherever the release is.
        """
        if self.at is None or self.under() is row:
            self.pick(row.item)

    # keys -----------------------------------------------------------------------
    def key(self, kv: int, state) -> bool:
        ctrl = bool(state & Gdk.ModifierType.CONTROL_MASK)
        shift = bool(state & Gdk.ModifierType.SHIFT_MASK)
        self.wheel = False
        if kv == Gdk.KEY_Menu or (shift and kv == Gdk.KEY_F10):
            return True                      # would open the text field's own menu
        if kv == Gdk.KEY_Escape:
            self.closed()
            return True
        held, self.erasing = self.erasing and kv == Gdk.KEY_BackSpace, kv == Gdk.KEY_BackSpace
        if kv == Gdk.KEY_BackSpace and self.menu.back and self.back_cb and not self.entry.get_text():
            if not held:                     # held down to clear the search: stop at the empty field
                self.go_back()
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
            row = self.list.get_selected_row()
            page = max(1, int(self.scroll.get_vadjustment().get_page_size() // (row and row.get_height() or ROW)) - 1)
            self.move(pages[kv] * page, wrap=False)
            return True
        if kv in (Gdk.KEY_Return, Gdk.KEY_KP_Enter, Gdk.KEY_ISO_Enter):
            it = self.selected()
            if it is not None:
                self.pick(it, shift)
            elif self.shown:                 # only guesses: the next Enter picks the first
                self.select(self.shown[0])
            return True
        if kv in (Gdk.KEY_Delete, Gdk.KEY_KP_Delete) and self.entry.get_position() == self.entry.get_text_length() and not self.entry.get_selection_bounds():
            self.forget(self.selected())
            return True
        if ctrl and kv == Gdk.KEY_s:
            self.pin(self.selected())
            return True
        if not self.search.get_visible():
            return True                      # a question: letters do nothing
        # After a click elsewhere on the card, typing still goes to the search field.
        if not self.entry.has_focus():
            self.entry.grab_focus_without_selecting()
        return False

    def forget(self, it: Item | None) -> None:
        if it is not None and it.forget and self.forget_cb:
            self.forget_cb(it)
            self.take_out(it)

    def pin(self, it: Item | None) -> None:
        if it is not None and it.keep and self.keep_cb:
            self.keep_cb(it)

    def renew(self, items: list, gone: Item) -> None:
        """Show these items after `gone` has moved. The search stays, and so does the place in the list:
        the selection goes to the row that was next.
        """
        i = self.shown.index(gone) if gone in self.shown else 0
        near = [it.keep for it in (*self.shown[i + 1:], *reversed(self.shown[:i])) if it.keep]
        view = self.scroll.get_vadjustment().get_value()
        self.menu.items = items
        self.refilter()
        there = {tuple(it.keep): j for j, it in enumerate(self.shown) if it.keep}
        if (j := next((there[tuple(k)] for k in near if tuple(k) in there), None)) is not None:
            self.reach(j)
            self.scroll.get_vadjustment().set_value(view)
            self.select(self.shown[j], glide=False)

    def take_out(self, it: Item) -> None:
        """Take a row away, and go on from the one that comes into its place."""
        i, view = self.shown.index(it), self.scroll.get_vadjustment().get_value()
        self.menu.items.remove(it)
        if not any(other.forget for other in self.menu.items):
            self.menu.items.clear()          # "Forget all of it…" has nothing left to forget
        self.refilter()
        if self.shown:
            j = min(i, len(self.shown) - 1)
            self.reach(j)
            self.scroll.get_vadjustment().set_value(view)
            self.select(self.shown[j], glide=False)

    def go_back(self) -> None:
        """Go back to the menu that led here, on Backspace in an empty search or a click."""
        if self.menu.back and self.back_cb:
            self.returning = self.menu.back[1]
            self.back_cb(self.menu.back)

    def released(self, kv: int) -> None:
        if kv == Gdk.KEY_BackSpace:
            self.erasing = False

    def pick(self, it: Item, shift: bool = False) -> None:
        if self.menu.name:
            self.left[self.menu.name] = it.under or it.label
        self.picked(it, self.entry.get_text().strip(), shift)


def pressed_again(gesture: Gtk.Gesture, opened: float) -> bool:
    """Return whether this press came within DOUBLE of `opened`, by the event's own time.

    A busy program handles a press late, so the time now says nothing.
    """
    late = (gesture.get_current_event_time() - int(opened * 1000)) & 0xFFFFFFFF
    return late < DOUBLE * 1000 or late > 0x7FFFFFFF


class Window:
    """The layer that a card hangs on: full screen and dimmed, so that a click outside closes it.

    The card starts at 14 % of the height, so the search field is in the same place in each menu.
    """

    def __init__(self, app: Gtk.Application, namespace: str, picked: Callable, closed: Callable,
                 mode: Callable | None = None, plain: bool = False, back: Callable | None = None, typed: Callable | None = None,
                 forget: Callable | None = None, keep: Callable | None = None) -> None:
        GLib.set_application_name("Digitalis")
        self.css = Gtk.CssProvider()
        self.css_stamp = None
        self.steady = resident.Steady()      # no fades while new styles load
        self.closed = closed
        self.on: Gdk.Monitor | None = None   # the screen of the menu
        self.place: dict | None = None       # cursorpos, for one that opens where it was clicked
        self.trim_id = 0
        self.since = 0.0                     # when it opened (time.monotonic)
        self.up = False                      # a menu is shown; its surface can outlive it (hide)
        self.warming = False                 # mapped but unseen, for warm()
        self.then: list = []                 # callbacks for when the surface is gone (hide)
        self.warm_id, self.warm_clock = 0, None
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), self.css, Gtk.STYLE_PROVIDER_PRIORITY_USER)
        win = self.win = Gtk.Window(application=app)
        win.add_css_class("menu-win")
        win.set_decorated(False)
        self.layer = bool(LayerShell and LayerShell.is_supported() and not plain)
        if self.layer:
            LayerShell.init_for_window(win)
            LayerShell.set_namespace(win, namespace)
            self.namespace = namespace
            LayerShell.set_layer(win, LayerShell.Layer.OVERLAY)
            for edge in (LayerShell.Edge.TOP, LayerShell.Edge.BOTTOM, LayerShell.Edge.LEFT, LayerShell.Edge.RIGHT):
                LayerShell.set_anchor(win, edge, True)
            LayerShell.set_exclusive_zone(win, -1)         # over the bar, not below it
            # Close as Esc does when another layer takes the keyboard, the workspace changes or on
            # Super+Ctrl+Escape.
            modal.keyboard(win, LayerShell.KeyboardMode.EXCLUSIVE, close=lambda: self.closed())
            self.scrim = Scrim(app, win)
        # A closed menu's surface can stay mapped for a moment. A key or click that reaches it must
        # not pick, switch a tab or run anything twice: hence self.up.
        self.card = Card(lambda *a: self.up and picked(*a), closed, mode and (lambda i: self.up and mode(i)),
                         back and (lambda step: self.up and back(step)), typed, forget, keep)
        self.card.set_halign(Gtk.Align.CENTER)
        self.card.set_valign(Gtk.Align.START)
        win.set_child(self.card)
        keys = Gtk.EventControllerKey()
        keys.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        keys.connect("key-pressed", lambda _c, kv, code, state: self.card.key(latin(kv, code) if state & Gdk.ModifierType.CONTROL_MASK else kv, state) if self.up else True)
        keys.connect("key-released", lambda _c, kv, _code, _state: self.card.released(kv))
        win.add_controller(keys)
        click = Gtk.GestureClick(button=0)
        click.connect("pressed", self.on_click)
        win.add_controller(click)

    def restyle(self) -> None:
        """Handle SIGUSR2, new styles. A visible menu takes all of them in one frame.

        Its fades are held off meanwhile: rows would ease from the old accent for 120 ms. A hidden
        menu loads the styles when it opens.
        """
        if not self.win.get_visible():
            return
        with self.steady:
            self.load_css()

    def load_css(self) -> None:
        """Read the styles if the file changed. Called when a menu opens, and by restyle()."""
        try:
            st = CSS.stat()
            stamp = (st.st_mtime_ns, st.st_ino)
            if stamp != self.css_stamp and sheets.load(self.css, CSS):
                self.css_stamp = stamp
        except OSError as e:
            print(f"menu: {CSS.name}: {e}", file=sys.stderr, flush=True)

    def monitor(self) -> Gdk.Monitor | None:
        """Return the screen that Hyprland has focused, or else the first.

        With several screens this blocks for a request.
        """
        mons = Gdk.Display.get_default().get_monitors()
        if mons.get_n_items() == 1:
            return mons.get_item(0)          # saves a request before every menu
        try:
            name = next((m.get("name") for m in hypr.get("monitors") or () if m.get("focused")), None)
        except (AttributeError, TypeError):
            name = None
        found = next((m for m in mons if m.get_connector() == name), None)
        return found or (mons.get_item(0) if mons.get_n_items() else None)

    def show(self, menu: Menu) -> None:
        t0 = time.time()
        self.load_css()
        if self.warming:                     # asked for during warm(): end that
            self.end_warm()
            self.win.set_visible(False)
        # The surface of the last menu may still be up while it releases the keyboard (hide). Use it
        # as it is, except in two cases, where it is mapped again. If another Digitalis layer holds
        # the keyboard, that one is above this surface and would play its closing over the card.
        # With several screens, the surface may be on another one.
        lingering = not self.up and self.win.get_visible()
        if lingering and self.layer:
            anew = modal.held_elsewhere()
            if not anew and Gdk.Display.get_default().get_monitors().get_n_items() > 1:
                mon, on = self.monitor(), LayerShell.get_monitor(self.win)
                anew = mon is not None and (on is None or on.get_connector() != mon.get_connector())
            if anew:
                self.win.set_visible(False)
                lingering = False
                then, self.then = self.then, []
                for fn in then:              # the release ends here: run what waited for it
                    fn()
        if self.layer:
            modal.keyboard(self.win, LayerShell.KeyboardMode.EXCLUSIVE)    # takes the pointer again too
        self.win.set_opacity(1.0)
        self.win.set_title(menu.tag)         # for a screen reader
        up, self.up = self.up, True
        if not up:
            self.since = time.monotonic()
        if not up:
            self.card.returning, self.card.erasing = "", False       # a closed card forgets the way back
        if not up and not lingering:
            mon = self.monitor()
            if mon is not None and self.layer:
                LayerShell.set_monitor(self.win, mon)
            self.on = mon
        # The screen's size can have changed since the last menu, also under a surface that lingers.
        on = self.on.get_geometry() if self.on is not None else None
        self.mh = on.height if on else 1000
        self.card.set_menu(menu, int(self.mh * 0.76), on.width - 24 if on else 10000)
        self.put()
        self.card.set_sensitive(True)
        t1 = time.time()
        if not up:
            if self.layer:
                self.scrim.show(self.on)
            if not lingering:
                self.win.present()
        self.card.focus()
        if TRACE:
            # Where the time goes: fill the card, map the surface, paint two frames.
            t2 = time.time()
            clock = self.win.get_frame_clock()

            state = [0]

            def painted(_clock) -> None:
                state[0] += 1
                print(f"menu: {menu.tag} asked {t0:.3f} filled +{(t1 - t0) * 1000:.1f} presented +{(t2 - t0) * 1000:.1f} "
                      f"frame {state[0]} painted +{(time.time() - t0) * 1000:.1f} ms", file=sys.stderr, flush=True)
                if state[0] >= 2:
                    clock.disconnect(handler[0])
            handler = [clock.connect("after-paint", painted)] if clock is not None else [0]

    def put(self) -> None:
        """Place the card: in the middle and always as high, or below what was clicked, whole on the screen."""
        left, top = 0, int(self.mh * 0.14) if self.layer else 0
        self.card.set_margin_start(0)        # measure() counts the margins
        self.card.set_margin_top(0)
        if self.place and self.on is not None:
            on, gap = self.on.get_geometry(), 8
            wide, high = self.card.measure(Gtk.Orientation.HORIZONTAL, -1)[1], self.card.measure(Gtk.Orientation.VERTICAL, -1)[1]
            left = max(gap, min(self.place.get("x", 0) - on.x - wide + 24, on.width - wide - gap))
            top = max(gap, min(self.place.get("y", 0) - on.y + 14, on.height - high - gap))
        self.card.set_halign(Gtk.Align.START if self.place else Gtk.Align.CENTER)
        self.card.set_margin_start(left)
        self.card.set_margin_top(top)

    def hide(self, then: Callable | None = None) -> None:
        """Hide the menu with the next frame, and call then() once its surface is gone.

        The surface stays mapped, unseen, until it has released the keyboard (let_go in
        widgets/common/modal.py). Unmapped at once, focus could go to the window under the pointer.
        """
        if then is not None:
            self.then.append(then)
        if not self.up:
            if not self.win.get_visible() or self.warming:
                self.gone()
            return
        self.up = False
        self.win.set_opacity(resident.UNSEEN)
        if self.layer:
            modal.inert(self.win)            # a click goes to what is seen now
            self.scrim.hide()
            modal.after_frame(self.win, self.let_go)
        else:
            self.gone()

    def let_go(self) -> None:
        """Release the keyboard, once the card is off the screen.

        Set the opacity to 0 first, so that GTK sends no more frames. With one for each step of the
        release, Hyprland often focuses the window under the pointer.
        See docs/decisions/0004-modal-submap.md.
        """
        if not self.up and self.win.get_visible():     # not opened again or unmapped meanwhile
            self.win.set_opacity(0.0)
            modal.let_go(self.win, self.gone)

    def gone(self) -> None:
        if not self.up and not self.warming:
            self.win.set_visible(False)
            if not self.trim_id:
                self.trim_id = GLib.timeout_add(2000, self.trim)
        then, self.then = self.then, []
        for fn in then:
            fn()

    def trim(self) -> bool:
        """Return freed memory to the system 2 s after a menu closed, unless one is up again.

        glibc keeps it for reuse, and this resident process grew with every menu.
        """
        self.trim_id = 0
        if not self.win.get_visible():
            try:
                ctypes.CDLL("libc.so.6").malloc_trim(0)
            except (OSError, AttributeError):
                pass
        return False

    def warm(self, menu: Menu) -> None:
        """Draw a menu once, unseen, at start-up. Without it the first opening takes 0.1 s longer.

        GTK's first frame loads the renderer, fonts and icons. The window takes neither the keyboard
        nor the pointer, so clicks reach what is under it, and goes after two frames.
        """
        if not self.layer or self.win.get_visible():
            return
        self.warming = True
        modal.keyboard(self.win, LayerShell.KeyboardMode.NONE)
        self.win.set_opacity(resident.UNSEEN)
        self.win.set_can_target(False)
        self.mh = 1000
        self.card.set_menu(menu, 760)
        LayerShell.set_namespace(self.win, resident.WARMING)
        self.win.realize()
        modal.inert(self.win)                # before the first frame; it has a surface once realized
        self.win.present()
        clock, state = self.win.get_frame_clock(), {"frames": 0}

        def done() -> bool:
            if self.warming:                 # a real menu may have ended it
                self.end_warm()
            return False

        def painted(_clock) -> None:
            state["frames"] += 1
            if state["frames"] >= 2:
                done()
        self.warm_id = clock.connect("after-paint", painted) if clock is not None else 0
        self.warm_clock = clock
        GLib.timeout_add(600, done)      # in any case, also without frames

    def end_warm(self) -> None:
        self.warming = False
        self.win.set_visible(False)
        LayerShell.set_namespace(self.win, self.namespace)
        self.win.set_can_target(True)
        if self.warm_id:
            self.warm_clock.disconnect(self.warm_id)
            self.warm_id = 0

    def on_click(self, g, _n, x: float, y: float) -> None:
        # The second press of a double-click on the bar comes here. It isn't meant to close anything.
        if not self.up or pressed_again(g, self.since):
            return
        w = self.win.pick(x, y, Gtk.PickFlags.DEFAULT)
        while w is not None and w is not self.card:
            w = w.get_parent()
        if w is None:
            self.closed()
