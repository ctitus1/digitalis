"""The names of modes, wallpapers and effects, and how readings are written, the same everywhere.

Everything that shows a name or a figure imports this: the panels, the console, the menus, the
prompt and the commands. A battery's state, a rate, a figure of memory and a duration look alike on
all of them.
"""
from __future__ import annotations

import math
import os
import re
import sys
import threading
from collections import namedtuple
from pathlib import Path

from common import hw  # read from sysfs, which wakes no GPU


def unseen(words: str) -> str:
    """Return Pango markup for words that a screen reader says and nobody sees, after a sign on the bar."""
    return f"<span size='1' alpha='1%' letter_spacing='0'>{words}</span>"


SEP = " · "                                   # the one separator

# An `about` is one line, the same in a menu's foot, the panels, the manager and the docs. It tells
# what the name doesn't, or is "" where the name says it all, and has 300 px of the menus' foot at
# most.

Mode = namedtuple("Mode", "id name aliases about")

# The colour modes in the order of Super+T. The first is the default. state.json and the files have
# the id. palette/spec.toml has their colours, but not the last one's: its hue changes all the time.
MODES = (
    Mode("orange", "SODIUM", ("sodium", "flipper"), "The orange of old street lamps."),
    Mode("green", "RADIUM", ("radium", "nvidia"), "The green of a luminous watch dial."),
    Mode("purple", "ARGON", ("argon", "foxglove", "violet"), "The violet of an argon tube."),
    Mode("blue", "NEON", ("neon",), "The blue of a neon sign."),
    Mode("pink", "LITHIUM", ("lithium",), "The pink of lithium in a flame."),
    Mode("rainbow", "IRIDIUM", ("iridium",), "The whole spectrum, once round every 2 minutes."),
)
BUILTIN_MODES = tuple(m.id for m in MODES)
MODE_NAMES = {m.id: m.name for m in MODES}
MODE_ALIASES = {alias: m.id for m in MODES for alias in m.aliases}
MODE_ABOUT = {m.id: m.about for m in MODES}      # a saved mode has none

# The scenes: the ID in state.json, the family and the variant, shown as "Family · Variant". The IDs
# stay as they are, because saved files have them. Other words for a scene go to WALL_ALIASES. The
# first is the one that a new desktop starts with (common/settings.py). Super+Shift+W takes them in
# this order.
SCENES = (("rain", "Rain", "Spectrum"), ("soundbar", "Rain", "Equaliser"), ("lidar", "LiDAR", "City"),
          ("highway", "LiDAR", "Highway"), ("sound-city", "Sound", "City"), ("sound-highway", "Sound", "Highway"),
          ("descent", "LiDAR", "Descent"), ("signal", "Circuit", "Signal"),
          ("field", "Field", "Solar Wind"))
# What else a wallpaper can be. state.json and the code keep their IDs (feed, mesh, reel), and also
# "look" for an effect and "rig" for a camera. Typed words go through the two tables below.
KINDS = (("scene", "Scene"), ("feed", "Video"), ("mesh", "Model"), ("reel", "Playlist"))
KINDS_PLURAL = (("scene", "Scenes"), ("feed", "Videos"), ("mesh", "Models"), ("reel", "Playlists"))
EFFECT, EFFECTS, CAMERA, LAYERS = "Effect", "Effects", "Camera", "Layers"
WALL_ALIASES = {"city": "lidar", "hwy": "highway", "spectrum": "rain", "equaliser": "soundbar",
                "equalizer": "soundbar", "eq": "soundbar", "mountain": "descent", "circuit": "signal", "board": "signal",
                "solarwind": "field", "video": "feed", "clip": "feed", "model": "mesh", "3d": "mesh", "playlist": "reel"}
# A scene that is gone, and the one that shows in its place. Saved settings and playlists may name it.
WALL_RETIRED = {"powder": "descent", "track": "descent", "lidar-original": "lidar", "lidar-scan": "lidar",
                "highway-original": "highway", "highway-scan": "highway"}
# The words after `digitalis wall`, and what the code calls them.
WALL_WORDS = {"effect": "look", "fx": "look", "effects": "looks", "videos": "feeds", "clips": "feeds",
              "models": "meshes", "playlists": "reels", "cameras": "rigs", "camera": "rig"}
