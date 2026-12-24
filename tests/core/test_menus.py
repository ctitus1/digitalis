"""The control menu, the power question and the window menu as data (lib/digitalis/menus.py).

What each row says at the moment, and what a typed word finds.
"""
from __future__ import annotations

import contextlib
import time

from _sandbox import digitalis, run, sandbox

root = sandbox()
dg = digitalis()
dg.load_palette = lambda: {"mode": {m: {"label": n, "glyph": "◢", "primary_text": "#fff"} for m, n in zip(
    (*dg.BUILTIN_MODES, "custom", "night"), ("SODIUM", "RADIUM", "ARGON", "NEON", "LITHIUM", "IRIDIUM", "CUSTOM", "NIGHT"), strict=True)}}


@contextlib.contextmanager
def patched(**names):
    real = {k: getattr(dg, k) for k in names}
    for k, v in names.items():
        setattr(dg, k, v)
    try:
        yield
    finally:
        for k, v in real.items():
            setattr(dg, k, v)


def control(up: tuple = ("wall", "zones", "kbd"), board: bool = True, **state) -> list[dict]:
    with patched(running_pid=lambda n: n in up, kbd_present=lambda: board, load_state=lambda *_a: {**dg.DEFAULT_STATE, **state}):
        return dg.menu_control()["rows"]


def found(rows: list[dict], text: str) -> list[str]:
    """What the card shows for it (widgets/menu/card.py, refilter)."""
    hits = [r for r in rows if all(w in f"{r['text']} {r.get('under', '')}".lower() for w in text.split())]
    leads = {r["label"] for r in hits if not r.get("under")}
    return [r["label"] for r in hits if r.get("under") not in leads]


def test_nine_rows_and_what_is_on() -> None:
    now = lambda rows: {r["label"]: r.get("hint", "") for r in rows if not r.get("under")}
    assert now(control(kbd_on=True, kbd="music+keys")) == {
        "Mode": "◢ SODIUM", "Wallpaper": "Rain · Spectrum", "Screen effect": "Off", "Keyboard lighting": "Music, keys", "Window gaps": "On",
        "Drag zones": "On", "Performance mode": "Off", "System console": "", "Cheat sheet": ""}
    rows = control(up=(), board=False, fx="phosphor", perf=True, gaps=False)
    assert now(rows) == {"Mode": "◢ SODIUM", "Wallpaper": "Off", "Screen effect": "Bloom, waiting", "Window gaps": "Off",
                         "Drag zones": "Off", "Performance mode": "On", "System console": "", "Cheat sheet": ""}
    assert "performance mode ends" in next(r for r in rows if r["label"] == "Screen effect")["about"]
    for kbd, want in (({"kbd_on": False}, "Off"), ({"up": (), "kbd_on": True}, "Not running"), ({"kbd_on": True, "kbd": "off"}, "Off"), ({"kbd_on": True, "kbd": "heat"}, "CPU load"),
                      ({"kbd_on": True, "kbd": "flow+music+keys+wave"}, "4 layers")):
        assert now(control(**kbd))["Keyboard lighting"] == want, kbd


def test_every_line_is_a_sentence_that_fits() -> None:
    for r in [*control(kbd_on=True, kbd="flow"), *dg.menu_power()["rows"]]:
        about = r.get("about", "")
        assert not about or (about.endswith(".") and len(about) <= 56), about


def test_a_word_finds_its_row() -> None:
    rows = control(kbd_on=True, kbd="music")
    for text, want in (("argon", ["ARGON"]), ("purple", ["ARGON"]), ("mode argon", ["ARGON"]), ("gaps", ["Window gaps"]), ("turn gaps off", ["Window gaps"]),
                       ("equaliser", ["Rain · Equaliser"]), ("bloom", ["Bloom"]), ("colour", ["Mode"]), ("hue", ["Custom colour…"]),
                       ("wallpaper", ["Wallpaper"]), ("wallpaper off", ["Wallpaper off"]), ("manager", ["All wallpapers…"]), ("playlists", ["All wallpapers…"]),
                       ("open the wallpaper manager", ["All wallpapers…"]), ("music", ["Music"]), ("lighting off", ["Lighting off"]),
                       ("start-up", ["Replay the start-up check"]), ("reapply", ["Repaint everything"]), ("sodium", ["SODIUM"])):
        assert found(rows, text) == want, (text, found(rows, text))
    assert found(rows, "rain")[1:3] == ["Rain · Spectrum", "Rain · Equaliser"]          # the card chooses the first of these


def test_one_level_down() -> None:
    with patched(running_pid=lambda _n: True, load_state=lambda *_a: {**dg.DEFAULT_STATE, "wall": "lidar", "fx": "glitch", "mode": "blue"}):
        for name, tag, on in (("menu-mode", "MODE", "NEON"), ("menu-wall", "WALLPAPER", "LiDAR · City"), ("menu-fx", "SCREEN EFFECT", "Glitch")):
            spec = dg.MENUS[name]()
            row = spec["rows"][spec["select"]]
            assert (spec["tag"], row["label"], row["current"], spec["back"]) == (tag, on, True, ["menu", "menu"]), spec
        assert [r["label"] for r in dg.menu_kbd()["rows"]] == ["Flow", "Solid", "Music", "Keys", "All lighting…"]
    for kbd, on, opens, ticked in (("music", True, "Music", ["Music"]), ("music", False, "Music", []), ("off", True, "Flow", []),
                                   ("music+keys", True, "All lighting…", ["Music", "Keys"]), ("wave", False, "All lighting…", [])):
        with patched(running_pid=lambda _n: True, load_state=lambda *_a, k=kbd, o=on: {**dg.DEFAULT_STATE, "kbd": k, "kbd_on": o}):
            spec = dg.menu_kbd()                    # several: Enter opens the panel, and none of them is lost
            assert (spec["rows"][spec["select"]]["label"], [r["label"] for r in spec["rows"] if r.get("current")]) == (opens, ticked), (kbd, on)
    with patched(running_pid=lambda _n: False, load_state=lambda *_a: {**dg.DEFAULT_STATE, "wall": "lidar"}):
        spec = dg.menu_wall()                       # off: on the one there was, which Enter brings back
        assert spec["rows"][spec["select"]]["label"] == "LiDAR · City" and not any(r.get("current") for r in spec["rows"])


