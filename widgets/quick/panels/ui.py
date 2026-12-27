"""What a panel is built from: labels, rows, buttons, sliders, segments and graphs."""
from __future__ import annotations

import time
import weakref

from gi.repository import Gdk, GLib, Graphene, Gsk, Gtk, Pango

# Name an icon-only button with name_it, not with a tooltip. On this layer, GTK's tooltip appears
# beside the card, sometimes as an empty box. See no_tooltips.
from common.current import mode_markup  # noqa: F401
from common.paint import rgb as hex_rgb
from common.resident import name_it, no_tooltips  # noqa: F401

from .core import palette_mode

# Glyphs of the Nerd Font (Material Design).
G = {
    "vol": "\U000f057e", "vol_mid": "\U000f0580", "vol_low": "\U000f057f", "vol_off": "\U000f0581",
    "mic": "\U000f036c", "mic_off": "\U000f036d", "head": "\U000f02cb", "speaker": "\U000f04c3",
    "hdmi": "\U000f0379", "usb": "\U000f129e", "sun": "\U000f00e0", "moon": "\U000f0594", "check": "\U000f012c", "lock": "\U000f033e", "web": "\U000f059f",
    "wifi": ("\U000f092f", "\U000f091f", "\U000f0922", "\U000f0925", "\U000f0928"), "wifi_off": "\U000f092e",
    "bt": "\U000f00af", "bt_on": "\U000f00b1", "refresh": "\U000f0450", "eth": "\U000f0200",
    "sleep": "\U000f0904", "logout": "\U000f0343", "reboot": "\U000f0709", "power": "\U000f0425",
    "mouse": "\U000f037d", "keyboard": "\U000f030c", "phone": "\U000f011c", "dev": "\U000f0d4c",
    "app": "\U000f0387", "music": "\U000f075a", "video": "\U000f0ecf", "play": "\U000f040a",
    "pause": "\U000f03e4", "prev": "\U000f04ae", "next": "\U000f04ad", "claude": "\U000f0674",
    "console": "\U000f018d", "robot": "\U000f167a", "bulb": "\U000f06e9", "speed": "\U000f04c5",
}


def legacy_event(c: Gtk.EventControllerLegacy, event: Gdk.Event | None) -> Gdk.Event | None:
    """Return the event of an EventControllerLegacy's "event" signal, or None if there is none."""
    # WORKAROUND(PyGObject 3.56, docs/decisions/0030-bar-panels.md): the signal's own argument is
    # always None. The controller still has the event.
    return event if event is not None else c.get_current_event()


def lbl(text: str = "", cls: str | None = None, xalign: float = 0.0, ellipsize: bool = False) -> Gtk.Label:
    l = Gtk.Label(label=text, xalign=xalign)
    if cls:
        for c in cls.split():
            l.add_css_class(c)
    if ellipsize:
        l.set_ellipsize(Pango.EllipsizeMode.END)
        l.set_hexpand(True)
    return l


def box(vertical: bool = False, spacing: int = 0, cls: str | None = None) -> Gtk.Box:
    b = Gtk.Box(orientation=Gtk.Orientation.VERTICAL if vertical else Gtk.Orientation.HORIZONTAL, spacing=spacing)
    if cls:
        for c in cls.split():
            b.add_css_class(c)
    return b


class Tight(Gtk.BoxLayout):
    """A box layout that asks only for its minimum width, so a long text is cut.

    With its natural width, a song's title would widen the card.
    """

    def do_measure(self, widget: Gtk.Widget, orientation: Gtk.Orientation, for_size: int):
        minimum, natural, min_base, nat_base = Gtk.BoxLayout.do_measure(self, widget, orientation, for_size)
        return minimum, minimum if orientation == Gtk.Orientation.HORIZONTAL else natural, min_base, nat_base


