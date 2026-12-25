"""The colours of the modes: the built-in ones, and those that are built from a hue."""
from __future__ import annotations

import importlib.util
import json
import tomllib
from pathlib import Path

from .base import CURRENT, REPO, Fail
from .state import BUILTIN_MODES, DRIFT_MODE, load_state, load_themes, own_colour

from common.labels import MODE_NAMES, mode_name      # base puts widgets/ on sys.path

PALETTE = REPO / "palette" / "digitalis.toml"


_builder = None


def palette_builder():
    """Return the module palette/build.py, which builds a whole mode from one hue."""
    global _builder
    if _builder is None:
        spec = importlib.util.spec_from_file_location("digitalis_palette", REPO / "palette" / "build.py")
        _builder = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(_builder)
    return _builder


_tomls: dict[Path, tuple[tuple[int, ...], dict]] = {}


def read_toml(path: Path) -> dict:
    """Return a TOML file, parsed again only after it has changed.

    Don't change the dict: it is shared. Parsing the palette takes about 1 ms, and each step of a
    hue reads it twice.
    """
    st = path.stat()
    key = (st.st_mtime_ns, st.st_size, st.st_ino)
    if path not in _tomls or _tomls[path][0] != key:
        with open(path, "rb") as f:
            _tomls[path] = (key, tomllib.load(f))
    return _tomls[path][1]


def load_palette(sure: bool = False) -> dict:
    """Return the palette, with the modes that are built from a hue.

    These are IRIDIUM, the saved modes and custom. sure: as for read_json, because themes.json has
    the hues. Raise Fail if the palette can't be read.
    """
    try:
        kept = read_toml(PALETTE)
        pal = {**kept, "mode": dict(kept["mode"])}
        if not all(m in pal["mode"] for m in BUILTIN_MODES if m != DRIFT_MODE) or "fonts" not in pal:
            raise ValueError("a built-in mode or [fonts] is missing")
    except (OSError, ValueError, KeyError, TypeError) as e:
        raise Fail(f"The palette couldn't be read.\n  {PALETTE}\n  {e}\n  python3 \"{REPO / 'palette' / 'build.py'}\" builds it again.") from None
    th = load_themes(sure)
    pb = palette_builder()
    pal["mode"][DRIFT_MODE] = {**pb.custom_mode(DRIFT_MODE, th["rainbow"]), "label": MODE_NAMES[DRIFT_MODE], "drift": True}
    for name, v in th["saved"].items():
        pal["mode"][name] = pb.custom_mode(name, **v)
    pal["mode"]["custom"] = pb.custom_mode("custom", **own_colour(th))
    return pal


# The text of the bar's mode tab. Waybar's custom/mode reads it with `cat`.
BAR_MODE = CURRENT / "bar-mode.json"


def bar_mode(mode: str | None = None, fx: str | None = None) -> tuple[Path, str]:
    """Return the file for the bar's mode tab, and its text: the mode's name and the classes.

    Waybar reads it on the signal BAR_MODE (widgets/common/protocol.py). With `digitalis waybar
    mode` in place of the file, the name would change some frames after the bar's colours, and the
    modules beside it would move then.
    """
    sure = mode is not None                      # with a mode given, the text is for the file
    if mode is None or fx is None:
        st = load_state(sure)
        mode, fx = mode or st["mode"], fx or st["fx"]
    return BAR_MODE, json.dumps({"text": mode_name(load_palette(sure)["mode"][mode]), "class": [mode, f"fx-{fx}"]}) + "\n"
