#!/usr/bin/python3
"""The lock screen's pictures (widgets/lock), drawn with the boot screens' own functions (generate.py):
the login screen's rain and panel, in the desktop's current mode. Runs as the user.

  lock.py render --out DIR [--colors FILE | --mode NAME]
        bg.png, rainNN.png, rain.json
                        the login screen's rain: the backdrop, the glyph strips and the first frame's
                        state, as the greeter's extension has them (boot/gdm/rain), in this mode's colours
        head.png        the panel's title row at twice the size (LOCKED tab, the mode), as the login's
        logo.png        the wordmark plate at twice the login's size
        theme.json      the mode's colours, the fonts and the panel's measures the widget styles itself with

`digitalis lockart build` runs it for the mode on screen (lock_build in lib/digitalis/lock.py).
Nothing here locks the screen.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import generate as g                                   # noqa: E402  (picks the mode from --mode itself)


def use_colors(path: str) -> None:
    """Draw in these colours: a mode's table, as lib/digitalis/palette.py builds it.

    palette.json can't be read here, because the hue slider rewrites it many times a second.
    """
    c = json.loads(Path(path).read_text())
    g.C, g.MODE, g.NAME = c, c.get("name", "custom"), c["label"]
    g._frame0.clear()


def render(out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    # Compress lightly: the dithered backdrop hardly gets smaller, and each lock decodes it.
    g.backdrop().save(out / "bg.png", compress_level=3)
    for i, im in enumerate(g.strips()):
        im.save(out / f"rain{i:02d}.png")
    (out / "rain.json").write_text(json.dumps(g.rain_data()))
    g.title_row(scale=2, text="LOCKED", width=2 * (g.GDM_PROMPT_W + 2 * g.GDM_PAD_X + 2 * g.GDM_BORDER)).save(out / "head.png")
    g.gdm_logo(80, 52, 36).save(out / "logo.png")
    (out / "theme.json").write_text(json.dumps({
        "colors": {k: v for k, v in g.C.items() if isinstance(v, str) and v.startswith("#")},
        "name": g.NAME, "ui": g.PAL["fonts"]["ui"], "display": g.DISPLAY, "glass": g.GLASS,
        "win_border": "#%02x%02x%02x" % g.mix(g.C["primary_fill"], g.C["primary"], 0.5),
        "panel": {"inner": g.GDM_PROMPT_W, "pad": g.GDM_PAD_X, "head": g.GDM_HEAD, "border": g.GDM_BORDER,
                  "radius": g.GDM_RADIUS},
        "shadow": {**g.SH_LOGICAL, "radius": g.GDM_RADIUS}}))
    print("lock screen art ->", out)


def main() -> None:
    args = sys.argv[1:]
    opt = {}
    for name in ("--out", "--colors", "--mode"):
        if name in args:
            i = args.index(name)
            opt[name] = args[i + 1]
            del args[i:i + 2]
    if args != ["render"] or "--out" not in opt:
        sys.exit(__doc__)
    if "--colors" in opt:
        use_colors(opt["--colors"])
    render(Path(opt["--out"]))


if __name__ == "__main__":
    main()
