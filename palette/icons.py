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

Two more things carry a colour of their own in Papirus: the network globe beside the folders (purple:
here the folders' colour), and the dialogs' question, information, warning and error (green, blue,
orange and red: here one flat family in the accent's text colour and the status colours of its hue).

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
STOCK = "blue"                                    # the colour of Papirus's plain names
VERSION = 3                                       # raise it when the output changes: themes rebuild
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
    """Return whether the theme is complete and made from the installed Papirus."""
    try:
        return (ICONS / name / ".complete").read_text().strip() == _stamp()
    except OSError:
        return False


def colours(pb) -> dict[str, tuple[float, float, float]]:
    """Return Papirus's folder colours as OKLCH: the most vivid fill of each folder icon.

    Greys are left out, because an accent is never one.
    """
    global _colours
    if _colours is None:
        found = {}
        for f in sorted((SRC / "64x64" / "places").glob("folder-*.svg")):
            name = f.stem[len("folder-"):]
            if "-" in name or f.is_symlink():      # folder-<colour>-<kind>, or a plain name's link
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
    """Return the Papirus colour closest to the accent, or None without Papirus.

    The distance is in OKLab's a/b plane and counts lightness a little. By hue alone, a vivid accent
    could get a pale folder.
    """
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
    """Return the coloured icon for every name in a folder that leads to a stock-coloured one.

    These are the plain names (folder.svg, user-home.svg) and the aliases that link to them
    (inode-directory.svg, desktop.svg), followed to the end.
    """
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


# The dialogs' icons on Papirus's 48 px grid: a flat shape with its sign cut out (even-odd), so that
# the dialog's ground shows through.
_RING = "M24 5a19 19 0 1 0 0 38a19 19 0 1 0 0-38z"
STATES = {
    "information": ("primary_text", _RING + "M21.5 13h5v5h-5zM21.5 21h5v14h-5z"),
    "question": ("primary_text", _RING + "M16 20a8 8 0 1 1 12.4 6.7c-1.5 1-1.9 1.6-1.9 3.3h-5c0-3.6 1.2-5.5 4-7.4a3.2 3.2 0 1 0-4.7-2.6zM21.5 32.5h5v5h-5z"),
    "warning": ("warn", "M24 5l21 37H3zM21.5 18h5v12h-5zM21.5 32.5h5v5h-5z"),
    "error": ("error", "M16 5h16l11 11v16l-11 11H16L5 32V16zM17.3 13.8L24 20.5l6.7-6.7l3.5 3.5L27.5 24l6.7 6.7l-3.5 3.5L24 27.5"
              "l-6.7 6.7l-3.5-3.5L20.5 24l-6.7-6.7z"),
}
ALIASES = {"information": ("gtk-dialog-info", "stock_dialog-info", "info"), "question": ("gtk-dialog-question", "stock_dialog-question"),
           "warning": ("gtk-dialog-warning", "stock_dialog-warning", "messagebox_warning"),
           "error": ("gtk-dialog-error", "stock_dialog-error", "messagebox_critical")}


def _states(dest: Path, tones: dict[str, str]) -> None:
    dest.mkdir(parents=True)
    for state, (tone, path) in STATES.items():
        (dest / f"dialog-{state}.svg").write_text(
            f'<svg xmlns="http://www.w3.org/2000/svg" width="48" height="48" viewBox="0 0 48 48">'
            f'<path fill="{tones[tone]}" fill-rule="evenodd" d="{path}"/></svg>\n')
        for name in ALIASES[state]:
            os.symlink(f"dialog-{state}.svg", dest / f"{name}.svg")


def _globe(places: Path, dest: Path, colour: str, pb) -> None:
    """Write Papirus's network globe with its disc, the first fill, in the folders' colour."""
    try:
        text = (places / "network-workgroup.svg").read_text()
        folder = (places / f"folder-{colour}.svg").read_text()
    except OSError:
        return
    fills = [(pb.hex_to_oklch(h), h) for h in HEX.findall(folder)]
    vivid = max((c[1] for c, _ in fills), default=0) * 0.6
    if not fills or not HEX.search(text) or (dest / "network-workgroup.svg").is_symlink():
        return                                         # in small sizes it is a folder already
    (dest / "network-workgroup.svg").write_text(HEX.sub(max((c[0], h) for c, h in fills if c[1] >= vivid)[1], text, count=1))


def _place(links: dict[str, Path], dest: Path) -> None:
    """Copy each coloured icon once. The other names for it are links to the copy."""
    dest.mkdir(parents=True)
    first: dict[Path, str] = {}
    for nm, target in sorted(links.items()):
        if target in first:
            os.symlink(first[target], dest / nm)
        else:
            shutil.copyfile(target, dest / nm)
            first[target] = nm


def build(colour: str) -> str:
    """Write the theme for a Papirus colour if it isn't cached.

    Return its name.

    It is built in a folder beside its place and then renamed, so no app finds half a theme.
    """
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
    pb = _builder()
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
                _globe(places, tmp / size / "places", colour, pb)
            dirs.append((f"{size}/places", int(m.group(1)), bool(m.group(2))))
        if not dirs:
            raise ValueError(f"{SRC}: no places icons in {colour}")
        _states(tmp / "scalable" / "status", pb.custom_mode(colour, colours(pb)[colour][2]))
        index = ["[Icon Theme]", f"Name={name}",
                 f"Comment=Papirus-Dark with {colour} folders, for Digitalis; generated by palette/icons.py",
                 f"Inherits={INHERITS},hicolor", "Example=folder", "",
                 "Directories=" + ",".join(["scalable/status", *(d for d, _, x2 in dirs if not x2)]),
                 "ScaledDirectories=" + ",".join(d for d, _, x2 in dirs if x2), "",
                 "[scalable/status]", "Context=Status", "Size=48", "MinSize=8", "MaxSize=512", "Type=Scalable", ""]
        for d, size, x2 in dirs:
            index += [f"[{d}]", "Context=Places", f"Size={size}", *(["Scale=2"] if x2 else []), "Type=Fixed", ""]
        (tmp / "index.theme").write_text("\n".join(index))
        (tmp / ".complete").write_text(_stamp() + "\n")
        try:
            if dest.exists() or dest.is_symlink():         # a stale or half-made one: replace it
                dest.rename(old)
            tmp.rename(dest)
        except OSError:                                    # another run built it: keep that one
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