def test_the_power_menu() -> None:
    rows = dg.menu_power()["rows"]
    assert found(rows, "reboot") == ["Restart"] and found(rows, "bios") == ["Restart to UEFI setup"] and found(rows, "suspend") == ["Sleep"]
    assert found(rows, "turn off") == ["Shut down"] and found(rows, "sign out") == ["Log out"]
    laptop = lambda n=1: lambda: type("hw", (), {"batteries": staticmethod(lambda: [1] * n)})
    for idle, how, want in (({}, laptop(), "On battery: lock after 5 min, sleep after 30 min."), ({"ac": "same"}, laptop(), "Lock after 5 min, sleep after 30 min."),
                            ({}, laptop(0), "Lock after 5 min, sleep after 30 min."), ({"sleep": "2h", "lock": "never"}, laptop(), "On battery: never lock, sleep after 2 h."),
                            ({"sleep": "never", "lock": "never"}, laptop(0), "Never lock or sleep.")):
        with patched(idle_settings=lambda i=idle: {**dg.IDLE_DEFAULT, **i}, hw=how):
            assert dg.idle_words() == want, (idle, dg.idle_words())


def test_the_question_names_what_is_open() -> None:
    windows = [("org.example.Writer", 2), ("org.example.Browser", 0), ("org.example.Writer", 5), ("digitalis.btop", 1), ("digitalis-thaw", 3)]
    clients = [{"class": c, "focusHistoryID": n, "mapped": True, "address": "0x1"} for c, n in windows]
    slow = []

    def ask(what, answer=clients, timeout=9):
        slow.append(timeout)
        return answer
    lead = lambda got: (setattr(dg.ipc, "get", lambda what, timeout=9: ask(what, got, timeout)), dg.menu_power_ask(3))[1]
    real = dg.ipc.get
    try:
        spec = lead(clients)
        assert spec["lead"] == "Restart with Browser and Writer open?\nThey'll be asked to close. Save first: not every app reminds you.", spec
        assert [r["label"] for r in spec["rows"]] == ["Cancel", "Restart"] and spec["rows"][0]["do"] == [] and spec["back"] == ["menu", "power"]
        assert spec["rows"][1]["do"] == [["digitalis", "session", "end", "reboot"]]
        more = lambda *names: [{"class": n, "focusHistoryID": i} for i, n in enumerate(names)]
        for got, want in (([], "Restart now?"), (clients[3:], "Restart now?"), (None, "Restart?\nOpen apps will be asked to close. Save first: not every app reminds you."),
                          (more("a.One"), "Restart with One open?\nIt'll be asked to close. Save first: not every app reminds you."),
                          (more("a.One", "a.Two", "a.Three"), "Restart with One, Two and Three open?"), (more(*(f"a.N{i}" for i in range(7))), "Restart with 7 apps open?"),
                          (more("digitalis.dropdown", "a.One"), "Restart with the drop-down terminal and One open?")):
            assert lead(got)["lead"].startswith(want) and ("\n" in want or "\n" in lead(got)["lead"] or want.endswith("now?")), (want, lead(got)["lead"])
        assert set(slow) == {0.3}, slow                                # the menu waits no longer for it
    finally:
        dg.ipc.get = real


def test_window_options() -> None:
    w = {"address": "0x7", "class": "a.One", "title": "t", "workspace": {"id": 2, "name": "2"}, "floating": False, "fullscreen": 0}
    with patched(hypr_json=lambda what: {"activewindow": w, "clients": [w], "workspaces": []}[what]):
        rows = dg.menu_win()["rows"]
        for text, want in (("enter fullscreen", ["Fullscreen"]), ("force", ["Force quit"]), ("tiled windows", ["Even out the tiles"]), ("close window", ["Close"])):
            assert found(rows, text) == want, (text, found(rows, text))
        assert dg.menu_win_move("0x7")["back"] == ["menu", "win", "0x7"] and dg.menu_win("0x7")["rows"] == rows
    said = []
    with patched(hypr_json=lambda _what: None, notify=lambda *a, **k: said.append((a[0], k["subject"]))):
        assert dg.menu_win() is None and dg.menu_win("0x9") is None and said == [("No window to act on", "Windows")] * 2


def test_no_sooner_than_a_key() -> None:
    """The control menu is built in a frame or two."""
    with patched(load_state=lambda *_a: dict(dg.DEFAULT_STATE)):
        dg.menu_control()
        best = min((lambda t: (dg.menu_control(), time.perf_counter() - t)[1])(time.perf_counter()) for _ in range(5))
    assert best < 0.05, best


run(dict(globals()))
