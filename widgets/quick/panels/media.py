"""MEDIA: what is playing, with its cover. AUDIO shows the same cards."""
from __future__ import annotations

import threading
from typing import TYPE_CHECKING

import gi
from gi.repository import Gdk, Gio, GLib, Gtk

from common import labels
from common.labels import PANEL_MS, SEP

from .core import launch
from .ui import G, box, button, lbl, name_it, note, press, section, wheel_steps
from .base import MEDIA_PARTS, own_fault, Panel, Part
from .mpris import Player

if TYPE_CHECKING:
    from .app import Quick

ART: dict[str, Gdk.Texture] = {}
ART_ASKED: dict[str, list] = {}         # url -> who waits for the cover
ART_JOBS: list = []                     # (url, work, fin) for _art_worker. Under ART_WAKE
ART_WAKE = threading.Condition()
ART_THREAD: list[threading.Thread] = []


def _art_worker() -> None:
    """Fetch and decode covers, all on this one thread.

    glibc keeps the memory that a thread frees for that thread. docs/decisions/0030-bar-panels.md
    """
    while True:
        with ART_WAKE:
            while not ART_JOBS:
                ART_WAKE.wait()
            url, work, fin = ART_JOBS.pop(0)
        try:
            res = work()
        except Exception as e:  # noqa: BLE001 - no cover, never fatal
            res = e
        GLib.idle_add(lambda fin=fin, res=res: (fin(res), False)[1])


