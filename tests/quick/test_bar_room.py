#!/usr/bin/env python3
"""What gives way on a bar without room for everything: which readouts, and in which order.

Each bar has its own room.
"""
import ast
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

from _rig import REPO, WIDGETS, run, world

root = world(display=False)
sys.path.insert(0, str(WIDGETS))
from common import tabs  # noqa: E402
from common.panels import HOVER_WORDS  # noqa: E402

LEFT = [(0, 114, "DIGITALIS"), (117, 27, "01"), (146, 27, "02"), (175, 14, "\U000f04ae"), (190, 14, "\U000f040a"),
        (205, 14, "\U000f04ad"), (220, 300, "PLAYING Song"), (520, 80, "SYNC 3h")]
RIGHT = [(700, 95, "CLAUDE 42%"), (795, 96, "LLM qwen"), (891, 330, "CPU 7%\u200bMEM 40%\u200bTEMP 61°\u200bIGPU 7%\u200bDGPU off"),
         (1221, 60, "BT 2"), (1281, 134, "NET \u2193340K \u219112K"), (1415, 72, "VOL 40%"), (1487, 74, "BRT 55%"), (1561, 74, "BAT 68%"),
         (1635, 75, "KBD flow"), (1710, 130, "TUE 22 DEC 04:00"), (1840, 100, "\u25e2 SODIUM"), (1940, 43, "\u23fb")]
FULL = 1283                                          # px of the right side with all of that


def watcher(width: float, missing=()) -> tabs.Watcher:
    w = tabs.Watcher(write=lambda *_a: None, missing=lambda: set(missing))
    w.outs = {"eDP-1": width}
    w.space.bars = lambda room=False: [(int(width), FULL, LEFT, RIGHT)]
    w.measure()
    return w


def want(what: str) -> None:
    tabs.WANT.mkdir(parents=True, exist_ok=True)
    (tabs.WANT / "eDP-1").write_text(what + "\n")


def test_what_a_bar_holds() -> None:
    s = tabs.Side.of(FULL, LEFT, RIGHT)
    assert (s.first, s.own, s.right) == (116, 80, FULL)         # not the title, nor its buttons
    assert set(s.shown) == {"claude", "llm", "system", "temp", "igpu", "dgpu", "net", "rates", "brt", "kbd", "names"}, s.shown
    assert s.shown["net"] + s.shown["rates"] == 134
    assert sum(s.shown[p] for p in ("system", "temp", "igpu", "dgpu")) == 330


def test_the_counts_go_last() -> None:
    """A tab with windows always keeps its number. It loses its count only after the empty tabs."""
    def fitted(px: float) -> list[tuple[str, int]]:
        some = [{"label": f"{i:02d}", "keys": ["web"] if i < 9 else [], "rank": 0 if i == 3 else 2} for i in range(1, 11)]
        tabs.fit(some, px, "sans")
        return [(t["text"], t["level"]) for t in some]
    wide, narrow, least = fitted(400), fitted(300), fitted(100)
    assert all(text for text, _ in wide)
    assert [text for text, _ in narrow[8:]] == ["", ""] and all("<span" in text for text, _ in narrow[:8]), narrow
    assert [text for text, _ in least[:8]] == [f"{i:02d}" for i in range(1, 9)], least


