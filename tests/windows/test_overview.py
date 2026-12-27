"""The overview's bookkeeping while it opens, without a display. Hyprland's side is made up."""
import sys
import time
from pathlib import Path
from types import SimpleNamespace

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "widgets" / "overview"))

try:
    import gi
    gi.require_version("Gtk", "4.0")
except (ImportError, ValueError) as e:
    print(f"skipped: no GTK here ({e})")
    raise SystemExit(0) from None
import overview  # noqa: E402  (first: it sets the path)
import cards  # noqa: E402


def opening() -> tuple:
    """An overview asking Hyprland what there is, and the list its questions go to."""
    o, asked = overview.Overview(show=False), []
    o.work = lambda fn, *a: asked.append((fn, a))
    o.composing, o.win = "", SimpleNamespace(get_visible=lambda: True)
    o.take_screen = lambda _gen: False                 # it needs a display, as show() does
    o.show = lambda: None
    overview.modal.refused = lambda: False
    overview.modal.let_go = lambda _win, _done=None, moved=False: None
    o.open()
    assert o.reading and o.state == "waiting" and len(asked) == 1
    return o, asked


def test_closed_while_reading() -> None:
    """A window that closes during a request can still be in the answer. Hyprland is asked again."""
    o, asked = opening()
    o.on_closed("0x1")
    o.begin(o.gen, [], [], {})
    assert len(asked) == 2, "the list from before the close was taken"


def test_typed_before_it_shows() -> None:
    """It keeps the keys that come before it shows, and Esc closes it.

    They went to the window behind, such as a terminal's prompt.
    """
    o, _asked = opening()
    key = SimpleNamespace(get_current_event=lambda: None)
    for ch in "ab":
        assert o.on_key(key, ord(ch), 38, overview.Gdk.ModifierType(0)) is True
    assert [k[0] for k in o.early] == [97, 98] and not o.filter
    o.on_key(key, overview.Gdk.KEY_Escape, 9, overview.Gdk.ModifierType(0))
    assert o.state == "closing" and not o.early


def test_a_password_prompt_that_came_meanwhile() -> None:
    """It never takes the keyboard from a prompt that came up as it asked Hyprland."""
    o, _asked = opening()
    took, keyboard = [], overview.modal.keyboard
    o.win = SimpleNamespace(get_visible=lambda: False, set_visible=took.append)
    o.im = SimpleNamespace(reset=lambda: None, focus_in=lambda: None)
    o.go_to_screen, o.set_input, o.view = lambda _m: None, lambda _on: None, SimpleNamespace(queue_draw=lambda: None)
    overview.modal.refused, overview.modal.keyboard, gm = lambda: True, lambda *_a, **_k: took.append("keys"), overview.gdk_monitor
    overview.gdk_monitor = lambda _name: None
    try:
        overview.Overview.take_screen(o, o.gen)
        assert not took and o.state == "hidden", (took, o.state)
    finally:
        overview.modal.refused, overview.modal.keyboard, overview.gdk_monitor = lambda: False, keyboard, gm


def test_a_search_folds_accents() -> None:
    """A search finds words in any order and without their accents, and a workspace by its whole name."""
    o, _asked = opening()
    c = cards.Card({"address": "0x1", "at": [0, 0], "size": [9, 9], "class": "org.gnome.TextEditor", "title": "\u00dcbung Stra\u00dfe",
                    "workspace": {"id": 10, "name": "10"}}, {"x": 0, "y": 0}, True)
    o.rehint = lambda: None
    for text, found in (("ubung", True), ("strasse texted", True), ("stra\u00dfe \u00fcb", True), ("10", True), ("1", False), ("ubung zz", False)):
        o.set_filter(text)
        assert o.in_grid(c) == found, text


def test_opened_while_waiting() -> None:
    """A window that opens before the overview is visible is read again once it is.

    Its timer stays.
    """
    o, asked = opening()
    assert o.on_opened("0x2") is True
    o.state, o.mon = "open", {"id": 0}
    assert o.on_opened("0x2") is False and asked[-1][0] == o.opened_io
    o.state = "hidden"
    assert o.on_opened("0x2") is False


