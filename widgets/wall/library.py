"""The wallpaper's library of videos, models and playlists (reels), and the check of an item.

Pure Python, without GL or GTK. The `digitalis wall` commands and the manager read and write it, the
wallpaper only reads. The folders: docs/reference/wallpapers.md, "Library files".

An item is what everything passes around:
  {"kind": "scene", "scene": "rain"}
  {"kind": "feed", "clip": ID, "look": "glyph", "fit": "fill"|"panel", "params": {}}
  {"kind": "mesh", "model": ID, "look": "scan", "rig": "orbit", "floor": "grid", "params": {}}
  In a reel also "dur" (seconds, "clip", "rig" or "Nx") and "transition".

Three rules keep files from being lost:
- An entry is named by its token, because another entry can have its ID later (ref).
- A change reads, checks and writes in one step, with the lock held (editing, _locked).
- A file gets its name only when it is whole, and only while its import still has the entry (Claim).
"""
from __future__ import annotations

import collections
import contextlib
import ctypes
import errno
import fcntl
import json
import os
import re
import secrets
import signal
import subprocess
import sys
import threading
import time
import unicodedata
from pathlib import Path

HERE = Path(__file__).resolve().parent
for _p in (HERE.parent, HERE):                     # for common, and for lookmeta and meshbake
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))
from common import labels, procs  # noqa: E402  (the names: SCENES, KINDS, RIGS, …)
from common.find import fold  # noqa: E402

_HOME = Path.home()
DATA = Path(os.environ.get("XDG_DATA_HOME") or _HOME / ".local" / "share") / "digitalis" / "wall"
CACHE = Path(os.environ.get("XDG_CACHE_HOME") or _HOME / ".cache") / "digitalis" / "wall"
if os.environ.get("DIGITALIS_WALL_HOME"):          # for tests, or a second library
    DATA = Path(os.environ["DIGITALIS_WALL_HOME"]) / "data"
    CACHE = Path(os.environ["DIGITALIS_WALL_HOME"]) / "cache"
CONF = Path(os.environ.get("XDG_CONFIG_HOME") or _HOME / ".config") / "digitalis" / "wall"
MEDIA = DATA / "media"
VIDEOS, MODELS = MEDIA / "videos", MEDIA / "models"
INDEX = DATA / "library.json"
PROXY, MESH, THUMBS, LOOK_THUMBS = CACHE / "proxy", CACHE / "mesh", CACHE / "thumbs", CACHE / "looks"
REELS = CONF / "reels"

VERSION = 1
VIDEO_EXT = (".mp4", ".m4v", ".mov", ".mkv", ".webm", ".avi", ".gif", ".mpg", ".mpeg", ".ts", ".m2ts",
             ".ogv", ".wmv", ".flv", ".3gp")
MODEL_EXT = (".obj", ".ply", ".stl", ".glb", ".gltf")
COPY_LIMIT = 1 << 30            # bytes; ADD uses a larger file where it is
MODEL_LIMIT = 1 << 30           # bytes; a larger model is refused
BUILTINS = ("knot", "teapot", "terrain")         # meshbake.py --builtin generates them
BUILTIN_NAMES = {"knot": "Knot", "teapot": "Teapot", "terrain": "Terrain"}
FITS = ("fill", "panel")
FLOORS = ("grid", "none")
RIG_IDS = tuple(r for r, _ in labels.RIGS)
TRANSITION_IDS = tuple(t for t, _ in labels.TRANSITIONS)
DEFAULT_FEED_LOOK, MONO_FEED_LOOK, DEFAULT_MESH_LOOK, DEFAULT_RIG = "grade", "glyph", "scan", "orbit"
# The states of a clip or model, as its tile and the menus show them.
READY, IMPORTING, ERROR, MISSING = "ready", "importing", "error", "missing"

# Words in a file name that say nothing about what the clip shows. An id has them only if it needs
# them to tell two clips apart.
CODEC_WORDS = {"h264", "h265", "x264", "x265", "avc", "avc1", "hevc", "hvc1", "vp8", "vp9", "av1", "mpeg4",
               "xvid", "divx", "prores", "dnxhd", "webm", "mkv", "mp4", "mov", "aac", "opus", "10bit", "8bit"}
CODEC_SHOWN = {"h264": "H.264", "h265": "H.265", "hevc": "HEVC", "vp9": "VP9", "av1": "AV1", "x264": "x264",
               "x265": "x265", "prores": "ProRes"}


# ───────────────────────────────────────────────────────────── ids and names
ID_MAX = 48                      # characters, as REEL_ID; the index drops an id over 64


def slug(text: str) -> tuple[str, list[str]]:
    """Return an id made of a file name's words, and the codec words left out of it.

    Accents come off (Été is ete), and so does any script that an id can't spell.
    """
    plain = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    words = [w for w in re.split(r"[^a-z0-9]+", plain.lower()) if w]
    kept = [w for w in words if w not in CODEC_WORDS]
    return "-".join(kept or words)[:ID_MAX].strip("-") or "item", [w for w in words if w in CODEC_WORDS]


def unique_id(base: str, taken, extra: list[str] = ()) -> str:
    """Return base, or base with its left-out words (sea-hevc), or base-2, base-3 and so on.

    Like base (slug), it has ID_MAX characters at most.
    """
    if base not in taken:
        return base
    cand, n = "-".join([base, *extra]), 1
    while cand in taken or len(cand) > ID_MAX:
        n += 1
        cand = f"{base[:ID_MAX - 1 - len(str(n))].rstrip('-')}-{n}"
    return cand


def humanise(ident: str) -> str:
    """Return an id as a first name: 'bbb-meadow-1080p60-hevc' is 'Bbb Meadow 1080p60 HEVC'."""
    out = []
    for w in ident.split("-"):
        if w in CODEC_SHOWN:
            out.append(CODEC_SHOWN[w])
        elif any(c.isdigit() for c in w):
            out.append(w)
        else:
            out.append(w[:1].upper() + w[1:])
    return " ".join(out) or ident


def name_of(stem: str, ident: str, taken) -> str:
    """Return a new entry's name: its id's words, or the file's own if the id can't spell them."""
    if stem.isascii():
        return humanise(ident)
    words = [w for w in re.split(r"[\x00-/:-@\[-`{-\x7f\s]+", stem) if w and w.lower() not in CODEC_WORDS]
    own = clean_name(" ".join(w if any(c.isdigit() for c in w) else w[:1].upper() + w[1:] for w in words))
    if not own:
        return humanise(ident)
    n, name = 1, own
    while name in taken:
        n += 1
        name = f"{own} {n}"
    return name


def shown(text) -> str:
    """Return a path as text that can be shown: a replacement sign for bytes that aren't UTF-8."""
    return str(text).encode("utf-8", "surrogateescape").decode("utf-8", "replace")


def not_there(src) -> str:
    """Return the message for an entry whose file is missing, or on a disk that isn't plugged in."""
    return f"The file isn't where it was: {shown(src).replace(str(Path.home()), '~', 1)}"


NAME_MAX = 48
JOINERS = "\u200c\u200d"


def clean_name(name: str) -> str:
    """Return a typed name as one line without control characters, at most NAME_MAX long.

    The two joiners stay: emoji such as a family need them, and so do Persian and Hindi words.
    """
    name = unicodedata.normalize("NFC", str(name))           # macOS writes é in a file's name as two characters
    name = " ".join("".join(c if c.isprintable() or c in JOINERS else " " if c.isspace() else "" for c in name).split()).strip(f" {JOINERS}")
    return name if len(name) <= NAME_MAX else name[:NAME_MAX - 1].rstrip(f" {JOINERS}") + "…"


# ───────────────────────────────────────────────────────────── which one
# Entries and playlists get a token when they are made, because an id, a name and a time can all
# come back on another. Who changes or removes one passes its token (ref), which is compared with
# the lock held. "" means the one that has no token yet, None whichever has the id now.
def new_token() -> str:
    return secrets.token_hex(8)


def ref(lib: dict, table: str, sid: str) -> str:
    """Return the word that names exactly this entry or playlist to a command: clip:ID@TOKEN."""
    who = lib.get(table, {}).get(sid, {}).get("token") or "-"
    return f"{sid}@{who}" if table == "reels" else f"{table[:-1]}:{sid}@{who}"


def named(word: str) -> tuple[str, str | None]:
    """Split a word into what it names and its token. None: no token, because someone typed it."""
    m = re.fullmatch(r"(.+)@([0-9a-f]{16}|-)", word)
    return (m[1], m[2].strip("-")) if m else (word, None)


def _meant(e: dict, token: str | None) -> bool:
    return token is None or (e.get("token") or "") == token


# ───────────────────────────────────────────────────────────── the index
def _empty() -> dict:
    return {"version": VERSION, "clips": {}, "models": {}, "ignored": []}


def _parse(data: bytes) -> tuple[dict, bool]:
    """Return the index in a file's bytes, and whether it holds all that was in them."""
    try:
        raw = json.loads(data)
    except ValueError:
        raw = None
    lib = _clean_index(raw)
    return lib, _whole(raw, lib)


def _read_index() -> dict:
    """Return the index for a lookup. It is empty if there is no file, or none that can be read."""
    return _index_read()[0]


def _index_read() -> tuple[dict, str]:
    """Return the index and what is wrong with its file ('' if nothing, or if there is no file yet).

    Show that message, so that an unreadable library isn't taken for an empty one.
    """
    try:
        lib, whole = _parse(INDEX.read_bytes())
    except FileNotFoundError:
        return _empty(), ""
    except OSError:
        return _empty(), "library.json couldn't be opened, so your videos and models aren't shown."
    if whole:
        return lib, ""
    if lib["clips"] or lib["models"]:
        return lib, "library.json is damaged. What could be read of it is shown."
    return lib, "library.json is damaged, and none of it could be read."


def _index_now() -> dict:
    """Return the index for acting on what it lacks. Raise ImportFailed if it can't all be read."""
    try:
        lib, whole = _parse(INDEX.read_bytes())
    except FileNotFoundError:
        return _empty()
    except OSError:
        whole = False
    if not whole:
        raise ImportFailed("library.json couldn't be read.")
    return lib


def _index_to_edit() -> dict:
    """Return the index that a change starts from, because the result will replace the file.

    Raise OSError if it can't be read. If only part of it makes sense (an edit by hand, a disk
    error), keep a copy first, because the change loses the rest.
    """
    try:
        data = INDEX.read_bytes()
    except FileNotFoundError:
        return _empty()
    lib, whole = _parse(data)
    if not whole:
        _keep_broken(data)
    return lib


def _write_index(lib: dict) -> None:
    _tokens(lib)
    _write_json(INDEX, lib)


def _tokens(lib: dict) -> bool:
    """Give a token to entries from before there were tokens. Return whether any needed one.

    Only for writing: a change meant for an entry without a token is compared with the file.
    """
    bare = [(e, k) for t in ("clips", "models") for e in lib[t].values() if not e.get("builtin")
            for k in ("token", "import") if not e.get(k)]
    for e, k in bare:
        e[k] = new_token()
    return bool(bare)


def give_tokens() -> None:
    """Write missing tokens now, for the manager, which is about to name entries by them."""
    if _tokens(_read_index()):
        with contextlib.suppress(OSError), editing():
            pass


def _whole(raw, lib: dict) -> bool:
    """Return whether _clean_index left out nothing of the file."""
    if not isinstance(raw, dict) or not raw.keys() <= lib.keys():      # a misspelt table
        return False
    return (all(isinstance(raw.get(t, {}), dict) and len(raw.get(t, {})) == len(lib[t])
                and all({**lib[t][k], **e} == lib[t][k] for k, e in raw.get(t, {}).items()) for t in ("clips", "models"))
            and isinstance(raw.get("ignored", []), list) and len(raw.get("ignored", [])) == len(lib["ignored"]))