SCENE_IDS = tuple(s[0] for s in SCENES)
WALL_IDS = (*SCENE_IDS, "feed", "mesh", "reel")
WALLS = tuple((i, f"{f}{SEP}{v}") for i, f, v in SCENES)          # (id, name)
# The words after `digitalis wall` that are commands. With the names above, they are what a scene of
# the user's own can't be called.
WALL_COMMANDS = ("on", "off", "start", "stop", "toggle", "cycle", "restart", "scene", "list", "manage", "add", "scan", "retry", "thumbs",
                 "rename", "remove", "rm", "layers", "status", "setup", "bench", "check", "look", "rig", *WALL_WORDS)
# The user's own effects, layers and scenes, one file each (widgets/wall/lookmeta.py).
OWN_LOOKS = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "digitalis" / "wall" / "looks"
# The cameras of a model, and the ways that a playlist goes to its next item.
RIGS = (("still", "Still"), ("orbit", "Orbit"), ("drift", "Drift"), ("cinema", "Cinema"))
TRANSITIONS = (("cut", "Cut"), ("fade", "Fade"), ("slant", "Slant"), ("glitch", "Glitch"))

# animated: Hyprland has to draw every frame for it.
ScreenEffect = namedtuple("ScreenEffect", "id name about animated")

# The screen effects in the order of Super+X. Each one but "off" is a shader in templates/shaders.
SCREEN_EFFECTS = (
    ScreenEffect("off", "Off", "", False),
    ScreenEffect("crt", "CRT", "Curved glass, scanlines and a shadow mask.", False),
    ScreenEffect("phosphor", "Bloom", "Bright things glow. The gentlest of the four.", False),
    ScreenEffect("chroma", "Chromatic", "Colours part towards the edges, with film grain.", False),
    ScreenEffect("glitch", "Glitch", "Slips and flickers now and then. Heavy on battery.", True),
)
FX = tuple((e.id, e.name) for e in SCREEN_EFFECTS)
FX_ORDER = tuple(e.id for e in SCREEN_EFFECTS)
FX_NAMES = dict(FX)
FX_ABOUT = {e.id: e.about for e in SCREEN_EFFECTS}
FX_ANIMATED = {e.id for e in SCREEN_EFFECTS if e.animated}

SCENE_ABOUT = {
    "rain": "Code rain, bass on the left and treble on the right.",
    "soundbar": "An equaliser made of letters, standing in the rain.",
    "lidar": "A city as laser points, lifted by the music.",
    "highway": "The open road as laser points, lifted by the music.",
    "sound-city": "Sound waves roll down a lit street.",
    "sound-highway": "Sound waves roll over a night drive.",
    "descent": "A snowboarder on a mountain drawn in contour lines.",
    "signal": "An endless circuit board, with music in its wires.",
    "field": "The solar wind parts round a planet's magnetic field.",
}
# The keyboard's layers (KBD_EFFECTS in lib/digitalis/state.py).
KBD_ABOUT = {
    "flow": "The accent, rolling slowly across the keys.",
    "solid": "",
    "breathe": "",
    "rainbow": "The whole spectrum drifts by.",
    "heat": "The keys warm up where the processor is working.",
    "wave": "A band of light sweeps from left to right.",
    "music": "Music climbs from the bottom row.",
    "keys": "A ripple from every key you press.",
}


_HEAD = re.compile(r"^[ \t]*//!\s*(look|role)[ \t]+(\S+)", re.M)


def look_head(path: Path) -> tuple[str, str]:
    """Return an effect file's (ID, role) from two lines of its header, however broken the rest is."""
    try:
        said = dict(_HEAD.findall(path.read_text(encoding="utf-8", errors="replace")))
    except OSError:
        said = {}
    return said.get("look", path.stem.lower()).strip("'\""), said.get("role", "base").strip("'\"")


def own_scene_ids() -> tuple[str, ...]:
    """Return the IDs of the user's own scenes, also of one with a mistake in it.

    Every key press checks the saved wallpaper with this, so it doesn't load lookmeta (10 ms).
    """
    try:
        files = sorted(OWN_LOOKS.glob("*.glsl"))
    except OSError:
        return ()
    ids = (sid for sid, role in map(look_head, files) if role == "scene")
    return tuple(dict.fromkeys(i for i in ids if not taken(i)))