def test_workspaces_with_a_name() -> None:
    """Hyprland numbers them below 0. The one in front has its name on the last tab, and the bar's own words don't count as one."""
    def shown(front: int, over: str = "", *wins: tuple[int, str]) -> list[tuple]:
        names = {1: "1", 12: "12", -1337: "mail", -1338: "a long one", -98: "special:music", -99: "special:scratch", -97: "special:digitalis-closing"}
        mon = {"name": "a", "focused": True, "width": 1920, "height": 1080, "activeWorkspace": {"id": front}, "specialWorkspace": {"name": over}}
        windows = [{"address": str(n), "class": "foot", "workspace": {"id": i, "name": names[i]}} for n, i in enumerate(wins)]
        kept, tabs.ipc.answers = tabs.ipc.answers, lambda *_w, **_k: [windows, [mon], [{"id": i, "name": n} for i, n in names.items()]]
        try:
            read = tabs.Watcher(write=lambda *_a: None, missing=set).read()[0]
        finally:
            tabs.ipc.answers = kept
        return [(t["slot"], t["label"].strip(tabs.NAME_MARK), len(t["keys"]), *t["class"][1:]) for t in read if t["keys"] or len(t["class"]) > 2]
    assert shown(-1337) == [("more", "MAIL", 0, "active", "empty")]
    assert shown(1, "", -1337) == [("1", "01", 0, "active", "empty"), ("more", "MAIL", 1)]
    assert shown(1, "", -1337, -1338, 12) == [("1", "01", 0, "active", "empty"), ("more", "+3", 3)]
    assert shown(-1337, "special:music", -1337, -98) == [("more", "MUSIC", 1, "special", "active")]
    assert shown(1, "", -97, -99) == [("scratch", "SC", 1), ("1", "01", 0, "active", "empty")]
    assert tabs.name_label("a long one") == tabs.NAME_MARK + "A LONG…"
    assert tabs.BarSpace.TAB.match(tabs.name_label("mail") + "\u200b") and not tabs.BarSpace.TAB.match("MAIL 3")


def test_the_wallpaper_manager_is_no_terminal() -> None:
    assert [tabs.icon_key(c, "Wallpaper") for c in ("digitalis.wallpaper", "digitalis.dropdown")] == ["picture", "terminal"]


def test_a_lone_dot_stays_a_dot() -> None:
    """A lone dot stays a dot, because its count is no narrower.

    A mix of dots and counts would save nothing and look random.
    """
    assert tabs.tab("01", [""], 2, "sans") == tabs.tab("01", [""], 0, "sans")
    assert tabs.tab("01", ["web"], 2, "sans")[1] < tabs.tab("01", ["web"], 0, "sans")[1]


def test_a_new_size_without_an_event() -> None:
    mon = {"name": "eDP-1", "width": 2560, "height": 1600, "scale": 1.25, "transform": 0}
    assert tabs.Watcher.widths([mon]) == {"eDP-1": 2048} and tabs.Watcher.widths([{**mon, "transform": 1}]) == {"eDP-1": 1280}
    # the loop asks for the sizes when its time is up, and only then draws
    w, drawn, turns = tabs.Watcher(write=lambda *_a: None, missing=set), [], []
    w.outs = {"eDP-1": 2048.0}

    class Quiet:
        def lines(self, wait, _also=()):
            turns.append(wait)
            if len(turns) > 2:
                raise EOFError
            time.sleep(min(wait, 0.03))
            return []

        def close(self): ...
    kept = tabs.ipc.Events, tabs.ipc.answers, tabs.SCREENS, tabs.RECHECK
    tabs.ipc.Events, tabs.ipc.answers = Quiet, lambda *_w, **_k: [[{**mon, "width": 1366, "scale": 1}]]
    tabs.SCREENS, tabs.RECHECK = 0.02, (0.02, 0.02)
    w.update = lambda ask=False: drawn.append(ask)
    try:
        w.follow()
    except EOFError:
        pass
    finally:
        tabs.ipc.Events, tabs.ipc.answers, tabs.SCREENS, tabs.RECHECK = kept
    assert drawn[:2] == [False, False] and w.resized, (drawn, turns)


def test_a_screen_looked_at_again() -> None:
    """A new size or scale is in force after the word of it, which is all that comes."""
    w = tabs.Watcher(write=lambda *_a: None, missing=set)
    assert not w.relevant("activewindow>>x,y") and not w.resized
    assert w.relevant("configreloaded>>") and w.resized


def test_the_order_and_that_it_fits() -> None:
    want("title")
    before = 0
    for width in range(2100, 1000, -20):
        w = watcher(width)
        k, room = w.plan("eDP-1", width, 150)
        assert k >= before, (width, k, before)                  # narrower: never fewer
        assert room >= 150 or k == len(tabs.STEPS), (width, k, room)
        before = k
    assert tabs.STEPS[:3] == ("kbd", "brt", "llm") and watcher(2100).plan("eDP-1", 2100, 150)[0] == 0
    want("")                                                    # nothing playing: no room kept for it
    quiet = watcher(1600).plan("eDP-1", 1600, 150)[0]
    want("title")
    assert quiet < watcher(1600).plan("eDP-1", 1600, 150)[0]


