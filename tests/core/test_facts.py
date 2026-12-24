"""Each shared fact has one place, and what is made from it, or written beside it, agrees."""
from __future__ import annotations

import ast
import re

from _sandbox import REPO, digitalis, run, sandbox

sandbox()
dg = digitalis()

from common import labels, panels, settings  # noqa: E402

# A constant that several programs use -> the one file that has it.
HOME = {
    **dict.fromkeys(("MODES", "BUILTIN_MODES", "MODE_NAMES", "MODE_ALIASES", "MODE_ABOUT", "SCREEN_EFFECTS", "FX", "FX_ORDER", "FX_NAMES",
                     "FX_ABOUT", "FX_ANIMATED"), "widgets/common/labels.py"),
    **dict.fromkeys(("SETTINGS", "DEFAULT_STATE", "IDLE_LOCK", "IDLE_SLEEP", "IDLE_STEPS", "IDLE_DEFAULT"), "widgets/common/settings.py"),
    **dict.fromkeys(("BAR_PANELS", "PANEL_NAMES", "HOVER_WORDS"), "widgets/common/panels.py"),
    "WIDGET_ONLY": "widgets/common/env.py",
    "PANEL_CONNECTORS": "widgets/common/hw.py",
    **dict.fromkeys(("BAR_ORDER", "TITLE", "WIDTH"), "widgets/quick/panels/registry.py"),
}
OTHERS = {"MODES": ("widgets/menu/menu.py", "widgets/hud/hud.py"), "SETTINGS": ("widgets/snap/record.py",),
          "TITLE": ("widgets/thaw/thaw.py",), "WIDTH": ("lib/digitalis/commands.py", "widgets/hud/hud.py", "widgets/kbd/kbd.py")}    # the same name for something of their own


def test_each_is_defined_once() -> None:
    found: dict[str, list[str]] = {name: [] for name in HOME}
    for folder in ("lib", "widgets", "boot", "palette", "tools"):
        for f in sorted((REPO / folder).rglob("*.py")):
            for node in ast.parse(f.read_text()).body:
                targets = node.targets if isinstance(node, ast.Assign) else [node.target] if isinstance(node, ast.AnnAssign) else []
                for name in {t.id for t in targets if isinstance(t, ast.Name)} & HOME.keys():
                    found[name].append(str(f.relative_to(REPO)))
    for name, home in HOME.items():
        assert [f for f in found[name] if f not in OTHERS.get(name, ())] == [home], (name, found[name])


def test_modes() -> None:
    ids, names = [m.id for m in labels.MODES], [m.name for m in labels.MODES]
    aliases = [a for m in labels.MODES for a in m.aliases]
    assert len({*ids, *names, *aliases}) == len(ids) + len(names) + len(aliases)
    assert all(m.name.lower() in m.aliases for m in labels.MODES), "a mode is also called by the name it shows"
    palette = dg.load_palette()["mode"]
    assert {m: palette[m]["label"] for m in ids} == labels.MODE_NAMES
    assert ids[-1] == dg.DRIFT_MODE
    # Written by hand: in a shell script that runs as root, and in columns in the help.
    case = re.search(r'^case "\$m" in (orange\).*?) ;; current', (REPO / "install/boot.sh").read_text(), re.M | re.S)
    assert dict(re.findall(r"(\w+)\) m=(\w+)", case[1])) == labels.MODE_NAMES
    text = next(u.detail for u in dg.USES if u.command == "theme")
    assert dict(map(reversed, re.findall(r"([A-Z]+) ([a-z]+)\b", text.split("custom")[0]))) == labels.MODE_NAMES


def test_screen_effects() -> None:
    shaders = {f.stem for f in (REPO / "templates/shaders").glob("*.frag")}
    assert shaders == set(labels.FX_ORDER) - {"off"} and labels.FX_ORDER[0] == "off"
    form = next(u for u in dg.USES if u.command == "fx")
    assert form.args == f"[{'|'.join(labels.FX_ORDER)}|cycle]"
    for e in labels.SCREEN_EFFECTS[1:]:
        assert f"{e.id} ({e.name})" in form.summary or e.name.lower() == e.id in form.summary, e


