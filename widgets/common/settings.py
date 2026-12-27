"""state.json: each setting with its default, what it can be, what it is for and what sets it.

`digitalis` writes the file (state_change in lib/digitalis/state.py). The widgets only read it. Both
check it with clean(), so a damaged file means the same to all of them. Keys load this: no import
but json, math, namedtuple and labels.
"""
import json
from collections import namedtuple

from common.labels import FX_ORDER, MODE_ALIASES, MODES, SCENE_IDS, WALL_IDS, wall_id

# default: its type is the setting's. {} and [] aren't in the file until something is chosen.
# choices: all that it can be, or the least and the most of a number. () is anything of its type.
# set_by: the command after `digitalis`. "" is by hand, while logged out.
Setting = namedtuple("Setting", "key default choices about set_by")

NIGHT_WARMTH, NIGHT_HOURS = (2500, 6000), "20:00-07:00"

SETTINGS = (
    Setting("mode", MODES[0].id, (), "The mode: a built-in one, `custom`, or one you saved", "theme"),
    Setting("fx", FX_ORDER[0], FX_ORDER, "The screen effect", "fx"),
    Setting("wall", SCENE_IDS[0], WALL_IDS, "The wallpaper: a scene, also one of your own, or `feed` for a video, `mesh` for a model, `reel` for a playlist", "wall"),
    Setting("wall_scene", SCENE_IDS[0], SCENE_IDS, "The scene to go back to from a video, a model or a playlist", "wall"),
    Setting("wall_on", True, (), "Whether there's a wallpaper", "wall"),
    Setting("night", "off", ("off", "on", "auto"), "Night light. `auto` is between its two times", "night"),
    Setting("night_warmth", 4000, NIGHT_WARMTH, "The colour of white under it, in kelvin", "night warmth"),
    Setting("night_hours", NIGHT_HOURS, (), "When it comes and goes", "night auto"),
    Setting("night_turned", 0, (), "Until when `night toggle` has turned those times round, in seconds since 1970", "night"),
    Setting("night_except", [], (), "The screens that keep their own white", "night screen"),
    Setting("perf", False, (), "Performance mode", "perf"),
    Setting("perf_game", False, (), "Whether a game turned performance mode on. Its end then turns it off", "perf"),
    Setting("bootseq", True, (), "The start-up check at login", ""),
    Setting("gpus", "both", ("igpu", "both"), "Which GPUs the desktop opens at login", "gpus"),
    Setting("kbd", "flow", (), "The layers of the keyboard's lighting, joined by `+`", "kbd"),
    Setting("kbd_on", False, (), "Whether Digitalis drives the keyboard's lighting", "kbd"),
    Setting("kbd_brightness", 100, (0, 100), "The brightness of the keyboard's lighting", "kbd brightness"),
    Setting("kbd_speed", 50, (0, 100), "The speed of the keyboard's lighting", "kbd speed"),
    Setting("gaps", True, (), "The space between windows", "gaps"),
    Setting("bar", True, (), "The bar", "bar"),
    Setting("zones", True, (), "Drag zones", "zones"),
    Setting("claude_usage", False, (), "Claude usage on the bar", "claude-usage"),
    Setting("idle", {}, (), "When it locks and sleeps by itself", "idle"),
    Setting("stay_awake", False, (), "Whether it stays awake for now, whatever those times say. A login ends it", "idle awake"),
    Setting("display", {}, (), "What a second screen shows, its resolution and its scale", "display"),
    Setting("wall_feed", {}, (), "The last video, with its effect", "wall video"),
    Setting("wall_mesh", {}, (), "The last model, with its effect and its camera", "wall model"),
    Setting("wall_reel", {}, (), "The last playlist", "wall playlist"),
    Setting("wall_layers", [], (), "The layers over the scenes", "wall layers"),
    Setting("wall_scenes", {}, (), "The settings of your own scenes", "wall"),
)
BY_KEY = {s.key: s for s in SETTINGS}
DEFAULT_STATE = {s.key: s.default for s in SETTINGS if s.default not in ({}, [])}

