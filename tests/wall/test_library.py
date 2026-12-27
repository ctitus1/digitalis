# long, covers: widgets/wall/library.py
"""library.py: names, the index under a lock, resolve() for every kind, reels, and imports.

The imports use synthetic clips. An H.264 MP4 plays as it is. A VP9 WebM and an animated GIF get a
proxy: an H.264 or HEVC MP4 at a constant rate, within a frame of the source's length. A file cut
short and random bytes are errors with a reason. A moved file is "missing".

ffmpeg's test sources make the clips in a temporary folder. Skipped without ffmpeg. Run as `python3
tests/wall/test_library.py` or with pytest.
"""
from __future__ import annotations

import json
import random
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _sandbox import sandbox, wall_dir  # noqa: E402

ROOT = sandbox()
wall_dir()
import library as L  # noqa: E402

L.screen_size = lambda: (640, 400)          # a small "screen": test clips above it get a proxy


def test_ids() -> None:
    assert L.slug("badapple_1080p60_h264") == ("badapple-1080p60", ["h264"])
    assert L.slug("My Holiday (2024)")[0] == "my-holiday-2024"
    assert L.unique_id("a", {"a"}, ["hevc"]) == "a-hevc"
    assert L.unique_id("a", {"a", "a-hevc"}, ["hevc"]) == "a-2"
    long = "x" * 48                                     # an index and a playlist take no longer id
    assert L.unique_id(long, {long}, ["h264", "aac", "hevc"]) == "x" * 46 + "-2"
    assert L.humanise("bbb-meadow-1080p60-hevc") == "Bbb Meadow 1080p60 HEVC"
    assert L.clean_name("  bad\tapple\x00 ") == "bad apple" and len(L.clean_name("x" * 100)) == 48
    assert L.clean_name("x" * 48) == "x" * 48 and L.clean_name("x" * 49).endswith("…")      # cut, and seen to be
    for name in ("Trip 👨‍👩‍👧", "می‌خواهم"):                  # joined by a character that has no width
        assert L.clean_name(name) == name
    assert L.clean_name("\u200d ") == "" and L.clean_name("e\u0301te\u0301") == "été"        # as macOS writes a file's name
    for kept, typed in (("Été", "e\u0301te\u0301"), ("E\u0301te\u0301", "été")):
        assert L.find({"clips": {"x": {"name": kept}}}, typed) == ("clips", "x")
    assert L.clean_dur("2m") == 120.0 and L.clean_dur(30) == 30.0 and L.clean_dur("clip") == "clip"
    assert L.clean_dur("3x") == "3x" and L.clean_dur("10x") == "10x" and L.clean_dur("0x") is L.clean_dur("00x") is None
    assert L.clean_dur("0") is None and L.clean_dur("soon") is None


def test_a_camera_setting_that_is_off() -> None:
    """`camera.anim=off` comes from the command line as no, 2 as 2.0."""
    assert L.clean_rig({"anim": False, "speed": 2}) == {"anim": "off", "speed": 2.0}
    assert L.clean_rig({"anim": 2.0}) == {"anim": "2"} and L.clean_rig({"anim": True, "between": False}) == {}


def test_what_a_tool_said() -> None:
    """The line shown of ffprobe's: without the file's path, whatever is in its name."""
    p = Path("/home/x/My clip: part 2.mp4")
    assert L._last(f"{p}: Invalid data found when processing input\n", p) == "Invalid data found when processing input"
    assert L._last("/a/b.mp4: moov atom not found") == "moov atom not found"
    e = L.ImportFailed("Can't read this file.", "ffprobe: no")
    assert str(e) == "Can't read this file." and e.detail == "ffprobe: no" and L.ImportFailed("x").detail == ""


def test_an_index_that_cannot_be_read() -> None:
    """Said, with what can still be read: never a library with nothing in it."""
    had = L.INDEX.read_bytes() if L.INDEX.exists() else None
    L.INDEX.unlink(missing_ok=True)
    assert "trouble" not in L.load()                       # none yet: nothing is wrong
    L.INDEX.parent.mkdir(parents=True, exist_ok=True)
    L.INDEX.write_text("{ not json")
    assert "library.json is damaged" in L.load()["trouble"]
    good = {"name": "Good", "state": "ready", "src": __file__, "used": 2, "probe": {"dur": 4.0, "codec": "h264"}}
    L.INDEX.write_text(json.dumps({"clips": {"good": good}}))
    assert "trouble" not in L.load() and L.load()["clips"]["good"] == good
    bad = {"name": 5, "src": 5, "used": "x", "state": [], "probe": {"dur": None, "fps": "a", "codec": []}}
    L.INDEX.write_text(json.dumps({"clips": {"good": good, "a-b": bad}}))
    lib = L.load()                                          # one wrong entry doesn't stop the others
    assert "library.json is damaged" in lib["trouble"] and lib["clips"] == {"good": good, "a-b": {"name": "A B", "probe": {}}}
    L.INDEX.unlink()
    if had is not None:
        L.INDEX.write_bytes(had)


