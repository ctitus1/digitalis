#!/usr/bin/env python3
"""The Digitalis icon theme: Papirus-Dark with its folders in the accent's colour. No deps.

Papirus draws every folder (and the home, desktop and other "user" places) in two dozen colours and
links the plain names to the blue ones, so folders were blue in every mode. This writes a small theme
that inherits Papirus-Dark and holds only the places icons, each a copy of Papirus's icon in the
colour nearest the mode's accent (the colours are read from Papirus's own folder icons, so nothing
here is a hand-picked hex). Everything else falls through to Papirus-Dark. Copies, not links into
/usr/share/icons: a Flatpak app sees ~/.local/share/icons, but /usr/share/icons is its runtime's
own there, where a link to Papirus finds nothing and the folder shows as a missing icon. Each icon
is copied once (~2 MB a theme on disk); its other names, and Papirus's @2x folders, link within it.

  python3 palette/icons.py build ACCENT      build the theme for this accent (hex), print its name
  python3 palette/icons.py name ACCENT       the theme name only (Digitalis-Papirus-<colour>)
  python3 palette/icons.py colours           the Papirus folder colours and their hues

Themes go to ~/.local/share/icons/Digitalis-Papirus-<colour> (a cache: one per colour, built once per
Papirus update). bin/digitalis selects one on every mode switch; without Papirus nothing changes.
"""
from __future__ import annotations

import importlib.util
import os
import re
import shutil
import sys
import time
from pathlib import Path

