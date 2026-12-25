#!/usr/bin/env python3
"""Draw the pictures of the scenes in the wallpaper manager.

They are in widgets/wall/stills/ (640 x 400, committed). The wallpaper itself draws each scene,
without a window or a corner tag, while a test spectrum plays. They are grey, because the manager
draws them in the mode's accent (widgets/wall/manage/pictures.py). Run this again when a scene
changes. It needs a display and a GPU, which the sealed session has:

    tools/dev box -o widgets/wall/stills 'python3 tools/scene-stills.py $OUT'
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np
from PIL import Image

WALL = Path(__file__).resolve().parents[1] / "widgets" / "wall"
SIZE, KEEP = (1280, 800), (640, 400)
# Each scene's moment in s, and how many screen pixels a logical one takes. The code rain is drawn
# larger than on the screen, so that its glyphs still show in a tile.
# The LiDAR scenes show the last 4 s of the music, so they get that much of it before the picture.
SCENES = {**{s: (23.8, 0.8) for s in ("lidar", "sound-city")},
          **{s: (61.0, 0.8) for s in ("highway", "sound-highway")}, "rain": (12.0, 1.7), "soundbar": (12.0, 1.7),
          "descent": (5000.0, 0.8), "signal": (24.5, 0.8), "field": (9.0, 0.8)}


def main() -> int:
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else WALL / "stills"
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="digitalis-stills-") as tmp:
        jobs = [{"item": {"kind": "scene", "scene": s}, "scene": s, "out": f"{tmp}/{s}.png", "size": "{}x{}".format(*SIZE),
                 "mode": "orange", "fake_audio": "song" if s.startswith(("lidar", "highway", "sound")) else "kicks", "time": t, "px": px,
                 "warm": 130 if s.startswith(("lidar", "highway", "sound-")) else 40} for s, (t, px) in SCENES.items()]
        batch = Path(tmp) / "jobs.json"
        batch.write_text(json.dumps(jobs))
        r = subprocess.run([sys.executable, str(WALL / "wall.py"), "--render-batch", str(batch)], stdout=subprocess.DEVNULL)
        if r.returncode:
            return r.returncode
        for s in SCENES:
            px = np.asarray(Image.open(f"{tmp}/{s}.png").convert("RGB").resize(KEEP, Image.LANCZOS)).astype("float32") / 255
            lin = np.where(px <= 0.04045, px / 12.92, ((px + 0.055) / 1.055) ** 2.4) @ np.array([0.2126, 0.7152, 0.0722])
            grey = np.where(lin <= 0.0031308, lin * 12.92, 1.055 * lin ** (1 / 2.4) - 0.055)
            Image.fromarray((np.clip(grey, 0, 1) * 255 + 0.5).astype("uint8")).save(out / f"{s}.webp", quality=88, method=6)
            print(out / f"{s}.webp")
    return 0


if __name__ == "__main__":
    sys.exit(main())
