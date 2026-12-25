"""ffmpeg-vaapi and gst-va (zero copy) give the same frames of a clip after the prep pass.

The mean absolute difference is under 2/255, so the colour matrix, the range and the plane order are
right in both. The clip keeps its own size, so that no scaler is involved. Needs a Wayland display
(a GL context of GTK's, like the wall's) and gstreamer1.0-plugins-extra. Skipped without either. Run
as `python3 tests/wall/test_backends.py`. Exit 0 is a pass.
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "widgets" / "wall"))
sys.path.insert(0, str(ROOT / "widgets"))
import _clips  # noqa: E402


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="dg-backends-") as d:
        return compare(Path(d) / "colour.mp4")


def compare(clip: Path) -> int:
    if not os.environ.get("WAYLAND_DISPLAY") or not _clips.here():
        print("skipped: no Wayland display or no ffmpeg")
        return 0
    os.environ["PYOPENGL_PLATFORM"] = "egl"
    import video
    os.environ.update({k: v for k, v in video.igpu_env().items() if k.startswith(("__EGL", "VK_", "LIBVA"))})
    if video.gst_va() is None:
        print("skipped:", _clips.why_no_gst(video))
        return 0
    _clips.make(clip, _clips.COLOUR, "1920x1080", 4.5)
    import gi
    gi.require_version("Gtk", "4.0")
    gi.require_version("Gdk", "4.0")
    from gi.repository import Gdk, Gtk
    from OpenGL import GL

    import lookmeta
    import media
    Gtk.init()
    ctx = Gdk.Display.get_default().create_gl_context()
    ctx.set_allowed_apis(Gdk.GLAPI.GL)
    ctx.realize()
    ctx.make_current()
    media.CURRENT = media.Context("#version 330 core\n", False)
    vao = GL.glGenVertexArrays(1)
    GL.glBindVertexArray(vao)
    look = lookmeta.parse("//! scale 1.0\n//! pass s screen\nvoid main() { outColor = vec4(1.0); }", "native.glsl")

    class App:
        on_battery = False
        audio_frame = {"music": 0.0}

    def frames(backend: str) -> list[bytes]:
        os.environ["DIGITALIS_WALL_VIDEO"] = backend
        video._GST = None
        src = video.VideoSource(sync=True, zero_copy=(backend == "gst"))
        src.open({"kind": "feed", "path": str(clip)}, {})
        assert src.backend == ("gst-va" if backend == "gst" else "ffmpeg-vaapi"), src.backend
        gl = src.gl()
        out = []
        for i in range(4):
            src.clock = 1.0 + i
            f = gl.prepare(App, 1920, 1080, 0.9375, look)
            assert f is not None and f.size == (1920, 1080), f
            GL.glBindFramebuffer(GL.GL_READ_FRAMEBUFFER, gl.fbo)
            out.append(bytes(GL.glReadPixels(0, 0, 1920, 1080, GL.GL_RGBA, GL.GL_UNSIGNED_BYTE)))
        gl.close()
        src.close()
        return out
    gst, ff = frames("gst"), frames("ffmpeg")
    assert all(len(set(a[::997])) > 20 for a in gst), "there is nothing in the pictures to compare"
    worst = 0.0
    for i, (a, b) in enumerate(zip(gst, ff)):
        rgb = [abs(x - y) for k, (x, y) in enumerate(zip(a[::7], b[::7])) if (k * 7) % 4 != 3]
        mad = sum(rgb) / len(rgb)
        worst = max(worst, mad)
        print(f"frame {i}: mean abs difference {mad:.3f} of 255")
    assert worst < 2.0, f"the backends differ by {worst:.2f}/255"
    print(json.dumps({"worst_mad": round(worst, 3)}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
