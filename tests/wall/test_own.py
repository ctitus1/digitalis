"""A wallpaper of the user's own is one file, and a mistake in it is named and taken no further.

First without GL: the names, state.json, the commands, a playlist. Then, with a Wayland display,
what the driver says about a file, the pictures, and that no finished frame lets the desktop
through. Run as `python3 tests/wall/test_own.py`.
"""
from __future__ import annotations

import contextlib
import io
import json
import sys
from pathlib import Path

import _engine
import _sandbox

DUSK = """//! look dusk
//! name "Dusk"
//! about "A slow glow."
//! role scene
//! param glow float 0.0 1.0 0.5 "Glow"
//! param react float 0.0 1.0 0.3 "Music"
//! pass show screen
void main() {
    vec2 uv = gl_FragCoord.xy / uScreen;
    float light = uP_glow * uv.y * (0.3 + 0.1 * sin(uTime)) + musicLevel(0.0, uP_react, 0.2);
    outColor = vec4(finish(mix(uBg, uAcc, light)), 0.2);      // its alpha must not matter
}
"""
COVER = """//! look cover
//! name "Cover"
//! role layer
//! sources feed mesh scene
//! layer
vec4 layer(vec2 frag) {
    return vec4(vec3(0.1 + 0.02 * frag.x / uScreen.x), 0.0);  // all of the picture, and a ramp of five steps
}
"""
FLAT = COVER.replace("cover", "plain").replace("Cover", "Plain").replace("0.1 + 0.02 * frag.x / uScreen.x), 0.0", "0.0), 1.0")


def put(looks: Path, **files: str) -> None:
    looks.mkdir(parents=True, exist_ok=True)
    for f in looks.glob("*.glsl"):
        f.unlink()
    for name, text in files.items():
        (looks / f"{name}.glsl").write_text(text)


def names(looks: Path) -> None:
    """The quick reading of a header and the whole one agree, and no scene takes a command's name."""
    from common import labels
    from digitalis import wall
    import lookmeta
    put(looks, dusk=DUSK, cover=COVER, rain=DUSK.replace("look dusk", "look rain"), bench=DUSK.replace("//! look dusk\n", ""),
        torn=DUSK.replace("look dusk", "look torn").replace("0.0 1.0 0.5", "0.0"))
    assert labels.own_scene_ids() == ("dusk", "torn") == tuple(lookmeta.scenes()), (labels.own_scene_ids(), lookmeta.scenes())
    for f in looks.glob("*.glsl"):
        m = lookmeta.load(f, True)
        assert labels.look_head(f) == (m.id, m.role), (f.name, labels.look_head(f), m.id, m.role)
    assert labels.scene_ids()[-2:] == ("dusk", "torn") and labels.scene_ids(broken=False)[-1] == "dusk"
    assert labels.scene_name("dusk") == "Dusk" and labels.scene_about("dusk") == "A slow glow."
    said = {f.name: str(lookmeta.fault(m)) for m in lookmeta.own() if (f := m.path) and m.error}
    assert said["torn.glsl"].startswith("torn.glsl, line 5: param glow"), said
    assert "bench" in said["bench.glsl"] and "rain" in said["rain.glsl"], said
    source = Path(wall.__file__).read_text()
    for word in ("bench", "check", "layers", "status", "list"):
        assert word in labels.WALL_COMMANDS and f'"{word}"' in source, word
    print("ok names: a scene of one's own by its ID, and none in place of a command")


def commands(looks: Path) -> None:
    import gi
    gi.require_version("Gtk", "4.0")
    dg = _sandbox.digitalis()

    def run(*args: str) -> tuple[int, str]:
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            try:
                rc = dg.main(["wall", *args])
            except SystemExit as e:
                rc = e.code
        return rc, out.getvalue()

    def state() -> dict:
        return json.loads(dg.STATE_FILE.read_text())
    import own
    own._wall = lambda *a: None                 # as without a display: the headers alone
    put(looks, dusk=DUSK, cover=COVER, torn=DUSK.replace("look dusk", "look torn").replace("0.0 1.0 0.5", "0.0"))
    assert run("dusk")[0] == 0 and state()["wall"] == state()["wall_scene"] == "dusk"
    assert run("dusk", "glow=0.9", "layers", "cover")[0] == 0
    st = state()
    assert st["wall_scenes"] == {"dusk": {"glow": 0.9, "react": 0.3}} and st["wall_layers"]["layers"] == ["cover"], st
    assert "dusk" not in st["wall_layers"]["params"], st
    from common import labels
    assert labels.state_item(dg.load_state())["params"]["dusk"]["glow"] == 0.9
    assert run("rain", "layers", "none")[0] == 0 and run("dusk")[0] == 0 and state()["wall_scenes"]["dusk"]["glow"] == 0.9
    for args, want in ((("dusk", "glow=bright"), "glow"), (("dusk", "size=1"), "size"), (("rain", "glow=1"), "built-in"),
                       (("torn",), "torn.glsl"), (("torn",), "Line 5"), (("cover",), "layer")):
        before, (rc, said) = state(), run(*args)
        assert rc and want in said and state() == before, (args, want, said)
    rc, said = run("list", "scenes", "--json")
    rows = {r["id"]: r for r in json.loads(said)}
    assert rc == 0 and rows["dusk"]["current"] and rows["torn"]["error"].startswith("torn.glsl, line 5:"), rows.get("torn")
    assert [p["key"] if "key" in p else p["name"] for p in rows["dusk"]["params"]] == ["glow", "react"], rows["dusk"]
    seen = []
    for _ in range(len(labels.scene_ids(broken=False)) + 1):       # and a model
        assert run("cycle")[0] == 0
        seen.append(state()["wall"])
    assert seen[1:] == list(labels.scene_ids(broken=False)) and seen[-1] == "dusk", seen
    rc, said = run("check")
    assert rc == 1 and "torn.glsl:5:" in said and "wasn't compiled" in said, said
    # A playlist's item keeps its own settings, and plays without a file that is gone.
    import library
    item, why = library.resolve({"kind": "scene", "scene": "dusk", "params": {"dusk": {"glow": 7}}}, library.load())
    assert not why and item["params"]["dusk"] == {"glow": 1.0, "react": 0.3}, (item, why)
    from manage.base import item_args
    assert run(*item_args(item | {"layers": ["cover"]}))[0] == 0 and state()["wall_scenes"]["dusk"]["glow"] == 1.0
    assert "torn.glsl, line 5" in library.resolve({"kind": "scene", "scene": "torn"}, library.load())[1]
    (looks / "dusk.glsl").unlink()
    assert library.resolve({"kind": "scene", "scene": "dusk"}, library.load())[1] and dg.load_state()["wall"] == "rain"
    print("ok commands: shown with its settings, stepped to, listed; a broken one is refused with its line")


