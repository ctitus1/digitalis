"""The wallpaper without a window.

--render and --render-batch make pictures for the manager's thumbnails and the tests.
--compile-looks compiles every effect for tools/check, and --compile-own those of the user's own.
"""
from __future__ import annotations

import argparse
import functools
import json
import math
import os
import re
import sys
import time
from pathlib import Path

from gi.repository import Gdk, GLib, Gtk
from OpenGL import GL

import board
from base import MEDIA, PROCEDURAL
from gl import compile_program
from music import fake_audio
from scenes import Scenes


REPO = Path(__file__).resolve().parents[2]
# What Hyprland gives a screen effect: a picture's corner and where it is in the picture.
SCREEN_VS = """in vec2 pos;
in vec2 texcoord;
out vec2 v_texcoord;
void main() { gl_Position = vec4(pos, 0.0, 1.0); v_texcoord = texcoord; }
"""


def render(args, WallApp) -> int:
    """Render frames of an item side by side into a PNG (--render, --render-batch).

    Nothing is shown: this uses GTK's display connection and a GL context without a surface. The
    driver and the GPU are the live wallpaper's (widget_env chooses them).

    Args:
        WallApp: The class in wall.py. That runs as __main__, so an import would start it again.
    """
    from PIL import Image
    Gtk.init()
    display = Gdk.Display.get_default()
    if display is None:
        print("wall.py: Previews need a display, and there is none here.", file=sys.stderr)
        return 1
    ctx = display.create_gl_context()
    ctx.set_allowed_apis(Gdk.GLAPI.GL)
    ctx.realize()
    ctx.make_current()
    jobs = [{"item": args.item, "out": args.render, "size": args.size, "frames": args.frames, "fps": args.fps,
             "mode": args.mode, "time": args.time, "scene": args.scene, "fake_audio": args.fake_audio, "px": args.px}]
    if args.render_batch:
        try:
            jobs = json.loads(Path(args.render_batch).read_text())
        except (OSError, ValueError) as e:
            print(f"wall.py: The batch file couldn't be read.\n  {args.render_batch}: {e}", file=sys.stderr)
            return 1
    scenes = None
    failed = 0
    fbo = tex = rb = 0
    fsize = None
    for job in jobs:
        a = argparse.Namespace(**vars(args))
        item = job.get("item")
        a.item = item if isinstance(item, str) or item is None else json.dumps(item)
        a.render = job.get("out")
        a.size = job.get("size") or args.size
        a.mode, a.time, a.scene = job.get("mode"), job.get("time"), job.get("scene")
        a.fps, a.frames = float(job.get("fps") or args.fps), int(job.get("frames") or 1)
        a.fake_audio, a.px = job.get("fake_audio"), job.get("px")
        try:
            w, h = (int(x) for x in a.size.split("x"))
            app = WallApp(a)
            if scenes is None:
                scenes = Scenes("#version 330 core\n", False, app.atlas)
            if (w, h) != fsize:
                if fbo:
                    GL.glDeleteFramebuffers(1, [fbo])
                    GL.glDeleteTextures([tex])
                    GL.glDeleteRenderbuffers(1, [rb])
                tex = GL.glGenTextures(1)
                GL.glBindTexture(GL.GL_TEXTURE_2D, tex)
                GL.glTexImage2D(GL.GL_TEXTURE_2D, 0, GL.GL_RGBA8, w, h, 0, GL.GL_RGBA, GL.GL_UNSIGNED_BYTE, None)
                rb = GL.glGenRenderbuffers(1)
                GL.glBindRenderbuffer(GL.GL_RENDERBUFFER, rb)
                GL.glRenderbufferStorage(GL.GL_RENDERBUFFER, GL.GL_DEPTH_COMPONENT24, w, h)
                fbo = GL.glGenFramebuffers(1)
                GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, fbo)
                GL.glFramebufferTexture2D(GL.GL_FRAMEBUFFER, GL.GL_COLOR_ATTACHMENT0, GL.GL_TEXTURE_2D, tex, 0)
                GL.glFramebufferRenderbuffer(GL.GL_FRAMEBUFFER, GL.GL_DEPTH_ATTACHMENT, GL.GL_RENDERBUFFER, rb)
                fsize = (w, h)
            if scenes.media is not None:    # drop the effect's state from the last job
                scenes.media.runner.forget()
            GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, fbo)
            GL.glViewport(0, 0, w, h)
            # The screen has 1.25 at 2560 px: the same picture, smaller.
            px = float(a.px or w / 2048.0)
            if app.media is not None:
                app.media.hold(False)
                if app.media.source is not None and hasattr(app.media.source, "clock"):
                    app.media.source.clock = float(a.time or 0.0)
            sheet = Image.new("RGB", (w * a.frames, h))
            # warm: frames, a 30th of a second each, drawn before the first one kept. Some looks
            # build their picture up: a swarm starts scattered, trails start empty.
            warm = int(job.get("warm") or 0)
            now_s = 0.0
            for i in range(-warm, a.frames):
                dt = 1.0 / 30.0 if i <= 0 else 1.0 / max(a.fps, 0.1)
                if i > -warm:
                    now_s += dt
                    app.t += dt
                    app.flow += dt * 9.0
                    app.sweep = (app.sweep + dt * 2.2) % math.tau
                    app.speed = {"highway": 34.0, "signal": board.SPEED}.get(app.view().removeprefix("sound-"), 8.0)
                    app.ego_z += dt * app.speed
                    if (world := app.worlds.get(app.view())) is not None:
                        world.step(dt, app.audio_frame, 0.0)
                    if app.media is not None:
                        app.media.advance(dt, True)
                app.audio_frame = fake_audio(a.fake_audio or "", now_s, app.audio)
                # Draw as the live wall does (Scenes.draw), until the item has a frame. A feed's
                # decoder starts on its first draw, which then waits for the frame due
                # (media.MediaState.sync). A mesh may take a few draws to upload.
                end = time.monotonic() + 20.0
                while True:
                    scene = scenes.pick(app.view())
                    GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, fbo)
                    GL.glViewport(0, 0, w, h)
                    GL.glClearColor(0.0, 0.0, 0.0, 1.0)
                    GL.glClear(GL.GL_COLOR_BUFFER_BIT | GL.GL_DEPTH_BUFFER_BIT)
                    scenes.media_drew = False
                    if scene is not None:
                        scenes.draw(app, scene, float(w), float(h), px, 1.0, 1.0)
                    # In a batch, the media side lives on from job to job. While this job's source
                    # has no frame yet, it draws the last job's picture.
                    mine = scenes.media_drew and (scenes.media is None or scenes.media.old is None)
                    if scene not in MEDIA or mine or time.monotonic() > end or \
                            (app.media is not None and app.media.error):
                        break
                    # If a decoder failed, this starts the next one or gives the reason.
                    if app.media is not None:
                        app.media.advance(0.0, True)
                    time.sleep(0.01)
                if i < 0:
                    continue
                pxl = GL.glReadPixels(0, 0, w, h, GL.GL_RGBA, GL.GL_UNSIGNED_BYTE)
                img = Image.frombytes("RGBA", (w, h), bytes(pxl)).transpose(Image.FLIP_TOP_BOTTOM)
                if (least := img.getextrema()[3][0]) < 255:     # a window would show what lies under it
                    raise RuntimeError(f"the picture isn't opaque: its alpha goes down to {least} of 255, and on the desktop what is behind the wallpaper would show")
                sheet.paste(img.convert("RGB"), (i * w, 0))
            err = app.media.status().get("error") or app.media.scene_error if app.media is not None else ""
            prof = scenes.media.prof.report() if scenes.media is not None and scenes.media.prof else None
            if prof is not None:
                scenes.media.prof.reset()
            if app.media is not None:
                app.media.close()
            out = Path(a.render)
            tmp = out.with_name(f".{out.name}.{os.getpid()}.png")
            if job.get("shrink"):                   # drawn larger than wanted
                sheet = sheet.resize(tuple(int(x) for x in job["shrink"].split("x")), Image.LANCZOS)
            if job.get("grey"):
                sheet = sheet.convert("L").convert("RGB")
            sheet.save(tmp)
            os.replace(tmp, out)
            print(json.dumps({"out": str(out), "size": [w, h], "frames": a.frames, "scene": scene,
                              "error": err or "", **({"profile": prof} if prof else {})}), flush=True)
        except Exception as e:  # noqa: BLE001  (one job's failure is that job's)
            failed += 1
            print(json.dumps({"out": job.get("out"), "error": f"{type(e).__name__}: {e}"}), flush=True)
    if scenes is not None:
        scenes.close()
    return 1 if failed else 0