def test_resolve_and_reels() -> None:
    lib = {"clips": {"c": {"name": "C", "state": "ready", "look": "glyph"},
                     "gone": {"name": "Gone", "state": "missing", "src": "/nowhere.mp4"}},
           "models": {"knot": {"name": "Knot", "state": "ready", "builtin": True}}, "reels": {"r": {"items": []}}}
    item, why = L.resolve({"kind": "scene", "scene": "spectrum"}, lib)
    assert item == {"kind": "scene", "scene": "rain"} and not why
    item, why = L.resolve({"kind": "feed", "clip": "c", "fit": "sideways", "overlay": 1, "params": {"x": "no"}}, lib)
    # An old overlay switch is the layer `boxes`. resolve says so and clears the switch.
    assert item["fit"] == "fill" and item["layers"] == ["boxes"] and item["overlay"] is False and not why, (item, why)
    item, why = L.resolve({"kind": "feed", "clip": "c", "look": "glyph", "layers": "scanlines+rain+nope+scanlines",
                           "params": {"scanlines": {"react": 9, "zzz": 1}}}, lib)
    assert item["layers"] == ["scanlines"] and not why, item             # rain doesn't go over glyph; nope isn't one
    assert item["params"]["scanlines"]["react"] == 1.0 and "zzz" not in item["params"]["scanlines"], item["params"]
    # a scene keeps the layers that go over it (rain doesn't go over the rain), and stays two keys
    # without any
    sc, why = L.resolve({"kind": "scene", "scene": "rain", "layers": ["rings", "rain", "boxes"], "params": {"rings": {"react": 2}}}, lib)
    assert sc["layers"] == ["rings"] and sc["params"]["rings"]["react"] == 1.0 and not why, sc
    assert L.resolve({"kind": "scene", "scene": "lidar", "layers": []}, lib)[0] == {"kind": "scene", "scene": "lidar"}
    L.set_look("models", "knot", "ink", ["scanlines"])                   # an entry comes back as it was last shown
    assert L.load()["models"]["knot"]["layers"] == ["scanlines"] and L.load()["models"]["knot"]["look"] == "ink"
    L.set_look("models", "knot", "holo")                                 # layers None: what it had stays
    assert L.load()["models"]["knot"]["layers"] == ["scanlines"] and L.load()["models"]["knot"]["look"] == "holo"
    assert item["look"] in ("glyph",) or L.looks("feed"), item          # the clip's own last look
    _i, why = L.resolve({"kind": "feed", "clip": "gone"}, lib)
    assert "isn't where it was" in why, why
    _i, why = L.resolve({"kind": "feed", "clip": "nope"}, lib)
    assert "no video called" in why.lower(), why
    for odd in ("rain", {"kind": "scene", "scene": "nope"}, {"kind": "nope"}):       # what isn't one: the first scene
        item, why = L.resolve(odd, lib)
        assert item == {"kind": "scene", "scene": "rain"} and why, (item, why)
    item, why = L.resolve({"kind": "mesh", "model": "knot", "rig": "spin", "floor": "lava", "dur": "rig"}, lib)
    assert item["rig"] == "orbit" and item["floor"] == "grid" and item["dur"] == "rig" and not why, item
    _i, why = L.resolve({"kind": "reel", "name": "r"}, lib)
    assert not why
    L.save_reel("night", {"name": "Night shift", "order": "zigzag", "items": [{"kind": "scene", "scene": "rain"}, "junk"]})
    r = L.reels()["night"]
    assert r.pop("token") and r == {"name": "Night shift", "order": "loop", "transition": "cut", "on_kick": True,
                 "items": [{"kind": "scene", "scene": "rain"}]}, r
    odd = {"kind": None, "scene": "spectrum", "looks": 5, "layers": "rings+hud", "every": "x", "transition": [], "dur": "clip"}
    assert L.clean_reel({"items": [odd]})["items"] == [{"scene": "rain", "layers": ["rings", "hud"], "dur": "clip"}]
    assert L.remove_reel("night") and "night" not in L.reels()


def ffmpeg(*args: str, out: Path) -> Path:
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", *args, str(out)], check=True, timeout=60)
    return out