class Page(Tight):
    """The layout of a panel's box: `width` wide, whatever room it gets.

    GTK also asks for the height without a width, where each line of text would wrap at a width of its own. While the
    card glides to another panel, it asks at the width of the moment. If the answers differ, it logs a warning.
    """
    width = 0                    # px, or 0 for Tight's

    def do_measure(self, widget: Gtk.Widget, orientation: Gtk.Orientation, for_size: int):
        if not self.width:
            return Tight.do_measure(self, widget, orientation, for_size)
        if orientation == Gtk.Orientation.HORIZONTAL:
            return 0, self.width, -1, -1
        return Tight.do_measure(self, widget, orientation, self.width)

    def do_allocate(self, widget: Gtk.Widget, width: int, height: int, baseline: int) -> None:
        Tight.do_allocate(self, widget, self.width or width, height, baseline)       # the card's edge cuts what is beyond it


class Reach(Gtk.LayoutManager):
    """The layout of a Scroller: as high as the body at its width, up to `limit`, and Tight's width.

    A Gtk.ScrolledWindow measures its child without a width. With wrapped lines, it gets the wrong
    height.
    """

    def __init__(self, body: Gtk.Widget):
        super().__init__()
        self.body, self.limit = body, 0

    def do_get_request_mode(self, _widget: Gtk.Widget) -> Gtk.SizeRequestMode:
        return Gtk.SizeRequestMode.HEIGHT_FOR_WIDTH

    def do_measure(self, _widget: Gtk.Widget, orientation: Gtk.Orientation, for_size: int):
        # Without a height: a body that scrolls gets less than it asks for.
        if orientation == Gtk.Orientation.HORIZONTAL:
            minimum = self.body.measure(orientation, -1)[0]
            return minimum, minimum, -1, -1
        _min, natural, _mb, _nb = self.body.measure(orientation, for_size)
        h = min(natural, self.limit) if self.limit else natural
        return h, h, -1, -1

    def do_allocate(self, widget: Gtk.Widget, width: int, height: int, _baseline: int) -> None:
        child = widget.get_first_child()
        if child is not None:
            child.measure(Gtk.Orientation.VERTICAL, width)
            child.allocate(width, height, -1, None)


class Scroller(Gtk.Box):
    """A panel's body. Beyond its limit, it scrolls, with a fade at each edge that hides more."""

    def __init__(self, body: Gtk.Widget):
        super().__init__()
        self.reach = Reach(body)
        self.set_layout_manager(self.reach)
        self.scroll = Gtk.ScrolledWindow()
        self.scroll.add_css_class("quick-scroll")
        self.scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.scroll.set_child(body)
        over = Gtk.Overlay()
        over.set_child(self.scroll)
        self.fades = {}
        for edge, align in (("top", Gtk.Align.START), ("bottom", Gtk.Align.END)):
            f = Gtk.Box(valign=align, can_target=False, visible=False)
            f.add_css_class("quick-fade")
            f.add_css_class(edge)
            over.add_overlay(f)
            self.fades[edge] = f
        self.append(over)
        adj = self.scroll.get_vadjustment()
        for sig in ("value-changed", "changed"):
            adj.connect(sig, lambda *_: self.edges())

    def limit(self, px: int) -> None:
        """Limit the height to `px`. With 0, it is as high as its body."""
        if px != self.reach.limit:
            self.reach.limit = px
            self.queue_resize()

    def edges(self) -> None:
        adj = self.scroll.get_vadjustment()
        top, left = adj.get_value(), adj.get_upper() - adj.get_page_size() - adj.get_value()
        self.fades["top"].set_visible(top > 0.5)
        self.fades["bottom"].set_visible(left > 0.5)

    def to_top(self) -> None:
        self.scroll.get_vadjustment().set_value(0)


def spacer() -> Gtk.Box:
    s = Gtk.Box()
    s.set_hexpand(True)
    return s


def press(child: Gtk.Widget, action, cls: str) -> Gtk.Button:
    """Return a button that looks like its child: a row, a chip or a footer.

    As a button, Tab reaches it, and Enter or Space presses it.
    """
    b = Gtk.Button()
    b.set_child(child)
    for c in ("quick-press", "clickable", *cls.split()):
        b.add_css_class(c)
    b.set_cursor_from_name("pointer")
    b.connect("clicked", lambda *_: action())
    return b