def test_a_wider_clock_takes_its_room() -> None:
    """On a bar that hasn't been asked yet, and in what is free without asking."""
    want("title")
    for width in range(1000, 2100, 20):
        assert tabs.Watcher(missing=set, extra=60).plan("eDP-1", width + 60, 150) == tabs.Watcher(missing=set).plan("eDP-1", width, 150)
    tight = []
    for extra in (0, 60):
        w = tabs.Watcher(write=lambda *_a: None, missing=set, extra=extra)
        w.tabs = [{"slot": "1", "label": "01", "keys": [], "rank": 0, "class": ["ws"]}]
        w.outs = {"eDP-1": tabs.RIGHT_MOST + tabs.LEFT_FIXED + tabs.TRANSPORT + 40.0}
        w.space.bars = lambda room=False: None
        w.settle()
        tight.append(bool(w.tight))
    assert tight == [False, True]


class Drawn:
    """A bar that shows what `fit` leaves it, with its own idea of each reading's width."""
    PX = {"kbd": 69, "brt": 71, "llm": 91, "igpu": 78, "dgpu": 90, "temp": 74, "claude": 103, "rates": 49, "system": 153, "net": 57}
    TEXT = {"kbd": "KBD flow", "brt": "BRT 55%", "llm": "LLM qwen", "claude": "CLAUDE 42%"}

    def __init__(self, width: float, missing=(), own: int = 0, side: str = "left") -> None:
        self.w = tabs.Watcher(write=lambda _o, lines: self.lines.update(lines), missing=lambda: set(missing))
        self.lines: dict[str, str] = {}
        self.width, self.own, self.side = width, own, side
        self.w.tabs = [{"slot": str(i), "label": f"{i:02d}", "keys": [], "rank": 2 * (i > 1), "class": ["ws"]} for i in range(1, 6)]
        self.w.outs, self.w.space.bars = {"eDP-1": width}, self.bars

    def out(self) -> list[str]:
        return json.loads(self.lines.get("fit", '{"out": []}'))["out"]

    def bars(self, room=False):
        here = [k for k in self.PX if k not in self.out()]
        texts = [(0, self.PX[k], self.TEXT[k]) for k in here if k in self.TEXT]
        if "system" in here:
            figures = [k for k in ("temp", "igpu", "dgpu") if k in here]
            texts.append((0, sum(self.PX[k] for k in ("system", *figures)), "\u200b".join(["CPU 7%", "MEM 40%", *(f"{k.upper()} 9%" for k in figures)])))
        if "net" in here:
            texts.append((0, self.PX["net"] + (49 if "rates" in here else 0), "NET \u2193340K \u219112K" if "rates" in here else "NET on"))
        short = "names" in self.out()
        texts.append((0, 46, "\u25e2") if short else (0, 100, "\u25e2 SODIUM"))
        less = tabs.LOGO_SAVES if short else 0
        left, mine = [(0, 114 - less, "D" if short else "DIGITALIS"), (117 - less, 27, "01"), (146 - less, 27, "02")], [(520, self.own, tabs.OWN_MARK + "HOME 42 GiB")]
        if self.own and "own" not in self.out():
            (left if self.side == "left" else texts).extend(mine)
        return [(int(self.width), 445 + sum(w for _x, w, _t in texts), left, texts)]


def test_it_settles_at_every_width() -> None:
    """While nothing else changes, what has given way changes no more after a few looks."""
    want("title")
    local = tabs.RUN / "local.json"
    for missing in ((), ("claude", "llm", "kbd", "brt", "dgpu")):       # and what a machine is said not to have, but the bar shows
        for own, side in ((0, "left"), (140, "left"), (140, "right"), (320, "right")):
            local.write_text("{}\n" if own else "")
            before = 0
            for width in range(1920, 640, -7):
                bar = Drawn(width, missing, own, side)
                said = [(bar.w.settle(ask=True), bar.out())[1] for _ in range(14)]
                assert said[6:] == [said[6]] * 8, (width, missing, own, side, said[4:])
                assert ("own" in said[-1]) == (own > 0 and "own" in tabs.STEPS[:len(said[-1])]) or not own, (width, said[-1])
                assert len(said[-1]) >= before - 1, (width, said[-1], before)
                before = len(said[-1])
    local.unlink()


