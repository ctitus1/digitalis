"""Draw every image look on both test clips in one mode, without a window (wall.py --render-batch).

Each look compiles and draws something, and no pixel is black from a NaN. Every pixel with an OKLCH
chroma over 0.04 is within 25 degrees of the mode's accent hue, except with GRADE at pull 0. The
same --time gives the same picture twice.

There is one test file a mode (test_looks_*.py), so that check.sh runs them side by side. Each clip
has a process here, because a render mostly waits for its decoder.
"""
from __future__ import annotations

import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WALL = ROOT / "widgets" / "wall"
sys.path.insert(0, str(WALL))
sys.path.insert(0, str(ROOT / "widgets"))
CLIPS = Path.home() / ".local" / "share" / "digitalis" / "wall" / "media" / "videos" / "test"
PALETTE = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "digitalis" / "current" / "palette.json"


def oklch(rgb):
    import numpy as np
    c = rgb / 255.0
    c = np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)
    l_ = np.cbrt(0.4122214708 * c[..., 0] + 0.5363325363 * c[..., 1] + 0.0514459929 * c[..., 2])
    m_ = np.cbrt(0.2119034982 * c[..., 0] + 0.6806995451 * c[..., 1] + 0.1073969566 * c[..., 2])
    s_ = np.cbrt(0.0883024619 * c[..., 0] + 0.2817188376 * c[..., 1] + 0.6299787005 * c[..., 2])
    a = 1.9779984951 * l_ - 2.4285922050 * m_ + 0.4505937099 * s_
    b = 0.0259040371 * l_ + 0.7827717662 * m_ - 0.8086757660 * s_
    return np.hypot(a, b), np.arctan2(b, a)


def check(mode: str) -> int:
    try:
        import numpy as np
        from PIL import Image
    except ImportError:
        print("skipped: no numpy/PIL")
        return 0
    clips = [CLIPS / "badapple_1080p60_h264.mp4", CLIPS / "bbb_meadow_1080p60_h264.mp4"]
    if not os.environ.get("WAYLAND_DISPLAY") or not all(c.exists() for c in clips) or not PALETTE.exists():
        print("skipped: no Wayland display, test clips or palette")
        return 0
    import lookmeta
    import video
    looks = sorted(k for k, m in lookmeta.looks("feed").items() if not m.error)
    env = {**os.environ, **{k: v for k, v in video.igpu_env().items() if k.startswith(("__EGL", "VK_", "LIBVA"))}}
    pal = json.loads(PALETTE.read_text())["modes"]
    acc = pal[mode]["a9"].lstrip("#")
    _c, ah = oklch(np.array([[int(acc[i:i + 2], 16) for i in (0, 2, 4)]], float))
    out = Path(tempfile.mkdtemp(prefix="dg-render-"))
    batches = []
    try:
        for clip in clips:
            jobs = [{"item": {"kind": "feed", "path": str(clip), "look": look}, "size": "640x400",
                     "out": str(out / f"{clip.stem[:3]}-{look}.png"), "frames": 2, "fps": 4, "mode": mode, "time": 3.0}
                    for look in looks]
            jobs.append(dict(jobs[-1], out=str(out / f"{clip.stem[:3]}-again.png")))
            f = out / f"{clip.stem[:3]}.json"
            f.write_text(json.dumps(jobs))
            with open(f.with_suffix(".log"), "w") as log:
                batches.append((jobs, f, subprocess.Popen([sys.executable, str(WALL / "wall.py"), "--render-batch", str(f)],
                                                          stdout=log, stderr=subprocess.STDOUT, env=env)))
        for jobs, f, proc in batches:
            proc.wait(170)
            said = f.with_suffix(".log").read_text()
            results = [json.loads(ln) for ln in said.splitlines() if ln.startswith("{")]
            bad = [x for x in results if x.get("error")]
            assert not bad and len(results) == len(jobs), (bad[:3], said[-800:])
            for job in jobs[:-1]:
                img = np.asarray(Image.open(job["out"]).convert("RGB"), float)
                name = Path(job["out"]).name
                assert img.std() > 2.0, f"{name}: blank (std {img.std():.1f})"
                assert not (img.reshape(-1, 3).sum(1) == 0).mean() > 0.2, f"{name}: black (NaN?)"
                ch, h = oklch(img)
                d = np.abs((h - ah[0] + math.pi) % (2 * math.pi) - math.pi)
                off = int(((ch > 0.04) & (d > math.radians(25))).sum())
                assert off == 0, f"{name}: {off} pixels off the accent (worst {math.degrees(d[ch > 0.04].max()):.0f} deg)"
            a, b = (np.asarray(Image.open(j["out"])) for j in jobs[-2:])
            assert (a == b).all(), f"{jobs[-1]['out']}: the same --time gave two pictures"
    # A check that failed leaves no renderer and no pictures behind.
    finally:
        for _jobs, _f, proc in batches:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
        shutil.rmtree(out, ignore_errors=True)
    print(f"ok {len(looks)} looks x 2 clips in {mode}: drawn, one accent; deterministic")
    return 0
