# DIGITALIS generated. To change it, put a copy of templates/rhythmbox-plugin.py in ~/.config/digitalis/templates.
"""Give Rhythmbox the Digitalis look, a volume slider and a side pane that hides an empty queue.

The GTK theme (Digitalis-<mode>, palette/gtktheme.py) brings the mode's colours. This plugin lays
rhythmbox.css over it, in Rhythmbox only. The sheet names the theme's colours (@digitalis_*), so a
mode switch restyles a running Rhythmbox. It is read again whenever it is written.

While the GTK theme lacks these names, the sheet is off. To switch all of it off, use Rhythmbox ▸
Plugins ▸ Digitalis look.
"""
import sys

import gi

gi.require_version("Gdk", "3.0")
gi.require_version("Gtk", "3.0")
gi.require_version("Peas", "1.0")
from gi.repository import Gdk, Gio, GLib, GObject, Gtk, Peas  # noqa: E402

SHEET = "{{current}}/rhythmbox.css"
PROBE = "digitalis_bg"                   # one of the names palette/gtktheme.py defines in each theme
# over the user's gtk.css and the Alternative Toolbar's rules, which both have USER
PRIORITY = Gtk.STYLE_PROVIDER_PRIORITY_USER + 1
# over everything, for the one restyle of a theme switch: see hold()
STILL = b"* { transition: none; }"
# The place for the volume: the box at the end of the Alternative Toolbar's play controls, named so
# in its ui/alttoolbar.ui. It also holds that plugin's own volume button.
VOLUME_HOST = "end box"