def _keep_broken(data: bytes) -> None:
    """Keep a copy of a damaged index as library.json.broken-DATE, once for the same contents."""
    base, n = f"{INDEX.name}.broken-{time.strftime('%Y%m%d-%H%M%S')}", 1
    if any(f.read_bytes() == data for f in INDEX.parent.glob(f"{INDEX.name}.broken-*")):
        return
    while True:
        aside = INDEX.with_name(base + (f"-{n}" if n > 1 else ""))
        try:
            with open(aside, "xb") as f:
                f.write(data)
            break
        except FileExistsError:
            n += 1
        except OSError:
            aside.unlink(missing_ok=True)
            raise
    print(f"digitalis: Part of library.json couldn't be read. It is kept as it was in {aside}", file=sys.stderr)


TEXTS = {"name", "state", "src", "proxy", "proxy_why", "baked", "poster", "look", "strip", "token", "import", "error", "codec"}
NUMBERS = {"used", "added", "dur", "fps", "w", "h", "tris"}
TABLES = {"probe", "mesh"}


def _fits(k: str, v) -> bool:
    """Return whether an entry's value has the type that its readers count on."""
    if k in NUMBERS:
        return type(v) in (int, float) and abs(v) < 1e15        # false for nan too
    if k == "pid":
        return type(v) is int and 0 < v < 1 << 31               # 0 and -1 aren't one process
    if k in TEXTS and isinstance(v, str):
        try:
            os.fsencode(v)                                      # half of a pair of escapes is no text
        except UnicodeEncodeError:
            return False
    return isinstance(v, str if k in TEXTS else dict if k in TABLES else list if k == "layers" else object)


def _entry(k: str, e: dict) -> dict:
    """Return an entry without the values that don't fit, so that one of them doesn't stop the rest."""
    out = {f: v for f, v in e.items() if _fits(f, v)}
    for t in TABLES & out.keys():
        out[t] = {f: v for f, v in out[t].items() if _fits(f, v)}
    return {"name": humanise(k), **out}


def _clean_index(raw) -> dict:
    lib = _empty()
    if not isinstance(raw, dict):
        return lib
    for table in ("clips", "models"):
        got = raw.get(table)
        for k, v in (got.items() if isinstance(got, dict) else ()):
            if isinstance(k, str) and isinstance(v, dict) and re.fullmatch(r"[a-z0-9][a-z0-9-]{0,63}", k):
                lib[table][k] = _entry(k, v)
    ign = raw.get("ignored")
    lib["ignored"] = [s for s in ign if isinstance(s, str)] if isinstance(ign, list) else []
    return lib


def _builtin_models() -> dict:
    """Return the models that are always there; meshbake generates them at first use."""
    out = {}
    for b in BUILTINS:
        baked = MESH / f"{b}.dgmesh"
        out[b] = {"name": BUILTIN_NAMES[b], "collection": "built-in", "builtin": True, "state": READY,
                  "baked": str(baked), "look": DEFAULT_MESH_LOOK, "added": 0}
    return out


def load(with_reels: bool = True) -> dict:
    """Return {"version", "clips": {id: {...}}, "models": {...}, "reels": {...}}.

    Built-in models come last, and states are as of now (_live_state). "trouble" is there only if
    the index couldn't all be read, and says why.
    """
    lib, trouble = _index_read()
    if trouble:
        lib["trouble"] = trouble
    for table in ("clips", "models"):
        for e in lib[table].values():
            _live_state(e)
    for k, v in _builtin_models().items():           # the index has only what was last used of them
        kept = lib["models"].get(k) or {}
        lib["models"][k] = {**v, **{f: kept[f] for f in ("used", "look", "layers", "strip") if f in kept}}
    if with_reels:
        lib["reels"] = reels()
    return lib


def _live_state(e: dict) -> None:
    """Set an entry's state to what it is now: its file or its importing process may be gone."""
    st = e.get("state")
    if st == IMPORTING:
        if not _importing(e):
            e["state"], e["error"] = ERROR, CUT_OFF
        return
    src = e.get("src")
    if src and not e.get("builtin") and not Path(src).exists() and st in (READY, MISSING):
        e["state"] = MISSING
    elif st == MISSING and src and Path(src).exists():
        e["state"] = READY


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _born(pid: int) -> int:
    return int(procs.born(pid) or 0)


def _importing(e: dict) -> bool:
    """Return whether the process that is importing an entry still runs."""
    pid, born = e.get("pid"), e.get("born")
    return (e.get("state") == IMPORTING and isinstance(pid, int) and _alive(pid)
            and (not born or born == _born(pid)))


@contextlib.contextmanager
def editing():
    """Read the index, change it and write it back in one step, as a context manager.

    Don't hold it during a probe or a conversion. An exception writes nothing. Without this, an
    import and a rename in the manager could undo each other's change.
    """
    with _locked():
        lib = _index_to_edit()
        yield lib
        _write_index(lib)


@contextlib.contextmanager
def _locked(folder: Path | None = None):
    """Let one writer at a time change the index, or the files in `folder`. Blocks until it is free.

    REELS has a lock of its own, because a second library (DIGITALIS_WALL_HOME) shares the
    playlists.
    """
    folder = folder or DATA
    folder.mkdir(parents=True, exist_ok=True)
    with open(folder / ".lock", "w") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield


def _write_json(path: Path, obj) -> None:
    """Replace a file atomically, so that a reader never sees half of it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        try:
            data = (json.dumps(obj, indent=1, ensure_ascii=False) + "\n").encode()
        except UnicodeEncodeError:                       # a file name that isn't UTF-8 (from an old zip)
            data = (json.dumps(obj, indent=1) + "\n").encode()
        tmp.write_bytes(data)
        tmp.replace(path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def clip(cid: str) -> dict | None:
    return load(with_reels=False)["clips"].get(cid)


def model(mid: str) -> dict | None:
    return load(with_reels=False)["models"].get(mid)


def recent(lib: dict, table: str, n: int = 6) -> list[str]:
    """Return the ids of the n entries of `table` that can play and were last used (or added)."""
    rows = [(e.get("used") or e.get("added") or 0, k) for k, e in lib.get(table, {}).items()
            if e.get("state") == READY]
    rows.sort(key=lambda r: (-r[0], r[1]))
    return [k for _t, k in rows[:n]]


def play_path(c: dict) -> Path:
    """Return the file that a clip plays from: its proxy if there is one, or the file itself."""
    p = c.get("proxy")
    return Path(p) if p and Path(p).exists() else Path(c.get("src", ""))


def find(lib: dict, word: str) -> tuple[str, str] | None:
    """Return (table, id) of the clip or model that a word names: by id first, then by name."""
    w = str(word).strip()
    for table in ("clips", "models"):
        if w in lib.get(table, {}):
            return table, w
    low = clean_name(w).lower()
    for table in ("clips", "models"):
        for k, e in lib.get(table, {}).items():
            if clean_name(e.get("name", "")).lower() == low:
                return table, k
    return None


def entry_at(lib: dict, word: str) -> tuple[str, str]:
    """Return (table, id) of the entry that a word names, in order to change it.

    In an old index a video and a model can share an id. Then only video:ID or model:ID will do,
    because nothing is guessed before a removal. Built-in models count even if the index lacks them.
    """
    word, token = named(str(word))
    kind, _, sid = word.rpartition(":")
    kind = "clip" if kind == "video" else kind
    tables = [t for t in ("clips", "models") if kind in ("", t[:-1]) and (sid in lib[t] or t == "models" and sid in BUILTINS)
              and _meant(lib[t].get(sid, {}), token)]
    if not tables:
        raise ImportFailed(f"There's nothing called {word!r} in the library.\n  digitalis wall list shows what there is." if token is None else
                           f"{sid!r} is gone already, or another one has its ID now.\n  digitalis wall list shows what there is.")
    if len(tables) > 1:
        raise ImportFailed(f"A video and a model share this ID.\n  Write video:{sid} or model:{sid}.")
    return tables[0], sid


# ───────────────────────────────────────────────────────────── reels
REEL_ID = re.compile(r"[a-z0-9][a-z0-9-]{0,47}")


def reels() -> dict[str, dict]:
    """Return every reel by id (its file name). Files that can't be parsed are skipped."""
    out = {}
    try:
        files = sorted(REELS.glob("*.json"))
    except OSError:
        return out
    for f in files:
        if not REEL_ID.fullmatch(f.stem):
            continue
        try:
            r = json.loads(f.read_text())
        except (OSError, ValueError):
            continue
        if isinstance(r, dict):
            out[f.stem] = clean_reel(r, f.stem)
    # By name, and "List 2" before "List 10".
    return dict(sorted(out.items(), key=lambda kv: ([(int(x or 0), y) for x, y in re.findall(r"(\d*)(\D*)", fold(kv[1]["name"]))], kv[0])))


# The types in an item of a playlist. `dur` is a number or a word (media.Reel.length).
ITEM_TYPES = {**dict.fromkeys(("kind", "scene", "clip", "model", "path", "look", "rig", "floor", "fit", "transition"), str),
              "looks": list, "layers": (list, str), "params": dict, "every": (int, float)}


def clean_reel(r: dict, rid: str = "") -> dict:
    """Return a reel with every field of the right type. Items that aren't dicts are dropped.

    A scene under another name, or a former one, gets its ID. One that isn't there keeps its name.
    """
    items = [{k: v for k, v in i.items() if isinstance(v, ITEM_TYPES.get(k, object))}
             for i in r["items"] if isinstance(i, dict)] if isinstance(r.get("items"), list) else []
    for i in items:
        if "scene" in i:
            i["scene"] = labels.wall_id(i["scene"]) or i["scene"]
        if isinstance(i.get("layers"), str):
            i["layers"] = i["layers"].split("+")
        if "dur" in i and (d := clean_dur(i["dur"])) != i["dur"]:
            i["dur"] = d                    # "2m" is 120.0
            if d is None:
                del i["dur"]
        if "every" in i and not 2 <= i["every"] <= 3600:       # as resolve() has it
            del i["every"]
    return {"name": clean_name(r.get("name") or rid) or rid,
            "order": r.get("order") if r.get("order") in ("loop", "shuffle") else "loop",
            "transition": r.get("transition") if r.get("transition") in TRANSITION_IDS else "cut",
            "on_kick": bool(r.get("on_kick", True)),
            "items": items,
            # One written by hand gets its token when it is first changed.
            **({"token": r["token"]} if r.get("token") and isinstance(r["token"], str) else {})}


def save_reel(rid: str, reel: dict) -> dict:
    """Write a playlist over the one there and return it. Use edit_reel or new_reel instead."""
    if not REEL_ID.fullmatch(rid):
        raise ValueError("A playlist's ID has 1–48 characters, a–z, 0–9 or -, and doesn't start with -.")
    reel = {"token": new_token(), **clean_reel(reel, rid)}
    _write_json(REELS / f"{rid}.json", reel)
    return reel


def _reel_now(rid: str, token: str | None) -> dict | None:
    """Return a playlist as its file is, None if it isn't the one meant. Hold REELS' lock."""
    try:
        r = json.loads((REELS / f"{rid}.json").read_bytes()) if REEL_ID.fullmatch(rid) else None
    except (OSError, ValueError):
        return None
    return clean_reel(r, rid) if isinstance(r, dict) and _meant(r, token) else None


def edit_reel(rid: str, change, token: str | None = None) -> dict | None:
    """Read a playlist, change it with change(reel) and write it back, in one step as in editing().

    Return it as written, None if it isn't there (_reel_now). A change that raises writes nothing.
    """
    with _locked(REELS):
        if (r := _reel_now(rid, token)) is None:
            return None
        change(r)
        return save_reel(rid, r)


def new_reel(name: str, items: list = (), only: bool = False) -> str | None:
    """Make a playlist and return its id, which no other file has, not even a damaged one.

    With `only`, return None if there is one of that name by now.
    """
    with _locked(REELS):
        if only and any(r["name"].lower() == name.lower() for r in reels().values()):
            return None
        taken = {f.stem for f in REELS.iterdir()} if REELS.is_dir() else set()
        rid = unique_id(slug(name)[0], taken)
        save_reel(rid, {"name": name, "items": list(items)})
        return rid