def taken(sid: str) -> bool:
    """Return whether a scene of the user's own can't have this ID, because `digitalis wall` has it."""
    return sid in WALL_IDS or sid in WALL_ALIASES or sid in WALL_RETIRED or sid in WALL_COMMANDS


def scene_ids(broken: bool = True) -> tuple[str, ...]:
    """Return every scene in the order of Super+Shift+W: the built-in ones, then the user's.

    With `broken` False, those whose header has a mistake are left out: stepping through goes past them.
    """
    return (*SCENE_IDS, *(sid for sid in own_scene_ids() if broken or not own_scene(sid).error))


def scenes() -> tuple[tuple[str, str, str], ...]:
    """Return SCENES and the user's own. Those have no family, only a name."""
    return (*SCENES, *((sid, "", scene_name(sid)) for sid in own_scene_ids()))


def own_scene(sid: str):
    """Return the header of a scene of the user's own (lookmeta.LookMeta), or None."""
    return lookmeta().scenes().get(sid) if sid in own_scene_ids() else None


def wall_id(word: str) -> str:
    """Return the ID for a typed or saved word (an ID or an alias, in any case), or ""."""
    w = str(word).strip().lower()
    w = WALL_RETIRED.get(w) or WALL_ALIASES.get(w, w)
    return w if w in WALL_IDS or w in own_scene_ids() else ""


def scene_name(sid: str, caps: bool = False) -> str:
    """Return 'Rain · Spectrum' for 'rain', and an unknown ID as it is."""
    name = dict(WALLS).get(sid) or getattr(own_scene(sid), "name", sid)
    return name.upper() if caps else name


def scene_about(sid: str) -> str:
    return SCENE_ABOUT[sid] if sid in SCENE_ABOUT else getattr(own_scene(sid), "about", "")


_meta = None                                  # widgets/wall/lookmeta.py, loaded at the first use
_meta_lock = threading.Lock()


def lookmeta():
    """Return the module that reads the files of the effects, widgets/wall/lookmeta.py.

    The wallpaper and its manager have it loaded already. Others load it by its path. Never write
    `from wall import lookmeta`: in those two programs, `wall` is wall.py.
    """
    global _meta
    m = sys.modules.get("lookmeta")
    if hasattr(m, "looks") and hasattr(m, "layers"):
        return m
    with _meta_lock:
        if _meta is None:
            import importlib.util
            path = Path(__file__).resolve().parents[1] / "wall" / "lookmeta.py"
            spec = importlib.util.spec_from_file_location("_digitalis_lookmeta", path)
            m = importlib.util.module_from_spec(spec)
            sys.modules[spec.name] = m                    # its dataclasses look for their module there
            spec.loader.exec_module(m)
            _meta = m
        return _meta


def look_name(look: str, layer: bool = False) -> str:
    """Return the name of an effect or a layer, from `//! name` in its file.

    Without a readable file, this is the ID in words. "cycle" and "shuffle" are names of their own.
    """
    key = str(look)
    if not layer and key in ("cycle", "shuffle"):
        return key.capitalize()
    try:
        meta = lookmeta()
        found = meta.layers() if layer else meta.looks()
        if (m := found.get(key)) and m.name and not m.error:
            return m.name
    except (ImportError, OSError, ValueError, AttributeError, SyntaxError):
        pass
    return key.replace("_", " ").replace("-", " ").title()


def _over(names: list, most: int | None) -> list:
    """Return the names of layers, or the first `most` and the number of the rest."""
    if most is None or len(names) <= most:
        return names
    return [*names[:most], str(len(names) - most)]


def effect_name(item: dict, most: int | None = None) -> str:
    """Return an item's effect with its layers, such as 'Glyph + Code rain + Scanlines', or "".

    `most` is how many layers get a name. With `most` = 1, that is 'Glyph + Code rain + 1'.
    """
    if not item.get("look"):
        return ""
    layers = [x for x in item.get("layers") or () if isinstance(x, str)]
    return " + ".join([look_name(item["look"]), *_over([look_name(x, layer=True) for x in layers], most)])


