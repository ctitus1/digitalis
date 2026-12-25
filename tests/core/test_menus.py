"""The control menu, the power question and the window menu as data (lib/digitalis/menus.py).

What each row says at the moment, and what a typed word finds.
"""
from __future__ import annotations

import contextlib
import io
import json
import sys
import time

from _sandbox import digitalis, run, sandbox

root = sandbox()
dg = digitalis()
from common import labels  # noqa: E402
dg.load_palette = lambda: {"mode": {m: {"label": n, "glyph": "◢", "primary_text": "#fff"} for m, n in zip(
    (*dg.BUILTIN_MODES, "custom", "night"), (*labels.MODE_NAMES.values(), "CUSTOM", "NIGHT"), strict=True)}}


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


def own(text: str) -> tuple[list[dict], list[tuple[int, str, str]]]:
    dg.LOCAL_MENU.parent.mkdir(parents=True, exist_ok=True)
    dg.LOCAL_MENU.write_text(text)
    return dg.own_rows()


def test_rows_of_ones_own() -> None:
    end = ["digitalis", "session", "end", "reboot", "--", "pkexec", "efibootmgr", "--bootnext", "0001"]
    rows, wrong = own(json.dumps([
        {"label": "Restart into Windows", "menu": "power", "words": "dual boot", "do": [end]}, {"label": "Backup", "menu": "power", "ask": "Back up now?", "do": [["spawn", "backup"]]},
        {"label": "Notes", "do": [["spawn", "notes"]]}]))
    assert not wrong and [r["in"] for r in rows] == ["power", "power", "menu"], (rows, wrong)
    with contextlib.redirect_stderr(io.StringIO()), patched(open_apps=lambda: ["Files"]):
        power = dg.MENUS["power"]()["rows"]
        assert [r["label"] for r in power][-4:] == ["Shut down", "Restart into Windows", "Backup", "Lock and sleep times…"] and found(power, "dual") == ["Restart into Windows"]
        # one that ends the session asks by itself, and names what is open
        assert next(r for r in power if r["label"] == "Restart into Windows")["do"] == [["menu", "power-ask", "Restart into Windows"]]
        ask = dg.MENUS["power-ask"]("Restart into Windows")
        assert ask["lead"].startswith("Restart into Windows with Files open?\n") and ask["rows"][1]["do"] == [end] and ask["rows"][0]["do"] == [], ask
        assert dg.MENUS["power-ask"]("Backup")["lead"] == "Back up now?" and dg.MENUS["power-ask"]("gone") is None
        assert "Notes" in found(control(), "notes") and not found(control(), "backup")
    dg.LOCAL_MENU.unlink()


def test_a_mistake_in_a_row_of_ones_own() -> None:
    """It takes out one row, the menu says where it is, and the built-in rows are all there."""
    good = '{"label": "Good", "do": [["spawn", "x"]]}'
    for text, line, word, kept in (
            (f"[{good},\n {good}\n {good}]", 3, "comma missing", 2), (f"[{good},\n]", 2, "comma after", 1), (f'[{good},\n{{"label": "A" "do": 1}}]', 2, "isn't JSON", 1),
            (f'[\n{{"do": [["spawn", "x"]]}},\n{good}]', 2, "no label", 1), (f'[{{"label": "A", "do": ["spawn", "x"]}},{good}]', 1, "list of steps", 1),
            (f'[{{"label": "A", "do": [["digitalis", "nonsense"]]}},{good}]', 1, "no command called digitalis nonsense", 1),
            (f'[{{"label": "A", "menu": ["power"], "do": [["spawn", "x"]]}},{good}]', 1, '"digitalis" or "power"', 1),
            ('[{"label": "A", "asks": true, "do": [["spawn", "x"]]}]', 1, "Did you mean ask?", 1), ('[{"label": "A", "hint": 3, "do": [["spawn", "x"]]}]', 1, "hint can't be 3", 1),
            ('[{"label": "A", "do": [["spawn", "systemctl", "reboot"]]}]', 1, "Use digitalis session end reboot", 1), ('{"label": "A"}', 1, "begins with [", 0), ("", 1, "begins with [", 0),
            ("[3]", 1, "in braces", 0)):
        rows, wrong = own(text)
        assert len(rows) == kept and len(wrong) == 1 and wrong[0][0] == line and word in wrong[0][1], (text, rows, wrong)
        with contextlib.redirect_stderr(io.StringIO()):
            assert any(f"mistake in line {line}" in r["label"] and word in r["about"] for r in control()), text
            assert {"Lock", "Shut down"} <= {r["label"] for r in dg.menu_power()["rows"]}
    dg.LOCAL_MENU.unlink()
    assert dg.own_rows() == ([], []) and own("[]") == ([], [])
    dg.LOCAL_MENU.unlink()