def _scene(scenes: Scenes, name: str) -> None:
    """Build one procedural scene. Raise what the driver said if it was refused."""
    if scenes.made(name) is None:
        raise RuntimeError(scenes.failed[name])


def _compile_all(api: str, header: str, gles: bool, failed: list[str]) -> int:
    """Compile all in the current context, add failures to `failed`, return the number tried."""
    import lookmeta
    import media
    cx = media.Context(header, gles)
    media.CURRENT = cx
    vao = GL.glGenVertexArrays(1)
    GL.glBindVertexArray(vao)
    jobs: list[tuple[str, object]] = []
    bases: dict[str, object] = {}
    for path in sorted((media.LOOKS / "image").glob("*.glsl")) + sorted((media.LOOKS / "mesh").glob("*.glsl")):
        rel = path.relative_to(media.LOOKS)
        look = lookmeta.load(path)
        if look.error:
            jobs.append((f"looks/{rel}", RuntimeError(look.error)))
        else:
            jobs.append((f"looks/{rel} ({len(look.passes)} passes)", functools.partial(media.Built, cx, look)))
            bases[str(rel.with_suffix(""))] = look
    # Each layer goes over an effect that takes it into its own last pass, and over one that needs a
    # pass for it. Then all layers of a source go into one stack, so that their names can't collide.
    stacks: dict[str, list] = {}
    for path in sorted((media.LOOKS / "layer").glob("*.glsl")):
        rel = path.relative_to(media.LOOKS)
        layer = lookmeta.load(path)
        if layer.error or layer.role != "layer":
            jobs.append((f"looks/{rel}", RuntimeError(layer.error or "a look in looks/layer that isn't `//! role layer`")))
            continue
        for src, into, after in (("feed", "image/grade", "image/scan"), ("mesh", "mesh/ink", "mesh/holo")):
            if src not in layer.sources:
                continue
            stacks.setdefault(src, []).append(layer)
            for base in (into, after):
                if base in bases:
                    jobs.append((f"looks/{rel} over {base}", functools.partial(media.Built, cx, bases[base], (layer,))))
    for src, base in (("feed", "image/grade"), ("mesh", "mesh/holo")):
        if base in bases and len(stacks.get(src, ())) > 1:
            jobs.append((f"every {src} layer over {base}", functools.partial(media.Built, cx, bases[base], tuple(stacks[src]))))
    jobs.append(("looks/transitions.glsl", functools.partial(media.TransitionGL, header, gles)))
    jobs.append(("the test card (media.py)", functools.partial(cx.compile, media.FULLSCREEN_VS, media.PATTERN_FS, False)))
    try:
        import video
        jobs.append(("the feeds' prep pass (video.py)",
                     functools.partial(cx.compile, media.FULLSCREEN_VS, video.PREP_FS, False)))
    except ImportError as e:
        jobs.append(("video.py", e))
    try:
        import mesh
        for name, vs, fs, vary in (("gbuf", "GBUF_VS", "GBUF_FS", ()), ("shade", "FULL_VS", "SHADE_FS", ()),
                                   ("cube", "CUBE_VS", "CUBE_FS", ()), ("skin", "SKIN_VS", "SKIN_FS", ("tPos", "tNrm")),
                                   ("shard", "SHARD_VS", "SKIN_FS", ("tPos", "tNrm"))):
            if hasattr(mesh, vs) and hasattr(mesh, fs):
                jobs.append((f"mesh.py {name}", functools.partial(compile_program, header, getattr(mesh, vs),
                                                                  getattr(mesh, fs), varyings=vary)))
    except ImportError as e:
        jobs.append(("mesh.py", e))
    # Hyprland compiles the screen effects as GLES. The mode's colours are any here.
    if gles:
        for path in sorted((REPO / "templates/shaders").glob("*.frag")):
            code = re.sub(r"\{\{\s*\w+\s*\|\s*vec3\s*\}\}", "vec3(0.5)", path.read_text()).removeprefix("#version 300 es\n")
            jobs.append((f"the screen effect {path.stem}", functools.partial(compile_program, "#version 300 es\n", SCREEN_VS, code)))
    every = Scenes(header, gles, (b"\0", 1, 1))
    jobs += [(f"the scene {name}", functools.partial(_scene, every, name)) for name in PROCEDURAL]
    for what, build in jobs:
        try:
            if isinstance(build, Exception):
                raise build
            made = build()
            if hasattr(made, "close"):
                made.close()
            elif isinstance(made, int) and made:
                GL.glDeleteProgram(made)
        except Exception as e:  # noqa: BLE001  (each failure said, the rest still tried)
            first = next((ln for ln in str(e).splitlines() if ln.strip()), type(e).__name__)
            failed.append(f"{api} {what}: {first.strip()[:300]}")
    every.close()
    GL.glBindVertexArray(0)
    GL.glDeleteVertexArrays(1, [vao])
    return len(jobs)