def test_a_bar_that_fills() -> None:
    """A Waybar that has just started lacks its readings. Their room isn't given away meanwhile, whichever Waybar it is."""
    want("")
    bar = Drawn(1366)
    whole, pid = bar.bars, 100
    for _ in range(6):
        bar.w.settle(ask=True)
    usual = bar.out()

    def some(room=False):
        bar.w.space.bar = (pid, "")
        return [(w, sum(t[1] for t in texts[-1:]), left, texts[-1:]) for w, _right, left, texts in whole()]

    def all_of_it(room=False):
        bar.w.space.bar = (pid, "")
        return whole()
    for pid in (101, 102):
        bar.w.space.bars = some
        for _ in range(4):
            bar.w.settle(ask=True)
            assert len(bar.out()) >= len(usual) and bar.w.soon(), (pid, bar.out(), usual)
        bar.w.space.bars = all_of_it
        for _ in range(6):
            bar.w.settle(ask=True)
        assert bar.out() == usual and not bar.w.soon(), (pid, bar.out(), usual)
    # Somebody took CPU off the bar: it isn't waited for long.
    pid, bar.w.space.bars = 103, some
    bar.w.settle(ask=True)
    bar.w.filling["eDP-1"] -= tabs.FILL + 1
    bar.w.settle(ask=True)
    assert not bar.w.soon()


def test_a_long_line_of_ones_own_is_forgotten() -> None:
    """A reading that was too long once comes back with the next short line."""
    want("")
    local, bar = tabs.RUN / "local.json", Drawn(1920, own=1600)
    for text, own, there in (("v" * 200, 1600, False), ("3h", 64, True), ("", 0, False)):
        local.write_text(json.dumps({"alt": "SYNC", "text": text}) + "\n")
        bar.own = own
        for _ in range(6):
            bar.w.settle(ask=True)
        assert ("own" in bar.out()) != there or not text, (text[:9], bar.out())
    assert bar.out() == [], bar.out()
    local.unlink()


def test_it_does_not_come_and_go() -> None:
    want("")
    w = watcher(1700)
    w.steps["eDP-1"] = 1
    edge = next(px for px in range(400, 0, -1) if tabs.Watcher.plan(watcher(1700), "eDP-1", 1700, px)[0] == 0)
    assert w.plan("eDP-1", 1700, edge)[0] == 1                  # it would just fit: not yet
    assert w.plan("eDP-1", 1700, edge - tabs.SLACK)[0] == 0


def test_a_machine_without_them() -> None:
    """A machine without a keyboard light or a backlight.

    A missing readout makes no room, so the next one gives way at once.
    """
    want("title")
    full = tabs.Watcher(missing=set)
    bare = tabs.Watcher(missing=lambda: {"kbd", "brt", "dgpu"})      # neither bar has been asked yet
    assert bare.plan("eDP-1", 1600, 150)[0] <= full.plan("eDP-1", 1600, 150)[0]
    assert full.plan("eDP-1", 1280, 150)[0] > 3


