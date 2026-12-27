#!/usr/bin/python3
"""The overview: the windows of a workspace in a grid, above a strip with the workspaces.

It starts hidden with the session. Each opening asks Hyprland what there is and takes a picture of
every window. The first frame waits up to SHOW_WAIT for the visible ones, so that it matches the
screen. The layer is there before that, see-through, and has the keyboard: what is typed meanwhile
goes to the search and not to the window behind. It comes once Hyprland has drawn the pictures: see
take_screen().

- No call to Hyprland runs on the UI thread: use ask() for dispatches in order, work() for the rest.
- On the way to a window, release the keyboard first: Hyprland ignores a change of focus while a
  layer holds it. The pointer goes onto the window too. Focus follows it, so a pointer left over
  another window would give that one focus at the next touch.

cards.py has the cards and where they go, view.py draws them, capture.py takes the pictures.

`digitalis overview` sends the words in common/protocol.py to overview.sock.
SIGUSR2 reads the colours again. SIGTERM exits. For the user: docs/reference/windows.md#overview
"""
from __future__ import annotations

import math
import os
import queue
import signal
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # widgets/: common
from common import env as _env  # noqa: E402  (first: gtk4-layer-shell must load before GTK)

LAYER_LIB = _env.preload_layer_shell()

import gi  # noqa: E402

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Gsk", "4.0")
gi.require_version("Graphene", "1.0")
from gi.repository import Gdk, Gio, GLib, Gtk  # noqa: E402
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # widgets/: common
from common import hypr as ipc  # noqa: E402
from common import modal, motion  # noqa: E402
from common.keep import keep  # noqa: E402
from common import find, resident, words  # noqa: E402
from common.current import colours  # noqa: E402

import cairo  # noqa: E402  (for set_input)
gi.require_foreign("cairo")

LayerShell = _env.layer_shell()

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "zones"))
import place  # noqa: E402
from capture import ABGR8888, ARGB8888, XBGR8888, XRGB8888, Capture, GpuPicture  # noqa: E402
from cards import (CLOSE, DESK_LABEL, FADE, HOVER, LABEL, OPEN, REFLOW, SCRATCH, STILL_AFTER, Card, Desk, Tween, arrange,  # noqa: E402
                   cover, in_strip, listed, moving_times, now, one_line, place_desks, stacking)
from view import LIFT, View  # noqa: E402

HOME = Path.home()
RUN = _env.runtime_dir()                # never a guessable name in /tmp
SOCK = RUN / "overview.sock"
MARK = RUN / "overview"

FORMATS = {ARGB8888: Gdk.MemoryFormat.B8G8R8A8_PREMULTIPLIED, XRGB8888: Gdk.MemoryFormat.B8G8R8X8,
           ABGR8888: Gdk.MemoryFormat.R8G8B8A8_PREMULTIPLIED, XBGR8888: Gdk.MemoryFormat.R8G8B8X8}
GPU_FORMATS = (0x34325241, 0x34325258, 0x34324241, 0x34324258)     # the same four as dmabufs: AR24, XR24, AB24, XB24

HEARTBEAT = 400                           # ms between touches of MARK while it is open
SHOW_WAIT = 0.15                          # s to wait for the pictures of the visible windows
CLOSE_WAIT = 1.5                          # s until a window asked to close counts as refusing
# s. Windows get a new picture REGRAB after a resize, once Hyprland's 320 ms animation is over,
# and after a mode switch, once the apps have restyled. After a resize, one that still has the
# wrong shape is taken again every RETRY, TRIES times in all.
REGRAB, RETRY, TRIES = .35, .15, 3
KEYS_WAIT = 0.04                          # s until it takes the keyboard, drawn or not
UNSEEN = 20                               # tries, 50 ms apart, for a screen that GDK doesn't have yet
STILL_SWITCH = 0.085                      # s that it covers a change of workspace without motion
CARRY = 0.5                               # s that a file dragged from a program rests on a card
PEEK = 0.22                               # s the pointer rests on a tile until the grid shows it
DRAG_START = 8                            # px that the pointer moves before a card lifts
DRAG_W, DRAG_H = 300, 220                 # px that a lifted card fits in; the strip stays visible
SCROLL_GAP = 0.18                         # s between two steps by scrolling: a flick is one
CLOSE_BOX, CLOSE_IN = 22, 8               # px: the close button, and its distance from the corner
MOVING = .27                              # s, if Hyprland can't be asked; its slide takes 0.3

# Alt with one of these keys (by keycode: the number row, S and `) sends the lit window there. With
# Super too, the modal submap in guard.conf takes the key and posts SEND_EVENT and the target.
SEND_KEYS = {**{9 + n: n for n in range(1, 11)}, 39: "special:scratch", 49: "special:dropdown"}
SEND_EVENT = b"custom>>digitalis:send:"

# The hints as (key, word, rank). If they don't fit, the highest ranks are left out first.
# The cheat sheet has the keys for the scratchpad and the drop-down.
HINTS_GRID = (("CLICK", "GO TO", 1), ("DRAG", "MOVE OR SWAP", 2), ("ALT+1–0", "TO WORKSPACE", 5),
              ("DEL", "CLOSE WINDOW", 4), ("SCROLL", "WORKSPACES", 6), ("TYPE", "SEARCH ALL", 3), ("ESC", "CLOSE", 0))
# while a card is dragged: where it can be dropped
HINTS_DRAG = (("WORKSPACE", "MOVE THERE", 1), ("+", "NEW WORKSPACE", 3), ("WINDOW", "SWAP", 2), ("ESC", "CANCEL", 0))


def tell(*cmds: str) -> str:
    """Send dispatches to Hyprland. Runs on the io thread: see Overview.ask().

    If Hyprland can't be reached, the action is lost and the overview goes on.
    """
    try:
        if len(cmds) == 1:
            return place.hypr(cmds[0])
        place.batch(*cmds)
        return "ok"
    except OSError as e:
        print("overview: hyprland:", repr(e), file=sys.stderr, flush=True)
        return ""


def gdk_monitor(name: str) -> Gdk.Monitor | None:
    """Return GDK's monitor for a Hyprland output name, which is also its connector, or None."""
    return next((g for g in Gdk.Display.get_default().get_monitors() if g.get_connector() == name), None)