def test_its_screen_unplugged_while_reading() -> None:
    """Hyprland named a screen that is unplugged by the time its answer is here.

    It is asked again, and nothing is shown for the missing screen.
    """
    def screen(name: str) -> dict:
        return {"id": 0, "name": name, "focused": True, "x": 0, "y": 0, "width": 1280, "height": 800, "scale": 1.0,
                "activeWorkspace": {"id": 1, "name": "1"}, "specialWorkspace": {"id": 0, "name": ""}}
    there = SimpleNamespace(get_geometry=lambda: SimpleNamespace(width=1280, height=800))
    overview.gdk_monitor = lambda name: there if name == "A" else None
    o, asked = opening()
    on, o.show = [], lambda: None
    overview.LayerShell = SimpleNamespace(set_monitor=lambda _w, gm: on.append(gm))
    o.empty, o.refresh_desks = lambda *_a, **_k: None, lambda: None
    o.view, o.grid_bottom = SimpleNamespace(warm=lambda _c: None), 700
    o.begin(o.gen, [], [screen("B")], {})
    end = time.monotonic() + 1
    while len(asked) < 2 and time.monotonic() < end:
        overview.GLib.MainContext.default().iteration(False)
    assert o.state == "waiting" and len(asked) == 2 and not on, "laid out for a screen that has gone"
    o.begin(o.gen, [], [screen("A")], {})
    assert on == [there] and not o.reading
    # and the same screen as last time, unplugged before the answer is here: it still opens, on what
    # is left
    o.leave(None)
    o.state = "hidden"                            # as hide() does, once the keyboard is given back
    overview.gdk_monitor = lambda _name: None
    o.open()
    o.screens_changed()
    assert o.state == "waiting", "the overview gave up as the last one's screen went"


def test_an_answer_about_a_window_that_has_closed() -> None:
    """Asked about as it opened, closed before the answer was here: no card for it.

    And its address, given to the next window while the old card still fades, is that window's.
    """
    o, asked = opening()
    o.state, o.mon, o.reading = "open", {"id": 0, "x": 0, "y": 0, "lw": 1280, "lh": 800, "px": 1}, False
    o.relayout = o.refresh_desks = lambda: None
    o.jobs = SimpleNamespace(put=lambda _job: None)
    k = {"address": "0x2", "class": "a", "title": "a", "mapped": True, "at": [0, 0], "size": [400, 300], "monitor": 0,
         "workspace": {"id": 1, "name": "1"}}
    o.on_opened("0x2")
    _fn, (gen, _addr, first) = asked[-1]
    o.on_closed("0x2")
    o.opened(gen, k, first)
    assert not o.cards, "a card for a window that has closed"
    o.on_opened("0x2")
    o.opened(gen, k, first)
    assert not o.cards, "the closed one's answer taken for the next one's"
    o.opened(gen, k, asked[-1][1][2])
    old = o.cards[0]
    o.on_closed("0x2")
    assert old.gone and o.cards == [old]
    o.on_opened("0x2")
    o.opened(gen, k, asked[-1][1][2])
    assert [c.gone for c in o.cards] == [True, False], "the next window at that address has no card"
    assert [c for c in o.cards if c.addr == "0x2"] == o.cards[1:], "its picture would go to the card fading out"


def test_a_window_named_late_at_a_closed_one_s_address() -> None:
    """A window has no name as it opens, and has the address of one whose card still fades.

    The name isn't given to the old card, and brings the new window its own. A late picture doesn't
    reach the wrong card either.
    """
    o, asked = opening()
    o.state, o.mon, o.reading = "open", {"id": 0, "x": 0, "y": 0, "lw": 1280, "lh": 800, "px": 1}, False
    o.relayout = o.refresh_desks = lambda: None
    o.view = SimpleNamespace(queue_draw=lambda: None)
    grabs: list = []
    o.jobs = SimpleNamespace(put=grabs.append)
    k = {"address": "0x2", "class": "a", "title": "old", "mapped": True, "at": [0, 0], "size": [400, 300], "monitor": 0,
         "workspace": {"id": 1, "name": "1"}}
    o.act = "0x2"
    o.on_opened("0x2")
    o.opened(o.gen, k, asked[-1][1][2])
    old = o.cards[0]
    o.on_closed("0x2")
    o.on_opened("0x2")
    o.opened(o.gen, {**k, "class": "", "title": ""}, asked[-1][1][2])
    n = len(asked)
    o.on_title("0x2", "new")
    assert old.title == "old", "the closing window's card took the new one's title"
    assert len(asked) == n + 1, "the new window was never asked about"
    o.opened(o.gen, {**k, "title": "new"}, asked[-1][1][2])
    new = o.cards[1]
    assert new.title == "new" and grabs == [[old], [new]]
    pic = SimpleNamespace(get_width=lambda: 400, get_height=lambda: 300)
    o.on_pic(old, pic, False)
    assert old.tex is None and new.tex is None
    o.on_pic(new, pic, False)
    assert new.tex is pic
    # Esc goes to the window used last there, not to the one that has closed
    o.on_closed("0x2")
    assert o.act is None and o.newest is None


