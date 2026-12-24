"""The site's colours, for every mode and every hue.

In the dark they are the desktop's tokens. On light paper the accents are the same.
"""
from __future__ import annotations

import sys

from facts import REPO

sys.path.insert(0, str(REPO / "palette"))
import build as palette  # noqa: E402

# The tokens the site uses, in the order hues.js lists them.
TOKENS = ("bg", "bg_alt", "surface", "overlay", "border", "border_strong", "fg", "fg_dim", "muted",
          "primary", "primary_fill", "primary_text", "primary_hi", "primary_soft", "primary_border", "on_primary", "selection")

# The light version: OKLCH lightness, and the share of the anchor's chroma. Greys take the mode's
# own tint.
LIGHT_GREY = {"bg": .968, "bg_alt": .985, "surface": .945, "overlay": .915, "border": .875, "border_strong": .77,
              "fg": .225, "fg_dim": .415, "muted": .56}
LIGHT_ACCENT = {"primary": (.62, 1), "primary_text": (.505, 1), "primary_hi": (.40, .70), "primary_soft": (.915, .28),
                "primary_border": (.76, .60), "selection": (.86, .45)}

# [text, ground, least APCA score]: tests/docs/test_site.py asks this of every hue, dark and light.
PAIRS = (("fg", "bg", 90), ("fg", "surface", 85), ("fg", "primary_soft", 75), ("fg", "selection", 60), ("fg_dim", "bg", 60), ("fg_dim", "surface", 58),
         ("primary_text", "bg", 60), ("primary_text", "surface", 60), ("primary_text", "primary_soft", 55), ("primary_hi", "surface", 60),
         ("on_primary", "primary_fill", 60))


def light(dark: dict, hue: float, tint: float) -> dict[str, str]:
    """Return the light version of a mode.

    A solid fill is the same in both, so a tab looks as it does on the desktop.
    """
    _l, chroma, accent = palette.hex_to_oklch(dark["anchor"])
    greys = {k: palette.oklch_to_hex(l, tint, hue) for k, l in LIGHT_GREY.items()}
    accents = {k: palette.oklch_to_hex(l, chroma * share, accent) for k, (l, share) in LIGHT_ACCENT.items()}
    return {**greys, **accents, "primary_fill": dark["primary_fill"], "on_primary": dark["on_primary"]}


def modes() -> dict[str, tuple[dict, dict]]:
    """Return each built-in mode as (dark, light)."""
    found = {}
    for name, m in palette.SPEC["mode"].items():
        dark, _rows = palette.build_mode(name, m)
        found[name] = dark, light(dark, m["neutral_hue"], m["neutral_C"])
    return found


def hues() -> list[tuple[dict, dict]]:
    """Return a custom mode for every hue as (dark, light)."""
    found = []
    for hue in range(360):
        dark, _rows = palette._custom("custom", hue)
        found.append((dark, light(dark, hue, .006)))
    return found


def css() -> str:
    """Return the built-in modes as rules.

    Without a script the page is dark and in the first mode.
    """
    def values(tok: dict) -> str:
        return "".join(f"--{k.replace('_', '-')}:{tok[k]};" for k in TOKENS)
    out = []
    for i, (name, (dark, pale)) in enumerate(modes().items()):
        out.append(f"{':root,' * (not i)}[data-mode={name}]{{{values(dark)}}}\n[data-mode={name}][data-tone=light]{{{values(pale)}}}\n")
    return "".join(out)


def script() -> str:
    """Return the table of all hues, which the page loads when the slider is first used."""
    both = [["".join(tok[k][1:] for k in TOKENS) for tok in tone] for tone in zip(*hues())]
    names = ",".join(k.replace("_", "-") for k in TOKENS)
    return f'HUES={{names:"{names}".split(","),dark:"{" ".join(both[0])}".split(" "),light:"{" ".join(both[1])}".split(" ")}};\n'
