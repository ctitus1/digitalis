"""The wallpaper's state, library and socket, which every `digitalis wall` command uses.

A video is "feed" in the code and in state.json, a model "mesh", an effect "look", a camera "rig"
and a playlist "reel". labels.WALL_WORDS translates what is typed.
"""
from __future__ import annotations

import json
import os
import shutil
import signal
import socket
import sys
from pathlib import Path

from .base import REPO, RUN, Fail, near, usage
from .proc import stopped_mark, tell
from .residents import service
from .state import load_state, state_change

from common import labels      # base has put widgets/ on sys.path

_wall_lib = None


def wall_lib():
    """Return widgets/wall/library.py: the videos, models and playlists.

    It is imported on first use, because the bar's modules and most commands don't need it.
    """
    global _wall_lib
    if _wall_lib is None:
        d = str(REPO / "widgets" / "wall")
        if d not in sys.path:
            sys.path.insert(0, d)
        import library
        _wall_lib = library
    return _wall_lib


def wall_running_kinds() -> set[str]:
    """Return the kinds besides scenes that this copy of the wallpaper can play."""
    d = REPO / "widgets" / "wall"
    return {k for k, f in (("feed", "media.py"), ("mesh", "mesh.py"), ("reel", "media.py")) if (d / f).exists()}


def wall_show(change, start: bool = True) -> dict:
    """Change the wallpaper's state, show it, and return the state as written.

    The wallpaper switches live if it runs (SIGUSR2), and starts if it doesn't.

    Args:
        change: Called with the state dict, which it edits.
    """
    with state_change() as st:
        change(st)
        if st["wall"] in labels.scene_ids():
            st["wall_scene"] = st["wall"]
        st["wall_on"] = True
    stopped_mark("wall", False)
    if start and not tell("wall", signal.SIGUSR2):
        service("wall")
    return st


def wall_sock(req: dict, timeout: float = 2.0) -> dict | None:
    """Send one request to RUN/wall.sock, a line of JSON each way.

    Return the answer, or None if the socket isn't there or doesn't answer within `timeout` seconds.
    """
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as c:
            c.settimeout(timeout)
            c.connect(str(RUN / "wall.sock"))
            c.sendall(json.dumps(req).encode() + b"\n")
            buf = b""
            while b"\n" not in buf:
                chunk = c.recv(65536)
                if not chunk:
                    break
                buf += chunk
        ans = json.loads(buf.split(b"\n", 1)[0] or b"null")
        return ans if isinstance(ans, dict) else None
    except (OSError, ValueError):
        return None


def wall_values(name: str, specs: tuple, given: dict[str, str]) -> dict:
    """Return the settings typed for an effect, a layer or the camera, read by its own list of them.

    A setting that it doesn't have is refused, and so is a value that can't be read or is out of range.
    """
    known = {p.name.lower(): p for p in specs}
    out = {}
    for key, text in given.items():
        if not known:
            raise Fail(f"{name} has no settings.")
        if key not in known:
            raise Fail(f"{name} has no setting called {key!r}.{near(key, {k: k for k in known})}\n  It has {', '.join(known)}.")
        try:
            out[known[key].name] = labels.lookmeta().read(known[key], text)
        except ValueError as e:
            raise Fail(f"{name}: {e}") from None
    return out


def wall_opts(args: list[str], keys: dict[str, tuple]) -> tuple[dict, dict, list[str]]:
    """Split words such as `effect glyph fit panel density=0.4 camera.speed=1.5 bunny`.

    Return the options, the settings by group ("" is the effect's own, "rig" the camera's) as they
    were typed, and the other words.

    Args:
        keys: Each option's choices. () allows any word.
    """
    opts, params, rest = {}, {}, []
    i = 0
    while i < len(args):
        a = args[i]
        word = labels.WALL_WORDS.get(a.lower(), a.lower())     # effect is look, camera is rig
        if word in keys and i + 1 < len(args):
            a = word
            v = args[i + 1].lower()
            if keys[a] and v not in keys[a]:
                usage("wall model" if a in ("rig", "floor") else "wall video", f"{'camera' if a == 'rig' else a} takes {' or '.join(keys[a])}.")
            opts[a] = v
            i += 2
            continue
        if "=" in a and not a.startswith(("/", "~", ".")):
            k, _, v = a.partition("=")
            group, _, name = k.rpartition(".")
            group = labels.WALL_WORDS.get(group.strip().lower(), group.strip().lower())
            params.setdefault(group or "", {})[name.strip().lower()] = v.strip()
        else:
            rest.append(a)
        i += 1
    return opts, params, rest