class Overview(Gtk.Application):
    def __init__(self, show: bool):
        super().__init__(application_id=None, flags=Gio.ApplicationFlags.NON_UNIQUE)
        self.show_at_start = show
        self.pal = colours()
        self.state = "hidden"                 # hidden | waiting | open | closing
        self.gen = 0
        self.cards: list[Card] = []
        self.sel: Card | None = None
        self.pointer = False                  # the pointer lit the card, not the keys
        self.over_close = False
        self.press: tuple | None = None
        self.filter = ""
        self.wanted: list[str] = []           # its words, as find.fold() has them
        self.mon: dict | None = None
        self.bgt, self.labt = Tween(0.0), Tween(0.0)     # the backdrop; labels, frames and hints
        self.bg = self.lab = 0.0
        # These ease in and out too: the accent of the close button, the search line, a new set of
        # hints, and the sentence of an empty grid.
        self.hott, self.filt, self.hintt, self.empt = Tween(0.0), Tween(0.0), Tween(1.0), Tween(0.0)
        self.hot = self.fa = self.ea = 0.0
        self.ha = 1.0
        self.typed = ""                       # the search text, kept while its line fades out
        self.hints, self.hints_was = HINTS_GRID, None
        self.empty_txt = "", ""              # what is so, and what to do
        self.pending: set[Card] = set()      # cards whose pictures the first frame waits for
        self.nameless: set[str] = set()       # windows without a card: no class or title yet
        self.looking: dict[str, object] = {}  # windows being asked about, by address; see look()
        self.mons: dict[int, tuple] = {}      # each screen's place from this one, its name and workspace
        self.cur: int | None = None           # the workspace on the screen when it opened
        self.ws_names: dict[int, str] = {}    # names of the special and the named workspaces
        self.spec: int | None = None          # the special workspace visible over it
        self.view_ws: int | None = None       # the workspace in the grid
        self.desks: list[Desk] = []
        self.desks_out: list[Desk] = []       # tiles of emptied workspaces, shrinking away
        self.hdesk: Desk | None = None        # the tile under the pointer
        self.dsel: Desk | None = None         # the tile that the keys are on
        self.peek_src = 0
        self.over: Card | Desk | None = None   # what a drag of a program's own rests on
        self.over_src = 0
        self.rest: tuple | None = None         # where it rests, None as it comes in
        self.grid_bottom = 200.0
        self.ptr: tuple | None = None         # where the pointer is, None if not over the overview
        self.act: str | None = ""             # the window with focus at the opening; None if closed since
        self.newest: str | None = None        # a window opened on this workspace meanwhile
        self.target: str | None = None        # the window to focus while closing
        self.target_float = False
        self.carry: tuple | None = None       # where the pointer goes on it, in layout px
        self.drag: dict | None = None         # the lifted card: see lift()
        self.scroll_acc, self.scrolled = 0.0, 0.0
        self.held: set[int] = set()           # keys that are down: another press is a repeat
        self.early: list[tuple] = []          # keys pressed while it waits to show: see show()
        self.want_ws = None                   # the workspace to go to while closing, or "new"
        self.close_by = 0.0                   # frame time at which a close ends in any case
        self.handing = False                  # the view changed, and focus isn't there yet: stay mapped
        self.faded = False                    # this close follows a change of the screen: see leave()
        self.dest_ws = None                   # the workspace that the close goes to
        self.reopen = False                   # open again once this close is over
        self.jobs: queue.Queue = queue.Queue()
        self.io: queue.Queue = queue.Queue()  # calls to Hyprland in order: see ask()
        self.homing: list[Card] = []          # cards flying home onto their windows
        self.reading = False                  # opening: Hyprland is being asked, see begin()
        self.reread = False                   # ... and the screen changed meanwhile: ask again
        self.gpu_formats: list[int] = []      # what GTK can show from a linear dmabuf
        # WORKAROUND(hyprland 0.53, docs/decisions/0029-window-pictures.md): Hyprland leaves the
        # rotation of a screen out of a GPU buffer. Windows on these go through shared memory.
        self.turned: set[int] = set()
        self.unseen = 0                       # tries for a screen that GDK doesn't have: see begin()
        self.regrab_src = 0                   # the timer of regrab()
        self.pal_at = -1e9                    # when the mode's colours last changed: see on_reload()
        self.pics_old = False                 # they show the previous mode: see fresh_pictures()
        self.mark_src = 0                     # the timer of heartbeat()
        self.layer = False
        self.focused_mon = ""                 # the screen with focus, by Hyprland's events
        self.on_screen: Gdk.Monitor | None = None      # the one the layer is set to
        self.moving = {}                      # s until each of Hyprland's animations is at rest
        self.unlit = 0.0                      # how much of a window without focus is see-through
        self.still_at = 0.0                   # time.monotonic() when Hyprland's windows are at rest
        self.connect("activate", self.build)

    # ui ---------------------------------------------------------------------
    def build(self, _app) -> None:
        self.hold()
        _env.steady_icons()
        _env.steady_theme()                  # it draws nothing of the theme's
        css = Gtk.CssProvider()
        css.load_from_string("window.overview { background: transparent; }")
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), css, Gtk.STYLE_PROVIDER_PRIORITY_USER)
        # Without layer surfaces it would be a tiled window that holds the keyboard. Don't run then.
        self.layer = bool(LAYER_LIB and LayerShell is not None and LayerShell.is_supported())
        if not self.layer:
            print("overview: no layer surfaces here (gtk4-layer-shell missing, or the compositor lacks "
                  "wlr-layer-shell): not starting", file=sys.stderr, flush=True)
            self.quit()
            return
        win = Gtk.Window(application=self)
        win.add_css_class("overview")
        win.set_title("Overview")             # for screen readers
        win.set_decorated(False)
        LayerShell.init_for_window(win)
        LayerShell.set_namespace(win, "digitalis-overview")
        LayerShell.set_layer(win, LayerShell.Layer.OVERLAY)
        for edge in (LayerShell.Edge.TOP, LayerShell.Edge.BOTTOM, LayerShell.Edge.LEFT, LayerShell.Edge.RIGHT):
            LayerShell.set_anchor(win, edge, True)
        LayerShell.set_exclusive_zone(win, -1)
        # close: a menu, the console or a pinned panel over it, or Super+Ctrl+Escape, closes it as
        # Esc does. front=False: on_workspace() handles a workspace switch.
        modal.keyboard(win, LayerShell.KeyboardMode.NONE, close=lambda: self.command(["close"]), front=False)
        self.view = View(self)
        self.view.set_hexpand(True)
        self.view.set_vexpand(True)
        win.set_child(self.view)
        self.win = win

        motion = Gtk.EventControllerMotion()
        motion.connect("enter", lambda _c, x, y: setattr(self, "ptr", (x, y)))
        motion.connect("motion", self.on_motion)
        motion.connect("leave", lambda *_: self.on_motion(None, -1, -1))
        self.view.add_controller(motion)
        # One gesture for clicks and drags, because a click gesture reports no release once the
        # pointer has moved. A click is a drag that went nowhere.
        click = Gtk.GestureDrag()
        click.set_button(0)
        click.connect("drag-begin", self.on_press)
        click.connect("drag-end", self.on_release)
        click.connect("cancel", lambda *_: self.cancel_drag())
        self.view.add_controller(click)
        # Something dragged from a program, such as a file, goes along to where it rests.
        carry = Gtk.DropControllerMotion()
        carry.connect("enter", lambda *_: setattr(self, "rest", None))      # its place is 0, 0
        carry.connect("motion", lambda _c, x, y: self.on_carried(x, y))
        carry.connect("leave", lambda _c: self.on_carried(-1, -1))
        self.view.add_controller(carry)
        scroll = Gtk.EventControllerScroll.new(Gtk.EventControllerScrollFlags.BOTH_AXES)
        scroll.connect("scroll", self.on_scroll)
        self.view.add_controller(scroll)
        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", self.on_key)
        keys.connect("key-released", lambda _c, _kv, code, _m: self.held.discard(code))
        win.add_controller(keys)
        # Accents made with a dead key or Compose, and input methods. on_key() asks it for text.
        self.im = Gtk.IMMulticontext()
        self.im.set_client_widget(self.view)
        self.im.connect("commit", lambda _im, text: self.add_text(text))
        self.im.connect("preedit-changed", self.on_preedit)
        self.composing = ""                   # what the input method shows of an unfinished character
        # Keep the list: its signals end with the object.
        self.screens = Gdk.Display.get_default().get_monitors()
        self.screens.connect("items-changed", self.screens_changed)
        # The tick runs only while something moves: kick() adds it, on_tick() ends it. If it stayed,
        # GTK would call it on every frame for nothing.
        self.tick_id = 0
        Tween.wake = self.kick

        can = Gdk.Display.get_default().get_dmabuf_formats()
        self.gpu_formats = [f for f in GPU_FORMATS if can.contains(f, 0)]        # 0: linear

        RUN.mkdir(parents=True, exist_ok=True)
        resident.on_signal(signal.SIGUSR2, self.on_reload, stay=True)
        resident.on_signal(signal.SIGTERM, self.quit)
        resident.on_signal(signal.SIGINT, self.quit)
        resident.write_pid("overview")
        words.serve(SOCK, self.command)
        threading.Thread(target=self.grabber, daemon=True).start()
        threading.Thread(target=self.events, daemon=True).start()
        threading.Thread(target=self.io_loop, daemon=True).start()
        if self.show_at_start:
            GLib.idle_add(lambda: (self.open(), False)[1])
        else:
            GLib.idle_add(self.warm_icons)

    def warm_icons(self) -> bool:
        """Look up the icons of the open windows at the start, for the first opening."""
        def io() -> None:
            classes = dict.fromkeys(k.get("class") or k.get("initialClass") or ""
                                    for k in place.hj("clients") or [] if isinstance(k, dict))
            GLib.idle_add(lambda: (self.view.warm(classes), False)[1])
        self.work(io)
        return False

    def ask(self, *cmds: str) -> None:
        """Send dispatches in order on the io thread, so that no frame waits for Hyprland.

        resync() reads on the same thread and sees what they did.
        """
        self.io.put((tell, cmds))

    def io_loop(self) -> None:
        while True:
            fn, args = self.io.get()
            try:
                fn(*args)
            except Exception as e:                # noqa: BLE001  (the thread has to go on)
                print("overview: io:", repr(e), file=sys.stderr, flush=True)

    def on_reload(self) -> bool:
        """Take the mode's new colours, on SIGUSR2.

        The pictures show the windows in the previous mode. Take them again REGRAB later, once the
        apps have restyled. Not for IRIDIUM's own steps, which come several times a second.
        """
        old, new = self.pal, colours()
        # Into or out of IRIDIUM is a switch. Only from drift to drift is a step.
        switched = new.get("primary") != old.get("primary") and not (new.get("drift") and old.get("drift"))
        if switched:
            self.pal_at = now()
            self.pics_old = self.state in ("waiting", "closing")      # see fresh_pictures()
        if self.state == "open" and switched:
            for c in self.cards:
                if not c.gone:
                    c.redo = max(c.redo, 1)
            if self.regrab_src:                # a timer set by a move could be too early for the apps
                GLib.source_remove(self.regrab_src)
                self.regrab_src = 0
            self.regrab_later(REGRAB)
        self.pal = new                         # last: after an error above, the next signal does it all
        self.view.queue_draw()
        return True

    def quit(self) -> None:  # noqa: D401
        if not self.layer:
            super().quit()                    # it never started: there is nothing to remove
            return
        resident.drop_pid("overview", SOCK, MARK)
        super().quit()

    # commands -----------------------------------------------------------------
    def command(self, said: list[str]) -> None:
        """Do one of overview.sock's words (common/protocol.py)."""
        msg = said[0]
        if msg == "toggle":
            if self.state in ("open", "waiting"):
                self.leave(None)
            elif self.state == "closing" and self.reopen:
                self.reopen = False            # toggled twice while it closes: it stays closed
            else:
                self.open()
        elif msg == "open":
            self.open()
        elif msg == "close":
            self.reopen = False
            self.leave(None)

    # pictures -------------------------------------------------------------------
    def grabber(self) -> None:
        """Take the pictures of each batch in `jobs`, for on_pic(). Runs on a thread of its own."""
        cap = None
        while True:
            # Leave out windows that have closed since, and cards of an overview that is over.
            cards = {c.addr: c for c in self.jobs.get() if c.addr and c in self.cards}
            if not cards:
                continue
            try:
                if cap is None:
                    cap = Capture(self.gpu_formats)

                def got(addr, pic, cards=cards):
                    GLib.idle_add(self.on_pic, cards[addr], pic if isinstance(pic, GpuPicture) else self.memory(pic),
                                  bool(pic and pic.flipped), pic and pic.ground)
                plain = {a for a, c in cards.items() if c.plain or c.mon_id in self.turned}
                # WORKAROUND(ghostty 1.4): it doesn't draw while its workspace is hidden. One that
                # got bigger there shows its old text in a corner of the new size.
                terminals = {a for a, c in cards.items() if c.ghostty}
                cap.grab_many(list(cards), got, wrap=self.mapped, plain=plain, terminals=terminals,
                              drawn=lambda gen=self.gen: GLib.idle_add(self.take_screen, gen))
            except Exception as e:                # noqa: BLE001  (the thread has to go on)
                # Open a new connection next time. The cards of this batch keep their icons.
                print("overview: capture:", repr(e), file=sys.stderr, flush=True)
                if cap:
                    cap.close()
                cap = None
                for c in cards.values():
                    GLib.idle_add(self.on_pic, c, None, False)

    @staticmethod
    def memory(pic) -> Gdk.Texture | None:
        """Return a picture in shared memory as a texture, or None."""
        if pic is None:
            return None
        try:
            data = pic.data if isinstance(pic.data, GLib.Bytes) else GLib.Bytes.new(pic.data)
            return Gdk.MemoryTexture.new(pic.width, pic.height, FORMATS[pic.fmt], data, pic.stride)
        except (GLib.Error, KeyError, TypeError):
            return None

    @staticmethod
    def shared(pic: GpuPicture) -> Gdk.Texture | None:
        """Return a picture on the GPU as a texture that uses the same memory, or None if GTK can't.

        Call it on the UI thread. It takes over the fd, which is closed with the texture.
        """
        b = Gdk.DmabufTextureBuilder()
        b.set_display(Gdk.Display.get_default())
        b.set_width(pic.width)
        b.set_height(pic.height)
        b.set_fourcc(pic.fourcc)
        b.set_modifier(0)                      # linear
        b.set_premultiplied(True)
        b.set_n_planes(1)
        b.set_fd(0, pic.fd)
        b.set_stride(0, pic.stride)
        b.set_offset(0, pic.offset)
        tex = None
        try:
            tex = b.build(None, None)
        except GLib.Error as e:
            print("overview: a GPU picture:", e.message, file=sys.stderr, flush=True)
        if tex is None:
            os.close(pic.fd)
        else:                                  # PyGObject passes no data to build()'s own callback
            tex.weak_ref(os.close, pic.fd)
        return tex

    @staticmethod
    def mapped(fd: int, _size: int) -> GLib.Bytes:
        """Map the buffer as the texture's memory. A full-screen window has 16 MB, so don't copy."""
        return GLib.MappedFile.new_from_fd(fd, False).get_bytes()

    def on_pic(self, c: Card, tex, flip: bool, ground: str | None = None) -> bool:
        if isinstance(tex, GpuPicture):
            tex = self.shared(tex)
            if tex is None:
                c.plain, c.redo = True, max(c.redo, 1)
        if c not in self.cards or c.gone:      # its address can be another window's by now
            return False
        if tex is not None:
            if self.state == "waiting":
                c.pic.set(1.0)
            elif c.tex is not None:
                # Taken again after a resize or a mode switch: fade in over the last one.
                c.old = (c.tex, c.flip, c.ground)
                c.pic.set(0.0)
                c.pic.to(1.0, FADE)
            else:
                c.pic.to(1.0, FADE)
            c.tex, c.flip, c.ground = tex, flip, ground
        elif c.tex is None and not c.asked_again:
            c.asked_again, c.redo = True, TRIES   # none in time, on a busy computer
        if c.redo:
            if tex is not None and not c.off_shape():
                c.redo = 0
            else:
                self.regrab_later(RETRY)      # taken mid-animation, or it failed: once more
        self.pending.discard(c)
        if self.state == "waiting" and not self.pending:
            self.show()
        self.view.queue_draw()
        return False

    def regrab_later(self, wait: float) -> None:
        """Take the pictures of the cards with `redo` again in `wait` seconds, in one batch.

        If the timer is already set, it serves this request too.
        """
        if not self.regrab_src:
            self.regrab_src = GLib.timeout_add(int(wait * 1000), self.regrab)

    def regrab(self) -> bool:
        self.regrab_src = 0
        if self.state != "open":
            return False                       # closing: the cards fly home with what they have
        redo = [c for c in self.cards if c.redo and not c.gone]
        for c in redo:
            c.redo -= 1
        if redo:
            self.jobs.put(redo)
        return False

    # opening ----------------------------------------------------------------------
    def read_io(self, gen: int) -> None:
        """Ask Hyprland what the opening needs, for begin(). Runs on a worker."""
        got = ipc.answered("clients", "monitors", "activewindow", wanted=lambda: gen == self.gen) or (None,) * 3
        GLib.idle_add(self.begin, gen, *got)

    def read_screens(self, mons: list, own: dict) -> None:
        """Note where the screens are, seen from the overview's `own`, and what is on each."""
        self.mons = {}
        for m in mons:
            w, h = (m["height"], m["width"]) if m.get("transform", 0) % 2 else (m["width"], m["height"])
            s = m.get("scale") or 1
            self.mons[m["id"]] = ((m["x"] - own["x"], m["y"] - own["y"], w / s, h / s), m["name"], (m.get("activeWorkspace") or {}).get("id"))
            if (ws := m.get("activeWorkspace") or {}).get("id", 0) < 0:
                self.ws_names[ws["id"]] = ws.get("name", "")

    def read(self, clients, mons, active) -> tuple | None:
        if not isinstance(clients, list) or not mons or not isinstance(mons, list):
            return None
        mon = next((m for m in mons if m.get("focused")), mons[0])
        self.read_screens(mons, mon)
        self.turned = {m["id"] for m in mons if m.get("transform")}
        place.logical(mon)
        gm = mon["gm"] = gdk_monitor(mon["name"])
        if gm is not None:
            # GDK's logical size is exact. Hyprland's JSON rounds the scale to two decimals: 2560 px
            # at 1.33 would be 1925 px wide instead of 1920, and the grid off centre.
            geo = gm.get_geometry()
            mon["lw"], mon["lh"] = geo.width, geo.height
        # Device pixels for one logical pixel, exactly.
        mon["px"] = mon["width"] / max(1, mon["lh"] if mon.get("transform", 0) % 2 else mon["lw"])
        aws = mon.get("activeWorkspace") or {}
        cur = aws.get("id")
        if isinstance(cur, int) and cur < 0:
            self.ws_names[cur] = aws.get("name", "")
        spec = (mon.get("specialWorkspace") or {}).get("id") or None
        if spec:
            self.ws_names[spec] = mon["specialWorkspace"].get("name", "")
        act = (active if isinstance(active, dict) else {}).get("address", "")
        cards = []
        self.nameless = set()
        for k in clients:
            if not listed(k):
                if k.get("mapped", True) and not (k.get("class") or k.get("title")):
                    self.nameless.add(k.get("address"))       # it may get one soon: see on_title()
                continue
            ws = (k.get("workspace") or {}).get("id")
            here = k.get("monitor") == mon["id"] and (ws in (cur, spec) or bool(k.get("pinned")))
            c = Card(k, mon, here)
            if c.ws < 0:
                self.ws_names[c.ws] = c.ws_name
            cards.append(c)
        cover(cards, spec)
        H = mon["lh"]

        def spot(c: Card) -> tuple:
            return c.real[1] + c.real[3] / 2 > H * .55, c.real[0]      # reading order: top, then bottom
        on = sorted((c for c in cards if c.here), key=spot)
        off = sorted((c for c in cards if not c.here), key=lambda c: (c.ws < 0, abs(c.ws), spot(c)))
        return on + off, mon, act, cur, spec

    def open(self) -> None:
        if self.state in ("open", "waiting") or modal.refused():   # not over a password prompt
            return
        if self.state == "closing":
            if not self.turn_back():
                self.reopen = True             # once this close is over: see hide()
            return
        self.reopen = False
        self.pics_old = False                  # new ones are taken now
        self.gen += 1
        self.state = "waiting"                 # a toggle drops the answer: see leave()
        self.reading = True                    # a change has it asked again: see on_workspace()
        self.reread, self.unseen = False, 0
        self.looking = {}
        self.cards, self.mon = [], None        # screens_changed() must not go by the last screen
        self.held.clear()
        self.early.clear()
        self.ptr = None
        GLib.timeout_add(int(KEYS_WAIT * 1000), self.take_screen, self.gen)
        self.work(self.read_io, self.gen)

    def go_to_screen(self, gm: Gdk.Monitor | None) -> None:
        if gm is not None and gm is not self.on_screen:
            self.on_screen = gm
            LayerShell.set_monitor(self.win, gm)

    def take_screen(self, gen: int) -> bool:
        """Map the layer, see-through, and take the keyboard. Only the first call of an opening does.

        Not before Hyprland has drawn the pictures, if that is soon: the GPU would do them after the
        layer's first frame, and the cards came up empty. The layer has its full size from the start.
        Hyprland gave one of a single pixel the keys 0.1 s later.
        """
        if gen != self.gen or self.state != "waiting" or self.win.get_visible():
            return False
        if modal.refused():                    # a password prompt has come up meanwhile
            self.leave(None)
            return False
        self.im.reset()
        self.im.focus_in()
        self.go_to_screen(gdk_monitor(self.focused_mon))
        modal.keyboard(self.win, LayerShell.KeyboardMode.EXCLUSIVE)
        self.win.set_visible(True)
        self.set_input(True)                  # let_go() took the input region away
        self.view.queue_draw()
        return False

    def begin(self, gen: int, clients, mons, active) -> bool:
        """Make the cards and their grid from Hyprland's answers, and ask for the pictures."""
        if gen != self.gen or self.state != "waiting":
            return False
        if self.reread:
            # Something changed while Hyprland was asked, perhaps between its three answers. Ask
            # again, so that the cards fly out of what is on the screen now.
            self.reread = False
            self.work(self.read_io, gen)
            return False
        got = self.read(clients, mons, active)
        if got is not None and got[1]["gm"] is None:
            # GDK doesn't have this screen: it was just plugged in or unplugged. Opened now, the
            # overview would come up on another one. Ask again until both know the same screens.
            self.unseen += 1
            if self.unseen <= UNSEEN:
                GLib.timeout_add(50, lambda: (self.work(self.read_io, gen) if gen == self.gen and self.state == "waiting"
                                              else None, False)[1])
                return False
            print(f"overview: no screen {got[1].get('name')} to open on", file=sys.stderr, flush=True)
            got = None
        self.reading = False
        if got is None:
            self.leave(None)
            return False
        cards, mon, act, cur, spec = got
        self.cards, self.mon, self.filter, self.typed = cards, mon, "", ""
        self.filt.set(0.0)
        self.hints_was = None
        self.hintt.set(1.0)
        self.hott.set(0.0)
        self.cur, self.spec, self.view_ws = cur, spec, cur
        self.act, self.newest, self.target, self.carry = act, None, None, None
        self.want_ws = None
        self.desks, self.desks_out, self.hdesk, self.dsel = [], [], None, None
        self.stop_peek()
        self.refresh_desks()
        for c in cards:
            c.shown = self.in_grid(c)
        shown = [c for c in cards if c.shown]
        arrange(shown, mon["lw"], mon["lh"], self.grid_bottom, mon["px"])
        self.empty(not shown, at_once=True)
        self.hints = self.hints_now()
        self.sel = next((c for c in shown if c.addr == act), min(shown, key=lambda c: c.fh) if shown else None)
        self.pointer = self.over_close = False
        self.press = None
        self.view.warm(dict.fromkeys(c.cls for c in cards))
        self.pending = set(shown)
        if cards:
            self.jobs.put(cards)              # the visible windows first: see read()
        else:
            self.take_screen(gen)
        self.go_to_screen(mon["gm"])           # usually there already
        if not self.pending:
            self.show()
        else:
            GLib.timeout_add(int(SHOW_WAIT * 1000), lambda: (self.show() if gen == self.gen else None, False)[1])
        return False

    def set_filter(self, txt: str) -> None:
        """Set the search text. Its line eases in with the first letter and out with the last."""
        self.filter = txt
        self.wanted = find.words(txt)
        if txt or self.composing:
            self.typed = txt + self.composing
        self.filt.to(1.0 if txt or self.composing else 0.0, HOVER)
        self.rehint()

    def hints_now(self) -> tuple:
        """Return the hints for what can be done now."""
        if self.drag is not None:
            return HINTS_DRAG
        useful = [h for h in HINTS_GRID if h[1] in ("WORKSPACES", "SEARCH ALL", "CLOSE")] if self.empt.b else HINTS_GRID
        if self.filter:                         # Esc clears the search first
            return *(useful[:-1] if not self.empt.b else ()), ("ESC", "CLEAR", 0)
        return tuple(useful)

    def rehint(self) -> None:
        """Show the hints for a drag, a search or the grid. New ones wait for the others to fade."""
        want = self.hints_now()
        if [h[0] for h in want] == [h[0] for h in self.hints]:
            self.hints = want                   # only the word for Esc changed: don't blink for that
        elif want != self.hints:
            self.hints_was, self.hints = self.hints, want
            self.hintt.set(0.0)
            self.hintt.to(1.0, HOVER)

    def fresh_pictures(self) -> None:
        """Take the pictures again after a mode switch that on_reload() couldn't answer.

        It came just before the overview opened, while it waited for its pictures, or while it
        closed. The pictures may show the apps before they restyled. Wait until REGRAB after the
        switch.
        """
        if not self.pics_old and now() - self.pal_at >= REGRAB:
            return
        self.pics_old = False
        for c in self.cards:
            if not c.gone:
                c.redo = max(c.redo, 1)
        self.regrab_later(max(0.0, self.pal_at + REGRAB - now()))

    def turn_back(self) -> bool:
        """Turn a close under way back into an opening, in one motion. Return False if it can't.

        It can't if the close goes to another workspace or follows a change of the screen, because
        the windows it showed aren't there then.
        """
        tc = next((c for c in self.cards if c.addr == self.target), None)
        if self.want_ws is not None or self.faded or (tc is not None and not tc.here):
            return False
        self.gen += 1                          # cancels settle()
        if self.target:
            self.act = self.target             # it was chosen and has focus: Esc comes back to it
        self.target = self.carry = None
        t = now()
        self.state = "open"
        self.fresh_pictures()
        self.bgt.to(1.0, OPEN * .8, t)
        self.labt.to(1.0, OPEN * .6, t)
        for c in self.cards:
            if c.shown and not c.gone:
                c.pos.to(c.t, OPEN, t)
                c.alpha.to(1.0, FADE, t)
                c.veil.to(0.0, OPEN, t)
        self.relight()
        self.mark()
        if not self.mark_src:
            self.mark_src = GLib.timeout_add(HEARTBEAT, self.heartbeat)
        modal.keyboard(self.win, LayerShell.KeyboardMode.EXCLUSIVE)
        self.set_input(True)
        self.kick()
        return True

    def refresh_desks(self) -> None:
        """Update the strip: this screen's workspaces that have windows, the one on it, and the +.

        Numbered ones come first, then named ones. After the + comes the scratchpad if it holds
        something, and then the workspaces of the other screens.
        """
        mon = self.mon
        on: dict[int, set] = {m: set() for m in self.mons}
        for c in self.cards:
            if not c.gone and not c.away and in_strip(c.ws, c.ws_name) and c.mon_id in on:
                on[c.mon_id].add(c.ws)
        for m, (_place, _name, cur) in self.mons.items():
            if isinstance(cur, int) and in_strip(cur, self.ws_names.get(cur, "")):
                on[m].add(cur)
        old = {d.ws: d for d in self.desks_out}            # one that is shrinking away can come back
        old.update((d.ws, d) for d in self.desks)
        live = self.desks

        def group(m) -> list[Desk]:
            other, out = m != mon["id"], []
            for i in sorted(on[m], key=lambda i: (i < 0, abs(i))):
                d = old.get(i) or Desk(i, self.ws_names.get(i, ""))
                d.screen, d.on, d.first = self.mons[m][0], self.mons[m][1] if other else "", other and not out
                out.append(d)
            return out
        self.desks = [*group(mon["id"]), old.get(0) or Desk(0)]
        held = next((c for c in self.cards if c.ws_name == SCRATCH and not c.gone and not c.away), None)
        if held is not None:
            d = old.get(held.ws) or Desk(held.ws, SCRATCH)
            d.screen, d.first = (self.mons.get(held.mon_id) or self.mons[mon["id"]])[0], True
            self.desks.append(d)
        for m in self.mons:
            if m != mon["id"]:
                self.desks += group(m)
        self.desks_out = [d for d in self.desks_out if d not in self.desks]
        if self.state == "open":
            for d in live:
                if d not in self.desks and d.r[2] > 0:
                    # Its workspace is empty now. It shrinks into its middle while the others close
                    # up.
                    x, y, w, h = d.r
                    d.pos.to((x + w / 2, y, 0.0, h), REFLOW)
                    d.lit.to(0.0, HOVER)
                    self.desks_out.append(d)
        for d in self.desks:
            d.current = d.ws == self.cur
        if self.hdesk not in self.desks:
            self.hdesk = None
        if self.dsel not in self.desks:
            self.dsel = None
        top = place_desks(self.desks, mon["lw"], mon["lh"], now() if self.state == "open" else None, mon["px"])
        self.grid_bottom = mon["lh"] - top + 30

    def ws_ref(self, ws) -> str:
        """Return a workspace as Hyprland's dispatchers take it: its number, "empty" or name:NAME.

        They read a negative number as a step back from the current workspace.
        """
        if isinstance(ws, int) and ws < 0 and self.ws_names.get(ws):
            return "name:" + self.ws_names[ws]
        return str(ws)

    def ws_title(self, ws) -> str:
        """Return a workspace's number or name, for a sentence."""
        if isinstance(ws, int) and ws < 0:
            return self.ws_names.get(ws, "").split(":", 1)[-1] or str(ws)
        return str(ws)

    def in_grid(self, c: Card) -> bool:
        """Return whether the grid shows a card: on the workspace in view, or found by a search."""
        if c.gone or c.away:
            return False
        if self.filter:
            # Every word, in any order. A workspace is found by its whole name only, or "1" would find
            # each window of 1 and 10.
            text, places = c.text, (find.fold(c.ws_label), find.fold(c.ws_name.split(":", 1)[-1]))
            return find.fold(self.filter.strip()) in places or all(w in text for w in self.wanted)
        if self.view_ws == self.cur:
            return c.here
        return c.ws == self.view_ws

    def desk_cards(self, ws: int) -> list[Card]:
        """Return a workspace's cards in the order of its stack, the top one last."""
        return sorted((c for c in self.cards if c.ws == ws and not c.gone and not c.away),
                      key=stacking)

    @staticmethod
    def shrunk(t: tuple, k: float = .92) -> tuple:
        x, y, w, h = t
        return (x + w * (1 - k) / 2, y + h * (1 - k) / 2, w * k, h * k)

    def show(self) -> None:
        """Fly the cards out."""
        if self.state != "waiting":
            return
        self.take_screen(self.gen)
        if self.state != "waiting":
            return
        t = now()
        # While Hyprland moves windows, they aren't drawn where it says, so no card can fly out.
        still = time.monotonic() >= self.still_at
        for c in self.cards:
            c.lit.set(1.0 if c is self.sel else 0.0)
            if not c.shown:
                c.alpha.set(0.0)
                c.pic.set(1.0 if c.tex is not None else 0.0)
                c.frame(t)
                continue
            if c.here and c.tex is not None and still and not c.covered:
                # It stands in for its window: fly from exactly where that is.
                c.pos.set(tuple(c.real))
                c.alpha.set(1.0)
                c.veil.set(self.dimmed(c, self.act))
                c.veil.to(0.0, OPEN, t)
                c.pos.to(c.t, OPEN, t)
            else:
                # It can't stand in for its window (no picture yet, or not visible): grow in place.
                c.pos.set(self.shrunk(c.t))
                c.alpha.set(0.0)
                c.pos.to(c.t, OPEN, t)
                c.alpha.to(1.0, FADE, t + (.05 if c.here else .03))
            c.pic.set(1.0 if c.tex is not None else 0.0)
            c.icon_at = t + OPEN + FADE        # most pictures that are late come sooner
            c.frame(t)
        for d in self.desks:
            d.lit.set(0.0)
            d.frame(t)
        self.bgt.set(0.0)
        self.bgt.to(1.0, OPEN * .8, t)
        self.labt.set(0.0)
        self.labt.to(1.0, OPEN, t + OPEN * .35)
        self.bg = self.lab = 0.0
        self.state = "open"
        self.fresh_pictures()
        self.view.speak_soon()
        self.mark()
        if not self.mark_src:
            self.mark_src = GLib.timeout_add(HEARTBEAT, self.heartbeat)
        if any(c.tex is None for c in self.cards):
            GLib.timeout_add(int((OPEN + FADE) * 1000) + 20, lambda: (self.view.queue_draw(), False)[1])
        self.kick()
        self.view.queue_draw()
        early, self.early = self.early, []
        for pressed in early:
            self.key(*pressed)

    def dimmed(self, c: Card, focused: str | None) -> float:
        """Return how much Hyprland dims a window: only tiles without focus (rules.conf, floating-solid)."""
        return 0.0 if c.addr == focused or c.floating or c.fs & 2 else self.unlit

    def mark(self) -> None:
        try:
            MARK.touch()
        except OSError:
            pass

    def heartbeat(self) -> bool:
        """Touch MARK while open, so that the bar's panels don't open on hover.

        This needs a timer of its own, because the frame tick stops when nothing moves.
        """
        if self.state != "open":
            self.mark_src = 0
            return False
        self.mark()
        return True

    def kick(self) -> None:
        """Run the frame tick until everything is still. Tween.wake calls it on every change."""
        if self.state in ("open", "closing") and self.mon and not self.tick_id:
            self.tick_id = self.view.add_tick_callback(keep(self.on_tick))

    # closing ----------------------------------------------------------------------
    def leave(self, card: Card | None, switch=None, fade: bool = False, moved: bool = False) -> None:
        """Close the overview: go back, to a window or to a workspace.

        Cards of windows that will be visible fly home onto them. The others fade.

        Args:
            card: The window to go to.
            switch: The workspace to go to: a number, or "new" for an empty one.
            fade: The screen changed underneath, so every card only fades.
            moved: It changed to another workspace, and focus should go there.
        """
        if self.state == "waiting":
            # Nothing is drawn yet: only give the keyboard back. `faded`, as there is nothing to
            # turn back into; an opening meanwhile comes after hide().
            self.gen += 1
            self.state, self.faded, self.reading = "closing", True, False
            self.cards, self.mon, self.target, self.want_ws = [], None, None, None
            self.early.clear()
            if self.win.get_visible():
                modal.let_go(self.win, self.hide, moved=moved)
            else:
                self.state = "hidden"
            return
        if self.state != "open":
            return
        if self.drag is not None:
            self.cancel_drag()
        self.state = "closing"
        self.faded = fade
        self.stop_peek()
        t = now()
        land = CLOSE
        if not fade and (switch is not None or (card is not None and not card.here)):
            # Hyprland slides to the other workspace, starting about 25 ms from now. Keep the
            # backdrop over the slide, and land the cards when the windows under them come to rest.
            land = STILL_SWITCH if motion.still() else max(CLOSE, .055 + self.moving.get("workspaces", MOVING))
        self.close_by = t + land + .3
        if land != CLOSE:
            self.bgt.to(0.0, CLOSE * .6, t + land - .03, waits=True)
        else:
            self.bgt.to(0.0, CLOSE, t)
        self.labt.to(0.0, CLOSE * .45, t)
        self.let_go(leaving=True, moved=moved)
        self.target, self.carry = None, None
        self.want_ws = None
        frac = None
        if card is not None:
            self.target, self.target_float = card.addr, card.floating
            cx, cy, cw, ch = card.r
            if self.pointer and self.ptr and cx <= self.ptr[0] <= cx + cw and cy <= self.ptr[1] <= cy + ch:
                frac = (self.ptr[0] - cx) / max(cw, 1), (self.ptr[1] - cy) / max(ch, 1)
            dest_here, dest = card.here, card.ws
        elif switch is not None:
            # Not at once: see go_ws().
            self.want_ws = switch
            GLib.timeout_add(25, self.go_ws, self.gen)
            dest_here, dest = False, switch
        else:
            if not fade:
                tgt = self.newest or self.act
                # That one closed (None) or went to another workspace: take the last used one here.
                k = next((c for c in self.cards if c.addr == tgt), None)
                if tgt is None or (k is not None and not k.here):
                    here = [c for c in self.cards if c.here and not c.gone]
                    tgt = min(here, key=lambda c: c.fh).addr if here else None
                self.target = tgt or None
                self.target_float = False
            dest_here, dest = True, self.cur
        self.dest_ws = dest
        if not fade:
            # Ask once where every window is now. homed() turns the cards of windows that moved or
            # changed size since the opening, and focuses the window after that.
            self.work(self.home_io, self.gen, card is not None, t, land, frac)
        self.homing = []
        for c in self.cards:
            c.lit.to(0.0, CLOSE * .5, t)
            if c.gone or not c.shown:
                continue
            if not fade and c.tex is not None and not c.covered and (c is card or (c.here if dest_here else c.ws == dest and c.mon_id == self.mon["id"])):
                c.pos.to(tuple(c.real), land, t)
                c.alpha.to(1.0, land, t)
                c.veil.to(self.dimmed(c, self.target), land, t)
                self.homing.append(c)
            else:
                c.pos.to(self.shrunk(c.r, .96), CLOSE, t)
                c.alpha.to(0.0, CLOSE * .7, t)
        for d in self.desks:
            d.lit.to(0.0, CLOSE * .5, t)
        self.view.queue_draw()

    def let_go(self, leaving: bool = False, moved: bool = False) -> None:
        """Release the keyboard with the next frame.

        When a layer does that, Hyprland gives focus to what is under the pointer. If that is a
        surface that can't take it, such as this one while it fades, the window that had focus
        before gets it, and Hyprland shows that window's workspace.

        leaving: Take the input region away too, and release in the two steps of modal.let_go().
        Why: docs/decisions/0004-modal-submap.md
        """
        if leaving:
            self.set_input(False)
            self.handing = moved
            modal.let_go(self.win, self.handed, moved=moved)
        else:
            modal.keyboard(self.win, LayerShell.KeyboardMode.NONE)
        self.view.queue_draw()

    def handed(self) -> None:
        self.handing = False
        self.kick()

    def set_input(self, on: bool) -> None:
        surf = self.win.get_surface()
        if surf is not None:
            rect = cairo.RectangleInt(0, 0, 1 << 15, 1 << 15) if on else cairo.RectangleInt(0, 0, 0, 0)
            surf.set_input_region(cairo.Region(rect))

    def home_io(self, gen: int, chosen: bool, t0: float, land: float, frac) -> None:
        clients = place.hj("clients")
        pos = place.hj("cursorpos") if chosen and frac is None else None
        GLib.idle_add(self.homed, gen, clients, pos, chosen, t0, land, frac)

    def homed(self, gen: int, clients, cursor, chosen: bool, t0: float, land: float, frac) -> bool:
        """Turn the cards whose windows moved since the opening, then focus the chosen window.

        `clients` and `cursor` are Hyprland's answers to home_io().
        """
        if gen != self.gen or not self.mon:
            return False
        mon, real, floating = self.mon, {}, {}
        for k in clients if isinstance(clients, list) else []:
            try:
                real[k["address"]] = (k["at"][0] - mon["x"], k["at"][1] - mon["y"], k["size"][0], k["size"][1])
                floating[k["address"]] = bool(k.get("floating"))
            except (KeyError, IndexError, TypeError):
                continue
        t = now()
        if self.state == "closing":
            for c in self.homing:
                r = real.get(c.addr)
                if r is not None and r != tuple(c.pos.b):
                    c.pos.to(r, max(.05, t0 + land - t), t)
        if chosen and self.target in real:
            # It was picked: raise it if it floats, and put the pointer on it.
            self.target_float = floating[self.target]
            self.carry = self.carry_point(frac, real[self.target], cursor)
        if self.target:
            GLib.timeout_add(max(0, round((t0 + .025 - t) * 1000)), self.settle, gen, 8)
        return False

    def carry_point(self, frac, real: tuple, cursor) -> tuple | None:
        """Return where the pointer goes on the chosen window, in layout px, or None if it is there.

        `frac` is its place on the card, as shares of the width and the height. Without one, after a
        choice by key, that is the middle of the window.
        """
        mon = self.mon
        rx, ry, rw, rh = real
        if frac is not None:
            fx, fy = frac
        else:
            c = cursor if isinstance(cursor, dict) else {}
            gx, gy = float(c.get("x", -1)) - mon["x"], float(c.get("y", -1)) - mon["y"]
            if rx <= gx < rx + rw and ry <= gy < ry + rh:
                return None
            fx, fy = .5, .5
        fx, fy = min(max(fx, .03), .97), min(max(fy, .03), .97)
        return mon["x"] + rx + fx * rw, mon["y"] + ry + fy * rh

    def settle(self, gen: int, tries: int) -> bool:
        """Put the pointer on the window and focus it, once the keyboard is released.

        settle_io() checks, and tries up to `tries` times. It runs on a worker, so that the cards
        fly home meanwhile.
        """
        if gen != self.gen or not self.target:
            return False
        carry, self.carry = self.carry, None
        self.work(self.settle_io, gen, self.target, carry, self.target_float, tries)
        return False

    def work(self, fn, *args) -> None:
        """Run fn(*args) on a background thread, so that a slow Hyprland can't block drawing."""
        threading.Thread(target=fn, args=args, daemon=True).start()

    def go_ws(self, gen: int) -> bool:
        """Go to the workspace chosen in the strip, once the keyboard is released.

        On that release, Hyprland focuses the window that had focus before and goes back to its
        workspace, which undoes an earlier switch. So go_ws_io() waits, checks, and switches again
        until the overview is hidden.
        """
        if gen == self.gen and self.want_ws is not None:
            self.work(self.go_ws_io, gen)
        return False

    def go_ws_io(self, gen: int) -> None:
        try:
            sent = calm = 0
            for _ in range(24):                    # 0.6 s: the close, and the frames after it
                want = self.want_ws
                if gen != self.gen or want is None:
                    return
                if want == "new":
                    place.hypr("dispatch workspace empty")
                    # Find out which one that was, and hold it like any other.
                    self.want_ws = (place.hj("activeworkspace") or {}).get("id")
                elif (place.hj("activeworkspace") or {}).get("id") != want:
                    if sent >= 4:
                        return                     # something else wants another one: leave it
                    place.hypr(f"dispatch workspace {self.ws_ref(want)}")
                    sent, calm = sent + 1, 0
                else:
                    calm += 1
                    if calm >= 4 and self.state == "hidden":
                        return
                time.sleep(.025)
        except OSError as e:
            print("overview: workspace:", repr(e), file=sys.stderr, flush=True)

    def settle_io(self, gen: int, tgt: str, carry: tuple | None, raise_it: bool, tries: int) -> None:
        try:
            if carry is not None:
                x, y = carry
                place.hypr(f"dispatch movecursor {round(x)} {round(y)}")   # still over the overview: no focus change
            for i in range(tries):
                if gen != self.gen or self.target != tgt or (place.hj("activewindow") or {}).get("address") == tgt:
                    return
                place.focus(tgt)
                if raise_it:
                    place.hypr(f"dispatch alterzorder top,address:{tgt}")
                if i < tries - 1:
                    time.sleep(.025)               # the keyboard isn't released yet
        except OSError as e:
            print("overview: focus:", repr(e), file=sys.stderr, flush=True)

    def reassert(self, gen: int, addr: str) -> None:
        """Focus the chosen window again if it lost focus as the overview was unmapped.

        Hyprland then gives focus to the window under the pointer. Runs on a worker.
        """
        try:
            if (gen == self.gen and self.state == "hidden" and self.target == addr
                    and (place.hj("activewindow") or {}).get("address") != addr):
                if any(k.get("address") == addr for k in place.hj("clients") or []):
                    place.focus(addr)
        except OSError as e:
            print("overview: focus:", repr(e), file=sys.stderr, flush=True)

    def hide(self) -> None:
        self.state = "hidden"
        self.stop_peek()
        self.over = None
        self.im.focus_out()
        self.win.set_visible(False)
        modal.keyboard(self.win, LayerShell.KeyboardMode.NONE)
        self.cards = []                       # this frees the pictures
        self.sel = None
        self.drag = None
        self.desks, self.desks_out, self.hdesk, self.dsel = [], [], None, None
        self.view.speak_soon()
        self.bg = self.lab = 0.0
        try:
            MARK.unlink()
        except OSError:
            pass
        if self.target:
            GLib.timeout_add(30, lambda g=self.gen, a=self.target: (self.work(self.reassert, g, a), False)[1])
        if self.reopen:
            self.reopen = False
            GLib.idle_add(lambda: (self.open(), False)[1])

    # animation ----------------------------------------------------------------------
    def on_tick(self, _w, clock) -> bool:
        if self.state in ("hidden", "waiting"):
            self.tick_id = 0
            return False
        t = clock.get_frame_time() / 1e6
        moved = any(tw.busy(t) for tw in (self.bgt, self.labt, self.hott, self.filt, self.hintt, self.empt))
        self.bg, self.lab = self.bgt.at(t), self.labt.at(t)
        self.hot, self.fa, self.ha, self.ea = self.hott.at(t), self.filt.at(t), self.hintt.at(t), self.empt.at(t)
        for c in self.cards:
            if c.frame(t):
                moved = True
        for d in self.desks + self.desks_out:
            if d.frame(t):
                moved = True
        self.desks_out = [d for d in self.desks_out if d.pos.busy(t)]
        if self.drag is not None and self.drag["f"].busy(t):
            moved = True
        if any(c.gone and not c.alpha.busy(t) for c in self.cards):
            self.cards = [c for c in self.cards if not (c.gone and not c.alpha.busy(t))]
        wall = time.monotonic()
        for c in self.cards:
            if c.closing and not c.gone and wall - c.closing > CLOSE_WAIT:
                c.closing = 0.0                # it stays open, perhaps with a question
                c.dim.to(1.0, FADE)
                moved = True
        # If this unmaps before focus is on the new workspace, Hyprland goes back to the one before. On
        # a busy GPU that focus can take seconds.
        if self.state == "closing" and not self.handing and (not moved or t > self.close_by):
            self.hide()
            self.tick_id = 0
            return False
        self.view.queue_draw()
        if moved or self.state == "closing":
            return True
        # Open and still. This frame shows where everything came to rest: stop until kick().
        self.tick_id = 0
        return False

    # cards ----------------------------------------------------------------------
    def visible_cards(self) -> list[Card]:
        return [c for c in self.cards if not c.gone and c.shown]

    def draw_order(self) -> list[Card]:
        """Return the cards in drawing order. They overlap only in flight.

        Cards that leave come first, then the grid's by their stack, a visible special workspace
        last.
        """
        spec = self.spec
        return sorted(self.cards, key=lambda c: (c.shown, spec is not None and c.ws == spec, *stacking(c)))

    def relayout(self) -> None:
        if not self.mon:
            return
        t = now()
        shown = []
        for c in self.cards:
            if c.gone:
                continue
            was, c.shown = c.shown, self.in_grid(c)
            if c.shown:
                shown.append(c)
            elif was:
                c.alpha.to(0.0, FADE, t)
                c.pos.to(self.shrunk(c.r, .96), FADE, t)
        arrange(shown, self.mon["lw"], self.mon["lh"], self.grid_bottom, self.mon["px"])
        for c in shown:
            if c.alpha.b < .5:
                if c.alpha.at(t) < .02:
                    c.pos.set(self.shrunk(c.t))   # it grows in place
                # One that is still fading out turns back from where it is.
                c.pos.to(c.t, OPEN, t)
                c.alpha.to(1.0, FADE, t)
            else:
                c.pos.to(c.t, REFLOW, t)
        if self.sel not in shown:
            self.sel = (shown[0] if self.filter else min(shown, key=lambda c: c.fh)) if shown else None
            self.pointer = False
        self.empty(not shown)
        self.relight()

    def empty(self, now_empty: bool, at_once: bool = False) -> None:
        """Show the sentence for an empty grid, or fade it out and keep its text meanwhile."""
        if now_empty:
            if self.filter:
                self.empty_txt = "No window matches", "Esc clears the search"
            elif self.view_ws == self.cur:
                self.empty_txt = "Nothing on this workspace", "Super+Space opens an app"
            else:
                self.empty_txt = f"Workspace {self.ws_title(self.view_ws)} is empty", ""
        if at_once:
            self.empt.set(1.0 if now_empty else 0.0)
        else:
            self.empt.to(1.0 if now_empty else 0.0, FADE)
            self.rehint()

    def relight(self) -> None:
        t = now()
        tgt = self.drag["target"] if self.drag else None
        for c in self.cards:
            on = c is tgt if self.drag else c is self.sel and self.dsel is None
            c.lit.to(1.0 if on else 0.0, HOVER, t)
        for d in self.desks:
            on = d is tgt if self.drag else d is self.hdesk or d is self.dsel
            d.lit.to(1.0 if on else 0.0, HOVER, t)
        self.view.speak_soon()
        self.view.queue_draw()

    # the workspaces -------------------------------------------------------------------------------
    def desk_at(self, x: float, y: float) -> Desk | None:
        for d in self.desks:
            dx, dy, dw, dh = d.r
            if dx - 4 <= x <= dx + dw + 4 and dy - 4 <= y <= dy + dh + DESK_LABEL:
                return d
        return None

    def set_view(self, ws: int) -> None:
        """Show another workspace's windows in the grid."""
        if ws == self.view_ws or self.state != "open":
            return
        self.view_ws = ws
        self.relayout()

    def stop_peek(self) -> None:
        if self.peek_src:
            GLib.source_remove(self.peek_src)
            self.peek_src = 0

    def peek(self, d: Desk) -> bool:
        self.peek_src = 0
        if self.state == "open" and self.hdesk is d and not d.new:
            self.set_view(d.ws)
        return False

    def choose_desk(self, d: Desk) -> None:
        if d.new:
            self.leave(None, switch="new")
        elif d.name == SCRATCH:
            # It shows with the focus on one of its windows.
            self.leave(min(self.desk_cards(d.ws), key=lambda c: c.fh, default=None))
        elif d.ws == self.cur:
            self.leave(None)
        else:
            self.leave(None, switch=d.ws)

    def to_strip(self) -> None:
        if self.desks:
            self.dsel = next((d for d in self.desks if d.ws == self.view_ws and not d.new), self.desks[0])
            self.pointer = False
            self.relight()

    def step_view(self, n: int) -> None:
        """Show the previous or the next workspace of the strip in the grid."""
        ids = [d.ws for d in self.desks if not d.new]
        if not ids or self.state != "open":
            return
        if self.filter:
            self.set_filter("")
        i = ids.index(self.view_ws) if self.view_ws in ids else 0
        ws = ids[max(0, min(len(ids) - 1, i + n))]
        self.stop_peek()
        if self.dsel is not None:
            self.dsel = next((d for d in self.desks if d.ws == ws), self.dsel)
        if ws != self.view_ws:
            self.set_view(ws)
        else:
            self.relayout()
        self.relight()

    # rearranging ---------------------------------------------------------------------------------
    def lift(self, c: Card, sx: float, sy: float, x: float, y: float) -> None:
        """Lift a card that was pressed at (sx, sy), because the pointer moved to (x, y).

        It follows the pointer from where it was grabbed, and shrinks so that the strip stays
        visible.
        """
        cx, cy, cw, ch = c.r
        fx, fy = min(max((sx - cx) / max(cw, 1.0), 0.0), 1.0), min(max((sy - cy) / max(ch, 1.0), 0.0), 1.0)
        held = (fx, fy, min(1.0, DRAG_W / max(cw, 1.0), DRAG_H / max(ch, 1.0)))
        # f: where the pointer holds the card, as shares of its size, and its scale. Near the strip
        # it glides from `held` to the size of a tile, just above the pointer.
        self.drag = {"card": c, "held": held, "f": Tween((fx, fy, 1.0)),
                     "x": x, "y": y, "w": cw, "h": ch, "target": None}
        self.stop_peek()
        self.hdesk = self.dsel = None
        self.sel, self.pointer, self.over_close = c, True, False
        self.hott.set(0.0)
        self.rehint()
        self.drag_to(x, y)

    def drag_rect(self, t: float) -> tuple:
        d = self.drag
        fx, fy, k = d["f"].at(t)
        w, h = d["w"] * k, d["h"] * k
        return (d["x"] - fx * w, d["y"] - fy * h, w, h)

    def drop_target(self, x: float, y: float):
        """Return what a drop here would do: a Desk to move to, a Card to swap with, or None.

        Two windows can swap if both are on the same workspace, and both are tiled or both float.
        """
        c = self.drag["card"]
        d = self.desk_at(x, y)
        if d is not None:
            return d if d.new or d.ws != c.ws else None
        k = self.card_at(x, y, skip=c)
        if k is None or k.ws != c.ws or k.floating != c.floating or k.mon_id != c.mon_id:
            return None
        # Tiles swap through focus (see swap), and focusing a window on a workspace that isn't on
        # the screen goes there. So tiles swap only on a visible workspace.
        if c.floating or c.ws in (self.cur, self.spec):
            return k
        return None

    def drag_to(self, x: float, y: float) -> None:
        d = self.drag
        d["x"], d["y"] = x, y
        if self.desks and y > min(k.r[1] for k in self.desks) - 70:
            # Near the strip: the size of a tile, above the pointer, so that the tile stays visible.
            tw, th = self.desks[0].r[2], self.desks[0].r[3]
            k = min(1.0, tw * 1.1 / max(d["w"], 1.0), th * 1.1 / max(d["h"], 1.0))
            d["f"].to((.5, 1.0 + 14 / max(d["h"] * k, 1.0), k), REFLOW)
        else:
            d["f"].to(d["held"], REFLOW)
        tgt = self.drop_target(x, y)
        if tgt is not self.drag["target"]:
            self.drag["target"] = tgt
            self.relight()
        self.view.queue_draw()

    def cancel_drag(self) -> None:
        """Send the card in hand back to its place."""
        d = self.drag
        if d is None:
            return
        c = d["card"]
        c.pos.set(self.drag_rect(now()))
        self.drag = None
        self.press = None
        if c.t is not None:
            c.pos.to(c.t, REFLOW)
        self.rehint()
        self.relight()

    def drop(self, x: float, y: float) -> None:
        d = self.drag
        if d is None:
            return
        self.drag_to(x, y)
        c, tgt = d["card"], d["target"]
        c.pos.set(self.drag_rect(now()))      # it lands from where it was in hand
        self.drag = None
        self.rehint()
        if isinstance(tgt, Desk):
            self.send(c, "empty" if tgt.new else SCRATCH if tgt.name == SCRATCH else tgt.ws, into=tgt)
        elif isinstance(tgt, Card):
            self.swap(c, tgt)
        elif c.t is not None:
            c.pos.to(c.t, REFLOW)
        self.relight()

    def send_lit(self, where) -> None:
        """Send the lit window to a workspace number, "special:scratch" or "special:dropdown".

        From one of these two, the same key brings it back to the workspace behind. Do nothing if no
        window is lit, or if a tile of the strip is.
        """
        if self.state != "open" or self.drag is not None:
            return
        c = self.sel
        if c is not None and self.dsel is None and not c.gone and c.shown:
            self.send(c, self.cur if where == c.ws_name else where)
            self.view.queue_draw()

    def on_send_event(self, where) -> bool:
        """Send the lit window, for Super+Alt and a key.

        The modal submap in guard.conf takes the keys, so they arrive as an event of Hyprland. Only
        the overview listens to it: over other layers they do nothing.
        """
        self.send_lit(where)
        return False

    def send(self, c: Card, where, into: Desk | None = None) -> None:
        """Send a card's window to a workspace without going there.

        The card shrinks into that workspace's tile, or in place for a special workspace. If the
        grid still shows it, for example in a search, it stays and its label changes.

        Args:
            where: A number, "empty" for a new workspace, or "special:NAME".
            into: The tile that the card was dropped on.
        """
        special = isinstance(where, str) and where.startswith("special:")
        if (c.ws_name == where) if special else where == c.ws:
            if c.t is not None:
                c.pos.to(c.t, REFLOW)
            return
        # This doesn't show a special workspace, so the overview stays. If the drop-down isn't
        # running, Hyprland makes its workspace with this window in it. The terminal then starts
        # once that workspace has emptied (on-created-empty in hyprland.conf).
        self.ask(f"dispatch movetoworkspacesilent {self.ws_ref(where)},address:{c.addr}")
        if where == "empty":
            # Its workspace isn't known yet. Keep it out of the grid until resync() finds out.
            c.away = True
        elif special:
            # Take the ID from the visible special workspace or from a window on this one, not from
            # a remembered name: Hyprland uses IDs again. If neither has it, resync() finds out.
            sid = self.spec if self.spec and self.ws_names.get(self.spec) == where else next(
                (k.ws for k in self.cards if not k.gone and not k.away and k.ws_name == where), None)
            c.ws_name = where
            if sid is not None:
                c.ws, c.here = sid, sid == self.spec
            elif self.filter:
                c.here = False                # the search still shows it, with its new label
            else:
                c.away = True
        else:
            c.ws = where                      # its tile shows it at once; resync() places it
            c.ws_name = self.ws_names.get(where, str(where)) if where < 0 else str(where)
            c.here = where in (self.cur, self.spec)
        if self.in_grid(c):
            self.relayout()                   # still in the grid: only its label changes
            GLib.timeout_add(60, self.resync, self.gen)
            return
        t = now()
        if into is None:
            into = next((d for d in self.desks if not d.new and where in (d.ws, d.name)), None)
        x, y, w, h = c.r
        if into is not None:
            dx, dy, dw, dh = into.r
            k = min(dw / max(w, 1.0), dh / max(h, 1.0)) * .7
            c.pos.to((dx + (dw - w * k) / 2, dy + (dh - h * k) / 2, w * k, h * k), REFLOW, t)
        else:
            c.pos.to(self.shrunk(c.r, .6), REFLOW, t)
        c.alpha.to(0.0, REFLOW, t)
        c.shown = False
        if c is self.sel:
            rest = [k for k in self.visible_cards() if k is not c and k.t is not None]
            self.sel = min(rest, key=lambda k: math.dist(k.t[:2], c.t[:2])) if rest and c.t else None
            self.pointer = False
        self.relayout()
        GLib.timeout_add(60, self.resync, self.gen)

    def swap(self, a: Card, b: Card) -> None:
        """Swap two windows: floating ones trade places and sizes, tiles their places in the layout.

        Hyprland swaps tiles only for the window with focus, and changes focus only while no layer
        holds the keyboard. So release it for the swap, and take it back in swapped().
        """
        i, j = self.cards.index(a), self.cards.index(b)
        self.cards[i], self.cards[j] = b, a   # in the grid, each card takes the other's place now
        self.relayout()
        if a.floating:
            mx, my = self.mon["x"], self.mon["y"]
            cmds = []
            for w, (x, y, ww, wh) in ((a, b.real), (b, a.real)):
                cmds += [f"dispatch resizewindowpixel exact {round(ww)} {round(wh)},address:{w.addr}",
                         f"dispatch movewindowpixel exact {round(x + mx)} {round(y + my)},address:{w.addr}"]
            self.ask(*cmds)
            a.real, b.real = b.real, a.real
            GLib.timeout_add(60, self.resync, self.gen)
            return
        self.let_go()
        GLib.timeout_add(30, self.swap_tiled, self.gen, a.addr, b.addr)

    def swap_tiled(self, gen: int, a: str, b: str) -> bool:
        """Swap on a worker, once the keyboard is released."""
        if gen == self.gen:
            self.work(self.swap_tiled_io, gen, a, b, 6)
        return False

    @staticmethod
    def spot(addr: str) -> tuple | None:
        """Return the place and the size of a window in Hyprland as (x, y, w, h), or None."""
        k = next((k for k in place.hj("clients") or [] if isinstance(k, dict) and k.get("address") == addr), None)
        return (*k["at"], *k["size"]) if k else None

    def swap_tiled_io(self, gen: int, a: str, b: str, tries: int) -> None:
        done = False
        try:
            before = self.spot(a)
            act = (place.hj("activewindow") or {}).get("address", "")
            nw = int(place.option("cursor:no_warps", 0))
            if act != a:
                for _ in range(tries):
                    if gen != self.gen:
                        return
                    place.batch("keyword cursor:no_warps 1", f"dispatch focuswindow address:{a}",
                                f"keyword cursor:no_warps {nw}")
                    if (place.hj("activewindow") or {}).get("address") == a:
                        break
                    time.sleep(.025)          # the keyboard isn't released yet
                else:
                    return                    # out of tries: swapped() puts the cards back
            back = act or a                   # the window that had focus before the swap
            place.batch("keyword cursor:no_warps 1", f"dispatch swapwindow address:{b}",
                        f"dispatch focuswindow address:{back}", f"keyword cursor:no_warps {nw}")
            # Hyprland can answer ok and not swap, for a window in a group. Check one frame later,
            # so that a window that only began to move counts as swapped.
            time.sleep(.03)
            done = before is None or self.spot(a) != before
        except OSError as e:
            print("overview: swap:", repr(e), file=sys.stderr, flush=True)
        finally:
            GLib.idle_add(self.swapped, gen, a, b, done)  # take the keyboard back in any case

    def swapped(self, gen: int, a: str, b: str, done: bool) -> bool:
        if gen == self.gen:
            if not done:
                # The windows never moved, but the grid took the swap at the drop. Undo that.
                i, j = (next((n for n, c in enumerate(self.cards) if c.addr == x), None) for x in (a, b))
                if i is not None and j is not None:
                    self.cards[i], self.cards[j] = self.cards[j], self.cards[i]
                    self.relayout()
            self.take_keys()
            GLib.timeout_add(40, self.resync, gen)
        return False

    def take_keys(self) -> None:
        """Take the keyboard again after a swap."""
        if self.state == "open":
            modal.keyboard(self.win, LayerShell.KeyboardMode.EXCLUSIVE)
            self.view.queue_draw()

    def resync(self, gen: int) -> bool:
        """Read every card's window again after a move or a swap, for the strip and the grid."""
        if gen == self.gen and self.state == "open" and self.mon:
            self.io.put((self.resync_io, (gen,)))     # after the dispatches in the queue
        return False

    def resync_io(self, gen: int) -> None:
        GLib.idle_add(self.resynced, gen, place.hj("clients"), place.hj("monitors"))

    def resynced(self, gen: int, clients, mons) -> bool:
        if gen != self.gen or self.state != "open" or not self.mon:
            return False
        ks = {k["address"]: k for k in clients or [] if isinstance(k, dict) and "address" in k}
        mon = self.mon
        if isinstance(mons, list) and any(m["id"] == mon["id"] for m in mons):
            self.read_screens(mons, mon)
        for c in self.cards:
            c.away = False
            k = ks.get(c.addr)
            if c.gone or not k:
                continue
            ws = k.get("workspace") or {}
            c.ws, c.ws_name = ws.get("id", c.ws), ws.get("name", c.ws_name)
            if c.ws < 0:
                self.ws_names[c.ws] = c.ws_name
            c.floating, c.mon_id = bool(k.get("floating")), k.get("monitor")
            c.fs, c.pinned = int(k.get("fullscreen") or 0), bool(k.get("pinned"))
            real = (k["at"][0] - mon["x"], k["at"][1] - mon["y"], k["size"][0], k["size"][1])
            resized, c.real = real[2:] != c.real[2:], real
            if resized or c.off_shape():
                # Its picture has the wrong shape. It is drawn cropped until regrab() replaces it.
                c.redo = TRIES
            c.here = c.mon_id == mon["id"] and (c.ws in (self.cur, self.spec) or bool(k.get("pinned")))
        cover(self.cards, self.spec)
        self.refresh_desks()
        self.relayout()
        if any(c.redo for c in self.cards):
            self.regrab_later(REGRAB)
        return False

    def card_at(self, x: float, y: float, skip: Card | None = None) -> Card | None:
        for c in reversed(self.draw_order()):
            if c is skip or c.gone or not c.shown:
                continue
            cx, cy, cw, ch = c.r
            if cx - 4 <= x <= cx + cw + 4 and cy - 4 <= y <= cy + ch + LABEL:
                return c
        return None

    def lifted(self, c: Card) -> tuple:
        """Return where the card is drawn. The lit one is a few pixels bigger on each side."""
        x, y, w, h = c.r
        g = self.whole(LIFT) * c.hov * self.lab
        return (x - g, y - g, w + 2 * g, h + 2 * g)

    def whole(self, v: float) -> float:
        """Return v logical pixels, rounded to whole device pixels, at least one of them."""
        s = (self.mon or {}).get("px") or 1.0
        return max(1, round(v * s)) / s

    def close_box(self, c: Card) -> tuple:
        """Return the close button's square (x, y, side) on the card as it is drawn.

        Both the drawing and the hit test use this.
        """
        x, y, w, _h = self.lifted(c)
        side, gap = self.whole(CLOSE_BOX), self.whole(CLOSE_IN)
        return (x + w - gap - side, y + gap, side)

    def on_close_button(self, c: Card, x: float, y: float) -> bool:
        bx, by, bs = self.close_box(c)
        return bx - 4 <= x <= bx + bs + 4 and by - 4 <= y <= by + bs + 4

    def ask_close(self, c: Card) -> None:
        c.closing = time.monotonic()
        c.dim.to(.45, HOVER)
        # Use `digitalis close`, as Super+Q and the title bars do. It also quits a program that
        # would stay in the tray, and hides a Steam window that lingers (lib/digitalis/closing.py).
        # Hyprland starts it, so it gets the session's environment and not this widget's.
        self.ask(f"dispatch exec {os.path.expanduser('~/.local/bin/digitalis')} close {c.addr}")
        self.view.queue_draw()
        # A window that asks something first stays open. Wake the tick then, so that on_tick() gives
        # its card its full strength back.
        GLib.timeout_add(int(CLOSE_WAIT * 1000) + 50, lambda: (self.kick(), False)[1])

    def on_closed(self, addr: str) -> bool:
        self.looking.pop(addr, None)           # an answer on its way is about a window that has gone
        if self.reading:
            self.reread = True                 # it may be in the answer on its way: see begin()
            return False
        self.newest = None if self.newest == addr else self.newest
        self.act = None if self.act == addr else self.act
        if self.state == "waiting":
            c = next((c for c in self.cards if c.addr == addr), None)
            if c is not None:
                # Not drawn yet: take it out, and close up the grid before the first frame.
                self.cards.remove(c)
                self.pending.discard(c)
                self.refresh_desks()
                shown = [k for k in self.cards if k.shown]
                arrange(shown, self.mon["lw"], self.mon["lh"], self.grid_bottom, self.mon["px"])
                self.empty(not shown, at_once=True)
                if self.sel is c:
                    self.sel = min(shown, key=lambda k: k.fh) if shown else None
                if not self.pending:
                    self.show()
            return False
        for c in self.cards:
            if c.addr == addr:
                if self.drag is not None and self.drag["card"] is c:
                    self.drag = None
                    self.press = None
                    self.rehint()
                c.closed()
                if self.state != "open":
                    continue                   # closing: it fades, the others keep flying home
                c.pos.to(self.shrunk(c.r, .9), FADE)
                if c is self.sel:
                    rest = [k for k in self.visible_cards() if k is not c]
                    self.sel = min(rest, key=lambda k: math.dist(k.t[:2], c.t[:2])) if rest else None
                    self.pointer = False
                self.refresh_desks()
                self.relayout()
        return False

    def on_opened(self, addr: str) -> bool:
        """Ask about a window that opened while the overview is up, so that it gets its card.

        A timer calls this, and again while the overview waits to show: the list that the opening
        works from may be older than the window.
        """
        if self.state == "waiting":
            return True
        if self.state == "open" and self.mon:
            self.look(addr)
        return False

    def look(self, addr: str) -> None:
        """Ask Hyprland about a window that has opened or got a name. opened() adds its card."""
        self.looking[addr] = asked = object()
        self.work(self.opened_io, self.gen, addr, asked)

    def opened_io(self, gen: int, addr: str, asked: object) -> None:
        k = next((k for k in place.hj("clients") or [] if isinstance(k, dict) and k.get("address") == addr), None)
        if k is not None:
            GLib.idle_add(self.opened, gen, k, asked)

    def opened(self, gen: int, k: dict, asked: object) -> bool:
        addr = k["address"]
        if self.looking.get(addr) is not asked:
            return False                       # closed since, or asked about again
        del self.looking[addr]
        if gen != self.gen or self.state != "open" or not self.mon:
            return False
        if not listed(k) or any(c.addr == addr for c in self.cards):
            if not (k.get("class") or k.get("title")):
                self.nameless.add(addr)        # the app may name it after mapping it
            return False
        self.nameless.discard(addr)
        ws = (k.get("workspace") or {}).get("id")
        here = k.get("monitor") == self.mon["id"] and (ws in (self.cur, self.spec) or bool(k.get("pinned")))
        c = Card(k, self.mon, here)
        if c.ws < 0:
            self.ws_names[c.ws] = c.ws_name
        if here:
            self.newest = addr                # Esc then goes to it
        self.cards.append(c)
        cover(self.cards, self.spec)
        self.refresh_desks()
        self.relayout()
        self.jobs.put([c])
        return False

    def on_title(self, addr: str, title: str) -> bool:
        """Put a window's new title on its card, for a search too.

        A window that had no name when it was listed gets its card now.
        """
        if self.state != "open":
            return False
        c = next((c for c in self.cards if c.addr == addr), None)
        if c is None:
            if addr in self.nameless:
                self.look(addr)
        elif one_line(title) and one_line(title) != c.title:
            c.title = one_line(title)
            if self.filter:
                self.relayout()
            self.view.queue_draw()
        return False

    def on_workspace(self, ws: int, name: str = "") -> bool:
        """Close if the workspace was switched underneath, by a swipe or a script."""
        if ws < 0 and name:
            self.ws_names[ws] = name
        if self.reading:
            self.reread = True                 # opening: ask again, see begin()
            return False
        if self.state in ("open", "waiting") and ws != self.cur:
            # moved: when the overview releases the keyboard, Hyprland would undo the switch, so
            # focus goes on first. Don't leave that to go_ws(): it undid a quick switch back as
            # well.
            self.leave(None, fade=True, moved=True)
        elif self.state == "closing" and isinstance(self.want_ws, int) and ws not in (self.cur, self.want_ws):
            self.want_ws = ws                  # switched again meanwhile: stay there
        elif self.state in ("closing", "hidden") and self.target and ws not in (self.cur, self.dest_ws):
            self.moved_on()
        return False

    def screens_changed(self, *_a) -> None:
        """Close if the overview's screen was unplugged.

        gtk4-layer-shell would move it to another screen, with its cards placed for the first.
        """
        if self.state in ("open", "waiting") and self.mon and gdk_monitor(self.mon.get("name")) is None:
            self.leave(None, fade=True)
        else:
            self.resync(self.gen)              # another one: its workspaces are in the strip

    def moved_on(self) -> None:
        """Forget the window to focus, because something newer changed the screen since the close.

        That is a workspace switch or a special workspace put on the screen. Focusing the window
        would go back to its workspace and hide a drop-down opened meanwhile. A new opening starts
        afresh.
        """
        self.target = self.carry = None
        self.faded = True

    def on_special(self, ws: int | None, mon: str) -> bool:
        """Close if a scratchpad or the drop-down was shown or hidden underneath.

        Their keys work while the overview is open, and it covers them.
        """
        if self.reading:
            self.reread = True                 # opening: ask again, see begin()
            return False
        if self.mon and mon == self.mon.get("name") and ws != self.spec and self.state in ("open", "waiting"):
            self.leave(None, fade=True)
        elif (self.mon and mon == self.mon.get("name") and ws is not None and ws != self.spec
              and self.state in ("closing", "hidden") and self.target):
            # Only if it was shown. Focusing the chosen window can hide a special workspace itself.
            self.moved_on()
        return False

    def events(self) -> None:
        self.read_look()
        self.focused_mon = next((m["name"] for m in place.hj("monitors") or [] if m.get("focused")), "")
        # follow() logs what heard() can't handle and reads on, so an odd line doesn't end this
        # thread.
        ipc.follow(self.heard, name="overview: events")

    def read_look(self) -> None:
        """Ask Hyprland how long its animations take and how much it dims windows without focus."""
        self.moving = moving_times(place.hj("animations"))
        lit = (place.hj("getoption decoration:inactive_opacity") or {}).get("float", 1.0)
        self.unlit = max(0.0, 1.0 - lit)

    def heard(self, ln: bytes) -> None:
        self.moved(ln)
        if ln.startswith(b"closewindow>>"):
            GLib.idle_add(self.on_closed, "0x" + ln[13:].decode(errors="replace"))
        elif ln.startswith(b"openwindow>>"):
            a = "0x" + ln[12:].split(b",", 1)[0].decode(errors="replace")
            GLib.timeout_add(120, self.on_opened, a)
        elif ln.startswith(b"windowtitlev2>>"):
            a, _, title = ln[15:].decode(errors="replace").partition(",")
            GLib.idle_add(self.on_title, "0x" + a, title)
        elif ln.startswith(SEND_EVENT):
            arg = ln[len(SEND_EVENT):].decode(errors="replace").strip()
            where = int(arg) if arg.isdigit() else arg
            if where in SEND_KEYS.values():
                GLib.idle_add(self.on_send_event, where)
        elif ln.startswith(b"activespecialv2>>"):
            wid, _, rest = ln[17:].decode(errors="replace").partition(",")
            mon = rest.partition(",")[2]
            GLib.idle_add(self.on_special, int(wid) if wid.lstrip("-").isdigit() else None, mon)
        elif ln.startswith(b"focusedmonv2>>"):
            self.focused_mon = ln[14:].decode(errors="replace").rpartition(",")[0]
        elif ln.startswith(b"workspacev2>>"):
            wid, _, name = ln[13:].decode(errors="replace").partition(",")
            GLib.idle_add(self.on_workspace, int(wid), name)

    def moved(self, ln: bytes) -> None:
        """Note until when Hyprland moves windows, from the event that starts it: see show().

        Runs on the events thread.
        """
        if ln.startswith(b"configreloaded>>"):
            self.read_look()
            return
        for ev, name in STILL_AFTER.items():
            if ln.startswith(ev):
                if ev == b"openwindow>>" and ln.split(b",", 3)[2:3] == [place.THAW_CLASS.encode()]:
                    return                     # thaw's 1 x 1 window moves nothing
                self.still_at = max(self.still_at, time.monotonic() + self.moving.get(name, MOVING))
                return

    # input ----------------------------------------------------------------------
    def on_motion(self, _c, x: float, y: float) -> None:
        was, self.ptr = self.ptr, (x, y) if x >= 0 else None
        # GTK repeats where a resting pointer is after each layout. It must not take the choice from
        # the keys: Enter in a search would go to the card that came to lie under it.
        if self.state != "open" or (self.ptr is not None and self.ptr == was):
            return
        if self.drag is not None:
            if x >= 0:
                self.drag_to(x, y)
            return
        pr = self.press
        if pr and pr[0] is not None and pr[1] == 1 and not pr[2] and x >= 0 \
                and math.hypot(x - pr[4], y - pr[5]) > DRAG_START:
            self.lift(pr[0], pr[4], pr[5], x, y)
            return
        d = self.desk_at(x, y) if x >= 0 else None
        if d is not self.hdesk:
            self.hdesk = d
            self.stop_peek()
            if d is not None:
                self.dsel = None                   # the pointer takes over from the keys
                if not d.new and d.ws != self.view_ws:
                    self.peek_src = GLib.timeout_add(int(PEEK * 1000), self.peek, d)
            self.relight()
        c = self.card_at(x, y) if x >= 0 and d is None else None
        oc = bool(c and self.on_close_button(c, x, y))
        if c is not None and (c is not self.sel or not self.pointer or oc != self.over_close):
            if c is self.sel and self.pointer:
                self.hott.to(1.0 if oc else 0.0, HOVER)    # the same button: ease
            else:
                self.hott.set(1.0 if oc else 0.0)         # another card's button: at once
            self.sel, self.pointer, self.over_close = c, True, oc
            self.relight()
        elif c is None and self.pointer:
            self.pointer = self.over_close = False
            self.hott.set(0.0)
            self.view.queue_draw()

    def on_carried(self, x: float, y: float) -> None:
        """Go to the window or the workspace that something dragged from a program rests on.

        Not before it moves: the overview came up under the pointer, on any card.
        """
        if self.state != "open" or self.drag is not None:
            return
        if x >= 0:
            if self.rest is None:                  # it just came in
                self.rest = (x, y)
            if math.dist((x, y), self.rest) <= DRAG_START:
                return
            self.rest = (x, y)
        if self.over_src:
            GLib.source_remove(self.over_src)
            self.over_src = 0
        on = (self.desk_at(x, y) or self.card_at(x, y)) if x >= 0 else None
        self.over = on
        self.hdesk = on if isinstance(on, Desk) else None
        if isinstance(on, Card):
            self.sel, self.pointer, self.dsel = on, False, None
        self.relight()
        if on is not None:
            self.over_src = GLib.timeout_add(int(CARRY * 1000), self.carried, self.rest)

    def carried(self, rest: tuple) -> bool:
        self.over_src = 0

        def there(*_a) -> bool:
            on = self.over
            if self.state == "open" and self.rest == rest and on is not None:
                self.choose_desk(on) if isinstance(on, Desk) else self.leave(on)
            return False
        # With the next frame, which brings the pointer's last moves: it may have gone on by now.
        self.view.add_tick_callback(there)
        self.view.queue_draw()
        return False

    def on_press(self, g: Gtk.GestureDrag, x: float, y: float) -> None:
        if self.state != "open":
            return
        c = self.card_at(x, y)
        d = self.desk_at(x, y) if c is None else None
        self.press = (c, g.get_current_button(), bool(c and self.on_close_button(c, x, y)), d, x, y)

    def on_release(self, g: Gtk.GestureDrag, ox: float, oy: float) -> None:
        _ok, sx, sy = g.get_start_point()
        x, y = sx + ox, sy + oy
        if self.drag is not None:
            self.press = None
            if self.state == "open":
                self.drop(x, y)
            return
        if self.state != "open" or self.press is None:
            return
        c0, btn, on_x, d0, _px, _py = self.press
        self.press = None
        if d0 is not None:
            if btn == 1 and self.desk_at(x, y) is d0:
                self.choose_desk(d0)
            return
        c = self.card_at(x, y)
        if c is not c0:
            return                             # pressed on one thing, released on another
        if c is None:
            if btn == 1:
                self.leave(None)
            return
        if btn == 2 or (btn == 1 and on_x and self.on_close_button(c, x, y)):
            self.ask_close(c)
        elif btn == 1:
            self.leave(c)

    def on_scroll(self, ctl: Gtk.EventControllerScroll, dx: float, dy: float) -> bool:
        """Step through the workspaces, once for each wheel click or touchpad stroke."""
        if self.state != "open" or self.drag is not None:
            return False
        surface = ctl.get_unit() == Gdk.ScrollUnit.SURFACE
        self.scroll_acc += (dy if abs(dy) >= abs(dx) else dx) / (60.0 if surface else 1.0)
        wall = time.monotonic()
        if abs(self.scroll_acc) >= 1 and wall - self.scrolled > SCROLL_GAP:
            self.scrolled = wall
            n = 1 if self.scroll_acc > 0 else -1
            self.scroll_acc = 0.0
            self.step_view(n)
        elif wall - self.scrolled <= SCROLL_GAP:
            self.scroll_acc = 0.0             # the end of a flick isn't a second step
        return True

    def on_key(self, ctl: Gtk.EventControllerKey, keyval: int, code: int, mods: Gdk.ModifierType) -> bool:
        if self.state not in ("open", "waiting"):
            return False
        repeat = code in self.held             # still down from an earlier press
        self.held.add(code)
        pressed = keyval, code, mods, repeat, ctl.get_current_event()
        if self.state == "open":
            self.key(*pressed)
        elif keyval == Gdk.KEY_Escape:
            self.leave(None)
        else:
            self.early.append(pressed)
        return True

    def key(self, keyval: int, code: int, mods: Gdk.ModifierType, repeat: bool, event: Gdk.Event) -> None:
        if self.state != "open":
            return                             # an early key before it closed it
        name = Gdk.keyval_name(keyval) or ""
        ctrl = bool(mods & Gdk.ModifierType.CONTROL_MASK)
        shift = bool(mods & Gdk.ModifierType.SHIFT_MASK)
        alt = bool(mods & Gdk.ModifierType.ALT_MASK)
        if self.drag is not None:
            if name == "Escape":
                self.cancel_drag()
            return
        if self.composing and self.im.filter_keypress(event):
            return                             # an unfinished character has every key
        if alt and not ctrl and not shift and code in SEND_KEYS:
            # By keycode, whatever the layout prints, and during a search too, because Alt types
            # nothing. With Super it comes as an event: on_send_event(). Once for each press: a held
            # key would go on to the card that is lit next.
            if not repeat:
                self.send_lit(SEND_KEYS[code])
            return
        if name in ("Page_Up", "Prior", "Page_Down", "Next"):
            self.step_view(-1 if name in ("Page_Up", "Prior") else 1)
            return
        if name == "Escape":
            if self.filter:
                self.set_filter("")
                self.relayout()
            else:
                self.leave(None)
        elif name in ("Return", "KP_Enter", "space") and not (name == "space" and self.filter):
            if self.dsel is not None:
                self.choose_desk(self.dsel)
            elif self.sel is not None:
                self.leave(self.sel)
            elif not self.visible_cards():
                self.leave(None)
        elif name in ("Delete", "KP_Delete") or (ctrl and name in ("w", "W", "q", "Q")):
            # One window for each press: a held key would go on to close the next.
            if self.sel is not None and self.dsel is None and not repeat and not self.sel.closing:
                self.ask_close(self.sel)
        elif name in ("Left", "Right", "Up", "Down", "KP_Left", "KP_Right", "KP_Up", "KP_Down"):
            self.move(name.replace("KP_", ""))
        elif name in ("Tab", "ISO_Left_Tab"):
            back = name == "ISO_Left_Tab" or bool(mods & Gdk.ModifierType.SHIFT_MASK)
            vis = [c for c in self.cards if c in self.visible_cards()]
            if vis:
                i = vis.index(self.sel) if self.sel in vis else -1
                self.sel = vis[(i + (-1 if back else 1)) % len(vis)]
                self.pointer = False
                self.dsel = None
                self.relight()
        elif name == "BackSpace":
            if self.filter:
                self.set_filter(self.filter[:-1] if not ctrl else "")
                self.relayout()
        elif name in ("Home", "End", "KP_Home", "KP_End"):
            if vis := self.visible_cards():
                self.sel = vis[0 if name.endswith("Home") else -1]
                self.pointer, self.dsel = False, None
                self.relight()
        elif not self.im.filter_keypress(event):
            ch = chr(Gdk.keyval_to_unicode(keyval)) if Gdk.keyval_to_unicode(keyval) else ""
            if not ctrl and not (mods & Gdk.ModifierType.SUPER_MASK):
                self.add_text(ch)
        self.view.queue_draw()

    def add_text(self, text: str) -> None:
        """Add what was typed to the search."""
        if self.state == "open" and text and text.isprintable() and (self.filter or not text.isspace()):
            self.set_filter(self.filter + text)
            self.dsel = None
            self.relayout()

    def on_preedit(self, im: Gtk.IMContext) -> None:
        """Show an unfinished character at the end of the search: a dead key's accent, for one."""
        self.composing = im.get_preedit_string()[0]
        if self.state == "open":
            self.set_filter(self.filter)
            self.view.queue_draw()

    def move(self, way: str) -> None:
        if self.dsel is not None:
            # Along the strip, the grid shows each workspace at once. Up goes back to the grid.
            if way == "Up":
                self.dsel = None
            elif way in ("Left", "Right"):
                i = self.desks.index(self.dsel) + (1 if way == "Right" else -1)
                if 0 <= i < len(self.desks):
                    self.dsel = self.desks[i]
                    if not self.dsel.new:
                        self.set_view(self.dsel.ws)
            self.relight()
            return
        vis = self.visible_cards()
        if not vis:
            if way == "Down":
                self.to_strip()
            return
        if self.sel not in vis:
            self.sel = vis[0]
            self.relight()
            return
        sx, sy, sw, sh = self.sel.t
        ox, oy = sx + sw / 2, sy + sh / 2
        dx, dy = {"Left": (-1, 0), "Right": (1, 0), "Up": (0, -1), "Down": (0, 1)}[way]
        best, score = None, None
        for c in vis:
            if c is self.sel:
                continue
            cx, cy, cw, ch = c.t
            vx, vy = cx + cw / 2 - ox, cy + ch / 2 - oy
            along = vx * dx + vy * dy
            if along <= 4:
                continue
            across = abs(vx * dy) + abs(vy * dx)
            sc = along + 2.5 * across
            if score is None or sc < score:
                best, score = c, sc
        if best is None and way == "Down":
            self.to_strip()                    # past the last row: the strip
            return
        if best is None and dy == 0:
            # At the end of a row, go to the next or the previous card in order.
            i = vis.index(self.sel) + dx
            if 0 <= i < len(vis):
                best = vis[i]
        if best is not None:
            self.sel = best
            self.pointer = False
            self.relight()


def main() -> None:
    os.environ.setdefault("GDK_BACKEND", "wayland")
    app = Overview(show="--show" in sys.argv)
    app.run([])
    sys.exit(0 if app.layer else 1)


if __name__ == "__main__":
    main()
