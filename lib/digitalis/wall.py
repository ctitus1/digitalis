"""`digitalis wall`: scenes, videos, models, playlists and the library.

Design: docs/develop/wallpaper-engine.md
"""
from __future__ import annotations

import contextlib
import json
import os
import signal
import subprocess
import sys
from pathlib import Path

from .base import REPO, RUN, Fail, NoSuch, near, usage
from .proc import found_again, notify, running_pid, starting_pid, stop_all, stopped_mark, tell
from .residents import service
from .state import DEFAULT_STATE, load_state, state_change
from .gpu import widget_env
from .wall_core import (
    json_line, wall_decoder, wall_entry_meta, wall_find_reel, wall_lib, wall_no_such, wall_opts, wall_params, wall_pick_entry,
    wall_playing_media, wall_progress, wall_progress_end, wall_reel_item, wall_running_kinds, wall_scene_state,
    wall_no_layers, wall_own_faults, wall_refuse, wall_show, wall_sock,
)
from .wall_tools import wall_bench, wall_setup

from common import labels      # base has put widgets/ on sys.path


def wall_media(kind: str, args: list[str]) -> None:
    """Handle `digitalis wall video` and `wall model`: show one, with its effect and settings.

    The words after its name are options (`effect glyph+rain`, `layers rain|none`, `fit`, `camera`,
    `floor`) and settings (KEY=VALUE).
    """
    L = wall_lib()
    table, key, sub = ("clips", "clip", "wall_feed") if kind == "feed" else ("models", "model", "wall_mesh")
    keys = {"look": (), "layers": ()}
    keys |= ({"fit": L.FITS, "overlay": ("on", "off")} if kind == "feed" else {"rig": L.RIG_IDS, "floor": L.FLOORS})
    opts, params, rest = wall_opts(args, keys)
    if len(rest) > 1:
        usage(f"wall {dict(labels.KINDS)[kind].lower()}", "One at a time.")
    lib = L.load(with_reels=False)
    st = load_state()
    prev = st.get(sub) or {}
    sid = wall_pick_entry(rest[0] if rest else None, table, lib, prev.get(key))
    lib = L.load(with_reels=False)                  # an import may have added it
    entry = lib[table].get(sid) or {}
    # Another video or model takes over what is in use now: the effect, its settings and the layers.
    # From the other kind, the effect comes along only if this kind has it (library.carry).
    using = labels.state_item(st) if st.get("wall_on", True) else None
    item = dict(prev) if prev.get(key) == sid else L.carry(kind, sid, using, prev)
    item.update(kind=kind, **{key: sid})
    named: list[str] = []                           # layers asked for by name: an error if they don't fit
    if "look" in opts:                              # `glyph+rain+scanlines`: the effect, then its layers
        base, *over = [w for w in opts["look"].split("+") if w] or [""]
        if not base:
            usage("wall effect", "digitalis wall list effects shows them.")
        known = L.looks(kind)
        if known and base not in (*known, "cycle", "shuffle"):
            names = {**{m.name: i for i, m in known.items()}, **{i: i for i in (*known, "cycle", "shuffle")}}
            raise Fail(f"There's no effect called {base!r} for a {dict(labels.KINDS)[kind].lower()}.{near(base, names)}\n"
                       "  digitalis wall list effects shows them all.")
        item["look"] = base
        if over:
            item["layers"] = named = over
    if "layers" in opts:                            # the whole stack, so `overlay` goes off
        item["layers"] = named = [] if opts["layers"] in ("none", "off") else [w for w in opts["layers"].split("+") if w]
        item["overlay"] = False
    if "fit" in opts:
        item["fit"] = opts["fit"]
    if "overlay" in opts:                           # tracking boxes: the layer `boxes`, where layers exist
        on = opts["overlay"] == "on"
        if "boxes" in L.layers(kind):
            item["layers"] = [x for x in item.get("layers") or [] if x != "boxes"] + (["boxes"] if on else [])
            item["overlay"] = False
        else:
            item["overlay"] = on
    if "rig" in opts:
        item["rig"] = opts["rig"]
    if "floor" in opts:
        item["floor"] = opts["floor"]
    wall_params(item, params)
    if kind == "mesh" and entry.get("builtin"):
        try:
            L.ensure_builtin(sid)
        except L.ImportFailed as e:
            raise Fail(f"{entry.get('name', sid)} couldn't be made ready. {e}") from None
    clean, why = L.resolve(item, lib)
    if why:
        raise Fail(why)
    if dropped := [x for x in named if x not in (clean.get("layers") or [])]:
        look = L.looks(kind).get(clean.get("look"))
        raise wall_no_layers(dropped, look.name if look else dict(labels.KINDS)[kind])
    over = L.layers(kind)
    wall_refuse([L.looks(kind).get(clean.get("look")), *(over.get(x) for x in clean.get("layers") or [])])
    if kind not in wall_running_kinds():
        print(f"digitalis: This copy of Digitalis can't play a {dict(labels.KINDS)[kind].lower()}: a part of it is missing.\n"
              f"  digitalis wall {DEFAULT_STATE['wall']} works without it.", file=sys.stderr)
    wall_show(lambda st: st.update(wall=kind, **{sub: clean}))
    L.touch(table, sid, entry.get("token"))
    if clean.get("look") not in ("cycle", "shuffle"):
        L.set_look(table, sid, clean["look"], clean.get("layers"), entry.get("token"))
    print(labels.item_name(clean, lib))


