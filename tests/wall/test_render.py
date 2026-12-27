"""Reel transitions composite, and a live switch from the rain to a feed gets its first frame.

Halfway through a transition, the picture is neither of the two items. test_looks_*.py has every
look on two clips. Needs a Wayland display (GTK's GL context, like the wall's). Skipped without
one. Run as `python3 tests/wall/test_render.py`.
"""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

import _clips
import _looks                               # widgets/ and widgets/wall on the path


def main() -> int:
    if not os.environ.get("WAYLAND_DISPLAY") or not _clips.here() or not _looks.PALETTE.exists():
        print("skipped: no Wayland display, ffmpeg or palette")
        return 0
    transitions()
    with tempfile.TemporaryDirectory(prefix="dg-render-") as d:
        switch_live(_clips.make(Path(d) / "flat.mp4", _clips.FLAT))
    cant_play()
    return 0


def cant_play() -> None:
    """A render of a file that is no video says so at once (it drew for 20 s first)."""
    import json
    import subprocess

    import video
    with tempfile.TemporaryDirectory(prefix="dg-render-") as d:
        (Path(d) / "bad.mp4").write_bytes(b"not a video" * 1000)
        r = subprocess.run([sys.executable, str(_looks.WALL / "wall.py"), "--render", f"{d}/o.png", "--size", "160x100",
                            "--item", json.dumps({"kind": "feed", "path": f"{d}/bad.mp4", "look": "grade"})],
                           capture_output=True, text=True, timeout=12, env=video.igpu_env())
    said = json.loads(r.stdout.strip().splitlines()[-1])
    assert "doesn't read as a video" in said["error"], said
    print("ok a render of what can't be played ends with the reason")


def switch_live(clip: Path) -> None:
    """The live wall's way into a feed.

    The rain shows, then state.json says feed (_switch on SIGUSR2). Drawn as on_render draws
    (Scenes.draw of view()), the feed must get its first frame. If the replaced scene were drawn in
    its place, nothing would ever ask the decoder for one.
    """
    import argparse
    import time

    from OpenGL import GL

    import scenes
    import wall
    a = argparse.Namespace(window=False, snapshot=None, size="320x200", time=None, mode="orange", scene="rain",
                           palette=str(wall.PALETTE), fps=30, fps_battery=30, fps_audio=60,
                           no_audio=True, no_tag=True, item=None, render=None, render_batch=None, frames=1, px=None,
                           fake_audio=None)
    app = wall.WallApp(a)
    sc = scenes.Scenes("#version 330 core\n", False, app.atlas)
    import media
    fb = media.Target((320, 200), GL.GL_RGBA8, True, False)
    GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, fb.fbo)
    GL.glViewport(0, 0, 320, 200)
    sc.draw(app, sc.pick(app.view()), 320.0, 200.0, 0.16, 1.0, 1.0)
    app.args.scene = None
    app.item = {"kind": "feed", "path": str(clip), "look": "grade"}
    app._switch("feed")
    assert app.view() == "feed", app.view()
    end = time.monotonic() + 10
    while time.monotonic() < end:
        app.media.advance(1 / 30, True)
        sc.media_drew = False
        sc.draw(app, sc.pick(app.view()), 320.0, 200.0, 0.16, 1.0, 1.0)
        if sc.media_drew:
            break
        time.sleep(1 / 30)
    assert sc.media_drew, "the feed never got a first frame after a switch from the rain"
    app.media.close()
    sc.close()
    fb.close()
    print("ok rain -> feed: the feed's first frame came")


def transitions() -> None:
    os.environ["PYOPENGL_PLATFORM"] = "egl"
    import gi
    gi.require_version("Gtk", "4.0")
    gi.require_version("Gdk", "4.0")
    from gi.repository import Gdk, Gtk
    from OpenGL import GL

    import media
    Gtk.init()
    ctx = Gdk.Display.get_default().create_gl_context()
    ctx.set_allowed_apis(Gdk.GLAPI.GL)
    ctx.realize()
    ctx.make_current()
    w, h = 320, 200
    screen = media.Target((w, h), GL.GL_RGBA8, True, False)

    class App:
        col = {"uHead": (1.0, 0.7, 0.5)}
    tg = media.TransitionGL("#version 330 core\n", False)
    for kind in ("fade", "slant", "glitch"):
        GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, screen.fbo)
        GL.glViewport(0, 0, w, h)

        def outgoing() -> None:
            GL.glClearColor(0.9, 0.2, 0.1, 1.0)
            GL.glClear(GL.GL_COLOR_BUFFER_BIT)
        tg.keep(w, h, False, outgoing)
        GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, screen.fbo)
        back = tg.begin(w, h)
        GL.glClearColor(0.1, 0.2, 0.9, 1.0)             # the incoming one
        GL.glClear(GL.GL_COLOR_BUFFER_BIT)
        tg.composite(back, kind, 0.5, App, 1.0)
        px = bytes(GL.glReadPixels(0, 0, w, h, GL.GL_RGBA, GL.GL_UNSIGNED_BYTE))
        reds = sum(1 for i in range(0, len(px), 4 * 37) if px[i] > 150)
        blues = sum(1 for i in range(0, len(px), 4 * 37) if px[i + 2] > 150)
        assert (reds and blues) or kind == "fade", (kind, reds, blues)
        if kind == "fade":
            r, g, b = px[0:3]
            assert 30 < r < 200 and 30 < b < 200, (kind, r, g, b)
        assert GL.glGetError() == GL.GL_NO_ERROR, kind
    tg.close()
    screen.close()
    print("ok transitions: fade, slant, glitch composite")


if __name__ == "__main__":
    sys.exit(main())
