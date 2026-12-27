"""The library when things go wrong.

That is a broken index, a full disk, an entry removed or added twice during its import, a missing
copy or original, names that aren't ASCII or not even text, links, a file found again, two writers
at once, and what is left in the cache. The conversion itself is replaced:
tests/wall/test_library.py runs the real one. Run as `python3
tests/wall-manager/test_library_robust.py`.
"""
from __future__ import annotations

import contextlib
import errno
import fcntl
import json
import multiprocessing
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "wall"))
from _sandbox import sandbox, wall_dir  # noqa: E402

ROOT = sandbox()
wall_dir()
import library as L  # noqa: E402

SRC = ROOT / "src"
IMPORT_CLIP, IMPORT_MODEL = L._import_clip, L._import_model                              # the real one: fresh() puts fake_import in


def fake_import(sid, path, report, *_):
    """What an import leaves: the entry's pictures (and here always a proxy)."""
    report("probe", None)
    if not Path(path).read_bytes():
        raise L.ImportFailed("Can't read this file: empty")
    out = {}
    for key, d, name in (("proxy", L.PROXY, f"{sid}.mp4"), ("strip", L.THUMBS, f"{sid}-strip.png"),
                         ("poster", L.THUMBS, f"{sid}-poster.webp")):
        d.mkdir(parents=True, exist_ok=True)
        (d / name).write_bytes(b"x")
        out[key] = str(d / name)
    return {**out, "look": L.DEFAULT_FEED_LOOK}


def fresh() -> None:
    dirs = (L.DATA, L.CACHE, L.CONF, SRC)
    strays = [d for d in dirs if d == ROOT or not d.parent.resolve().is_relative_to(ROOT.resolve())]
    if strays:                                            # a real library: a variable of the caller's has won
        sys.exit(f"not in the test's own folder, nothing deleted: {strays}")
    for d in dirs:
        if d.is_symlink():
            d.unlink()
        shutil.rmtree(d, ignore_errors=True)
    SRC.mkdir(parents=True)
    L.VIDEOS.mkdir(parents=True)
    L.MODELS.mkdir(parents=True)
    L._import_clip, L._import_model = fake_import, IMPORT_MODEL


def clip(name: str, data: bytes = b"video", where: Path | None = None) -> Path:
    p = (where or SRC) / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)
    return p


def fails(fn, *words: str) -> str:
    try:
        fn()
    except L.ImportFailed as e:
        assert all(w in str(e) for w in words), str(e)
        return str(e)
    raise AssertionError(f"it went through (wanted: {words})")


def files_under(d: Path) -> list[str]:
    return sorted(str(p.relative_to(d)) for p in d.rglob("*") if p.is_file())


def test_empties_its_own_folder_only() -> None:
    fresh()
    real = ROOT.with_name(ROOT.name + "-not-mine")        # standing in for a library this test wasn't given
    real.mkdir()
    (real / "film.mp4").write_bytes(b"x")
    was, L.DATA = L.DATA, real
    try:
        fresh()
        raise AssertionError("it went on")
    except SystemExit:
        assert (real / "film.mp4").exists()
    finally:
        L.DATA = was
        shutil.rmtree(real)


def test_broken_index_is_kept() -> None:
    fresh()
    a = L.add(clip("one.mp4"))
    whole = L.INDEX.read_text()
    L.INDEX.write_text(whole[:-20])                       # an edit by hand gone wrong
    assert L.load(with_reels=False)["clips"] == {}        # nothing to show, and nothing raised
    L.touch("models", "knot")                             # the next change must not write over it
    kept = [p for p in L.DATA.iterdir() if p.name.startswith("library.json.broken")]
    assert len(kept) == 1 and kept[0].read_text() == whole[:-20], list(L.DATA.iterdir())
    # tables that aren't tables, an entry that isn't one, a second one in the same second: the rest
    # is used, and each is kept whole
    texts = [json.dumps({"version": 1, "clips": [1, 2], "models": {"m": {"name": "M"}}}),
             json.dumps({"clips": {a: {"name": "A"}, "Not An Id": {"name": "B"}}}), json.dumps({"clips": {a: "x"}}),
             json.dumps({"version": 1, "clip": {a: {"name": "A"}}, "models": {}}),
             json.dumps({"clips": {}, "ignored": "videos/x.mp4"}), "[]", '{"clips": 1']
    for text in texts:
        L.INDEX.write_text(text)
        fails(lambda: L.remove("nobody"), "nothing called")   # a change that comes to nothing, twice: one copy
        fails(lambda: L.remove("nobody"), "nothing called")
        L.touch("models", "knot")
    kept = {p.read_text() for p in L.DATA.glob("library.json.broken-*")}
    assert kept == {whole[:-20], *texts} and len(list(L.DATA.glob("library.json.broken-*"))) == len(texts) + 1, kept
    assert L._whole(json.loads(L.INDEX.read_text()), L._read_index())
    L.INDEX.write_text(whole)
    if os.geteuid():                                      # there but not readable now: no edit at all
        L.INDEX.chmod(0)
        L.touch("clips", a)
        L.INDEX.chmod(0o600)
        assert json.loads(L.INDEX.read_text())["clips"].keys() == {a}


def test_full_disk_is_said() -> None:
    fresh()
    real, f = L._write_json, clip("one.mp4")

    def full(*_a):
        raise OSError(errno.ENOSPC, "No space left on device")
    L._write_json = full
    try:
        fails(lambda: L.add(f), "no space left on the disk")
    finally:
        L._write_json = real
    a = L.add(f)
    L._import_clip = lambda *_a: full()                   # full part way through
    fails(lambda: L.retry(a), "no space left on the disk")
    e = L.load()["clips"][a]
    assert e["state"] == "error" and "no space left on the disk" in e["error"], e


def fake_model(sid, path, up, report, *_):
    L.THUMBS.mkdir(parents=True, exist_ok=True)
    (L.THUMBS / f"{sid}-strip.png").write_bytes(b"model")
    return {"strip": str(L.THUMBS / f"{sid}-strip.png")}