class DigitalisLook(GObject.Object, Peas.Activatable):
    __gtype_name__ = "DigitalisLook"
    object = GObject.Property(type=GObject.Object)

    def do_activate(self):
        self.screen = Gdk.Screen.get_default()
        self.settings = Gtk.Settings.get_default()
        self.provider = Gtk.CssProvider()
        self.probe = Gtk.StyleContext()          # no widget: it sees the screen's style providers
        self.probe.set_screen(self.screen)
        self.on = False
        self.pending = 0
        self.check = 0
        self.still = Gtk.CssProvider()
        self.still.load_from_data(STILL)
        self.stilled = False                     # STILL is on the screen
        self.waits = {}                          # frame clock -> its handler, its window, that one's handler
        self.release_id = 0
        self.watch = Gio.File.new_for_path(SHEET).monitor_file(Gio.FileMonitorFlags.NONE, None)
        self.watch_id = self.watch.connect("changed", self.written)
        self.theme_id = self.settings.connect("notify::gtk-theme-name", self.themed)
        self.load()
        self.decide()
        # Keep the volume on one scale, with or without a visible slider.
        self.level = Level(self.object.props.shell_player)
        self.volume = None
        self.place_id = 0
        self.tries = 0
        # The Alternative Toolbar builds its bar when it is switched on, and destroys it, with the
        # slider inside, when it is switched off. So look for the bar again after any plugin is
        # switched on.
        self.side = Side(self.object)
        self.engine = Peas.Engine.get_default()
        self.loaded_id = self.engine.connect_after("load-plugin", lambda *_: self.seek())
        self.seek()

    def do_deactivate(self):
        for source in (self.pending, self.check, self.release_id):
            if source:
                GLib.source_remove(source)
        self.pending = self.check = self.release_id = 0
        self.release()
        self.engine.disconnect(self.loaded_id)
        if self.place_id:
            GLib.source_remove(self.place_id)
            self.place_id = 0
        if self.volume is not None:
            volume, self.volume = self.volume, None
            volume.destroy()
        self.level.close()
        self.side.close()
        self.settings.disconnect(self.theme_id)
        self.watch.disconnect(self.watch_id)
        self.watch.cancel()
        self.attach(False)

    def seek(self):
        """Look for the play controls now and for a few seconds, unless the slider is there.

        Rhythmbox switches its plugins on in no fixed order, so the bar can come later.
        """
        self.tries = 25
        if not self.place_id:
            self.place_id = GLib.idle_add(self.place)

    def place(self):
        self.place_id = 0
        if self.volume is not None and self.volume.get_parent() is not None:
            return GLib.SOURCE_REMOVE
        window = self.object.props.window
        host = window and (find(window.get_child(), VOLUME_HOST) or find(window.get_titlebar(), VOLUME_HOST))
        if host:
            self.volume = Volume(self.level, host, self.lost)
        else:
            self.tries -= 1
            if self.tries > 0:
                self.place_id = GLib.timeout_add(200, self.place)
        return GLib.SOURCE_REMOVE

    def lost(self, volume):
        """Look for the next bar after the slider's was destroyed.

        The Alternative Toolbar was switched off, or it builds its layout again.
        """
        if volume is self.volume:
            self.volume = None
            self.seek()

    def attach(self, on):
        if on == self.on:
            return
        self.on = on
        if on:
            Gtk.StyleContext.add_provider_for_screen(self.screen, self.provider, PRIORITY)
        else:
            Gtk.StyleContext.remove_provider_for_screen(self.screen, self.provider)

    def themed(self, *_):
        self.hold()
        # GTK loads the new theme as the setting changes; look once it has
        if not self.check:
            self.check = GLib.idle_add(self.decide)

    def hold(self):
        """Stop all transitions for the restyle that a theme switch causes.

        The sheet's 120 ms transitions, and Yaru's 200 ms below them, would fade buttons, rows and
        switches while lists and grounds change at once. They return when every window has painted a
        frame. A window on another workspace paints only when it shows, so it also changes in one
        repaint.
        """
        if self.release_id:                      # a switch before the last one was given back
            GLib.source_remove(self.release_id)
            self.release_id = 0
        if not self.stilled:
            Gtk.StyleContext.add_provider_for_screen(self.screen, self.still, PRIORITY + 1)
            self.stilled = True
        for w in Gtk.Window.list_toplevels():
            clock = w.get_frame_clock() if w.get_mapped() else None
            if clock is not None and clock not in self.waits:
                # a window that is unmapped first never paints, so stop waiting for it
                self.waits[clock] = (clock.connect("after-paint", self.painted), w,
                                     w.connect("unmap", lambda _w, c=clock: self.painted(c)))
        if not self.waits:                       # no window is visible, so there is no frame to wait for
            self.release_id = GLib.idle_add(self.release)

    def painted(self, clock):
        self.unwait(clock)
        if not self.waits and not self.release_id:
            self.release_id = GLib.idle_add(self.release)   # not inside the paint, because removing it restyles

    def unwait(self, clock):
        paint, window, unmap = self.waits.pop(clock)
        clock.disconnect(paint)
        if window.handler_is_connected(unmap):
            window.disconnect(unmap)

    def release(self):
        self.release_id = 0
        for clock in list(self.waits):
            self.unwait(clock)
        if self.stilled:
            self.stilled = False
            Gtk.StyleContext.remove_provider_for_screen(self.screen, self.still)
        return GLib.SOURCE_REMOVE

    def decide(self):
        self.check = 0
        self.attach(self.probe.lookup_color(PROBE)[0])
        return GLib.SOURCE_REMOVE

    def written(self, *_):
        # A render replaces the file by a rename: several events, one load.
        if not self.pending:
            self.pending = GLib.timeout_add(120, self.load)

    def load(self):
        self.pending = 0
        try:
            self.provider.load_from_path(SHEET)
        except GLib.Error as e:
            # no sheet yet, or a rule that GTK refuses: the rest of the sheet applies
            print(f"digitalis look: {e.message}", file=sys.stderr, flush=True)
        return GLib.SOURCE_REMOVE