def item_name(item: dict, lib: dict | None = None, caps: bool = False, look: bool = True, most: int | None = None) -> str:
    """Return the name of a wallpaper item, such as 'Video · Bad Apple · Glyph'.

    Args:
        lib: The index of the library (library.load()), for names that the user gave. If it hasn't
            got the item, the ID stands in.
        look: Whether to add the effect and the layers.
        most: See effect_name().
    """
    lib = lib or {}
    kind = item.get("kind", "scene")
    if kind == "scene":
        out = scene_name(str(item.get("scene", "")))
        over = [look_name(x, layer=True) for x in item.get("layers") or () if isinstance(x, str)]
        if look and over:                           # 'Rain · Spectrum + Pulse rings + HUD frame'
            out = " + ".join([out, *_over(over, most)])
    elif kind == "reel":
        rid = str(item.get("name") or item.get("reel") or "")
        out = f"{dict(KINDS)['reel']}{SEP}{((lib.get('reels') or {}).get(rid) or {}).get('name') or rid or '?'}"
    else:
        key, table = ("clip", "clips") if kind == "feed" else ("model", "models")
        sid = str(item.get(key) or "")
        parts = [dict(KINDS).get(kind, kind.title()), ((lib.get(table) or {}).get(sid) or {}).get("name") or sid or "?"]
        if look and item.get("look"):
            parts.append(effect_name(item, most))
        out = SEP.join(parts)
    return out.upper() if caps else out


def state_item(st: dict) -> dict:
    """Return the item that state.json names: a scene, or the feed, mesh or reel it keeps."""
    w = str(st.get("wall") or SCENES[0][0])
    w = wall_id(w) or w
    if w in ("feed", "mesh", "reel"):
        sub = st.get(f"wall_{w}")
        return {"kind": w, **(sub if isinstance(sub, dict) else {})}
    item = {"kind": "scene", "scene": w}
    # The layers over a scene are a list of IDs, or a dict with "layers" and "params".
    over = st.get("wall_layers")
    ids = over if isinstance(over, list) else over.get("layers") if isinstance(over, dict) else None
    if ids:
        item["layers"] = [x for x in ids if isinstance(x, str)]
        if isinstance(over, dict) and isinstance(over.get("params"), dict):
            item["params"] = over["params"]
    # A scene of the user's own has settings too, under its ID as a layer's are.
    own = st.get("wall_scenes")
    if isinstance(own, dict) and isinstance(own.get(w), dict):
        item["params"] = {**item.get("params", {}), w: own[w]}
    return item


def wall_name(st: dict, lib: dict | None = None, caps: bool = False) -> str:
    """Return the name of the wallpaper in state.json. See item_name()."""
    return item_name(state_item(st), lib, caps)

BATTERY = {"Discharging": "on battery", "Charging": "charging", "Full": "full", "Not charging": "plugged in"}

# From where a reading is worth a look (warn), and from where it is trouble (bad). The bar
# (lib/digitalis/bar_modules.py, waybar-config.jsonc) and fastfetch have the same numbers, and
# tests/quick/test_levels.py compares them. "plan" is how much of a Claude limit is used. "battery"
# counts down.
LEVELS = {"cpu": (70, 90), "mem": (75, 90), "temp": (85, 92), "igpu": (80, 95), "disk": (90, 97), "plan": (70, 90), "battery": (25, 12)}
# °C. The discrete GPU has only the first step, as on the bar.
DGPU_HOT = 80


def level(kind: str, value) -> str:
    """Return "warn", "bad" or "" for a reading. It is "" without one."""
    v = finite(value)
    if v is None:
        return ""
    if kind == "dgpu":
        return "warn" if v >= DGPU_HOT else ""
    warn, bad = LEVELS[kind]
    if bad < warn:
        v, warn, bad = -v, -warn, -bad
    return "bad" if v >= bad else "warn" if v >= warn else ""


def finite(value) -> float | None:
    """Return a finite number from what a program or a file said, or None for anything else."""
    try:
        v = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return v if math.isfinite(v) else None


def capacity(size: float, total: float | None = None) -> str:
    """Return a disk's figures: '612.0 GiB', and from 1024 GiB '1.8 TiB' or '0.6 / 1.8 TiB'."""
    g = 1 << 30
    unit, by = ("TiB", g * 1024) if max(size, total or 0) >= 1024 * g else ("GiB", g)
    return f"{size / by:.1f} {unit}" if total is None else f"{size / by:.1f} / {total / by:.1f} {unit}"


