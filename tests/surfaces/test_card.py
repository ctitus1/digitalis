# long, covers: widgets/menu/
"""The menu card (widgets/menu/card.py) on an off-screen display, with rows of the test's own.

After every key the selected row is in view, however long the list is. No text widens the card. A
click counts where it is released, and the wheel moves the selection along. Nothing is started.
"""
from __future__ import annotations

import sys

import _rig
from _rig import check, spin

tmp = _rig.sandbox()
if not _rig.display():
    sys.exit(0)
sys.path.insert(0, str(_rig.REPO / "widgets" / "menu"))
import card  # noqa: E402
from card import Gdk, Gtk, Item, Menu  # noqa: E402

css = Gtk.CssProvider()                              # the CLI renders the sheet; here are the sizes that matter
css.load_from_string(".menu-list row { padding: 0 14px; min-height: 32px; } .menu-section { padding: 12px 14px 5px; }"
                     ".menu-card { border: 1px solid; } * { font-size: 13px; transition: none; }")
Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), css, 700)
app = Gtk.Application(application_id=None)
app.register(None)
app.hold()
picks, tabs = [], []
win = card.Window(app, "test", lambda it, *_a: picks.append(it.label), lambda: None, tabs.append, plain=True)
win.load_css = lambda: None
win.win.set_default_size(900, 700)
c = win.card
CTRL = 4


def rows(n: int, sections: int = 0) -> list:
    return [Item(label=f"Row {i}", section=f"Part {i // sections}" if sections else "") for i in range(n)]


def show(menu: Menu) -> None:
    win.show(menu)
    spin(2, c.scroll.get_mapped)
    settle()


def settle() -> bool:
    return spin(2, lambda: c.aim is None and c.anim is None and c.anchor is None and c.watch is None and not c.paging)


def in_view() -> bool:
    row = c.list.get_selected_row()
    ok, at = row.compute_bounds(c.scroll)
    return ok and at.get_height() >= 32 and at.get_y() >= -0.5 and at.get_y() + at.get_height() <= c.scroll.get_height() + 0.5


# ── the selected row ──
K = {"up": (Gdk.KEY_Up, 0), "down": (Gdk.KEY_Down, 0), "end": (Gdk.KEY_End, CTRL), "home": (Gdk.KEY_Home, CTRL),
     "pgup": (Gdk.KEY_Page_Up, 0), "pgdn": (Gdk.KEY_Page_Down, 0)}