def wall_look(args: list[str]) -> None:
    """Handle `digitalis wall effect`: change the effect of the video or model that plays."""
    _o, _p, rest = wall_opts(args, {})
    if len(rest) != 1:
        usage("wall effect")
    wall_media(wall_playing_media("effects"), ["look", *args])


def wall_layers(args: list[str]) -> None:
    """Handle `digitalis wall layers`: change what is drawn over the effect or scene that plays."""
    _o, _p, rest = wall_opts(args, {})
    if len(rest) != 1:
        usage("wall layers")
    st = load_state()
    if st["wall"] in labels.scene_ids():
        new = wall_scene_state(st["wall"], ["layers", *args], st)
        st = wall_show(lambda s: s.update(new))
        print(labels.wall_name(st))
        return
    wall_media(wall_playing_media("layers"), ["layers", *args])


def wall_reel(args: list[str]) -> None:
    L = wall_lib()
    lib = L.load()
    reels = lib["reels"]
    st = load_state()
    sub = args[0] if args else ""
    if sub in ("next", "prev"):
        if st["wall"] != "reel":
            raise Fail("No playlist is playing, so there's nothing to skip.\n  digitalis wall playlist starts the last one.")
        if not st["wall_on"]:
            raise Fail("The wallpaper is off.\n  digitalis wall on")
        ans = wall_sock({"reel": sub})
        if ans is None:
            raise Fail(f"The wallpaper didn't answer.\n  digitalis wall restart\n  Log: {RUN / 'wall.log'}")
        if ans.get("error"):
            raise Fail(str(ans["error"]))
        rid = (load_state().get("wall_reel") or {}).get("name", "")
        items = (reels.get(rid) or {}).get("items") or []
        i = ans.get("index")
        what = labels.item_name(items[i], lib) if isinstance(i, int) and 0 <= i < len(items) else ""
        print(f"{(i or 0) + 1}/{ans.get('of', len(items))}" + (f"{labels.SEP}{what}" if what else ""))
        return
    if sub in ("new", "add"):
        if len(args) < 2:
            usage(f"wall playlist {sub}")
        name = L.clean_name(args[1])
        if not name:
            raise Fail("A playlist needs a name.")
        rid = wall_find_reel(name, reels)
        if sub == "new" and rid:
            raise Fail(f"You already have a playlist called {reels[rid]['name']!r}.\n  digitalis wall playlist add {rid} ITEM adds to it.")
        items = [wall_reel_item(w, lib, st) for w in args[2:]] or ([wall_reel_item("current", lib, st)] if sub == "add" else [])
        reel = None
        if not rid:
            if rid := L.new_reel(name, items, only=True):
                reel = {"name": name, "items": items}
            elif sub == "new" or not (rid := wall_find_reel(name, reels := L.reels())):       # another process has just made it
                raise Fail(f"You already have a playlist called {name!r}.")
        # Add to the playlist as it is now, because the manager may have changed it since `reels`.
        if reel is None and not (reel := L.edit_reel(rid, lambda r: r["items"].extend(items), reels[rid].get("token"))):
            raise Fail(f"The playlist {name!r} isn't there any more, so nothing was added.")
        print(f"{labels.item_name({'kind': 'reel', 'name': rid}, {'reels': {rid: reel}})} · "
              f"{len(reel['items']):,} item{'s' * (len(reel['items']) != 1)}")
        return
    if sub == "set":
        if len(args) < 4 or len(args) % 2:
            usage("wall playlist set")
        rid = wall_find_reel(args[1], reels)
        if not rid:
            raise wall_no_such("reel", args[1], reels)
        new = {}
        for k, v in zip(args[2::2], args[3::2]):
            low = v.lower()
            if k == "order" and low in ("loop", "shuffle"):
                new["order"] = low
            elif k == "transition" and low in L.TRANSITION_IDS:
                new["transition"] = low
            elif k in ("kick", "on_kick") and low in ("on", "off"):
                new["on_kick"] = low == "on"
            elif k == "name" and L.clean_name(v):
                new["name"] = L.clean_name(v)
            else:
                usage("wall playlist set")
        if L.edit_reel(rid, lambda r: r.update(new), reels[rid].get("token")) is None:
            raise Fail(f"The playlist {reels[rid]['name']!r} isn't there any more, so nothing was set.")
        if st["wall"] == "reel" and (st.get("wall_reel") or {}).get("name") == rid:
            tell("wall", signal.SIGUSR2)
        return
    if sub in ("rm", "remove"):
        if len(args) != 2:
            usage("wall playlist rm")
        word, token = L.named(args[1])
        rid = wall_find_reel(word, reels)
        if not rid:
            raise wall_no_such("reel", word, reels)
        if not L.remove_reel(rid, reels[rid].get("token") if token is None else token):
            raise Fail(f"Nothing was deleted. The playlist {word!r} is gone already, or another one has its ID now.\n"
                       "  digitalis wall playlist list shows what there is.")
        wall_gone("wall_reel", "name", rid)
        return
    if sub == "list":
        return wall_list(["reels", *args[1:]])
    if len(args) > 1:
        usage("wall playlist")
    rid = wall_find_reel(sub, reels) if sub else (st.get("wall_reel") or {}).get("name")
    if sub and not rid:
        raise wall_no_such("reel", sub, {**{w: {} for w in ("next", "prev", "new", "add", "set", "rm", "list")}, **reels} if reels else {})
    if not rid or rid not in reels:
        rid = next(iter(reels), None)
    if not rid:
        raise wall_no_such("reel", "", {})
    if not reels[rid]["items"]:
        raise Fail(f"{labels.item_name({'kind': 'reel', 'name': rid}, lib)} is empty.\n  digitalis wall playlist add {rid} rain puts something in it.")
    wall_show(lambda s: s.update(wall="reel", wall_reel={"name": rid}))
    print(labels.item_name({"kind": "reel", "name": rid}, lib))


