"""Super+Shift+arrow puts a floating window on its half exactly, with a title bar of Hyprland's or without.

The halves run on a real Hyprland of its own (nest.py). Takes about 5 s. Skipped where it can't run.
"""
import re
import sys

from nest import REPO, Nest, Unavailable

sys.path[:0] = [str(REPO / "widgets/zones"), str(REPO / "widgets")]
import place  # noqa: E402

# x, y, width and height of the frame on a screen of 2048 x 1280, with 30 for the bar and 10 around
WANT = {"l": (10, 40, 1010, 1230), "r": (1028, 40, 1010, 1230), "u": (10, 40, 2028, 611), "d": (10, 659, 2028, 611)}


def rules() -> list[tuple[str, bool]]:
    """Return the windows that templates/hypr-plugins.conf gives no title bar: (class, only while floating)."""
    text = (REPO / "templates/hypr-plugins.conf").read_text()
    found = []
    for rule in re.findall(r"^windowrule \{\n(.*?)^\}", text, re.M | re.S):
        cls = re.search(r"match:class = \^\((.+)\)\$", rule)
        if "no_bar = on" in rule and cls:
            found.append((cls[1].replace("\\", ""), "match:float = true" in rule))
    return found


def the_lists_agree() -> None:
    """A window that is missing in place.py is put a title bar's height too low."""
    assert {c for c, floating in rules() if not floating} == set(place.NO_BAR), rules()
    assert {c for c, floating in rules() if floating} == set(place.NO_BAR_FLOATING), rules()


def main() -> None:
    the_lists_agree()
    with Nest() as n:
        n.screen("A", "2560x1600@60,0x0,1.25")
        n.raw("keyword monitor A,addreserved,30,0,0,0")            # only a screen that is there takes it
        assert n.wait(lambda: n.ask("monitors")[0]["reserved"][1] == 30, 3)
        n.start("widgets/zones/zones.py")
        assert n.wait((n.rundir / "zones.sock").exists, 10), f"no zones: {n.tail()}"
        g = {k: place.number(n.ask(f"getoption {o}") or {}, 0) for k, o in (("border", "general:border_size"), ("bar", "plugin:hyprbars:bar_height"))}
        for cls in ("digitalis.wallpaper", "org.example.App"):
            window = n.start("tests/session/_window.py", cls)
            assert n.wait(lambda cls=cls: (n.ask("activewindow") or {}).get("class") == cls, 10), n.tail()
            if not n.ask("activewindow")["floating"]:
                n.dispatch("togglefloating")
            bar = 0 if cls == "digitalis.wallpaper" else g["bar"]

            def frame(b: float = g["border"], bar: float = bar) -> tuple:
                w = n.ask("activewindow")
                return w["at"][0] - b, w["at"][1] - b - bar, w["size"][0] + 2 * b, w["size"][1] + 2 * b + bar
            for side in "rlud":
                snap = n.run(str(REPO / "bin/dg"), "snap", side)
                snap.wait(20)                                        # on a full computer it takes seconds to start
                assert n.wait(lambda side=side: all(abs(a - b) <= 1 for a, b in zip(frame(), WANT[side], strict=True)), 4), (cls, side, frame(), WANT[side])
            window.kill()                                            # how it closes isn't what this is about
            assert n.wait(lambda: not n.ask("clients"), 10), "still there"


if __name__ == "__main__":
    try:
        main()
    except Unavailable as e:
        print(f"skipped: {e}")
        sys.exit(0)