def wall_import(word: str, lib) -> tuple[str, str]:
    """Import a file named on the command line, and return its table and ID. Shows the progress."""
    L = wall_lib()
    path = Path(word).expanduser()
    print(f"Importing… {path.name}", file=sys.stderr)
    try:
        sid = L.add(path, progress=wall_progress(path.name))
    except L.ImportFailed as e:
        raise Fail(f"Couldn't import {path.name!r}. {e}") from None
    finally:
        wall_progress_end()
    return ("clips" if L.kind_of(path) != "model" else "models"), sid


_progress_line = {"shown": False}


def wall_progress(label: str):
    """Return a progress callback for library.add: one line, rewritten in place on a terminal.

    Elsewhere it prints a line for each step.
    """
    tty = sys.stderr.isatty()
    last = {"key": None}

    def fn(stage: str, p=None, note: str = "") -> None:
        words = {"copy": "Copying the file", "probe": "Reading the file", "proxy": "Converting the video",
                 "thumbs": "Drawing its previews", "bake": "Preparing the model", "ready": "Ready"}
        pct = f" {round(p * 100)}%" if p is not None and stage in ("proxy", "bake") else ""
        line = f"  {words.get(stage, stage)}{pct} · {label}" + (f"  ({note})" if note else "")
        if tty:
            # Cut it to the terminal's width: \r can't take back the first half of a wrapped line.
            wide = shutil.get_terminal_size().columns - 1
            line = line if len(line) <= wide else line[:max(1, wide - 1)] + "…"
            print("\r\033[K" + line, end="", file=sys.stderr, flush=True)
            _progress_line["shown"] = True
        elif (stage, pct[:3]) != last["key"]:
            print(line, file=sys.stderr, flush=True)
        last["key"] = (stage, pct[:3])
    return fn


def wall_progress_end() -> None:
    if _progress_line["shown"]:
        print(file=sys.stderr)
        _progress_line["shown"] = False


def wall_no_such(kind: str, word: str, rows: dict) -> Fail:
    """Return the error for a name that isn't in `rows`, the library's, with one close to it."""
    what, many = {"feed": ("video", "videos"), "mesh": ("model", "models"), "reel": ("playlist", "playlists")}[kind]
    if kind != "reel" and (word.startswith("~") or "/" in word):
        return Fail(f"There's no file at {word}.")
    names = {**{e.get("name") or i: i for i, e in rows.items()}, **{i: i for i in rows}}
    if kind == "reel" and not rows:
        return Fail("You don't have a playlist yet.\n  digitalis wall playlist new Night rain")
    return Fail(f"There's no {what} called {word!r}.{near(word, names)}\n  digitalis wall list {many} shows them all.")


def wall_none_ready(table: str, lib) -> Fail:
    """Return the error for nothing to play: none added, some still importing, or all failed."""
    what = "video" if table == "clips" else "model"
    if lib.get("trouble"):
        return Fail(lib["trouble"])
    if not lib[table]:
        return Fail(f"You haven't added a {what} yet.\n  digitalis wall add FILE")
    if n := sum(e.get("state") == "importing" for e in lib[table].values()):
        return Fail(f"No {what} is ready yet. {n} {'is' if n == 1 else 'are'} still importing.")
    return Fail(f"No {what} here can be played.\n  digitalis wall list {what}s says what is wrong with each.")


def wall_pick_entry(word: str | None, table: str, lib, last: str | None) -> str:
    """Return the ID of the video or model that a command names.

    `word` is an ID, a name or a file, which is imported first. Without one it is `last`, or else
    the one used most recently.
    """
    L = wall_lib()
    what = "video" if table == "clips" else "model"
    if word:
        found = L.find(lib, word)
        if found and found[0] == table:
            return found[1]
        if Path(word).expanduser().is_file():
            t, sid = wall_import(word, lib)
            if t != table:
                other = "model" if t == "models" else "video"
                raise Fail(f"{Path(word).name} is a {other}, not a {what}. It's in the library now.\n  digitalis wall {other} {sid} shows it.")
            return sid
        raise wall_no_such("feed" if table == "clips" else "mesh", word, lib[table])
    if last and last in lib[table]:
        return last
    ready = L.recent(lib, table, 1)
    if not ready:
        raise wall_none_ready(table, lib)
    return ready[0]