def wall_add(args: list[str]) -> None:
    """Handle `digitalis wall add`: import files, and show the progress of each."""
    L = wall_lib()
    files, name, up, as_json = [], None, None, False
    it = iter(args)
    for a in it:
        if a == "--name":
            name = next(it, "")
            if not L.clean_name(name) or name.startswith("--"):
                usage("wall add", "--name needs a name after it.")
        elif a == "--up":
            up = next(it, None)
            if up not in ("y", "z", "-z", "x"):
                usage("wall add", "--up needs an axis after it: y, z, -z or x.")
        elif a == "--json":
            as_json = True
        elif a.startswith("--"):
            usage("wall add", f"There's no option {a}.")
        else:
            files.append(a)
    if not files or (name and len(files) > 1):
        usage("wall add", "--name goes with one file only." if files else "")
    failed = 0
    for f in files:
        label = Path(f).name

        def say(stage, p=None, note="", f=f):
            json_line({"file": f, "stage": stage, "p": p, "note": note})

        def entered(sid, f=f):
            json_line({"file": f, "stage": "entered", "id": sid})
        try:
            sid = L.add(f, name=name, up=up, progress=say if as_json else wall_progress(label), entered=entered if as_json else None)
            wall_progress_end()
            lib = L.load(with_reels=False)
            table = "clips" if sid in lib["clips"] else "models"
            e = lib[table][sid]
            if as_json:
                json_line({"file": f, "stage": "done", "id": sid, "name": e.get("name")})
            else:
                print(f"{sid}\t{labels.item_name({'kind': 'feed' if table == 'clips' else 'mesh', ('clip' if table == 'clips' else 'model'): sid}, lib, look=False)}"
                      f"\t{wall_entry_meta(e, table)}")
        except L.ImportFailed as e:
            wall_progress_end()
            failed += 1
            if as_json:
                json_line({"file": f, "stage": "error", "error": str(e)})
            else:
                print(f"digitalis: Couldn't import {label!r}.\n  {e}", file=sys.stderr)
    if failed:
        sys.exit(1)