def _context(display, flag) -> Gdk.GLContext:
    """Return a GL context of the wallpaper's kind, made current. GLib.Error if there is none."""
    ctx = display.create_gl_context()
    ctx.set_allowed_apis(flag)
    ctx.realize()
    ctx.make_current()
    return ctx


def compile_own() -> int:
    """Compile each file of the user's own, and print {"path", "line", "what"} for it. `what` is "" for a good one.

    A layer is tried over an effect that takes it into its last pass, over one that needs a pass for
    it, and over a scene. Return 2 without a display or GL, when nothing can be said.
    """
    import lookmeta
    import media
    display = Gdk.Display.get_default() if os.environ.get("WAYLAND_DISPLAY") else None
    try:
        if display is None:
            raise GLib.Error("no Wayland display")
        ctx = _context(display, Gdk.GLAPI.GL)
    except GLib.Error as e:
        print(f"wall: --compile-own skipped: {e.message}", file=sys.stderr)
        return 2
    cx = media.CURRENT = media.Context("#version 330 core\n", False)
    vao = GL.glGenVertexArrays(1)
    GL.glBindVertexArray(vao)
    under = {"feed": (("image", "grade"), ("image", "scan")), "mesh": (("mesh", "ink"), ("mesh", "holo"))}
    for look in lookmeta.own():
        fault = lookmeta.fault(look)
        bases = [(look, ())]
        if look.role == "layer":
            bases = [(lookmeta.load(media.LOOKS / d / f"{b}.glsl"), (look,)) for s in look.sources for d, b in under.get(s, ())]
            bases += [(lookmeta.scene_base("rain"), (look,))] if "scene" in look.sources else []
        for base, over in bases if fault is None else ():
            try:
                media.Built(cx, base, over).close()
            except Exception as e:  # noqa: BLE001  (the reason is the answer)
                fault = getattr(e, "fault", None) or lookmeta.Fault(look.path, 0, " ".join(str(e).split())[:300])
                break
        print(json.dumps({"path": str(look.path), "line": fault.line if fault else 0, "what": fault.what if fault else ""}), flush=True)
    GL.glDeleteVertexArrays(1, [vao])
    del ctx
    return 0


