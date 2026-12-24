"""An X11 app's menu is no window: no resize edge on it, and none under it."""
import ctypes
import os
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(REPO / "widgets"), str(REPO / "widgets" / "zones"), str(REPO / "tests" / "windows")]
import tiles  # noqa: E402
from common import x11, xpopup  # noqa: E402
from nest import Nest, Unavailable  # noqa: E402

# a window titled Steam, and a menu of the same class with no title, as Steam opens them
APP = """
import ctypes as C, sys, time
X = C.CDLL("libX11.so.6"); X.XOpenDisplay.restype = C.c_void_p
class Hint(C.Structure): _fields_ = [("name", C.c_char_p), ("cls", C.c_char_p)]
L, I = C.c_ulong, C.c_int
class Set(C.Structure): _fields_ = list(zip(
    "bg_pixmap bg border_pixmap border bit win store planes pixel under events no_prop override cmap cursor".split(),
    (L, L, L, L, I, I, I, L, L, I, L, L, I, L, L)))
d = C.c_void_p(X.XOpenDisplay(None)); root = X.XDefaultRootWindow(d)
def window(x, y, w, h, popup, title):
    a = Set(bg=0x204060, override=popup)
    X.XCreateWindow.restype = L
    i = L(X.XCreateWindow(d, L(root), x, y, w, h, 0, 0, 1, None, L(0x2 | 0x200), C.byref(a)))
    X.XSetClassHint(d, i, C.byref(Hint(b"steamwebhelper", b"steam")))
    if title: X.XStoreName(d, i, title)
    X.XMapWindow(d, i)
    X.XFlush(d)
window(300, 200, 900, 700, 0, b"Steam")
time.sleep(1)
window(300, 260, 180, 288, 1, None)
time.sleep(60)
"""


def client(**k) -> dict:
    return {"address": "0x1", "pid": 7, "class": "steam", "initialClass": "steam", "title": "", "initialTitle": "",
            "size": [144, 230], "xwayland": True, "floating": True, **k}


def test_matched_at_the_screens_scale() -> None:
    wins = [x11.XWin(1, "steam", "Steam", (1257, 1497), False), x11.XWin(2, "steam", "", (181, 288), True)]
    assert xpopup.judge(client(), wins) is True
    assert xpopup.judge(client(title="Steam", size=[1006, 1198]), wins) is False
    assert xpopup.judge(client(title="Settings", size=[850, 722]), wins) is None


def test_without_the_x_server() -> None:
    was = os.environ.pop("DISPLAY", None)
    try:
        assert xpopup.is_popup(client(address="0x2"))
        assert not xpopup.is_popup(client(address="0x3", title="Steam Settings", initialTitle="Steam Settings"))
        assert not xpopup.is_popup(client(address="0x4", floating=False))
        assert not xpopup.is_popup(client(address="0x5", xwayland=False))
    finally:
        if was is not None:
            os.environ["DISPLAY"] = was


def edges(n: Nest) -> list[tuple]:
    g = tiles.Geo()
    g.border, g.reach, g.gi, g.pad, g.bar, g.group = 2, 12, 4, (0, 0, 0), 0, 0
    return tiles.Scene(n.ask("clients"), n.ask("monitors"), {}, g).strips()


def test_a_menu_keeps_its_own_edges() -> None:
    try:
        ctypes.CDLL("libX11.so.6")
        nest = Nest(plugins=False).__enter__()
    except (OSError, Unavailable) as e:
        print(f"skipped: {e}")
        return
    try:
        nest.screen("A", "2560x1600@60,0x0,1.25")
        os.environ["DISPLAY"] = nest.env["DISPLAY"]
        nest.run(sys.executable, "-c", APP)
        assert nest.wait(lambda: len(nest.ask("clients") or []) == 2, 15), nest.tail()
        window, menu = sorted(nest.ask("clients"), key=lambda c: -c["size"][0])
        assert xpopup.is_popup(menu) and not xpopup.is_popup(window)
        nest.dispatch(f"setfloating address:{window['address']}")
        nest.dispatch(f"movewindowpixel exact {menu['at'][0] - 4} {menu['at'][1] - 40},address:{window['address']}")
        assert nest.wait(lambda: nest.ask("clients")[0]["at"][0] == menu["at"][0] - 4 or nest.ask("clients")[1]["at"][0] == menu["at"][0] - 4, 3)
        (x, y), (w, h) = menu["at"], menu["size"]
        over = [e for e in edges(nest) if e[0] < x + w and x < e[2] and e[1] < y + h and y < e[3]]
        assert not over, f"resize edges on the menu {(x, y, w, h)}: {over}"
        assert edges(nest), "the window under it has none either"
        # what this is for: taken for a window, the menu has them
        xpopup.is_popup, real = (lambda c: False), xpopup.is_popup
        try:
            assert any(e[4] == "nw-resize" and e[0] < x + 5 and x < e[2] and e[1] < y + 5 and y < e[3] for e in edges(nest))
        finally:
            xpopup.is_popup = real
    finally:
        nest.__exit__()


if __name__ == "__main__":
    for name, test in list(globals().items()):
        if name.startswith("test_"):
            test()
            print("ok", name)