def button(text: str, cls: str, action) -> Gtk.Button:
    b = Gtk.Button(label=text)
    for c in cls.split():
        b.add_css_class(c)
    b.set_cursor_from_name("pointer")
    b.connect("clicked", lambda *_: action())
    return b


def clear(b: Gtk.Box) -> None:
    while (c := b.get_first_child()) is not None:
        b.remove(c)


def spoken(title: str) -> str:
    """Return a heading as a screen reader should say it."""
    return "Wi-Fi" if title == "WI-FI" else title[:1] + title[1:].lower()


def section(title: str, *right: Gtk.Widget) -> Gtk.Box:
    row = box(spacing=8, cls="quick-sec-row")
    row.append(lbl(title, "quick-sec"))
    row.append(spacer())
    for w in right:
        if isinstance(w, Gtk.Switch):            # the heading is the switch's name
            name_it(w, spoken(title))
        row.append(w)
    return row


def rule() -> Gtk.Box:
    """Return a line across the panel, for a change of subject without a heading."""
    return box(cls="quick-rule")


def group(name: str, spacing: int = 6) -> Gtk.Box:
    """Return a box for buttons of equal width. Only screen readers use its name."""
    b = Gtk.Box(spacing=spacing, homogeneous=True, accessible_role=Gtk.AccessibleRole.GROUP)
    name_it(b, name)
    return b


def switch_row(name: str, switch: Gtk.Switch, about: str = "") -> Gtk.Box:
    """Return a row with a switch: its name, a line about it if one is needed, and the switch."""
    row = box(spacing=12, cls="quick-opt")
    words = box(True)
    words.set_valign(Gtk.Align.CENTER)
    words.append(lbl(name, "name"))
    if about:
        words.append(lbl(about, "about"))
        switch.update_property([Gtk.AccessibleProperty.DESCRIPTION], [about])
    row.append(words)
    row.append(spacer())
    name_it(switch, name)
    row.append(switch)
    return row


def choice_row(name: str, seg: "Seg", keys: Gtk.SizeGroup) -> Gtk.Box:
    """Return a row with a setting and its choices. `keys` aligns the choices of several rows."""
    row = box(spacing=12, cls="quick-opt")
    word = lbl(name, "name")
    keys.add_widget(word)
    seg.set_hexpand(True)
    row.append(word)
    row.append(seg)
    return row


HOLD_S = 10.0            # the longest a control waits for its command


class Held:
    """A control that keeps the user's choice until its command has finished.

    A live reading that began before that would set it back, and then forward again. The handler
    calls hold(), and the command's `done` callback calls settle().
    """
    waiting, touched = 0, 0.0

    def hold(self) -> None:
        self.waiting += 1
        self.touched = time.monotonic()

    def settle(self) -> None:
        self.waiting = max(0, self.waiting - 1)

    def held(self) -> bool:
        if self.waiting and time.monotonic() - self.touched >= HOLD_S:
            self.waiting = 0                     # the command never came back
        return self.waiting > 0