def wall_params(item: dict, params: dict) -> None:
    """Put KEY=VALUE settings into the item, under the ID of its effect, "rig" or a layer's ID."""
    if not params:
        return
    L = wall_lib()
    looks, over = L.looks(item["kind"]), L.layers(item["kind"])
    item["params"] = dict(item.get("params") or {})
    layers = [x for x in item.get("layers") or [] if isinstance(x, str)]
    for group, vals in params.items():
        if group not in ("", "rig", item.get("look"), *layers):
            raise Fail(f"{group!r} isn't in use here, so it has no settings to change.\n"
                       "  KEY=VALUE is for the effect, LAYER.KEY=VALUE for a layer, camera.KEY=VALUE for a model's camera.\n"
                       f"  Layers in use: {', '.join(layers) or 'none'}")
        g = group or item.get("look") or L.resolve(item)[0]["look"]
        if g in layers and g not in over:
            continue                                # refused with the item, where all of them are named
        if g == "rig":
            name, specs = "The camera", tuple(labels.lookmeta().Param(*p) for p in L.rig_params())
        elif meta := (over if g in layers else looks).get(g):
            name, specs = meta.name, meta.params
        else:                                       # cycle or shuffle, whose effects have their own
            raise Fail(f"{g.capitalize()} has no settings. Choose one effect, then set it.\n  digitalis wall list effects shows them.")
        item["params"][g] = {**(item["params"].get(g) or {}), **wall_values(name, specs, vals)}


def wall_playing_media(what: str) -> str:
    st = load_state()
    if st["wall"] not in ("feed", "mesh"):
        raise Fail(f"{'A playlist' if st['wall'] == 'reel' else labels.scene_name(st['wall'])} doesn't take {what}.\n"
                   "  Switch to a video or a model first, with digitalis wall video or digitalis wall model.")
    return st["wall"]


def wall_no_layers(dropped: list[str], over: str) -> Fail:
    known = wall_lib().layers()
    if known and dropped[0] not in known:
        why = f"There's no layer called {dropped[0]!r}.{near(dropped[0], {**{m.name: i for i, m in known.items()}, **{i: i for i in known}})}"
    else:
        why = f"{over} can't take {', '.join(dropped)} as well."
    return Fail(why + "\n  digitalis wall list layers shows them all, and what each goes over.")


def wall_own_faults(keep: bool = True) -> tuple[list, bool]:
    """Return the mistakes in the user's own effects, layers and scenes (widgets/wall/own.py: check)."""
    wall_lib()                                  # puts widgets/wall on the path
    import own
    return own.check(keep)


def wall_refuse(metas) -> None:
    """Raise Fail if the graphics driver refuses one of these files of the user's own."""
    mine = {m.path: m for m in metas if m is not None and m.user}
    for fault in wall_own_faults()[0] if mine else ():
        if fault.path in mine:
            raise Fail(f"{mine[fault.path].name} can't be drawn, so nothing changed.\n  {fault.path}\n"
                       f"  {f'Line {fault.line}: ' if fault.line else ''}{fault.what}")


def wall_scene_state(scene: str, args: list[str], st: dict) -> dict:
    """Return what state.json gets from the words after a scene: wall_layers, and wall_scenes for an own one.

    The words are `[KEY=VALUE…] [layers A+B|none] [LAYER.KEY=VALUE…]`. wall_layers holds the layers
    over the scenes with their settings, and wall_scenes the settings of each scene of the user's own.
    """
    opts, params, rest = wall_opts(args, {"layers": ()})
    if rest or (not opts and not params):
        usage("wall SCENE")
    mine = labels.own_scene(scene)
    was = labels.state_item({"wall": scene, "wall_layers": st.get("wall_layers"), "wall_scenes": st.get("wall_scenes")})
    ids = was.get("layers") or []
    if "layers" in opts:
        ids = [] if opts["layers"] in ("none", "off") else [w for w in opts["layers"].split("+") if w]
    given = {k: dict(v) for k, v in (was.get("params") or {}).items() if isinstance(v, dict)}
    for group, vals in params.items():
        if mine is not None and group in ("", scene):
            given[scene] = {**given.get(scene, {}), **wall_values(mine.name, mine.params, vals)}
            continue
        if group not in ids:
            raise Fail((f"{group!r} isn't one of the layers in use." if group else "A built-in scene has no settings of its own, only its layers have.")
                       + f"\n  LAYER.KEY=VALUE sets one. Layers in use: {', '.join(ids) or 'none'}")
        if meta := wall_lib().layers("scene").get(group):       # one that isn't there is refused below
            given[group] = {**given.get(group, {}), **wall_values(meta.name, meta.params, vals)}
    clean, why = wall_lib().resolve({"kind": "scene", "scene": scene, "layers": ids, "params": given})
    if why:
        raise Fail(why)
    dropped = [x for x in ids if x not in (clean.get("layers") or [])]
    if dropped:
        raise wall_no_layers(dropped, labels.scene_name(scene))
    known = wall_lib().layers("scene")
    wall_refuse([mine, *(known.get(x) for x in clean.get("layers") or [])])
    params = clean.get("params") or {}
    out = {"wall_layers": {"layers": clean.get("layers") or [], "params": {k: v for k, v in params.items() if k != scene}}}
    if mine is not None:
        out["wall_scenes"] = {**(st.get("wall_scenes") or {}), scene: params.get(scene, {})}
    return out


