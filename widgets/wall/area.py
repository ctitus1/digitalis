"""One screen's window onto the wallpaper: GTK's side of it.

WallArea draws the scenes (scenes.py), as far as possible straight into the window's buffer.
Design: docs/decisions/0032-drawing-past-gtk.md
"""
from __future__ import annotations

import collections
import ctypes
import functools
import sys
import time
from typing import TYPE_CHECKING

import cairo
import gi
from gi.repository import Gdk, GLib, Graphene, Gsk, Gtk
from OpenGL import GL

from base import MEDIA
from gl import gl_int
from pace import Spare
from scenes import Scenes

from common import hw

gi.require_foreign("cairo")

if TYPE_CHECKING:
    from wall import WallApp


class NativePixels(Gtk.Widget):
    """Lay out the wallpaper's area so that it draws one pixel for each pixel of the screen.

    GTK sizes a framebuffer by its whole-number scale: 2 on a 1.25 desktop, 2.6 times the pixels.
    So the child is laid out k = 2 / 1.25 times smaller and drawn k times larger. If GTK ever sizes
    it by the fractional scale, WallArea measures that (buf_scale) and k becomes 1.

    A new surface learns its fractional scale only after its first frame. If the compositor offers
    fractional scales, the monitor's scale stands in for it.
    """

    def __init__(self, child: Gtk.Widget):
        super().__init__()
        self.child = child
        self.watched = None
        self.buf_scale = None           # the measured scale, if not GTK's whole number
        self.fractional = False         # whether GTK draws by a fractional scale here
        child.set_parent(self)
        self.connect("realize", self._on_realize)

    def buffer_scale(self) -> float:
        return self.buf_scale or float(self.get_scale_factor())

    def k(self) -> float:
        native = self.get_native()
        surface = native.get_surface() if native else None
        scale = surface.get_scale() if surface else 0.0
        monitor = getattr(self.child, "monitor", None)
        if self.fractional and monitor is not None and scale == round(scale):
            want = monitor.get_scale()                  # the surface still has its whole-number scale
            if want > 0 and want != round(want):
                scale = want
        return self.buffer_scale() / scale if scale > 0 else 1.0

    def _on_realize(self, _w) -> None:
        surface = self.get_native().get_surface()
        if surface is not self.watched:                 # the fractional scale often comes after the map
            self.watched = surface
            surface.connect("notify::scale", lambda *_: self.queue_allocate())
        try:
            gi.require_version("GdkWayland", "4.0")
            from gi.repository import GdkWayland
            display = self.get_display()
            self.fractional = (isinstance(display, GdkWayland.WaylandDisplay) and hasattr(Gdk.Monitor, "get_scale")
                               and display.query_registry("wp_fractional_scale_manager_v1"))
        except (ValueError, ImportError, AttributeError):
            self.fractional = False

    def do_measure(self, orientation, for_size):
        return 0, 0, -1, -1

    def do_size_allocate(self, width: int, height: int, baseline: int) -> None:
        k = self.k()
        self.child.allocate(max(1, round(width / k)), max(1, round(height / k)), -1,
                            Gsk.Transform().scale(k, k))

    def do_snapshot(self, snapshot) -> None:
        self.snapshot_child(self.child, snapshot)

    def do_dispose(self) -> None:
        if self.child is not None:
            self.child.unparent()
            self.child = None


class WallWindow(Gtk.Window):
    """A screen's wallpaper window, filled by one WallArea.

    While the area draws straight into the window's buffer, GTK has no picture of it. When GTK
    repaints for a reason of its own (a new theme), the area draws a new frame for it. The last
    frame that GTK was given may be minutes old.
    """

    area: WallArea | None = None

    def do_snapshot(self, snapshot) -> None:
        if self.area is not None and self.area.through:
            self.area.wanted = True
            self.area.append_to(snapshot, self.get_width(), self.get_height())
        else:
            Gtk.Window.do_snapshot(self, snapshot)