def wall_look_row(lid: str, m, source: str, wrong=None) -> dict:
    """Return an effect or a layer as a row for wall_list. "music" says that it reacts to sound.

    `wrong` is the mistake in a file of the user's own (lookmeta.Fault), or None.
    """
    params = [{"name": p.name, "kind": p.kind, "lo": p.lo, "hi": p.hi, "default": p.default, "label": p.label,
               "choices": list(p.choices)} for p in getattr(m, "params", ())]
    if wrong is not None:
        params, error = [], f"{wrong.path.name}{f', line {wrong.line}' if wrong.line else ''}: {wrong.what}"
    else:
        error = getattr(m, "error", "")
    return {"id": lid, "source": source, "name": getattr(m, "name", lid), "cost": getattr(m, "cost", ""),
            "group": str(getattr(m, "group", "") or ""), "music": any(p["name"] == "react" for p in params),
            "about": getattr(m, "about", ""), "error": error, "own": bool(getattr(m, "user", False)), "params": params}


def wall_look_about(r: dict) -> str:
    words = {"feed": "video", "mesh": "model"}
    bits = [", ".join(words.get(s, s) for s in r["source"].split("+")), r["group"], r["cost"], "music" if r["music"] else ""]
    return " · ".join(b for b in bits if b) + (f" · broken: {r['error']}" if r["error"] else "")