def load_art(url: str, done) -> None:
    """Pass a cover to `done` as a square texture, cropped to its centre, or None. UI thread only.

    A cover from the web is fetched into memory. Don't save it: the runtime folder is RAM too.
    """
    if not url or not url.startswith(("file://", "https://", "http://")):
        done(None)
        return
    if url in ART:
        done(ART[url])
        return
    if url in ART_ASKED:                # the cards in AUDIO and MEDIA ask for the same cover
        ART_ASKED[url].append(done)
        return
    ART_ASKED[url] = [done]

    def work():
        gi.require_version("GdkPixbuf", "2.0")
        from gi.repository import GdkPixbuf
        if url.startswith("file://"):
            pb = GdkPixbuf.Pixbuf.new_from_file(GLib.filename_from_uri(url)[0])
        else:
            import urllib.request
            with urllib.request.urlopen(url, timeout=5) as r:
                data = GLib.Bytes.new(r.read(4 << 20))
            pb = GdkPixbuf.Pixbuf.new_from_stream(Gio.MemoryInputStream.new_from_bytes(data), None)
        w, h = pb.get_width(), pb.get_height()
        side = min(w, h)
        sq = pb.new_subpixbuf((w - side) // 2, (h - side) // 2, side, side)
        ok, png = sq.scale_simple(132, 132, GdkPixbuf.InterpType.BILINEAR).save_to_bufferv("png", [], [])
        if not ok:
            raise ValueError("cover not encoded")
        return GLib.Bytes.new(png)

    def fin(res):
        tex = None
        if not isinstance(res, Exception):
            try:
                tex = Gdk.Texture.new_from_bytes(res)
            except GLib.Error:
                tex = None
        if tex is not None:
            if len(ART) > 24:
                ART.clear()
            ART[url] = tex
        for waiting in ART_ASKED.pop(url, []):
            waiting(tex)
    with ART_WAKE:
        ART_JOBS.append((url, work, fin))
        ART_WAKE.notify()
    if not ART_THREAD:
        ART_THREAD.append(threading.Thread(target=_art_worker, daemon=True, name="covers"))
        ART_THREAD[0].start()


class MediaCard(Gtk.Box):
    """One player: cover, title, artist, time, source and buttons.

    A click on the left part goes to the player's window. Without a player, the card closes. With
    `opener`, a player's name and a function that starts it, it stays: it says "Nothing playing",
    and a click starts the player.
    """
    SEEK_MS = 150

    def __init__(self, app: "Quick", opener: tuple | None = None):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.app, self.opener = app, opener
        self.player: Player | None = None
        self.art_url = None
        self.add_css_class("quick-media")
        self.head = section("MUSIC")
        self.what = self.head.get_first_child()
        self.src = lbl("", "quick-tag", 1.0)
        self.head.append(self.src)
        row = box(cls="quick-media-row")            # no gap: the title's button touches PREVIOUS
        info = box(spacing=10)
        self.art = Gtk.Image()
        self.art.set_pixel_size(44)
        self.art.set_overflow(Gtk.Overflow.HIDDEN)
        self.art.add_css_class("quick-art")
        self.art_glyph = lbl(G["music"], "quick-art-glyph", 0.5)
        # The cover fades in over the glyph once it is there.
        self.art_stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE, transition_duration=PANEL_MS)
        self.art_stack.add_named(self.art_glyph, "glyph")
        self.art_stack.add_named(self.art, "art")
        self.art_stack.set_size_request(44, 44)
        self.art_stack.set_valign(Gtk.Align.CENTER)
        text = box(True, 1)
        text.set_valign(Gtk.Align.CENTER)
        text.set_hexpand(True)
        self.title = lbl("", "quick-media-title", 0.0, ellipsize=True)
        under = box(spacing=8)
        self.sub = lbl("", "quick-media-sub", 0.0, ellipsize=True)
        self.time = lbl("", "quick-media-time", 1.0)
        under.append(self.sub)
        under.append(self.time)
        text.append(self.title)
        text.append(under)
        info.append(self.art_stack)
        info.append(text)
        self.info = press(info, self.go, "quick-media-info")
        self.info.set_hexpand(True)
        ctl = box(spacing=0, cls="quick-media-ctl")
        ctl.set_valign(Gtk.Align.CENTER)
        self.prev = button(G["prev"], "quick-icon", lambda: self.do("Previous"))
        self.play = button(G["play"], "quick-icon play", lambda: self.do("PlayPause"))
        self.next = button(G["next"], "quick-icon", lambda: self.do("Next"))
        for b, tip in ((self.prev, "Previous track"), (self.play, "Play or pause"), (self.next, "Next track")):
            name_it(b, tip)
            ctl.append(b)
        row.append(self.info)
        row.append(ctl)
        # How far it is, and a slider if the player can go to another place. See seek.
        self.bar = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 1, 1)
        self.bar.set_draw_value(False)
        self.bar.add_css_class("quick-media-bar")
        self.bar.set_increments(5, 30)
        wheel_steps(self.bar, 5)
        name_it(self.bar, "Position")
        self.bar.connect("value-changed", self.seek)
        self.sync, self.seeking = False, 0           # seeking: the timer that asks the player
        self.append(self.head)
        self.append(row)
        self.append(self.bar)
        # The panel holds this revealer: a card opens and closes with its player, so the height of
        # the panel eases.
        self.outer = Gtk.Revealer(transition_type=Gtk.RevealerTransitionType.SLIDE_DOWN,
                                  transition_duration=PANEL_MS, visible=False)
        self.outer.set_child(self)
        self.outer.connect("notify::child-revealed",
                           lambda r, _p: r.set_visible(r.get_reveal_child() or r.get_child_revealed()))

    def go(self) -> None:
        if self.player and self.app.mpris:
            self.app.close()                       # first, to release the keyboard. See Mpris.focus
            self.app.mpris.focus(self.player)
        elif self.opener:
            self.app.close()
            self.opener[1]()

    def do(self, method: str) -> None:
        if self.player and self.app.mpris:
            self.app.mpris.control(self.player, method)

    def seek(self, bar: Gtk.Scale) -> None:
        """Show the place that the user picks, and go there once the slider rests for SEEK_MS."""
        p, to = self.player, bar.get_value()
        if self.sync or p is None:
            return
        self.time.set_text(f"{labels.mmss(to)} / {labels.mmss(p.length)}")
        if self.seeking:
            GLib.source_remove(self.seeking)

        def go() -> bool:
            self.seeking = 0
            if self.player is p and self.app.mpris:
                self.app.mpris.seek(p, to)
            return False
        self.seeking = GLib.timeout_add(self.SEEK_MS, go)

    def update(self, p: Player | None) -> None:
        if self.seeking and (p is not self.player or p.title != self.title.get_text()):
            GLib.source_remove(self.seeking)       # that was for another track
            self.seeking = 0
        self.player = p
        kind = p.kind() if p else "music"
        self.what.set_text(kind.upper())
        self.art_glyph.set_text(G[kind])
        on = bool(p or self.opener)
        if on:
            self.outer.set_visible(True)          # while closed, it would take the list's spacing
        self.outer.set_reveal_child(on)
        (self.remove_css_class if p else self.add_css_class)("empty")
        self.info.set_sensitive(bool(p or self.opener))
        if not p:
            self.title.set_text("Nothing playing")
            self.sub.set_text(f"Open {self.opener[0]}" if self.opener else "")
            self.src.set_text("")
            self.art_stack.set_visible_child_name("glyph")
            self.art_url = None
            self.play.set_label(G["play"])
            for b in (self.prev, self.play, self.next):
                b.set_sensitive(False)
            self.tick()
            return
        self.title.set_text(p.title)
        self.src.set_text(p.source() + ("" if p.status == "Playing" else SEP + "PAUSED"))
        self.play.set_label(G["pause"] if p.status == "Playing" else G["play"])
        self.play.set_sensitive(True)
        self.prev.set_sensitive(p.can_prev)
        self.next.set_sensitive(p.can_next)
        self.tick()
        url = str(p.meta.get("mpris:artUrl") or "")
        if url != self.art_url:
            self.art_url = url
            if url not in ART:
                # The last cover must not stand beside the new title. Show the glyph until the new
                # one is there. put() shows one from the cache at once.
                self.art_stack.set_visible_child_full("glyph", Gtk.StackTransitionType.NONE)

            def put(tex, u=url):
                if self.art_url != u:
                    return
                if tex:
                    self.art.set_from_paintable(tex)
                    self.art_stack.set_visible_child_name("art")
                else:
                    self.art_stack.set_visible_child_name("glyph")
            load_art(url, put)

    def tick(self) -> None:
        """Update the progress bar and the time, each second while the panel is open.

        Without an artist, the line stays empty, because the tag above has the source's name.
        """
        p = self.player
        if not p:
            self.bar.set_visible(False)
            self.time.set_visible(False)
            return
        self.sub.set_text(p.artist or "")
        if self.seeking:                             # they show the place that the user picks
            return
        pos = labels.mmss(p.position())
        clock = f"{pos} / {labels.mmss(p.length)}" if p.length else pos
        self.time.set_text(clock)
        self.time.set_visible(True)
        # Without a length, the bar keeps its place. A browser often gives the length a moment after
        # the title, and the card would grow.
        self.bar.set_visible(True)
        self.bar.set_opacity(1.0 if p.length else 0.0)
        can = bool(p.length and p.can_seek)
        if can != self.bar.get_can_target() or can != self.bar.get_focusable():
            for on in (self.bar.set_can_target, self.bar.set_focusable):
                on(can)
        (self.bar.add_css_class if can else self.bar.remove_css_class)("seeks")
        self.bar.set_cursor_from_name("pointer" if can else None)
        if p.length:
            self.sync = True
            self.bar.set_range(0, p.length)
            self.bar.set_value(p.position())
            self.sync = False