def test_the_keys_on_a_row_are_the_ones_bound_now() -> None:
    binds = dg.binds
    dgsh = "/home/x/.config/hypr/scripts/dg.sh "
    bind = lambda mask, key, description, arg, dispatcher="exec": {"modmask": mask, "key": key, "description": description, "dispatcher": dispatcher, "arg": arg, "submap": ""}
    live = binds.Live([bind(64, "N", "", dgsh + "theme toggle"), bind(8, "F4", "close the window and its tray icon", dgsh + "close"), bind(64, "D", "system console", dgsh + "hud"),
                       bind(65, "D", "console too", dgsh + "hud"), bind(72, "1", "take the window to a workspace", "1", "movetoworkspace"), bind(64, "Y", "lock", "swaylock")])
    for caps, now in ((("Super", "T"), "Super+N"), (("Super", "Q"), "Alt+F4"), (("Super", "D"), "Super+D"), (("Super", "W"), ""), (("Super", "Alt", "1"), "Super+Alt+1"),
                      (("Super", "Alt", "2"), ""), (("Super", "L"), "Super+Y")):
        assert live.text(*caps) == now, (caps, live.text(*caps))
    assert binds.Live(None).text("Super", "T") == "Super+T"          # no answer: what binds.conf says
    real, binds.now = binds.now, lambda: live
    try:
        rows = {r["label"]: r["caps"] for r in dg.MENUS["power"]()["rows"] if "caps" in r}
        assert rows["Lock"] == ["Super", "Y"], rows
        boot = sys.modules.get("digitalis.bootseq") or __import__("digitalis.bootseq").bootseq
        assert boot.first_keys() == "Super+N changes the colour", boot.first_keys()
    finally:
        binds.now = real
    assert boot.first_keys() == "Super opens things · Super+F1 lists every key · Super+T changes the colour"


def test_every_key_on_a_row_is_built_in() -> None:
    w = {"address": "0x7", "class": "a.One", "title": "t", "workspace": {"id": 2, "name": "2"}, "floating": False, "fullscreen": 0}
    with patched(hypr_json=lambda what: {"activewindow": w, "clients": [w], "workspaces": []}[what], running_pid=lambda _n: True):
        rows = [*control(), *dg.menu_power()["rows"], *dg.menu_win()["rows"], *dg.menu_win_move("0x7")["rows"], *dg.menu_wall()["rows"]]
        w["floating"] = True
        for r in [*rows, *dg.menu_win()["rows"]]:
            assert not r.get("caps") or tuple(r["caps"]) in dg.binds.built_in(), r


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


def test_the_home_folder_in_a_step() -> None:
    row, said = sys.modules["digitalis.menus"].own_row({"label": "A", "do": [["spawn", "~/x", "a~/b", "~"], ["digitalis", "session", "end", "reboot", "--", "~/y"]], "ask": False})
    assert not said and row["do"] == [["spawn", f"{dg.HOME}/x", "a~/b", "~"], ["digitalis", "session", "end", "reboot", "--", f"{dg.HOME}/y"]], (said, row)


run(dict(globals()))