def wall_list(args: list[str]) -> None:
    """Handle `digitalis wall list`: print the scenes, videos, models and the rest by full name.

    The JSON's keys are the code's words (feeds, meshes, looks, rigs, reels). Scripts may read them.
    """
    L = wall_lib()
    as_json = "--json" in args
    what = [labels.WALL_WORDS.get(a.lower(), a.lower()) for a in args if a != "--json"]
    groups = ("scenes", "feeds", "meshes", "looks", "layers", "rigs", "reels")
    shown = {"feeds": "videos", "meshes": "models", "looks": "effects", "rigs": "cameras", "reels": "playlists"}
    if len(what) > 1 or (what and what[0] not in groups):
        usage("wall list")
    lib = L.load()
    st = load_state()
    cur = labels.state_item(st)
    out: dict[str, list] = {}
    # The user's own files are compiled once after each change, so a list can name a mistake in one.
    wrong = {f.path: f for f in wall_own_faults()[0]} if not what or what[0] in ("scenes", "looks", "layers") else {}
    if not what or what[0] == "scenes":
        out["scenes"] = [{"id": sc, "name": labels.scene_name(sc), "aliases": [a for a, i in labels.WALL_ALIASES.items() if i == sc],
                          "current": cur.get("kind") == "scene" and cur.get("scene") == sc} for sc in labels.SCENE_IDS]
        for sc, m in labels.lookmeta().scenes().items():
            row = wall_look_row(sc, m, "scene", wrong.get(m.path))
            out["scenes"].append(row | {"aliases": [], "current": cur.get("kind") == "scene" and cur.get("scene") == sc})
    for grp, table, kind, key in (("feeds", "clips", "feed", "clip"), ("meshes", "models", "mesh", "model")):
        if not what or what[0] == grp:
            out[grp] = [{"id": k, "name": labels.item_name({"kind": kind, key: k}, lib, look=False),
                         "state": e.get("state"), "collection": e.get("collection", ""), "look": e.get("look", ""),
                         "about": wall_entry_meta(e, table), "error": e.get("error", ""),
                         "current": cur.get("kind") == kind and cur.get(key) == k}
                        for k, e in sorted(lib[table].items(), key=lambda kv: (kv[1].get("collection") == "built-in",
                                                                              kv[1].get("collection", ""), kv[0]))]
    if not what or what[0] == "looks":
        out["looks"] = []
        for src in ("feed", "mesh"):
            for lid, m in L.looks(src).items():
                out["looks"].append(wall_look_row(lid, m, src, wrong.get(m.path)))
    if not what or what[0] == "layers":
        out["layers"] = [wall_look_row(lid, m, "+".join(getattr(m, "sources", ())), wrong.get(m.path)) for lid, m in L.layers().items()]
    if not what or what[0] == "rigs":
        out["rigs"] = [{"id": r, "name": n} for r, n in labels.RIGS]
    if not what or what[0] == "reels":
        out["reels"] = [{"id": k, "name": labels.item_name({"kind": "reel", "name": k}, lib), "items": len(r["items"]),
                         "order": r["order"], "transition": r["transition"],
                         "current": cur == {"kind": "reel", "name": k}} for k, r in lib["reels"].items()]
    unread = bool(lib.get("trouble")) and any(g in out for g in ("feeds", "meshes"))
    if unread:
        print(f"digitalis: {lib['trouble']}", file=sys.stderr)
    if as_json:
        print(json.dumps(out if not what else out[what[0]], indent=1, ensure_ascii=False))
        return
    for grp, rows in out.items():
        if what == [] or len(out) > 1:
            print(shown.get(grp, grp).upper())
        if not rows and unread and grp in ("feeds", "meshes"):      # the library can't be read, which isn't an empty one
            print("  Couldn't be read")
        elif not rows:
            print({"feeds": "  No videos yet. digitalis wall add FILE",
                   "meshes": "  No models yet. digitalis wall add FILE",
                   "looks": "  None found, so a part of Digitalis is missing.",
                   "layers": "  None found, so a part of Digitalis is missing.",
                   "reels": "  No playlists yet. digitalis wall playlist new Night rain"}.get(grp, "  None"))
        for r in rows:
            mark = "*" if r.get("current") else " "
            extra = {"scenes": lambda r: ("also " + ", ".join(r["aliases"])) if r["aliases"] else wall_look_about(r | {"source": ""}) if r.get("own") else "",
                     "feeds": lambda r: r["about"], "meshes": lambda r: r["about"],
                     "looks": wall_look_about, "layers": wall_look_about,
                     "rigs": lambda r: "", "reels": lambda r: f"{r['items']:,} item{'s' if r['items'] != 1 else ''} · {r['order']} · {r['transition']}"}[grp](r)
            print(f" {mark} {r['id']:<22} {r['name']:<34} {extra}".rstrip())
        if len(out) > 1:
            print()


def wall_no_scene(mine) -> str:
    """Say what a file of the user's own is instead of a wallpaper."""
    if mine.error:
        return f"{mine.path.name} can't be shown.\n  {labels.lookmeta().fault(mine)}"
    if mine.role == "scene":
        return f"{mine.name} is called {mine.id!r} here.\n  digitalis wall {mine.id}"
    how = "digitalis wall layers" if mine.role == "layer" else f"digitalis wall {'video' if 'feed' in mine.sources else 'model'} ID effect"
    kind = "a layer, which goes over a wallpaper" if mine.role == "layer" else "an effect, which draws a video or a model"
    return f"{mine.name} is {kind}.\n  {how} {mine.id}\n  With //! role scene, its file would be a wallpaper of its own."


