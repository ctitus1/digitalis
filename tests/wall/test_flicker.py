"""What stands still or glides must not flicker: consecutive frames, measured.

A box of DETECT follows a blob, whose sides jump by whole cells, evenly. Two effects draw a clip where only the
film grain moves, and a third a turning model in small points. The measure is how unevenly the light of 8 x 8 px
changes: a glide hardly shows in it, and what blinks or hops from pixel to pixel does.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WALL = ROOT / "widgets" / "wall"
sys.path[:0] = [str(WALL), str(WALL.parent), str(ROOT / "lib")]
import _clips  # noqa: E402

# Each effect with the most it may show, in levels of 255. They show 1.0, 4.0 and 1.5, and showed 8.2, 11.1 and 6.6 while they flickered.
MOST = {"topo": 3.0, "thermal": 7.0, "cloud": 3.0}
GRAIN = ("nullsrc=s={size}:r=30:d=0.03,geq=lum='40+0.12*X+40*sin(Y/50)':cb=128:cr=128,loop=loop=-1:size=1,"
         "noise=alls=9:allf=t,format=yuv420p")
SIZE, FRAMES = (640, 400), 12


def test_boxes_glide():
    import media
    size = (96, 60)

    def mask(*blobs):
        out = bytearray(size[0] * size[1] * 4)
        for x, y, w, h in blobs:
            for row in range(y, y + h):
                out[(row * 96 + x) * 4:(row * 96 + x + w) * 4] = b"\xff" * (4 * w)
        return bytes(out)
    tracker, left = media.Tracker(), []
    for k in range(60):
        stray = [(60, 40, 3, 3)] if k == 30 else []             # noise: one frame long
        tracker.feed(mask((10 + int(k * 0.37), 20, 8, 6), *stray), size, k / 30)
        u = tracker.uniforms(k / 30)
        assert u["uTrkN"] == (1.0 if k >= 2 else 0.0), (k, u["uTrkN"])
        left.append(u["uTrk"][0] * 96)
    steps = [b - a for a, b in zip(left[20:], left[21:])]
    assert 0.2 < min(steps) and max(steps) < 0.55, (min(steps), max(steps))     # a blob's own are 0 and 1
    assert abs(left[-1] - (10 + 59 * 0.37)) < 1.0, left[-1]
    # Its blob is gone: it fades out instead of vanishing.
    ages = []
    for k in range(60, 80):
        tracker.feed(mask(), size, k / 30)
        ages += [tracker.uniforms(k / 30)["uTrkMeta"][3]]
    assert max(a - b for a, b in zip(ages, ages[1:]) if a < 0.4) < 0.05, ages


def test_effects_are_calm():
    try:
        import numpy as np
        from PIL import Image
    except ImportError:
        return print("skipped: no numpy/PIL")
    if not os.environ.get("WAYLAND_DISPLAY") or not _clips.here():
        return print("skipped: no Wayland display or ffmpeg")
    import video
    env = {**os.environ, **{k: v for k, v in video.igpu_env().items() if k.startswith(("__EGL", "VK_", "LIBVA"))}}
    with tempfile.TemporaryDirectory(prefix="dg-motion-") as tmp:
        clip, model = _clips.make(Path(tmp) / "grain.mp4", GRAIN), Path(tmp) / "teapot.dgmesh"
        subprocess.run([sys.executable, "-I", str(WALL / "meshbake.py"), "--builtin", "teapot", str(model)], check=True, capture_output=True)
        jobs = [{"item": {"kind": "feed", "path": str(clip), "look": look}, "fps": 30, "time": 0.2} for look in ("topo", "thermal")]
        jobs.append({"item": {"kind": "mesh", "model": "teapot", "path": str(model), "look": "cloud", "rig": "orbit"}, "fps": 60, "time": 20.0})
        for job in jobs:
            job.update(out=f"{tmp}/{job['item']['look']}.png", size="{}x{}".format(*SIZE), frames=FRAMES, warm=8, mode="orange")
        (Path(tmp) / "jobs.json").write_text(json.dumps(jobs))
        r = subprocess.run([sys.executable, str(WALL / "wall.py"), "--render-batch", f"{tmp}/jobs.json"], capture_output=True, text=True, env=env, timeout=120)
        said = [json.loads(ln) for ln in r.stdout.splitlines() if ln.startswith("{")]
        assert r.returncode == 0 and len(said) == len(jobs) and not any(x["error"] for x in said), (said, r.stderr[-600:])
        found = {}
        for job in jobs:
            w, h = SIZE
            sheet = np.asarray(Image.open(job["out"]).convert("L"), float).reshape(h // 8, 8, FRAMES, w // 8, 8).mean((1, 4))
            uneven = np.abs(np.diff(sheet, 2, axis=1)).mean(1)
            found[job["item"]["look"]] = round(float(np.sort(uneven.ravel())[-200:].mean()), 3)       # where it is worst
        print("uneven:", found)
        assert all(found[k] <= most for k, most in MOST.items()), found


if __name__ == "__main__":
    test_boxes_glide()
    test_effects_are_calm()
    print("ok")