class Seg(Gtk.Box, Held):
    """A row of buttons: one is chosen, or with set_many any number are.

    set() and set_many() always change it. display() and display_many() are for live readings and
    leave a held control alone.
    """

    def __init__(self, options: list[tuple[str, str]], on_pick, markup: bool = False, name: str = ""):
        """Build the buttons from (key, text) pairs. `on_pick` gets the key.

        `name` is the group's name for screen readers. On screen, the heading above says it.
        """
        super().__init__(homogeneous=True, accessible_role=Gtk.AccessibleRole.GROUP)
        if name:
            name_it(self, name)
        self.btns: dict[str, Gtk.Button] = {}
        self.add_css_class("seg")
        for key, text in options:
            b = button(text, "seg-btn", lambda k=key: self._pick(k))
            b.get_child().set_use_markup(markup)         # for the modes' accents
            self.btns[key] = b
            self.append(b)
        self.on_pick = on_pick

    def _pick(self, key: str) -> None:
        self.hold()
        self.set(key)
        self.on_pick(key)

    def set(self, key: str) -> None:
        self.set_many({key})

    def display(self, key: str) -> None:
        if not self.held():
            self.set_many({key})

    def display_many(self, keys) -> None:
        if not self.held():
            self.set_many(keys)

    def relabel(self, texts: dict[str, str]) -> None:
        for k, text in texts.items():
            b = self.btns.get(k)
            if b and b.get_child().get_label() != text:
                b.get_child().set_label(text)          # keeps its use-markup

    def set_many(self, keys) -> None:
        for k, b in self.btns.items():
            on = k in keys
            (b.add_css_class if on else b.remove_css_class)("on")
            # On screen, only the colour marks it. A screen reader says "pressed". An int, because
            # PyGObject can't put the enum in the GValue that GTK expects.
            b.update_state([Gtk.AccessibleState.PRESSED],
                           [int(Gtk.AccessibleTristate.TRUE if on else Gtk.AccessibleTristate.FALSE)])


class Toggle(Gtk.Switch, Held):
    """A switch. display() doesn't fire its action, and leaves it alone while its command runs."""

    def __init__(self, on_toggle):
        super().__init__(valign=Gtk.Align.CENTER)
        self.set_cursor_from_name("pointer")
        self.on_toggle = on_toggle
        self.hid = self.connect("notify::active", self._toggled)

    def _toggled(self, *_a) -> None:
        self.hold()
        self.on_toggle(self.get_active())

    def display(self, on: bool) -> None:
        if self.held() or self.get_active() == on:
            return
        self.handler_block(self.hid)
        self.set_active(on)
        self.handler_unblock(self.hid)


def wheel_steps(scale: Gtk.Scale, step: float) -> None:
    """Move a slider by `step` a notch of the wheel, unless the panel around it scrolls.

    GTK's own handler always takes the wheel, so a panel scrolled past a slider would change it.
    """
    for c in list(scale.observe_controllers()):
        if isinstance(c, Gtk.EventControllerScroll):
            scale.remove_controller(c)

    def turned(c: Gtk.EventControllerScroll, dx: float, dy: float) -> bool:
        around = scale.get_ancestor(Gtk.ScrolledWindow)
        adj = around.get_vadjustment() if around is not None else None
        if adj is not None and adj.get_upper() > adj.get_page_size() + 1:
            return False
        notch = 1 if c.get_unit() == Gdk.ScrollUnit.WHEEL else 0.05          # px of a touchpad
        scale.set_value(scale.get_value() + (dx - dy) * notch * step)
        return True
    turn = Gtk.EventControllerScroll(flags=Gtk.EventControllerScrollFlags.BOTH_AXES)
    turn.connect("scroll", turned)
    scale.add_controller(turn)