def wall_check(args: list[str]) -> None:
    """Handle `digitalis wall check`: compile the user's own effects, layers and scenes."""
    if args not in ([], ["--json"]):
        usage("wall check")
    faults, sure = wall_own_faults()
    looks, wrong = labels.lookmeta().own(), {f.path: f for f in faults}
    if args:
        print(json.dumps({"compiled": sure, "files": [{"path": str(m.path), "id": m.id, "kind": {"base": "effect"}.get(m.role, m.role),
                                                       "line": f.line if (f := wrong.get(m.path)) else 0, "error": f.what if f else ""} for m in looks]},
                         indent=1, ensure_ascii=False))
    elif not looks:
        print(f"You have no effects, layers or scenes of your own yet. They go in {labels.OWN_LOOKS}")
    for m in looks if not args else ():
        f = wrong.get(m.path)
        print(f"{m.path}{f':{f.line}' if f and f.line else ''}: {f.what if f else 'fine' if sure else 'its header is fine'}"
              + (f", but //! {' and //! '.join(m.extra)} means nothing here" if m.extra else ""))
    if not sure:
        print("digitalis: The GLSL itself wasn't compiled, because that takes the graphics of a session.", file=sys.stderr)
    if faults:
        sys.exit(1)


def wall_status(args: list[str]) -> None:
    """Handle `digitalis wall status`: print what the wallpaper shows, and how it is drawn."""
    if any(a != "--json" for a in args):
        usage("wall status")
    L = wall_lib()
    st = load_state()
    lib = L.load()
    running = bool(running_pid("wall"))
    ans = wall_sock({"status": True}, timeout=1.0) if running else None
    out = {"on": st.get("wall_on", True), "running": running, "name": labels.wall_name(st, lib),
           "item": labels.state_item(st)}
    if ans:
        out |= {k: ans[k] for k in ("scene", "fps", "by_processor", "backend", "error", "ready", "item") if k in ans}
        if isinstance(ans.get("item"), dict):
            out["showing"] = labels.item_name(ans["item"], lib)
    if "--json" in args:
        print(json.dumps(out, indent=1, ensure_ascii=False))
        return
    print(out["name"] if out["on"] else f"off (it was {out['name']})")
    if ans:
        fps = ans.get("fps")
        bits = [(f"{fps:.0f} fps" if fps else "at rest") if isinstance(fps, (int, float)) else "",
                wall_decoder(ans.get("backend")), f"showing {out['showing']}" if out.get("showing") and out["showing"] != out["name"] else ""]
        if any(bits):
            print("  " + " · ".join(b for b in bits if b))
        if ans.get("by_processor"):
            print("  Drawn by the processor, as the graphics have no driver. So it moves at a lower rate, and leaves the rest to your windows.")
        if ans.get("error"):
            print(f"  {ans['error']}")
    elif out["on"]:
        print("  It runs, but it isn't answering. digitalis wall restart starts it again." if running else
              "  It should be on, but it isn't running. digitalis wall on starts it.")


def wall_manage(args: list[str]) -> None:
    """Handle `digitalis wall manage`: open the manager, or bring its window to the front."""
    tabs = ("scenes", "feeds", "meshes", "reels")
    args = [labels.WALL_WORDS.get(a.lower(), a) for a in args]
    if any(a not in (*tabs, "--add") for a in args):
        usage("wall manage")
    py = REPO / "widgets" / "wall" / "manager.py"
    if not py.exists():
        raise Fail(f"The wallpaper manager is missing from this copy of Digitalis.\n  {py}")
    # Import it as a module, because Python keeps the bytecode of modules and not of scripts.
    code = f"import sys; sys.path.insert(0, {str(py.parent)!r}); import manager; sys.exit(manager.main(sys.argv[1:]))"
    spawn_env = dict(os.environ) | widget_env()
    try:
        subprocess.Popen([sys.executable, "-c", code, *args], env=spawn_env, start_new_session=True,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=open(RUN / "wall-manager.log", "a") if RUN.is_dir() else subprocess.DEVNULL)
    except OSError as e:
        raise Fail(f"The wallpaper manager didn't start.\n  {e}") from None


def wall_cycle_order(st: dict, lib) -> list[str]:
    """Return the order of Super+Shift+W: the scenes, then each other kind that has one to play."""
    L = wall_lib()
    kinds = wall_running_kinds()
    order = list(labels.scene_ids(broken=False))
    if "feed" in kinds and L.recent(lib, "clips", 1):
        order.append("feed")
    if "mesh" in kinds:
        order.append("mesh")
    if "reel" in kinds and any(r["items"] for r in lib.get("reels", {}).values()):
        order.append("reel")
    return order