def test_a_video_and_a_model_of_one_name() -> None:
    """fox.mp4 and fox.obj: removing the model once took the video, its entry and its file."""
    fresh()
    L._import_model = fake_model
    a, b = L.add(clip("fox.mp4")), L.add(clip("fox.obj"))
    assert a != b and L.load()["models"][b]["name"] == "Fox", (a, b)
    assert L.add(clip("knot.mp4")) != "knot"              # nor a built-in model's id
    L.remove(b)
    lib = L.load()
    assert a in lib["clips"] and b not in lib["models"] and Path(lib["clips"][a]["src"]).exists()
    # an index from before: both under one id, and one strip
    fresh()
    video, model = clip("fox.mp4", where=L.VIDEOS), clip("fox.obj", where=L.MODELS)
    L.THUMBS.mkdir(parents=True)
    strip = L.THUMBS / "fox-strip.png"
    strip.write_bytes(b"x")
    with L.editing() as lib:
        lib["clips"]["fox"] = {"name": "Fox", "src": str(video), "copy": L._mark(video), "size": 5, "added": time.time(), "state": "ready", "strip": str(strip)}
        lib["models"]["fox"] = {"name": "Fox", "src": str(model), "copy": L._mark(model), "size": 5, "added": time.time(), "state": "ready", "strip": str(strip)}
    for fn in (lambda: L.remove("fox"), lambda: L.rename("fox", "New"), lambda: L.retry("fox")):
        fails(fn, "video:fox", "model:fox")
    L.rename("clip:fox", "The video")
    L.remove("model:fox")
    e = L.load()["clips"]["fox"]
    assert e["name"] == "The video" and e["state"] == "ready" and video.exists() and strip.exists() and not model.exists()
    L.remove("fox")
    assert not video.exists() and not strip.exists()
    # a video that has a built-in model's id, before that model was ever used: the index has one
    # "knot"
    fresh()
    video = clip("knot.mp4", where=L.VIDEOS)
    with L.editing() as lib:
        lib["clips"]["knot"] = {"name": "My knot", "src": str(video), "copy": L._mark(video), "size": 5, "added": time.time(), "state": "ready"}
    for fn in (lambda: L.remove("knot"), lambda: L.rename("knot", "New"), lambda: L.retry("knot")):
        fails(fn, "video:knot", "model:knot")
    for fn in (lambda: L.remove("model:knot"), lambda: L.rename("teapot", "New"), lambda: L.retry("teapot")):
        fails(fn, "built in")
    assert video.exists() and L.rename("clip:knot", "New") == ("clips", "knot", "New")
    assert L.remove("clip:knot")[:2] == ("clips", "knot") and not video.exists()


def test_which_one_is_meant() -> None:
    """A token tells an entry from one that was made later under the same id.

    An entry is removed and added again within a second, or a playlist is made again with the same
    items. What was meant for the first doesn't reach the second. An entry from before there were
    tokens gets one with the next change.
    """
    fresh()
    f = clip("one.mp4")
    a = L.add(f)
    old, was = L.ref(L.load(), "clips", a), L.load()["clips"][a]
    L.remove(old)
    assert L.add(f) == a
    with L.editing() as lib:                              # alike in everything there was to tell them apart by
        lib["clips"][a]["added"] = was["added"]
    now = L._read_index()
    for fn in (lambda: L.remove(old), lambda: L.rename(old, "New"), lambda: L.retry(old)):
        fails(fn, "another one has its ID now")
    L.set_look("clips", a, "swarm", token=was["token"])
    assert L._read_index() == now and Path(now["clips"][a]["src"]).exists()
    now["clips"][a].pop("token")
    L._write_json(L.INDEX, now)
    old = L.ref(L.load(), "clips", a)
    assert L.rename(old, "New")[2] == "New" and L.load()["clips"][a]["token"]
    fails(lambda: L.remove(old), "another one has its ID now")       # by now it can't be told: it stays
    L.remove(a)                                           # typed by hand: whichever it is
    assert L.load()["clips"] == {}

    items = [{"kind": "scene", "scene": "rain"}]
    L.new_reel("Night", items)
    old = L.reels()["night"]["token"]
    assert L.edit_reel("night", lambda r: r.update(order="shuffle"), old)["token"] == old and L.remove_reel("night", old)
    L.new_reel("Night", items)
    assert L.edit_reel("night", lambda r: r["items"].pop(), old) is None and not L.remove_reel("night", old)
    assert L.reels()["night"]["items"] == items
    (L.REELS / "hand.json").write_text(json.dumps({"name": "By hand", "items": items}))
    r = L.edit_reel("hand", lambda r: r["items"].clear(), "")
    assert r["token"] and not r["items"] and not L.remove_reel("hand", "") and L.remove_reel("hand", r["token"])


def test_removed_while_importing() -> None:
    """REMOVE on a tile that is still importing stops the import, and nothing is left.

    No file stays in the drop folder, where the next scan would import it again, and no proxy or
    picture without an owner.
    """
    fresh()

    def removed_midway(sid, path, report, *_):
        made = [clip(n, b"x", where=d) for d, n in ((L.PROXY, f"{sid}.mp4"), (L.THUMBS, f"{sid}-strip.png"))]
        L.remove(sid)
        assert not [f for f in made if f.exists()]        # what was there by then goes with the entry
        for f in made:                                    # and what is made after, when the import ends
            f.write_bytes(b"x")
        return fake_import(sid, path, report)
    L._import_clip = removed_midway
    fails(lambda: L.add(clip("one.mp4")), "removed")
    assert L.load()["clips"] == {} and L.new_files() == [], L.new_files()
    assert files_under(L.CACHE) == [] and files_under(L.MEDIA) == [], (files_under(L.CACHE), files_under(L.MEDIA))
    # while it is copied in, before the entry has its copy
    fresh()
    copy = L._copy_in

    def cp(*a):
        copy(*a)
        L.remove("two")
    L._copy_in = cp
    try:
        fails(lambda: L.add(clip("two.mp4")), "removed")
    finally:
        L._copy_in = copy
    assert files_under(L.MEDIA) == [], files_under(L.MEDIA)


def test_removed_and_added_again() -> None:
    """Another process removes the entry and adds the file again while the first import runs.

    The first import must not write its result into the second's entry.
    """
    fresh()
    f = clip("one.mp4")

    def swapped(sid, path, report, *_):
        with L.editing() as lib:
            lib["clips"][sid] = {"name": "Second", "src": str(f), "state": "importing", "pid": 1, "stage": "proxy"}
        return fake_import(sid, path, report)
    L._import_clip = swapped
    fails(lambda: L.add(f))
    e = L._read_index()["clips"]["one"]
    assert e["name"] == "Second" and e["state"] == "importing", e