class WallArea(Gtk.Widget):
    """One screen's wallpaper: the app's scene, at this screen's own rate and dim.

    _paint() draws straight into the window's buffer, past GTK. That buffer has no depth, so scenes
    that test depth are drawn into a texture and copied. Where GTK has to draw (see
    _can_go_through and WallWindow), append_to() draws into one of a few textures and hands it over.

    A frame is drawn only when queue_render() asks for one; any other snapshot shows the last again.
    A GtkGLArea isn't used, because GTK 4.22 fills its buffer about 8 times slower than a texture.
    Its method names are kept. Design: docs/decisions/0032-drawing-past-gtk.md
    """

    def __init__(self, app: "WallApp", monitor, gles: bool = False):
        super().__init__()
        self.app = app
        self.monitor = monitor
        self.gles = gles                    # desktop GL failed here (see on_realize)
        self.connector = monitor.get_connector() if monitor is not None else None   # Hyprland's name for the screen
        self.gl: Scenes | None = None
        self.state = "new"                  # "ok" once realized and able to draw, or "failed"
        # The corner tag: its key and value, its window over this one, and the widget that dims with
        # the picture (WallApp._ease).
        self.labels: tuple[Gtk.Label, Gtk.Label] | None = None
        self.tag_win: Gtk.Window | None = None
        self.tag: Gtk.Widget | None = None
        self.dim = app.dim_goal(self)
        # The dim's start, end and start time (WallApp._ease).
        self.dim_from = self.dim_to = self.dim
        self.dim_t0 = 0.0
        self.next_due = 0.0                 # at this screen's own rate (WallApp._tick)
        self.frames = 0
        # Pairs of GTK's frame number and the time that frame was started.
        self.asked: collections.deque[tuple[int, float]] = collections.deque(maxlen=16)
        self.said: set[str] = set()         # what it has logged, each once
        self.covered = 0.0                  # how much WallApp._come_tick still hides, 0 to 1
        self.prof = None                    # the bench's timing of a scene (media.Profiler)
        self.painting: tuple | None = None  # (frame clock, handler of its paint)
        self.ctx: Gdk.GLContext | None = None
        self.error: GLib.Error | None = None
        self.apis = None                    # from set_allowed_apis, for do_realize
        self.bufs: list[dict] = []          # {"tex", "fbo", "size", "free", "sync", "ctx", "orphan"}
        self.depth: tuple[int, tuple] | None = None     # (renderbuffer, size), shared by the textures
        self.last: tuple | None = None      # (the GdkTexture shown last, its logical size)
        self.wanted = True                  # whether queue_render asked for a frame
        self.through = False                # frames go straight into the window (_paint)
        # They never can: a plain window has the tag in it, or GTK refused.
        self.no_through = monitor is None
        # What the last picture was of (WallApp.picture), None if it failed.
        self.drew: tuple | None = None

    @property
    def holder(self) -> NativePixels | None:
        """The parent. If it were stored, the two would keep each other after their screen went.

        The parent's GTK side holds this widget, and Python's garbage collector can't see that.
        """
        parent = self.get_parent()
        return parent if isinstance(parent, NativePixels) else None

    # the names a GtkGLArea has ----------------------------------------------
    def set_allowed_apis(self, apis) -> None:
        self.apis = apis

    def get_context(self) -> Gdk.GLContext | None:
        return self.ctx

    def get_error(self) -> GLib.Error | None:
        return self.error

    def make_current(self) -> None:
        if self.ctx is not None:
            self.ctx.make_current()

    def queue_render(self) -> None:
        self.wanted = True
        self.through = self._can_go_through()
        if self.through:
            self.get_frame_clock().request_phase(Gdk.FrameClockPhase.PAINT)
        else:
            self.queue_draw()
            # Mark the window too. If WallWindow painted without its widgets, they are still marked
            # as to be drawn, and marking one again goes no further up.
            if self.get_native() is not None:
                self.get_native().queue_draw()

    def _can_go_through(self) -> bool:
        """Return whether the next frame can go into the window's buffer.

        Not the first few: GTK's own paint maps the window, and its scale comes after that. Not
        while the window fades in or out under a cover either.
        """
        return not (self.no_through or self.frames < 4 or self.app.leaving is not None or self.covered
                    or self.gl is None or self.ctx is None or self.get_frame_clock() is None)

    def _paint(self, _clock) -> None:
        """Draw the frame asked for into the window's buffer, after GTK's own paint."""
        if not (self.through and self.wanted):
            return
        self.wanted = False
        surface = self.get_native().get_surface()
        w, h, scale = surface.get_width(), surface.get_height(), surface.get_scale()
        whole = cairo.Region(cairo.RectangleInt(0, 0, w, h))
        try:
            self.ctx.begin_frame(whole)
            # GTK clears the opaque region as such a frame begins. Without it, Hyprland blends the
            # whole window over a background that it could have left out.
            surface.set_opaque_region(whole)
        except Exception as e:  # noqa: BLE001  (GTK can always draw it instead)
            self._say(f"can't draw into the window itself: {e}")
            self.no_through = True
            self.queue_render()
            return
        try:
            self.ctx.make_current()
            size = (round(w * scale), round(h * scale))
            b = self._buffer(size) if self.gl.tests_depth(self.app) else None
            GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, b["fbo"] if b else 0)
            GL.glViewport(0, 0, *size)
            self.on_render(self, self.ctx)
            if b:
                GL.glBindFramebuffer(GL.GL_DRAW_FRAMEBUFFER, 0)
                GL.glBlitFramebuffer(0, 0, *size, 0, 0, *size, GL.GL_COLOR_BUFFER_BIT, GL.GL_NEAREST)
                b["free"] = True
            if len(self.bufs) > bool(b):
                self._let_go(b)
        finally:
            self.ctx.end_frame()

    # when its frames were shown (WallApp._tick, pace.py) ------------------------
    def refresh_rate(self) -> float:
        """Return the screen's refresh rate in Hz, 0 if unknown."""
        return self.monitor.get_refresh_rate() / 1000 if self.monitor is not None else 0.0

    def shown(self) -> list[tuple[float, float]]:
        """Return (started, shown) for the frames whose time on the screen is known, in monotonic s.

        GTK keeps the times of the last 16 frames. The compositor reports about one in 15 before GTK
        stops listening.
        """
        out, clock = [], self.get_frame_clock()
        if clock is None:
            self.asked.clear()
            return out
        n = clock.get_frame_counter()
        while self.asked and self.asked[0][0] <= n - 8:
            k, begun = self.asked.popleft()
            t = clock.get_timings(k)
            at = t.get_presentation_time() if t is not None else 0
            if at:
                out.append((begun, at / 1e6))
        return out

    def do_realize(self) -> None:
        Gtk.Widget.do_realize(self)
        try:
            ctx = self.get_native().get_surface().create_gl_context()
            if self.apis is not None:
                ctx.set_allowed_apis(self.apis)
            ctx.realize()
            self.ctx, self.error = ctx, None
        except GLib.Error as e:
            self.ctx, self.error = None, e
        clock = self.get_frame_clock()
        if clock is not None:
            self.painting = (clock, clock.connect("paint", self._paint))
        self.on_realize(self)

    def do_unrealize(self) -> None:
        if self.painting is not None:
            self.painting[0].disconnect(self.painting[1])
            self.painting = None
        self.on_unrealize(self)
        if self.ctx is not None:
            self.ctx.make_current()
            for b in self.bufs:
                if b["free"]:
                    self._free(b)
                else:
                    b["orphan"] = True          # GTK still shows it: freed in _released
            if self.depth is not None:
                GL.glDeleteRenderbuffers(1, [self.depth[0]])
            Gdk.GLContext.clear_current()
            # The window's surface holds on to the context until GTK destroys it, right after this.
            GLib.idle_add(lambda _ctx: GLib.SOURCE_REMOVE, self.ctx)
        self.bufs, self.depth, self.last, self.ctx = [], None, None, None
        Gtk.Widget.do_unrealize(self)

    # its textures --------------------------------------------------------------
    def _buffer(self, size: tuple[int, int]) -> dict:
        """Return a free texture of `size` (a new one if GTK holds them all), with FBO and depth."""
        for b in [b for b in self.bufs if b["free"] and b["size"] != size]:     # a monitor changed
            self._free(b)
            self.bufs.remove(b)
        for b in self.bufs:
            if b["free"]:
                b["free"] = False
                if b["sync"] is not None:
                    GL.glDeleteSync(b["sync"])
                    b["sync"] = None
                return b
        if self.depth is None or self.depth[1] != size:
            if self.depth is not None:
                GL.glDeleteRenderbuffers(1, [self.depth[0]])
            rb = GL.glGenRenderbuffers(1)
            GL.glBindRenderbuffer(GL.GL_RENDERBUFFER, rb)
            GL.glRenderbufferStorage(GL.GL_RENDERBUFFER, GL.GL_DEPTH_COMPONENT24, size[0], size[1])
            GL.glBindRenderbuffer(GL.GL_RENDERBUFFER, 0)
            self.depth = (rb, size)
        tex = GL.glGenTextures(1)
        GL.glBindTexture(GL.GL_TEXTURE_2D, tex)
        GL.glTexStorage2D(GL.GL_TEXTURE_2D, 1, GL.GL_RGBA8, size[0], size[1])
        GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MIN_FILTER, GL.GL_LINEAR)
        GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MAG_FILTER, GL.GL_LINEAR)
        GL.glBindTexture(GL.GL_TEXTURE_2D, 0)
        fbo = GL.glGenFramebuffers(1)
        GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, fbo)
        GL.glFramebufferTexture2D(GL.GL_FRAMEBUFFER, GL.GL_COLOR_ATTACHMENT0, GL.GL_TEXTURE_2D, tex, 0)
        GL.glFramebufferRenderbuffer(GL.GL_FRAMEBUFFER, GL.GL_DEPTH_ATTACHMENT, GL.GL_RENDERBUFFER, self.depth[0])
        b = {"tex": tex, "fbo": fbo, "size": size, "free": False, "sync": None, "ctx": self.ctx, "orphan": False}
        self.bufs.append(b)
        if len(self.bufs) > 4:
            self._say(f"{len(self.bufs)} frames held by GTK at once")
        return b

    @staticmethod
    def _free(b: dict) -> None:
        if b["sync"] is not None:
            GL.glDeleteSync(b["sync"])
            b["sync"] = None
        GL.glDeleteFramebuffers(1, [b["fbo"]])
        GL.glDeleteTextures([b["tex"]])

    def _let_go(self, but: dict | None) -> None:
        """Free the textures that GTK was given, now that frames go past it.

        Each is 16 MB at 2560x1600. `but` is the one still drawn into; without it the depth buffer
        goes too. _released() frees what GTK still holds.
        """
        self.last = None
        for b in self.bufs:
            if b["free"] and b is not but:
                self._free(b)
            b["orphan"] = not b["free"]
        self.bufs = [but] if but else []
        if but is None and self.depth is not None:
            GL.glDeleteRenderbuffers(1, [self.depth[0]])
            self.depth = None

    def _released(self, b: dict, *_args) -> None:
        """Take back a texture that GTK has released: draw into it again, or free it if orphaned."""
        b["free"] = True
        if b["orphan"]:
            try:
                b["ctx"].make_current()
                self._free(b)
            except Exception as e:  # noqa: BLE001  (a texture left at exit is not worth a crash)
                self._say(f"freeing a frame: {e}")

    def do_snapshot(self, snapshot) -> None:
        self.append_to(snapshot, self.get_width(), self.get_height())

    def append_to(self, snapshot, across: float, down: float) -> None:
        """Give GTK the frame asked for, or the last one again, to draw at `across` x `down`."""
        w, h = self.get_width(), self.get_height()
        if self.ctx is None or w <= 0 or h <= 0:
            return
        if self.wanted or self.last is None or self.last[1] != (w, h):
            self.wanted = False
            scale = self.holder.buffer_scale() if self.holder is not None else float(self.get_scale_factor())
            size = (max(1, round(w * scale)), max(1, round(h * scale)))
            self.ctx.make_current()
            b = self._buffer(size)
            GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, b["fbo"])
            GL.glViewport(0, 0, size[0], size[1])
            self.on_render(self, self.ctx)
            b["sync"] = GL.glFenceSync(GL.GL_SYNC_GPU_COMMANDS_COMPLETE, 0)
            GL.glFlush()
            GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, 0)
            tb = Gdk.GLTextureBuilder()
            tb.set_context(self.ctx)
            tb.set_id(int(b["tex"]))
            tb.set_width(size[0])
            tb.set_height(size[1])
            tb.set_format(Gdk.MemoryFormat.R8G8B8A8_PREMULTIPLIED)
            tb.set_sync(ctypes.cast(b["sync"], ctypes.c_void_p).value)
            # The 1 is a token: GTK demands non-NULL data with a release callback.
            self.last = (tb.build(functools.partial(self._released, b), 1), (w, h))
        snapshot.save()
        snapshot.translate(Graphene.Point().init(0, down))
        snapshot.scale(1, -1)                           # GL's rows run bottom-up
        snapshot.append_texture(self.last[0], Graphene.Rect().init(0, 0, across, down))
        snapshot.restore()

    def _say(self, msg: str) -> None:
        if msg not in self.said:
            self.said.add(msg)
            print(f"wall: {msg}", file=sys.stderr, flush=True)

    def on_realize(self, _area) -> None:
        self.make_current()
        err = self.get_error()
        if err:
            self._say(f"{'GLES' if self.gles else 'GL'} context error: {getattr(err, 'message', err)}")
            if not self.gles:                           # the driver may have GLES only: try that
                GLib.idle_add(self.app.retry_gles, self)
                return
            self.state = "failed"
            self.app.area_ready()
            return
        ctx = self.get_context()
        gles = ctx.get_use_es() if ctx else False
        major, minor = ctx.get_version() if ctx else (0, 0)
        self._say(f"{'OpenGL ES' if gles else 'OpenGL'} {major}.{minor}")
        renderer = (GL.glGetString(GL.GL_RENDERER) or b"").decode(errors="replace")
        if hw.note_driver(renderer):
            self._say(f"no graphics driver, so the processor draws ({renderer})")
            self.app.spare = self.app.spare or Spare()
        header = ("#version 300 es\nprecision highp float;\nprecision highp int;\nprecision highp sampler2D;\n"
                  if gles else "#version 330 core\n")
        try:
            self.gl = Scenes(header, gles, self.app.atlas)
            self.gl.pick(self.app.view())           # built here, not in the first frame
        except Exception as e:  # noqa: BLE001
            self._say(f"GL setup failed: {e}")
            self.gl = None
        self.state = "ok" if self.gl and self.gl.ready() else "failed"
        self.app.area_ready()

    def on_unrealize(self, _area) -> None:
        """Free this window's GL objects in its own context.

        GTK 4 shares its contexts with the display's, so they would outlive the window: one set for
        each dock and undock.
        """
        if self.gl is None:
            return
        self.make_current()
        if self.get_error() is None:
            try:
                self.gl.close()
            except Exception as e:  # noqa: BLE001
                self._say(f"GL clean-up failed: {e}")
        self.gl = None

    def _target(self) -> str:
        """Return the format and samples of the framebuffer, for the log."""
        if self.through:
            return "; into the window"
        try:
            v = ctypes.c_int(0)
            GL.glGetFramebufferAttachmentParameteriv(GL.GL_FRAMEBUFFER, GL.GL_COLOR_ATTACHMENT0,
                                                     GL.GL_FRAMEBUFFER_ATTACHMENT_OBJECT_TYPE, ctypes.byref(v))
            kind = {GL.GL_TEXTURE: "texture", GL.GL_RENDERBUFFER: "renderbuffer"}.get(v.value, hex(v.value))
            GL.glGetFramebufferAttachmentParameteriv(GL.GL_FRAMEBUFFER, GL.GL_COLOR_ATTACHMENT0,
                                                     GL.GL_FRAMEBUFFER_ATTACHMENT_RED_SIZE, ctypes.byref(v))
            return f"; into a {kind} of {v.value}-bit channels, {gl_int(GL.glGetIntegerv(GL.GL_SAMPLES))} samples"
        except Exception as e:  # noqa: BLE001  (a log line only)
            return f"; (its target unknown: {e})"

    def _clear(self, dim: float) -> None:
        GL.glClearColor(*(c * dim for c in self.app.col["uBg"]), 1.0)
        GL.glClear(GL.GL_COLOR_BUFFER_BIT | GL.GL_DEPTH_BUFFER_BIT)

    def _buffer_scale(self, w: float) -> None:
        """Follow the framebuffer scale that GTK really uses, if it isn't its whole number.

        NativePixels counts on that number. With another, the wallpaper would be drawn too small
        (62 % at 1.25) and stretched.
        """
        lw = self.get_width()
        if lw <= 0 or self.holder is None:
            return
        measured = w / lw
        if abs(measured - self.holder.buffer_scale()) > 0.02:
            self._say(f"GTK draws this GL area at {measured:g}x, not {self.holder.buffer_scale():g}x: following it")
            self.holder.buf_scale = measured
            self.holder.queue_allocate()

    def keep(self) -> None:
        """Draw the picture once more into a texture, for a playlist's transition to start from.

        A picture that went straight into the window can't be read back.
        """
        if self.gl is None or self.ctx is None or self.drew is None:
            return
        self.make_current()
        a = self.app
        try:
            self.gl.keep(a, *self.vp_seen, self.px, self.dim, a.fade * a.fade * (3.0 - 2.0 * a.fade))
        except Exception as e:  # noqa: BLE001  (the next item then comes with a cut)
            self._say(f"no transition: {e}")

    def on_render(self, _area, _ctx) -> bool:
        a = self.app
        vp = GL.glGetIntegerv(GL.GL_VIEWPORT)
        w, h = float(vp[2]), float(vp[3])
        # Screen pixels for each logical pixel (1.25 here). Sizes in the shaders are logical, like
        # GTK's.
        native = self.get_native()
        native_w = native.get_width() if native else 0
        px = self.px = w / native_w if native_w > 0 else float(self.get_scale_factor())
        if (w, h) != getattr(self, "vp_seen", None):         # log the pixels drawn for each frame
            self.vp_seen = (w, h)
            print(f"wall: drawing {w:.0f}×{h:.0f} px ({px:g} a logical px; surface scale "
                  f"{native.get_surface().get_scale():g}){self._target()}", file=sys.stderr, flush=True)
        self._buffer_scale(w)
        clock = self.get_frame_clock()
        if clock is not None:
            self.asked.append((clock.get_frame_counter(), a.begun))
        dim = self.dim
        shown, self.drew = a.picture(self), None
        scene = self.gl.pick(a.view()) if self.gl else None
        prof = None
        if scene is not None and scene not in MEDIA and time.monotonic() < a.prof_until and not self.gles:
            import media
            prof = self.prof = self.prof or media.Profiler(False)
            prof.begin(scene)
            media.first_touch(prof)
        elif self.prof is not None and not a.bench_replies:
            self.prof.close()
            self.prof = None
        if scene is None:
            self._clear(dim)
        else:
            try:
                self.gl.frame(a, scene, w, h, px, dim, a.fade * a.fade * (3.0 - 2.0 * a.fade))
                self.drew = shown
            except Exception as e:  # noqa: BLE001  (draw_failed logs it and decides what comes next)
                a.draw_failed(self, scene, e)
                self._clear(dim)
        if prof is not None:
            prof.mark("scene")
            prof.end()
        self.frames += 1
        if a.args.snapshot and scene in MEDIA and not a.media_ready():
            # Wait for a video's first frame or a mesh's upload, then two more frames.
            self.frames = 0
        if a.args.snapshot and self.frames >= 2:
            iw, ih = int(w), int(h)
            pxl = GL.glReadPixels(0, 0, iw, ih, GL.GL_RGBA, GL.GL_UNSIGNED_BYTE)
            from PIL import Image
            Image.frombytes("RGBA", (iw, ih), pxl).transpose(Image.FLIP_TOP_BOTTOM).convert("RGB").save(a.args.snapshot)
            print("snapshot", a.args.snapshot, iw, ih)
            GLib.idle_add(a.quit)
        return True