class Side:
    """The side pane, which shows the play queue only while it holds a song.

    The queue then starts at a quarter of the height. Rhythmbox's own setting (the queue in the side
    pane) still decides whether it can show at all. The pages' icons get 8 px before their names.

    The queue goes into a box, and the box is hidden. Rhythmbox binds the queue's "visible" to its
    setting in both directions, so hiding the queue itself would switch the user's setting off.
    """
    SHARE = 0.25

    def __init__(self, shell):
        self.paned = self.box = self.model = None
        self.placing = self.looking = 0
        self.handlers = []
        tree = shell.props.display_page_tree
        pages = first(tree, Gtk.TreeView)
        if pages:
            self.space(pages)
        else:                                        # the Alternative Toolbar takes it out while it builds
            place = first(tree, Gtk.ScrolledWindow)
            if place:
                self.handlers.append((place, place.connect(
                    "add", lambda _place, w: isinstance(w, Gtk.TreeView) and self.space(w))))
        child, up = tree, tree and tree.get_parent()
        while up is not None and not (isinstance(up, Gtk.Paned) and up.get_child1() is child
                                      and up.get_orientation() == Gtk.Orientation.VERTICAL):
            child, up = up, up.get_parent()
        source = shell.props.queue_source
        if up is None or up.get_child2() is None or source is None:
            return                                   # a side pane that is built another way: leave it
        self.paned, self.model = up, source.props.query_model
        self.queue = up.get_child2()
        self.packing = [up.child_get_property(self.queue, name) for name in ("resize", "shrink")]
        self.box = Gtk.Box()
        up.remove(self.queue)
        self.box.pack_start(self.queue, True, True, 0)
        self.paned.pack2(self.box, *self.packing)
        self.settings = Gio.Settings.new("org.gnome.rhythmbox")
        self.handlers += [(self.model, self.model.connect("row-inserted", self.look)),
                          (self.model, self.model.connect("row-deleted", self.left)),
                          (self.settings, self.settings.connect("changed::queue-as-sidebar", self.look)),
                          (self.paned, self.paned.connect("size-allocate", self.sized))]
        self.look()

    @staticmethod
    def space(pages):
        # on the icon's own cell, because the column's spacing would also part the empty cells
        # before it
        for column in pages.get_columns():
            cells = column.get_cells()
            for icon, name in zip(cells, cells[1:], strict=False):
                if isinstance(icon, Gtk.CellRendererPixbuf) and isinstance(name, Gtk.CellRendererText):
                    icon.props.xalign = 0
                    icon.props.width = Gtk.icon_size_lookup(Gtk.IconSize.MENU)[1] + max(0, 8 - name.props.xpad)

    def look(self, *_):
        shown = self.settings.get_boolean("queue-as-sidebar") and self.model.iter_n_children(None) > 0
        if shown and not self.box.get_visible():
            self.placing = 1                         # its share is known once the pane has a height
            self.place()
        self.box.set_visible(shown)

    def left(self, *_):
        """Look at the queue again after a song has left it.

        Rhythmbox reports this while its count still includes the song.
        """
        def look():
            self.looking = 0
            self.look()
            return False
        self.looking = self.looking or GLib.idle_add(look)

    def sized(self, *_):
        if self.placing == 1 and self.paned.get_allocated_height() > 1:
            self.placing = GLib.idle_add(self.place)   # not inside the layout

    def place(self):
        height = self.paned.get_allocated_height()
        if height > 1:
            self.placing = 0
            self.paned.set_position(round(height * (1 - self.SHARE)))
        return False

    def close(self):
        for obj, handler in self.handlers:
            obj.disconnect(handler)
        self.handlers = []
        if self.placing > 1:
            GLib.source_remove(self.placing)
        if self.looking:
            GLib.source_remove(self.looking)
        self.placing = self.looking = 0
        if self.box is not None:                     # as Rhythmbox had it
            self.box.remove(self.queue)
            self.paned.remove(self.box)
            self.paned.pack2(self.queue, *self.packing)
            self.box = None


def first(widget, kind):
    """Return the first widget of a kind at or below `widget`."""
    if widget is None or isinstance(widget, kind):
        return widget
    for child in widget.get_children() if isinstance(widget, Gtk.Container) else ():
        found = first(child, kind)
        if found is not None:
            return found
    return None


def find(widget, name):
    """Return the widget with this name in its Gtk.Builder file, at or below `widget`."""
    if widget is None:
        return None
    if isinstance(widget, Gtk.Buildable) and Gtk.Buildable.get_name(widget) == name:
        return widget
    if isinstance(widget, Gtk.Container):
        for child in widget.get_children():
            found = find(child, name)
            if found is not None:
                return found
    return None


LEVELS = ("audio-volume-muted-symbolic", "audio-volume-low-symbolic",
          "audio-volume-medium-symbolic", "audio-volume-high-symbolic")
STEP = 0.05                                  # an arrow key or a wheel notch
WIDTH = 116                                  # px
FLOOR = 0.1                                  # a lower level is a drag towards 0: unmuting skips it
SETTLE = 1500                                # ms from the output's start: ignore the server's restore
HOLD = 400                                   # ms from the slider's own change: ignore the player's echo