def test_a_failure_stays_with_its_import() -> None:
    """The same, and then the first import fails or has its proxy ready.

    Neither reaches the second's entry. Without the check, that entry would be marked as failed and
    its import ended, or its proxy would be replaced.
    """
    second = {"token": "0" * 16, "import": "1" * 16, "name": "Second", "src": "/x.mp4", "state": "importing", "pid": 1, "born": 0, "stage": "proxy", "p": 0.4}

    def swap(sid) -> None:
        L.remove(sid)
        with L.editing() as lib:
            lib["clips"][sid] = dict(second)
        clip(f"{sid}.mp4", b"the second's", where=L.PROXY)

    def fail(e: BaseException):
        def imp(sid, path, report, *_):
            swap(sid)
            raise e
        return imp
    for e in (L.ImportFailed("Can't read this file"), OSError(errno.EIO, "I/O error"), RuntimeError("a bug"),
              KeyError("x")):
        fresh()
        L._import_clip = fail(e)
        fails(lambda: L.add(clip("one.mp4")), "removed")
        assert L._read_index()["clips"]["one"] == second, (e, L._read_index()["clips"]["one"])
        assert files_under(L.CACHE) == ["proxy/one.mp4"] and files_under(L.MEDIA) == [], (e, files_under(L.CACHE))
    fresh()
    L._import_clip = IMPORT_CLIP
    probe, run = L.probe, L._ffmpeg_progress

    def convert(cmd, *_a, **_k):
        Path(cmd[-1]).write_bytes(b"the first's")
        swap("one")
        return 0, ""
    L.probe = lambda *_a: {"codec": "vp9", "w": 64, "h": 64, "fps": 30.0, "dur": 1.0}
    L._ffmpeg_progress = convert
    try:
        fails(lambda: L.add(clip("one.mp4")), "removed")
    finally:
        L.probe, L._ffmpeg_progress = probe, run
    assert L._read_index()["clips"]["one"] == second
    assert (L.PROXY / "one.mp4").read_bytes() == b"the second's" and files_under(L.CACHE) == ["proxy/one.mp4"], files_under(L.CACHE)


def test_added_again_while_removed() -> None:
    """Another file gets the id as soon as the index is let go of: what it has made so far stays.

    Also a video under the id of a model: they share the names of their pictures.
    """
    locked, l_model = L._locked, fake_model
    for file, table, made in (("one.mp4", "clips", L.PROXY / "one.mp4"), ("one.obj", "models", L.THUMBS / "one-strip.png")):
        fresh()
        L._import_model = l_model
        assert L.add(clip(file)) == "one"

        @contextlib.contextmanager
        def then_added(table=table, made=made):
            with locked():
                yield
            if "one" not in L._read_index()[table]:
                L._locked = locked
                with L.editing() as lib:
                    lib["clips"]["one"] = {"name": "New", "src": "/x.mp4", "state": "importing", "pid": 1}
                clip(made.name, b"the new one's", where=made.parent)
        L._locked = then_added
        try:
            L.remove("one")
        finally:
            L._locked = locked
        assert made.read_bytes() == b"the new one's" and files_under(L.MEDIA) == []
    # removed while it converts, with its proxy made but not yet in the entry: removed at once
    fresh()

    def half(sid, path, report, *_):
        clip(f"{sid}.mp4", b"x", where=L.PROXY)
        L.remove(sid)
        assert files_under(L.CACHE) == [], files_under(L.CACHE)
        return fake_import(sid, path, report)
    L._import_clip = half
    fails(lambda: L.add(clip("one.mp4")), "removed")


def test_clearing_up_holds_the_index() -> None:
    """An import that lost its entry checks that the id is free and deletes in one step.

    Another import can take the id, and put its proxy there, right after the check.
    """
    fresh()
    locked, held = L._locked, []

    @contextlib.contextmanager
    def watched():
        with locked():
            held.append(1)
            try:
                yield
            finally:
                held.pop()
    drop, dropped = Path.unlink, []

    def unlink(p, **k):
        if L.PROXY in p.parents or L.THUMBS in p.parents:
            dropped.append(bool(held))
        return drop(p, **k)

    def lost(sid, path, report, *_):
        with L.editing() as lib:
            del lib["clips"][sid]
        clip(f"{sid}.mp4", b"x", where=L.PROXY)
        report("proxy", 0.5)
    L._import_clip, L._locked, Path.unlink = lost, watched, unlink
    try:
        fails(lambda: L.add(clip("one.mp4")), "removed")
        assert files_under(L.CACHE) == [] and dropped and all(dropped), dropped
        # an index that can't be trusted takes nothing with it
        clip("two.mp4", b"x", where=L.PROXY)
        L.INDEX.write_text('{"clips": [], "models": {}}')
        L._lost("two")
        assert files_under(L.CACHE) == ["proxy/two.mp4"]
    finally:
        L._locked, Path.unlink = locked, drop


def test_strips_of_a_model_replaced_meanwhile() -> None:
    """Missing strips are drawn in the background, and meanwhile another model gets the id.

    The first model's picture isn't put on it. A model that is still there gets its own.
    """
    fresh()
    L._import_model = lambda *_a: {}
    for n in ("fox", "bunny"):
        L.add(clip(f"{n}.obj"))
    draw = ROOT / "draw.py"
    draw.write_text("import json, sys\nfor j in json.load(open(sys.argv[-1])):\n"
                    "    open(j['out'], 'w').write('drawn'); print(json.dumps({'out': j['out'], 'error': ''}), flush=True)\n")
    popen = subprocess.Popen

    def then_replaced(cmd, **k):
        L.remove("fox")
        with L.editing() as lib:
            lib["models"]["fox"] = {"name": "New", "src": "/new.obj", "state": "ready", "added": 5}
        clip("fox-strip.png", b"the new one's", where=L.THUMBS)
        return popen([sys.executable, str(draw), cmd[-1]], **k)
    L.subprocess.Popen = then_replaced
    try:
        done = L.render_strips(["fox", "bunny", "knot"])
    finally:
        L.subprocess.Popen = popen
    models = L._read_index()["models"]
    assert (L.THUMBS / "fox-strip.png").read_bytes() == b"the new one's" and "strip" not in models["fox"], models["fox"]
    assert done == ["bunny", "knot"] and Path(models["bunny"]["strip"]).read_text() == "drawn" and models["knot"]["builtin"]
    assert files_under(L.THUMBS) == ["bunny-strip.png", "fox-strip.png", "knot-strip.png"], files_under(L.THUMBS)


def _add_slowly(path: str, q) -> None:
    def slow(sid, p, report, *_):
        time.sleep(0.3)
        return fake_import(sid, p, report)
    L._import_clip = slow
    real = L._read_index

    def read(*a):                                         # wide open: both look before either writes
        r = real(*a)
        time.sleep(0.05)
        return r
    L._read_index = read
    try:
        q.put(L.add(path))
    except L.ImportFailed as e:
        q.put(f"! {e}")


def test_two_at_once() -> None:
    """The manager's scan on opening beside `digitalis wall scan`: one import, one entry."""
    fresh()
    f = clip("one.mp4", where=L.VIDEOS)
    ctx = multiprocessing.get_context("fork")
    q = ctx.Queue()
    ps = [ctx.Process(target=_add_slowly, args=(str(f), q)) for _ in range(2)]
    for p in ps:
        p.start()
    said = sorted(q.get(timeout=10) for _ in ps)
    for p in ps:
        p.join()
    assert list(L.load()["clips"]) == ["one"], list(L.load()["clips"])
    assert said[0].startswith("! ") and "already being imported" in said[0] and said[1] == "one", said