WALK = "up up down down end home pgdn pgdn end pgup pgup pgup pgup pgup up home down up pgup end home".split()
for n, sections in ((200, 7), (1800, 0), (97, 9)):
    show(Menu(tag="T", items=rows(n, sections)))
    want, page = 0, max(1, int(c.scroll.get_vadjustment().get_page_size() // card.ROW) - 1)
    for i, key in enumerate(WALK):
        _rig.keys(K[key])
        step = {"up": want - 1, "down": want + 1, "end": n - 1, "home": 0, "pgup": max(0, want - page), "pgdn": min(n - 1, want + page)}
        want = step[key] % n
        spin(2, lambda w=want: c.selected() is c.shown[w])
        settle()
        check(f"{n} rows, {sections} a heading, {key} (key {i}): row {want} is chosen and in view (got {c.selected().label}, "
              f"view {c.scroll.get_vadjustment().get_value():.0f})", c.selected() is c.shown[want] and in_view())
# without waiting for one to land, as a held or a hurried key does
show(Menu(tag="T", items=rows(200, 7)))
for walk in ("up up up", "end home end", "end pgup pgup pgup", "home up down up"):
    _rig.keys(*(K[k] for k in walk.split()))
    spin(0.1)
    settle()
    check(f"{walk} at once: in view", in_view())
show(Menu(tag="T", items=rows(200), select=150))
check("a menu that opens on a row far down shows it", c.selected().label == "Row 150" and in_view())

# ── its size ──
LONG = "https://example.org/a-word-without-a-space-" * 9
for what, menu in (("everything", Menu(tag="A LONG TAG " * 20, status=LONG, note=LONG + "\n" + LONG, items=[
                        Item(label=LONG, sub=LONG, hint=LONG, section=LONG, caps=("Super", "Shift", "F")), Item(label="a\nb")])),
                   ("a question", Menu(tag="T", lead=LONG, items=rows(2))),
                   ("a sentence", Menu(tag="T", lead="Log out and close everything that is open? " * 6, items=rows(2))),
                   ("no rows", Menu(tag="T", items=[], empty=(LONG, LONG)))):
    show(menu)
    spin(0.05)
    wide = c.compute_bounds(win.win)[1].get_width()
    check(f"{what} too long: 600 px wide all the same ({wide})", wide == 600)
show(Menu(tag="T", items=[Item(label="a\nb\tc")]))
check("a title with a line break in it takes one line", c.list.get_row_at_index(0).get_height() == 32)
heights = set()
for n in (0, 1, 3, 60):
    show(Menu(tag="T", items=rows(n), modes=("A", "B"), rows=10.5))
    spin(0.05)
    heights.add(c.get_height())
check(f"a menu with tabs is as tall on every one of them {heights}", len(heights) == 1)

# ── what was typed, and the counts ──
show(Menu(tag="T", items=rows(30), modes=("A", "B"), query="row 2"))
check("typed on another tab: here too, the caret at its end",
      (c.entry.get_text(), c.entry.get_position(), len(c.shown)) == ("row 2", 5, 12))
show(Menu(tag="T", items=[*rows(4), Item(label="Unload Row 1", counted=False)], noun=("model", "models")))
check("an action beside them isn't counted", c.count.get_label() == "4 models")
c.entry.set_text("row 1")
check("nor in a search", c.count.get_label() == "1 of 4" and len(c.shown) == 2)

# ── the pointer ──

def at(x: float, y: float) -> tuple[int, int]:
    """A place on the list, in the window."""
    ok, r = c.scroll.compute_bounds(win.win)
    return int(r.get_x() + x), int(r.get_y() + y)


def pointer(kind: int, x: int, y: int, *more: int) -> None:
    _rig._browser.send(kind, 1, 1, x, y, x, y, 0, *more)
    spin(0.04)


show(Menu(tag="T", items=rows(200)))
picks.clear()
top = c.list.get_row_at_index(0).compute_bounds(c.scroll)[1].get_y()
y = [top + 32 * i + 16 for i in range(60)]
for n in range(20):                                  # a busy GTK merges two moves, so move until it is seen
    pointer(2, *at(100, y[3] - 4 * (n % 2)))
    if c.selected().label == "Row 3":
        break
check("a moving pointer takes the selection", c.selected().label == "Row 3")
pointer(3, *at(100, y[3]), 1)
for below in (0.5, 1, 40, 90):
    pointer(2, *at(100, c.scroll.get_height() + below))
last = c.list.get_selected_row().compute_bounds(c.scroll)[1].get_y()
check(f"dragged out of the list, it stays on a row one can see ({c.selected().label})", 0 <= last < c.scroll.get_height())
pointer(4, *at(100, c.scroll.get_height() + 90), 1)
check("and nothing is picked", picks == [])
pointer(2, *at(100, y[5] - 4))
pointer(2, *at(100, y[5]))
pointer(3, *at(100, y[5]), 1)
pointer(2, *at(100, y[6]))
pointer(4, *at(100, y[6]), 1)
check("let go on another row: nothing", picks == [])
pointer(3, *at(100, y[6]), 1)
pointer(4, *at(100, y[6]), 1)
check("a click picks the row under it", picks == ["Row 6"])
was = c.scroll.get_vadjustment().get_value()
for _ in range(4):
    pointer(6, *at(100, y[6]), 1)                    # one step down
spin(1, lambda: c.scroll.get_vadjustment().get_value() > was + 60)
spin(0.2)
check(f"the wheel moves the list ({was} -> {c.scroll.get_vadjustment().get_value()})", c.scroll.get_vadjustment().get_value() > was + 60)
check("and the selected row is the one under the pointer", c.selected() is not None and c.list.get_selected_row() is c.under() and in_view())
_rig.keys(K["down"])
i = c.shown.index(c.selected())
spin(1, lambda: c.shown.index(c.selected()) == i + 1)
settle()
check("from which the keys go on", c.shown.index(c.selected()) == i + 1 and in_view())

# ── the foot: what the selected row means ──
foot = c.note.get_label
abouts = [Item(label=f"Row {i}", about=f"About {i}." if i % 2 else "") for i in range(60)]
show(Menu(tag="T", items=abouts, note="The window"))
check(f"a row that says nothing leaves the menu's note ({foot()})", foot() == "The window")
_rig.keys(K["down"])
spin(1, lambda: foot() == "About 1.")
check(f"by key ({foot()})", foot() == "About 1.")
settle()
for n in range(20):
    pointer(2, *at(100, y[5] - 4 * (n % 2)))
    if foot() == "About 5.":
        break
check(f"by the pointer ({foot()})", foot() == "About 5.")
for _ in range(4):
    pointer(6, *at(100, y[5]), 1)
spin(0.3)
sel = c.selected()
check(f"by the wheel ({sel.label}: {foot()})", sel is not abouts[5] and foot() == (sel.about or "The window"))
c.entry.set_text("row 7")
check("and by what is typed", foot() == "About 7.")
c.entry.set_text("nothing like it")
check("no row, the note", c.selected() is None and foot() == "The window")
show(Menu(tag="T", items=[Item(label="Row 1", about="Another menu's.")], note="n"))
check("the same row in another menu says that menu's", foot() == "Another menu's.")
show(Menu(tag="T", items=abouts, note="n", select=3))
check("the row it opens on", foot() == "About 3.")
rows_high = c.foot.get_height()
show(Menu(tag="T", items=[Item(label="a", about=LONG + "\n" + LONG)]))
check("however long, one line and no wider", c.foot.get_height() == rows_high and c.compute_bounds(win.win)[1].get_width() == 600)

# ── rows of a menu further down, found from the first ──
first = [Item(label="Mode", section="Look", more=True, text="mode look colour", hint="SODIUM"), Item(label="Wallpaper", section="Look"),
         Item(label="Argon", under="Mode", text="argon purple", current=True), Item(label="Neon", under="Mode"),
         Item(label="Rain", under="Wallpaper", sub="Spectrum"), Item(label="Gaps", section="Windows")]
found = lambda text: (c.entry.set_text(text), [it.label for it in c.shown])[1]
show(Menu(tag="T", items=first, select=5))
check("nothing typed: not there, and the row it opens on is the one meant", ([it.label for it in c.shown], c.selected().label) == (["Mode", "Wallpaper", "Gaps"], "Gaps"))
for text, want in (("mode", ["Mode"]), ("argon", ["Argon"]), ("mode argon", ["Argon"]), ("sodium", []), ("ne", ["Neon"]),
                   ("wallpaper", ["Wallpaper"]), ("spectrum", ["Rain"]), ("look", ["Mode", "Wallpaper"]), ("", ["Mode", "Wallpaper", "Gaps"])):
    check(f"{text!r} finds {want} ({found(text)})", found(text) == want)
found("argon")


def texts(w) -> list[str]:
    out, k = [w.get_label()] if isinstance(w, Gtk.Label) else [], w.get_first_child()
    while k is not None:
        out, k = out + texts(k), k.get_next_sibling()
    return out


check(f"it says where it is {texts(c.selected().row)}", texts(c.selected().row)[:2] == ["Argon", "Mode"])
check("and before what else it says", (found("rain"), texts(c.selected().row))[1] == ["Rain", "Wallpaper · Spectrum"])
check("no count of what isn't in the total", c.count.get_label() == "")
show(Menu(tag="T", items=first, noun=("shortcut", "shortcuts")))
check("the count: the rows of the first level", c.count.get_label() == "3 shortcuts")
check("in a search, what it found", (found("argon"), c.count.get_label())[1] == "1 shortcut")

# ── back to the menu before ──
BACKSPACE = Gdk.KEY_BackSpace
asked = []
c.back_cb = asked.append
hints = lambda: " ".join(texts(c.hints))
one = Menu(tag="ONE", name="one", items=rows(40))
two = Menu(tag="TWO", name="one-more", items=rows(5), back=["menu", "one"])
show(one)
_rig.keys((BACKSPACE, 0))
spin(0.1)
check("a first menu has nothing before it", asked == [] and "BKSP" not in hints())
c.move(33, wrap=False)
settle()
c.pick(c.selected())
show(two)
check(f"the foot says so ({hints()})", hints() == "ENTER SELECT BKSP BACK ESC CLOSE")
_rig.keys((Gdk.KEY_r, 0))
spin(1, lambda: c.entry.get_text() == "r")
_rig.keys((BACKSPACE, 0))
spin(1, lambda: c.entry.get_text() == "")
check("with something typed Backspace deletes it", asked == [] and c.entry.get_text() == "")
c.entry.set_text("ro")
c.entry.set_position(-1)
for _ in range(5):
    _rig._browser.send(7, BACKSPACE, 0)              # held down: pressed again and again, let go once
spin(1, lambda: c.entry.get_text() == "")
spin(0.1)
check("held down to clear the search, it stops there", asked == [] and c.entry.get_text() == "")
_rig._browser.send(8, BACKSPACE, 0)
_rig.keys((BACKSPACE, 0))
spin(1, lambda: asked)
check("in an empty search it goes back", asked == [["menu", "one"]])
show(one)
check(f"to the row it came from ({c.selected().label})", c.selected().label == "Row 33" and in_view())
show(one)
check("opened anew it starts at the top", c.selected().label == "Row 0")
asked.clear()
show(Menu(tag="Q", name="one-ask", lead="Restart now?", items=rows(2), back=["menu", "one", "x"]))
_rig.keys((BACKSPACE, 0))
spin(1, lambda: asked)
check("from a question too", asked == [["menu", "one", "x"]])
asked.clear()
word = c.hints.get_first_child()
while word.get_label() != "BACK":
    word = word.get_next_sibling()
next(g for g in word.observe_controllers() if isinstance(g, Gtk.GestureClick)).emit("released", 1, 1.0, 1.0)
check("and by a click on BACK", asked == [["menu", "one", "x"]])
c.entry.set_text("")

show(Menu(tag="T", items=[Item(label="ARGON", glyph="x", mode=True, under="Mode")]))
c.entry.set_text("argon")
settle()
check("a mode's name is whole beside where it is", not c.selected().row.get_child().get_first_child().get_next_sibling().get_layout().is_ellipsized())
c.entry.set_text("")

# ── the row a search means ──
near = [Item(label="Iridium", section="A", text="iridium rainbow"), Item(label="Left half", section="A", text="left half super+left"),
        Item(label="Rain", section="A"), Item(label="Move to there…", section="A"), Item(label="Move to a place there", section="A"), Item(label="Over the lock", section="B"), Item(label="Lock", section="B", text="lock super+l"), Item(label="Rainy day", section="B")]
show(Menu(tag="T", items=near))
for text, want in (("rain", "Rain"), ("rainb", "Iridium"), ("rainy", "Rainy day"), ("move to there", "Move to there…"), ("super+l", "Lock"), ("super", "Left half"), ("lock", "Lock"), ("the lock", "Over the lock"), ("", "Iridium")):
    c.entry.set_text(text)
    check(f"{text!r} is {want} ({c.selected().label})", c.selected().label == want)
show(Menu(tag="T", items=[Item(label="A rainbow"), Item(label="Rain")]))
c.entry.set_text("rain")
check("a list without headings begins with its newest: the first", c.selected().label == "A rainbow")
c.entry.set_text("")

# ── a question, and the mode on a row ──
show(Menu(tag="T", lead="Restart with Files open?\nIt'll be asked to close.", items=rows(2)))
check("what a question means for you stands below it, quieter", (c.asks.get_label(), c.asks_more.get_label(), c.asks_more.get_visible(), c.asks_more.has_css_class("menu-lead-more"))
      == ("Restart with Files open?", "It'll be asked to close.", True, True))
show(Menu(tag="T", lead="Restart now?", items=rows(2)))
check("one line is one line", not c.asks_more.get_visible())
show(Menu(tag="T", items=[Item(label="Mode", hint="◢ LITHIUM", hint_mode=True)]))
hint = c.selected().row.get_child().get_last_child()
check("the mode on a row is set as on the bar, and whole", hint.has_css_class("mode") and not hint.get_layout().is_ellipsized())

# ── words among the caps ──
capped = Item(label="Close the window and whatever else it had left behind it somewhere on this desktop",
              caps=("Super", "Shift", "Left drag", card.OR, "Super", "Ctrl", "PgDn", card.TO, "0"))
show(Menu(tag="T", items=[capped], width=720))
box = capped.row.get_child().get_last_child()
kinds, w = [], box.get_first_child()
while w is not None:
    kinds.append("word" if w.has_css_class("menu-cap-word") else "cap")
    check(f"{w.get_label()} is whole beside a long label", not w.get_layout().is_ellipsized())
    w = w.get_next_sibling()
check(f"or and … are words, the rest caps {kinds}", kinds == ["cap"] * 3 + ["word"] + ["cap"] * 3 + ["word", "cap"])
check("the label gives way", capped.row.get_child().get_first_child().get_layout().is_ellipsized())
check("and a search for them finds no key", "or" not in capped.text.split() and "…" not in capped.text)
sys.exit(_rig.done())
