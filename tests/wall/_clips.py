"""The clips that the wallpaper tests play, made with ffmpeg: this isn't a test.

COLOUR has every hue, mid tones, fine detail and flat areas. FLAT is pure black and white with hard edges, as a
shadow play is. Both move, and both are in the colours of HD video (BT.709, limited range).
"""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

FRACTAL = "mandelbrot=s={size}:r=30:start_scale=1.2:end_scale=0.02:end_pts=300"
COLOUR = (f"{FRACTAL}:inner=convergence,hue=h=40*t:s=2[a];"
          "gradients=s={size}:r=30:n=4:c0=0x2a5a1e:c1=0x79b4e8:c2=0xd8c070:c3=0xc03028:seed=7:speed=0.02[b];"
          "[a][b]blend=all_mode=average")
FLAT = f"{FRACTAL},format=gray,lutyuv=y='if(gt(val\\,110)\\,235\\,16)'"


def here() -> bool:
    """Return whether clips can be made: ffmpeg is one of Digitalis's packages, but a test may run without it."""
    return shutil.which("ffmpeg") is not None


def why_no_gst(video) -> str:
    """Return why video.gst_va() found nothing, for a skipped test."""
    lib = video.gst_libdir()
    if lib is None or not all((lib / f"libgst{n}.so").exists() for n in video.GST_PLUGINS):
        return "GStreamer's VA plugin isn't here (sudo apt install gstreamer1.0-plugins-extra)"
    return "this GPU decodes no video for GStreamer"


def make(path: Path, what: str, size: str = "1280x720", secs: float = 2.0) -> Path:
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-filter_complex", what.replace("{size}", size), "-t", str(secs), "-c:v", "libx264",
                    "-preset", "ultrafast", "-g", "30", "-pix_fmt", "yuv420p", "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
                    "-color_range", "tv", str(path)], check=True)
    return path


if __name__ == "__main__":                      # to look at them: python3 tests/wall/_clips.py FOLDER
    import sys
    for name in ("COLOUR", "FLAT"):
        print(make(Path(sys.argv[1]) / f"{name.lower()}.mp4", globals()[name]))