def remove_reel(rid: str, token: str | None = None) -> bool:
    with contextlib.suppress(OSError), _locked(REELS):     # or a writer that read it before writes it back
        if _reel_now(rid, token) is not None:
            (REELS / f"{rid}.json").unlink()
            return True
    return False


DUR = re.compile(r"(\d+(?:\.\d+)?)(s|m)?$|0*[1-9]\d*x$|clip$|rig$")


def clean_dur(d):
    """Return a reel item's length: seconds, 'clip', 'rig' or 'Nx'; None if it isn't one."""
    if isinstance(d, (int, float)) and not isinstance(d, bool):
        return float(d) if 1 <= d <= 86400 else None
    m = DUR.fullmatch(str(d).strip().lower())
    if not m:
        return None
    if m.group(1):
        v = float(m.group(1)) * (60 if m.group(2) == "m" else 1)
        return v if 1 <= v <= 86400 else None
    return str(d).strip().lower()


# ───────────────────────────────────────────────────────────── looks
def _lookmeta():
    try:
        import lookmeta
        return lookmeta
    except ImportError:
        return None


def looks(source: str | None = None) -> dict:
    """Return the effects that a source can take ({id: LookMeta}), without the layers."""
    lm = _lookmeta()
    if lm is None:
        return {}
    try:
        return {k: m for k, m in lm.looks(source).items() if getattr(m, "role", "base") != "layer"}
    except Exception:                                # a broken look file must not stop the command
        return {}


def layers(source: str | None = None) -> dict:
    """Return the layers that can be drawn over an effect ({id: LookMeta}), in stack order."""
    fn = getattr(_lookmeta(), "layers", None)
    if fn is None:
        return {}
    try:
        return dict(fn(source))
    except Exception:
        return {}


def scene_base(sid: str):
    """Return a scene's stand-in effect, for `stackable`, or None."""
    fn = getattr(_lookmeta(), "scene_base", None)
    try:
        return fn(sid) if fn is not None else None
    except Exception:
        return None


def stackable(layer, base, source: str) -> bool:
    """Return whether this layer goes over this effect on this source, by the wallpaper's own rule.

    For a scene, `source` is "scene" and `base` is scene_base(id).
    """
    fn = getattr(_lookmeta(), "stackable", None)
    if fn is None or layer is None or base is None:
        return False
    try:
        return bool(fn(layer, base, source))
    except Exception:
        return False


def max_layers() -> int:
    return int(getattr(_lookmeta(), "MAX_LAYERS", 4) or 4)


# ───────────────────────────────────────────────────────────── resolve
def resolve(item: dict, lib: dict | None = None) -> tuple[dict, str]:
    """Check an item. Return (the item made clean, '' or the reason why it can't play).

    The commands and the wallpaper both use this, so what one accepts the other plays.
    """
    if not isinstance(item, dict):
        return {"kind": "scene", "scene": labels.SCENES[0][0]}, "That isn't a wallpaper."
    kind = item.get("kind", "scene")
    if kind == "scene":
        sid = labels.wall_id(item.get("scene", ""))
        if not sid or sid in ("feed", "mesh", "reel"):
            return {"kind": "scene", "scene": labels.SCENES[0][0]}, f"There's no scene called {item.get('scene')!r}.\n  digitalis wall list scenes shows them all."
        out = {"kind": "scene", "scene": sid}
        params = item.get("params") if isinstance(item.get("params"), dict) else {}
        if (mine := labels.own_scene(sid)) is not None:
            if mine.error:
                return out, f"{mine.name} can't be drawn.\n  {_lookmeta().fault(mine)}"
            out["params"] = {sid: _lookmeta().clean(mine, params.get(sid))}
        # The layers over a scene, by the wallpaper's own rule. Without any, it keeps its two keys.
        stack = getattr(_lookmeta(), "clean_stack", None)
        given = item.get("layers")
        given = [w for w in given.split("+") if w] if isinstance(given, str) else \
            [str(w) for w in given if isinstance(w, str)] if isinstance(given, (list, tuple)) else []
        if stack is not None and given and layers("scene"):
            try:
                ids, lp = stack("scene", sid, given, params)
            except Exception:
                ids, lp = [], {}
            if ids:
                out["layers"] = list(ids)
                out["params"] = {**out.get("params", {}), **{k: v for k, v in lp.items() if k in ids}}
        return _reel_fields(item, out), ""
    if kind == "reel":
        rid = str(item.get("name") or item.get("reel") or "")
        rs = (lib or {}).get("reels") if lib and "reels" in lib else reels()
        return {"kind": "reel", "name": rid}, "" if rid in rs else f"There's no playlist called {rid!r}.\n  digitalis wall list playlists shows yours."
    if kind not in ("feed", "mesh"):
        return {"kind": "scene", "scene": labels.SCENES[0][0]}, f"There's no kind of wallpaper called {kind!r}.\n  digitalis wall list shows what there is."
    lib = lib if lib is not None else load(with_reels=False)
    key, table = ("clip", "clips") if kind == "feed" else ("model", "models")
    sid = str(item.get(key) or "")
    entry = lib[table].get(sid)
    why = ""
    if entry is None:
        why = f"There's no {'video' if kind == 'feed' else 'model'} called {sid!r} in the library."
    elif entry.get("state") == MISSING:
        why = f"{not_there(entry.get('src', '?'))}\n  If it only moved, point to it with LOCATE… in the wallpaper manager."
    elif entry.get("state") == IMPORTING:
        why = f"{entry.get('name', sid)} is still being imported."
    elif entry.get("state") == ERROR:
        why = f"{entry.get('name', sid)} couldn't be imported. {entry.get('error', '')}".rstrip()
    default_look = (entry or {}).get("look") or (DEFAULT_FEED_LOOK if kind == "feed" else DEFAULT_MESH_LOOK)
    out: dict = {"kind": kind, key: sid}
    known = looks(kind)
    look = str(item.get("look") or default_look).lower()
    if look in ("cycle", "shuffle"):
        out["look"] = look
        seq = [str(x).lower() for x in item.get("looks", []) if isinstance(x, str)] if isinstance(item.get("looks"), list) else []
        out["looks"] = [x for x in seq if not known or x in known]
        every = item.get("every", 10)
        out["every"] = float(every) if isinstance(every, (int, float)) and 2 <= every <= 3600 else 10.0
    else:
        if known and look not in known:
            # Only a look asked for by name is an error. One that a clip remembers may be from a
            # look file since removed, and gives way to the default.
            if item.get("look") and look != str((entry or {}).get("look") or "").lower():
                why = why or f"There's no {dict(labels.KINDS)[kind].lower()} effect called {look!r}.\n  digitalis wall list effects shows them all."
            fallback = DEFAULT_FEED_LOOK if kind == "feed" else DEFAULT_MESH_LOOK
            look = fallback if fallback in known else next(iter(known))
        out["look"] = look
    params = item.get("params") if isinstance(item.get("params"), dict) else {}
    clean_params = {}
    lm = _lookmeta()
    for lid, given in params.items():
        if not isinstance(given, dict):
            continue
        if lid == "rig":
            clean_params["rig"] = clean_rig(given)
            continue
        meta = known.get(lid)
        if meta is not None and lm is not None:
            try:
                clean_params[lid] = lm.clean(meta, given)
            except Exception:
                continue
        elif not known:                               # no headers to check against: keep plain values
            clean_params[lid] = {k: v for k, v in given.items() if isinstance(k, str) and isinstance(v, (int, float, str, bool))}
    out["params"] = clean_params
    if kind == "feed":
        out["fit"] = item.get("fit") if item.get("fit") in FITS else "fill"
        out["overlay"] = bool(item.get("overlay", False))
    # The layers over the effect: lookmeta.clean_stack says which exist, go over this effect, in
    # what order, and cleans their settings. A feed's old "overlay" (the tracking boxes) is the
    # layer boxes.
    given = item.get("layers")
    given = [w for w in given.split("+") if w] if isinstance(given, str) else \
        [str(w) for w in given if isinstance(w, str)] if isinstance(given, (list, tuple)) else []
    stack = getattr(lm, "clean_stack", None)
    if stack is not None:
        if out.get("overlay") and "boxes" in layers(kind):
            given, out["overlay"] = [*given, "boxes"], False
        try:
            ids, lp = stack(kind, None if out["look"] in ("cycle", "shuffle") else out["look"], given, params)
        except Exception:                             # a broken layer file: the effect still plays
            ids, lp = [], {}
        out["layers"] = list(ids)
        out["params"].update({k: v for k, v in lp.items() if k in ids})
    elif given:                                       # no rule to check against: keep them as they are
        out["layers"] = given
    if kind == "mesh":
        out["rig"] = item.get("rig") if item.get("rig") in RIG_IDS else DEFAULT_RIG
        out["floor"] = item.get("floor") if item.get("floor") in FLOORS else "grid"
    return _reel_fields(item, out), why


def carry(kind: str, sid: str, using: dict | None, last: dict | None = None) -> dict:
    """Return the item for a newly picked clip or model, with what is in use carried over to it.

    `using` is the item in use. From one of this kind everything is taken, from the other kind its
    layers and its effect, if this kind has it. The rest comes from `last`, this kind's last item
    (state.json's wall_feed or wall_mesh). resolve() must still drop what doesn't fit.
    """
    key = "clip" if kind == "feed" else "model"
    using = using if isinstance(using, dict) and using.get("kind") in ("feed", "mesh") else None
    last = last if isinstance(last, dict) else {}
    if using is not None and using["kind"] == kind:
        item = {k: v for k, v in using.items() if k not in ("dur", "transition")}   # those belong to a playlist
        item["params"] = {k: dict(v) for k, v in (using.get("params") or {}).items() if isinstance(v, dict)}
        item[key] = sid
        return item
    params = {k: dict(v) for k, v in (last.get("params") or {}).items() if isinstance(v, dict)}
    item = {"kind": kind, key: sid, "params": params}
    for k in ("fit", "overlay") if kind == "feed" else ("rig", "floor"):
        if k in last:
            item[k] = last[k]
    if last.get("look"):
        item["look"] = last["look"]
        if last["look"] in ("cycle", "shuffle"):
            item |= {k: last[k] for k in ("looks", "every") if k in last}
    item["layers"] = list(last.get("layers") or [])
    if using is not None:
        theirs = {k: v for k, v in (using.get("params") or {}).items() if isinstance(v, dict)}
        look = str(using.get("look") or "")
        here, there = looks(kind).get(look), looks(using["kind"]).get(look)
        if here is not None:
            item["look"] = look
            item.pop("looks", None), item.pop("every", None)
            # The settings fit only if it is the same file: a video effect that draws models as well.
            if there is not None and getattr(here, "path", None) == getattr(there, "path", None) and look in theirs:
                params[look] = dict(theirs[look])
        over = [x for x in using.get("layers") or [] if isinstance(x, str)]
        item["layers"] = over
        for lid in over:
            if lid in theirs:
                params[lid] = dict(theirs[lid])
    return item


def rig_params() -> tuple:
    """Return rigs.PARAMS: (name, kind, lowest, highest, default, label, choices) for each."""
    try:
        import rigs
        return tuple(rigs.PARAMS)
    except (ImportError, AttributeError):
        return ()


