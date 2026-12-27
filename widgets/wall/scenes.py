"""The GL side of one screen: every scene's programs, and a frame of any of them. No GTK."""
from __future__ import annotations

import math
import sys
import time
from collections.abc import Callable
from typing import TYPE_CHECKING

from OpenGL import GL

import board
import city
import descent
import field
import highway
import scan
from base import MEDIA, PROCEDURAL
from gl import Floats, compile_program, gl_int
from music import Audio
from shaders import ATLAS_COLS, FULLSCREEN_VS, GLYPH_SCENES, GLYPHS, PEAK_ROWS, glyph_scene

if TYPE_CHECKING:
    from wall import WallApp


# Seconds that a playlist's transition waits on the old picture for the next item's first one.
TRANS_WAIT = 2.5


def gl_check(what: str) -> None:
    """Raise if GL has recorded an error since the last check (PyOpenGL's own checks are off)."""
    err = GL.glGetError()
    if err != GL.GL_NO_ERROR:
        raise RuntimeError(f"{what}: GL error 0x{err:04x}")


class Programs:
    def __init__(self, prog):
        self.id = prog
        self.loc: dict[str, int] = {}

    def u(self, name: str) -> int:
        if name not in self.loc:
            self.loc[name] = GL.glGetUniformLocation(self.id, name)
        return self.loc[name]

    def close(self) -> None:
        if self.id:
            GL.glDeleteProgram(self.id)
            self.id = 0


def build_programs(header: str, *pairs) -> list[Programs]:
    """Build a program from each (vertex, fragment) pair: all of them, or none."""
    built = []
    try:
        for vs, fs in pairs:
            built.append(Programs(compile_program(header, vs, fs)))
    except Exception:
        for p in built:
            p.close()
        raise
    return built


class GlyphGrid:
    """The glyph scenes' grids on a screen of w x h px, and where each lies in the cell texture.

    Every cell is a whole number of pixels, so that all glyphs are equally sharp.
    """

    def __init__(self, w: float, h: float, px: float):
        def cell(tall: float) -> tuple[float, float]:
            return max(3.0, float(round(tall * px * 0.62))), max(5.0, float(round(tall * px)))
        self.near, self.far = cell(22.0), cell(14.0)
        # The equaliser: 20 bars, `pitch` letters from one to the next, the last of them a gap.
        bands = Audio.BINS // 2
        self.pitch = float(max(3, min(12, round(w / (21.5 * 15.5 * px)), int((w / 3 + 1) / (bands + 1.4)))))
        wide = max(3, int(w / ((bands + 1.4) * self.pitch - 1.0)))
        self.letter = float(wide), float(round(wide * 1.4))
        self.left = float(int((w - (bands * self.pitch - 1.0) * wide) / 2))
        self.ground, self.horizon, self.full = float(round(0.18 * h)), float(round(0.29 * h)), 0.62 * h
        cols = [int(w / self.near[0]) + 1, int(w / self.far[0]) + 1, int(bands * self.pitch)]
        rows = [int(h / self.near[1]) + 1, int(h / self.far[1]) + 1, int(self.full / self.letter[1]) + 1]
        self.far_row = float(rows[0])
        self.bar_row = self.far_row + rows[1]
        self.land_row = self.bar_row + rows[2] + PEAK_ROWS
        self.size = max(cols), int(self.land_row) + 1


