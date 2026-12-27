"""The lock screen's password field only takes typing (bare_field in widgets/lock/lock.py).

It has no menu, no Show Text, no emoji picker and no GTK inspector. This is the real screen
(--preview: no lock, no PAM) on an off-screen display, with real key presses.
"""
from __future__ import annotations

import sys

import _rig
from _rig import check, spin

_rig.sandbox()
if not _rig.display():
    sys.exit(0)
sys.path.insert(0, str(_rig.REPO / "widgets" / "lock"))
import lock  # noqa: E402
from gi.repository import Gdk, Gtk  # noqa: E402

lock.log = lambda *_a: None
app = lock.Lock(None, True)
app.register(None)
app.activate()
s = app.screens[0]
t = s.text
check("the field has the keyboard", spin(3, lambda: s.win.is_active() and s.typing_here()))


def popover():
    c = t.get_first_child()
    while c is not None:
        if isinstance(c, Gtk.Popover) and c.get_visible():
            return c
        c = c.get_next_sibling()
    return None


CTRL, SHIFT, SUPER = 4, 1, 1 << 26
typed = ""
for what, press in (("Ctrl+.", (ord("."), CTRL)), ("Ctrl+;", (ord(";"), CTRL)), ("Menu", (Gdk.KEY_Menu, 0)),
                    ("Shift+F10", (Gdk.KEY_F10, SHIFT)), ("Ctrl+Shift+D", (ord("D"), CTRL | SHIFT)),
                    ("Ctrl+Shift+I", (ord("I"), CTRL | SHIFT)), ("Super+L", (ord("l"), SUPER))):
    _rig.keys(press)
    spin(0.15)
    _rig.keys((ord("x"), 0))
    typed += "x"
    check(f"typing goes on after {what}", spin(1, lambda want=typed: t.get_text() == want) and popover() is None)
ok, at = s.entry.compute_bounds(s.win)
_rig.click(int(at.get_x() + 60), int(at.get_y() + at.get_height() / 2), button=3)
_rig.keys((ord("y"), 0))
check("typing goes on after a right click", spin(1, lambda: t.get_text() == typed + "y") and popover() is None)

t.activate_action("misc.toggle-visibility", None)
check("Show Text shows nothing", not t.get_visibility())

s.entry.get_clipboard().set("secret")
s.entry.set_text("")
_rig.keys((ord("v"), CTRL))
check("a hidden password can be pasted", spin(1, lambda: t.get_text() == "secret"))
s.entry.set_text("")
s.ask("Code:", True)
_rig.keys((ord("v"), CTRL), (ord("1"), 0))
check("into an answer shown as typed, nothing is", spin(1, lambda: t.get_text() == "1"))



def late(what, then):
    """A paste begun in the hidden field, whose text comes after `then`."""
    s.settle()
    app.clear()
    t.emit("paste-clipboard")
    then()
    spin(0.15)
    check(f"a paste that arrives after {what} is dropped", t.get_text() == "")


late("a question shown as typed", lambda: s.ask("Code:", True))
late("Esc", app.escape)
late("the machine slept", lambda: (app.on_sleep(True), app.on_sleep(False)))
s.settle()
app.clear()
t.emit("paste-clipboard")
check("one that is still wanted isn't", spin(1, lambda: t.get_text() == "secret"))

s.entry.set_text("")
s.win.set_focus(None)
_rig.keys((ord("a"), 0), (ord("b"), 0))
check("the first key counts when the field had lost the focus", spin(1, lambda: t.get_text() == "ab"))

# the keyboard goes to another monitor and back, in the middle of a password
s2 = lock.Screen(app, None)
app.screens.append(s2)
s2.win.present()
spin(2, s2.win.is_active)
_rig.keys((ord("c"), 0))
check("the password goes on where it was", spin(1, lambda: s2.text.get_text() == "abc"))
app.drop(s2)
s2.win.destroy()
s.win.present()
spin(2, s.win.is_active)
_rig.keys((ord("d"), 0))
check("and on the first one again", spin(1, lambda: t.get_text() == "abcd"))