class Slider(Gtk.Box):
    """An icon, which can be a mute button, a scale and its value."""

    def __init__(self, icon: str, on_change, on_icon=None, lo: float = 0, hi: float = 100, name: str = ""):
        """Build it. Screen readers say `name` for the scale, and "Mute" with it for the button."""
        super().__init__(spacing=8)
        self.add_css_class("quick-slider")
        self.icon = Gtk.Button(label=icon)
        self.icon.add_css_class("quick-icon")
        self.mutes = on_icon is not None
        if on_icon:
            self.icon.set_cursor_from_name("pointer")
            self.icon.connect("clicked", lambda *_: on_icon())
        else:
            self.icon.set_can_target(False)            # a picture: no hover and no Tab stop
            self.icon.set_focusable(False)
        self.scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, lo, hi, 1)
        self.named(name)
        self.scale.set_increments(1, 5)            # an arrow key, and Page Up. The bar's VOL also has 5
        wheel_steps(self.scale, 5)
        self.scale.set_draw_value(False)
        self.scale.set_hexpand(True)
        self.scale.set_cursor_from_name("pointer")
        self.val = lbl("", "quick-val", 1.0)
        self.val.set_width_chars(5)
        self.touched, self.sync, self.on_change = 0.0, False, on_change
        self.hid = self.scale.connect("value-changed", self._changed)
        for w in (self.icon, self.scale, self.val):
            self.append(w)

    def named(self, name: str) -> None:
        if name:
            name_it(self.scale, name)
        if self.mutes:
            name_it(self.icon, f"Mute {name[:1].lower() + name[1:]}" if name else "Mute")

    def drop(self) -> None:
        """Free a slider that is about to be removed, such as an app's row when its stream ends.

        The handler refers to self, and a child of self holds it. Python can't collect that cycle,
        because it runs through GTK. A weak reference is no way out: PyGObject drops it once Python
        has no other reference, while the widget is still on screen.
        """
        if self.hid:
            self.scale.disconnect(self.hid)
            self.hid = 0

    def _changed(self, s: Gtk.Scale) -> None:
        v = round(s.get_value())
        self.val.set_text(f"{v}%")
        if not self.sync:
            self.touched = time.monotonic()
            self.val.remove_css_class("warn")          # a move by hand is within the scale
            self.on_change(v)

    def display(self, v: float, text: str | None = None, icon: str | None = None, off: bool = False,
                over: bool = False) -> None:
        """Show a live reading, unless the slider was moved in the last 1.2 s.

        Args:
            off: Muted: the whole row is grey.
            over: The real value is beyond the scale's end, as a volume over 100 %. The figure says
                so in the warning colour.
        """
        if icon:
            self.icon.set_label(icon)
        for w in (self, self.icon):                    # the knob too
            (w.add_css_class if off else w.remove_css_class)("off")
        if time.monotonic() - self.touched < 1.2:
            return
        self.sync = True
        self.scale.set_value(v)
        self.sync = False
        self.val.set_text(text or f"{round(v)}%")
        (self.val.add_css_class if over else self.val.remove_css_class)("warn")


def tag_text(tag, reading: bool = False) -> str:
    """Return a row's tag in capitals, or a figure as it is. The user's own part can give a number or None."""
    return "" if tag is None else str(tag) if reading else str(tag).upper()


def item(glyph: str, name: str, tag: str = "", current: bool = False, action=None,
         tag_cls: str = "", extra: Gtk.Widget | None = None) -> tuple[Gtk.Widget, Gtk.Label]:
    """Build a list row: glyph, name, `extra` and a tag. Return the row and its tag.

    With an action, the row is a button, so that the keyboard reaches it.
    """
    inner = box(spacing=8)                       # 20 px of glyph and 8: a slider's trough also starts at 28
    inner.append(lbl(glyph, "glyph", 0.5))
    inner.append(lbl(name, "name", 0.0, ellipsize=True))
    if extra is not None:
        inner.append(extra)
    t = lbl(tag_text(tag, "reading" in tag_cls.split()), f"quick-tag {tag_cls or ''}", 1.0)
    inner.append(t)
    row = press(inner, action, "quick-row") if action else inner
    if not action:
        row.add_css_class("quick-row")
    if current:
        row.add_css_class("current")
    return row, t


def set_item(row: Gtk.Widget, glyph: str | None = None, name: str | None = None, tag: str | None = None,
             current: bool | None = None, tag_cls: str | None = None) -> None:
    """Change an item() row in place. None leaves a part as it is.

    Only a difference is set, because GTK lays a label out again even for the same text.
    """
    inner = row.get_child() if isinstance(row, Gtk.Button) else row
    g, t = inner.get_first_child(), inner.get_last_child()
    n = g.get_next_sibling()
    for w, text in ((g, glyph), (n, name), (t, None if tag is None else tag_text(tag, t.has_css_class("reading")))):
        if text is not None and w.get_text() != str(text):
            w.set_text(str(text))
    if tag_cls is not None:
        for c in ("on", "warn", "bad"):
            (t.add_css_class if c in tag_cls.split() else t.remove_css_class)(c)
    if current is not None:
        (row.add_css_class if current else row.remove_css_class)("current")