def compile_looks() -> int:
    """Compile and link every built-in effect, layer, transition and media program, for tools/check.

    The context is of the wall's kind (GDK's, on the screens' GPU, no window), then again in GLES if
    the driver has it. Print one line for each failure and return 1 if there was one. Without a
    display or GL, skip it with a note and return 0.
    """
    display = Gdk.Display.get_default() if os.environ.get("WAYLAND_DISPLAY") else None
    if display is None:
        print("wall: --compile-looks skipped: no Wayland display")
        return 0
    t0 = time.monotonic()
    failed: list[str] = []
    counted = 0
    tried = []
    for api, flag, header, gles in (
            ("GL", Gdk.GLAPI.GL, "#version 330 core\n", False),
            ("GLES", Gdk.GLAPI.GLES, "#version 300 es\nprecision highp float;\nprecision highp int;\n"
                                     "precision highp sampler2D;\n", True)):
        try:
            ctx = _context(display, flag)
        except GLib.Error as e:
            if api == "GL":
                print(f"wall: --compile-looks skipped: no GL context ({e.message})")
                return 0
            continue                                  # no GLES here: GL alone
        tried.append(api)
        counted += _compile_all(api, header, gles, failed)
        del ctx
        Gdk.GLContext.clear_current()
    for line in failed:
        print(f"wall: FAILED {line}")
    print(f"wall: --compile-looks: {counted - len(failed)}/{counted} built ({', '.join(tried)}) in "
          f"{time.monotonic() - t0:.1f} s")
    return 1 if failed else 0
