# long, covers: widgets/osd/ lib/digitalis/display.py
"""The indicator's Super+P card (widgets/osd/osd.py) while Hyprland answers, is slow, or is silent.

Every press counts, only the last choice is applied, and nothing else waits. The real card is on an
off-screen display. No screen is changed.
"""
from __future__ import annotations

import fcntl
import json
import sys
import time

import _rig
from _rig import check, spin

tmp = _rig.sandbox()
if not _rig.display():
    sys.exit(0)
sys.path.insert(0, str(_rig.REPO / "widgets" / "osd"))
import osd  # noqa: E402

osd.LayerShell = None
osd.APPLY_AFTER, osd.STAY, osd.DISP_STAY, osd.NOTE_STAY = 0.15, 0.5, 0.5, 0.5
applied: list[str] = []
osd.subprocess = type("subprocess", (), {**vars(osd.subprocess), "Popen": lambda argv, **_k: applied.append(argv[-1])})
SCREENS = [{"name": "eDP-1", "width": 2560, "height": 1600}, {"name": "HDMI-A-1", "width": 3840, "height": 2160, "mirrorOf": "none"}]
answer: dict = {"screens": SCREENS, "after": 0.0}


def request(_command, _timeout=1.0):
    time.sleep(answer["after"])
    if answer["screens"] is None:
        raise TimeoutError
    return json.dumps(answer["screens"])


osd.hypr = type("hypr", (), {"request": staticmethod(request)})
osd.Osd.warm_up = lambda self: False
app = osd.Osd()
app.register(None)
app.activate()


def press(n=1):
    for _ in range(n):
        app.command(["disp"])


def gone():
    spin(2, lambda: not app.shown and not app.anim)


press()
check("the first press shows what is on", spin(1, lambda: app.shown) and app.disp_sel == "extend" and app.value.get_label() == "3840 × 2160")
press()
check("the next steps on", spin(1, lambda: app.disp_sel == "external"))
press(2)
check("and what it stops on is applied, once", spin(1, lambda: bool(applied)) and applied == ["mirror"])
gone()

applied.clear()
answer["after"] = 0.25
t = time.monotonic()
press(3)
app.command(["vol", "40", "0"])
check("a slow answer holds nothing up", time.monotonic() - t < 0.1 and app.shown and app.kind == "vol")
check("and every press counted", spin(1, lambda: app.kind == "disp") and app.disp_sel == "panel")
check("then applied", spin(1, lambda: applied == ["panel"]))
gone()

# choosing on, with the answer slower than the wait to apply: what was passed over is never applied
applied.clear()
answer["after"] = 0.0
press()
spin(1, lambda: app.shown)
press()
check("(a choice about to be applied)", spin(1, lambda: app.disp_sel == "external") and app.disp_apply_id and applied == [])
answer["after"] = 0.25
press()
check("a press waiting for its answer still counts", spin(1, lambda: bool(applied)) and applied == ["panel"])
gone()

# ... and slower than the card stays, or with the volume shown meanwhile: still the next choice
for what, meanwhile in (("the card has gone", lambda: gone()), ("the volume is shown", lambda: app.command(["vol", "40", "0"]))):
    applied.clear()
    answer["after"] = 0.0
    press()
    spin(1, lambda: app.shown and app.disp_sel == "extend")
    answer["after"] = 0.8 if what == "the card has gone" else 0.1
    press()
    meanwhile()
    check(f"a press answered once {what} steps on", spin(2, lambda: bool(applied)) and applied == ["external"])
    gone()

gtk = osd.Gtk.Settings.get_default()
for perf in (True, False):
    check(f"performance mode {perf}: fades {not perf}", osd.resident.still(perf) == perf and gtk.get_property("gtk-enable-animations") != perf)

applied.clear()
answer.update(screens=None, after=0.0)
press()
check("no answer isn't “no second screen”", spin(1, lambda: app.shown) and not app.value.get_label()
      and "No second" not in app.note.get_label())