def test_cards_rest_on_whole_pixels() -> None:
    """At 1.25 a card or a tile left between two device pixels has soft edges on both sides."""
    def whole(r: tuple, s: float) -> bool:
        return all(abs(v * s - round(v * s)) < 1e-6 for v in (r[0], r[1], r[0] + r[2], r[1] + r[3]))
    mon = {"x": 0, "y": 0}
    for s, w, h in ((1.25, 2048, 1280), (4 / 3, 1920, 1200), (1.0, 1920, 1080), (1.5, 1706.6667, 1066.6667)):
        for n in range(1, 8):
            grid = [cards.Card({"address": hex(i), "at": [0, 0], "size": [900 + 37 * i, 700], "workspace": {}}, mon, True)
                     for i in range(n)]
            desks = [cards.Desk(i) for i in range(n)]
            top = cards.place_desks(desks, w, h, None, s)
            cards.arrange(grid, w, h, h - top + 30, s)
            assert all(whole(c.t, s) for c in grid) and all(whole(d.r, s) for d in desks), (s, n)


def test_a_window_of_impossible_size_costs_its_own_picture() -> None:
    """A window squeezed below zero reports a negative size, read as unsigned.

    It has no picture, and the others of the batch have theirs.
    """
    import struct

    import capture
    sizes, c, got = {1: (2 ** 32 - 6, 40), 2: (4, 3), 3: (0, 0), 4: (4, 2 ** 32 - 1), 5: (4, 4)}, capture.Capture.__new__(capture.Capture), {}
    c.next, c.free, c.handlers, c.shm, c.export = 10, [], {}, 3, 4
    # Shared memory, which a GPU without a buffer for the picture falls back to.
    c.gpu, c.gpu_formats, c.dead = None, frozenset(), None
    c.send, asked = lambda obj, op, payload=b"", fds=(): obj == 4 and asked.append(struct.unpack("<IiI", payload)), []

    def answer(_left: float) -> bool:
        while asked:
            frame, _cursor, window = asked.pop(0)
            w, h = sizes[window]
            c.handlers[frame](0, struct.pack("<IIII", capture.XRGB8888, w, h, w * 4 & 0xFFFFFFFF))
            c.handlers[frame](6, b"")
            if frame in c.handlers:
                c.handlers[frame](3, b"")
        return True
    c.dispatch = answer
    c.grab_many(list(sizes), lambda a, pic: got.__setitem__(a, pic and (pic.width, pic.height)))
    assert got == {1: None, 2: (4, 3), 3: None, 4: None, 5: (4, 4)}, got


def test_cards_of_a_row_stand_evenly() -> None:
    """Small windows among large ones: evenly apart, none under 120 px, all on the screen."""
    mon = {"x": 0, "y": 0}
    for sizes in (((1000, 1200), (300, 200), (1000, 1200), (420, 260)), ((60, 1200),) * 9, ((90, 1100), (1900, 1100), (80, 1100)),
                  ((40, 1200),) * 30, ((1900, 300),) * 5):
        grid = [cards.Card({"address": hex(i), "at": [0, 0], "size": list(wh), "workspace": {}}, mon, True) for i, wh in enumerate(sizes)]
        cards.arrange(grid, 2048, 1280, 160)
        assert all(c.slot >= min(120, 2048 / 30) and c.t[2] > 0 for c in grid), sizes
        rows: dict = {}
        for c in grid:
            rows.setdefault(round(c.t[1] + c.t[3]), []).append(c)
        for row in rows.values():
            for a, b in zip(row, row[1:], strict=False):
                gap = cards.TIGHT_X if len(sizes) == 30 else cards.GAP_X
                assert abs(b.t[0] - (a.t[0] + a.slot) - gap) <= 1, (sizes, a.t, a.slot, b.t)
        assert min(c.t[0] for c in grid) >= 71 and max(c.t[0] + c.slot for c in grid) <= 1977, sizes
        assert min(c.t[1] for c in grid) >= 77 and max(c.t[1] + c.t[3] for c in grid) <= 1280 - 160, sizes
    for n in range(1, 26):                           # any number, on a small screen: none runs off its sides
        grid = [cards.Card({"address": hex(i), "at": [0, 0], "size": [(60, 900, 500, 1500)[i % 4], (900, 850, 400, 300)[i % 4]], "workspace": {}}, mon, True)
                for i in range(n)]
        cards.arrange(grid, 1536, 864, 160)
        assert min(c.t[0] for c in grid) >= 71 and max(c.t[0] + c.t[2] for c in grid) <= 1465, n