SRC = Path("/usr/share/icons/Papirus")           # Papirus-Dark links its places to these
ICONS = Path(os.environ.get("DIGITALIS_ICON_DIR",
                            Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")) / "icons"))
PREFIX = "Digitalis-Papirus-"
INHERITS = "Papirus-Dark"
STOCK = "blue"                                    # the colour Papirus links the plain names to
VERSION = 2                                       # bump when what is written changes: themes rebuild
HEX = re.compile(r"#[0-9a-fA-F]{6}\b")
_colours: dict[str, tuple[float, float, float]] | None = None


def available() -> bool:
    return (SRC / "64x64" / "places" / f"folder-{STOCK}.svg").is_file()


def _stamp() -> str:
    try:
        return f"{VERSION}:{int((SRC / '64x64' / 'places' / f'folder-{STOCK}.svg').stat().st_mtime)}"
    except OSError:
        return f"{VERSION}:0"


def theme_name(colour: str) -> str:
    return PREFIX + colour


def built(name: str) -> bool:
    """Built, and from the Papirus that is installed now."""
    try:
        return (ICONS / name / ".complete").read_text().strip() == _stamp()
    except OSError:
        return False


def colours(pb) -> dict[str, tuple[float, float, float]]:
    """Papirus's folder colours as OKLCH: each from the most vivid fill of its own folder icon. Greys
    (black, white, grey...) are left out: an accent is never one."""
    global _colours
    if _colours is None:
        found = {}
        for f in sorted((SRC / "64x64" / "places").glob("folder-*.svg")):
            name = f.stem[len("folder-"):]
            if "-" in name or f.is_symlink():      # folder-<colour>-<kind>, and the plain names' links
                continue
            try:
                fills = [pb.hex_to_oklch(h) for h in HEX.findall(f.read_text(errors="ignore"))]
            except OSError:
                continue
            if fills and (f.parent / f"folder-{name}-documents.svg").exists():      # a colour, not a kind
                top = max(fills, key=lambda c: c[1])
                if top[1] >= 0.05:
                    found[name] = top
        _colours = found
    return _colours


def nearest(accent: str, pb) -> str | None:
    """The Papirus colour closest to the accent: by hue and chroma together (distance in OKLab's
    a/b plane, lightness counting a little), so a vivid accent gets a vivid folder, not a pale one
    of the same hue. None without Papirus."""
    if not available():
        return None
    import math
    L, C, H = pb.hex_to_oklch(accent)
    ax, ay = C * math.cos(math.radians(H)), C * math.sin(math.radians(H))

    def dist(c):
        return math.hypot(ax - c[1] * math.cos(math.radians(c[2])), ay - c[1] * math.sin(math.radians(c[2])),
                          0.3 * (L - c[0]))
    table = colours(pb)
    return min(table, key=lambda k: dist(table[k])) if table else None


def _links(places: Path, colour: str) -> dict[str, Path]:
    """name -> the coloured icon, for every name in a places directory that leads to a stock-coloured
    one: the plain names (folder.svg, folder-documents.svg, user-home.svg) and the aliases that link
    to those (inode-directory.svg, desktop.svg...), followed to the end."""
    out = {}
    for f in places.iterdir():
        if not f.is_symlink():
            continue
        target, hops = f, 0
        while target.is_symlink() and hops < 8:
            nxt = os.readlink(target)
            if "/" in nxt:
                break
            target, hops = places / nxt, hops + 1
        m = re.match(rf"(folder|user)-{STOCK}(-.*)?\.svg$", target.name)
        if not m or target.is_symlink():
            continue
        coloured = places / f"{m.group(1)}-{colour}{m.group(2) or ''}.svg"
        if coloured.is_file():
            out[f.name] = coloured
    return out


def _place(links: dict[str, Path], dest: Path) -> None:
    """Copy each coloured icon once; the other names that lead to it link to the copy."""
    dest.mkdir(parents=True)
    first: dict[Path, str] = {}
    for nm, target in sorted(links.items()):
        if target in first:
            os.symlink(first[target], dest / nm)
        else:
            shutil.copyfile(target, dest / nm)
            first[target] = nm


def build(colour: str) -> str:
    """Write the theme for a Papirus colour unless it is cached; returns its name. Built beside its
    place and renamed in, so an app never finds half a theme."""
    name = theme_name(colour)
    dest = ICONS / name
    if built(name):
        return name
    if not re.fullmatch(r"[a-z]+", colour) or not (SRC / "64x64" / "places" / f"folder-{colour}.svg").is_file():
        raise ValueError(f"{colour}: not a Papirus folder colour")
    ICONS.mkdir(parents=True, exist_ok=True)
    tmp = ICONS / f".{name}.{os.getpid()}"
    old = ICONS / f".{name}.old.{os.getpid()}"
    shutil.rmtree(tmp, ignore_errors=True)
    try:
        dirs = []
        for places in sorted(SRC.glob("*/places")):
            size = places.parent.name                      # 16x16, 64x64@2x
            m = re.fullmatch(r"(\d+)x\d+(@2x)?", size)
            links = _links(places, colour) if m else {}
            if not links:
                continue
            same = os.readlink(places.parent) if places.parent.is_symlink() else ""
            if same and "/" not in same and (tmp / same / "places").is_dir():
                os.symlink(same, tmp / size)               # 22x22@2x -> 22x22, as in Papirus
            else:
                _place(links, tmp / size / "places")
            dirs.append((f"{size}/places", int(m.group(1)), bool(m.group(2))))
        if not dirs:
            raise ValueError(f"{SRC}: no places icons in {colour}")
        index = ["[Icon Theme]", f"Name={name}",
                 f"Comment=Papirus-Dark with {colour} folders, for Digitalis; generated by palette/icons.py",
                 f"Inherits={INHERITS},hicolor", "Example=folder", "",
                 "Directories=" + ",".join(d for d, _, x2 in dirs if not x2),
                 "ScaledDirectories=" + ",".join(d for d, _, x2 in dirs if x2), ""]
        for d, size, x2 in dirs:
            index += [f"[{d}]", "Context=Places", f"Size={size}", *(["Scale=2"] if x2 else []), "Type=Fixed", ""]
        (tmp / "index.theme").write_text("\n".join(index))
        (tmp / ".complete").write_text(_stamp() + "\n")
        try:
            if dest.exists() or dest.is_symlink():         # a stale or half-made one of that name: replace it
                dest.rename(old)
            tmp.rename(dest)
        except OSError:                                    # built meanwhile by another run: keep that one
            shutil.rmtree(tmp, ignore_errors=True)
        shutil.rmtree(old, ignore_errors=True)
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    return name


def _builder():
    spec = importlib.util.spec_from_file_location("digitalis_palette", Path(__file__).resolve().parent / "build.py")
    pb = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(pb)
    return pb


if __name__ == "__main__":
    if sys.argv[1:] == ["colours"] and available():
        for k, (L, C, H) in sorted(colours(_builder()).items(), key=lambda kv: kv[1][2]):
            print(f"{k:<12} L {L:.2f}  C {C:.3f}  h {H:5.1f}")
    elif len(sys.argv) == 3 and sys.argv[1] in ("build", "name") and re.fullmatch(r"#[0-9a-fA-F]{6}", sys.argv[2]):
        colour = nearest(sys.argv[2], _builder())
        if not colour:
            sys.exit(f"{SRC} not found (apt install papirus-icon-theme)")
        if sys.argv[1] == "name":
            print(theme_name(colour))
        else:
            t0 = time.monotonic()
            print(build(colour))
            print(f"{(time.monotonic() - t0) * 1000:.0f} ms", file=sys.stderr)
    else:
        sys.exit(__doc__)
