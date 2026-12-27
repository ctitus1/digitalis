"""Digitalis's files with any mistake in them: whatever reads one answers, and never raises.

Each round takes a file that is right, from the pages of docs/guides where they have one, and spoils it as a hand, a broken
disk or another program could. The other files stay right. A failure prints the smallest file and the command that repeats it.

    python3 tests/core/test_any_file.py SEED [TIMES]     other mistakes, or that many times as many. Without it, the same ones each time
"""
from __future__ import annotations

import contextlib
import json
import random
import re
import sys
from functools import partial
from pathlib import Path

from _any import Check, main, spoilt
from _sandbox import REPO, digitalis, sandbox

home = sandbox()
digitalis()
sys.path[:0] = [str(REPO / "widgets"), str(REPO / "widgets/wall")]
import library  # noqa: E402
import lookmeta  # noqa: E402
import media  # noqa: E402
from common import arrange, binds, labels, settings  # noqa: E402

from digitalis import base, display, menus, own, own_parts, palette, render, state, wall, wall_core  # noqa: E402


def guide(page: str, lang: str, word: str) -> str:
    """Return the first example of a page that has this word."""
    return next(x for x in re.findall(rf"^```{lang}\n(.*?)^```", (REPO / "docs/guides" / page).read_text(), re.M | re.S) if word in x)


waybar = re.sub(r"\{\{.*?\}\}", "0", (REPO / "templates/waybar-config.jsonc").read_text())
effect = next(f for f in sorted((REPO / "widgets/wall/looks/layer").glob("*.glsl")))
conf = "$mod = SUPER\nunbind = $mod, T\nbindd = $mod SHIFT, T, a word, exec, ghostty\nsource = more/*.conf\nsubmap = x\nbind = , a, exec, b\nsubmap = reset\nbindm = $mod, mouse:272, movewindow\n"
mako = "default-timeout=5000\nmargin=10,20\nbackground-color={{primary}}\n\n[app-name=Slack summary~=\"x.*\"]\ninvisible=1\n"
OUTS = [{"id": i, "name": n, "description": f"{n} screen", "width": 2560, "height": 1600, "refreshRate": 60.0, "x": 2560 * i, "y": 0, "scale": 1.0, "transform": 0,
         "disabled": False, "mirrorOf": "none", "availableModes": ["2560x1600@60.00Hz"]} for i, n in enumerate(("eDP-1", "HDMI-A-1", "DP-1"))]
EACH = {s.key: s.default for s in settings.SETTINGS} | {
    "wall": "feed", "wall_feed": {"clip": "a", "look": "glyph", "layers": ["rain"], "params": {"glyph": {"density": 0.4}}, "fit": "fill"},
    "wall_mesh": {"model": "knot", "look": "xray", "rig": "orbit", "params": {"rig": {"speed": 1}}}, "wall_reel": {"name": "night"},
    "wall_layers": {"layers": ["rain"], "params": {"rain": {"react": 1}}}, "wall_scenes": {"rain": {"speed": 1}}, "idle": {"lock": "5m", "sleep": "never", "ac": "awake"}}
LIBRARY = {"version": 1, "ignored": ["x"], "models": {"m": {"name": "M", "state": "importing", "pid": 5, "mesh": {"tris": 5}, "baked": "x"}, "knot": {"used": 5, "look": "xray"}},
           "clips": {"a": {"name": "A", "state": "ready", "src": str(effect), "token": "x", "import": "x", "look": "glyph", "layers": ["rain"], "used": 5, "added": 3,
                           "probe": {"codec": "h264", "w": 1920, "h": 1080, "fps": 30, "dur": 12.5}, "proxy": None}}}
PLAYLIST = {"name": "Night", "order": "loop", "transition": "fade", "on_kick": True, "token": "abc", "items": [
    {"kind": "scene", "scene": "rain", "dur": 60, "layers": ["pulse"]}, {"kind": "feed", "clip": "a", "look": "glyph", "dur": "clip", "params": {"glyph": {"density": 1}}},
    {"kind": "mesh", "model": "knot", "rig": "orbit", "transition": "cut", "look": "cycle", "looks": ["xray"], "every": 5}]}


def bar() -> None:
    got, _faults = own_parts.bar_config(waybar)
    parts = own_parts.read_jsonc(got)
    assert any(parts[k] for k in ("modules-left", "modules-center", "modules-right")), "the bar is empty"
    base.write_atomic(home / "bar.jsonc", got)
    own_parts.own_names()
    own_parts.bar_own_px()


def modes() -> None:
    th = state.load_themes()
    json.dumps(th)
    settings.saved_modes(state.THEMES_FILE)
    state.next_mode("orange", th.get("saved", {}))
    palette.load_palette()


def saved() -> None:
    st = state.load_state()
    json.dumps(st)
    assert settings.checked(settings.BY_KEY["gaps"], st["gaps"]) is not None, st["gaps"]
    state.idle_settings()
    item = labels.state_item(st)
    library.resolve(item)
    for kind in ("feed", "mesh"):
        library.carry(kind, "a", item, st.get(f"wall_{kind}"))
    menus.mode_rows(st), menus.fx_rows(st), menus.kbd_rows(st)
    with state.state_change() as now:
        now["gaps"] = not now["gaps"]


def arrangement(R: random.Random) -> dict:
    """Return settings of the screens that are each right, in any combination."""
    keys = [k for o in OUTS for k in (o["name"], o["description"])]
    return {"mode": R.choice(display.DISPLAY_MODES), "res": R.choice(("", "1920x1080@60")), "scale": R.choice(("", "2")), "screens": {
        k: {"as": R.choice(("", "extend", "off", "off", f"mirror:{R.choice(keys)}")), "res": R.choice(("", "1920x1080", "preferred", "99999x99999")),
            "scale": R.choice(("", "1.25", "0.25", "auto")), "at": R.choice(("", "0x0", "2048x0", "-99999x99999")), "turn": R.randrange(8)}
        for k in R.sample(keys, R.randint(0, 4))}}