# What `idle` can be: a step -> each word for it, with its seconds. 0 is never.
IDLE_LOCK = {"2m": 120, "5m": 300, "10m": 600, "30m": 1800, "never": 0}
IDLE_SLEEP = {"15m": 900, "30m": 1800, "1h": 3600, "2h": 7200, "never": 0}
IDLE_STEPS = {"lock": IDLE_LOCK, "sleep": IDLE_SLEEP, "ac": {"awake": 0, "same": 0}}
IDLE_DEFAULT = {"lock": "5m", "sleep": "30m", "ac": "awake"}


def insides(item: dict) -> bool:
    """Return whether what a wallpaper's item holds has the types that the rest counts on."""
    types = {"layers": list, "params": dict, "clip": str, "model": str, "look": str}
    return all(isinstance(item[k], t) for k, t in types.items() if item.get(k) is not None)


def checked(setting: Setting, value: object) -> object:
    """Return a value as the setting can have it, or None if it can't."""
    usual = setting.default
    if usual == []:                             # the layers: IDs, or a dict of these and their settings
        return value if isinstance(value, list) or isinstance(value, dict) and insides(value) else None
    if type(value) is not type(usual):          # not isinstance: True isn't a number here
        return None
    if isinstance(usual, str):
        if setting.key in ("wall", "wall_scene"):   # a scene of the user's own is no choice of the table's
            value = wall_id(value)
            return value if value in setting.choices or value and value not in WALL_IDS else None
        value = MODE_ALIASES.get(value, value) if setting.key == "mode" else value
        return value if not setting.choices or value in setting.choices else None
    if setting.choices:
        low, high = setting.choices
        return max(low, min(high, value))
    if setting.key == "idle":
        return {k: v for k, v in value.items() if k in IDLE_STEPS and isinstance(v, str) and v in IDLE_STEPS[k]}
    if setting.key in ("wall_feed", "wall_mesh") and not insides(value):
        return None
    return value


def clean(raw: object, **otherwise: object) -> dict:
    """Return all settings from what a state.json holds. A wrong or missing one gets its default.

    A key that isn't in SETTINGS stays. So does an unknown name of a mode: only themes.json has the
    saved modes (load_state in lib/digitalis/state.py).

    `otherwise` has values to use in place of defaults.
    """
    given = raw if isinstance(raw, dict) else {}
    st = {**DEFAULT_STATE, **otherwise}
    for key, value in given.items():
        setting = BY_KEY.get(key)
        if setting is None:
            st[key] = value
        elif (value := checked(setting, value)) is not None:
            st[key] = value
    if "wall_scene" not in given and st["wall"] not in ("feed", "mesh", "reel"):
        st["wall_scene"] = st["wall"]           # a file from 0.1.0 has no wall_scene
    return st


# The background of a mode of your own: `ground` is its hue, and `strength` how much of it there is,
# from 0 to 100. GROUND_C in palette/build.py is what 100 stands for. 20 is as much as the greys have
# where the background follows the accent.
STRENGTH_DEFAULT = 40


def _number(v: object) -> bool:
    return isinstance(v, int | float) and not isinstance(v, bool) and abs(v) < 1e9


def own_colour(raw: object) -> dict:
    """Return the colour that an entry of themes.json holds, or {} if it has no usable hue.

    The keys are hue and, for a background of its own, ground and strength. They are the arguments
    of custom_mode in palette/build.py. With an unusable ground, the background follows the accent.
    """
    if not isinstance(raw, dict) or not _number(raw.get("hue")):
        return {}
    colour = {"hue": round(raw["hue"]) % 360}
    if _number(raw.get("ground")):
        strength = raw.get("strength")
        colour |= {"ground": round(raw["ground"]) % 360,
                   "strength": max(0, min(100, round(strength))) if _number(strength) else STRENGTH_DEFAULT}
    return colour


def json_object(path) -> dict:
    """Return the object in a JSON file, or {} if the file is missing, damaged or holds something else."""
    try:
        raw = json.loads(path.read_text())
    except (OSError, ValueError):
        return {}
    return raw if isinstance(raw, dict) else {}


def saved_modes(path) -> dict[str, dict]:
    """Return the modes that the user has saved in themes.json, with their colours. The file can be edited by hand."""
    saved = json_object(path).get("saved")
    return {name: c for name, v in saved.items() if (c := own_colour(v))} if isinstance(saved, dict) else {}


def read(path, **otherwise: object) -> dict:
    """Return clean() of a file."""
    return clean(json_object(path), **otherwise)