def _add_with_a_slow_disk(path: str, q) -> None:
    copy = L._copy_in

    def slow(*a):
        copy(*a)
        time.sleep(0.3)                                   # both have copied, neither has its place yet
    L._copy_in = slow
    q.put(L.add(path))


def test_two_files_of_one_name() -> None:
    """one/trip.mp4 and two/trip.mp4 added at once: each keeps its own file."""
    fresh()
    ctx = multiprocessing.get_context("fork")
    q = ctx.Queue()
    ps = [ctx.Process(target=_add_with_a_slow_disk, args=(str(clip("trip.mp4", d.encode(), where=SRC / d)), q)) for d in ("one", "two")]
    for p in ps:
        p.start()
    ids = {q.get(timeout=10) for _ in ps}
    for p in ps:
        p.join()
    clips = L.load()["clips"]
    assert ids == set(clips) == {"trip", "trip-2"}, clips
    for e in clips.values():
        assert Path(e["src"]).read_bytes() == Path(e["origin"]).parent.name.encode(), e
    L.remove("trip")
    assert Path(clips["trip-2"]["src"]).exists() and L.new_files() == []


def test_a_copy_never_lands_on_a_file() -> None:
    """A file appears in the drop folder just as a copy is given its name there.

    The copy then takes another name. The import that took the entry's place can also be the one
    that put it there. The same holds on a disk without links.
    """
    link, rename = os.link, L._rename_new
    hand = L.VIDEOS / "trip.mp4"

    def at_the_last(fn):                                  # between everything asked before and the step itself
        def step(src, dst):
            if Path(dst) == hand and not hand.exists():
                hand.write_bytes(b"put there by hand")
            return fn(src, dst)
        return step

    def no_links(*_a):
        raise PermissionError(errno.EPERM, "Operation not permitted")
    for ln, rn in ((at_the_last(link), rename), (no_links, at_the_last(rename))):
        fresh()
        L.os.link, L._rename_new = ln, rn
        try:
            a = L.add(clip("trip.mp4", b"the copy"))
        finally:
            L.os.link, L._rename_new = link, rename
        e = L.load()["clips"][a]
        assert (L.VIDEOS / "trip.mp4").read_bytes() == b"put there by hand"
        assert Path(e["src"]) == L.VIDEOS / "trip-2.mp4" and Path(e["src"]).read_bytes() == b"the copy", e
        assert files_under(L.MEDIA) == ["videos/trip-2.mp4", "videos/trip.mp4"], files_under(L.MEDIA)
    fresh()                                               # a disk with neither: said, and nothing left there

    def neither(*_a):
        raise OSError(errno.EINVAL, "Invalid argument")
    L.os.link, L._rename_new = no_links, neither
    try:
        fails(lambda: L.add(clip("trip.mp4")), "put the file there yourself")
    finally:
        L.os.link, L._rename_new = link, rename
    assert files_under(L.MEDIA) == [] and L.load()["clips"]["trip"]["state"] == "error"


def test_clearing_up_takes_only_its_own_copy() -> None:
    """The entry is removed while it converts, so its copy goes, and a new file gets the same name.

    The first import must not remove that file when it ends.
    """
    fresh()

    def swapped(sid, path, report, *_):
        L.remove(sid)
        clip("one.mp4", b"put there by hand", where=L.VIDEOS)
        return fake_import(sid, path, report)
    L._import_clip = swapped
    fails(lambda: L.add(clip("one.mp4")), "removed")
    assert (L.VIDEOS / "one.mp4").read_bytes() == b"put there by hand"
    # the index can't be written with the copy's name: the copy doesn't stay behind for a scan to
    # find
    fresh()
    write = L._write_json

    def full(path, obj):
        if any(e.get("copy") for e in obj["clips"].values()):
            raise OSError(errno.ENOSPC, "No space left on device")
        write(path, obj)
    locked, let_go = L._locked, []

    @contextlib.contextmanager
    def watched():                                        # a scan may look as soon as the index is let go of
        with locked():
            try:
                yield
            finally:
                let_go.extend(files_under(L.MEDIA))
    L._write_json, L._locked = full, watched
    try:
        fails(lambda: L.add(clip("two.mp4")), "no space left on the disk")
    finally:
        L._write_json, L._locked = write, locked
    assert let_go and all(n.endswith(".part") for n in let_go), let_go
    assert files_under(L.MEDIA) == [] and L.load()["clips"]["two"]["state"] == "error"


def test_working_files_are_an_imports_own() -> None:
    """Two imports in one process have the same id: removed while it converts, and added again.

    What the first still writes, and removes at its end, isn't the second's.
    """
    fresh()
    src, info = clip("one.mp4"), {"w": 64, "h": 64, "fps": 30.0, "dur": 1.0}
    seen: list[str] = []

    def popen(cmd, **_k):
        seen.extend(Path(a).name for a in cmd if Path(a).name.startswith("."))
        raise OSError(errno.ENOENT, "none here")
    real, L.subprocess.Popen = subprocess.Popen, popen
    try:
        for make in (lambda c: L.make_proxy(src, L.PROXY / "one.mp4", info, (64, 64), claim=c),
                     lambda c: L.make_thumbs("one", src, info, c), lambda c: L.bake(src, L.MESH / "one.dgmesh", claim=c),
                     lambda c: L.mesh_strip("one", {"kind": "mesh", "model": "one"}, c)):
            for tok in ("1" * 16, "2" * 16):
                seen.clear()
                with contextlib.suppress(OSError, L.ImportFailed):
                    make(L.Claim("clips", "one", tok))
                assert seen and all(f"{os.getpid()}-{tok}" in n for n in seen), seen
    finally:
        L.subprocess.Popen = real


def test_a_mesh_baked_again_for_a_model_that_went() -> None:
    """The wallpaper bakes a model's missing mesh again while the model is replaced under its id.

    The new model's mesh stays. A model that is still there gets the mesh.
    """
    try:
        import mesh
    except ImportError as e:
        print(f"  skipped: a mesh baked again: {e}")
        return
    wrap, popen = L.wrap, subprocess.Popen
    for replaced in (True, False):
        fresh()
        f, baked = clip("fox.obj", where=L.MODELS), L.MESH / "fox.dgmesh"
        with L.editing() as lib:
            lib["models"]["fox"] = {"name": "Fox", "src": str(f), "state": "ready", "baked": str(baked)}

        def bake(cmd, replaced=replaced, f=f, baked=baked, **k):
            if replaced:
                L.remove("fox")
                with L.editing() as lib:
                    lib["models"]["fox"] = {"name": "New", "src": str(f), "state": "ready", "baked": str(baked)}
                baked.write_bytes(b"the new one's")
            return popen(["sh", "-c", 'echo again > "$1"; echo "{}"', "sh", cmd[-1]], **k)
        L.wrap, L.subprocess.Popen = (lambda cmd, *_a: cmd), bake
        try:
            s = mesh.MeshSource()
            s.open({"kind": "mesh", "model": "fox"}, L.model("fox"))
            s._bake.join(10)
        finally:
            L.wrap, L.subprocess.Popen = wrap, popen
        assert baked.read_bytes() == (b"the new one's" if replaced else b"again\n"), baked.read_bytes()
        assert files_under(L.MESH) == ["fox.dgmesh"]


