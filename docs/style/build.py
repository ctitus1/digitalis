#!/usr/bin/env python3
"""Build docs/style/index.html from template.html + palette/digitalis.toml.

The palette's contrast scores are computed with the same APCA/WCAG code that
palette/build.py uses, and over the same pairs (palette/spec.toml [contrast]),
so the page and the desktop never disagree.
"""
import importlib.util
import json
import math
import re
import tomllib
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
pal = tomllib.loads((ROOT / "palette" / "digitalis.toml").read_text())
spec = importlib.util.spec_from_file_location("palette_build", ROOT / "palette" / "build.py")
pb = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pb)


def hue_rotate(rgb, deg: float):
    """CSS's hue-rotate() filter (Filter Effects 1, in sRGB) on one colour."""
    c, s = math.cos(math.radians(deg)), math.sin(math.radians(deg))
    m = ((0.213 + c * 0.787 - s * 0.213, 0.715 - c * 0.715 - s * 0.715, 0.072 - c * 0.072 + s * 0.928),
         (0.213 - c * 0.213 + s * 0.143, 0.715 + c * 0.285 + s * 0.140, 0.072 - c * 0.072 - s * 0.283),
         (0.213 - c * 0.213 - s * 0.787, 0.715 - c * 0.715 + s * 0.715, 0.072 + c * 0.928 + s * 0.072))
    return tuple(max(0.0, min(1.0, sum(k * v for k, v in zip(row, rgb, strict=True)))) for row in m)


def oklab(rgb):
    return pb.linrgb_to_oklab(*(pb.srgb_to_linear(c) for c in rgb))


def art(mode: str) -> dict:
    """Which pictures (wall-<src>.jpg, rain-<src>.jpg) show a mode, and the hue-rotate() that turns
    their accent into this one. Only some modes have pictures of their own: the others take the
    picture whose accent a rotation brings closest to theirs. The points' greys stay grey under a
    hue rotation, so only the lit returns change colour, as they would on the desktop."""
    have = sorted(p.stem[len("wall-"):] for p in HERE.glob("wall-*.jpg"))
    if mode in have or not have:
        return {"src": mode, "rotate": 0}
    want = oklab(pb.hex_to_rgb(pal["mode"][mode]["anchor"]))
    best = None
    for src in have:
        if src not in pal["mode"]:
            continue
        rgb = pb.hex_to_rgb(pal["mode"][src]["anchor"])
        for deg in range(-180, 180):
            d = math.dist(oklab(hue_rotate(rgb, deg)), want)
            if best is None or d < best[0]:
                best = (d, src, deg)
    return {"src": best[1], "rotate": best[2]} if best else {"src": have[0], "rotate": 0}


# the terminal colours have a section of their own (the ANSI swatches)
PAIRS = [(label, t, b, need) for t, b, need, label in pb.SPEC["contrast"]["text"] if not re.fullmatch(r"c\d+", t)]
contrast = {}
oklch = {}
for mode, t in pal["mode"].items():
    contrast[mode] = [{"label": l, "fg": a, "bg": b, "lc": round(abs(pb.apca_lc(t[a], t[b])), 1),
                       "wcag": round(pb.wcag(t[a], t[b]), 2), "need": n} for l, a, b, n in PAIRS]
    oklch[mode] = {k: [round(x, 3) for x in pb.hex_to_oklch(t[k])] for k in
                   [f"n{i}" for i in range(1, 13)] + [f"a{i}" for i in range(1, 13)]}

data = {"modes": pal["mode"], "fonts": pal["fonts"], "contrast": contrast, "oklch": oklch,
        "art": {mode: art(mode) for mode in pal["mode"]}, "roles": pb.SPEC["roles"], "default": pal["meta"]["default_mode"]}
html = (HERE / "template.html").read_text().replace("/*@PALETTE@*/null", json.dumps(data, ensure_ascii=False))
(HERE / "index.html").write_text(html)
print("wrote", HERE / "index.html")