def test_a_right_to_left_title_starts_beside_its_icon() -> None:
    """A right-to-left title starts beside its icon.

    Laid out from the far end of its room, it would leave a gap between the icon and the words.
    """
    import view
    gi.require_version("PangoCairo", "1.0")
    from gi.repository import PangoCairo
    ctx = PangoCairo.FontMap.get_default().create_context()
    v = SimpleNamespace(layouts={})

    def laid(txt: str) -> int:
        def make(_t: str) -> object:
            lay = view.Pango.Layout.new(ctx)
            lay.set_text(txt, -1)
            return lay
        v.create_pango_layout = make
        return view.View.layout(v, txt, "sans 13px", 600)[0].get_pixel_extents()[1].x
    assert [laid(t) for t in ("Documents", "\u0645\u0631\u062d\u0628\u0627", "\u0645\u0631\u062d\u0628\u0627 - a title")] == [0, 0, 0]


def test_a_carried_file_goes_where_it_rests() -> None:
    """A file dragged from a program goes to the card it rests on, not to one it only passed or came in over."""
    left, ticks = [], []
    card = cards.Card({"address": "0x1", "at": [0, 0], "size": [9, 9], "class": "a", "title": "a", "workspace": {"id": 1, "name": "1"}},
                      {"x": 0, "y": 0}, True)
    a = SimpleNamespace(state="open", drag=None, rest=None, over=None, over_src=0, desk_at=lambda *_a: None, card_at=lambda *_a: card,
                        relight=lambda: None, leave=left.append, view=SimpleNamespace(add_tick_callback=ticks.append, queue_draw=lambda: None))
    a.carried = lambda rest: overview.Overview.carried(a, rest)

    def to(x: float, y: float) -> None:
        overview.Overview.on_carried(a, x, y)

    to(100, 100)
    assert not a.over_src                       # it only came in there
    to(200, 100)
    assert a.over is card and a.over_src
    overview.GLib.source_remove(a.over_src)
    a.carried((200, 100))
    to(300, 100)                                # it goes on before the frame
    ticks.pop()()
    assert not left
    overview.GLib.source_remove(a.over_src)
    a.carried((300, 100))
    ticks.pop()()
    assert left == [card]


def test_a_resting_pointer_leaves_the_choice_to_the_keys() -> None:
    """GTK says again where the pointer is after each layout. Enter in a search went to the card that came to lie there."""
    chosen, under = object(), object()
    a = SimpleNamespace(state="open", ptr=(50, 50), drag=None, press=None, hdesk=None, sel=chosen, pointer=False, over_close=False,
                        desk_at=lambda *_a: None, card_at=lambda *_a: under, on_close_button=lambda *_a: False,
                        hott=SimpleNamespace(set=lambda _v: None), relight=lambda: None)
    overview.Overview.on_motion(a, None, 50, 50)
    assert a.sel is chosen
    overview.Overview.on_motion(a, None, 51, 50)
    assert a.sel is under


def test_the_key_that_sent_a_window_there_brings_it_back() -> None:
    sent, card = [], SimpleNamespace(ws_name="2", gone=False, shown=True)
    a = SimpleNamespace(state="open", drag=None, dsel=None, sel=card, cur=2, send=lambda _c, where: sent.append(where), view=SimpleNamespace(queue_draw=lambda: None))
    for card.ws_name, where in (("2", "special:scratch"), ("special:scratch", "special:scratch"), ("special:scratch", "special:dropdown"), ("special:dropdown", "special:dropdown")):
        overview.Overview.send_lit(a, where)
    assert sent == ["special:scratch", 2, "special:dropdown", 2]


