#!/usr/bin/env python3
"""Build the Digitalis palette from palette/spec.toml.

OKLCH tonal scales -> sRGB (gamut-mapped by chroma reduction), semantic tokens,
harmonised status/ANSI colours, and an APCA + WCAG contrast report.

  python3 palette/build.py          checks every contrast pair and custom hue; if all pass, writes
                                    palette/digitalis.toml + palette/report.md and rebuilds
                                    docs/style/index.html. A failure writes nothing and exits 1.
  python3 palette/build.py --force  writes them even so (to try the colours out); still exits 1
"""
from __future__ import annotations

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
    """Gamut-map into sRGB by lowering chroma at constant L and h (binary search)."""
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
    """APCA-W3 0.0.98G-4g. Positive = dark text on light, negative = light on dark."""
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
        if abs(hue_delta(h, aH)) < 25:  # the accent's own ANSI slot is the accent itself, at the ANSI lightness
            ansi[k] = oklch_to_hex(hz["ansi_L"], aC, aH)
            ansi[k + "_br"] = oklch_to_hex(hz["ansi_L_br"], aC * 0.85, aH)
        else:
            ansi[k] = oklch_to_hex(hz["ansi_L"], c, hh)
            ansi[k + "_br"] = oklch_to_hex(hz["ansi_L_br"], c * 0.85, hh)

    n, a = neutral, accent
    # pick the text colour that reads best on the solid accent
    on_accent = n[0] if abs(apca_lc(n[0], a[9])) >= abs(apca_lc(n[11], a[9])) else n[11]

    tok = {
        "label": m["label"], "glyph": m["glyph"], "anchor": m["anchor"], "blurb": m.get("blurb", ""),
        # grounds and fills
        "bg": n[0], "bg_alt": n[1], "surface": n[2], "overlay": n[3], "active": n[4],
        # borders
        "border": n[5], "border_strong": n[6], "border_focus": a[7],
        # text
        "fg": n[11], "fg_dim": n[10], "muted": n[8], "faint": n[7],
        # the one accent
        # primary_hover: a solid accent fill under the pointer, one step lighter than the fill
        "primary": a[8], "primary_fill": a[9], "primary_hover": a[10], "primary_text": a[10], "primary_hi": a[11],
        "primary_soft": a[2], "primary_soft_hover": a[3], "primary_border": a[6],
        "on_primary": on_accent,
        "selection": a[4], "cursor": a[8],
        # status (harmonised)
        "error": status["error"], "warn": status["warn"], "info": a[10], "ok": a[8],
        "error_soft": status_soft["error"], "warn_soft": status_soft["warn"],
        # the one colour that belongs to no mode: window shadows, Qt's Shadow role
        "shadow": "#000000",
        # terminal
        "c0": n[1], "c1": ansi["red"], "c2": ansi["green"], "c3": ansi["yellow"], "c4": ansi["blue"],
        "c5": ansi["magenta"], "c6": ansi["cyan"], "c7": n[10],
        "c8": n[9], "c9": ansi["red_br"], "c10": ansi["green_br"], "c11": ansi["yellow_br"],
        "c12": ansi["blue_br"], "c13": ansi["magenta_br"], "c14": ansi["cyan_br"], "c15": n[11],
    }
    for i in range(12):
        tok[f"n{i + 1}"] = n[i]
        tok[f"a{i + 1}"] = a[i]
    # sequential colormap (point-cloud intensity, meters, sparklines): lightness rises
    # monotonically and chroma arrives late, so low values stay grey and only the
    # top of the range wears the accent.
    cm = []
    for i in range(16):
        t = i / 15
        L = 0.40 + 0.53 * t ** 0.95
        C = max(m["neutral_C"], aC * 0.95 * smoothstep(0.30, 0.88, t) * (1 - 0.45 * smoothstep(0.9, 1.0, t)))
        cm.append(oklch_to_hex(L, C, aH))
    tok["cmap"] = cm

    return tok, score(tok)


def score(tok: dict) -> list:
    """One row per pair in spec.toml [contrast]: (label, text, ground, text hex, ground hex, score,
    WCAG 2 ratio, target, passed). Text is scored with APCA; edges by their lightness difference."""
    rows = []
    for t, b, need, label in SPEC["contrast"]["text"]:
        lc = apca_lc(tok[t], tok[b])
        rows.append((label, t, b, tok[t], tok[b], lc, wcag(tok[t], tok[b]), need, abs(lc) >= need))
    for t, b, need, label in SPEC["contrast"]["edges"]:  # perceptual lightness difference (ΔL in OKLCH)
        dl = abs(hex_to_oklch(tok[t])[0] - hex_to_oklch(tok[b])[0])
        rows.append((label + " (ΔL)", t, b, tok[t], tok[b], dl * 100, wcag(tok[t], tok[b]), need * 100, dl >= need))
    return rows


# ───────────────────────────────────────────── custom modes: any hue, built at run time
CUSTOM_L, CUSTOM_C = 0.72, 0.19      # anchor: as bright and vivid as the built-ins (gamut permitting)
ERROR_HUES = (22, 8, 36, 350, 340, 330, 40)   # red, then the nearest reds that clear the accent
WARN_HUES = (72, 98, 58, 112, 45)    # amber, then yellows and oranges
STATUS_SEP = (30, 25)                # degrees: status from the accent, error from warning