def clean_rig(given: dict) -> dict:
    """Return a camera's settings, checked against rigs.PARAMS. Unknown names are dropped."""
    spec = {p[0]: p for p in rig_params()}
    out = {}
    for k, v in given.items():
        if not isinstance(k, str) or isinstance(v, (dict, list)):
            continue
        if not spec:
            out[k] = v
            continue
        p = spec.get(k)
        if p is None:
            continue
        _n, kind, lo, hi, _d, _l, choices = p
        if kind == "enum":
            if isinstance(v, float) and v.is_integer():       # `rig.anim=2` from the command line reads as 2.0
                v = int(v)
            if v is False and "off" in choices:               # and `rig.anim=off` as no
                v = "off"
            if str(v).lower() in choices:
                out[k] = str(v).lower()
        elif isinstance(v, (int, float)) and not isinstance(v, bool):
            out[k] = min(hi, max(lo, float(v)))
    return out


def _reel_fields(item: dict, out: dict) -> dict:
    if "dur" in item and (d := clean_dur(item["dur"])) is not None:
        out["dur"] = d
    if item.get("transition") in TRANSITION_IDS:
        out["transition"] = item["transition"]
    return out


def _note(table: str, sid: str, token: str | None, **fields) -> None:
    """Set fields of an entry that nothing depends on. If the index can't be written, do nothing."""
    with contextlib.suppress(OSError), editing() as lib:
        if table == "models" and sid in BUILTINS:
            lib[table].setdefault(sid, {"builtin": True})
        if sid in lib[table] and _meant(lib[table][sid], token):
            lib[table][sid].update(fields)


def touch(table: str, sid: str, token: str | None = None) -> None:
    """Note that an entry was just picked: the panels list the last used first."""
    _note(table, sid, token, used=round(time.time()))


# ───────────────────────────────────────────────────────────── import: the children
class ImportFailed(Exception):
    """An import that can't finish: a plain message, and in `detail` the failed tool's own words."""

    def __init__(self, msg: str = "", detail: str = ""):
        super().__init__(msg)
        self.detail = detail


class Taken(ImportFailed):
    """The entry was removed while this import ran, even if one with its id was added again."""


CUT_OFF = "The import was cut off before it was done."
REMOVED = "It was removed while it was being added."     # Taken's message; the manager doesn't report it


def _os_words(e: OSError) -> str:
    """Return a failed write in plain words."""
    if e.errno in (errno.ENOSPC, errno.EDQUOT):
        return "There's no space left on the disk."
    return f"The library couldn't be saved: {e.strerror or e}."


def render_node() -> str:
    """Return the display GPU's render node, '' if there is none (then without VA).

    It is the only one that an import or playback child may see.
    """
    from common import hw
    gpu = hw.display_gpu()
    fn = getattr(hw, "render_node", None)
    if fn is not None:
        with contextlib.suppress(Exception):
            node = fn(gpu)
            return str(node) if node else ""
    if not gpu:
        return ""
    p = Path(f"/dev/dri/by-path/pci-{gpu['pci']}-render")
    return str(p.resolve()) if p.exists() else ""


def child_env() -> dict:
    """Return the environment for ffmpeg, ffprobe and the baker.

    The widgets' Mesa settings (widget_env in lib/digitalis/gpu.py) and VA on Intel's driver keep
    them from waking the NVIDIA card. Not child_env() of widgets/common/env.py: it removes the EGL
    setting.
    """
    from common import hw
    env = dict(os.environ)
    gpu = hw.display_gpu() or {}
    if gpu.get("driver") in ("i915", "xe"):
        env["LIBVA_DRIVER_NAME"] = "iHD"
    if hw.hybrid_nvidia():
        egl = Path("/usr/share/glvnd/egl_vendor.d/50_mesa.json")
        if egl.exists():
            env["__EGL_VENDOR_LIBRARY_FILENAMES"] = str(egl)
        icds = [str(f) for f in (Path("/usr/share/vulkan/icd.d") / "intel_icd.json",) if f.exists()]
        if icds:
            env["VK_DRIVER_FILES"] = env["VK_ICD_FILENAMES"] = ":".join(icds)
        else:
            env["VK_LOADER_DRIVERS_DISABLE"] = "*nvidia*"
        env["CUDA_VISIBLE_DEVICES"] = ""
    return env


def wrap(cmd: list[str], gpu: bool = False, nice: int = 19) -> list[str]:
    """Return a child's command line: low priority, killed with this process, in a sandbox.

    In the sandbox, /dev/dri is empty or (gpu=True) has only the display GPU's render node, so the
    NVIDIA card can't be opened.
    """
    out = []
    if Path("/usr/bin/bwrap").exists():
        out += ["/usr/bin/bwrap", "--dev-bind", "/", "/", "--tmpfs", "/dev/dri"]
        node = render_node() if gpu else ""
        if node:
            out += ["--dev-bind", node, node]
        out += ["--die-with-parent", "--"]
    if Path("/usr/bin/setpriv").exists():
        out += ["/usr/bin/setpriv", "--pdeathsig", "KILL", "--"]
    return [*out, "nice", "-n", str(nice), *cmd]


def _boxed(rc: int, tail: str, what: str) -> None:
    """Raise ImportFailed if bwrap couldn't make the sandbox: that says nothing about the file."""
    if rc and (why := _last(tail)).startswith("bwrap: "):
        raise ImportFailed(f"Couldn't start {what}, because its sandbox (bwrap) failed.", why)


def _run(cmd: list[str], what: str, timeout: float, claim: Nobody | None = None, env: dict | None = None) -> tuple[int, bytes, str]:
    """Run a child to its end: (its exit status, its output, the end of its stderr)."""
    try:
        with _Child(cmd, what, timeout, env=env, claim=claim) as child:
            out = b"".join(child.output())
        _boxed(child.rc, child.tail, what)
        return child.rc, out, child.tail
    except OSError as e:
        raise ImportFailed(f"Couldn't start {what}: {e.strerror or e}.") from e


def _last(text: str, path=None, n: int = 140) -> str:
    """Return the last line of a tool's output, without its prefix and the file's path."""
    lines = [ln.strip() for ln in (text or "").splitlines() if ln.strip()]
    if not lines:
        return ""
    ln = lines[-1]
    ln = re.sub(r"^\[[^\]]*\]\s*", "", ln)          # "[mov,mp4 @ 0x…] moov atom not found"
    if path is not None and ln.startswith(f"{path}:"):
        ln = ln[len(str(path)) + 1:].strip()        # a path may have spaces and colons in it
    ln = re.sub(r"^/[^:]+:\s*", "", ln)             # "/path/x.mp4: Invalid data …"
    return ln[:n]


def screen_size() -> tuple[int, int]:
    """Return the largest screen in device pixels, which a clip has to cover. Asks Hyprland."""
    try:
        mons = json.loads(subprocess.run(["hyprctl", "-j", "monitors"], capture_output=True, text=True,
                                         timeout=2).stdout)
        sizes = []
        for m in mons:
            if m.get("disabled"):
                continue
            w, h = int(m["width"]), int(m["height"])
            sizes.append((h, w) if int(m.get("transform", 0)) % 2 else (w, h))
        if sizes:
            return max(sizes, key=lambda s: s[0] * s[1])
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
        pass
    return 2560, 1600


# ───────────────────────────────────────────────────────────── import: clips
def _rate(s: str) -> float:
    try:
        a, _, b = str(s).partition("/")
        v = float(a) / float(b or 1)
        return v if 0 < v < 1000 else 0.0
    except (ValueError, ZeroDivisionError):
        return 0.0


def _count(text) -> int:
    """Return a number of ffprobe's, 0 for one that it doesn't know."""
    try:
        return max(0, int(text))
    except (TypeError, ValueError, OverflowError):
        return 0


def probe(path: Path, claim: Nobody | None = None) -> dict:
    """Return what a video file holds, from ffprobe. Blocks for up to 20 s.

    "w" and "h" are as shown: turned by "rotate", and with square pixels ("stretched" if they
    weren't). Colour tags ("range", "space", "primaries", "transfer") are '' where the file has
    none. "dur" is in seconds. Raise ImportFailed with ffprobe's own reason if it can't read the
    file.
    """
    big = path.stat().st_size > (512 << 20)
    cmd = ["ffprobe", "-v", "error", "-protocol_whitelist", "file", "-show_streams", "-show_format",
           *([] if big else ["-count_packets"]), "-of", "json", str(path)]
    rc, out, err = _run(wrap(cmd), "ffprobe", 20, claim)
    try:
        d = json.loads(out or b"{}")
    except ValueError:
        d = {}
    vs = [s for s in d.get("streams", []) if s.get("codec_type") == "video"
          and not (s.get("disposition") or {}).get("attached_pic")]
    if rc != 0 or not vs:
        why = _last(err, path) or ("there is no video in it" if d.get("streams") else "not a video ffprobe can read")
        raise ImportFailed("There's no video in this file that ffmpeg can read.", f"ffprobe: {why}")
    v = vs[0]
    fmt = d.get("format") or {}
    r_rate, avg = _rate(v.get("r_frame_rate", "0/1")), _rate(v.get("avg_frame_rate", "0/1"))
    fps = avg or r_rate
    dur = 0.0
    for src in (v.get("duration"), fmt.get("duration")):
        with contextlib.suppress(TypeError, ValueError):
            dur = dur or (x if (x := float(src)) < 1e9 else 0.0)        # not nan or inf
    frames = _count(v.get("nb_read_packets")) or _count(v.get("nb_frames"))
    if not fps and frames and dur:
        fps = frames / dur
    pix = str(v.get("pix_fmt") or "")
    bits = _count(v.get("bits_per_raw_sample")) or (10 if "10" in pix else 12 if "12" in pix else 8)
    w, h = _count(v.get("width")), _count(v.get("height"))
    # DVD and TV recordings have pixels that aren't square. Within 1 %, it is rounding.
    sar = _rate(str(v.get("sample_aspect_ratio") or "").replace(":", "/")) or 1.0
    if stretched := abs(sar - 1) > 0.01:
        w = round(w * sar)
    rot = 0
    for sd in v.get("side_data_list") or []:
        with contextlib.suppress(TypeError, ValueError):
            rot = int(sd.get("rotation", 0)) or rot
    if rot % 180:
        w, h = h, w
    if not (w and h):
        raise ImportFailed("This video doesn't say how large its picture is.")
    if dur < 0.001:
        raise ImportFailed("This video doesn't say how long it is, so it can't be looped.")
    # Compare the packets with what the header promises. A download that stopped can still have its
    # whole index, if that comes first (faststart). It would fail on every loop.
    if not big and frames and fps and frames < 0.9 * fps * dur - 2:
        raise ImportFailed(f"This file looks cut short: {frames / fps:.1f} s of a {dur:.1f} s video are there.")
    return {"codec": v.get("codec_name", "?"), "profile": v.get("profile", ""), "w": w, "h": h,
            "fps": round(fps, 3), "dur": round(dur, 3), "pix": pix, "bits": bits, "rotate": rot, "stretched": stretched,
            **{k: "" if (c := v.get(f"color_{k}")) in (None, "unknown", "reserved") else c for k in ("range", "space", "primaries", "transfer")},
            "container": fmt.get("format_name", ""), "vfr": bool(r_rate and avg and abs(r_rate - avg) > 0.01 * r_rate),
            "frames": frames, "audio": any(s.get("codec_type") == "audio" for s in d.get("streams", []))}


def cover(w: int, h: int, screen: tuple[int, int]) -> tuple[int, int]:
    """Return the size, with even sides, at which a w x h clip still covers the screen. Never up."""
    s = min(1.0, max(screen[0] / w, screen[1] / h))
    return max(2, round(w * s / 2) * 2), max(2, round(h * s / 2) * 2)


# HLG and PQ, as phones record: the transfer functions that an SDR screen can't show.
HDR = ("arib-std-b67", "smpte2084")