def test_imports() -> None:
    if not shutil.which("ffmpeg"):
        print("  skipped: imports: no ffmpeg")
        return
    src = ROOT / "src"
    src.mkdir()
    h264 = ffmpeg("-f", "lavfi", "-i", "testsrc2=size=320x200:rate=24:duration=2", "-c:v", "libx264", "-pix_fmt",
                  "yuv420p", "-g", "24", out=src / "clip_24fps_h264.mp4")
    vp9 = ffmpeg("-f", "lavfi", "-i", "mandelbrot=size=320x200:rate=30", "-t", "2", "-c:v", "libvpx-vp9", "-b:v", "300k",
                 "-deadline", "realtime", out=src / "fractal_vp9.webm")
    big = ffmpeg("-f", "lavfi", "-i", "testsrc2=size=1280x720:rate=30:duration=1", "-c:v", "libx264", "-pix_fmt",
                 "yuv420p", out=src / "big_720p.mp4")
    gif = ffmpeg("-f", "lavfi", "-i", "testsrc2=size=160x100:rate=10:duration=1", out=src / "loop.gif")
    cut = src / "cut_short.mp4"                     # its index at the end: ffprobe's "moov atom not found"
    data = big.read_bytes()
    cut.write_bytes(data[: len(data) // 3])
    fast = ffmpeg("-i", str(big), "-c", "copy", "-movflags", "+faststart", out=src / "fast.mp4")
    cut2 = src / "cut_fast.mp4"                     # its index first: whole header, a third of the frames
    cut2.write_bytes(fast.read_bytes()[: fast.stat().st_size // 3])
    junk = src / "random.mp4"
    junk.write_bytes(random.Random(1).randbytes(50_000))      # the same each time: ffprobe takes some noise for a video

    a = L.add(h264)
    e = L.load()["clips"][a]
    assert a == "clip-24fps" and e["state"] == "ready" and not e["proxy"], e       # as it is: no proxy
    assert Path(e["strip"]).exists() and Path(e["poster"]).stat().st_size > 0
    assert e["copy"] and Path(e["src"]).parent == L.VIDEOS                       # copied into the library
    assert L.add(h264) == a                                                        # not imported twice
    for f, why in ((vp9, "VP9"), (big, "larger than the screen"), (gif, "GIF")):
        sid = L.add(f)
        e = L.load()["clips"][sid]
        assert e["state"] == "ready" and e["proxy"] and why in e["proxy_why"], (f.name, e)
        pp = L.probe(Path(e["proxy"]))
        assert pp["codec"] in ("h264", "hevc") and "mp4" in pp["container"] and not pp["vfr"], pp
        assert pp["w"] <= 640 or pp["h"] <= 400, pp                              # cover-fit, never larger
        assert abs(pp["dur"] - e["probe"]["dur"]) <= 1.01 / e["probe"]["fps"] + 0.02, (pp["dur"], e["probe"]["dur"])
    for f, words in ((cut, "no video in this file"), (cut2, "cut short"), (junk, "no video in this file")):
        try:
            L.add(f)
            raise AssertionError(f"{f.name} was imported")
        except L.ImportFailed as err:
            assert words in str(err), str(err)
    errs = {k: e for k, e in L.load()["clips"].items() if e["state"] == "error"}
    assert len(errs) == 3 and all(e["error"] for e in errs.values()), errs
    # a file that moved away is "missing" until it is back
    e = L.load()["clips"][a]
    moved = Path(e["src"]).with_suffix(".moved")
    Path(e["src"]).rename(moved)
    assert L.load()["clips"][a]["state"] == "missing"
    moved.rename(e["src"])
    assert L.load()["clips"][a]["state"] == "ready"
    # rename, remove: the copy, its proxy and pictures go
    assert L.rename(a, "Test card")[2] == "Test card" and L.load()["clips"][a]["name"] == "Test card"
    L.remove(a)
    assert a not in L.load()["clips"] and not Path(e["src"]).exists() and not Path(e["strip"]).exists()
    json.loads(L.INDEX.read_text())                                                # still whole
    assert L.new_files() == [], L.new_files()             # every copy in the drop folder is known


def test_colours_and_shape() -> None:
    """HDR comes out in the SDR colours that it was made from, and a DVD's pixels are square.

    A converted clip states its range and matrix. A clip that was always converted right keeps the
    very same filters.
    """
    have = subprocess.run(["ffmpeg", "-hide_banner", "-filters"], capture_output=True, text=True).stdout if shutil.which("ffmpeg") else ""
    if " zscale " not in have:
        print("  skipped: colours: no ffmpeg with zscale")
        return
    src = ROOT / "colours"
    src.mkdir()
    red = ["-f", "lavfi", "-i", "color=c=0xE02020:s=320x200:r=10:d=0.5"]
    hdr = ("format=gbrp,setparams=color_primaries=bt709:color_trc=bt709:colorspace=gbr:range=pc,zscale=t=linear:npl=203,"
           "format=gbrpf32le,zscale=p=2020:t={}:m=2020_ncl:r=tv:npl=203,format=yuv420p10le")
    say = ["-color_primaries", "bt2020", "-colorspace", "bt2020nc"]
    x264 = ["-c:v", "libx264", "-preset", "ultrafast"]
    made = {"sdr": ffmpeg(*red, "-vf", "scale=out_color_matrix=bt709,format=yuv420p", "-colorspace", "bt709", *x264, out=src / "sdr.mkv")}
    for t, name in (("arib-std-b67", "hlg"), ("smpte2084", "pq")):
        made[name] = ffmpeg(*red, "-vf", hdr.format(t), *say, "-color_trc", t, *x264, out=src / f"{name}.mp4")
    made["untagged"] = ffmpeg(*red, "-vf", hdr.format("arib-std-b67") + ",setparams=color_primaries=unknown:colorspace=unknown",
                              "-color_trc", "arib-std-b67", *x264, out=src / "untagged.mp4")
    made["full"] = ffmpeg(*red, "-vf", "scale=out_range=pc:out_color_matrix=bt709,format=yuv420p10le", "-color_range", "pc",
                          "-colorspace", "bt709", *x264, out=src / "full.mp4")
    made["gif"] = ffmpeg(*red, out=src / "red.gif")
    made["dvd"] = ffmpeg(*red, "-vf", "scale=180:144,setsar=64/45,format=yuv420p", *x264, out=src / "dvd.mp4")
    got = {}
    for name, f in made.items():
        sid = L.add(f)
        e = L.load()["clips"][sid]
        assert e["state"] == "ready" and e["proxy"], (name, e)
        pp = L.probe(Path(e["proxy"]))
        assert {k: pp[k] for k in ("range", "space", "pix")} == {k: e["proxy_probe"][k] for k in ("range", "space", "pix")}, (name, e)
        rgb = subprocess.run(["ffmpeg", "-v", "error", "-i", e["proxy"], "-frames:v", "1", "-vf", "crop=2:2,format=rgb24", "-f", "rawvideo", "-"],
                             capture_output=True, check=True).stdout[:3]
        got[name] = e, pp, tuple(rgb)
    for name in ("hlg", "pq", "untagged"):
        e, pp, (r, g, b) = got[name]
        assert e["proxy_why"] == "HDR" and (pp["transfer"], pp["space"], pp["primaries"], pp["range"]) == ("bt709", "bt709", "bt709", "tv"), (name, pp)
        assert r > 190 and g < 45 and b < 45, f"{name}: {(r, g, b)}, made from (224, 32, 32)"      # as it was: 161 76 50
    assert got["full"][1]["range"] == "pc" and got["gif"][1]["space"] == "smpte170m", got
    e, pp, _ = got["dvd"]
    assert e["proxy_why"] == "non-square pixels" and (e["probe"]["w"], e["probe"]["h"], pp["w"], pp["h"], pp["stretched"]) == \
        (256, 144, 256, 144, False), (e, pp)
    # a clip that needs none of it
    ran, real = [], L._ffmpeg_progress
    L._ffmpeg_progress = lambda cmd, *_a, **_k: ran.append(cmd) or (1, "no")
    try:
        L.make_proxy(made["sdr"], src / "x.mp4", got["sdr"][0]["probe"], (640, 400))
        raise AssertionError("converted by nothing")
    except L.ImportFailed:
        pass
    finally:
        L._ffmpeg_progress = real
    assert [c[c.index("-vf") + 1] for c in ran][-1] == "fps=10,scale=320:200:flags=bicubic,format=yuv420p" and "-colorspace" not in ran[-1], ran
    assert all(c[c.index("-vf") + 1] == "fps=10,scale=320:200:flags=bicubic,format=nv12,hwupload" for c in ran[:-1]), ran


def test_nobodys_home():
    """~nobody-here/x.mp4: a file that isn't there, like any other."""
    try:
        L._given("~nobody-here/x.mp4")
    except L.ImportFailed as err:
        assert "no such file" in str(err), str(err)
    else:
        raise AssertionError("taken")


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
    shutil.rmtree(ROOT, ignore_errors=True)
    print("library: ok")