# A state.json's text -> what every reader makes of it.
ODD = {
    "": {}, "{": {}, "\x00": {}, "null": {}, "[1]": {}, '"mode"': {},
    '{"mode": "nvidia"}': {"mode": "green"}, '{"mode": ["green"]}': {}, '{"mode": 3}': {},
    '{"wall": "Spectrum"}': {"wall": "rain"}, '{"wall": "volcano"}': {}, '{"wall": 7}': {},
    '{"wall": "lidar"}': {"wall": "lidar", "wall_scene": "lidar"}, '{"wall_scene": "feed"}': {},
    '{"perf": 1, "gaps": 0, "zones": "off", "wall_on": null}': {},
    '{"kbd_brightness": 400, "kbd_speed": -5}': {"kbd_brightness": 100, "kbd_speed": 0},
    '{"kbd_brightness": "40", "kbd_speed": true}': {}, '{"kbd_speed": 40.5}': {},
    '{"idle": {"lock": "10m", "sleep": "4h", "ac": null, "x": 1}}': {"idle": {"lock": "10m"}},
    '{"idle": 5, "wall_feed": 3, "wall_layers": "rings"}': {}, '{"wall_layers": {"layers": ["rings"]}}': {"wall_layers": {"layers": ["rings"]}},
    '{"newer": [1]}': {"newer": [1]},
}


def test_odd_settings() -> None:
    f = dg.STATE_FILE
    f.parent.mkdir(parents=True, exist_ok=True)
    for text, given in ODD.items():
        f.write_text(text)
        want = {**settings.DEFAULT_STATE, **given}
        assert settings.read(f) == want, (text, settings.read(f))
        assert dg.load_state() == want, (text, dg.load_state())
    assert settings.read(f, mode="blue")["mode"] == "blue" and settings.clean({"mode": "pink"}, mode="blue")["mode"] == "pink"
    # A saved mode's name: a widget looks it up in the palette, and the command in themes.json.
    f.write_text('{"mode": "mine"}')
    assert settings.read(f)["mode"] == "mine" and dg.load_state()["mode"] == "orange"
    dg.save_themes({**dg.load_themes(), "saved": {"mine": {"hue": 5}}})
    assert dg.load_state()["mode"] == "mine"


def test_a_damaged_file_is_an_empty_one() -> None:
    f = dg.CURRENT / "palette.json"
    f.parent.mkdir(parents=True, exist_ok=True)
    for text in ("", "null", "[]", "7", '{"modes": '):
        f.write_text(text)
        assert settings.json_object(f) == {}, text
    f.write_text('{"mode": "blue"}')
    assert settings.json_object(f) == {"mode": "blue"}
    f.unlink()
    assert settings.json_object(f) == {}


def test_panels() -> None:
    """Each has a class and a name in the help, and no two open from one word."""
    classes = {m[1] for f in (REPO / "widgets/quick/panels").glob("*.py") for m in re.finditer(r'^    name = "(\w+)"', f.read_text(), re.M)}
    assert classes == set(panels.PANEL_NAMES) == set(dg.QUICK_PANELS) - {"local"}
    words = [w for p in panels.BAR_PANELS for w, _name in p.readouts if w]
    assert len(words) == len(set(words)) and all(p.readouts for p in panels.BAR_PANELS)
    form = next(u for u in dg.USES if (u.command, u.args) == ("quick", "[PANEL]"))
    assert not [p for p in panels.PANEL_NAMES if not re.search(rf"\b{p}\b", form.detail)]


def test_settings_table() -> None:
    """Every setting is of a type that clean() knows, and its command sets something."""
    for s in settings.SETTINGS:
        assert type(s.default) in (str, bool, int, dict, list), s
        assert settings.checked(s, s.default) == s.default and s.about[0].isupper() and s.about[-1] != ".", s
        assert not s.set_by or any(u.changes == "state" and f"{u.command} {u.args}".startswith(s.set_by) for u in dg.USES), s
    for step, words in settings.IDLE_STEPS.items():
        assert any(u.command == "idle" and u.args == f"{step} {'|'.join(words)}" for u in dg.USES), step


def test_every_key_written_is_a_setting() -> None:
    """A key that isn't in the table goes to the file unchecked, and no page has it."""
    wrote = r'\bst?\["(\w+)"\] = |\bst?\.update\((\w+)='
    for f in ("wall", "wall_core", "kbd", "gpu", "idle", "display", "effects", "theme", "live", "session", "residents", "switch"):
        for m in re.finditer(wrote, (REPO / f"lib/digitalis/{f}.py").read_text()):
            assert (m[1] or m[2]) in settings.BY_KEY, (f, m[0])


run(dict(globals()))