def proxy_reason(info: dict, screen: tuple[int, int]) -> str:
    """Return why a clip can't play as it is, '' if it can.

    What plays is H.264 or HEVC in MP4 or MOV, 8-bit 4:2:0 SDR. It has square pixels, a constant
    frame rate of 60 fps at most, and is no larger than it takes to cover the screen.
    """
    if info.get("transfer") in HDR:
        return "HDR"
    if info["codec"] not in ("h264", "hevc"):
        return {"vp9": "VP9", "av1": "AV1", "gif": "a GIF"}.get(info["codec"], info["codec"].upper())
    if info["pix"] not in ("yuv420p", "yuvj420p") or info["bits"] != 8:
        return f"{info['bits']}-bit {info['pix']}"
    if not any(c in info["container"] for c in ("mp4", "mov")):
        return "not in MP4"
    if info["vfr"]:
        return "variable frame rate"
    if info.get("rotate"):
        return "rotated"
    if info.get("stretched"):
        return "non-square pixels"
    if cover(info["w"], info["h"], screen) != (info["w"] - info["w"] % 2, info["h"] - info["h"] % 2):
        return f"{info['w']} × {info['h']} is larger than the screen needs"
    if info["fps"] > 61:
        return f"{info['fps']:.0f} fps"
    return ""


def import_of(e: dict) -> str | None:
    """Return the token of the import that made an entry's files, None while one is running."""
    return None if e.get("state") == IMPORTING else e.get("import")


class Nobody:
    """The hold for files that belong to no entry of the index (a built-in model): never lost."""

    def __init__(self, token: str = ""):
        self.token = token or new_token()

    def working(self, dst: Path) -> Path:
        """Return a file's name until it is whole, which no other import uses and sweep() knows."""
        return dst.with_name(f".{dst.stem}.{os.getpid()}-{self.token}{dst.suffix}")

    def held(self) -> bool:
        return True

    def put(self, made: Path, dst: Path) -> None:
        """Give a finished file its name."""
        os.replace(made, dst)


class Claim(Nobody):
    """A hold on an entry, by the token of its import.

    With importing=True it is that import's while it runs. With False it is for making something
    again of the same file once the import is done: a strip, or a mesh gone from the cache.
    """

    def __init__(self, table: str, sid: str, of: str | None, importing: bool = True):
        super().__init__(of if importing and of else "")
        self.table, self.sid, self.of, self.importing = table, sid, of, importing

    def entry(self, lib: dict) -> dict:
        """Return the entry. Raise Taken if it is gone, or was imported again."""
        e = lib[self.table].get(self.sid)
        if e is None or e.get("import") != self.of or (e.get("state") == IMPORTING) != self.importing:
            raise Taken(REMOVED)
        return e

    def held(self) -> bool:
        try:
            return bool(self.entry(_index_now()))
        except ImportFailed as e:                    # an unreadable index doesn't mean it is gone
            return not isinstance(e, Taken)

    def put(self, made: Path, dst: Path) -> None:
        """Give a file the entry's name, but only while the entry is still of this import."""
        with _locked():
            self.entry(_index_now())
            os.replace(made, dst)


class _Child:
    """A child process that is read as it writes and can't run for ever.

    A thread kills it after `total` seconds, after `quiet` seconds without moved(), or within LOOK
    of the removal of the entry it works for (`claim`). It has to be a thread, because reading
    blocks, and a stuck child may never write a line.
    """
    LOOK = 1.0                                       # s between two looks at the clock and the entry

    def __init__(self, cmd: list[str], what: str, total: float, quiet: float = 0.0, env: dict | None = None, claim: Nobody | None = None):
        self.what, self.total, self.quiet, self.over = what, total, quiet, ""
        self.claim, self.taken = claim or Nobody(), False
        self.proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                     env=env or child_env(), stdin=subprocess.DEVNULL, process_group=0)
        self.err: collections.deque[bytes] = collections.deque(maxlen=20)
        self.t0 = self.last = time.monotonic()
        self.done = threading.Event()
        self.reader = threading.Thread(target=lambda: self.err.extend(self.proc.stderr), daemon=True)
        self.reader.start()
        threading.Thread(target=self._watch, daemon=True).start()

    def __enter__(self) -> _Child:
        return self

    def __exit__(self, *_exc) -> None:
        self.done.set()
        if self.proc.poll() is None:                 # the reader stopped before its end
            self._kill()
            self.proc.wait()

    def _kill(self) -> None:
        """Kill the child's process group: what it started would keep its output open."""
        with contextlib.suppress(OSError):
            os.killpg(self.proc.pid, signal.SIGKILL)

    def moved(self) -> None:
        self.last = time.monotonic()

    def _watch(self) -> None:
        step = min(self.LOOK, self.total / 4, self.quiet / 4 or self.LOOK)
        while not self.done.wait(step):
            now = time.monotonic()
            if now - self.t0 > self.total:
                limit = f"{self.total:g} s" if self.total < 120 else f"{self.total / 60:g} min"
                self.over = f"Stopped after {limit}, because {self.what} still wasn't done."
            elif self.quiet and now - self.last > self.quiet:
                self.over = f"Stopped, because {self.what} hadn't moved for {self.quiet / 60:g} min."
            elif not self.claim.held():
                self.taken = True
            if self.over or self.taken:
                self._kill()
                return

    def lines(self):
        return (line.decode(errors="replace") for line in self.output())

    def output(self):
        """Yield its lines, then set self.rc and self.tail. Raise ImportFailed if it was killed."""
        yield from self.proc.stdout
        self.rc = self.proc.wait()
        self.reader.join(2)
        self.tail = b"".join(self.err).decode(errors="replace")
        if self.taken:
            raise Taken(REMOVED)
        if self.over:
            raise ImportFailed(self.over)


def _ffmpeg_progress(cmd: list[str], dur: float, progress, stage: str, gpu: bool, timeout: float,
                     quiet: float = 600.0, claim: Nobody | None = None) -> tuple[int, str]:
    """Run ffmpeg and report `stage` with the fraction done. Return (exit status, end of stderr)."""
    at = ""
    with _Child(wrap(cmd, gpu), "the conversion", timeout, quiet, claim=claim) as child:
        for line in child.lines():
            k, _, v = line.strip().partition("=")
            # A stuck decoder still says the same time twice a second.
            if k == "out_time_us" and v != at:
                at = v
                child.moved()
                if v.isdigit() and dur > 0 and progress:
                    progress(stage, min(0.99, int(v) / 1e6 / dur))
        return child.rc, child.tail


def _sdr(info: dict) -> str:
    """Return the filters that turn an HDR clip into SDR (bt709, limited range), '' for any other.

    Paper white (203 nits) stays near white; brighter parts roll off below it. On the CPU, because
    the Intel GPU's tone mapping knows only PQ. zscale refuses a clip that doesn't give its
    primaries or matrix, so that one is taken for bt2020.
    """
    if info.get("transfer") not in HDR:
        return ""
    tags = [f"{name}={v}" for k, name, v in (("primaries", "color_primaries", "bt2020"), ("space", "colorspace", "bt2020nc")) if not info.get(k)]
    return ((f"setparams={':'.join(tags)}," if tags else "") + "zscale=t=linear:npl=203:p=bt709:m=gbr,format=gbrpf32le,tonemap=mobius,"
            "zscale=t=bt709:m=bt709:r=tv:d=ordered,format=yuv420p,")


def make_proxy(src: Path, dst: Path, info: dict, screen: tuple[int, int], progress=None, claim: Nobody | None = None) -> str:
    """Convert a clip into the format that plays (proxy_reason). Return the encoder used.

    HEVC on the Intel GPU, or libx264 if that fails. Silent, constant frame rate, a keyframe each
    second, index first.
    """
    claim = claim or Nobody()
    w, h = cover(info["w"], info["h"], screen)
    fps = min(60.0, info["fps"] or 30.0)
    fps_s = f"{fps:.3f}".rstrip("0").rstrip(".")
    gop = max(1, round(fps))
    vf = f"fps={fps_s},scale={w}:{h}:flags=bicubic,{'setsar=1,' if info.get('stretched') else ''}{_sdr(info)}"
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = claim.working(dst)
    base = ["ffmpeg", "-nostdin", "-hide_banner", "-v", "error", "-protocol_whitelist", "file,pipe", "-y"]
    # RGB sources, such as a GIF, get swscale's own matrix. Say so in the file, or the wallpaper
    # takes a picture of 720 lines for bt709.
    rgb = ["-colorspace", "smpte170m"] if re.match(r"pal8|(x2|[a0])?(rgb|bgr|gbr)", info.get("pix", "")) else []
    tail = [*rgb, "-an", "-sn", "-dn", "-map", "0:v:0", "-g", str(gop), "-movflags", "+faststart",
            "-progress", "pipe:1", "-nostats", str(tmp)]
    node = render_node()
    tries = []
    if node:
        tries.append(("hevc_vaapi", [*base, "-init_hw_device", f"vaapi=ig:{node}", "-filter_hw_device", "ig",
                                     "-i", str(src), "-vf", f"{vf}format=nv12,hwupload",
                                     "-c:v", "hevc_vaapi", "-qp", "20", "-tag:v", "hvc1", *tail], True))
    tries.append(("libx264", [*base, "-i", str(src), "-vf", f"{vf}format=yuv420p",
                              "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", *tail], False))
    why = ""
    try:
        for name, cmd, gpu in tries:
            rc, err = _ffmpeg_progress(cmd, info["dur"], progress, "proxy", gpu, timeout=3 * 3600, claim=claim)
            if rc == 0 and tmp.exists() and tmp.stat().st_size > 0:
                claim.put(tmp, dst)
                return name
            why = _last(err, src) or f"ffmpeg exited with {rc}"
    finally:
        tmp.unlink(missing_ok=True)
    raise ImportFailed("ffmpeg couldn't convert this video. An H.264 MP4 usually needs no converting.", f"ffmpeg: {why}")


STRIP_N, STRIP_W, STRIP_H = 12, 320, 180


def make_thumbs(cid: str, path: Path, info: dict, claim: Nobody | None = None) -> dict:
    """Make a poster (25 % in) and a strip of STRIP_N frames side by side, from the file that plays.

    "mono" in the result says whether the clip is black and white, which makes GLYPH its first look.
    """
    THUMBS.mkdir(parents=True, exist_ok=True)
    claim = claim or Nobody()
    dur = max(0.1, info["dur"])
    poster, strip = THUMBS / f"{cid}-poster.webp", THUMBS / f"{cid}-strip.png"
    made = {p: claim.working(p) for p in (poster, strip)}
    try:
        _draw_thumbs(path, info, dur, made[poster], made[strip], claim)
        mono = _mono(made[strip], claim)
        for p, tmp in made.items():
            claim.put(tmp, p)
    finally:
        for tmp in made.values():
            tmp.unlink(missing_ok=True)
    return {"poster": str(poster), "strip": str(strip), "mono": mono}


def _draw_thumbs(path: Path, info: dict, dur: float, poster: Path, strip: Path, claim: Nobody) -> None:
    base = ["ffmpeg", "-nostdin", "-hide_banner", "-v", "error", "-protocol_whitelist", "file,pipe", "-y"]
    rc, _out, err = _run(wrap([*base, "-ss", f"{dur * 0.25:.3f}", "-i", str(path), "-frames:v", "1", "-update", "1",
                               "-vf", "scale=640:-2", "-c:v", "libwebp", "-quality", "82", str(poster)]), "ffmpeg", 60, claim)
    if rc != 0 or not poster.exists() or poster.stat().st_size == 0:
        raise ImportFailed("ffmpeg couldn't take a picture from this video.",
                           f"ffmpeg: {_last(err, path) or 'no frame came out'}")
    ins, chain = [], []
    last = max(0.0, dur - 1.5 / max(1.0, info.get("fps") or 30.0))      # a seek past the last frame gives none
    for i in range(STRIP_N):
        ins += ["-ss", f"{min(last, dur * (i + 0.5) / STRIP_N):.3f}", "-i", str(path)]
        chain.append(f"[{i}:v]scale={STRIP_W}:{STRIP_H}:force_original_aspect_ratio=increase,"
                     f"crop={STRIP_W}:{STRIP_H},setsar=1[f{i}]")
    graph = ";".join(chain) + ";" + "".join(f"[f{i}]" for i in range(STRIP_N)) + f"hstack=inputs={STRIP_N}[s]"
    rc, _out, err = _run(wrap([*base, *ins, "-filter_complex", graph, "-map", "[s]", "-frames:v", "1", str(strip)]), "ffmpeg", 120, claim)
    if rc != 0 or not strip.exists() or strip.stat().st_size == 0:
        raise ImportFailed("ffmpeg couldn't take the preview's pictures from this video.",
                           f"ffmpeg: {_last(err, path) or 'no frames came out'}")