def test_a_new_reading_is_known_everywhere() -> None:
    """What Waybar runs now and then: it gives way, comes back, opens its panel and looks like the others."""
    code = {f.name: ast.unparse(f) for f in ast.parse((REPO / "lib/digitalis/bar_modules.py").read_text()).body if isinstance(f, ast.FunctionDef)}
    config = (REPO / "templates/waybar-config.jsonc").read_text()
    blocks = dict(re.findall(r'^  "custom/([\w-]+)": \{\n(.*?)^  \}', config, re.M | re.S))
    rules = [[one.strip() for one in rule.split(",")] for rule in
             re.findall(r"([^{}]+)\{", re.sub(r"/\*.*?\*/", "", (REPO / "templates/waybar-style.css").read_text(), flags=re.S))]
    steps = {step.key: step for step in tabs.READINGS}
    absent = next(ast.unparse(f) for f in ast.parse((REPO / "lib/digitalis/bar.py").read_text()).body if getattr(f, "name", "") == "absent_readouts")
    seen = 0
    for name, block in blocks.items():
        ran = re.search(r'"exec": "~/.local/bin/digitalis waybar (\w+)"', block)
        if not ran or '"interval"' not in block or ran[1] in ("mode", "perf"):      # a stream, or one that always stays
            continue
        seen += 1
        reads = code[f"wb_{ran[1]}"]
        keys = re.findall(r"'(\w+)' in bar_fit\(\)\[1\]", reads)
        assert len(keys) == 1, f"wb_{ran[1]} has to be empty while its key is in bar_fit()[1]"
        step = steps.get(keys[0])
        assert step and step.px, f"READINGS in widgets/common/tabs.py has no {keys[0]!r} with a width"
        assert f'"signal": {step.signal},' in block, f"custom/{name} and READINGS have different signals: {step.signal} is in READINGS"
        assert f"wb_label({step.word!r}" in reads, f"wb_{ran[1]} doesn't begin with {step.word!r}, the word in READINGS"
        if reads.count("'text': ''") > 1 or f" or '{keys[0]}' in bar_fit" in reads:          # it can be empty for another reason too
            assert f"'{keys[0]}': " in absent, f"absent_readouts() in lib/digitalis/bar.py has no {keys[0]!r}, which can be empty with room to spare"
        assert step.word in HOVER_WORDS, f"no panel in widgets/common/panels.py opens from {step.word}"
        for rule in rules:
            for state in ("", ":hover"):
                assert f"#custom-net{state}" not in rule or f"#custom-{name}{state}" in rule, f"waybar-style.css: #custom-{name}{state} is missing beside #custom-net{state}"
    assert seen >= 2, seen


def test_a_system_figure_is_known_everywhere() -> None:
    """A figure of the system module (SYSTEM) has all that it needs, or this says what is missing."""
    sys.path[:0] = [str(REPO / "lib"), str(REPO / "tests/session")]
    from digitalis import bar_modules
    import _reads
    parts = {s.key: s for s in tabs.READINGS if s.of == "system"}
    read = bar_modules.SystemFigures().read()
    for key, label, least in bar_modules.SYSTEM:
        assert key in _reads.READS, f"READS in tests/session/_reads.py has no {key!r}: the pictures and tests of the bar need a made-up figure"
        if key not in ("cpu", "mem"):                                   # those two stay together, as "system"
            assert key in parts, f'READINGS in widgets/common/tabs.py has no {key!r}, so it never gives way: Step("{key}", "{label} {least}", …, of="system")'
            assert parts[key].word == label, f"READINGS calls {key!r} {parts[key].word}, and SYSTEM in lib/digitalis/bar_modules.py {label}"
    assert not (more := set(read) - {key for key, *_ in bar_modules.SYSTEM}), f"SystemFigures.read() gives {more}, which SYSTEM hasn't"
    assert not (more := set(parts) - {key for key, *_ in bar_modules.SYSTEM}), f"SYSTEM in lib/digitalis/bar_modules.py has no {more}, which READINGS has"


def test_the_short_name_of_a_layout() -> None:
    assert [tabs.layout_code(*a) for a in (("us", 0), ("", 0), ("us,de", 1), ("us, ru", 1), ("us,us,de", 1), ("us,us,de", 2), ("us,de", 5))] == ["", "", "DE", "RU", "US 2", "DE", ""]


