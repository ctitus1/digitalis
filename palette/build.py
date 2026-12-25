#!/usr/bin/env python3
"""Build the Digitalis palette from palette/spec.toml.

OKLCH tonal scales -> sRGB (gamut-mapped by chroma reduction), semantic tokens,
harmonised status/ANSI colours, and an APCA + WCAG contrast report.

  python3 palette/build.py          checks every contrast pair and custom hue; if all pass, writes
                                    palette/digitalis.toml + palette/report.md and rebuilds
                                    docs/style/index.html. A failure writes nothing and exits 1.
  python3 palette/build.py --force  writes them even so (to try the colours out); still exits 1
  python3 palette/build.py --check  writes nothing; exits 1 if a pair fails, or if the two files
                                    aren't what spec.toml gives
"""
from __future__ import annotations

import functools
import math
import os
import subprocess
import sys
import tomllib
from pathlib import Path

HERE = Path(__file__).resolve().parent
SPEC = tomllib.loads((HERE / "spec.toml").read_text())


# ───────────────────────────────────────────── colour science (OKLab, Björn Ottosson 2020)
def srgb_to_linear(c: float) -> float:
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def linear_to_srgb(c: float) -> float:
    return 12.92 * c if c <= 0.0031308 else 1.055 * c ** (1 / 2.4) - 0.055


def hex_to_rgb(h: str) -> tuple[float, float, float]:
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))


def rgb_to_hex(rgb) -> str:
    return "#" + "".join(f"{round(max(0, min(1, c)) * 255):02x}" for c in rgb)


def linrgb_to_oklab(r, g, b):
    l = 0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b
    m = 0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b
    s = 0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b
    l_, m_, s_ = (math.copysign(abs(x) ** (1 / 3), x) for x in (l, m, s))
    return (0.2104542553 * l_ + 0.7936177850 * m_ - 0.0040720468 * s_,
            1.9779984951 * l_ - 2.4285922050 * m_ + 0.4505937099 * s_,
            0.0259040371 * l_ + 0.7827717662 * m_ - 0.8086757660 * s_)


def oklab_to_linrgb(L, a, b):
    l_ = L + 0.3963377774 * a + 0.2158037573 * b
    m_ = L - 0.1055613458 * a - 0.0638541728 * b
    s_ = L - 0.0894841775 * a - 1.2914855480 * b
    l, m, s = l_ ** 3, m_ ** 3, s_ ** 3
    return (4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s,
            -1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s,
            -0.0041960863 * l - 0.7034186147 * m + 1.7076147010 * s)


def hex_to_oklch(h: str):
    L, a, b = linrgb_to_oklab(*(srgb_to_linear(c) for c in hex_to_rgb(h)))
    return L, math.hypot(a, b), math.degrees(math.atan2(b, a)) % 360


def oklch_to_hex(L: float, C: float, h: float) -> str:
    """Map a colour into sRGB by lowering its chroma. L and h stay (binary search)."""
    def lin(c):
        a, b = c * math.cos(math.radians(h)), c * math.sin(math.radians(h))
        return oklab_to_linrgb(L, a, b)

    eps = 1e-6
    if all(-eps <= x <= 1 + eps for x in lin(C)):
        return rgb_to_hex(linear_to_srgb(max(0.0, x)) for x in lin(C))
    lo, hi = 0.0, C
    for _ in range(40):
        mid = (lo + hi) / 2
        if all(-eps <= x <= 1 + eps for x in lin(mid)):
            lo = mid
        else:
            hi = mid
    return rgb_to_hex(linear_to_srgb(max(0.0, x)) for x in lin(lo))


# ───────────────────────────────────────────── contrast
def apca_lc(text: str, bg: str) -> float:
    """Return the APCA contrast (0.0.98G-4g). Light text on a dark ground gives a negative one."""
    def Y(h):
        r, g, b = hex_to_rgb(h)
        y = 0.2126729 * r ** 2.4 + 0.7151522 * g ** 2.4 + 0.0721750 * b ** 2.4
        return y + (0.022 - y) ** 1.414 if y < 0.022 else y
    yt, yb = Y(text), Y(bg)
    if abs(yb - yt) < 0.0005:
        return 0.0
    if yb > yt:
        s = (yb ** 0.56 - yt ** 0.57) * 1.14
        return 0.0 if s < 0.1 else (s - 0.027) * 100
    s = (yb ** 0.65 - yt ** 0.62) * 1.14
    return 0.0 if s > -0.1 else (s + 0.027) * 100