def free_status_hues(aH: float) -> dict:
    """Errors stay red and warnings amber unless the accent sits on them: then each takes the first
    hue of its family at least 30° from the accent (and 25° from the other), so neither reads as it.
    A red that leaves no free warning hue (a gold accent: amber and yellow are both taken, and
    orange sits on the usual red) gives way to the next red; the pair is always checked together."""
    def sep(h, other):               # measured after the harmonising pull toward the accent
        return abs(hue_delta(harmonize(h, aH), other))
    reds = [h for h in ERROR_HUES if sep(h, aH) >= STATUS_SEP[0]]
    for err in reds:
        for warn in WARN_HUES:
            if sep(warn, aH) >= STATUS_SEP[0] and sep(warn, harmonize(err, aH)) >= STATUS_SEP[1]:
                return {"error": err, "warn": warn}
    # nothing clears every distance: the pair that comes closest to doing so
    return max(({"error": e, "warn": w} for e in ERROR_HUES for w in WARN_HUES),
               key=lambda p: min(sep(p["error"], aH) / STATUS_SEP[0], sep(p["warn"], aH) / STATUS_SEP[0],
                                 sep(p["warn"], harmonize(p["error"], aH)) / STATUS_SEP[1]))


def _custom(name: str, hue: float) -> tuple[dict, list]:
    hue = round(hue) % 360
    m = {"label": name.upper()[:14], "glyph": "◢", "neutral_hue": hue, "neutral_C": 0.006,
         "blurb": f"Custom accent, hue {hue}°", "status_hues": free_status_hues(hue)}
    c = CUSTOM_C
    while True:          # vivid pinks miss the label-on-accent target by a hair: ease chroma until it passes
        m["anchor"] = oklch_to_hex(CUSTOM_L, c, hue)
        tok, rows = build_mode(name, m)
        if all(r[-1] for r in rows if r[1] == "on_primary" and r[2] == "primary_fill") or c < 0.08:
            break                # (the other rows don't turn on the accent's chroma: hue_sweep checks them)
        c *= 0.95
    tok["hue"] = hue
    return tok, rows


def custom_mode(name: str, hue: float) -> dict:
    """A full mode (the same tokens as the built-ins) from one hue: the accent at the shared lightness
    curve, graphite neutrals tinted toward it, status colours moved off it."""
    return _custom(name, hue)[0]


def hue_sweep() -> list[str]:
    """Every custom hue, 0-359, built and checked: all contrast rows pass, and the status colours as
    built (after gamut mapping) keep their distance from the accent and from each other. Returns
    one line per failing hue. A degree of slack: gamut mapping and 8-bit rounding move a hue by up
    to that."""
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


def generate() -> tuple[str, str, list[str]]:
    """digitalis.toml and report.md as text, and the report's failing lines."""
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
              "(|Lc| 90 preferred body text, 75 minimum body, 60 UI text, 30 placeholder). Non-text pairs (ΔL rows) "
              "are scored by OKLCH lightness difference ×100, since APCA clamps very dark pairs to 0. WCAG 2 ratio for reference. "
              "The pairs are the ones `palette/spec.toml` lists under [contrast]: what the templates draw.", ""]
    for mode, m in SPEC["mode"].items():
        tok, rows = build_mode(mode, m)
        out.append(f"[mode.{mode}]")
        for k, v in tok.items():
            out.append(f"{k} = [{', '.join(chr(34) + x + chr(34) for x in v)}]" if isinstance(v, list) else f'{k} = "{v}"')
        out.append("")
        L, C, H = hex_to_oklch(tok["primary"])
        report += [f"## {mode} · {m['label']}", "", f"Anchor `{m['anchor']}` → solid accent `{tok['primary']}` "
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
    # fixed swatches: every mode's anchor and pure references, for boot art and docs
    out += ["[swatch]", *(f'{k} = "{v["anchor"]}"' for k, v in SPEC["mode"].items()),
            'void = "#0b0b0d"', 'white = "#f4f4f6"', ""]
    sweep = hue_sweep()
    report += ["## custom hues 0-359", "",
               "Every hue the custom slider can give is built and checked: the rows above, and the status "
               f"colours at least {STATUS_SEP[0]}° from the accent and {STATUS_SEP[1]}° from each other.", "",
               *([f"- **FAIL** {line}" for line in sweep] or ["All 360 pass."]), ""]
    return "\n".join(out), "\n".join(report), [line for line in report if "**FAIL**" in line]


def write_atomic(path: Path, text: str) -> None:
    """Beside the file, then renamed over it: a theme switch reading the palette meanwhile gets the
    old file or the new one, never half of one."""
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        tmp.write_text(text)
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def main() -> None:
    force = sys.argv[1:] == ["--force"]
    if sys.argv[1:] and not force:
        sys.exit(__doc__)
    toml, report, fails = generate()
    for f in fails:
        print("  ", f, flush=True)
    if fails and not force:
        # every `digitalis theme` reads digitalis.toml: a spec that fails its checks doesn't reach it
        sys.exit(f"{len(fails)} failed checks: palette/digitalis.toml and report.md left as they were "
                 "(--force writes them anyway)")
    write_atomic(HERE / "digitalis.toml", toml)
    write_atomic(HERE / "report.md", report)
    print(f"wrote palette/digitalis.toml + palette/report.md · {len(fails)} failed checks", flush=True)
    # the style sheet shows these colours and scores: keep it in step
    style = HERE.parent / "docs" / "style" / "build.py"
    rc = subprocess.run([sys.executable, str(style)], check=False).returncode if style.exists() else 0
    if fails or rc:
        sys.exit(1)


if __name__ == "__main__":
    main()