def cmd_wall(args: list[str]) -> None:
    """Handle `digitalis wall`: run a subcommand, or show a scene by its ID or another name.

    `video`, `model` and `playlist` alone show the last one. Without words, toggle.
    """
    want = args[0] if args else "toggle"
    want = {"on": "start", "off": "stop"}.get(want, labels.WALL_WORDS.get(want.lower(), want))
    kind = labels.wall_id(want)
    subs = {"look": wall_look, "layers": wall_layers, "add": wall_add, "list": wall_list, "status": wall_status, "manage": wall_manage,
            "setup": wall_setup, "bench": wall_bench, "check": wall_check, "scan": wall_scan, "remove": wall_remove, "rm": wall_remove,
            "rename": wall_rename, "retry": wall_retry, "thumbs": wall_thumbs}
    scenes = labels.scene_ids()
    if want in subs:
        return subs[want](args[1:])
    if kind in ("feed", "mesh"):
        return wall_media(kind, args[1:])
    if kind == "reel":
        return wall_reel(args[1:])
    if want == "scene":
        if len(args) > 2 or (len(args) == 2 and labels.wall_id(args[1]) not in scenes):
            if len(args) == 2:
                raise NoSuch(f"There's no scene called {args[1]!r}.{near(args[1], [*scenes, *labels.WALL_ALIASES])}\n"
                             "  digitalis wall list scenes shows them all.")
            usage("wall scene")
        want = labels.wall_id(args[1]) if len(args) == 2 else load_state().get("wall_scene", scenes[0])
        args = [want]
    if kind in scenes:
        want = kind
    if want in scenes and len(args) > 1:            # `wall rain layers rings+hud rings.react=1`
        new = wall_scene_state(want, args[1:], load_state())
        st = wall_show(lambda s: s.update(new, wall=want))
        print(labels.wall_name(st))
        return
    if len(args) > 1 or want not in (*scenes, "start", "stop", "toggle", "cycle", "restart"):
        if len(args) == 1 and not want.startswith("-"):
            words = {**{w: w for w in (*scenes, *subs, "effect", "video", "model", "playlist", "scene", "on", "off", "toggle", "cycle", "restart")
                        if w != "look"}, **{a: a for a in labels.WALL_ALIASES}}
            if mine := next((m for m in labels.lookmeta().own() if args[0].lower() in (m.id, m.path.stem.lower())), None):
                raise NoSuch(wall_no_scene(mine))
            raise NoSuch(f"There's no wallpaper or wall command called {args[0]!r}.{near(args[0], words)}\n  digitalis help wall lists the scenes and what else it takes.")
        usage("wall")
    if (mine := labels.own_scene(want)) is not None:
        wall_refuse([mine])
    pid = running_pid("wall") or starting_pid("wall") or found_again("wall")
    if want == "toggle":
        want = "stop" if pid else "start"
    cycled = None
    with state_change() as st:
        if want == "cycle":
            lib = wall_lib().load()
            order = wall_cycle_order(st, lib)
            want = order[(order.index(st["wall"]) + 1) % len(order)] if st["wall"] in order else order[0]
            # The last one again, or another if that can't play now.
            for kind, table in (("feed", "clips"), ("mesh", "models")):
                sub, key = WALL_LAST[table]
                ready = wall_lib().recent(lib, table, len(lib[table])) if want == kind else []
                if ready and (st.get(sub) or {}).get(key) not in ready:
                    st[sub] = {key: ready[0]}
            full = [k for k, r in lib["reels"].items() if r["items"]]
            if want == "reel" and (st.get("wall_reel") or {}).get("name") not in full:
                st["wall_reel"] = {"name": full[0]}
            cycled = lib
        if want in scenes or want in labels.WALL_IDS:
            st["wall"] = want
            if want in scenes:
                st["wall_scene"] = want
            want = "start"
        st["wall_on"] = want != "stop"
    stopped_mark("wall", want == "stop")
    if want in ("stop", "restart"):
        stop_all("wall")
    if want != "stop":
        wall_live()
    if cycled is not None:            # from the keyboard, so say what it is now
        if st["wall"] == "mesh" and (m := (st.get("wall_mesh") or {}).get("model")) in wall_lib().BUILTINS:
            with contextlib.suppress(Exception):
                wall_lib().ensure_builtin(m)
        notify(labels.wall_name(st, cycled), tag="digitalis-wall", subject="Wallpaper")


