#!/usr/bin/env python3
"""A saved mode is in every place where a mode is chosen, and lit there when it's on."""
import json
import os
import subprocess
import sys
import tomllib

from _rig import REPO, WIDGETS, App, panels, run, world

root = world(bus=True)
conf = root / "conf/digitalis"
SAVED = {"lagoon": {"hue": 200, "ground": 250, "strength": 60}, "moss": {"hue": 130}}


def put(mode: str, saved: dict) -> None:
    """Write what `digitalis theme` writes, for a mode that's on."""
    sys.path.insert(0, str(REPO / "palette"))
    import build
    (conf / "current").mkdir(parents=True, exist_ok=True)
    (conf / "state.json").write_text(json.dumps({"mode": mode}))
    (conf / "themes.json").write_text(json.dumps({"hue": 20, "saved": saved}))
    modes = {**tomllib.loads((REPO / "palette/digitalis.toml").read_text())["mode"], **{n: build.custom_mode(n, **c) for n, c in {"custom": {"hue": 20}, **saved}.items()}}
    (conf / "current/palette.json").write_text(json.dumps({"mode": mode, "modes": modes, "fonts": build.SPEC["fonts"]}))


put("lagoon", SAVED)
display, ui = panels("display"), panels("ui")
sys.path.insert(0, str(WIDGETS / "hud"))
sys.argv.append("--window")
import hud  # noqa: E402

BUILT_IN = list(hud.labels.BUILTIN_MODES)


def lit(buttons: dict) -> list[str]:
    return [name for name, b in buttons.items() if "on" in b.get_css_classes()]


def test_the_console() -> None:
    hud.Poller._loop = lambda _s: None
    ran = []
    hud.run = lambda *cmd: ran.append(cmd)
    h = hud.Hud()
    h.register()
    h.activate()
    h.refresh_ctl()
    assert [*h.mode_btns] == [*BUILT_IN, "custom", *SAVED] and lit(h.mode_btns) == ["lagoon"], lit(h.mode_btns)
    assert "LAGOON" in h.mode_btns["lagoon"].get_child().get_text()
    h.mode_btns["moss"].emit("clicked")
    assert ran == [("theme", "moss")]
    put("custom", {"moss": SAVED["moss"]})                          # saved and removed while it runs
    h.refresh_ctl()
    assert [*h.mode_btns][-2:] == ["custom", "moss"] and lit(h.mode_btns) == ["custom"], lit(h.mode_btns)
    put("lagoon", SAVED)


def test_the_display_panel() -> None:
    p = display.Display(App())
    p.refresh()
    assert [*p.chip_rows] == [*SAVED] and lit({n: chip for n, (chip, _x) in p.chip_rows.items()}) == ["lagoon"]
    assert lit(p.mode.btns) == [] and p.custom.get_reveal_child()     # one is lit, and not CUSTOM too
    p.dg = lambda *_a, **_k: None
    p.pick_mode("custom")
    assert lit(p.mode.btns) == ["custom"] and not lit({n: chip for n, (chip, _x) in p.chip_rows.items()})


def test_the_menu_the_command_and_the_round() -> None:
    code = ("import json; from digitalis.menus import mode_rows; from digitalis.state import load_state, all_modes, next_mode\n"
            "rows = mode_rows(load_state()); print(json.dumps([[r['label'] for r in rows], [r['label'] for r in rows if r.get('current')], all_modes()]))")
    got = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env={**os.environ, "PYTHONPATH": str(REPO / "lib")})
    labels, current, every = json.loads(got.stdout or got.stderr)
    assert {"LAGOON", "MOSS"} <= set(labels) and current == ["LAGOON"] and {*SAVED} <= set(every), got


if __name__ == "__main__":
    run(globals())