def test_the_widths_are_measured() -> None:
    sys.path.insert(0, str(REPO / "lib"))
    from digitalis.bar_text import reading_width
    from digitalis.palette import load_palette
    for font in (load_palette()["fonts"]["ui"], load_palette()["fonts"]["display"]):
        if font not in subprocess.run(["fc-match", "-f", "%{family}", font], capture_output=True, text=True).stdout:
            print(f"  skipped: the widths, without the font {font}")
            return
    for step in tabs.READINGS:
        if step.text and step.of != "net":                              # the rates are what NET has besides "on"
            if not step.word.isascii() and "Nerd Font" not in subprocess.run(["fc-list", ":charset=f0379", "family"], capture_output=True, text=True).stdout:
                continue                                                # an icon, whose font isn't there
            px = round(reading_width(step.text))
            assert abs(step.px - px) <= 3, f"READINGS in widgets/common/tabs.py: {step.key} has {step.px} px, and {step.text!r} takes {px}"


def test_two_bars_have_their_own() -> None:
    want("")
    said = {}
    w = tabs.Watcher(write=lambda out, lines: said.setdefault(out, {}).update(lines), missing=set)
    w.tabs = [{"slot": str(i), "label": f"{i:02d}", "keys": ["web"] * 4, "rank": 2, "class": ["ws"]} for i in range(1, 8)]
    w.outs = {"eDP-1": 2560.0, "HDMI-A-9": 1366.0}
    w.space.bars = lambda room=False: [(2560, FULL, LEFT, RIGHT), (1700, FULL, LEFT, RIGHT)]     # too wide for its screen
    w.settle(ask=True)
    fits = {o: json.loads(v["fit"])["out"] for o, v in said.items()}
    assert fits["eDP-1"] == [] and fits["HDMI-A-9"][:3] == ["kbd", "brt", "llm"], fits
    w.brightness(55)
    assert "55%" in said["eDP-1"]["brt"] and json.loads(said["HDMI-A-9"]["brt"])["text"] == ""


def test_followed_from_before_it_is_there() -> None:
    """A module started before anything wrote its file hears of the first line at once."""
    p = subprocess.Popen([str(REPO / "widgets/bar/follow.sh"), "transport"], stdout=subprocess.PIPE, text=True,
                         env={**os.environ, "WAYBAR_OUTPUT_NAME": "eDP-1"})
    try:
        f = tabs.DIR / "eDP-1" / "transport"
        end = time.monotonic() + 3
        while not (f.exists() and b"tail" in open(f"/proc/{p.pid}/cmdline", "rb").read().split(b"\0")[0]) and time.monotonic() < end:
            time.sleep(0.01)
        time.sleep(0.1)                                         # it has opened the file
        t0 = time.monotonic()
        tabs.Watcher.write_file("eDP-1", {"transport": '{"text": "Playing"}'})
        assert p.stdout.readline().strip() == '{"text": "Playing"}'
        assert time.monotonic() - t0 < 1.0
    finally:
        p.kill()
        p.wait()


def test_no_sound_server() -> None:
    """Without PipeWire's socket, pw-dump isn't started every 5 s to say so. With it, it is."""
    real, started = tabs.lines_of, []

    def lines_of(*cmd):
        started.append(cmd)
        raise FileNotFoundError
    socket = Path(os.environ["XDG_RUNTIME_DIR"]) / "pipewire-0"
    try:
        tabs.lines_of = lines_of
        tabs.follow_mic(lambda _said: None)
        assert not started
        socket.touch()
        try:
            tabs.follow_mic(lambda _said: None)
        except FileNotFoundError:
            pass
        assert started
    finally:
        tabs.lines_of = real
        socket.unlink(missing_ok=True)


def test_the_microphones_mark_comes_back() -> None:
    """A full disk, or an answer that makes no sense, must not end the thread behind MIC."""
    came = []

    def follow(_said) -> None:
        came.append(1)
        if len(came) == 1:
            raise OSError(28, "No space left on device")
        if len(came) == 2:
            raise KeyError("id")
        tools.clear()
    tools, which = {"pw-dump"}, tabs.shutil.which
    tabs.shutil.which = lambda name: name if name in tools else None
    try:
        tabs.keep_on("pw-dump", follow, None, pause=0)
        assert len(came) == 3
        tabs.keep_on("pw-dump", follow, None, pause=0)
        assert len(came) == 3, "it isn't installed"
    finally:
        tabs.shutil.which = which


if __name__ == "__main__":
    run(globals())