def test_two_imports_in_one_process() -> None:
    """A second ADD starts from the progress of the first, and each has a working file of its own.

    The first's copy has its final name by then, so a shared file would put the second's data into
    it.
    """
    fresh()
    done = []

    def second(stage, _p, _note):
        if stage == "probe" and not done:
            done.append(1)
            L.add(clip("two.mp4", b"the second"))
    L.add(clip("one.mp4", b"the first"), progress=second)
    assert {k: Path(e["src"]).read_bytes() for k, e in L.load()["clips"].items()} == {"one": b"the first", "two": b"the second"}


def test_added_again() -> None:
    fresh()
    f = clip("one.mp4")
    a = L.add(f)
    assert L.add(f) == a
    copy = Path(L.load()["clips"][a]["src"])
    copy.unlink()                                         # the library's copy is gone, the original is given again
    assert L.add(f) == a and L.load()["clips"][a]["state"] == "ready", L.load()["clips"][a]
    assert Path(L.load()["clips"][a]["src"]).exists()
    time.sleep(0.01)
    f.write_bytes(b"another video altogether")            # the same name, another file: an entry of its own
    b = L.add(f)
    assert b != a and Path(L.load()["clips"][b]["src"]).read_bytes() == b"another video altogether"


def test_another_file_of_the_same_size() -> None:
    """The file of an entry is replaced by another of the same size, to the byte, and given to ADD.

    It is imported again. An original replaced in the same way within the same second is another
    video.
    """
    fresh()
    times = []

    def count(sid, path, report, *_):
        times.append(Path(path).read_bytes())
        return fake_import(sid, path, report)
    L._import_clip = count
    f = clip("one.mp4", b"first", where=L.VIDEOS)
    a = L.add(f)
    assert L.add(f) == a and times == [b"first"]
    st = f.stat()
    f.write_bytes(b"other")
    os.utime(f, ns=(st.st_atime_ns, st.st_mtime_ns + 1000))
    assert L.add(f) == a and times == [b"first", b"other"], times
    g = clip("two.mp4", b"first")
    b = L.add(g)
    assert L.add(g) == b
    st = g.stat()
    g.write_bytes(b"other")
    os.utime(g, ns=(st.st_atime_ns, st.st_mtime_ns - st.st_mtime_ns % 10**9 + (st.st_mtime_ns + 1000) % 10**9))
    c = L.add(g)
    assert c != b and Path(L.load()["clips"][c]["src"]).read_bytes() == b"other", (b, c)
    # an entry from before the times were kept: as it was, by size and second
    with L.editing() as lib:
        for e in lib["clips"].values():
            e.pop("stamp", None)
            e.pop("from", None)
    n = len(times)
    assert L.add(f) == a and L.add(g) in (b, c) and len(times) == n


def test_a_file_in_the_copys_place_stays() -> None:
    """The library's copy was replaced by hand. REMOVE takes the entry and leaves that file."""
    fresh()
    a = L.add(clip("one.mp4"))
    mine = clip("one.mp4", b"put there by hand", where=L.VIDEOS)
    L.remove(a)
    assert mine.read_bytes() == b"put there by hand" and L.new_files() == []
    for again in (L.add, lambda _f: L.retry("two")):      # also once it was imported in the copy's stead
        fresh()
        L.add(clip("two.mp4"))
        mine = clip("two.mp4", b"put there by hand", where=L.VIDEOS)
        again(mine)
        assert L.load()["clips"]["two"]["state"] == "ready"
        L.remove("two")
        assert mine.exists()


def test_whose_file_it_is() -> None:
    """REMOVE deletes only the very file that ADD made.

    It keeps a file put in its place that differs only in its inode. It also keeps every file of an
    entry from before copies were marked, whatever its times are.
    """
    def left() -> tuple:
        return files_under(L.MEDIA), L._read_index()["ignored"]
    copy = L.VIDEOS / "one.mp4"
    fresh()
    L.add(f := clip("one.mp4"))
    L.retry("one")                                        # still the one
    L.remove("one")
    assert left() == ([], [])
    fresh()
    L.add(clip("one.mp4"))
    shutil.copy2(f, SRC / "again.mp4")
    os.replace(SRC / "again.mp4", copy)
    # Imported again in place of the copy, so the library doesn't own it any longer.
    L.retry("one")
    L.remove("one")
    assert left() == (["videos/one.mp4"], ["videos/one.mp4"])
    for replaced in (False, True):
        fresh()
        L.add(clip("one.mp4"))
        with L.editing() as lib:                          # as older versions left it: added before it was done
            e = lib["clips"]["one"]
            e.pop("copy", None), e.pop("ino", None)
            e.update(copied=True, added=round(time.time()) - 5, made=time.time())
        if replaced:
            clip("one.mp4", b"other", where=L.VIDEOS)
        L.retry("one")
        L.remove("one")
        assert left() == (["videos/one.mp4"], ["videos/one.mp4"])
    fresh()                                               # a copy that is gone leaves its name free
    L.add(clip("one.mp4"))
    copy.unlink()
    L.remove("one")
    clip("one.mp4", b"another", where=L.VIDEOS)
    assert [p.name for p in L.new_files()] == ["one.mp4"]


def test_replaced_as_it_gets_its_name() -> None:
    """A file is moved over the copy at the moment that the copy gets its name.

    It isn't taken for the copy, neither if the index then can't be written nor if the entry is
    removed.
    """
    place, write = L._place, L._write_json

    def replaced(*a):
        dst = place(*a)
        os.replace(clip("by hand.mp4", b"put there by hand"), dst)
        return dst

    def full(path, obj):
        if any(e.get("copy") for e in obj["clips"].values()):
            raise OSError(errno.ENOSPC, "No space left on device")
        write(path, obj)
    for writes in (full, write):
        fresh()
        L._place, L._write_json = replaced, writes
        try:
            with contextlib.suppress(L.ImportFailed):
                L.add(clip("one.mp4"))
        finally:
            L._place, L._write_json = place, write
        assert L.load()["clips"]["one"]["state"] == ("error" if writes is full else "ready")
        L.remove("one")
        assert (L.VIDEOS / "one.mp4").read_bytes() == b"put there by hand"