def _mono(strip: Path, claim: Nobody) -> bool:
    """Return whether the strip's mean OKLab chroma is under 0.02 (at 32x18 for each frame)."""
    _rc, px, _err = _run(wrap(["ffmpeg", "-nostdin", "-v", "error", "-i", str(strip), "-vf", f"scale={32 * STRIP_N}:18",
                               "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]), "ffmpeg", 30, claim)
    if not px:
        return False

    def lin(c: int) -> float:
        c /= 255
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
    lut = [lin(i) for i in range(256)]
    total, n = 0.0, 0
    for i in range(0, len(px) - 2, 3 * 3):           # every third pixel is enough
        r_, g, b = lut[px[i]], lut[px[i + 1]], lut[px[i + 2]]
        l_ = (0.4122214708 * r_ + 0.5363325363 * g + 0.0514459929 * b) ** (1 / 3)
        m_ = (0.2119034982 * r_ + 0.6806995451 * g + 0.1073969566 * b) ** (1 / 3)
        s_ = (0.0883024619 * r_ + 0.2817188376 * g + 0.6299787005 * b) ** (1 / 3)
        a = 1.9779984951 * l_ - 2.4285922050 * m_ + 0.4505937099 * s_
        bb = 0.0259040371 * l_ + 0.7827717662 * m_ - 0.8086757660 * s_
        total += (a * a + bb * bb) ** 0.5
        n += 1
    return n > 0 and total / n < 0.02


# ───────────────────────────────────────────────────────────── import: models
BAKER = HERE / "meshbake.py"


def bake(src: Path | None, dst: Path, up: str | None = None, builtin: str = "", progress=None,
         claim: Nobody | None = None) -> dict:
    """Bake a model file or a built-in into a .dgmesh, with meshbake.py in a child process.

    The child is isolated (`python3 -I`), has its own resource limits and no GPU. Its lines
    "p 0.42 stage" go to progress("bake", 0.42, "stage"); the last line is the header as JSON, which
    this returns. Raise ImportFailed with the baker's reason.
    """
    if not BAKER.exists():
        raise ImportFailed(f"Digitalis's own model importer isn't there: {BAKER}")
    dst.parent.mkdir(parents=True, exist_ok=True)
    claim = claim or Nobody()
    tmp = claim.working(dst)
    args = ["--builtin", builtin, str(tmp)] if builtin else [str(src), str(tmp), *(["--up", up] if up else [])]
    cmd = wrap([sys.executable, "-I", str(BAKER), *args])
    header = None
    try:
        with _Child(cmd, "the model importer", 1800, claim=claim) as child:
            for line in child.lines():
                line = line.strip()
                if line.startswith("p "):
                    bits = line.split(None, 2)
                    with contextlib.suppress(ValueError, IndexError):
                        if progress:
                            progress("bake", float(bits[1]), bits[2] if len(bits) > 2 else "")
                elif line.startswith("{"):
                    with contextlib.suppress(ValueError):
                        header = json.loads(line)
        rc = child.rc
        if isinstance(header, dict) and header.get("error"):
            why = " ".join(str(header["error"]).split())
            raise ImportFailed(why if len(why) <= 150 else why[:149] + "…", why if len(why) > 150 else "")
        if rc != 0 or not isinstance(header, dict) or not tmp.exists():
            _boxed(rc, child.tail, "the model importer")
            why = _last(child.tail) or (f"the baker was stopped (signal {-rc})" if rc < 0 else f"the baker exited with {rc}")
            raise ImportFailed("The model importer stopped before it was done.", why)
        claim.put(tmp, dst)
        return header
    except OSError as e:
        raise ImportFailed(_os_words(e) if e.errno in (errno.ENOSPC, errno.EDQUOT)
                           else f"The model couldn't be prepared: {e.strerror or e}.") from e
    finally:
        tmp.unlink(missing_ok=True)


def ensure_builtin(mid: str, progress=None) -> Path:
    """Return a built-in model's .dgmesh, generated on first use (a second or so)."""
    dst = MESH / f"{mid}.dgmesh"
    if not dst.exists():
        bake(None, dst, builtin=mid, progress=progress)
    return dst


# ───────────────────────────────────────────────────────────── import: the steps
def kind_of(path: Path) -> str:
    """Return 'clip' or 'model' by the file's extension, '' if it is neither."""
    ext = path.suffix.lower()
    return "clip" if ext in VIDEO_EXT else "model" if ext in MODEL_EXT else ""


def _real(p) -> str:
    try:
        return str(Path(p).resolve())
    except (OSError, RuntimeError):
        return str(p)


def _file(p) -> tuple | str:
    """Return what identifies a file under any name: two paths are one file if these are equal."""
    try:
        st = os.stat(p)
        return st.st_dev, st.st_ino
    except OSError:
        return _real(p)


def media_rel(path: Path) -> Path | None:
    """Return where a file is in the drop folders (videos/trips/sea.mp4), None if it isn't.

    Its real path counts too, because a drop folder can be a link to another disk.
    """
    for root, top in ((VIDEOS, "videos"), (MODELS, "models"), (MEDIA, "")):
        for r in (root, Path(_real(root))):
            with contextlib.suppress(ValueError):
                return Path(top) / path.relative_to(r)
    return None


def collection_of(path: Path) -> str:
    """Return the first folder below a drop folder ('test' for media/videos/test/x.mp4), or ''."""
    rel = media_rel(path)
    return rel.parts[1] if rel is not None and len(rel.parts) > 2 and rel.parts[0] in ("videos", "models") else ""


def in_media(path: Path) -> bool:
    return media_rel(path) is not None


def _free_name(folder: Path, name: str, used: set[str]) -> Path:
    """Return a name in the folder that no file has, and no entry in `used`.

    An entry may name a copy that is still on its way there.
    """
    p = folder / name
    n = 2
    while os.path.lexists(p) or _real(p) in used:      # lexists: a dead link holds its name too
        p = folder / f"{Path(name).stem}-{n}{Path(name).suffix}"
        n += 1
    return p


def _place(part: Path, folder: Path, name: str, used: set[str]) -> Path:
    """Give a finished copy its name in the folder, never over another file. Return the path.

    A hard link fails if the name was taken meanwhile. On a disk without them a rename that can't
    replace does the same. With neither, the import fails.
    """
    while True:
        dst = _free_name(folder, name, used)
        try:
            os.link(part, dst)
            return dst
        except FileExistsError:
            continue
        except OSError:
            pass
        try:
            _rename_new(part, dst)
            return dst
        except FileExistsError:
            continue
        except OSError as e:
            if e.errno in (errno.EINVAL, errno.ENOSYS, errno.ENOTSUP):
                raise ImportFailed(f"This disk can't promise that a copy won't replace another file, so put the file there yourself: {folder}") from e
            raise


def _rename_new(src: Path, dst: Path) -> None:
    """Rename with renameat2(RENAME_NOREPLACE), or raise FileExistsError if dst is there."""
    call = getattr(ctypes.CDLL(None, use_errno=True), "renameat2", None)
    if call is None:
        raise OSError(errno.ENOSYS, os.strerror(errno.ENOSYS))
    if call(-100, os.fsencode(src), -100, os.fsencode(dst), 1) != 0:          # -100 is AT_FDCWD
        raise OSError(n := ctypes.get_errno(), os.strerror(n), str(dst))


def add(path, name: str | None = None, up: str | None = None, progress=None, entered=None) -> str:
    """Import one file and return its id. Blocks: seconds for a short clip, minutes for a film.

    The index has the progress and the reason of a failure, for the manager's tiles. A file that is
    in the library isn't imported again, unless its import failed, it has changed, or its converted
    copy is gone. If it is imported, entered(id) is called once the index has it.
    """
    try:
        return _add(path, name, up, progress, entered)
    except OSError as e:                                 # the index itself couldn't be written
        raise ImportFailed(_os_words(e)) from e


def _add(path, name: str | None, up: str | None, progress, entered) -> str:
    path = _given(path)
    kind = kind_of(path) or "clip"                       # an unknown extension: let ffprobe decide
    table = "clips" if kind == "clip" else "models"
    _check_source(path, table)
    base, dropped = slug(path.stem)
    stamp, copy = _stamp(path), _to_copy(path)
    # Look up and enter in one step, so that two processes given the same file make one entry.
    with editing() as lib:
        sid = _entry_of(lib[table], path)
        if sid:
            e = lib[table][sid]
            if _importing(e):
                raise _busy(e, sid)
            src = Path(e.get("src", ""))
            there = src.exists()
            # If given the file that it was copied from, _entry_of has compared the two.
            if there and e.get("state") == READY and not _unconverted(e) and (_file(path) != _file(src) or _as_imported(e, src)):
                return sid
            up = up or e.get("up")
            # After a failure or a change, import from the entry's own file. If that is gone, from
            # the one given.
            if there:
                path = src
            copy = _again(e, path)
        else:
            # Unique in both tables, for entry_at.
            sid = unique_id(base, {*lib["clips"], *lib["models"], *BUILTINS}, dropped)
            names = {str(e.get("name", "")) for e in lib[table].values()}
            # Its name is unique in its own table only: a video and a model may both be Fox.
            word = unique_id(base, {*lib[table], *(BUILTINS if kind == "model" else ())}, dropped)
            e = lib[table][sid] = {"token": new_token(), "name": clean_name(name) if name else name_of(path.stem, word, names), "src": str(path),
                                   "collection": collection_of(path), "added": round(time.time()), "size": stamp[0],
                                   "stamp": stamp, **_started("copy" if copy else "probe"), **({"up": up} if up else {})}
    if entered:
        entered(sid)
    _import(Claim(table, sid, e["import"]), path, copy, up, progress)
    return sid


def _busy(e: dict, sid: str) -> ImportFailed:
    return ImportFailed(f"{e.get('name', sid)} is already being imported.")


def _given(path) -> Path:
    """Return the real path of a file that someone named. Raise ImportFailed if it isn't there."""
    path = Path(path)
    try:
        path = path.expanduser().resolve(strict=True)
    except (FileNotFoundError, NotADirectoryError, RuntimeError) as e:      # RuntimeError: ~nobody/x.mp4, a home that doesn't exist
        raise ImportFailed(f"There's no such file: {shown(path)}") from e
    except OSError as e:                                # the file may well be there
        raise ImportFailed(f"This file can't be opened ({e.strerror or e}): {shown(path)}") from e
    if not path.is_file():
        raise ImportFailed(f"This isn't a file: {shown(path)}")
    return path


def _check_source(path: Path, table: str) -> None:
    """Raise ImportFailed for a file that can be refused unread (ADD, RETRY and LOCATE)."""
    if table == "models" and path.stat().st_size > MODEL_LIMIT:
        raise ImportFailed("This model is over 1 GiB, which is the most Digitalis takes.")
    if not _to_copy(path) and shown(str(path)) != str(path):       # ffprobe can't even be given it
        raise ImportFailed(f"This path has bytes in it that aren't text. Rename the file or the folder first: {shown(path)}")


def _to_copy(path: Path) -> bool:
    """Return whether a file is copied into the library.

    Not if it is there already, or larger than COPY_LIMIT. Never a .gltf: it names files beside it.
    """
    return not in_media(path) and path.stat().st_size <= COPY_LIMIT and path.suffix.lower() != ".gltf"


def _stamp(path: Path) -> list[int]:
    """Return a file's size and time, which tell it from another saved under its name later."""
    st = path.stat()
    return [st.st_size, st.st_mtime_ns]


def _as_imported(e: dict, src: Path) -> bool:
    """Return whether an entry's file is still the one imported. Old entries have only its size."""
    now = _stamp(src)
    return now == e["stamp"] if e.get("stamp") else e.get("size", now[0]) == now[0]


def _mark(path: Path) -> list[int]:
    """Return what names one file on the disk: device and inode, with its size and time."""
    st = path.lstat()
    return [st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns]


def _ours(e: dict) -> bool:
    """Return whether an entry's file is the copy that ADD made, which REMOVE may delete.

    It has to be that very file, by the mark taken before the copy had its name. A file put in its
    place by hand isn't, however alike, nor one without a mark (an old entry). In doubt, a file
    stays.
    """
    try:
        return "copy" in e and _mark(Path(e["src"])) == e["copy"]
    except OSError:
        return False


def _again(e: dict, src: Path) -> bool:
    """Set an entry's fields for a new import from `src`. Return whether to copy that in first.

    If it isn't the file that was imported before (found elsewhere, or put in the copy's place by
    hand), forget what ADD once copied.
    """
    if _real(src) != _real(e.get("src", "")) or not _as_imported(e, src):
        for k in ("origin", "from", "copy"):
            e.pop(k, None)
    copy = _to_copy(src)
    e.update(src=str(src), collection=collection_of(src), size=src.stat().st_size, stamp=_stamp(src),
             **_started("copy" if copy else "probe"))
    return copy


def _plays(rows: dict, path: Path) -> str:
    """Return the id of the entry that plays from this file, '' for none."""
    file = _file(path)
    return next((k for k, e in rows.items() if e.get("src") and _file(e["src"]) == file), "")


def _entry_of(rows: dict, path: Path) -> str:
    """Return the id of the entry that a file has already, '' for none.

    The entry plays from it, or was copied from it and both files are still what they were.
    """
    # This first: what another entry was copied from may be a link to this file by now.
    if k := _plays(rows, path):
        return k
    path = Path(_real(path))
    for k, e in rows.items():
        if str(path) == _real(e.get("origin") or "/"):
            try:
                a, b = path.stat(), (src := Path(e.get("src", ""))).stat()
            except OSError:                          # the copy is gone
                return k
            if [a.st_size, a.st_mtime_ns] == e["from"] and _as_imported(e, src) if e.get("from") else \
                    (a.st_size, int(a.st_mtime)) == (b.st_size, int(b.st_mtime)):
                return k
    return ""


def _started(stage: str) -> dict:
    """Return an entry's fields as its import starts: the import's token (Claim) and its process."""
    return {"state": IMPORTING, "stage": stage, "p": 0.0, "pid": os.getpid(), "born": _born(os.getpid()),
            "import": new_token(), "error": "", "detail": ""}


def retry(sid: str, progress=None, path=None) -> str:
    """Import an entry again, from its file or from `path`, where the file is now (LOCATE).

    It stays the same entry, with its id (which playlists name), its name and its effect.
    """
    try:
        return _retry(sid, progress, path)
    except OSError as e:
        raise ImportFailed(_os_words(e)) from e


def _retry(sid: str, progress, path) -> str:
    path = None if path is None else _given(path)
    with editing() as lib:
        table, sid = _changeable(lib, sid, ", so there's no file to import again.")
        e = lib[table][sid]
        if _importing(e):
            raise _busy(e, sid)
        src = Path(e.get("src", ""))
        if path is not None and (kind_of(path) or "clip") != table[:-1]:
            raise ImportFailed(f"{shown(path.name)} isn't a {'video' if table == 'clips' else 'model'} file.")
        if path is not None and (other := _plays(lib[table], path)) not in ("", sid):
            raise ImportFailed(f"That file is in the library already, as {lib[table][other].get('name', other)}.")
        there = path is not None or src.is_file()
        if there:
            _check_source(path or src, table)
            if path is not None and str(path) != _real(src):
                # Ignore the file that it leaves in a drop folder, or the next scan adds it as new.
                if src.is_file() and in_media(src) and str(media_rel(src)) not in lib["ignored"]:
                    lib["ignored"].append(str(media_rel(src)))
                src = path
            # From here it counts as importing, so nothing plays what was made of its old file.
            copy = _again(e, src)
        else:
            e.update(state=MISSING)
    if not there:
        raise ImportFailed(not_there(src))
    _import(Claim(table, sid, e["import"]), src, copy, e.get("up"), progress)
    return sid


def _copy_in(path: Path, part: Path, claim: Nobody) -> None:
    """Copy a file (a reflink if the disk can) and keep its time. Takes 10 minutes at most."""
    with _Child(["cp", "--reflink=auto", "--preserve=timestamps", str(path), str(part)], "the copy", 600, claim=claim,
                env=os.environ | {"LC_ALL": "C.UTF-8"}) as child:
        for _line in child.lines():
            pass
    if child.rc != 0:
        full = "No space left" in child.tail
        raise ImportFailed("There's no space on the disk for a copy." if full else
                           "The file couldn't be copied into the library.", "" if full else _last(child.tail, path))


def _import(claim: Claim, path: Path, copy: bool, up: str | None, progress) -> None:
    """Do the import. If the entry is removed meanwhile, end at the next step and clear up."""
    last = {"stage": "", "t": 0.0}
    part, table, sid = None, claim.table, claim.sid

    def put(done: bool = False, **fields) -> None:
        with editing() as lib:
            e = claim.entry(lib)
            # Imported again, it opens in the effect it was last shown in.
            if done and e.get("look"):
                fields.pop("look", None)
            e.update(fields)
            if done:
                for k in _IMPORT_KEYS:
                    e.pop(k, None)

    def report(stage: str, p: float | None = None, note: str = "") -> None:
        if progress:
            try:
                progress(stage, p, note)
            except Exception:                   # nobody watches any more: the import goes on
                pass
        now = time.monotonic()
        # Write the index at most twice a second.
        if stage != "ready" and (stage != last["stage"] or now - last["t"] > 0.5):
            last.update(stage=stage, t=now)
            with contextlib.suppress(OSError):
                put(stage=stage, p=round(p or 0.0, 3))
    try:
        if copy:
            report("copy", None)
            folder = VIDEOS if table == "clips" else MODELS
            folder.mkdir(parents=True, exist_ok=True)
            name = shown(path.name)                          # a name that every tool can be given
            # Copy under a hidden name, or a scan would import a half-copied file. The exact name
            # matters: sweep() deletes what a killed process left, among the user's files
            # (_LEFTOVERS).
            part = folder / f".digitalis-copy-{os.getpid()}-{_born(os.getpid())}-{claim.token}.part"
            was = _stamp(path)
            _copy_in(path, part, claim)
            mark = _mark(part)                    # now: later its name may be another file's
            # Name the copy and write that in the index in one step, with the lock held and the
            # entry still this import's. If the index can't be written, take the copy back before
            # anyone else can see it.
            with _locked():
                lib = _index_to_edit()
                e = claim.entry(lib)
                dst = _place(part, folder, name, _used(lib))
                e.update({"src": str(dst), "origin": str(path), "from": was, "copy": mark, "stamp": mark[2:]})
                try:
                    _write_index(lib)
                except BaseException:
                    if _ours(e):
                        dst.unlink(missing_ok=True)
                    raise
            path = dst
        drop_fx(sid)
        fields = _import_clip(sid, path, report, claim) if table == "clips" else _import_model(sid, path, up, report, claim)
        put(done=True, state=READY, error="", detail="", **fields)
        report("ready", 1.0)
    except Taken:
        _lost(sid)
        raise
    except BaseException as e:                    # also Ctrl+C or a bug: it must not stay "importing"
        why = (str(e) if isinstance(e, ImportFailed) else
               _os_words(e) if isinstance(e, OSError) else
               CUT_OFF if isinstance(e, KeyboardInterrupt) else
               "Something in Digitalis itself went wrong.")
        detail = e.detail if isinstance(e, ImportFailed) else \
            "" if isinstance(e, (OSError, KeyboardInterrupt)) else f"{type(e).__name__}: {e}"[:160]
        try:
            _failed(claim, why, detail)
        except Taken:                             # removed meanwhile: say that instead
            _lost(sid)
            if isinstance(e, Exception):
                raise
        if isinstance(e, OSError):
            raise ImportFailed(why) from e
        raise
    finally:
        if part is not None:
            part.unlink(missing_ok=True)


_IMPORT_KEYS = ("stage", "p", "pid", "born")            # what an entry has only during its import


def _clear_away(sid: str, lib: dict) -> None:
    """Delete the proxy, baked mesh and pictures of a removed entry. Hold the index's lock.

    They are named by the id alone. If an entry has it again, it may have made its own by now
    without having said so, so do nothing.
    """
    if sid in lib["clips"] or sid in lib["models"]:
        return
    used = _used(lib)
    for p in (PROXY / f"{sid}.mp4", MESH / f"{sid}.dgmesh", THUMBS / f"{sid}-poster.webp", THUMBS / f"{sid}-strip.png"):
        if _real(p) not in used:
            p.unlink(missing_ok=True)
    drop_fx(sid, lib)


def _lost(sid: str) -> None:
    """Delete what an import made after its entry was removed. Not if the index can't be read."""
    with contextlib.suppress(OSError, ImportFailed), _locked():
        _clear_away(sid, _index_now())


def _failed(claim: Claim, msg: str, detail: str = "") -> None:
    """Write in the entry why its import failed. Raise Taken if the entry is another import's."""
    with contextlib.suppress(OSError), editing() as lib:
        e = claim.entry(lib)
        e.update(state=ERROR, error=msg, detail=detail)
        for k in _IMPORT_KEYS:
            e.pop(k, None)


def _import_clip(sid: str, path: Path, report, claim: Claim) -> dict:
    report("probe", None)
    info = probe(path, claim)
    screen = screen_size()
    why = proxy_reason(info, screen)
    fields: dict = {"probe": info, "proxy": "", "proxy_why": why}
    play = path
    if why:
        report("proxy", 0.0, why)
        dst = PROXY / f"{sid}.mp4"
        fields["encoder"] = make_proxy(path, dst, info, screen, progress=lambda st, p: report(st, p, why), claim=claim)
        fields["proxy"] = str(dst)
        play = dst
        with contextlib.suppress(ImportFailed):
            fields["proxy_probe"] = {k: v for k, v in probe(dst, claim).items() if k in ("codec", "w", "h", "fps", "dur", "pix", "range", "space")}
    report("thumbs", None)
    th = make_thumbs(sid, play, info, claim)
    fields.update(poster=th["poster"], strip=th["strip"], mono=th["mono"],
                  look=MONO_FEED_LOOK if th["mono"] else DEFAULT_FEED_LOOK)
    return fields


def _import_model(sid: str, path: Path, up: str | None, report, claim: Claim) -> dict:
    report("bake", 0.0)
    dst = MESH / f"{sid}.dgmesh"
    head = bake(path, dst, up=up, progress=report, claim=claim)
    fields = {"baked": str(dst), "look": DEFAULT_MESH_LOOK, "mesh": mesh_facts(head)}
    report("thumbs", None)
    with contextlib.suppress(ImportFailed):
        fields["strip"] = str(mesh_strip(sid, {"kind": "mesh", "model": sid, "look": DEFAULT_MESH_LOOK,
                                               "rig": "orbit"}, claim))
    return fields


def mesh_facts(head: dict) -> dict:
    """Return the counts that the manager and `wall list` show, from a baked model's header."""
    def get(*path, default=0):
        v = head
        for k in path:
            v = v.get(k) if isinstance(v, dict) else None
        return v if v is not None else default

    def num(*paths) -> int:
        for path in paths:
            v = get(*path, default=None)
            if type(v) in (int, float) and abs(v) < 1e15:       # false for nan too
                return int(v)
        return 0
    notes = get("notes")
    return {"tris": num(("tris",), ("lod0_tris",), ("lod0", "tris")), "verts": num(("verts",), ("lod0", "verts")),
            "source_tris": num(("source_tris",), ("tris_src",)), "lod1_tris": num(("lod1_tris",), ("lod1", "tris")),
            "edges": num(("edges", "count"), ("edges",)), "samples": num(("samples",), ("samples", "count")),
            "up": str(get("up", default="")), "notes": [str(n) for n in notes[:4]] if isinstance(notes, list) else []}


def mesh_strip(sid: str, item: dict, claim: Nobody | None = None) -> Path:
    """Draw a model's turntable strip with a headless wall.py. Raise ImportFailed if it can't be."""
    wall = HERE / "wall.py"
    if item.get("kind") == "mesh" and not (HERE / "mesh.py").exists():
        raise ImportFailed(f"The part of Digitalis that draws models isn't there: {HERE / 'mesh.py'}")
    try:
        if "--render" not in wall.read_text():
            raise ImportFailed("This copy of wall.py can't draw previews.")
    except OSError as e:
        raise ImportFailed(f"wall.py couldn't be read: {e.strerror or e}.") from e
    claim = claim or Nobody()
    out = THUMBS / f"{sid}-strip.png"
    made = claim.working(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    cmd = [sys.executable, str(wall), "--render", str(made), "--size", f"{STRIP_W}x{STRIP_H}", "--frames",
           str(STRIP_N), "--fps", "1.2", "--item", json.dumps(item)]
    env = child_env()
    env.update(PYOPENGL_PLATFORM="egl", GDK_BACKEND="wayland")
    try:
        rc, _out, err = _run(cmd, "the renderer", 120, claim, env)
        if rc != 0 or not made.exists():
            raise ImportFailed("The model's preview couldn't be drawn.")
        claim.put(made, out)
    except OSError as e:
        raise ImportFailed(f"The model's preview couldn't be saved: {e.strerror or e}.") from e
    finally:
        made.unlink(missing_ok=True)
    return out


def missing_strips(lib: dict | None = None) -> list[str]:
    """Return the models that can play but have no strip: never drawn yet, or drawing it failed."""
    lib = lib if lib is not None else load(with_reels=False)
    return [k for k, e in lib["models"].items() if e.get("state") == READY
            and not (e.get("strip") and Path(e["strip"]).exists())]


def render_strips(ids: list[str], progress=None) -> list[str]:
    """Draw the strips of these models in one headless wall.py, so that GL starts only once.

    The index gets each strip as it is done. Return the ids of those that were.
    """
    wall = HERE / "wall.py"
    if not ids or not (HERE / "mesh.py").exists():
        return []
    THUMBS.mkdir(parents=True, exist_ok=True)
    give_tokens()
    models, batch = _read_index()["models"], Nobody()
    of = {m: Claim("models", m, import_of(models.get(m, {})), importing=False) for m in ids}
    made = {str(batch.working(THUMBS / f"{m}-strip.png")): m for m in ids}
    jobs = [{"item": {"kind": "mesh", "model": m, "look": DEFAULT_MESH_LOOK, "rig": "orbit"},
             "out": out, "size": f"{STRIP_W}x{STRIP_H}", "frames": STRIP_N, "fps": 1.2, "time": 0} for out, m in made.items()]
    job_file = CACHE / f".strips-{os.getpid()}-{batch.token}.json"
    job_file.write_text(json.dumps(jobs))
    env = child_env()
    env.update(PYOPENGL_PLATFORM="egl", GDK_BACKEND="wayland")
    done = []

    def put(out: str, m: str) -> bool:
        """Take a finished strip, if the model is still the one it was drawn of."""
        with contextlib.suppress(Taken), editing() as lib:
            e = lib["models"].setdefault(m, {"builtin": True}) if m in BUILTINS else of[m].entry(lib)
            strip = THUMBS / f"{m}-strip.png"
            os.replace(out, strip)
            e["strip"] = str(strip)
            return True
        return False
    try:
        with _Child([sys.executable, str(wall), "--render-batch", str(job_file)], "the renderer", 600, env=env) as child:
            for line in child.lines():
                with contextlib.suppress(ValueError):
                    r = json.loads(line)
                    out = r.get("out") or ""
                    if out in made and not r.get("error") and Path(out).exists() and put(out, mid := made[out]):
                        done.append(mid)
                        if progress:
                            progress("thumbs", len(done) / len(ids), mid)
    except (OSError, ImportFailed) as e:              # what was drawn by then is kept
        print(f"digitalis: the models' pictures: {e}", file=sys.stderr)
    finally:
        job_file.unlink(missing_ok=True)
        for out in made:
            Path(out).unlink(missing_ok=True)
    return done


# ───────────────────────────────────────────────────────────── scan, remove, rename
def _drop_files() -> list[Path]:
    """Return every video and model in the drop folders. Hidden files are skipped, so a copy too."""
    out = []
    for root, kind in ((VIDEOS, "clip"), (MODELS, "model")):
        with contextlib.suppress(OSError):
            out += sorted(p for p in root.rglob("*") if kind_of(p) == kind and p.is_file()
                          and not any(part.startswith(".") for part in p.relative_to(root).parts))
    return out


def _unconverted(e: dict) -> bool:
    """Return whether a clip's converted copy is gone with the cache.

    Its own file plays meanwhile: wrong for some (turned, HDR), slow for others.
    """
    return e.get("state") == READY and bool(e.get("proxy")) and not Path(e["proxy"]).exists()


def new_files() -> list[Path]:
    """Return what a scan has to add: new files in the drop folders, and clips to convert again.

    Read the index after the folders and with its lock: an import puts its copy there and in the
    index in one step.
    """
    files = _drop_files()
    with _locked():
        lib = _read_index()
    known = {_file(e[k]) for t in ("clips", "models") for e in lib[t].values() for k in ("src", "origin") if e.get(k)}
    known |= {_file(MEDIA / p) for p in lib.get("ignored", [])}
    again = [Path(e["src"]) for e in lib["clips"].values() if _unconverted(e) and e.get("src") and Path(e["src"]).is_file()]
    return [f for f in files if _file(f) not in known] + again


def scan(progress=None) -> tuple[list[str], list[tuple[Path, str]]]:
    """Import what new_files() finds. Return (the ids, [(file, why)] for those that failed)."""
    new, bad = [], []
    for f in new_files():
        try:
            new.append(add(f, progress=progress))
        except ImportFailed as e:
            bad.append((f, str(e)))
    return new, bad


def _changeable(lib: dict, word: str, why: str) -> tuple[str, str]:
    """Return the entry that a word names (entry_at). Raise ImportFailed for a built-in model."""
    table, sid = entry_at(lib, word)
    if table == "models" and sid in BUILTINS:
        raise ImportFailed(f"{BUILTIN_NAMES[sid]} is built in{why}")
    return table, sid


def remove(sid: str) -> tuple[str, str, dict]:
    """Remove an entry and what was made of it. Return (table, id, entry).

    Its file goes too if ADD copied it in. One that the user put in a drop folder stays, and scan
    ignores it from then on.
    """
    with _locked():
        lib = _index_to_edit()
        table, sid = _changeable(lib, sid, " and can't be removed.")
        e = lib[table].pop(sid)
        src = Path(e.get("src", ""))
        ours = _ours(e) and _real(src) not in _used(lib)
        gone = e.get("origin") and not src.exists()       # a missing copy's name is free for a new file
        # What stays in the drop folders: the file, or a link there to the one copied.
        stays = [] if ours or gone or not in_media(src) else [media_rel(src)]
        its = {_file(e[k]) for k in ("src", "origin") if e.get(k)}
        stays += [media_rel(f) for f in _drop_files() if _file(f) in its
                  and not (ours and _real(f) == _real(src) and not f.is_symlink())]
        for rel in map(str, stays):
            if rel not in lib["ignored"]:
                lib["ignored"].append(rel)
        _write_index(lib)
        with contextlib.suppress(OSError):
            if ours:
                src.unlink()
            _clear_away(sid, lib)
    return table, sid, e


def _used(lib: dict) -> set[str]:
    """Return the real path of every file the entries name; in an old index two may share one."""
    return {_real(e[k]) for t in ("clips", "models") for e in lib[t].values()
            for k in ("src", "proxy", "baked", "poster", "strip") if e.get(k)}


# An effect's picture of an entry, for the manager's effects pane: fx-ID-EFFECT-HASH.png.
FX_PICTURE = re.compile(r"fx-(.+)-[0-9a-f]{12}\.png")


def _fx_owner(name: str, ids) -> str | None:
    """Return which of `ids` an effect's picture is of: the longest that fits, fox-2 before fox."""
    m = FX_PICTURE.fullmatch(name)
    return max((i for i in ids if m and m[1].startswith(f"{i}-")), key=len, default=None)


def drop_fx(sid: str, lib: dict | None = None) -> None:
    """Delete the effects' pictures of an id, or the next file with that id would show them."""
    lib = lib if lib is not None else _read_index()
    ids = {sid, *lib["clips"], *lib["models"]}
    for f in LOOK_THUMBS.glob(f"fx-{sid}-*.png"):
        if _fx_owner(f.name, ids) == sid:
            f.unlink(missing_ok=True)


# Names of files that aren't whole yet, with the PID of the process that writes them. The cache
# holds only files that Digitalis made. In the folders with the user's files, only the exact names
# used here count: a hidden .download.4194305.part is the user's.
_UNFINISHED = re.compile(r"\..+\.(\d{1,9})(?:-[0-9a-f]{16})?\.(?:mp4|dgmesh|png|webp)|\.(?:fx|strips)-(\d{1,9})(?:-[0-9a-f]+)?\.json")
_LEFTOVERS = {"copy": re.compile(r"\.digitalis-copy-(\d{1,9})-\d+-[0-9a-f]{16}\.part"), "index": re.compile(r"\.library\.json\.(\d{1,9})\.tmp"),
              "reel": re.compile(rf"\.{REEL_ID.pattern}\.json\.(\d{{1,9}})\.tmp")}


def sweep() -> int:
    """Delete what killed imports and renderers left, and effects' pictures of removed entries.

    Return the number of files deleted.
    """
    n = 0
    where = [(d, _UNFINISHED) for d in (PROXY, MESH, THUMBS, LOOK_THUMBS, CACHE)]
    where += [(VIDEOS, _LEFTOVERS["copy"]), (MODELS, _LEFTOVERS["copy"]), (DATA, _LEFTOVERS["index"]), (REELS, _LEFTOVERS["reel"])]
    for d, ours in where:
        with contextlib.suppress(OSError):
            for f in d.iterdir():
                m = ours.fullmatch(f.name)
                if m and not _alive(int(next(filter(None, m.groups())))):
                    f.unlink(missing_ok=True)
                    n += 1
    lib = _read_index()
    ids = {*lib["clips"], *lib["models"], *BUILTINS}
    # An empty index may be one just set aside: keep the pictures.
    if lib["clips"] or lib["models"]:
        for f in LOOK_THUMBS.glob("fx-*.png"):
            if FX_PICTURE.fullmatch(f.name) and _fx_owner(f.name, ids) is None:
                f.unlink(missing_ok=True)
                n += 1
    return n


def rename(sid: str, name: str) -> tuple[str, str, str]:
    """Rename an entry. Return (table, id, the name as it is kept)."""
    name = clean_name(name)
    if not name:
        raise ImportFailed("It needs a name.")
    with editing() as lib:
        table, sid = _changeable(lib, sid, " and can't be renamed.")
        lib[table][sid]["name"] = name
    return table, sid, name


def set_look(table: str, sid: str, look: str, layers: list | None = None, token: str | None = None) -> None:
    """Remember the effect and layers an entry was last shown in (carry). None leaves its layers."""
    over = {} if layers is None else {"layers": [x for x in layers if isinstance(x, str)]}
    _note(table, sid, token, look=look, **over)