def wall_reel_item(word: str, lib, st: dict) -> dict:
    """Return the playlist item that a word on the command line stands for.

    That is a scene, video:ID[:EFFECT[+LAYER…]], model:ID[:EFFECT[:CAMERA]] or current. After an @
    comes how long it plays: seconds, 2m, clip, rig or 2x. The default is 60 s. A scene comes with
    the layers over the scenes, and an effect with what was last set for it, as either would show now.
    """
    L = wall_lib()
    word, _, dur = word.partition("@")
    parts = word.split(":")
    if parts[0] == "current":
        item = labels.state_item(st)
        if item["kind"] == "reel":
            raise Fail("A playlist is what's playing, and one can't hold another.\n  Name a scene, a video or a model.")
    elif labels.wall_id(parts[0]) in labels.scene_ids() and len(parts) == 1:
        item = labels.state_item({"wall": labels.wall_id(parts[0]), "wall_layers": st.get("wall_layers"), "wall_scenes": st.get("wall_scenes")})
    elif labels.wall_id(parts[0]) in ("feed", "mesh") and len(parts) >= 2:
        kind = labels.wall_id(parts[0])
        table, key = ("clips", "clip") if kind == "feed" else ("models", "model")
        found = L.find(lib, parts[1])
        if not found or found[0] != table:
            raise wall_no_such(kind, parts[1], lib[table])
        item = {"kind": kind, key: found[1]}
        if len(parts) > 2 and parts[2]:
            item["look"], *over = [w for w in parts[2].split("+") if w] or [""]
            if over:
                item["layers"] = over
        if kind == "mesh" and len(parts) > 3 and parts[3]:
            item["rig"] = parts[3]
    else:
        raise Fail(f"There's no wallpaper called {word!r}.{near(word, {**{n: n for n in labels.scene_ids()}, **{a: a for a in labels.WALL_ALIASES}})}\n"
                   "  Write a scene, video:ID[:EFFECT], model:ID[:EFFECT[:CAMERA]] or current.")
    if dur:
        if L.clean_dur(dur) is None:
            raise Fail(f"Can't read '@{dur}' as a duration.\n"
                       "  Write @90s or @2m, @2x to play it twice, or @clip for once through.")
        item["dur"] = dur
    clean, why = L.resolve(item, lib)
    if why:
        raise Fail(why)
    if parts[0] != "current" and item["kind"] in ("feed", "mesh"):
        last = (st.get(f"wall_{item['kind']}") or {}).get("params") or {}
        used = (clean["look"], *clean.get("layers", ()), *(("rig",) if "rig" in item else ()))
        clean, _ = L.resolve({**item, "params": {k: v for k, v in last.items() if k in used}}, lib)
    clean.setdefault("dur", 60)
    return clean


def wall_find_reel(word: str, reels: dict) -> str | None:
    if word in reels:
        return word
    low = wall_lib().clean_name(word).lower()
    return next((k for k, r in reels.items() if r.get("name", "").lower() == low), None)


def json_line(obj: dict) -> None:
    """Print a line of progress for the program that reads it, the manager.

    If its window is closed, the import must still finish, so further lines go to /dev/null.
    """
    try:
        print(json.dumps(obj), flush=True)
    except BrokenPipeError:
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())


def wall_entry_meta(e: dict, table: str) -> str:
    """Return what is known of a video or a model in a line, or its state if it isn't ready."""
    if e.get("state") != "ready":
        return {"importing": "importing…", "missing": "file missing",
                "error": f"didn't import: {e.get('error', '')}"}.get(e.get("state"), e.get("state", ""))
    if table == "clips":
        pr = e.get("probe") or {}
        codec = {"h264": "H.264", "hevc": "HEVC", "vp9": "VP9", "av1": "AV1"}.get(pr.get("codec"), str(pr.get("codec", "?")).upper())
        how = f"converted copy ({e.get('proxy_why') or '—'})" if e.get("proxy") else "original"
        fps = f"{pr['fps']:g} fps" if pr.get("fps") else "—"
        return (f"{mmss(pr.get('dur', 0))} · {pr.get('w')} × {pr.get('h')} · {fps} · {codec} · {how}"
                + (" · black and white" if e.get("mono") else ""))
    m = e.get("mesh") or {}
    if e.get("builtin"):
        return "built in" + (f" · {m['tris']:,} triangles" if m.get("tris") else "")
    return f"{m.get('tris', 0):,} triangle{'s' * (m.get('tris') != 1)}" if m else "ready"


def wall_decoder(backend) -> str:
    """Return a video decoder's name in words, such as "GPU · GStreamer"."""
    return {"gst-va": "GPU · GStreamer", "ffmpeg-vaapi": "GPU · ffmpeg", "ffmpeg-sw": "CPU · ffmpeg"}.get(backend, str(backend or ""))


def mmss(seconds: float) -> str:
    return labels.mmss(round(seconds))