# How long a card takes to arrive, and to leave. The style sheets have the same numbers
# (templates/hud.css: --panel).
PANEL_MS = 150
EXIT_MS = 70


def mode_name(m: dict | None, fallback: str = "") -> str:
    """Return a mode's glyph and label, such as "◢ SODIUM".

    `m` is its entry in palette.json. Without one, this is the fallback in capitals.
    """
    m = m or {}
    return f"{m.get('glyph') or '◢'} {m.get('label') or fallback.upper()}"


def mode_markup(m: dict | None, fallback: str = "", on: bool = True) -> str:
    """Return mode_name() as Pango markup, in the mode's own accent.

    `on` says whether it is the current mode. IRIDIUM has a changing accent. While it isn't the
    current mode, it gets the text colour, or it would pass for another mode in a list.
    """
    name = mode_name(m, fallback).replace("&", "&amp;").replace("<", "&lt;")
    col = (m or {}).get("fg" if (m or {}).get("drift") and not on else "primary_text")
    return f'<span foreground="{col}">{name}</span>' if col else name


def battery_word(status: str) -> str:
    """Return the kernel's battery status in the words of the desktop ("on battery"), or "—"."""
    return BATTERY.get(status, "—")


def human_rate(bps: float) -> str:
    """Return '2.3 MiB/s': binary steps, with one decimal under 100 and none above."""
    bps = max(0.0, bps)
    if bps < 1024:
        return f"{bps:.0f} B/s"
    for unit in ("KiB", "MiB", "GiB"):
        bps /= 1024
        if bps < 1024 or unit == "GiB":
            return f"{bps:.0f} {unit}/s" if bps >= 100 else f"{bps:.1f} {unit}/s"
    return ""


def rates(rx: float, tx: float) -> str:
    return f"↓ {human_rate(rx)}{SEP}↑ {human_rate(tx)}"


def gib(used: float, total: float | None = None) -> str:
    """Return bytes as '21.4 / 62.5 GiB', or as '0.3 GiB' for one figure."""
    g = 1 << 30
    return f"{used / g:.1f} GiB" if total is None else f"{used / g:.1f} / {total / g:.1f} GiB"


def span(seconds: float) -> str:
    """Return a duration, such as '6 days 14 h', '16 h 08 min' or '12 min'.

    For the position in a track, use mmss().
    """
    s = max(0, int(seconds))
    d, rem = divmod(s, 86400)
    h, rem = divmod(rem, 3600)
    if d:
        return f"{d} {'day' if d == 1 else 'days'} {h} h"
    if h:
        return f"{h} h {rem // 60:02d} min"
    return f"{max(1, rem // 60) if s else 0} min"


def mmss(seconds: float) -> str:
    """Return '3:07', or '1:02:05' from an hour up."""
    s = max(0, int(seconds))
    return f"{s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}" if s >= 3600 else f"{s // 60}:{s % 60:02d}"


def track_length(seconds: float) -> float:
    """Return the length of a track in seconds, or 0 if it has none.

    Some players give a live stream the largest number there is (2562047788:00:54).
    """
    return seconds if 0 < seconds < 100 * 86400 else 0.0


def discrete_gpu() -> Path | None:
    """Return the discrete GPU's PCI folder in sysfs, or None. common/hw.py decides which it is."""
    return hw.pci_node(hw.discrete_gpu())


def and_list(names: list[str]) -> str:
    """Return "One, Two and Three"."""
    return " and ".join(filter(None, (", ".join(names[:-1]), names[-1])))


def end_question(verb: str, own: str = "", others: list[str] | None = None) -> str:
    """Return the question before the session ends: `own`, if the user has written one.

    `others` are the people who are logged in too, and whose programs end with the computer.
    """
    return "\n".join(filter(None, (own or f"{verb} now?", others_lose(others or []))))


def others_lose(names: list[str]) -> str:
    """Return what a restart or a shutdown does to the people who are logged in too. "" if there are none."""
    return f"{and_list(names)} {'is' if len(names) == 1 else 'are'} logged in too, and would lose unsaved work." if names else ""