def screens(given: dict) -> None:
    """Whatever the settings and the screens that are there: one stays on, and none lies over another."""
    d = display.display_settings({"display": given})
    for outs in (OUTS, OUTS[:2], OUTS[1:], OUTS[:1], OUTS[2:]):
        display.kernel_ports = lambda outs=outs: {o["name"]: True for o in outs}
        last = {r.split(",")[0]: r for r in display.all_rules(d, outs)}
        assert not all(last.get(o["name"], "").endswith(", disable") for o in outs), f"no screen is left on: {last}"
    places = list(arrange.arrange(d["screens"]).values())
    assert not any(arrange.overlap(a, b) for i, a in enumerate(places) for b in places[i + 1:]), places


def wallpapers() -> None:
    lib = library.load()
    for table, kind in (("clips", "feed"), ("models", "mesh")):
        library.recent(lib, table)
        for k, e in lib[table].items():
            wall_core.wall_entry_meta(e, table)
            library.resolve({"kind": kind, kind == "feed" and "clip" or "model": k}, lib)
    for name, reel in lib["reels"].items():
        for item in reel["items"]:
            labels.item_name(library.resolve(item, lib)[0], lib)
        playing = media.Reel(name, reel, home)
        for _ in reel["items"]:
            assert playing.length() >= 1, playing.raw()
            media.resolve(playing.item())
            playing.peek(), playing.advance(0.1, True), playing.step(1)
        library.edit_reel(name, lambda r: r.update(name="x"))
    for what in ("videos", "models", "playlists"):
        with contextlib.suppress(base.Fail):
            wall.wall_list([what])
    with library.editing() as now:
        now["ignored"] = []


def templates() -> None:
    own.own_entries(["@current/a"])
    jobs, _faults = render.filled(dict(context))
    for out, text, e in jobs:
        if e.own:
            render.write_out(out, text)


def look() -> None:
    lookmeta._loaded.clear()
    m = lookmeta.load(home / "home/own.glsl", True)
    lookmeta.fault(m)
    for p in m.params:
        for given in ("1", "nan", "²", "x", "on", "9" * 400):
            with contextlib.suppress(ValueError):       # in words for the person who typed it
                lookmeta.read(p, given)
    lookmeta.clean(m, {p.name: v for p in m.params for v in (float("nan"), 10 ** 400, [], "x")})


# name: a file that is right, where it lies, what reads it, and how many times
READERS = {
    "bar.local.json": (guide("settings.md", "json", '"only"'), own_parts.BAR_LOCAL, bar, 250),
    "bar.local.json, a reading": (guide("extend.md", "json", '"exec"'), own_parts.BAR_LOCAL, bar, 250),
    "menu.local.json": (guide("extend.md", "json", '"label"'), menus.LOCAL_MENU, lambda: json.dumps([menus.own_part("digitalis"), menus.own_part("power")]), 250),
    "themes.json": ('{"custom": {"hue": 182, "ground": 20, "strength": 40}, "saved": {"lagoon": {"hue": 182}, "b": {"hue": 3, "ground": 9}}}', state.THEMES_FILE, modes, 250),
    "state.json": (json.dumps(EACH), state.STATE_FILE, saved, 400),
    "manifest.toml": (guide("theme-an-app.md", "toml", "[[t]]"), own.OWN_MANIFEST, templates, 150),
    "mako's local": (mako, own_parts.MAKO_LOCAL, lambda: own_parts.mako_tokens(lambda t: render.render(t, context, "local")), 250),
    "local.conf": (conf, home / "home/.config/hypr/local.conf", lambda: binds.lines(home / "home/.config/hypr/local.conf", {}), 250),
    "an effect": (effect.read_text(), home / "home/own.glsl", look, 150),
    "library.json": (json.dumps(LIBRARY), library.INDEX, wallpapers, 150),
    "a playlist": (json.dumps(PLAYLIST), library.REELS / "night.json", wallpapers, 150),
}


# what once failed
ONCE = {"library.json": [{"clips": {"a": {"state": "ready", "src": "\ud83c"}}}, {"models": {"m": {"state": "importing", "pid": 10 ** 30}}}],
        "a playlist": [{"items": [{"dur": 10 ** 400}, {"dur": "²x"}, {"dur": "2m"}, {"look": "cycle", "looks": ["xray"], "every": 10 ** 400}]}],
        "state.json": [{"wall": "reel", "wall_reel": {"name": "\0"}}]}


def put(path: Path, data: object) -> None:
    path.write_bytes(data if isinstance(data, bytes) else json.dumps(data).encode())


def read(path: Path, right: bytes, reader, data: object) -> None:
    put(path, data)
    try:
        reader()
    finally:
        put(path, right)


for right, path, *_ in READERS.values():
    path.parent.mkdir(parents=True, exist_ok=True)
    put(path, right.encode())
context = render.build_context(palette.load_palette(), "orange")

if __name__ == "__main__":
    sys.exit(main({name: Check(partial(spoilt, right=right), partial(read, path, right.encode(), reader), rounds, (right.encode(), *ONCE.get(name, ())))
                   for name, (right, path, reader, rounds) in READERS.items()} | {"the screens": Check(arrangement, screens, 1500, ({"mode": "external", "screens": {"HDMI-A-1": {"as": "off"}}}, {"mode": "panel", "screens": {"eDP-1": {"as": "off"}}}))}))