def test_the_drop_downs_own_terminal_is_a_window_once_it_is_out() -> None:
    k = {"class": "digitalis.dropdown", "title": "t", "workspace": {"id": -99, "name": "special:dropdown"}}
    assert not cards.listed(k) and cards.listed({**k, "workspace": {"id": 2, "name": "2"}})


def test_without_motion_all_is_there_at_once() -> None:
    """Only what waits for Hyprland, such as the backdrop over a change of workspace, is still held."""
    was, cards.motion.still = cards.motion.still, lambda: True
    try:
        tw, t = cards.Tween(0.0), cards.now()
        tw.to(1.0, 0.2, t + 5)
        assert tw.at(t - 0.01) == 1.0 and not tw.busy(t - 0.01)
        tw.to(0.0, 0.2, t + 5, waits=True)
        assert tw.at(t + 4) == 1.0 and tw.busy(t + 4) and tw.at(t + 5) == 0.0
    finally:
        cards.motion.still = was


def test_the_hint_line_goes_only_for_another_line() -> None:
    """A search changes one word of the hint line (Esc: CLOSE, CLEAR), and the line stays.

    A card in hand has a line of its own.
    """
    fades = []
    a = SimpleNamespace(drag=None, filter="", hints=overview.HINTS_GRID, hints_was=None, hintt=SimpleNamespace(set=fades.append, to=lambda *_a: None), empt=cards.Tween(0.0))
    a.hints_now = lambda: overview.Overview.hints_now(a)
    a.filter = "e"
    overview.Overview.rehint(a)
    assert a.hints[-1][:2] == ("ESC", "CLEAR") and not fades
    a.drag = object()
    overview.Overview.rehint(a)
    assert a.hints == overview.HINTS_DRAG and a.hints_was[-1][1] == "CLEAR" and fades == [0.0]


def test_what_a_terminal_has_not_drawn_looks_like_its_empty_lines() -> None:
    """The picture's right half is black. It gets the ground's colour, and brighter text stays."""
    from gi.repository import Gdk, GLib, Gsk, Gtk
    row = bytes((16, 32, 48, 255)) * 9 + bytes((240, 240, 240, 255)) + bytes((0, 0, 0, 255)) * 10
    tex = Gdk.MemoryTexture.new(20, 20, Gdk.MemoryFormat.R8G8B8A8, GLib.Bytes.new(row * 20), 80)
    s = Gtk.Snapshot()
    overview.View.cover(s, tex, False, "#102030", 0, 0, 20, 20, 1.0)
    r = Gsk.CairoRenderer.new()
    r.realize(None)
    out = r.render_texture(s.to_node(), None)
    r.unrealize()
    down = Gdk.TextureDownloader.new(out)
    down.set_format(Gdk.MemoryFormat.R8G8B8A8)
    data, stride = down.download_bytes()
    px = data.get_data()[10 * stride:]
    assert px[4 * 3:4 * 3 + 3] == px[4 * 15:4 * 15 + 3] == bytes((16, 32, 48)), "a black part"
    assert px[4 * 9] == 240


def test_many_windows_all_have_room() -> None:
    """Dwindle leaves slivers from the ninth window on. They got one row, with no room for a title."""
    for screen in ((1366, 768), (2048, 1280)):
        for n in (12, 40, 150, 300):
            some = [SimpleNamespace(real=(0, 0, *((900, 500), (300, 500), (4, 200), (-8, 900))[min(i, 3)]), t=None, slot=0) for i in range(n)]
            cards.arrange(some, *screen, 192)
            for c in some:
                x, y, w, h = c.t
                assert w >= 4 and h >= 8 and x >= 0 and x + w <= screen[0], f"{n} on {screen}: {c.t}"
                assert y >= cards.TOP - 1 and y + h + (cards.LABEL if c.slot else 0) <= screen[1] - 192 + 1, f"{n} on {screen}: {c.t}"
            assert n > 40 or min(c.slot for c in some) >= 90, f"{n} on {screen}: no room for a title"


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