def test_an_original_whose_copy_was_replaced() -> None:
    """A is copied in, and the copy is then replaced with B by hand. B is given to ADD, or not.

    A is another video from then on, and ADD must not answer with B.
    """
    for told in (True, False):
        fresh()
        f = clip("one.mp4", b"video A")
        a = L.add(f)
        time.sleep(0.01)
        mine = clip("one.mp4", b"video B", where=L.VIDEOS)
        assert not told or L.add(mine) == a
        b = L.add(f)
        clips = L.load()["clips"]
        assert b != a and Path(clips[b]["src"]).read_bytes() == b"video A" and mine.read_bytes() == b"video B", (a, b)
        assert L.add(f) == b


def test_names() -> None:
    fresh()
    for file, name, sid in (("Été à Paris.mp4", "Été À Paris", "ete-a-paris"), ("東京の夜.mp4", "東京の夜", "item"),
                            ("雨_1080p60_h264.mp4", "雨 1080p60", "1080p60"), ("हिन्दी.mp4", "हिन्दी", "item-2"),
                            ("東京の夜.mkv", "東京の夜 2", "item-3"),
                            ("night_drive_4k_hevc.mp4", "Night Drive 4k", "night-drive-4k")):
        a = L.add(clip(file, file.encode()))
        assert (a, L.load()["clips"][a]["name"]) == (sid, name), (a, L.load()["clips"][a]["name"])
    # bytes that aren't UTF-8 (an old zip's Latin-1 names): imported, and the index still reads
    odd = Path(os.fsdecode(os.fsencode(str(SRC)) + b"/caf\xe9 noir.mp4"))
    odd.write_bytes(b"v")
    a = L.add(odd)
    e = L.load()["clips"][a]
    assert e["state"] == "ready" and Path(e["src"]).exists() and e["name"] == "Caf Noir", e
    e["src"].encode()                                     # its copy has a name every tool can be given
    assert len(L.load()["clips"]) == 7 and L.add(odd) == a
    # With this name it can't be used in place, and the message must still be printable.
    odd.rename(L.VIDEOS / odd.name)
    fails(lambda: L.add(L.VIDEOS / odd.name), "Rename the file").encode()
    was = L._read_index()                                 # nor by LOCATE, nor RETRY: the entry stays as it was
    fails(lambda: L.retry("item", path=L.VIDEOS / odd.name), "Rename the file").encode()
    assert L._read_index() == was
    with L.editing() as lib:
        lib["clips"]["item"]["src"] = str(L.VIDEOS / odd.name)
    was = L._read_index()
    fails(lambda: L.retry("item"), "Rename the file").encode()
    assert L._read_index() == was


def test_links() -> None:
    fresh()
    far = clip("far.mp4", where=SRC / "elsewhere")
    (L.VIDEOS / "linked.mp4").symlink_to(far)             # a link in the drop folder
    assert [p.name for p in L.new_files()] == ["linked.mp4"]
    a = L.add(L.new_files()[0])
    assert L.new_files() == []
    L.remove(a)
    assert L.new_files() == [] and far.exists(), "a removed link came back"
    fresh()                                               # the whole media folder on another disk, by a link
    big = SRC / "big"
    shutil.rmtree(L.MEDIA)
    (big / "videos" / "trips").mkdir(parents=True)
    (big / "models").mkdir()
    L.MEDIA.symlink_to(big)
    f = clip("sea.mp4", where=L.VIDEOS / "trips")
    a = L.add(f)
    e = L.load()["clips"][a]
    assert files_under(big) == ["videos/trips/sea.mp4"], files_under(big)       # used where it is, not copied beside itself
    assert e["collection"] == "trips" and not e.get("copy"), e
    L.remove(a)
    assert f.exists() and L.new_files() == []


def test_one_file_by_two_paths() -> None:
    """media/videos is a link to another disk, and ADD gets a copy there by the disk's own path.

    That is the entry that exists. With two entries on one file, removing either would delete it for
    both.
    """
    fresh()
    big = SRC / "big"
    big.mkdir()
    L.VIDEOS.rmdir()
    L.VIDEOS.symlink_to(big)
    a = L.add(clip("sea.mp4"))
    copy = big / "sea.mp4"
    assert copy.exists() and L.add(copy) == a and L.add(L.VIDEOS / "sea.mp4") == a and len(L.load()["clips"]) == 1
    with L.editing() as lib:                              # an index that has both already
        lib["clips"]["sea-2"] = {"name": "Sea 2", "src": str(copy), "state": "ready"}
    L.remove(a)
    assert copy.exists() and L.load()["clips"]["sea-2"]["state"] == "ready"
    fresh()                                               # and the copy goes with its one entry
    L.VIDEOS.rmdir()
    big.mkdir()
    L.VIDEOS.symlink_to(big)
    a = L.add(clip("sea.mp4"))
    L.remove(a)
    assert files_under(big) == [] and L.load()["clips"] == {}
    assert L._read_index()["ignored"] == [], L._read_index()["ignored"]


def test_one_entry_a_file() -> None:
    """An entry's copy is gone, and its original is now a link to another entry's file.

    ADD on that file returns that other entry and doesn't move the first onto it. LOCATE onto it is
    refused.
    """
    fresh()
    f = clip("a.mp4", b"the first")
    a = L.add(f)
    b = L.add(clip("b.mp4", b"the second", where=L.VIDEOS))
    Path(L.load()["clips"][a]["src"]).unlink()
    f.unlink()
    f.symlink_to(L.VIDEOS / "b.mp4")
    before = L._read_index()
    assert L.add(L.VIDEOS / "b.mp4") == b
    fails(lambda: L.retry(a, path=L.VIDEOS / "b.mp4"), "already", "B")
    assert L._read_index() == before


def test_one_file_by_a_hard_link() -> None:
    """A hard link gives a file a second name, which no path shows.

    ADD, LOCATE and the scan find the entry that exists. REMOVE leaves that name, and keeps it out
    of the next scan.
    """
    for ours in (False, True):
        fresh()
        a = L.add(clip("sea.mp4", where=None if ours else L.VIDEOS))
        b = L.add(clip("fox.mp4", b"another", where=L.VIDEOS))
        also = L.VIDEOS / "also.mp4"
        os.link(L.load()["clips"][a]["src"], also)
        assert L.new_files() == [] and L.add(also) == a
        fails(lambda also=also, b=b: L.retry(b, path=also), "already", "Sea")
        L.remove(a)
        assert also.exists() and L.new_files() == [] and (L.VIDEOS / "sea.mp4").exists() is not ours, ours