def wcag(a: str, b: str) -> float:
    def lum(h):
        return sum(k * srgb_to_linear(c) for k, c in zip((0.2126, 0.7152, 0.0722), hex_to_rgb(h)))
    la, lb = sorted((lum(a), lum(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def smoothstep(e0: float, e1: float, x: float) -> float:
    t = max(0.0, min(1.0, (x - e0) / (e1 - e0)))
    return t * t * (3 - 2 * t)


# ───────────────────────────────────────────── harmonisation
def hue_delta(a: float, b: float) -> float:
    return (b - a + 180) % 360 - 180


def harmonize(h: float, toward: float) -> float:
    hz = SPEC["harmony"]
    d = hue_delta(h, toward)
    return (h + max(-hz["max_pull"], min(hz["max_pull"], d * hz["hue_pull"]))) % 360


# ───────────────────────────────────────────── build
def build_mode(name: str, m: dict) -> tuple[dict, list]:
    cv = SPEC["curves"]
    aL, aC, aH = hex_to_oklch(m["anchor"])
    neutral = [oklch_to_hex(L, m["neutral_C"] * (0.75 + 0.5 * i / 11), m["neutral_hue"])
               for i, L in enumerate(cv["neutral_L"])]
    accent = [oklch_to_hex(L, aC * f, aH) for L, f in zip(cv["accent_L"], cv["accent_Cf"])]

    hz = SPEC["harmony"]
    hues = {**SPEC["status_hues"], **m.get("status_hues", {})}
    status = {k: oklch_to_hex(hz["status_L"], hz["status_C"], harmonize(h, aH)) for k, h in hues.items()}
    status_soft = {k: oklch_to_hex(0.30, hz["status_C"] * 0.45, harmonize(h, aH)) for k, h in hues.items()}

    ansi = {}
    for k, h in SPEC["ansi_hues"].items():
        hh = harmonize(h, aH)
        far = abs(hue_delta(h, aH)) > 120
        c = hz["ansi_C_far"] if far else hz["ansi_C"]
        # The accent's own ANSI colour is the accent, at the lightness of ANSI colours.
        if abs(hue_delta(h, aH)) < 25:
            ansi[k] = oklch_to_hex(hz["ansi_L"], aC, aH)
            ansi[k + "_br"] = oklch_to_hex(hz["ansi_L_br"], aC * 0.85, aH)
        else:
            ansi[k] = oklch_to_hex(hz["ansi_L"], c, hh)
            ansi[k + "_br"] = oklch_to_hex(hz["ansi_L_br"], c * 0.85, hh)

    n, a = neutral, accent
    # Use the text colour with the higher contrast on the solid accent.
    on_accent = n[0] if abs(apca_lc(n[0], a[9])) >= abs(apca_lc(n[11], a[9])) else n[11]

    tok = {
        "label": m.get("label", ""), "glyph": m["glyph"], "anchor": m["anchor"],
        # grounds and fills
        "bg": n[0], "bg_alt": n[1], "surface": n[2], "overlay": n[3], "active": n[4],
        # borders
        "border": n[5], "border_strong": n[6], "border_focus": a[7],
        # text
        "fg": n[11], "fg_dim": n[10], "muted": n[8], "faint": n[7],
        # The accent. primary_hover is a solid fill under the pointer, one step lighter.
        "primary": a[8], "primary_fill": a[9], "primary_hover": a[10], "primary_text": a[10],
        # The palest accent text. Step 12 of the scale has fg's lightness, so hi_L sets this one's.
        "primary_hi": oklch_to_hex(cv["hi_L"], aC * cv["hi_Cf"], aH),
        "primary_soft": a[2], "primary_soft_hover": a[3], "primary_border": a[6],
        "on_primary": on_accent,
        "selection": a[4], "cursor": a[9],
        # status (harmonised)
        "error": status["error"], "warn": status["warn"], "info": a[10], "ok": a[8],
        "error_soft": status_soft["error"], "warn_soft": status_soft["warn"],
        # The same in every mode: window shadows, and Shadow in Qt.
        "shadow": "#000000",
        # A recording's red is the same in every mode, because everybody knows the sign.
        "record": oklch_to_hex(*SPEC["record"]),
        # terminal
        "c0": n[1], "c1": ansi["red"], "c2": ansi["green"], "c3": ansi["yellow"], "c4": ansi["blue"],
        "c5": ansi["magenta"], "c6": ansi["cyan"], "c7": n[10],
        "c8": n[9], "c9": ansi["red_br"], "c10": ansi["green_br"], "c11": ansi["yellow_br"],
        "c12": ansi["blue_br"], "c13": ansi["magenta_br"], "c14": ansi["cyan_br"], "c15": n[11],
    }
    for i in range(12):
        tok[f"n{i + 1}"] = n[i]
        tok[f"a{i + 1}"] = a[i]
    # A sequential colormap for point clouds, meters and sparklines. Lightness always rises, and
    # chroma comes late: low values stay grey, and only the top wears the accent.
    cm = []
    for i in range(16):
        t = i / 15
        L = 0.40 + 0.53 * t ** 0.95
        C = max(m["neutral_C"], aC * 0.95 * smoothstep(0.30, 0.88, t) * (1 - 0.45 * smoothstep(0.9, 1.0, t)))
        cm.append(oklch_to_hex(L, C, aH))
    tok["cmap"] = cm

    return tok, score(tok)


def score(tok: dict) -> list:
    """Return a row for each pair in spec.toml [contrast].

    A row is (label, text, ground, text hex, ground hex, score, WCAG 2 ratio, target, passed). Text
    is scored with APCA, edges by their difference in lightness.
    """
    rows = []
    for t, b, need, label in SPEC["contrast"]["text"]:
        lc = apca_lc(tok[t], tok[b])
        rows.append((label, t, b, tok[t], tok[b], lc, wcag(tok[t], tok[b]), need, abs(lc) >= need))
    for t, b, need, label in SPEC["contrast"]["edges"]:  # ΔL in OKLCH
        dl = abs(hex_to_oklch(tok[t])[0] - hex_to_oklch(tok[b])[0])
        rows.append((label + " (ΔL)", t, b, tok[t], tok[b], dl * 100, wcag(tok[t], tok[b]), need * 100, dl >= need))
    return rows


# ───────────────────────────────────────────── custom modes: any hue, built at run time
CUSTOM_L, CUSTOM_C = 0.72, 0.19      # anchor: as bright and vivid as the built-in modes'
ERROR_HUES = (22, 8, 36, 350, 340, 330, 40)   # red, then the nearest reds clear of the accent
WARN_HUES = (72, 98, 58, 112, 45)    # amber, then yellows and oranges
STATUS_SEP = (30, 25)                # degrees: status from accent, error from warning
GREY_C = 0.006                       # the greys' chroma where the background follows the accent
GROUND_C = 0.030                     # and that of a background of its own at strength 100


def free_status_hues(aH: float) -> dict:
    """Return hues for error and warning that can't be taken for the accent.

    They stay red and amber if they can. Otherwise each takes the first hue of its family that is
    30° from the accent, with 25° between the two. The pairs are checked together: with a gold
    accent, the usual red leaves no hue for a warning, so the next red is tried.
    """
    def sep(h, other):               # after the pull towards the accent
        return abs(hue_delta(harmonize(h, aH), other))
    reds = [h for h in ERROR_HUES if sep(h, aH) >= STATUS_SEP[0]]
    for err in reds:
        for warn in WARN_HUES:
            if sep(warn, aH) >= STATUS_SEP[0] and sep(warn, harmonize(err, aH)) >= STATUS_SEP[1]:
                return {"error": err, "warn": warn}
    # If no pair keeps every distance, take the one that comes closest.
    return max(({"error": e, "warn": w} for e in ERROR_HUES for w in WARN_HUES),
               key=lambda p: min(sep(p["error"], aH) / STATUS_SEP[0], sep(p["warn"], aH) / STATUS_SEP[0],
                                 sep(p["warn"], harmonize(p["error"], aH)) / STATUS_SEP[1]))


def _custom(name: str, hue: float, ground: float | None = None, strength: float = 0) -> tuple[dict, list]:
    hue = round(hue) % 360
    m = {"label": name.upper()[:14], "glyph": "◢",
         "neutral_hue": hue if ground is None else round(ground) % 360,
         "neutral_C": GREY_C if ground is None else GROUND_C * max(0, min(100, strength)) / 100,
         "status_hues": free_status_hues(hue)}
    c = CUSTOM_C
    # Vivid pinks just miss the contrast of a label on the accent. Lower the chroma until it passes.
    # The other rows don't depend on it: hue_sweep checks them.
    while True:
        m["anchor"] = oklch_to_hex(CUSTOM_L, c, hue)
        tok, rows = build_mode(name, m)
        if all(r[-1] for r in rows if r[1] == "on_primary" and r[2] == "primary_fill") or c < 0.08:
            break
        c *= 0.95
    tok["hue"] = hue
    return tok, rows


def custom_mode(name: str, hue: float, ground: float | None = None, strength: float = 0) -> dict:
    """Return a full mode from one hue, with the same tokens as the built-in modes.

    It has the shared lightness curve, greys tinted towards the hue, and status colours clear of it.

    Args:
        ground: Another hue for the greys, and so for the background.
        strength: How much colour the greys then have, from 0 to 100. Every pair passes at 100.
    """
    return dict(_kept(name, round(hue) % 360, ground, strength))


@functools.lru_cache(maxsize=32)
def _kept(name: str, hue: int, ground: float | None, strength: float) -> dict:
    """Return the mode from a cache. IRIDIUM and the slider ask for the saved modes at every hue."""
    return _custom(name, hue, ground, strength)[0]


def hue_sweep() -> list[str]:
    """Build and check every custom hue.

    Return a line for each that fails.

    All contrast rows must pass. The status colours must keep their distance from the accent and
    from each other, with a degree of slack for gamut mapping and 8-bit rounding.
    """
    bad = []
    for h in range(360):
        tok, rows = _custom("x", h)
        fails = [r[0] for r in rows if not r[-1]]
        aH, eH, wH = (hex_to_oklch(tok[k])[2] for k in ("primary", "error", "warn"))
        d = {"accent-error": (abs(hue_delta(aH, eH)), STATUS_SEP[0]), "accent-warning": (abs(hue_delta(aH, wH)), STATUS_SEP[0]),
             "error-warning": (abs(hue_delta(eH, wH)), STATUS_SEP[1])}
        fails += [f"{k} {v:.0f}° < {need}°" for k, (v, need) in d.items() if v < need - 1]
        if fails:
            bad.append(f"hue {h}: " + ", ".join(fails))
    return bad


def ground_sweep(accents: int = 6, grounds: int = 15) -> list[str]:
    """Check backgrounds of their own at full strength, with an accent and a ground every so many degrees.

    Return a line for each pair of hues that fails. A weaker one lies between this and hue_sweep.
    """
    return [f"hue {h} on ground {g}: " + ", ".join(fails) for h in range(0, 360, accents) for g in range(0, 360, grounds)
            if (fails := [r[0] for r in _custom("x", h, g, 100)[1] if not r[-1]])]


def generate() -> tuple[str, str, list[str]]:
    """Return digitalis.toml and report.md as text, and the report's failing lines."""
    # Not at the top: a panel loads this file for custom modes, and a panel from before an update
    # has the old `common`.
    sys.path.insert(0, str(HERE.parent / "widgets"))
    from common.labels import MODE_NAMES
    out = ["# DIGITALIS palette. GENERATED by palette/build.py from palette/spec.toml. Do not edit.\n",
           "[meta]", 'name = "Digitalis"', 'default_mode = "' + next(iter(SPEC["mode"])) + '"', ""]
    out.append("[fonts]")
    for k, v in SPEC["fonts"].items():
        out.append(f'{k} = {v!r}'.replace("'", '"') if isinstance(v, str) else f"{k} = {v}")
    out.append("")
    out.append("[term]")
    for k, v in SPEC["term"].items():
        out.append(f"{k} = {v}")
    out.append("")
    report = ["# Digitalis palette report", "",
              "Generated by `palette/build.py`. APCA Lc is the WCAG 3 draft contrast metric "
              "(|Lc| 90 preferred body text, 75 minimum body, 60 UI text, 30 disabled text). Non-text pairs (ΔL rows) "
              "are scored by OKLCH lightness difference ×100, since APCA clamps very dark pairs to 0. WCAG 2 ratio for reference. "
              "The pairs are the ones `palette/spec.toml` lists under [contrast]: what the templates draw.", ""]
    for mode, m in SPEC["mode"].items():
        tok, rows = build_mode(mode, {**m, "label": MODE_NAMES[mode]})
        out.append(f"[mode.{mode}]")
        for k, v in tok.items():
            out.append(f"{k} = [{', '.join(chr(34) + x + chr(34) for x in v)}]" if isinstance(v, list) else f'{k} = "{v}"')
        out.append("")
        L, C, H = hex_to_oklch(tok["primary"])
        report += [f"## {mode} · {tok['label']}", "", f"Anchor `{m['anchor']}` → solid accent `{tok['primary']}` "
                   f"(oklch {L:.3f} {C:.3f} {H:.1f}). Neutral hue {m['neutral_hue']}°, chroma ≤ {m['neutral_C']}.", "",
                   "| Pair | Text | Ground | APCA Lc | WCAG 2 | Target | |", "|---|---|---|---:|---:|---:|---|"]
        for label, t, b, th, bh, lc, wr, need, ok in rows:
            report.append(f"| {label} | `{t}` {th} | `{b}` {bh} | {lc:+.1f} | {wr:.2f}:1 | {need} | {'pass' if ok else '**FAIL**'} |")
        report += ["", "Scales (OKLCH L / C / h):", "", "| step | neutral | accent |", "|---:|---|---|"]
        for i in range(12):
            nl = hex_to_oklch(tok[f"n{i+1}"])
            al = hex_to_oklch(tok[f"a{i+1}"])
            report.append(f"| {i+1} | {tok[f'n{i+1}']} ({nl[0]:.3f} {nl[1]:.3f} {nl[2]:.0f}) | "
                          f"{tok[f'a{i+1}']} ({al[0]:.3f} {al[1]:.3f} {al[2]:.0f}) |")
        report.append("")
    # Fixed swatches for boot art and docs: every mode's anchor, black and white.
    out += ["[swatch]", *(f'{k} = "{v["anchor"]}"' for k, v in SPEC["mode"].items()),
            'void = "#0b0b0d"', 'white = "#f4f4f6"', ""]
    sweep = hue_sweep()
    report += ["## custom hues 0-359", "",
               "Every hue the custom slider can give is built and checked: the rows above, and the status "
               f"colours at least {STATUS_SEP[0]}° from the accent and {STATUS_SEP[1]}° from each other.", "",
               *([f"- **FAIL** {line}" for line in sweep] or ["All 360 pass."]), ""]
    sweep = ground_sweep()
    report += ["## backgrounds of their own", "",
               f"A saved mode can have a background of another hue, with a chroma of at most {GROUND_C}. At that strength, the rows "
               "above are checked for an accent every 6° with a background every 15°.", "",
               *([f"- **FAIL** {line}" for line in sweep] or ["All pass."]), ""]
    return "\n".join(out), "\n".join(report), [line for line in report if "**FAIL**" in line]


def write_atomic(path: Path, text: str) -> None:
    """Write beside the file, then rename. A theme switch that reads it never gets half a file."""
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        tmp.write_text(text)
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def main() -> None:
    force, check = sys.argv[1:] == ["--force"], sys.argv[1:] == ["--check"]
    if sys.argv[1:] and not force and not check:
        sys.exit(__doc__)
    toml, report, fails = generate()
    for f in fails:
        print("  ", f, flush=True)
    if check:
        old = [f.name for f, text in ((HERE / "digitalis.toml", toml), (HERE / "report.md", report)) if not f.exists() or f.read_text() != text]
        if old:
            print(f"palette/{' and palette/'.join(old)}: not what palette/spec.toml gives. Run python3 palette/build.py")
        sys.exit(1 if fails or old else 0)
    if fails and not force:
        # Every `digitalis theme` reads digitalis.toml, so a palette that fails its checks isn't
        # written.
        sys.exit(f"{len(fails)} failed checks: palette/digitalis.toml and report.md left as they were "
                 "(--force writes them anyway)")
    write_atomic(HERE / "digitalis.toml", toml)
    write_atomic(HERE / "report.md", report)
    print(f"wrote palette/digitalis.toml + palette/report.md · {len(fails)} failed checks", flush=True)
    # The style guide shows these colours and scores, so build it again.
    style = HERE.parent / "docs" / "style" / "build.py"
    rc = subprocess.run([sys.executable, str(style)], check=False).returncode if style.exists() else 0
    if fails or rc:
        sys.exit(1)


if __name__ == "__main__":
    main()