gone()
answer["screens"] = SCREENS[:1]
osd.Path = lambda *_a: tmp / "none"                  # whatever is plugged into this machine
press()
check("none is", spin(1, lambda: app.shown) and not app.value.get_label() and app.note.get_label() == "No second screen plugged in")
check("and nothing was applied", applied == [])
gone()
(tmp / "drm" / "card0-DP-3").mkdir(parents=True)
(tmp / "drm" / "card0-DP-3" / "status").write_text("connected\n")
osd.Path = lambda *_a: tmp / "drm"
press()
said = spin(1, lambda: app.shown) and app.note.get_text().split("\n")
check(f"one on a card that isn't open: the command on a line of its own {said}", said == ["DP-3 needs the other graphics card. Run",
      "digitalis gpus both", "then log out and back in."])
gone()
(tmp / "drm" / "card0-eDP-1").mkdir()
(tmp / "drm" / "card0-eDP-1" / "status").write_text("connected\n")
press()
said = spin(1, lambda: app.shown) and app.note.get_text()
check(f"one on the card in use: no other GPU is offered {said!r}", said == "DP-3 has something plugged in, but Hyprland doesn't see it. Unplug it and plug it back in.")
gone()
answer["screens"] = [SCREENS[0], {**SCREENS[1], "disabled": True}]
press()
check("the other screen off has no figure", spin(1, lambda: app.shown) and (app.tab.get_label(), app.value.get_label()) == ("SCREENS", ""))
gone()
answer["screens"] = [SCREENS[0], {**SCREENS[1], "model": "LG TV SSCR2"}]
press()
check("the screen by its model, and its resolution", spin(1, lambda: app.shown) and app.model.get_visible() and app.model.get_label() == "LG TV SSCR2"
      and (app.tab.get_label(), app.value.get_label()) == ("SCREENS", "3840 × 2160"))
check("(or its port, where it has none)", osd.screen_name(SCREENS[1]) == "HDMI-A-1" and osd.screen_name({**SCREENS[1], "model": "0x0101"}) == "HDMI-A-1")
width = lambda: app.card.measure(osd.Gtk.Orientation.HORIZONTAL, -1)[1] - 2 * osd.SHADOW  # noqa: E731
check(f"the card keeps its width with both ({width()})", width() == osd.CARD_W)
app.command(["vol", "40", "0"])
check("not beside the volume", not app.model.get_visible() and not app.hint.get_visible())
app.command(["scratch"])
check("an empty scratchpad says so", app.hint.get_visible() and app.value.get_label() == "EMPTY" and not app.list.get_visible())
app.command(["scratch", "away"])
check("and goes with it", not app.shown and not app.hide_id)
app.command(["vol", "40", "0"])
app.command(["scratch", "away"])
check("another card stays", app.shown)
app.command(["mic", "1"])
check(f"and with the longest word of its head ({width()})", width() == osd.CARD_W)
gone()

# A brightness key while the idle dim, or a step of the bar's wheel, holds the lock. The level that
# the dim saved is taken only once the lock is free, and the step starts there.
light = tmp / "backlight"
light.mkdir()
(light / "max_brightness").write_text("100")
(light / "brightness").write_text("15")
RUN = osd.RUN
osd.hw = type("hw", (), {"backlight": staticmethod(lambda: light)})
Bus = type("Bus", (), {"call": lambda self, *a: ((light / "brightness").write_text(str(a[4].unpack()[2])), a[-2](self, None, a[-1])),
                       "call_finish": lambda self, r: None})
app.bus = Bus()
with open(RUN / "brightness.lock", "w") as other:
    fcntl.flock(other, fcntl.LOCK_EX)
    (RUN / "brightness.saved").write_text("60")
    check("it waits", app.brightness("up") is None)
    spin(0.1)
    check("the saved level is left to the one with the lock", (RUN / "brightness.saved").exists())
    check("which a dim still easing down stops for", float((RUN / "brightness.woke").read_text()) > 0)
check("then it steps from the level before the dim", spin(1, lambda: (light / "brightness").read_text() == "65") and app.brt_lock is None
      and not (RUN / "brightness.saved").exists())
check("and the next from where that is", app.brightness("down") == 60 and (light / "brightness").read_text() == "60")
sys.exit(_rig.done())