def wall_scan(args: list[str]) -> None:
    if args:
        usage("wall scan")
    L = wall_lib()
    print(f"Looking in {L.MEDIA}…", file=sys.stderr)
    had = L.load(with_reels=False)["clips"]
    new, bad = L.scan(progress=wall_progress("new file"))
    wall_progress_end()
    lib = L.load(with_reels=False)
    for sid in new:
        table = "clips" if sid in lib["clips"] else "models"
        print(f"{'converted again' if sid in had else 'added'} {sid}\t{wall_entry_meta(lib[table][sid], table)}")
    for f, why in bad:
        print(f"digitalis: Couldn't import {f.name!r}.\n  {why}", file=sys.stderr)
    if not new and not bad:
        print("Nothing new")
    if bad:
        sys.exit(1)


def wall_thumbs(args: list[str]) -> None:
    """Handle `digitalis wall thumbs`: draw the previews that models lack, all in one render."""
    if args:
        usage("wall thumbs")
    L = wall_lib()
    want = L.missing_strips()
    builtins = [b for b in L.BUILTINS if b in want]
    for b in builtins:                          # a built-in model is made on first use
        with contextlib.suppress(L.ImportFailed):
            L.ensure_builtin(b)
    done = L.render_strips(want, progress=wall_progress("models"))
    wall_progress_end()
    print(f"Drew {len(done):,} of the {len(want):,} missing model previews" if want else "Every model has its preview")


# For each table of the library: the last one in state.json, and the field that names it.
WALL_LAST = {"clips": ("wall_feed", "clip"), "models": ("wall_mesh", "model")}


def wall_live() -> None:
    """Have the wallpaper show the state as it is now, and start it if it doesn't run."""
    if not tell("wall", signal.SIGUSR2):
        service("wall")


def wall_gone(sub: str, key: str, sid: str) -> None:
    """Take a removed video, model or playlist out of the state.

    If it was playing, the last scene comes on. A wallpaper that is off stays off.
    """
    with state_change() as st:
        if (st.get(sub) or {}).get(key) != sid:
            return
        st[sub] = {}
        played = st["wall"] == sub.removeprefix("wall_")
        if played:
            st["wall"] = st["wall_scene"]
    if played and st["wall_on"]:
        wall_live()


def wall_remove(args: list[str]) -> None:
    if len(args) != 1:
        usage("wall remove")
    L = wall_lib()
    try:
        table, sid, e = L.remove(args[0])
    except L.ImportFailed as e:
        raise Fail(str(e)) from None
    wall_gone(*WALL_LAST[table], sid)
    print(f"Removed {e.get('name', sid)}")


def wall_rename(args: list[str]) -> None:
    if len(args) < 2:
        usage("wall rename")
    L = wall_lib()
    try:
        table, sid, name = L.rename(args[0], " ".join(args[1:]))
        print(name)
    except L.ImportFailed as e:
        raise Fail(str(e)) from None
    sub, key = WALL_LAST[table]
    if (load_state().get(sub) or {}).get(key) == sid:
        tell("wall", signal.SIGUSR2)            # the tag in the corner shows the name


def wall_retry(args: list[str]) -> None:
    """Handle `digitalis wall retry`: import a failed one again, or from another FILE."""
    if len(args) not in (1, 2):
        usage("wall retry")
    L = wall_lib()
    word = L.named(args[0])[0]
    try:
        L.retry(args[0], progress=wall_progress(word), path=args[1] if len(args) == 2 else None)
    except L.ImportFailed as e:
        raise Fail(f"Couldn't import {word!r}. {e}") from None
    finally:
        wall_progress_end()
    print(f"{word} is ready")
