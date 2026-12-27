# long, covers: widgets/wall/
"""The wallpaper's engine off screen (_engine.py), through the wall's own frame chain.

  - A feed started in performance mode rests on its first frame.
  - A still model draws a new look, a new palette and a second screen, then rests.
  - One bad frame costs one frame.
  - The last picture stays while the next item loads.
  - What a wallpaper used is released.
  - An item that couldn't play is tried again when its file is back.
  - A Hyprland that doesn't answer changes nothing.
  - A wall that ends doesn't touch the next one's socket.

Needs a Wayland display (GTK's GL context), ffmpeg and numpy. Skipped without them. Run as `python3
tests/wall/test_engine.py`. Exit 0 is a pass.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

import _clips
import _engine


def readback(root, clip) -> None:
    """DETECT reads its motion mask back with every new frame, into the same three buffers."""
    from OpenGL import GL
    app = _engine.app(scene="rain")
    area = _engine.Area(app)
    made = []
    real = GL.glGenBuffers
    GL.glGenBuffers = lambda n: made.append(n) or real(n)
    try:
        _engine.show(app, {"kind": "feed", "path": str(clip), "look": "detect"})
        assert _engine.until(app, area), app.media.error
        made.clear()
        for _ in range(20):
            app.media.source.seq += 1                   # a new frame each draw, as far as it knows
            _engine.draw(app, area, 1, 1 / 30)
    finally:
        GL.glGenBuffers = real
    built = area.gl.media.runner.built
    pbos = [r["pbos"] for b in built.values() for r in b.reads.values()]
    assert [len(p) for p in pbos] == [3] and not made, (pbos, made)
    _engine.close(app, area)
    print("ok readback: three buffers")


def live(kind: str) -> int:
    """How many textures or buffers there are in the context."""
    from OpenGL import GL
    is_one = GL.glIsTexture if kind == "tex" else GL.glIsBuffer
    return sum(1 for i in range(1, 2000) if is_one(i))


def mesh(root, look: str, name: str = "teapot") -> dict:
    return {"kind": "mesh", "model": name, "path": str(root / f"{name}.dgmesh"), "look": look, "rig": "still"}


def still_in_perf(root, clip) -> None:
    """Started in performance mode on a feed: its first frame, dimmed, then nothing at all."""
    _engine.state(root, wall="feed", wall_feed={"kind": "feed", "path": str(clip), "look": "grade"}, perf=True)
    app = _engine.app()
    area = _engine.Area(app)
    app._audio_state()
    app._schedule()
    assert app.paused and _engine.loop(lambda: not app.ticking, 8.0), (app.fps(), app.media.status())
    assert not area.gl.loading() and app.media.source.stream is None, "no still, or its decoder still there"
    # with the system's animations off as well, and then alone: still, and at full brightness
    from gi.repository import Gtk
    dim, settings = area.dim, Gtk.Settings.get_default()
    settings.set_property("gtk-enable-animations", False)
    try:
        app._still(True)
        app._still(False)
        assert _engine.loop(lambda: not app.ticking, 8.0) and app.paused and area.dim == 1.0 > dim, (app.fps(), area.dim)
    finally:
        settings.set_property("gtk-enable-animations", True)
    app._still(False)
    assert not app.paused and app.ticking, "it doesn't play again"
    _engine.close(app, area)
    print("ok performance mode: one frame of the feed, then rest; undimmed for who wants no animations")


def still_model(root) -> None:
    """A still model is drawn only if something changed: the look, the colours or a new screen."""
    _engine.state(root, wall="mesh", wall_mesh=mesh(root, "ink"))
    app = _engine.app()
    area = _engine.Area(app)
    app._schedule()

    def rested() -> bool:
        return app.fps() == 2.0 and not app.settling()
    assert _engine.loop(rested, 8.0) and not area.gl.loading(), app.media.status()
    n = area.draws
    _engine.loop(lambda: False, 0.7)
    assert area.draws == n, "drawn at rest"
    ink = area.pixels()
    _engine.state(root, wall="mesh", wall_mesh=mesh(root, "xray"))
    app._sig_reload()
    assert _engine.loop(lambda: area.draws > n and rested(), 5.0), "the new look was never drawn"
    assert abs(area.pixels() - ink).mean() > 1.0, "the new look's picture isn't on the screen"
    second = _engine.Area(app, "B", (400, 200))
    second.gl.media_gl()
    import mesh as mesh_mod
    real, mesh_mod.CHUNK = mesh_mod.CHUNK, 100_000     # several draws to upload, as a large model takes
    try:
        second.queue_render()                           # as a window's first frame
        assert second.gl.loading()
        app._quicken()
        assert _engine.loop(lambda: not second.gl.loading(), 5.0), "the second screen never got the model"
    finally:
        mesh_mod.CHUNK = real
    # a new palette, in a look that keeps the shaded picture's mipmaps
    pics = []
    for modes in (("orange", "green"), ("green",)):
        a2 = _engine.app(scene="rain", mode=modes[0])
        ar = _engine.Area(a2)
        for mode in modes:
            a2.args.mode = mode
            a2.reload()
            a2._snap_colours()
            _engine.show(a2, mesh(root, "topo"))
            _engine.draw(a2, ar, 6)
        pics.append(ar.pixels())
        _engine.close(a2, ar)
    assert abs(pics[0] - pics[1]).max() <= 2, f"colours of the last mode left: {abs(pics[0] - pics[1]).max()}"
    # and a setting that only a pass drawn once a picture reads (TOPO's floor, PAINT's brush)
    thin, wide = ({"params": {"paint": {"brush": b}}} for b in (1.0, 8.0))
    lined = {**thin, "layers": ["scanlines"]}
    for look, *turns_all in (("topo", {"floor": "grid"}, {"floor": "none"}), ("paint", thin, wide),
                             ("paint", lined, thin, wide, lined)):    # back to the shader it had with that layer
        *was, now = turns_all
        pics = []
        for turns in ((*was, now), (now,)):
            a2 = _engine.app(scene="rain")
            ar = _engine.Area(a2)
            for given in turns:
                _engine.show(a2, {**mesh(root, look), **given})
                _engine.draw(a2, ar, 30, 1 / 60)        # a layer's fade, too
            pics.append(ar.pixels())
            _engine.close(a2, ar)
        assert abs(pics[0] - pics[1]).max() <= 2, f"{look}: {was} left in the picture: {abs(pics[0] - pics[1]).max()}"
    _engine.close(app, area, second)
    print("ok a still model: a new look, a second screen and a new palette are drawn, then it rests")


def failures(root, clip) -> None:
    """A frame that raises costs that frame, and a second one costs the item but not the next ones.

    A layer that raises costs the layer and not the scene.
    """
    app = _engine.app(scene="rain")
    area = _engine.Area(app)
    for times in (1, 2):
        _engine.show(app, mesh(root, "clay" if times == 1 else "ink"))
        assert _engine.until(app, area)                 # the second item's own two: the first's isn't counted
        source = app.media.source
        for _ in range(times):
            assert not app.media.error, "one item's failure counted against the next"
            area.gl.media_gl()
            area.gl.media.draw = lambda *a: 1 / 0
            area.queue_render()
        assert bool(app.media.error) == (times == 2), app.media.error
        assert (app.media.source is source) == (times == 1), "given up on, but not let go of"
        _engine.draw(app, area, 3)
        assert app.view() == ("mesh" if times == 1 else "rain")
    _engine.show(app, {"kind": "feed", "path": str(clip), "look": "grade"})
    assert _engine.until(app, area) and app.view() == "feed", app.media.error
    procs = list(app.media.source.stream.procs)
    for _ in range(2):
        area.gl.media_gl()
        area.gl.media.draw = lambda *a: 1 / 0
        area.queue_render()
    assert app.media.error and _engine.until(app, area, 3.0, lambda: all(p.poll() is not None for p in procs)), \
        "its decoder runs on under the rain"
    _engine.show(app, {"kind": "scene", "scene": "rain"})
    app._media_state().scene_want("rain", ["scanlines"], None)
    run = area.gl.media_gl().runner
    run.run = lambda *a, **k: 1 / 0
    area.queue_render()
    area.queue_render()
    assert area.gl.pick("rain") == "rain" and not app.media.scene_over.mix
    _engine.close(app, area)
    print("ok failures: a frame, an item or a layer, never what comes after")


def switching(root, clip) -> None:
    """From one item to the next, the last picture stays until there is another.

    Nothing is left of the earlier looks and items. A look's own uniforms are found in its program,
    however many came before.
    """
    from OpenGL import GL
    app = _engine.app(scene="rain")
    area = _engine.Area(app)
    _engine.draw(app, area)
    rest = live("tex"), live("buf")
    _engine.show(app, mesh(root, "clay"))
    assert _engine.until(app, area)
    pic = area.pixels()
    _engine.show(app, {"kind": "feed", "path": str(clip), "look": "grade"})
    _engine.draw(app, area)
    # A pixel or two at an edge may change. Without the model it would be thousands.
    assert area.gl.loading() and (abs(area.pixels() - pic) > 8).sum() < 40, "the model went before the video came"
    assert _engine.until(app, area)
    for look in ("fluid", "swarm", "tube", "tunnel"):
        _engine.show(app, {"kind": "feed", "path": str(clip), "look": look})
        _engine.draw(app, area, 3, 1 / 60)
        kept = [b.look.id for b in area.gl.media.runner.built.values() if b.targets]
        assert kept == [look], kept
    # a layer over a simulation: the simulation continues and doesn't start again
    fluid = {"kind": "feed", "path": str(clip), "look": "fluid"}
    _engine.show(app, fluid)
    _engine.draw(app, area, 3, 1 / 60)
    dye = area.gl.media.runner.on.targets["dye"]
    _engine.show(app, {**fluid, "layers": ["scanlines"]})
    _engine.draw(app, area, 2, 1 / 60)
    assert area.gl.media.runner.on.targets["dye"] is dye and len(area.gl.media.runner.on.layers) == 1
    for _round in range(2):
        for look in ("cloud", "contour", "draft", "ferro", "flow", "holo", "shatter", "spectra", "voxel", "xray"):
            _engine.show(app, mesh(root, look))
            assert _engine.until(app, area), look
            for _p, prog, _t, shown in area.gl.media.runner.on.steps:
                wrong = [k for k, v in prog.locs.items() if GL.glGetUniformLocation(prog.id, k) != v]
                assert not wrong, (look, shown, wrong)
    _engine.show(app, {"kind": "scene", "scene": "rain"})
    _engine.draw(app, area, 2)
    left = live("tex") - rest[0], live("buf") - rest[1]
    assert left[0] <= 1 and left[1] <= 18, f"left behind: {left}"      # the blue noise; compiled looks' readback
    _engine.close(app, area)
    print("ok switching: the last picture stays, and nothing else")


def asked_again(root, clip) -> None:
    """An item is asked for again with its file back, and it plays.

    The file was missing from the start or went while it played. It also plays with another effect.
    A playlist's next item that can't play is looked up only once.
    """
    import media
    app = _engine.app(scene="rain")
    area = _engine.Area(app)
    f = root / "later.mp4"
    item = {"kind": "feed", "path": str(f), "look": "grade"}

    def gives_up() -> bool:
        return _engine.until(app, area, 8.0, lambda: bool(app.media.error))
    _engine.show(app, dict(item))
    assert gives_up() and app.view() == "rain"
    shutil.copy(clip, f)
    _engine.show(app, dict(item))
    assert not app.media.error and _engine.until(app, area), app.media.error
    for look in ("grade", "dither"):                    # the very same file, date and all
        f.rename(root / "away.mp4")
        app.media.source.stat_t = 0.0                   # looked for once a second
        assert gives_up(), "played on without its file"
        _engine.show(app, dict(item))
        assert app.media.error, "tried again without its file"
        _engine.show(app, {**item, "params": {item["look"]: {"react": 0.1}}})
        assert app.media.error and app.media.source is None, "a setting dragged starts the decoder at each step"
        (root / "away.mp4").rename(f)
        item["look"] = look
        _engine.show(app, dict(item))
        assert _engine.until(app, area) and app.view() == "feed", (look, app.media.error)
    _engine.show(app, {"kind": "feed", "path": "~nobody-here/x.mp4", "look": "grade"})
    assert app.media.error and app.view() == "rain"
    calls, real = [], media.resolve
    media.resolve = lambda i: calls.append(i) or real(i)
    try:
        for _ in range(60):
            app.media.prefetch({"kind": "feed", "clip": "no-such-clip", "look": "grade"})
            app.media.prefetch({"kind": "feed", "clip": "no-such-clip", "look": "grade"})
    finally:
        media.resolve = real
    assert len(calls) == 1, len(calls)
    _engine.close(app, area)
    print("ok asked again: played once its file is back; a missing next item is looked up once")


LOOK = """//! look mine
//! sources mesh
//! needs gbuffer
//! pass show screen
void main() { outColor = vec4(%s, 1.0); }
"""
LAYER = """//! look mylayer
//! role layer
//! sources mesh
//! layer
vec4 layer(vec2 frag) { return vec4(%s, 0.5); }
"""


def mended(root) -> None:
    """An effect or a layer that doesn't build is mended on disk.

    The same item is asked for again. It is drawn with the mended one. The other layers of its stack
    aren't affected.
    """
    app = _engine.app(scene="rain")
    area = _engine.Area(app)
    own = root / "conf" / "digitalis" / "wall" / "looks"
    own.mkdir(parents=True)
    n = [0]

    def write(name: str, text: str) -> None:
        n[0] += 1
        (own / f"{name}.glsl").write_text(text)
        os.utime(own / f"{name}.glsl", (n[0], n[0]))    # each its own date, however fast
    item = mesh(root, "mine")
    for broken in (LOOK % "nonsense", "//! look mine\n//! needs what\n"):     # the driver's no, and ours
        write("mine", broken)
        if app.media is not None:
            app.media.want(None)
        _engine.show(app, dict(item))
        assert _engine.until(app, area) and app.media.look.id != "mine"
        serial = app.media.serial
        _engine.show(app, dict(item))
        assert app.media.serial == serial, "the same broken look tried again at each signal"
        write("mine", LOOK % "uAcc")
        _engine.show(app, dict(item))
        assert _engine.until(app, area) and app.media.look.id == "mine", "the mended look was ignored"
    write("mylayer", LAYER % "nonsense")
    both = {**item, "layers": ["mylayer", "scanlines"]}
    _engine.show(app, dict(both))
    assert _engine.until(app, area) and not app.media.layers
    _engine.show(app, {**item, "layers": ["scanlines"]})
    _engine.draw(app, area)
    assert [m.id for m in app.media.layers] == ["scanlines"], "one layer's fault put on another"
    _engine.show(app, dict(both))
    _engine.draw(app, area)
    assert not app.media.layers
    write("mylayer", LAYER % "uAcc")
    _engine.show(app, dict(both))
    _engine.draw(app, area)
    assert {m.id for m in app.media.layers} == {"mylayer", "scanlines"}, "the mended layer was ignored"
    _engine.close(app, area)
    shutil.rmtree(own)
    print("ok mended: a look and a layer are taken again once their files change")


def comes_back(root, clip) -> None:
    """What an item needs comes back or is mended while the same item is asked for.

    That is the original of a clip that has a proxy, the effect that the library remembers, or the
    effect under a setting that was dragged. Also "layers" that isn't a list.
    """
    import library
    from OpenGL import GL
    app = _engine.app(scene="rain")
    area = _engine.Area(app)
    src, proxy = root / "orig.mp4", root / "proxy.mp4"
    shutil.copy(clip, src)
    shutil.copy(clip, proxy)
    own = root / "conf" / "digitalis" / "wall" / "looks"
    own.mkdir(parents=True)

    def write(text: str, date: int) -> None:
        (own / "mine.glsl").write_text(text)
        os.utime(own / "mine.glsl", (date, date))
    good = "//! look mine\n//! pass show screen\nvoid main() { outColor = vec4(uAcc, 1.0); }\n"
    write("//! look mine\n//! needs what\n", 1)
    with library.editing() as lib:
        lib["clips"]["one"] = {"name": "One", "src": str(src), "proxy": str(proxy), "state": "ready", "look": "MINE"}
    item = {"kind": "feed", "clip": "one"}
    src.rename(root / "away.mp4")
    _engine.show(app, dict(item))
    assert "isn't where it was" in app.media.error, app.media.error
    (root / "away.mp4").rename(src)
    _engine.show(app, dict(item))
    assert not app.media.error and _engine.until(app, area), "its original back, it stayed on the rain"
    assert app.media.look.id == "grade"
    write(good, 2)
    _engine.show(app, dict(item))
    assert app.media.look.id == "mine", "the mended effect of the library was ignored"
    # an effect that can't be drawn at all, mended after a setting was dragged
    item = {"kind": "feed", "path": str(clip), "look": "mine"}
    _engine.show(app, dict(item))
    assert _engine.until(app, area)
    for _ in range(2):
        area.gl.media_gl()
        area.gl.media.draw = lambda *a: 1 / 0
        area.queue_render()
    assert app.media.error and app.media.source is None
    given = {**item, "params": {"mine": {"x": 1}}}
    for _ in range(2):
        _engine.show(app, dict(given))
        assert app.media.error, "tried again with nothing changed"
    write(good + "// mended", 3)
    _engine.show(app, dict(given))
    assert not app.media.error and _engine.until(app, area), "a setting dragged lost what it was waiting for"
    _engine.show(app, {**item, "clip": "one", "path": None, "layers": True})
    assert not app.media.error and not app.media.layers
    # no effect left to draw it with: nothing of it is kept, on the screen's side neither
    _engine.show(app, {"kind": "scene", "scene": "rain"})
    _engine.draw(app, area, 2)
    rest = live("tex")
    _engine.show(app, {"kind": "feed", "path": str(clip), "look": "dither"})
    assert _engine.until(app, area) and live("tex") > rest
    procs = list(app.media.source.stream.procs)
    m = app.media._look_for("feed", "grade")
    app.media.broken.add((str(m.path), m.mtime))
    _engine.show(app, {"kind": "feed", "path": str(clip), "look": "grade"})
    assert app.media.error and app.media.source is None and app.view() == "rain", "its decoder is still there"
    assert _engine.until(app, area, 3.0, lambda: all(p.poll() is not None for p in procs)), "its decoder runs on"
    assert live("tex") <= rest and not GL.glGetError(), "its textures are still there"
    _engine.close(app, area)
    shutil.rmtree(own)
    print("ok back again: the original, the library's effect, one mended after a setting; nothing kept of what can't play")


def paused_step(root, clip, late: bool) -> None:
    """A playlist in performance mode shows each still, however long it loads, with its name.

    Nothing is drawn after it. With `late`, the screen draws a moment after it was asked to, like
    GTK.
    """
    import mesh as mesh_mod
    d = root / "conf" / "digitalis" / "wall" / "reels"
    d.mkdir(parents=True, exist_ok=True)
    items = [{"kind": "scene", "scene": "rain"}, mesh(root, "ink"), {"kind": "feed", "path": str(clip), "look": "grade"},
             {"kind": "scene", "scene": "lidar"}]
    (d / "r.json").write_text(json.dumps({"name": "R", "items": [{**i, "dur": 30} for i in items], "transition": "fade"}))
    _engine.state(root, wall="reel", wall_reel={"name": "r"})
    (root / "run" / "digitalis" / "wall-reel.json").unlink(missing_ok=True)
    app = _engine.app()
    area = _engine.Area(app, late=late)

    def step() -> None:
        assert app._ctl_handle(None, {"reel": "next"})["ok"]

    def at_rest(what: str) -> None:
        """Check that the frames have stopped, and the screen and its corner tag show the item."""
        assert _engine.loop(lambda: not app.ticking), f"{what}: frames without end"
        _engine.loop(lambda: not area.src, 1.0)
        pic = area.pixels()
        area.render()
        assert abs(area.pixels() - pic).max() <= 2, f"{what}: another picture was still up"
        assert "loading" not in app._label()[1] and app.tagged == app._label(), (what, app.tagged)
    real, mesh_mod.CHUNK = mesh_mod.CHUNK, 100_000
    try:
        area.render()
        assert area.gl.trans_gl is not None
        app.set_paused(True)
        at_rest("the rain")
        for want in ("mesh", "feed", "lidar"):
            step()
            assert app.view() == want and area.gl.trans_run is None, (app.view(), area.gl.trans_run)
            at_rest(want)
    finally:
        mesh_mod.CHUNK = real
    # on past an item that is still loading, to a scene that has nothing to load
    for _ in range(3):
        step()
    _engine.loop(lambda: False, 0.05)
    assert app.view() == "feed" and app.ticking
    step()
    at_rest("stepped twice")
    # behind a game nothing is loaded; the still comes once the screen is seen again
    game = {"full": True, "glass": False, "special": False, "off": False}
    app._apply_env({"battery": False, "mons": {"A": game}})
    for _ in range(3):
        step()
    _engine.loop(lambda: False, 0.1)
    assert not app.ticking and app.view() == "feed" and app.media.source.stream is None, "decoding behind a game"
    app._apply_env({"battery": False, "mons": {"A": {**game, "full": False}}})
    at_rest("the game left")
    assert not area.gl.loading()
    # a layer put over it: whole, there are no frames for it to fade in over
    _engine.state(root, wall="reel", wall_reel={"name": "r"}, perf=True)
    app._set_preview(dict(items[2]), None)
    app._set_preview({**items[2], "layers": ["scanlines"]}, None)
    at_rest("a layer")
    assert app.media.over.mix == {"scanlines": 1.0}, app.media.over.mix
    # an item that can't be drawn: the rain in its place
    app._set_preview(mesh(root, "clay"), None)
    for _ in range(2):
        assert _engine.loop(lambda: app.media.error or area.gl.media_gl().draw.__name__ != "<lambda>")
        area.gl.media_gl().draw = lambda *a: 1 / 0
        app._draw_still()
        _engine.loop(lambda: app.media.error or area.gl.media is None, 1.0)
    assert app.media.error and app.view() == "rain"
    at_rest("what can't be drawn")
    app._set_preview(None, None)
    # performance mode as a transition runs: it is played out, not held half way, also when no frame
    # came until it was over
    for held_up in (False, True):
        app.set_paused(False)
        area.render()
        assert _engine.loop(lambda: app.ticking)
        step()                                          # by hand, in the middle of an item: as at its end
        assert _engine.loop(lambda: area.gl.trans_run is not None)
        app.set_paused(True)
        if held_up:
            assert _engine.loop(lambda: area.dim == app.dim_goal(area))
            kind, at, length = area.gl.trans_run
            area.gl.trans_run = kind, at - 5.0, length
        assert _engine.loop(lambda: not app.ticking) and area.gl.trans_run is None, "a still of a half-done transition"
    _engine.close(app, area)
    _engine.state(root, wall="rain")
    print("ok a paused playlist stepped: each item's still" + (", drawn late" if late else ""))


def screen_off() -> None:
    """A screen that goes off in performance mode ends the wait for its still within about 1 s.

    Such a screen asks for no frames, and nothing reports it. On again, it gets the still.
    """
    app = _engine.app(scene="rain")
    area = _engine.Area(app)
    app.set_paused(True)
    assert _engine.loop(lambda: not app.ticking)
    render, area.render = area.render, lambda: None
    off = [False]

    def environment() -> dict:
        if off[0] is None:
            raise SystemExit
        return {"battery": False, "mons": {"A": {**app.NOTHING, "off": off[0]}}}
    app._hyprland, app._environment = lambda: False, environment
    seen = threading.Thread(target=app._watch_environment)
    seen.start()
    assert _engine.loop(lambda: bool(app.mons))
    app._draw_still()
    assert app.ticking
    off[0] = True
    assert _engine.loop(lambda: not app.ticking, 3.0), "frames for a screen that is off"
    area.render, off[0], n = render, False, area.draws
    assert _engine.loop(lambda: area.draws > n and not app.ticking, 3.0), "on again, without its still"
    off[0] = None
    app.kick.set()
    seen.join(5)
    _engine.close(app, area)
    print("ok a screen that goes off in performance mode")


def snapshot(root) -> None:
    """--snapshot of a file that can't play ends with the reason.

    It doesn't wait for a first frame.
    """
    bad = root / "bad.mp4"
    bad.write_bytes(b"not a video" * 1000)
    app = _engine.app(snapshot="x.png", item=json.dumps({"kind": "feed", "path": str(bad), "look": "grade"}))
    area = _engine.Area(app)
    app._schedule()
    assert _engine.loop(app.media_ready) and "doesn't read as a video" in app.media.error, app.media.status()
    _engine.close(app, area)
    print("ok a snapshot of what can't play")


def not_imported(root, clip) -> None:
    """A zero-copy frame can't become a texture, or can't be drawn.

    It is given back, and ffmpeg plays the clip.
    """
    import video
    if video.gst_va() is None:
        print("skipped: zero copy:", _clips.why_no_gst(video))
        return
    app = _engine.app(scene="rain")
    area = _engine.Area(app)
    streams = []

    class Kept(video.GstStream):
        def __init__(self, *a):
            super().__init__(*a)
            streams.append(self)

    def boom(*_a):
        raise RuntimeError("no EGL here")
    real = video.GstStream, video.Egl, video.VideoGL._prep
    video.GstStream = Kept
    try:
        video.Egl = boom
        _engine.show(app, {"kind": "feed", "path": str(clip), "look": "grade"})
        assert _engine.until(app, area) and not app.media.error, app.media.error
        assert app.media.source.backend.startswith("ffmpeg") and not area.gl.media_fails
        images = []

        class Half(real[1]):                            # the first plane's image, not the second's texture
            def image(self, *a):
                images.append(super().image(*a))
                return images[-1]

            def target(self, *a):
                if len(images) > 1:
                    boom()
                super().target(*a)

            def destroy(self, img):
                images.remove(img)
                super().destroy(img)
        video.Egl = Half
        _engine.show(app, {"kind": "scene", "scene": "rain"})
        _engine.show(app, {"kind": "feed", "path": str(clip), "look": "grade"})
        assert _engine.until(app, area) and app.media.source.backend.startswith("ffmpeg")
        assert not images, "images of the decoder that went are kept while ffmpeg plays"
        video.Egl = real[1]
        video.VideoGL._prep = boom
        _engine.show(app, {"kind": "scene", "scene": "rain"})
        _engine.show(app, {"kind": "feed", "path": str(clip), "look": "grade"})
        assert _engine.until(app, area, 8.0, lambda: bool(app.media.error))
    finally:
        video.GstStream, video.Egl, video.VideoGL._prep = real
    _engine.close(app, area)
    for s in streams:
        s.thread.join(5)
        assert not s.users and not s.frames, (s.users, len(s.frames))
    assert len(streams) == 3, len(streams)
    print("ok zero copy that fails: every frame given back, ffmpeg instead")


def around(root) -> None:
    """A Hyprland that doesn't answer leaves things as they were.

    A new wall's control socket stays if that wall started while this one was ending.
    """
    import wall
    app = _engine.app(scene="rain")
    wall.RUN.mkdir(exist_ok=True)
    full = {"full": True, "glass": False, "special": False, "off": False}
    app._take_env({"battery": False, "mons": {"A": full}})
    area = _engine.Area(app)
    assert app.area_fps(area) == 2.0
    app._windows_now = lambda: (_ for _ in ()).throw(TimeoutError())
    app._take_env(app._environment())
    assert app.area_fps(area) == 2.0, "a game's wall at full rate"
    area.gl.close()
    app._control()
    other = _engine.app(scene="rain")
    (wall.RUN / "wall.pid").write_text("1")             # the next wall: its PID, then its own socket there
    other._control()
    app.quit()
    assert (wall.RUN / "wall.sock").exists(), "the leaving wall took the new one's socket"
    (wall.RUN / "wall.pid").write_text(str(os.getpid()))
    # the next one comes between its look at the PID file and its removing them
    third, real, came = _engine.app(scene="rain"), Path.read_text, []

    def read(self, *a, **k):
        said = real(self, *a, **k)
        if self.name == "wall.pid" and not came:
            came.append(threading.Thread(target=lambda: (wall.write_pid("wall"), third._control())))   # as it starts
            came[0].start()
            # Already through, if nothing holds it back or it doesn't wait.
            came[0].join(1.2)
        return said
    Path.read_text = read
    try:
        other.quit()
    finally:
        Path.read_text = real
    came[0].join(5)
    assert (wall.RUN / "wall.sock").exists(), "the next wall's socket went with the leaving one's"
    (wall.RUN / "wall.pid").write_bytes(b"\xff\xfe")     # no number at all: it ends all the same
    third.quit()
    (wall.RUN / "wall.pid").write_text(str(os.getpid()))
    third.quit()
    assert not (wall.RUN / "wall.sock").exists() and not (wall.RUN / "wall.pid").exists()
    print("ok around it: Hyprland silent, two walls at a restart")


def reel_edited(root) -> None:
    """A playlist's file changes while it plays.

    It is read again at the next item, or when the palette changes.
    """
    from types import SimpleNamespace

    import wall
    f = root / "conf" / "digitalis" / "wall" / "reels" / "edited.json"
    f.parent.mkdir(parents=True, exist_ok=True)

    def write(items: str, at: int) -> None:
        f.write_text(json.dumps({"items": [{"kind": "scene", "scene": s} for s in items.split()]}))
        os.utime(f, (at, at))
    app = SimpleNamespace(item={"name": "edited"}, reel=None, _keep=None, reel_said=None, reel_stamp=0.0)
    write("lidar highway rain", 1)
    wall.WallApp._want_reel(app)
    app.reel.index, app.reel.t = 1, 50.0
    write("highway rain", 2)
    wall.WallApp._want_reel(app)
    assert (app.reel.scene(), app.reel.t) == ("highway", 50.0), (app.reel.scene(), app.reel.t)
    print("ok a playlist edited while it plays")


def reel_added_to(root) -> None:
    """An item put after the visible one is next, at the end of the item and by hand.

    A removed one makes way for the next, also by hand, and no other is skipped.
    """
    f = root / "conf" / "digitalis" / "wall" / "reels" / "more.json"
    at = 0

    def write(items: str) -> None:
        nonlocal at
        f.write_text(json.dumps({"items": [{"kind": "scene", "scene": s, "dur": 10} for s in items.split()]}))
        at += 1
        os.utime(f, (at, at))
    write("rain")
    _engine.state(root, wall="reel", wall_reel={"name": "more"})
    app = _engine.app()
    area = _engine.Area(app)
    app.reel.t = 7.0
    write("rain lidar")
    seen = [app.view()]
    for _ in range(40):
        app._advance(0.1, time.monotonic())
        if app.view() != seen[-1]:
            seen.append(app.view())
    assert seen == ["rain", "lidar"], seen
    write("rain lidar highway")
    assert app._ctl_handle(None, {"reel": "next"})["ok"] and app.view() == "highway", app.view()
    app.reel.step(-1)
    write("rain highway contours")
    assert app._ctl_handle(None, {"reel": "next"})["ok"] and app.view() == "highway", app.view()
    f.unlink()
    assert "error" in app._ctl_handle(None, {"reel": "next"}) and app.view() == "rain"
    _engine.close(app, area)
    _engine.state(root, wall="rain")
    print("ok a playlist added to and taken from: the next is the next")


def frame_rate() -> None:
    """The rate the corner tag says is what was drawn: two frames 2 ms apart aren't 500 a second."""
    import collections
    from types import SimpleNamespace
    import wall
    app, t = SimpleNamespace(frame_times=collections.deque(), fps_seen=60.0), 0.0
    for i in range(300):
        t += 0.002 if i % 2 else 2 / 60 - 0.002
        app.fps_seen = wall.WallApp._frames_seen(app, t)
        assert 56 <= app.fps_seen <= 64, (i, app.fps_seen)
    app.fps_seen = wall.WallApp._frames_seen(app, t + 5.0)
    assert 56 <= app.fps_seen <= 64                       # after a pause: what it was, till there is a new one
    print("ok the frame rate shown is the one drawn")


def main() -> int:
    if not _engine.pinned() or not shutil.which("ffmpeg"):
        print("skipped: no Wayland display, palette or ffmpeg")
        return 0
    try:
        import numpy  # noqa: F401
    except ImportError:
        print("skipped: no numpy")
        return 0
    root = _engine.world()
    _engine.state(root, wall="rain")
    clip = _engine.clip(root / "clip.mp4")
    ctx = _engine.context()
    subprocess.run([sys.executable, "-I", str(_engine.WALL / "meshbake.py"), "--builtin", "teapot", str(root / "teapot.dgmesh")],
                   check=True, capture_output=True)
    frame_rate()
    reel_edited(root)
    reel_added_to(root)
    readback(root, clip)
    still_in_perf(root, clip)
    still_model(root)
    _engine.state(root, wall="rain")
    failures(root, clip)
    switching(root, clip)
    asked_again(root, clip)
    mended(root)
    comes_back(root, clip)
    paused_step(root, clip, False)
    paused_step(root, clip, True)
    screen_off()
    snapshot(root)
    not_imported(root, clip)
    around(root)
    del ctx
    return 0


if __name__ == "__main__":
    sys.exit(main())