s.entry.set_text("")
_rig.keys((ord("p"), 0), (Gdk.KEY_Return, 0))
check("Enter checks it, and a wrong one gives the field back",
      spin(1, lambda: app.talk is not None and s.entry.get_property("placeholder-text") == "●")
      and spin(2, lambda: app.talk is None) and app.said == lock.WRONG and s.typing_here())
check("its dots are gone, the reason is in the colour of a failure",
      s.entry.get_property("placeholder-text") == "Password" and s.msg.has_css_class("error") and s.extra() == 0)
lock.no_password = lambda: False
_rig.keys((Gdk.KEY_Return, 0), (ord("z"), 0))
check("Enter in the empty field asks nothing", spin(1, lambda: t.get_text() == "z") and app.talk is None and app.said == lock.WRONG)
s.entry.set_text("")
lock.no_password = lambda: True
_rig.keys((Gdk.KEY_Return, 0))
check("but does for an account without a password", spin(1, lambda: app.talk is not None) and spin(3, lambda: app.talk is None))
app.said, app.bad, s.caps_on = "", False, True
s.show_lines()
check("caps lock's word takes the line a message would", s.caps.get_visible() and not s.msg.get_visible() and s.extra() == 0)
app.said = "Place your finger on the reader."
s.show_lines()
check("beside a message it adds a line, and a message that is no failure is plain",
      s.caps.get_visible() and s.msg.get_visible() and s.extra() > 0 and not s.msg.has_css_class("error"))

# where the panel stands: centred with one line of status, its foot on the screen, the wordmark
# clear of it
places = lock.Stage.places
check("centred", places(1000, 300, 0, 900) == (350, True))
check("more lines go to its foot", places(1000, 340, 40, 900) == (350, True))
check("a small screen: no wordmark over the field", places(480, 330, 0, 400) == (75, False))
check("a panel that would leave the screen moves up", places(480, 440, 110, 400) == (28, False))
check("one higher than the screen starts at its top", places(300, 440, 0, 250) == (0, False))

# a picture of any size is a tile of 96
img = lock.Gdk.MemoryTexture.new(300, 200, lock.Gdk.MemoryFormat.R8G8B8A8, lock.GLib.Bytes.new(bytes(300 * 200 * 4)), 1200)
pic = lock.Photo(img, 96, 2)
check("a photo keeps to its tile", pic.measure(Gtk.Orientation.HORIZONTAL, -1)[:2] == (96, 96))
pic.allocate(96, 96, -1, None)


def drawn() -> tuple | None:
    snap = Gtk.Snapshot()
    pic.do_snapshot(snap)
    b = (node := snap.to_node()) and node.get_bounds()
    return b and (b.get_x(), b.get_y(), b.get_width(), b.get_height())


check("and fills it, each time it is drawn", {drawn() for _ in range(20)} == {(0, 0, 96, 96)})

# --plain, for when that one fails: a field that takes a password, and none of what may have been at
# fault
s.win.destroy()


app.plain = True                                     # its clock ticks on, and would ask for the battery


def broken(*_a, **_k):
    raise RuntimeError("not for the plain one")


for name in ("Art", "Backdrop", "Framed", "Pic", "Sim", "palette_theme", "photo", "Photo", "avatar_icon", "battery"):
    setattr(lock, name, broken)
app = lock.Lock(None, True, plain=True)
app.register(None)
app.activate()
s = app.screens[0] if app.screens else None
check("the plain one is up", s is not None and spin(3, lambda: s.win.is_active() and s.typing_here()))
_rig.keys((ord("p"), 0), (ord("w"), 0))
check("and takes a password", s is not None and spin(1, lambda: s.text.get_text() == "pw"))
sys.exit(_rig.done())
