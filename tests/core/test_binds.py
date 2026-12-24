"""widgets/common/binds.py: which keys stand on one row, and how binds.conf is read."""
import sys

from _sandbox import REPO, run, sandbox

sandbox()
sys.path.insert(0, str(REPO / "widgets"))
from common import binds  # noqa: E402
from common.binds import Part, Stroke  # noqa: E402

SUPER = ("Super",)


def strokes(*keys: str, mods: tuple = SUPER) -> list[list[Stroke]]:
    return [[Stroke(mods, k)] for k in keys]


def test_two_ways_keep_their_modifiers() -> None:
    assert binds.parts([[Stroke(SUPER, "Q"), Stroke(("Alt",), "F4")]]) == [Part(SUPER, ("Q",)), Part(("Alt",), ("F4",))]
    assert not any(p.again for p in binds.parts([[Stroke(SUPER, "L"), Stroke(SUPER, "K")]]))


def test_three_ways_say_shared_modifiers_once() -> None:
    assert [p.again for p in binds.parts([[Stroke(SUPER, k) for k in ("mouse_down", "bracketright", "Page_Down")]])] == [False, True, True]


def test_a_family_shares_its_modifiers() -> None:
    assert binds.parts(strokes("left", "right")) == [Part(SUPER, ("left", "right"))]
    with_letters = [[Stroke(SUPER, "left"), Stroke(SUPER, "H")], [Stroke(SUPER, "right")]]
    assert binds.parts(with_letters) == [Part(SUPER, ("left", "right")), Part(SUPER, ("H",), again=True)]


def test_a_long_family_is_a_run() -> None:
    assert binds.parts(strokes(*"1234567890")) == [Part(SUPER, ("1", "0"), run=True)]


def test_what_is_read() -> None:
    text = """
# ── hardware keys (a note) ───
bindeldu = , XF86AudioRaiseVolume, volume, exec, louder
bindrdu = $mod, Super_L, launcher, exec, menu   # a comment
bind = $mod, X, exec, nothing with a description
bindd = $mod, broken
submap = modal
bindd = $mod, Y, only in here, exec, x
submap = reset
bindmd = $mod SHIFT, mouse:272, resize, resizewindow
"""
    volume, tap, drag = binds.read(text)
    assert (volume.stroke, volume.section, volume.argument, volume.flags, volume.line) == (Stroke((), "AudioRaiseVolume"), "hardware keys", "louder", "eldu", 3)
    assert tap.stroke == Stroke((), "Super_L") and tap.argument == "menu"
    assert drag.stroke == Stroke(("Super", "Shift"), "mouse:272") and drag.dispatcher == "resizewindow"


def test_a_key_that_is_not_listed() -> None:
    assert [binds.name(k).cap for k in ("F12", "KP_Add", "mouse:275", "g")] == ["F12", "KP add", "Button 4", "G"]


run(dict(globals()))