def test_converted_copies_gone() -> None:
    """~/.cache was cleared, and a scan makes the converted copies again.

    The manager scans when it opens. The entries stay as they were. An entry whose file is missing
    too is left alone.
    """
    fresh()
    a, b, c = (L.add(clip(n, n.encode())) for n in ("one.mp4", "two.mp4", "three.mp4"))
    was = L.load()["clips"]
    assert L.new_files() == []
    Path(was[a]["proxy"]).unlink()
    Path(was[b]["proxy"]).unlink()
    Path(was[b]["src"]).unlink()
    assert [str(p) for p in L.new_files()] == [was[a]["src"]]
    assert L.scan() == ([a], []) and L.new_files() == []
    now = L.load()["clips"]
    assert Path(now[a]["proxy"]).exists() and list(now) == [a, b, c] and now[b]["state"] == "missing"
    assert {k: now[a][k] for k in ("token", "name", "src", "copy")} == {k: was[a][k] for k in ("token", "name", "src", "copy")}
    assert now[c] == was[c]


def test_cut_off_import() -> None:
    """An import whose process is gone becomes an error that can be retried.

    This holds if another process has its number, because after a restart a low number is always
    taken.
    """
    fresh()
    a = L.add(clip("one.mp4"))
    with L.editing() as lib:
        lib["clips"][a].update(state="importing", pid=os.getppid(), born=1)
    assert L.load()["clips"][a]["state"] == "error"
    assert L.retry(a) == a and L.load()["clips"][a]["state"] == "ready"


def test_retry_keeps_the_effect() -> None:
    fresh()
    a = L.add(clip("one.mp4"))
    L.set_look("clips", a, "swarm")
    L.retry(a)
    assert L.load()["clips"][a]["look"] == "swarm"


def test_found_again() -> None:
    """LOCATE: the entry keeps its id (playlists name it), its name and its effect."""
    fresh()
    a = L.add(clip("one.mp4"))
    L.rename(a, "The one")
    Path(L.load()["clips"][a]["src"]).unlink()
    new = clip("moved here.mp4", b"video")
    fails(lambda: L.retry(a, path=clip("bunny.ply")), "isn't a video")
    fails(lambda: L.retry(a, path=SRC / "nowhere.mp4"), "no such file")
    assert L.load()["clips"][a]["state"] == "missing"
    seen = []

    def watched(sid, path, report, *_):                       # while it imports, and if that ends here: not playable
        seen.append(L.load()["clips"][a]["state"])
        raise L.ImportFailed("Can't read this file")
    L._import_clip = watched
    fails(lambda: L.retry(a, path=new), "Can't read")
    assert seen == ["importing"] and L.load()["clips"][a]["state"] == "error", (seen, L.load()["clips"][a])
    L._import_clip = fake_import
    assert L.retry(a, path=new) == a
    e = L.load()["clips"][a]
    assert e["name"] == "The one" and e["state"] == "ready" and L.in_media(Path(e["src"])) and new.exists(), e


def test_pictures_go_with_their_entry() -> None:
    """The effects' pictures of an entry (the manager's fx-ID-EFFECT-HASH.png) go with it.

    Only its own go. If they stayed, another file under the same id would show them.
    """
    fresh()
    a, b = L.add(clip("fox.mp4")), L.add(clip("fox-2.mp4"))
    L.LOOK_THUMBS.mkdir(parents=True)
    names = [f"fx-{s}-{fx}-0123456789ab.png" for s in (a, b) for fx in ("glyph", "my-look")]
    for n in names:
        (L.LOOK_THUMBS / n).write_bytes(b"x")
    L.remove(a)
    assert files_under(L.LOOK_THUMBS) == sorted(names[2:]), files_under(L.LOOK_THUMBS)
    L.retry(b)                                            # made again from its file: drawn again
    assert files_under(L.LOOK_THUMBS) == []


def test_sweep() -> None:
    """What a killed import or renderer leaves goes on the next opening; what runs is left alone."""
    fresh()
    L.add(clip("one.mp4"))
    tok = "0123456789abcdef"
    dead = 2 ** 22 + 1                                    # past the kernel's largest process number
    keep, gone = [], []
    for pid, to in ((dead, gone), (os.getpid(), keep)):
        for d, n in ((L.PROXY, f".one.{pid}.mp4"), (L.MESH, f".m.{pid}-{tok}.dgmesh"), (L.VIDEOS, f".digitalis-copy-{pid}-77-{tok}.part"),
                     (L.MODELS, f".digitalis-copy-{pid}-78-{tok}.part"),
                     (L.REELS, f".night.json.{pid}.tmp"), (L.THUMBS, f".one-poster.{pid}-{tok}.webp"),
                     (L.LOOK_THUMBS, f".fx-{pid}-4.json"), (L.LOOK_THUMBS, f".fx-{pid}-{tok}.json"), (L.CACHE, f".strips-{pid}-{tok}.json"),
                     (L.LOOK_THUMBS, f".fx-one-glyph-0123456789ab.{pid}-{tok}.png"),
                     (L.DATA, f".library.json.{pid}.tmp")):
            d.mkdir(parents=True, exist_ok=True)
            (d / n).write_bytes(b"x")
            to.append(d / n)
    # hidden files of the user's own, whatever number they carry
    keep += [clip(n, where=d) for d in (L.VIDEOS, L.MODELS, L.DATA, L.REELS)
             for n in (f".hidden.{dead}.mp4", f".download.{dead}.part", f".a.mp4.{dead}.part", f".notes.{dead}.tmp", f".x.{'9' * 30}.part",
                       f".digitalis-copy-{dead}-77-0a1b.part", f".digitalis-copy-{dead}-77-{tok}0.part", f".digitalis-copy-{dead}-77.part")]
    orphan, mine = (L.LOOK_THUMBS / f"fx-{s}-glyph-0123456789ab.png" for s in ("r9-test", "one"))
    builtin = L.LOOK_THUMBS / "fx-knot-ink-0123456789ab.png"
    for p in (orphan, mine, builtin):
        p.write_bytes(b"x")
    L.sweep()
    assert not [p for p in [*gone, orphan] if p.exists()], [p for p in [*gone, orphan] if p.exists()]
    assert all(p.exists() for p in [*keep, mine, builtin, L.PROXY / "one.mp4"])


def test_stuck_child() -> None:
    """A child process that goes silent with its output open is ended.

    So is one that writes but makes no progress. The clock must also be read between its lines.
    """
    wrap, L.wrap = L.wrap, lambda cmd, gpu=False, nice=19: cmd
    try:
        for script, total, quiet, words in (("sleep 8", 0.4, 0, "Stopped after"), ("exec >&-; sleep 8", 0.4, 0, "Stopped after"),
                                            ("while :; do echo out_time_us=5; sleep .05; done", 8, 0.4, "hadn't moved")):
            t0 = time.monotonic()
            fails(lambda s=script, t=total, q=quiet: L._ffmpeg_progress(["sh", "-c", s], 5, None, "proxy", False, t, q), words)
            assert time.monotonic() - t0 < 3, script
        rc, tail = L._ffmpeg_progress(["sh", "-c", "seq 100000 >&2; exit 3"], 5, None, "proxy", False, 8)
        assert rc == 3 and tail.endswith("100000\n") and len(tail) < 500, (rc, len(tail))
    finally:
        L.wrap = wrap


