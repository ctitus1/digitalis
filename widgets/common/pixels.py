"""Layouts that put cards on whole device pixels, for sharp 1 px borders at a fractional scale.

At a scale of 1.25, a border of 1 px is 1.25 device pixels wide. If it starts on a whole device
pixel, it shows as one row in full strength with a faint one beside it. If it starts within one, it
is smeared over two rows in half and three quarters of its colour, and looks blurred.

Every `step()` logical pixels, a position is a whole number of device pixels: 4 at 1.25, 2 at 1.5,
1 at 1 and 2. A card is sharp if all its edges are on such steps.

- Centre centres its one child on the steps, and makes it a whole number of them wide and high.
- Whole is a box that asks for a whole number of steps, for a card that is placed in another way,
  such as by an anchor and a margin on the steps.

Both give the 1 to 3 px that are left over to the end of the box.
"""
from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Gsk", "4.0")
gi.require_version("Graphene", "1.0")
from gi.repository import Gdk, Graphene, Gsk, Gtk  # noqa: E402


def step_for(scale: float) -> int:
    """Return the smallest number of logical pixels that is whole in device pixels too."""
    for n in range(1, 9):
        if abs(n * scale - round(n * scale)) < 0.01:
            return n
    return 1


def scale_of(widget: Gtk.Widget) -> float:
    """Return the fractional scale that the widget is drawn at.

    That is the scale of the screen its window is about to open on (opens_on), or of its surface.
    Before there is one, at the first measure, it is the scale of the first screen.
    """
    native = widget.get_native()
    ahead = getattr(native, "digitalis_monitor", None)
    if ahead is not None:
        return ahead.get_scale()
    surface = native.get_surface() if native is not None else None
    if surface is not None:
        return surface.get_scale()
    monitors = Gdk.Display.get_default().get_monitors()
    mon = monitors.get_item(0) if monitors.get_n_items() else None
    return mon.get_scale() if mon is not None else 1.0


def opens_on(window: Gtk.Window, monitor: Gdk.Monitor | None) -> None:
    """Set the screen a window is about to open on. Set None once its surface has the scale.

    A window that opens has no scale yet, or still that of the last screen.
    """
    window.digitalis_monitor = monitor


def step(widget: Gtk.Widget) -> int:
    return step_for(scale_of(widget))


def up(v: int, n: int) -> int:
    return -(-v // n) * n


class Centre(Gtk.LayoutManager):
    """A layout that centres the widget's one child, with position and size in whole steps."""

    def do_get_request_mode(self, _widget: Gtk.Widget) -> Gtk.SizeRequestMode:
        return Gtk.SizeRequestMode.HEIGHT_FOR_WIDTH

    def do_measure(self, widget: Gtk.Widget, orientation: Gtk.Orientation, for_size: int):
        child = widget.get_first_child()
        if child is None or not child.get_visible():
            return 0, 0, -1, -1
        n = step(widget)
        minimum, natural, _mb, _nb = child.measure(orientation, for_size)
        return up(minimum, n), up(natural, n), -1, -1

    def do_allocate(self, widget: Gtk.Widget, width: int, height: int, _baseline: int) -> None:
        child = widget.get_first_child()
        if child is None or not child.get_visible():
            return
        n = step(widget)
        w = min(width, max(up(child.measure(Gtk.Orientation.HORIZONTAL, -1)[1], n),
                           up(child.measure(Gtk.Orientation.HORIZONTAL, -1)[0], n)))
        h = min(height, up(child.measure(Gtk.Orientation.VERTICAL, w)[1], n))
        x, y = (width - w) // 2 // n * n, (height - h) // 2 // n * n
        child.allocate(w, h, -1, Gsk.Transform().translate(Graphene.Point().init(x, y)))


class Whole(Gtk.BoxLayout):
    """A box layout that makes its widget a whole number of steps, with border and padding.

    A layout manager measures only the content. What the CSS adds around it is read from the
    style, so that the outer edges are the ones on the steps.
    """

    def do_measure(self, widget: Gtk.Widget, orientation: Gtk.Orientation, for_size: int):
        # The width doesn't depend on a height. With one, GTK would warn of each part that needs more.
        for_size = -1 if orientation == Gtk.Orientation.HORIZONTAL else for_size
        minimum, natural, _mb, _nb = Gtk.BoxLayout.do_measure(self, widget, orientation, for_size)
        n = step(widget)
        style = widget.get_style_context()     # deprecated in GTK 4.10, without a replacement
        b, p = style.get_border(), style.get_padding()
        if orientation == Gtk.Orientation.HORIZONTAL:
            extra = b.left + b.right + p.left + p.right
        else:
            extra = b.top + b.bottom + p.top + p.bottom
        return up(minimum + extra, n) - extra, up(natural + extra, n) - extra, -1, -1
