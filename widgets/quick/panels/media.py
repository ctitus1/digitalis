"""MEDIA: what is playing, with its cover. AUDIO shows the same cards."""
from __future__ import annotations

import sys
import threading
from typing import TYPE_CHECKING

import gi
from gi.repository import Gdk, Gio, GLib, Gtk

from common import labels
from common.labels import PANEL_MS, SEP

from .core import launch
from .ui import G, box, button, lbl, name_it, note, press, section
from .base import LOCAL_PANEL, MEDIA_PARTS, Panel, Part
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
    """A slot for music or video: cover, title, artist, time, source and buttons.

    A click on the left part goes to the player's window. The slot is visible only while there is a
    player of its kind. With `opener`, a player's name and a function that starts it, it stays: it
    says "Nothing playing", and a click starts the player.
    """

    def __init__(self, app: "Quick", kind: str, opener: tuple | None = None):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.app, self.kind, self.opener = app, kind, opener
        self.player: Player | None = None
        self.art_url = None
        self.add_css_class("quick-media")
        self.head = section("MUSIC" if kind == "music" else "VIDEO")
        self.src = lbl("", "quick-tag", 1.0)
        self.head.append(self.src)
        row = box(cls="quick-media-row")            # no gap: the title's button touches PREVIOUS
        info = box(spacing=10)
        self.art = Gtk.Image()
        self.art.set_pixel_size(44)
        self.art.set_overflow(Gtk.Overflow.HIDDEN)
        self.art.add_css_class("quick-art")
        self.art_glyph = lbl(G["music"] if kind == "music" else G["video"], "quick-art-glyph", 0.5)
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
        for b, tip in ((self.prev, "Previous"), (self.play, "Play or pause"), (self.next, "Next")):
            name_it(b, tip)
            ctl.append(b)
        row.append(self.info)
        row.append(ctl)
        self.bar = Gtk.ProgressBar()
        self.bar.add_css_class("quick-media-bar")
        self.append(self.head)
        self.append(row)
        self.append(self.bar)
        # The panel holds this revealer: a slot opens and closes with its player, so the card's
        # height eases.
        self.outer = Gtk.Revealer(transition_type=Gtk.RevealerTransitionType.SLIDE_DOWN,
                                  transition_duration=PANEL_MS, visible=False)
        self.outer.set_child(self)
        self.outer.connect("notify::child-revealed",
                           lambda r, _p: r.set_visible(r.get_reveal_child() or r.get_child_revealed()))
        self.update()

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

    def update(self) -> None:
        mp = self.app.mpris
        p = mp.pick(self.kind) if mp else None
        self.player = p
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
        pos = labels.mmss(p.position())
        clock = f"{pos} / {labels.mmss(p.length)}" if p.length else pos
        self.sub.set_text(p.artist or "")
        self.time.set_text(clock)
        self.time.set_visible(True)
        # Without a length, the bar keeps its 10 px. A browser often gives the length a moment after
        # the title, and the card would grow.
        self.bar.set_visible(True)
        self.bar.set_opacity(1.0 if p.length else 0.0)
        if p.length:
            self.bar.set_fraction(max(0.0, min(1.0, p.position() / p.length)))


class Media(Panel):
    name = "media"
    steady = True
    interval = 1000

    def build(self) -> None:
        # A slot is visible while a player of its kind plays or is paused. With neither, one line
        # says so. If a part of the user's own names a player (MediaLocal.player), the music slot
        # stays, and a click on it starts that player.
        self.parts: list[Part] = []
        for cls in MEDIA_PARTS:
            try:
                self.parts.append(cls(self))
            except Exception as e:  # noqa: BLE001 - a broken part of one's own never takes MEDIA down
                print(f"quick: {LOCAL_PANEL}: {cls.__name__}: {e!r}", file=sys.stderr, flush=True)
        own = next((p for p in self.parts if str(getattr(p, "player", "") or "").strip()), None)
        opener = None
        if own is not None:
            cmd = str(own.player).split()
            opener = (str(getattr(own, "player_name", "") or cmd[0]), lambda c=cmd: launch(*c))
        self.cards = [MediaCard(self.app, "music", opener=opener), MediaCard(self.app, "video")]
        for c in self.cards:
            self.body.append(c.outer)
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
                print(f"quick: {LOCAL_PANEL}: {type(p).__name__}.{what}: {e!r}", file=sys.stderr, flush=True)
                self.parts.remove(p)
                p.box.set_visible(False)

    def refresh(self) -> None:
        for c in self.cards:
            c.tick()
        self.each("refresh")

    def opened(self) -> None:
        self.show()
        self.each("opened")

    def closed(self) -> None:
        self.each("closed")

    def show(self) -> None:
        for c in self.cards:
            c.update()
        self.none.set_visible(not any(c.player or c.opener for c in self.cards))
        n = sum(1 for c in self.cards if c.player and c.player.status == "Playing")
        self.sub(f"{n} playing" if n else "paused" if any(c.player for c in self.cards) else "")