def driver(looks: Path) -> None:
    """The driver's own words come with the file's line, and only once for a file."""
    import own
    put(looks, dusk=DUSK, cover=COVER, typo=DUSK.replace("look dusk", "look typo").replace("uv.y", "uv.z"),
        lost=COVER.replace("look cover", "look lost").replace("0.1 +", "far +"),
        effect='//! look effect\n//! sources feed mesh\n//! pass show screen\nvoid main() {\n    outColor = vec4(finish(pic));\n}\n')
    faults, sure = own.check()
    got = {f.path.name: (f.line, f.what) for f in faults}
    assert sure and set(got) == {"typo.glsl", "lost.glsl", "effect.glsl"}, got
    assert got["typo.glsl"][0] == 10 and got["lost.glsl"][0] == 7 and got["effect.glsl"][0] == 5 and "pic" in got["effect.glsl"][1], got
    real, own._wall = own._wall, None
    assert own.check() == (faults, True)        # nothing was compiled for this
    own._wall = real
    print("ok the driver: each mistake with its file and line, and compiled once")


def frames(root: Path, looks: Path) -> None:
    """Every kind of picture is opaque, a covering layer has no bands, and a broken scene leaves Rain."""
    import numpy as np
    from common import labels
    put(looks, dusk=DUSK, cover=COVER, plain=FLAT)

    def shown(scene: str, layers=(), n: int = 40) -> np.ndarray:
        _engine.state(root, wall=scene, wall_layers=list(layers))
        app = _engine.app()
        area = _engine.Area(app)
        _engine.draw(app, area, n, 1 / 30)
        w, h = area.size
        px = area.pixels().reshape(h, w, 4)
        _engine.close(app, area)
        return px
    for scene in (*labels.SCENE_IDS, "dusk"):
        for layers in ((), ("cover",)):
            px = shown(scene, layers, 12 if not layers else 40)
            assert px[..., 3].min() == 255, f"{scene} {layers}: the desktop shows through, alpha {px[..., 3].min()}"
    px = shown("rain", ["cover"])[..., 0].astype(float)
    rough = (np.diff(px, axis=0) != 0).mean()
    assert rough > 0.2, f"a layer over a scene has bands: only {rough:.1%} of the pixels differ from the one below"
    assert abs(shown("rain", ["plain"]).astype(int) - shown("rain").astype(int)).max() <= 1, "a layer that adds nothing changes the scene"
    put(looks, dusk=DUSK.replace("uv.y", "uv.z"))
    _engine.state(root, wall="dusk")
    app = _engine.app()
    area = _engine.Area(app)
    _engine.draw(app, area, 6)
    assert app.view() == "rain" and "dusk.glsl, line 10" in app.media.scene_error, (app.view(), app.media.scene_error)
    assert "line 10" in app._tag()[1], app._tag()
    put(looks, dusk=DUSK)
    app._sig_reload()
    _engine.draw(app, area, 6)
    assert app.view() == "dusk" and not app.media.scene_error, app.media.scene_error
    _engine.close(app, area)
    print("ok frames: opaque, without bands, and Rain in place of a scene that can't be drawn")


def main() -> int:
    gl = _engine.pinned()
    root = _engine.world() if gl else _sandbox.sandbox()
    _sandbox.wall_dir()
    sys.path[:0] = [str(_sandbox.REPO / "widgets"), str(_sandbox.REPO / "lib")]
    looks = root / "conf" / "digitalis" / "wall" / "looks"
    names(looks)
    if not gl:
        commands(looks)
        print("skipped the rest: no Wayland display or palette")
        return 0
    driver(looks)
    ctx = _engine.context()
    frames(root, looks)
    del ctx
    commands(looks)
    return 0


if __name__ == "__main__":
    sys.exit(main())