def test_no_sandbox() -> None:
    """If bwrap is refused, as by a kernel without user namespaces, the error says so.

    It doesn't blame the file.
    """
    wrap = L.wrap
    L.wrap = lambda cmd, gpu=False, nice=19: ["sh", "-c", "echo 'bwrap: No permissions to create a new namespace' >&2; exit 1"]
    try:
        fails(lambda: L.probe(clip("boxed.mp4")), "Couldn't start ffprobe, because its sandbox")
        fails(lambda: L.bake(None, L.CACHE / "boxed.dgmesh", builtin="knot"), "Couldn't start the model importer")
    finally:
        L.wrap = wrap


def test_removed_while_nothing_moves() -> None:
    """The entry is removed while its converter, its copy or the baker is silent.

    Each is ended within about a second, not only when it next reports.
    """
    wrap, probe, screen, popen = L.wrap, L.probe, L.screen_size, subprocess.Popen
    started = []

    def stuck(cmd, **k):
        started.append(popen(["sleep", "20"], **k))
        L.remove("one")
        return started[-1]
    try:
        L.wrap = lambda cmd, gpu=False, nice=19: cmd
        L.probe = lambda *_a: {"codec": "vp9", "w": 64, "h": 64, "fps": 30.0, "dur": 1.0}
        L.screen_size = lambda: (640, 400)
        for name, where in (("one.mp4", L.VIDEOS), ("one.mp4", None), ("one.obj", L.MODELS)):
            fresh()
            L._import_clip = IMPORT_CLIP
            f = clip(name, where=where)
            L.subprocess.Popen = stuck
            t0 = time.monotonic()
            try:
                fails(lambda f=f: L.add(f), "removed")
            finally:
                L.subprocess.Popen = popen
            assert time.monotonic() - t0 < 4 and started.pop().poll() is not None, (name, where)
    finally:
        L.wrap, L.probe, L.screen_size = wrap, probe, screen


def test_removed_while_its_pictures_are_made() -> None:
    """The same for the short steps, which could otherwise run on for up to 2 minutes each.

    Those are ffprobe, the poster, the strip, the look at its colours, and a model's strip.
    """
    popen, look, nth, ran = subprocess.Popen, getattr(L._Child, "LOOK", 1.0), 0, []
    info = {"w": 64, "h": 64, "fps": 30.0, "dur": 1.0}

    def stuck(cmd, **k):
        """Make the nth child silent for 20 s while its entry goes.

        The ones before it work normally.
        """
        at = len(ran)
        if at == nth:
            L.remove("one")
        cmd = ["sleep", "20"] if at == nth else ["sh", "-c", 'echo x > "$1"', "sh", cmd[-1]]
        ran.append(popen(cmd, **k))
        return ran[-1]
    thumbs = (lambda f, c: L.make_thumbs("one", f, info, c))
    try:
        L._Child.LOOK = 0.05
        for nth, table, step in ((0, "clips", lambda f, c: L.probe(f, c)), (0, "clips", thumbs), (1, "clips", thumbs), (2, "clips", thumbs),
                                 (0, "models", lambda f, c: L.mesh_strip("one", {"kind": "mesh", "model": "one"}, c))):
            fresh()
            ran.clear()
            f = clip("one.mp4", where=L.VIDEOS)
            with L.editing() as lib:
                lib[table]["one"] = {"name": "One", "src": str(f), **L._started("probe")}
            claim = L.Claim(table, "one", L._read_index()[table]["one"]["import"])
            L.subprocess.Popen = stuck
            t0 = time.monotonic()
            try:
                fails(lambda step=step, f=f, claim=claim: step(f, claim), "removed")
            finally:
                L.subprocess.Popen = popen
            assert time.monotonic() - t0 < 3 and ran[-1].poll() is not None and len(ran) == nth + 1, (nth, table)
    finally:
        L._Child.LOOK = look


def test_an_index_not_readable_for_a_moment() -> None:
    """It says nothing of an import that runs, which was ended as if its entry had been removed."""
    fresh()
    with L.editing() as lib:
        lib["clips"]["one"] = {"name": "One", "src": "/x.mp4", **L._started("probe")}
    whole = L.INDEX.read_text()
    claim = L.Claim("clips", "one", json.loads(whole)["clips"]["one"]["import"])
    for text, held in ((whole, True), (whole[:-9], True), ('{"clips": []}', True), ('{"clips": {}}', False)):
        L.INDEX.write_text(text)
        assert claim.held() is held, text
    if os.geteuid():
        L.INDEX.chmod(0)
        assert claim.held()


def test_playlist_edits_meet() -> None:
    """Two writers change one playlist, and both changes stay.

    They are the manager and `digitalis wall playlist add`.
    """
    fresh()
    L.save_reel("night", {"name": "Night", "items": []})

    def add(n: int) -> None:
        for _ in range(20):
            L.edit_reel("night", lambda r: r["items"].append({"kind": "scene", "scene": "rain", "dur": n + 1}))
    ctx = multiprocessing.get_context("fork")
    ps = [ctx.Process(target=add, args=(i,)) for i in range(3)]
    for p in ps:
        p.start()
    for p in ps:
        p.join()
    assert len(L.reels()["night"]["items"]) == 60, len(L.reels()["night"]["items"])
    # and with a second library (DIGITALIS_WALL_HOME), whose playlists are the same ones
    data, L.DATA = L.DATA, ROOT / "second"
    try:
        with L._locked(L.REELS), open(L.REELS / ".lock") as f:
            try:
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                raise AssertionError("not the playlists' own lock")
            except BlockingIOError:
                pass
        one = ctx.Process(target=lambda: L.edit_reel("night", lambda r: (time.sleep(0.2), r["items"].clear())))
        one.start()
        L.DATA = data
        time.sleep(0.1)
        L.edit_reel("night", lambda r: r["items"].append({"kind": "scene", "scene": "rain"}))
        one.join()
    finally:
        L.DATA = data
    assert len(L.reels()["night"]["items"]) == 1, len(L.reels()["night"]["items"])
    assert L.edit_reel("gone", lambda r: None) is None


if __name__ == "__main__":
    bad = []
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn) and (len(sys.argv) < 2 or name in sys.argv[1:]):
            try:
                fn()
            except Exception as e:
                import traceback
                bad.append(name)
                print(f"{name}: {type(e).__name__}: {str(e)[:300]}")
                if os.environ.get("TRACE"):
                    traceback.print_exc()
    print("library, when things go wrong: " + (f"{len(bad)} failed" if bad else "ok"))
    sys.exit(1 if bad else 0)