class MediaCards(Gtk.Box):
    """A card for each player that plays or is paused, as MEDIA and SOUND show them.

    The order is the one of last use when the panel opens. While it is open, no card moves: a new
    player comes last. With `opener` (MediaCard), its card stays while there is no music, and the
    next music player takes it over.
    """

    def __init__(self, app: "Quick", opener: tuple | None = None):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        self.app = app
        self.cards: dict[str, MediaCard] = {}            # bus name -> its card. "": the opener's
        self.opener = opener
        if opener:
            self.add("")
        self.update()

    def add(self, name: str) -> None:
        c = self.cards[name] = MediaCard(self.app, self.opener if name == "" else None)
        c.outer.connect("notify::visible", self.closed)
        self.append(c.outer)

    def closed(self, outer: Gtk.Revealer, _p) -> None:
        """Drop a card once it has closed."""
        if not outer.get_visible() and outer.get_parent() is self and all(c.outer is not outer for c in self.cards.values()):
            self.remove(outer)

    def rename(self, old: str, new: str) -> None:
        c = self.cards.pop(old)
        c.opener = None if new else self.opener
        self.cards[new] = c

    def update(self, sort: bool = False) -> None:
        live = self.app.mpris.live() if self.app.mpris else []
        there = {p.name: p for p in live}
        gone = [n for n in self.cards if n and n not in there]
        music = [p.name for p in live if p.kind() == "music"]
        if self.opener:
            new = [n for n in music if n not in self.cards]
            if "" in self.cards and new:
                self.rename("", new[0])
            elif "" not in self.cards and not music:
                if gone:
                    self.rename(gone.pop(0), "")
                else:
                    self.add("")
            elif "" in self.cards and music:             # a player that was there became music
                gone.append("")
        for n in gone:
            c = self.cards.pop(n)
            c.opener = None
            c.update(None)
            if not c.outer.get_visible():
                self.closed(c.outer, None)
        for p in live:
            if p.name not in self.cards:
                self.add(p.name)
        if sort:
            prev = None
            for n in (*there, *(n for n in self.cards if n not in there)):
                c = self.cards[n] = self.cards.pop(n)
                self.reorder_child_after(c.outer, prev)
                prev = c.outer
        for n, c in self.cards.items():
            c.update(there.get(n))

    def tick(self) -> None:
        for c in self.cards.values():
            c.tick()

    @property
    def players(self) -> list[Player]:
        return [c.player for c in self.cards.values() if c.player]