class Level(GObject.Object):
    """Rhythmbox's volume on the perceptual scale of PipeWire, pavucontrol and GNOME's sliders.

    Position p plays at a gain of p^3, so 50 % is -18 dB and 10 % is -60 dB. The percentage is the
    one that the sound settings show. With the backend for crossfading (use-xfade-backend:
    RBPlayerGstMulti), Rhythmbox's number (RBShellPlayer "volume", 0 to 1) is a linear gain, where
    10 % is a loud -20 dB. The playbin and xfade backends take a cubic one.

    When the output starts, the sound server restores the stream's last volume, and Rhythmbox reads
    it back. This class puts back the level from before, and doesn't take the restored one as new.
    """

    __gsignals__ = {"changed": (GObject.SignalFlags.RUN_FIRST, None, (float,))}

    def __init__(self, shell_player):
        super().__init__()
        self.player = shell_player
        backend = shell_player.props.player
        # Only the multi-stream backend's number is a linear gain.
        self.linear = GObject.type_name(backend.__gtype__) == "RBPlayerGstMulti"
        self.want = shell_player.props.volume    # Rhythmbox's number as last chosen (slider, MPRIS, a key)
        self.settling = 0                        # timeout: the output has just started
        self.put_id = 0                          # idle: `want` is on its way to the player
        self.ids = [(shell_player, shell_player.connect("notify::volume", self.moved)),
                    (shell_player, shell_player.connect("playing-changed", lambda _p, playing: playing and self.settle())),
                    (backend, backend.connect("playing-stream", lambda *_: self.settle()))]

    def to_slider(self, v):
        v = max(0.0, min(1.0, v))
        return v ** (1 / 3) if self.linear else v

    def to_player(self, p):
        p = max(0.0, min(1.0, p))
        return p ** 3 if self.linear else p

    def get(self):
        """Return the slider's position for the player's level (0 to 1, perceptual)."""
        return self.to_slider(self.player.props.volume)

    def set(self, p):
        self.want = self.to_player(p)
        self.ask()

    def ask(self):
        """Send `want` to the player when the main loop is idle.

        Only this writes the player's volume, so a drag makes one write for each turn and not for
        each pixel.
        """
        if not self.put_id:
            self.put_id = GLib.idle_add(self.put)

    def put(self):
        self.put_id = 0
        self.player.set_volume(self.want)
        return GLib.SOURCE_REMOVE

    def moved(self, *_):
        v = self.player.props.volume
        if self.settling:
            # The sound server has restored the stream's volume. Correct it at once and not at the
            # end of the window, or the music starts at the old level.
            if abs(v - self.want) > 1e-3:
                self.ask()
        elif not self.put_id:                    # not while a change from here is on its way
            self.want = v
        self.emit("changed", self.get())

    def settle(self):
        """Send the level to the player now, and again after the sound server's restore.

        The output has just started: a song, or play after the sink was released.
        """
        if self.settling:
            GLib.source_remove(self.settling)
        self.settling = GLib.timeout_add(SETTLE, self.settled)
        self.ask()

    def settled(self):
        self.settling = 0
        self.ask()
        return GLib.SOURCE_REMOVE

    def close(self):
        for source in (self.settling, self.put_id):
            if source:
                GLib.source_remove(source)
        self.settling = self.put_id = 0
        for obj, handler in self.ids:
            if obj.handler_is_connected(handler):
                obj.disconnect(handler)
        self.ids = []