class Keyed:
    """A list that is updated row by row, so a row keeps its hover and its keyboard focus."""

    def __init__(self, holder: Gtk.Box, gone=None):
        """`gone` gets the parts of a row that is about to be removed, as to call Slider.drop()."""
        self.holder, self.gone = holder, gone
        self.rows: dict = {}                       # key -> (widget, parts)
        self.empty = lbl("", "quick-empty")

    def sync(self, keys: list, make, fill, empty: str = "") -> None:
        """Show the rows of `keys`, in that order.

        Args:
            make: make(key) builds a row and returns (widget, parts).
            fill: fill(key, parts) writes the present values into it.
            empty: The line to show if there are no keys.
        """
        prev = None
        for k in keys:
            if k not in self.rows:
                self.rows[k] = make(k)
            w, parts = self.rows[k]
            fill(k, parts)
            if w.get_parent() is None:
                self.holder.insert_child_after(w, prev)
            elif w.get_prev_sibling() is not prev:
                self.holder.reorder_child_after(w, prev)
            prev = w
        for k in [k for k in self.rows if k not in set(keys)]:
            w, parts = self.rows.pop(k)
            if self.gone:
                self.gone(parts)
            self.holder.remove(w)
        if keys or not empty:
            if self.empty.get_parent() is not None:
                self.holder.remove(self.empty)
        else:
            self.empty.set_text(empty)
            if self.empty.get_parent() is None:
                self.holder.append(self.empty)


class Arm:
    """Asks for a second press before something that can't be undone.

    The first press arms it for ARM_S, and the next one confirms. A click confirms at once. From the
    keyboard, the second press counts only after a pause of GAP_S, because Enter held down repeats
    30 times a second.
    """
    ARM_S, GAP_S, POINTER_S = 3.0, 0.4, 1.0

    def __init__(self, widget: Gtk.Widget, armed, confirm):
        """`armed` gets True or False to show the state. `confirm` does the work."""
        self.armed, self.confirm = armed, confirm
        self.at = self.last = self.pointer = -1e9
        # Notice presses of the pointer without claiming them. press() tells them from keys.
        ptr = Gtk.GestureClick(button=0)
        ptr.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        ptr.connect("pressed", lambda *_a: setattr(self, "pointer", time.monotonic()))
        widget.add_controller(ptr)

    def press(self) -> None:
        now = time.monotonic()
        since, quiet, self.last = now - self.at, now - self.last, now
        if since <= self.ARM_S and quiet < self.GAP_S and now - self.pointer >= self.POINTER_S:
            return                                   # Enter is still held down
        if since > self.ARM_S:
            self.at = at = now
            self.armed(True)

            def disarm() -> bool:
                if self.at == at:                    # no other press since
                    self.at = -1e9
                    self.armed(False)
                return False
            GLib.timeout_add(int(self.ARM_S * 1000), disarm)
            return
        self.at = -1e9
        self.armed(False)
        self.confirm()

    def on(self) -> bool:
        """Return whether it is armed."""
        return self.at > 0


def note(text: str = "", bad: bool = False) -> Gtk.Label:
    """Return a line under a row or a control: what went wrong, or why something is off."""
    l = lbl(text, "quick-note" + (" bad" if bad else ""), 0.0)
    l.set_wrap(True)
    l.set_max_width_chars(44)
    l.set_visible(bool(text))
    return l