class Media(Panel):
    name = "media"
    interval = 1000

    def build(self) -> None:
        # Without a player, one line says so. If a part of the user's own names a player
        # (MediaLocal.player), a card stays, and a click on it starts that player.
        self.parts: list[Part] = []
        for cls in MEDIA_PARTS:
            try:
                self.parts.append(cls(self))
            except Exception as e:  # noqa: BLE001 - a broken part of one's own never takes MEDIA down
                own_fault(e, cls.__name__)
        own = next((p for p in self.parts if str(getattr(p, "player", "") or "").strip()), None)
        opener = None
        if own is not None:
            cmd = str(own.player).split()
            opener = (str(getattr(own, "player_name", "") or cmd[0]), lambda c=cmd: launch(*c))
        self.cards = MediaCards(self.app, opener)
        self.body.append(self.cards)
        self.none = note("Nothing playing")
        self.none.add_css_class("lead")
        self.body.append(self.none)
        for p in self.parts:
            self.body.append(p.box)
        self.app.media_listeners.append(self.show)

    def each(self, what: str) -> None:
        """Call `what` on the user's own parts. One that raises is left out. quick.log says why."""
        for p in list(self.parts):
            try:
                getattr(p, what)()
            except Exception as e:  # noqa: BLE001
                own_fault(e, f"{type(p).__name__}.{what}")
                self.parts.remove(p)
                p.box.set_visible(False)

    def refresh(self) -> None:
        self.cards.tick()
        self.each("refresh")

    def opened(self) -> None:
        self.show(sort=True)
        self.each("opened")

    def closed(self) -> None:
        self.each("closed")

    def show(self, sort: bool = False) -> None:
        self.cards.update(sort)
        there = self.cards.players
        self.none.set_visible(not self.cards.cards)
        n = sum(1 for p in there if p.status == "Playing")
        self.sub(f"{n} playing" if n else "paused" if there else "")