class Volume(Gtk.Box):
    """The volume at the end of the play controls: a speaker that mutes, and a short slider.

    It follows the player's level, also when MPRIS, the bar or the MEDIA panel changes it. The sound
    server confirms each step a little later. So while the slider is held, and for HOLD after its
    own change, the player's echo isn't shown, or a drag would jump about. Pressing the speaker
    again restores the level from before. The wheel and the arrow keys move it by 5 %.

    The Alternative Toolbar has a volume button in the same box, off by default (its Preferences ▸
    volume control). While that button shows, this one hides.
    """

    def __init__(self, level, host, lost):
        super().__init__(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        self.get_style_context().add_class("digitalis-volume")
        self.level, self.host, self.lost = level, host, lost
        v = level.get()
        self.last = v if v >= FLOOR else 0.5
        self.held = False                        # a button is down on the slider
        self.hold_id = 0                         # timeout: the slider has just changed it
        self.adj = Gtk.Adjustment(value=v, lower=0, upper=1, step_increment=STEP, page_increment=0.1)
        self.icon = Gtk.Image.new_from_icon_name(LEVELS[3], Gtk.IconSize.SMALL_TOOLBAR)
        self.mute = Gtk.Button()
        self.mute.add(self.icon)
        self.mute.set_relief(Gtk.ReliefStyle.NONE)
        self.mute.set_focus_on_click(False)
        self.mute.get_style_context().add_class("image-button")
        self.scale = Gtk.Scale(orientation=Gtk.Orientation.HORIZONTAL, adjustment=self.adj)
        self.scale.set_draw_value(False)
        self.scale.set_focus_on_click(False)     # Tab reaches it (and rings it), a click doesn't
        self.scale.set_size_request(WIDTH, -1)
        self.scale.set_valign(Gtk.Align.CENTER)
        self.scale.get_accessible().set_name("Volume")
        self.pack_start(self.mute, False, False, 0)
        self.pack_start(self.scale, False, False, 0)
        self.user_id = self.adj.connect("value-changed", self.chose)
        self.ids = [(self.adj, self.user_id),
                    (self.mute, self.mute.connect("clicked", self.toggle)),
                    (self.scale, self.scale.connect("button-press-event", self.press)),
                    (self.scale, self.scale.connect("button-release-event", self.unpress)),
                    (level, level.connect("changed", self.follow))]
        for w in (self.mute, self.scale):
            w.add_events(Gdk.EventMask.SCROLL_MASK | Gdk.EventMask.SMOOTH_SCROLL_MASK)
            self.ids.append((w, w.connect("scroll-event", self.wheel)))
        self.shown(v)
        host.pack_start(self, False, False, 0)
        host.reorder_child(self, 0)
        self.show_all()
        # hide this one while the Alternative Toolbar's own volume button shows
        self.theirs = next((w for w in host.get_children() if isinstance(w, Gtk.VolumeButton)), None)
        if self.theirs is not None:
            self.ids.append((self.theirs, self.theirs.connect("notify::visible", self.defer)))
            self.defer()
        self.ids.append((self, self.connect("parent-set", self.moved)))
        self.ids.append((self, self.connect("destroy", self.drop)))

    def defer(self, *_):
        self.set_visible(not self.theirs.get_visible())

    def show_value(self, v):
        """Move the slider to v without counting that as the user's change."""
        self.adj.handler_block(self.user_id)
        self.adj.set_value(v)
        self.adj.handler_unblock(self.user_id)
        self.shown(v)

    def shown(self, v):
        if v >= FLOOR:
            self.last = v
        self.icon.set_from_icon_name(LEVELS[0 if v <= 0 else 1 if v < 1 / 3 else 2 if v < 2 / 3 else 3],
                                     Gtk.IconSize.SMALL_TOOLBAR)
        ctx = self.mute.get_style_context()
        (ctx.add_class if v <= 0 else ctx.remove_class)("muted")
        self.mute.get_accessible().set_name("Unmute" if v <= 0 else "Mute")
        tip = "Muted" if v <= 0 else f"Volume {round(v * 100)} %"
        self.scale.set_tooltip_text(tip)
        self.mute.set_tooltip_text(tip)

    def chose(self, adj):
        """Send the user's change to the player, and hold off its echo.

        It came from a drag, a click, the wheel, a key or the speaker.
        """
        v = adj.get_value()
        self.shown(v)
        self.level.set(v)
        if self.hold_id:
            GLib.source_remove(self.hold_id)
        self.hold_id = GLib.timeout_add(HOLD, self.unhold)

    def unhold(self):
        self.hold_id = 0
        if not self.held:
            self.show_value(self.level.get())    # the level that the player settled on
        return GLib.SOURCE_REMOVE

    def press(self, *_):
        self.held = True
        return False

    def unpress(self, *_):
        self.held = False
        if not self.hold_id:
            self.hold_id = GLib.timeout_add(HOLD, self.unhold)
        return False

    def follow(self, _level, v):
        if not self.held and not self.hold_id:
            self.show_value(v)

    def toggle(self, *_):
        v = self.adj.get_value()
        if v > 0:
            self.last = v
            self.adj.set_value(0)
        else:
            self.adj.set_value(self.last)

    def wheel(self, _w, event):
        ok, direction = event.get_scroll_direction()
        if ok:
            step = {Gdk.ScrollDirection.UP: STEP, Gdk.ScrollDirection.RIGHT: STEP,
                    Gdk.ScrollDirection.DOWN: -STEP, Gdk.ScrollDirection.LEFT: -STEP}.get(direction, 0)
        else:                                   # a touchpad: one unit counts as a notch
            ok, dx, dy = event.get_scroll_deltas()
            step = (dx - dy) * STEP if ok else 0
        if step:
            self.adj.set_value(self.adj.get_value() + step)
        return True

    def moved(self, *_):
        if self.get_parent() is None:           # taken out of the bar, which is about to be destroyed
            self.destroy()

    def drop(self, *_):
        """Let go of everything after the bar was destroyed, then tell the plugin.

        The handlers are bound to self and held by child widgets and the level. That cycle runs
        through GObject, where Python's collector can't follow it.
        """
        if self.lost is None:
            return
        if self.hold_id:
            GLib.source_remove(self.hold_id)
            self.hold_id = 0
        for w, handler in self.ids:
            if w.handler_is_connected(handler):
                w.disconnect(handler)
        self.ids = []
        lost, self.lost = self.lost, None
        lost(self)