class Still(Gtk.Widget):
    """A small grey picture in the style's `color`, on the ground that the style gives it.

    The picture's lightness becomes the colour's alpha. A new accent costs one frame and no
    decoding, also while the hue is dragged.
    """

    def __init__(self, width: int, height: int):
        super().__init__(can_target=False)
        self.size, self.texture = (width, height), None
        self.add_css_class("still")
        self.set_overflow(Gtk.Overflow.HIDDEN)

    def picture(self, texture: Gdk.Texture) -> None:
        self.texture = texture
        self.queue_draw()

    def do_measure(self, orientation: Gtk.Orientation, _for_size: int):
        n = self.size[orientation == Gtk.Orientation.VERTICAL]
        return n, n, -1, -1

    def do_snapshot(self, snapshot: Gtk.Snapshot) -> None:
        if self.texture is None:
            return
        c = self.get_color()
        # Matrix: the picture's red, equal to its grey, becomes alpha.
        light = Graphene.Matrix.alloc().init_from_float([0, 0, 0, c.alpha] + [0] * 12)
        snapshot.push_color_matrix(light, Graphene.Vec4.alloc().init(c.red, c.green, c.blue, 0))
        where = Graphene.Rect.alloc().init(0, 0, self.get_width(), self.get_height())
        snapshot.append_scaled_texture(self.texture, Gsk.ScalingFilter.TRILINEAR, where)
        snapshot.pop()


class Spark(Gtk.DrawingArea):
    """A small history graph in the accent, with the newest reading on the right."""
    shown: "weakref.WeakSet[Spark]" = weakref.WeakSet()      # every graph, to draw again after a mode change

    def __init__(self, n: int = 60, height: int = 34):
        super().__init__()
        Spark.shown.add(self)
        self.add_css_class("quick-spark")
        self.set_content_height(height)
        self.set_hexpand(True)
        self.vals: list[float] = [0.0] * n
        self.seeded = False
        self.fixed = None
        self.set_draw_func(self._draw)

    def push(self, v: float, top: float | None = None) -> None:
        if not self.seeded:                      # the first reading fills the whole graph
            self.vals = [max(0.0, v)] * len(self.vals)
            self.seeded = True
        vals = self.vals[1:] + [max(0.0, v)]
        if vals == self.vals and top == self.fixed:      # a flat line looks the same
            return
        self.vals, self.fixed = vals, top
        self.queue_draw()

    def _draw(self, _a, cr, w: int, h: int) -> None:
        m = palette_mode()
        r, g, b = hex_rgb(m.get("primary", "#888888"))
        top = self.fixed or max(max(self.vals) * 1.15, 1e-6)
        n = len(self.vals)
        step = w / max(1, n - 1)
        cr.set_source_rgba(*hex_rgb(m.get("border", "#333333")), 1.0)
        cr.set_line_width(1)
        cr.move_to(0, h - 0.5)
        cr.line_to(w, h - 0.5)
        cr.stroke()
        if not any(self.vals):                   # only the base line
            return
        pts = [(i * step, h - 1 - min(1.0, v / top) * (h - 4)) for i, v in enumerate(self.vals)]
        cr.move_to(0, h)
        for x, y in pts:
            cr.line_to(x, y)
        cr.line_to(w, h)
        cr.close_path()
        cr.set_source_rgba(r, g, b, 0.16)
        cr.fill()
        cr.move_to(*pts[0])
        for x, y in pts[1:]:
            cr.line_to(x, y)
        cr.set_source_rgba(r, g, b, 0.95)
        cr.set_line_width(1.4)
        cr.stroke()


def meter(cls: str = "") -> Gtk.LevelBar:
    lv = Gtk.LevelBar(min_value=0, max_value=100)
    for name in ("low", "high", "full"):          # GTK's colour steps: the CSS sets the colour
        lv.remove_offset_value(name)
    lv.add_css_class("quick-level")
    for c in cls.split():
        lv.add_css_class(c)
    lv.set_hexpand(True)
    return lv


def kv(key: str) -> tuple[Gtk.Box, Gtk.Label]:
    """Return a line with a key and a value, and the value's label."""
    row = box(spacing=10, cls="quick-kv")
    row.append(lbl(key, "k"))
    v = lbl("", "v", 1.0, ellipsize=True)
    row.append(v)
    return row, v


def act(glyph: str, word: str, action) -> Gtk.Button:
    b = Gtk.Button()
    b.add_css_class("quick-act")
    inner = box(True, 2)
    inner.append(lbl(glyph, "glyph", 0.5))
    inner.append(lbl(word, "word", 0.5))
    b.set_child(inner)
    b.set_cursor_from_name("pointer")
    b.connect("clicked", lambda *_: action())
    return b