class Scenes:
    """The GL side of one wallpaper window: every scene's programs and the textures they read.

    A scene is built when it is first asked for: seven at once would hold up the first picture. If the
    driver refuses one, another is drawn in its place (FALLBACK). The window's context must be current for every call.
    """

    FALLBACK = ("lidar", "rain", "soundbar")

    def __init__(self, header: str, gles: bool, atlas: tuple[bytes, int, int]):
        self.failed: dict[str, str] = {}
        self.floats = Floats()
        self.hist_rows = None               # Audio.rows at the last copy to the GPU
        self.tex = self.hist_tex = self.cells_tex = self.cells_fbo = self.vao = None
        self.cells_size = None
        # What draws each scene: a list of Programs for a glyph scene, else an object with draw() and
        # close(). None where the driver refused it.
        self.own: dict[str, object | None] = {}
        self.makers: dict[str, Callable[[], object]] = {}       # those not built yet
        # Videos and models (media.MediaGL) are made when one is first drawn here, so a wallpaper
        # with only procedural scenes never loads media.py.
        self.header, self.gles = header, gles
        self.media = None
        self.media_fails: list[float] = []  # when drawing one raised (media_raised)
        # Whether the last draw of a feed or mesh had a frame of its own.
        self.media_drew = False
        self.trans_gl = None                # media.TransitionGL, for a playlist
        self.reel_serial = None             # the last playlist switch seen here
        self.trans_run = None               # (kind, start, length) of a running transition
        self.trans_until = 0.0              # TRANS_WAIT's end
        while GL.glGetError() != GL.GL_NO_ERROR:        # errors left by others
            pass
        try:
            self._textures(atlas, gles)
            # Each glyph scene is (per-cell program, full-screen program). Where a float texture
            # can't be drawn into, it is (None, one program that does both).
            was = gl_int(GL.glGetIntegerv(GL.GL_DRAW_FRAMEBUFFER_BINDING))
            baked = self._cell_target(8, 8)
            GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, was)
            if not baked:
                print("wall: glyph scenes in one pass (no float render target)", file=sys.stderr, flush=True)
            for name, halves in GLYPH_SCENES.items():
                cells_fs, show_fs, one_fs = glyph_scene(*halves)
                self.makers[name] = lambda c=cells_fs, s=show_fs, o=one_fs: (
                    build_programs(header, (FULLSCREEN_VS, c), (FULLSCREEN_VS, s)) if baked
                    else [None, *build_programs(header, (FULLSCREEN_VS, o))])
            self.makers["lidar"] = lambda: scan.CityScan(header, self.vao)
            self.makers["highway"] = lambda: scan.HighwayScan(header, build_programs)
            self.makers["sound-city"] = lambda: city.CityGL(header, self.vao)
            self.makers["sound-highway"] = lambda: highway.HighwayGL(header, build_programs)
            self.makers["descent"] = lambda: descent.DescentGL(header)
            self.makers["signal"] = lambda: board.BoardGL(header)
            self.makers["field"] = lambda: field.FieldGL(header)
        except Exception:
            self.close()
            raise

    def _textures(self, atlas, gles: bool) -> None:
        self.vao = GL.glGenVertexArrays(1)
        data, w, h = atlas
        self.tex = GL.glGenTextures(1)
        GL.glBindTexture(GL.GL_TEXTURE_2D, self.tex)
        GL.glPixelStorei(GL.GL_UNPACK_ALIGNMENT, 1)
        GL.glTexImage2D(GL.GL_TEXTURE_2D, 0, GL.GL_R8, w, h, 0, GL.GL_RED, GL.GL_UNSIGNED_BYTE, data)
        GL.glGenerateMipmap(GL.GL_TEXTURE_2D)
        GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MIN_FILTER, GL.GL_LINEAR_MIPMAP_LINEAR)
        GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MAG_FILTER, GL.GL_LINEAR)
        self.hist_tex = GL.glGenTextures(1)          # for the LiDAR's vertex shader
        GL.glBindTexture(GL.GL_TEXTURE_2D, self.hist_tex)
        GL.glTexImage2D(GL.GL_TEXTURE_2D, 0, GL.GL_RG8, Audio.BINS, Audio.HIST, 0, GL.GL_RG, GL.GL_UNSIGNED_BYTE, None)
        GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MIN_FILTER, GL.GL_LINEAR)
        GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MAG_FILTER, GL.GL_LINEAR)
        GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_WRAP_S, GL.GL_REPEAT)   # the trebles meet behind the car
        GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_WRAP_T, GL.GL_REPEAT)
        if gles:
            # PyOpenGL sets the byte order before an upload. GLES has no such setting and says so.
            while (err := GL.glGetError()) == GL.GL_INVALID_ENUM:
                pass
            if err != GL.GL_NO_ERROR:
                raise RuntimeError(f"textures: GL error 0x{err:04x}")
            return
        GL.glEnable(GL.GL_PROGRAM_POINT_SIZE)
        gl_check("textures")

    def made(self, name: str) -> object | None:
        """Return what draws a scene, built now if nothing has asked for it yet."""
        make = self.makers.pop(name, None)
        if make is None:
            return self.own.get(name)
        # A frame may be under way: what it draws into stays bound.
        fbo, vao = (gl_int(GL.glGetIntegerv(n)) for n in (GL.GL_DRAW_FRAMEBUFFER_BINDING, GL.GL_VERTEX_ARRAY_BINDING))
        self.own[name] = None
        try:
            self.own[name] = make()
        except Exception as e:  # noqa: BLE001  (drivers refuse in many ways)
            self.failed[name] = " ".join(str(e).split())[:400]
            print(f"wall: the {name} scene can't be drawn here: {self.failed[name]}", file=sys.stderr, flush=True)
        GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, fbo)
        GL.glBindVertexArray(vao)
        return self.own[name]

    def ready(self) -> bool:
        """Return whether any scene can be drawn here."""
        return any(self.made(name) is not None for name in (*self.own, *self.makers))

    def pick(self, scene: str) -> str | None:
        """Return the scene to draw for `scene`: itself, or the first that works here."""
        # WallApp.view() names one of the user's own only while that can be drawn.
        return next((s for s in (scene, *self.FALLBACK) if s not in PROCEDURAL or self.made(s) is not None), None)

    def drop(self, scene: str, why: str) -> None:
        """Draw another scene in this one's place from now on, because it failed while drawing."""
        self.failed[scene] = why
        self.own[scene] = None

    def media_raised(self) -> bool:
        """Drop this screen's media side after a feed or mesh raised; the next draw makes a new one.

        Return whether this is the second time within 30 s: the item can't be drawn here.
        """
        now = time.monotonic()
        self.media_fails = [t for t in self.media_fails if now - t < 30.0] + [now]
        self._close_media()
        self.media_drew = False
        return len(self.media_fails) > 1

    def tests_depth(self, app: "WallApp") -> bool:
        """Return whether the next draw tests depth on the screen's own framebuffer.

        An effect with a `depth` pass to the screen does. Until a new item has a picture, the last
        one is still drawn in its own effect, which may test depth too.
        """
        if app.view() in PROCEDURAL:
            return app.view() in ("highway", "sound-highway")
        if app.view() not in MEDIA:
            return any(p.depth and p.target == "screen" for p in app.media.scene.passes)
        look = app.media.look if app.media is not None else None
        return self.loading() or look is None or any(p.depth and p.target == "screen" for p in look.passes)

    def loading(self) -> bool:
        """Return whether the current feed or mesh still has no picture of its own here.

        Then this screen has to go on drawing: a first frame is being decoded, or a model is
        uploaded a few MB with each draw.
        """
        return not (self.media_drew and self.media is not None and self.media.old is None)

    def turning(self) -> bool:
        """Return whether a transition runs here: until frame() has drawn its end, however late."""
        return self.trans_run is not None

    def media_gl(self):
        """Return this screen's media side (media.MediaGL), made when first needed."""
        if self.media is None:
            import media
            self.media = media.MediaGL(self.header, self.gles, self.tex, self.hist_tex)
        return self.media

    def _close_media(self) -> None:
        if self.media is not None:
            try:
                self.media.close()
            except Exception as e:  # noqa: BLE001
                print(f"wall: media clean-up failed: {e}", file=sys.stderr, flush=True)
            self.media = None

    def close(self) -> None:
        """Free every GL object. The context they were made in must be current."""
        self._close_media()
        if self.trans_gl is not None:
            self.trans_gl.close()
            self.trans_gl = None
        for own in self.own.values():
            for part in own if isinstance(own, list) else (own,):
                if part is not None:
                    part.close()
        texs = [t for t in (self.tex, self.hist_tex, self.cells_tex) if t]
        if texs:
            GL.glDeleteTextures(texs)
        if self.cells_fbo:
            GL.glDeleteFramebuffers(1, [self.cells_fbo])
        if self.vao:
            GL.glDeleteVertexArrays(1, [self.vao])
        self.own, self.makers = {}, {}
        self.tex = self.hist_tex = self.cells_tex = self.cells_fbo = self.vao = None

    def _cell_target(self, cw: int, ch: int) -> bool:
        """Bind the texture for the glyph scenes' first pass as the framebuffer, one texel a cell.

        It is made again for a new grid. Return False where floats can't be drawn into (some GLES).
        """
        if self.cells_size == (cw, ch):
            GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, self.cells_fbo)
            return True
        was = gl_int(GL.glGetIntegerv(GL.GL_DRAW_FRAMEBUFFER_BINDING))
        if self.cells_tex is None:
            self.cells_tex = GL.glGenTextures(1)
            self.cells_fbo = GL.glGenFramebuffers(1)
        GL.glActiveTexture(GL.GL_TEXTURE2)
        GL.glBindTexture(GL.GL_TEXTURE_2D, self.cells_tex)
        # 32-bit floats: a glyph's number has to come back exactly, and the levels unrounded.
        GL.glTexImage2D(GL.GL_TEXTURE_2D, 0, GL.GL_RGBA32F, cw, ch, 0, GL.GL_RGBA, GL.GL_FLOAT, None)
        for k, v in ((GL.GL_TEXTURE_MIN_FILTER, GL.GL_NEAREST), (GL.GL_TEXTURE_MAG_FILTER, GL.GL_NEAREST),
                     (GL.GL_TEXTURE_WRAP_S, GL.GL_CLAMP_TO_EDGE), (GL.GL_TEXTURE_WRAP_T, GL.GL_CLAMP_TO_EDGE)):
            GL.glTexParameteri(GL.GL_TEXTURE_2D, k, v)
        GL.glActiveTexture(GL.GL_TEXTURE0)
        GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, self.cells_fbo)
        GL.glFramebufferTexture2D(GL.GL_FRAMEBUFFER, GL.GL_COLOR_ATTACHMENT0, GL.GL_TEXTURE_2D, self.cells_tex, 0)
        if GL.glCheckFramebufferStatus(GL.GL_FRAMEBUFFER) != GL.GL_FRAMEBUFFER_COMPLETE:
            GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, was)
            self.cells_size = None
            return False
        self.cells_size = (cw, ch)
        return True

    # one frame -----------------------------------------------------------------
    def frame(self, app: "WallApp", scene: str, w: float, h: float, px: float, dim: float, show: float) -> None:
        """Draw one frame, through a playlist's transition while one runs.

        The incoming item is drawn into a texture and composited over the picture that keep() took;
        to draw both live would double the cost. The transition waits up to TRANS_WAIT for the item's
        first picture.
        """
        reel = app.reel if app.scene == "reel" else None
        if reel is None and self.trans_gl is not None:      # frees three screen-sized textures (49 MB)
            self.trans_gl.close()
            self.trans_gl = self.trans_run = None
        if reel is not None and self.trans_gl is None and reel.turns():
            import media
            # Built when the playlist starts, not during a switch.
            self.trans_gl = media.TransitionGL(self.header, self.gles)
        now = time.monotonic()
        if reel is not None and reel.serial != self.reel_serial:
            seen, self.reel_serial = self.reel_serial, reel.serial
            kind, length = reel.trans
            self.trans_run, kept = None, self.trans_gl.kept if self.trans_gl is not None else None
            if self.trans_gl is not None:
                self.trans_gl.kept = None
            if seen is not None and kind != "cut" and kept == (int(w), int(h)):
                self.trans_run, self.trans_until = (kind, now, length), now + TRANS_WAIT
        run = self.trans_run
        if run is not None and now - run[1] < run[2]:
            screen = self.trans_gl.begin(int(w), int(h))
            self.draw(app, scene, w, h, px, dim, show)
            if scene in MEDIA and self.loading() and now < self.trans_until:
                run = self.trans_run = (run[0], now, run[2])            # the transition starts with the first picture
            self.trans_gl.composite(screen, run[0], (now - run[1]) / run[2], app, px)
        else:
            self.trans_run = None
            self.draw(app, scene, w, h, px, dim, show)

    def keep(self, app: "WallApp", w: float, h: float, px: float, dim: float, show: float) -> None:
        """Keep the picture on the screen for a transition. Call it before the playlist moves on.

        Nothing has moved since that picture, so it is drawn again. After two steps before a frame,
        the one kept at the first stays: the item between was never seen.
        """
        reel, scene = app.reel, self.pick(app.view())
        if self.trans_gl is None or scene is None or reel is None or reel.serial != self.reel_serial:
            return
        was = gl_int(GL.glGetIntegerv(GL.GL_DRAW_FRAMEBUFFER_BINDING))
        try:
            self.trans_gl.keep(int(w), int(h), self.turning(), lambda: self.frame(app, scene, w, h, px, dim, show))
        finally:
            GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, was)

    def draw(self, app: "WallApp", scene: str, w: float, h: float, px: float, dim: float, show: float) -> None:
        """Draw one frame of `scene`, dimmed by `dim`; `show` is how much of what moves is shown."""
        GL.glBindVertexArray(self.vao)
        GL.glDisable(GL.GL_BLEND)
        # Start every frame from a known state. With depth testing left on by an effect, stale depth
        # would make a full-screen pass fail in some of GTK's buffers.
        GL.glDisable(GL.GL_DEPTH_TEST)
        GL.glDepthMask(GL.GL_TRUE)
        own = self.made(scene) if scene in PROCEDURAL else None
        if scene not in GLYPH_SCENES:               # the others read the sound's history
            GL.glActiveTexture(GL.GL_TEXTURE1)
            GL.glBindTexture(GL.GL_TEXTURE_2D, self.hist_tex)
            self._upload_hist(app.audio)
            GL.glActiveTexture(GL.GL_TEXTURE0)
        if scene in ("lidar", "sound-city"):
            own.draw(app, w, h, px, dim, show)
        elif scene in ("highway", "sound-highway"):
            own.draw(app, w, h, px, dim, self.vao, self.tex)
        elif scene == "descent":
            own.draw(w, h, px, dim, app.clock(), {k: app.col[k] for k in descent.COLOURS}, app.cmap, app.worlds[scene], show)
        elif scene == "signal":
            own.draw(w, h, dim, {k: app.col[k] for k in board.COLOURS}, app.audio_frame, board.view(app.t, app.ego_z, w / h), self.tex)
        elif scene == "field":
            own.draw(w, h, px, dim, show, app.col, app.audio_frame, app.worlds[scene])
        elif scene in GLYPH_SCENES:
            self._glyphs(app, scene, w, h, px, dim, show)
        elif scene in MEDIA:
            self.media_gl()
            self.media_drew = self.media.draw(app, w, h, px, dim, show)
            if not self.media_drew:
                # The item has no picture yet, so keep drawing the wallpaper before it.
                behind = self.pick(app.behind) if app.behind in PROCEDURAL else None
                if behind is not None and behind not in MEDIA:
                    self.draw(app, behind, w, h, px, dim, show)
                else:
                    GL.glClearColor(*(c * dim for c in app.col["uBg"]), 1.0)
                    GL.glClear(GL.GL_COLOR_BUFFER_BIT)
        elif not self.media_gl().scene(app, w, h, px, dim, show):       # the user's own
            instead = self.pick("rain")
            if instead is not None:
                self.draw(app, instead, w, h, px, dim, show)
            return
        if scene in MEDIA or app.media is None:
            return
        if self.media is not None and (app.media.source is None or app.media.error):
            self.media.rest()                   # no feed or mesh is shown: free the last one's memory
        if app.media.scene_over.mix and scene in PROCEDURAL:            # the user's own has them already
            # The scene's layers, from the item or state.json, go over what was just drawn.
            GL.glDisable(GL.GL_DEPTH_TEST)
            self.media_gl().layers_over(app, scene, w, h, px, dim, show)
            GL.glBindVertexArray(self.vao)

    def _colors(self, app: "WallApp", prog: Programs, names) -> None:
        for n in names:
            GL.glUniform3f(prog.u(n), *app.col[n])

    def _audio(self, f: dict, prog: Programs) -> None:
        F = self.floats
        GL.glUniform1fv(prog.u("uBands"), Audio.BINS, F(f["bins"]))
        if "eq" in f:
            GL.glUniform1fv(prog.u("uEq"), Audio.BINS, F(f["eq"]))
        if "bar" in f:
            n = len(f["bar"])
            GL.glUniform1fv(prog.u("uBar"), n, F(f["bar"]))
            GL.glUniform1fv(prog.u("uCap"), n, F(f["cap"]))
            GL.glUniform1fv(prog.u("uFall"), n, F(f["fall"]))
            GL.glUniform2fv(prog.u("uSplash"), n, F(f["splash"]))
        if "rlv" in f:
            n = len(f["rlv"])
            GL.glUniform1fv(prog.u("uLv"), n, F(f["rlv"]))
            GL.glUniform1fv(prog.u("uRF"), n, F(f["rflow"]))
            GL.glUniform1fv(prog.u("uPulse"), n, F(f["rpulse"]))
            GL.glUniform1f(prog.u("uSeed"), f["rseed"])
        GL.glUniform1i(prog.u("uHist"), 1)
        GL.glUniform1f(prog.u("uHistHead"), float(f["head"]))
        GL.glUniform1f(prog.u("uMusic"), f["music"])
        GL.glUniform1f(prog.u("uBass"), f["bass"])
        GL.glUniform1f(prog.u("uHigh"), f["high"])
        GL.glUniform4f(prog.u("uKickAge"), *f["ages"])
        GL.glUniform4f(prog.u("uKickAmp"), *f["amps"])

    def _glyphs(self, app: "WallApp", scene: str, w: float, h: float, px: float, dim: float, shown: float) -> None:
        cells, show = self.own[scene]
        vp = GL.glGetIntegerv(GL.GL_VIEWPORT)
        g = GlyphGrid(w, h, px)

        def grid(p: Programs) -> None:              # what both passes need
            GL.glUniform2f(p.u("uRes"), w, h)       # the screen's size, in both
            GL.glUniform1f(p.u("uPx"), px)
            GL.glUniform1f(p.u("uTime"), app.clock())
            GL.glUniform2f(p.u("uCell"), *g.near)
            GL.glUniform2f(p.u("uFar"), *g.far)
            GL.glUniform1f(p.u("uFarRow"), g.far_row)
            if scene == "soundbar":
                GL.glUniform4f(p.u("uBars"), g.left, g.ground, *g.letter)
                GL.glUniform4f(p.u("uBarN"), g.pitch, g.bar_row, g.land_row, g.full)
                GL.glUniform1f(p.u("uHorizon"), g.horizon)
            GL.glUniform1f(p.u("uFlow"), app.flow)
            GL.glUniform1f(p.u("uGlyphs"), float(len(GLYPHS)))
            self._audio(app.audio_frame, p)
        if cells:
            # First the cells, one texel each. Then the picture, in GTK's framebuffer again.
            target = gl_int(GL.glGetIntegerv(GL.GL_DRAW_FRAMEBUFFER_BINDING))
            if self._cell_target(*g.size):
                GL.glViewport(0, 0, *g.size)
                GL.glUseProgram(cells.id)
                grid(cells)
                GL.glDrawArrays(GL.GL_TRIANGLES, 0, 3)
            GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, target)
            GL.glViewport(int(vp[0]), int(vp[1]), int(vp[2]), int(vp[3]))
        GL.glUseProgram(show.id)
        grid(show)
        if cells:
            GL.glActiveTexture(GL.GL_TEXTURE2)
            GL.glBindTexture(GL.GL_TEXTURE_2D, self.cells_tex)
            GL.glUniform1i(show.u("uCells"), 2)
        GL.glUniform1f(show.u("uDim"), dim)
        GL.glUniform1f(show.u("uShow"), shown)
        GL.glUniform2f(show.u("uAtlasGrid"), float(ATLAS_COLS), float(math.ceil(len(GLYPHS) / ATLAS_COLS)))
        self._colors(app, show, ("uBg", "uBg2", "uGlyph", "uHead"))
        GL.glActiveTexture(GL.GL_TEXTURE0)
        GL.glBindTexture(GL.GL_TEXTURE_2D, self.tex)
        GL.glUniform1i(show.u("uAtlas"), 0)
        GL.glDrawArrays(GL.GL_TRIANGLES, 0, 3)

    def _upload_hist(self, audio: Audio) -> None:
        """Copy the rows that the audio history has gained since the last frame, not all 20 KB.

        That is one or two at 60 fps, in two pieces where the ring wraps, and all after a gap.
        """
        n = audio.rows - self.hist_rows if self.hist_rows is not None else audio.HIST
        self.hist_rows = audio.rows
        if n <= 0:
            return
        if n >= audio.HIST:
            spans = [(0, audio.HIST)]
        else:
            first = (audio.head - n + 1) % audio.HIST
            spans = ([(first, n)] if first + n <= audio.HIST
                     else [(first, audio.HIST - first), (0, first + n - audio.HIST)])
        rb = audio.BINS * 2
        for y, k in spans:
            GL.glTexSubImage2D(GL.GL_TEXTURE_2D, 0, 0, y, audio.BINS, k, GL.GL_RG, GL.GL_UNSIGNED_BYTE,
                               bytes(audio.hist[y * rb:(y + k) * rb]))
