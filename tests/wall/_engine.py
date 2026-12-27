"""A stand-in for the live wall, for the engine tests.

It has a throwaway XDG world with the palette in it, and a GL context without a window: GTK's own,
on the GPU of the screens, like the wall's. Area is a screen that draws into a texture at once when
asked. The frame chain, the scenes and the media side are the wall's own code. This isn't a test:
tools/check runs test_*.py.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import _sandbox

HOME_CONF = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
WALL = _sandbox.REPO / "widgets" / "wall"
PALETTE = HOME_CONF / "digitalis" / "current" / "palette.json"


def pinned() -> bool:
    """Return whether a GL test can run. First start the process again with the wall's GPU pins.

    They allow only the drivers of the GPU of the screens. A shell has no pins, and the other GPU
    must stay asleep.
    """
    if not os.environ.get("WAYLAND_DISPLAY") or not PALETTE.exists():
        return False
    if not os.environ.get("DIGITALIS_PINNED"):
        sys.path.insert(0, str(_sandbox.REPO / "widgets"))
        from common import hw
        env = {**hw.igpu_env(), "DIGITALIS_PINNED": "1", "PYOPENGL_PLATFORM": "egl", "GDK_BACKEND": "wayland"}
        os.execve(sys.executable, [sys.executable, *sys.argv], env)
    return True


def world() -> Path:
    """Make the throwaway XDG folders, and put widgets/ and widgets/wall on the path.

    The Wayland socket can still be found.
    """
    sock = os.environ["WAYLAND_DISPLAY"]
    if not sock.startswith("/"):
        os.environ["WAYLAND_DISPLAY"] = str(Path(os.environ["XDG_RUNTIME_DIR"]) / sock)
    root = _sandbox.sandbox()
    (root / "conf" / "digitalis" / "current").mkdir(parents=True)
    shutil.copy(PALETTE, root / "conf" / "digitalis" / "current" / "palette.json")
    _sandbox.wall_dir()
    sys.path.insert(0, str(_sandbox.REPO / "widgets"))
    return root


def state(root: Path, **kw) -> None:
    (root / "conf" / "digitalis" / "state.json").write_text(json.dumps(kw))


def clip(path: Path, size: str = "640x360", secs: int = 4, fmt: str = "yuv420p") -> Path:
    """A small moving test clip."""
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc2=s={size}:r=60:d={secs}",
                    "-c:v", "libx264", "-preset", "veryfast", "-g", "60", "-pix_fmt", fmt, str(path)], check=True)
    return path


def context():
    import gi
    gi.require_version("Gtk", "4.0")
    gi.require_version("Gdk", "4.0")
    from gi.repository import Gdk, Gtk
    Gtk.init()
    ctx = Gdk.Display.get_default().create_gl_context()
    ctx.set_allowed_apis(Gdk.GLAPI.GL)
    ctx.realize()
    ctx.make_current()
    return ctx


def app(**kw):
    import wall
    a = dict(window=False, snapshot=None, size="320x200", time=None, mode="orange", scene=None, palette=str(wall.PALETTE),
             fps=30, fps_battery=30, fps_audio=60, no_audio=True, no_tag=True, item=None, render=None,
             render_batch=None, frames=1, px=None, fake_audio=None)
    return wall.WallApp(argparse.Namespace(**{**a, **kw}))


class Area:
    """A WallArea's stand-in, one of app.areas.

    late: it draws when the loop comes round to it, as GTK does.
    """

    def __init__(self, app, name: str = "A", size: tuple[int, int] = (320, 200), late: bool = False):
        import media
        import scenes
        from OpenGL import GL
        self.late, self.src = late, 0
        self.app, self.connector, self.monitor, self.size = app, name, None, size
        self.gl = scenes.Scenes("#version 330 core\n", False, app.atlas)
        self.fb = media.Target(size, GL.GL_RGBA8, True, False)
        self.dim = self.dim_from = self.dim_to = app.dim_goal(self)
        self.dim_t0 = self.next_due = 0.0
        self.tag = self.labels = self.prof = None
        self.state, self.draws, self.said, self.drew = "ok", 0, [], None
        self._say = self.said.append
        app.areas.append(self)

    def queue_render(self) -> None:
        if not self.late:
            self.render()
        elif not self.src:
            from gi.repository import GLib
            self.src = GLib.idle_add(self.render)

    def refresh_rate(self) -> float:
        return 0.0

    def shown(self) -> list:
        return []

    def render(self) -> None:
        from OpenGL import GL
        self.src = 0
        w, h = self.size
        GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, self.fb.fbo)
        GL.glViewport(0, 0, w, h)
        scene = self.gl.pick(self.app.view())
        shown, self.drew = self.app.picture(self), None
        try:
            self.gl.frame(self.app, scene, float(w), float(h), w / 2048, self.dim, 1.0)
            self.drew = shown
        except Exception as e:  # noqa: BLE001  (as WallArea.on_render)
            self.app.draw_failed(self, scene, e)
        self.draws += 1

    def keep(self) -> None:
        if self.drew is not None:
            w, h = self.size
            self.gl.keep(self.app, float(w), float(h), w / 2048, self.dim, 1.0)

    def pixels(self):
        import numpy as np
        from OpenGL import GL
        w, h = self.size
        GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, self.fb.fbo)
        return np.frombuffer(bytes(GL.glReadPixels(0, 0, w, h, GL.GL_RGBA, GL.GL_UNSIGNED_BYTE)), np.uint8).astype(int)


def close(app, *areas: Area) -> None:
    """End a test: stop the frames and release everything."""
    app.gen += 1
    if app.media is not None:
        app.media.close()
    for a in areas:
        a.gl.close()


def show(app, item: dict) -> None:
    """Another item on the wall, as state.json and a signal would bring it."""
    app.item = item if item["kind"] != "scene" else None
    app._switch(item["kind"] if item["kind"] != "scene" else item["scene"])


def draw(app, area: Area, n: int = 1, dt: float = 0.0) -> None:
    for _ in range(n):
        if app.media is not None:
            app.media.advance(dt, True)
        area.queue_render()


def until(app, area: Area, secs: float = 8.0, done=None) -> bool:
    """Drawn until the item on show has a frame of its own (or until done())."""
    end = time.monotonic() + secs
    area.gl.media_drew = False
    while time.monotonic() < end:
        draw(app, area, 1, 1 / 60)
        if done() if done else not area.gl.loading() and app.view() in ("feed", "mesh"):
            return True
        time.sleep(1 / 60)
    return False


def loop(done, secs: float = 5.0) -> bool:
    """The GLib loop (the app's own frame chain) until done() or for secs; whether it was done."""
    from gi.repository import GLib
    c, end = GLib.MainContext.default(), time.monotonic() + secs
    while time.monotonic() < end:
        while c.iteration(False):
            pass
        if done():
            return True
        time.sleep(0.002)
    return False
