# long, covers: widgets/wall/video.py
"""video.py without GL: a feed's frames come at clock T0 + k/F, also across the clip's end.

The tail from T0 comes first, then the clip looped. A killed decoder is replaced, and a second death
gives up with the reason. A VA-API failure falls back to the CPU, and a missing file is an error.

Then gst-va, if gstreamer1.0-plugins-extra is there. Its frames' clock times run on across the loop
seam, a killed helper is replaced, and a helper that can't start hands the clip to ffmpeg.

The clip is a counter of 4 s made with ffmpeg, with the frame number in 10 striped bits.
test_backends.py compares gst-va's pixels with ffmpeg's, because that needs GL. Skipped without
ffmpeg. Run as `python3 tests/wall/test_video.py`. Exit 0 is a pass.
"""
from __future__ import annotations

import atexit
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "widgets" / "wall"))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "widgets"))
import _clips  # noqa: E402

os.environ.setdefault("PYOPENGL_PLATFORM", "egl")
os.environ["XDG_RUNTIME_DIR"] = tempfile.mkdtemp(prefix="dg-video-")    # wall-media.json goes here
atexit.register(shutil.rmtree, os.environ["XDG_RUNTIME_DIR"], True)
os.environ["DIGITALIS_WALL_VIDEO"] = "ffmpeg"                             # gst-va: its own part, below

W, H, FPS, DUR = 160, 16, 60, 4.0
# VA-API is there without this codec, as a virtual machine's GPU has it. The clips of this test are the plainest
# H.264 there is, except in formats().
NO_CODEC = re.compile(r"No support for codec \w+ profile")


def no_decoder(video, s) -> bool:
    """Return whether a stream died because this GPU decodes no H.264, by what ffmpeg said."""
    return bool(video.VA_GONE.search(s.err_text or s.dead) or NO_CODEC.search(s.err_text))


def make_clip(path: Path) -> None:
    """Make the counter clip.

    It has sound, as most clips do, which starts a little before the picture.
    """
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-f", "lavfi", "-i",
                    f"color=c=black:s={W}x{H}:r={FPS}:d={DUR},format=gray,"
                    r"geq=lum='if(bitand(N\,pow(2\,floor(X/16))),235,16)'",
                    "-f", "lavfi", "-i", f"sine=d={DUR}", "-c:a", "aac", "-pix_fmt", "yuv420p", "-c:v", "libx264", "-crf", "10", "-g", "60", "-profile:v", "high",
                    str(path)], check=True)


def number(buf: bytes) -> int:
    row = buf[8 * W:9 * W]
    return sum(1 << b for b in range(10) if row[b * 16 + 8] > 128)


def frames(src, clock0: float, n: int, step: float) -> list[tuple[float, int]]:
    """Return (clock, the clip's frame number shown) for n draws that are `step` apart.

    With `sync`, each waits for its frame.
    """
    out = []
    src.clock = clock0
    src.request(1, (W, H), 30.0)
    for i in range(n):
        src.clock = clock0 + i * step
        st, slot, _k, _t = src.current()
        out.append((src.clock, number(st.ring[slot])))
    return out


def expect(clock: float) -> int:
    return round((clock % DUR) * FPS) % int(DUR * FPS)


def main() -> int:
    if not shutil.which("ffmpeg"):
        print("skipped: no ffmpeg")
        return 0
    import video
    tmp = Path(tempfile.mkdtemp(prefix="dg-video-"))
    atexit.register(shutil.rmtree, tmp, True)
    clip = tmp / "counter.mp4"
    make_clip(clip)

    laps(video, tmp)
    # Its frames are 4 kB. The pipe of 1 MB that one frame of a real clip fills would hold two laps
    # of it.
    video.PIPE_SIZE = 4096

    # 1. across the end of the clip: started 1 s before it (the tail), then looped twice
    seen = []
    for hwdec in (True, False):
        src = video.VideoSource(sync=True)
        src.hwdec = hwdec
        src.open({"kind": "feed", "path": str(clip)}, {})
        made, start = [], src._start
        src._start = lambda *a, made=made, start=start: made.append(start(*a)) or made[-1]
        got = frames(src, DUR - 1.0, 300, 1 / 30)
        bad = [(c, n, expect(c)) for c, n in got if min((n - expect(c)) % 240, (expect(c) - n) % 240) > 1]
        assert not bad, f"hw={hwdec}: frames off their clock: {bad[:5]}, {[s.dead for s in made]}"
        src.close()
        if hwdec and len(made) > 1 and all(no_decoder(video, s) for s in made[:-1]):
            print("skipped: the seam on the GPU: it decodes no H.264 (the CPU's frames were right)")
            continue
        assert len(made) == 1, [s.dead for s in made]
        seen.append([n for _c, n in got])
    assert seen[0] == seen[-1], f"the GPU's frames and the CPU's: {[(i, *x) for i, x in enumerate(zip(*seen)) if x[0] != x[1]][:5]}"
    print("ok loop seam (vaapi and cpu)")

    # 2. the decoder killed: the last frame stays, a new one is started; a second death gives up
    src = video.VideoSource(sync=False)
    src.open({"kind": "feed", "path": str(clip)}, {})
    src.prober.join(10)
    play(src, 5.0, stop=src.ready)
    assert src.ready() and src.current(), "no first frame"
    for death in (1, 2):
        for p in list(src.stream.procs):
            if p.poll() is None:
                os.kill(p.pid, signal.SIGKILL)
        end = time.monotonic() + 3
        while time.monotonic() < end and (src.stream is not None and not src.stream.dead):
            time.sleep(0.02)
        src.advance(0.05, True, {})                     # notices it
        if death == 1:
            assert not src.error and src.stream is None and src.cur is not None, (src.error, src.stream)
            src.request(1, (W, H), 30.0)                  # the next draw starts another
            end = time.monotonic() + 5
            while time.monotonic() < end and not src.stream.has_frame():
                time.sleep(0.02)
            assert src.stream.has_frame(), "not started again"
        else:
            assert src.error.startswith("The decoder keeps stopping"), src.error
    src.close()
    print("ok decoder death: restarted once, then the reason")

    crashing(video, clip)
    closing(video, clip)
    damaged(video, clip, tmp)
    formats(video, clip, tmp)
    still(video, clip)

    # 3. VA-API that can't start (a node that isn't one): the CPU instead, said once
    real = video.hw.render_node
    video.hw.render_node = lambda gpu=None: Path("/dev/null")
    try:
        src = video.VideoSource(sync=True)
        src.hwdec = True
        src.open({"kind": "feed", "path": str(clip)}, {})
        src.request(1, (W, H), 30.0)
        end = time.monotonic() + 5
        while time.monotonic() < end and not (src.stream and src.stream.dead):
            time.sleep(0.02)
        src.advance(0.01, True, {})
        assert not src.hwdec and src.backend == "ffmpeg-sw" and not src.error, (src.hwdec, src.error)
        got = frames(src, 0.5, 10, 1 / 30)
        assert all(n == expect(c) for c, n in got), got
        src.close()
    finally:
        video.hw.render_node = real
    print("ok VA failure falls back to ffmpeg-sw")

    # 4. a file that isn't there
    src = video.VideoSource(sync=True)
    src.open({"kind": "feed", "path": str(tmp / "gone.mp4")}, {})
    assert src.info_err and "isn't where it was" in src.status()["error"], src.status()
    src.close()
    print("ok missing file is an error")

    # 5. held: performance mode takes no frames and ends the decoder at once; released, it continues
    src = video.VideoSource(sync=True)
    src.open({"kind": "feed", "path": str(clip)}, {})
    frames(src, 1.0, 5, 1 / 30)
    src.hold(True)
    src.end_now()
    assert src.stream is None and src.cur is not None
    src.advance(1.0, True, {})
    assert abs(src.clock - (1.0 + 4 / 30)) < 1e-6, "the clock ran while held"
    src.hold(False)
    got = frames(src, src.clock, 5, 1 / 30)
    assert all(n == expect(c) for c, n in got), got
    src.close()
    print("ok hold / end / release")
    # 6. held for a while (locked, every screen off): the decoder ends by itself after HELD_END
    real = video.HELD_END
    video.HELD_END = 0.3
    try:
        src = video.VideoSource(sync=True)
        src.open({"kind": "feed", "path": str(clip)}, {})
        frames(src, 0.5, 3, 1 / 30)
        procs = list(src.stream.procs)
        src.hold(True)
        end = time.monotonic() + 5
        while time.monotonic() < end and (src.stream is not None or any(p.poll() is None for p in procs)):
            time.sleep(0.01)
        assert src.stream is None and all(p.poll() is not None for p in procs), "the decoder outlived the hold"
        assert src.cur is not None, "the last frame went with it"
        src.hold(False)
        got = frames(src, src.clock, 3, 1 / 30)
        assert all(n == expect(c) for c, n in got), got
        src.close()
    finally:
        video.HELD_END = real
    print("ok held long: the decoder ends, the last frame stays, released it plays on")
    # 7. a reel's next item opened ahead: its decoder runs before it is shown, and showing it takes
    # that very source (media.MediaState.prefetch / want)
    import argparse

    import media

    class App:
        args = argparse.Namespace(render=None, snapshot=None)
        audio_frame = {"music": 0.0}
        on_battery = False
    st = media.MediaState(App())
    st.hold(False)
    item = {"kind": "feed", "path": str(clip), "look": "grade"}
    end = time.monotonic() + 5
    while time.monotonic() < end and not (st.next and st.next[1].stream and st.next[1].stream.has_frame()):
        st.prefetch(item)
        time.sleep(0.05)
    ahead = st.next[1]
    assert ahead.stream is not None and ahead.stream.has_frame(), "the next item's decoder didn't start"
    st.want(item)
    assert st.source is ahead and st.next is None and st.ready(), "showing it opened another source"
    st.prefetch(None)
    st.close()
    print("ok a reel's next feed opened ahead and taken over when shown")
    gst_part(video, clip)
    shutil.rmtree(tmp, ignore_errors=True)
    return 0


def laps(video, tmp: Path) -> None:
    """The clip loops on VA-API as fast as it can be read, 10 streams of 20 laps, and none is lost.

    With -stream_loop, about one in four such streams lost its decoder to a crash in Intel's driver.
    """
    clip = tmp / "it's short.mp4"                            # and a name to be quoted in ffmpeg's list
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=320x180:r=60:d=1",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", str(clip)], check=True)
    bare = clip.rename(tmp / "bare.mp4")                     # and a cover picture, larger than the video
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", str(bare), "-f", "lavfi", "-i", "color=red:s=640x640", "-map", "0",
                    "-map", "1", "-c:v:0", "copy", "-c:v:1", "mjpeg", "-pix_fmt:v:1", "yuvj420p", "-frames:v:1", "1", "-disposition:v:1", "attached_pic", str(clip)], check=True)
    info = {"width": 320, "height": 180, "fps": 60.0, "duration": 1.0}
    for _ in range(10):
        s = video.Stream(clip, info, 0.0, (320, 180), 60.0, True)
        try:
            ok = s.wait_for(20.0, 20.0)
            if not ok and no_decoder(video, s):
                print("skipped: laps on the GPU: it decodes no H.264")
                return
            assert ok and not s.dead, (s.dead, s.made)
        finally:
            s.close()
    print("ok 200 laps on the GPU at full speed")


def closing(video, clip: Path) -> None:
    """A stream is closed while its first decoder is starting.

    That one is ended and reaped too, and the second never starts.
    """
    real, made = subprocess.Popen, []
    started, closing = threading.Event(), threading.Event()

    class Slow(real):                                       # there, but its maker doesn't have it yet
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            made.append(self)
            started.set()
            assert closing.wait(5)
    info = {"width": W, "height": H, "fps": 60.0, "duration": DUR}
    subprocess.Popen = Slow
    try:
        s = video.Stream(clip, info, 1.0, (W, H), 30.0, False)
        assert started.wait(5)
        c = threading.Thread(target=s.close)
        c.start()
        while not s.stopping:
            time.sleep(0.001)
        closing.set()
        c.join(5)
        s.thread.join(5)
    finally:
        subprocess.Popen = real
    assert len(made) == 1 and made[0].returncode is not None and made[0].stdout.closed, made
    print("ok closed while starting: nothing left behind")


def play(src, secs: float, size=(W, H), stop=lambda: False) -> None:
    """The source drawn as a screen draws it (no GL), 60 times a second."""
    last = time.monotonic()
    end = last + secs
    while time.monotonic() < end and not stop():
        now = time.monotonic()
        src.advance(now - last, True, {})
        last = now
        src.request(1, size, 30.0)
        src.current()
        time.sleep(1 / 60)


def crashing(video, clip: Path) -> None:
    """The GPU's driver crashing ffmpeg twice: the CPU plays the clip on, no error and no rain."""
    src = video.VideoSource(sync=True)
    src.hwdec = True
    src.open({"kind": "feed", "path": str(clip)}, {})
    frames(src, 0.5, 3, 1 / 30)
    if not src.hwdec:
        print("skipped: driver crashes: no H.264 on this GPU")
        return
    for at in (1.0, 1.5):
        for p in src.stream.procs:
            p.send_signal(signal.SIGSEGV)
            p.wait(5)
        got = frames(src, at, 5, 1 / 30)
        assert not src.error and all(abs(n - expect(c)) <= 1 for c, n in got), (src.error, got)
    assert src.backend == "ffmpeg-sw", src.backend
    src.close()
    # the same of decoders that were to take over (a seek) and crash before they do
    src = video.VideoSource()
    src.open({"kind": "feed", "path": str(clip)}, {})
    src.prober.join(10)
    play(src, 5.0, stop=src.ready)
    for _ in range(2):
        p = src.pending = src._start(src.clock, (W, H), 30.0)
        end = time.monotonic() + 5
        while time.monotonic() < end and not p.has_frame():
            time.sleep(0.01)
        for q in p.procs:
            q.send_signal(signal.SIGSEGV)
        while time.monotonic() < end and not p.dead:
            p.poll()
            time.sleep(0.01)
        assert p.dead and p.has_frame(), p.dead
        src.current()
    assert src.backend == "ffmpeg-sw" and not src.error and not src.fails, (src.backend, src.error, src.fails)
    src.close()
    print("ok a driver that crashes: started again, then on the CPU")


def damaged(video, clip: Path, tmp: Path) -> None:
    """A damaged clip doesn't stop the decoder.

    What ffmpeg writes about it must be read, because a full stderr pipe would. A clip that stops
    decoding altogether, and is asked for at another size, isn't tried again on every frame. One
    that gives no frame at all has failed.
    """
    info = {"width": W, "height": H, "fps": 60.0, "duration": DUR}
    n = W * H * 3 // 2

    class Loud(video.Stream):
        def _cmd(self, _start):
            return [sys.executable, "-c", f"import os, time\nfor _ in range(300): os.write(2, b'!' * 1000)\n"
                    f"os.write(1, bytes({n}))\ntime.sleep(9)"]
    s = Loud(clip, info, 0.0, (W, H), 30.0, False)
    end = time.monotonic() + 5
    while time.monotonic() < end and not s.has_frame():
        s.poll()
        time.sleep(0.01)
    assert s.has_frame() and max(map(len, s.said.values())) == 4096, (s.made, s.said)
    s.close()
    # the same in a render, which waits for each frame; and there a decoder that dies is replaced at
    # once
    real_stream = video.Stream

    class Dies(video.Stream):
        def _cmd(self, _start):
            return [sys.executable, "-c", "import os; os.write(2, b'Device creation failed: -5.'); os._exit(1)"]
    made = []
    for first in (Loud, Dies):
        video.Stream = lambda *a, first=first: made.append((real_stream if made and made[-1] is Dies else first)) or made[-1](*a)
        src = video.VideoSource(sync=True)
        src.hwdec = True
        src.open({"kind": "feed", "path": str(clip)}, {})
        src.request(1, (W, H), 30.0)
        t0 = time.monotonic()
        cur = src.current()
        assert cur is not None and time.monotonic() - t0 < 5.0, (first, src.stream and src.stream.dead, src.error)
        src.close()
    video.Stream = real_stream
    assert made == [Loud, Dies, real_stream] and video.VideoSource().hwdec is False, made
    video.BACKENDS_FILE.unlink()

    # what a dead decoder said is known whoever sees first that it is dead (here never its reader)
    go = threading.Event()

    class Unread(Dies):
        def _pump(self, _p):
            go.wait(5)
            return False
    s = Unread(clip, info, 0.0, (W, H), 30.0, True)
    end = time.monotonic() + 5
    while time.monotonic() < end and not s.dead:
        s.poll()
        time.sleep(0.005)
    assert video.VA_GONE.search(s.err_text) and "Device creation" in s.dead, (s.dead, s.err_text)
    go.set()
    s.close()

    f = tmp / "x.mp4"
    shutil.copy(clip, f)
    src = video.VideoSource()
    src.open({"kind": "feed", "path": str(f)}, {})
    src.prober.join(10)
    play(src, 5.0, stop=src.ready)
    (tmp / "y").write_bytes(b"not a video" * 1000)
    os.replace(tmp / "y", f)
    starts, real = [], src._start
    src._start = lambda *a: starts.append(1) or real(*a)
    seq = src.seq
    play(src, 2.0, size=(W * 2, H * 2))
    assert 1 <= len(starts) <= 4 and src.seq > seq + 20 and not src.error, (len(starts), src.seq - seq, src.error)
    src.close()

    real_max, video.START_MAX = video.START_MAX, 0.3

    class Silent(video.Stream):
        def _cmd(self, _start):
            return ["sleep", "9"]
    try:
        s = Silent(clip, info, 0.0, (W, H), 30.0, False)
        end = time.monotonic() + 5
        while time.monotonic() < end and not s.dead:
            s.poll()
            time.sleep(0.01)
        assert "no frame" in s.dead, s.dead
        s.close()
    finally:
        video.START_MAX = real_max
    print(f"ok damaged clips: ffmpeg's words read, {len(starts)} tries at another size, a silent decoder has failed")


def formats(video, clip: Path, tmp: Path) -> None:
    """A clip whose pixels the GPU can't decode (4:4:4) plays on the CPU.

    The next clip is the GPU's again.
    """
    f = tmp / "h444.mp4"
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", str(clip), "-c:v", "libx264", "-pix_fmt", "yuv444p",
                    str(f)], check=True)
    if not video.VideoSource().hwdec or video.hw.render_node() is None:
        print("skipped: 4:4:4: no VA-API here")
        return
    src = video.VideoSource()
    src.open({"kind": "feed", "path": str(f)}, {})
    play(src, 8.0, stop=src.ready)
    assert src.ready() and src.backend == "ffmpeg-sw" and not src.error, (src.backend, src.error)
    src.close()
    assert video.VideoSource().hwdec, "one clip's format took VA-API from them all"
    print("ok a 4:4:4 clip on the CPU, the others on the GPU still")


def still(video, clip: Path) -> None:
    """A wall that starts in performance mode is held before it has a frame.

    One frame is decoded for the still, and the decoder ends with it.
    """
    src = video.VideoSource()
    src.hold(True)
    src.open({"kind": "feed", "path": str(clip)}, {})
    src.end_now()
    end = time.monotonic() + 8
    while time.monotonic() < end and src.cur is None:
        src.advance(0.0, False, {})
        src.request(1, (W, H), 30.0, first=True)
        src.current()
        time.sleep(1 / 60)
    assert src.cur is not None and src.clock == 0.0, src.status()
    procs = list(src.stream.procs)
    src.have_still(1)
    end = time.monotonic() + 3
    while time.monotonic() < end and any(p.poll() is None for p in procs):
        time.sleep(0.02)
    assert src.stream is None and all(p.poll() is not None for p in procs), "the decoder outlived the still"
    src.request(1, (W, H), 30.0)
    assert src.stream is None, "a held feed started a decoder again"
    src.close()
    print("ok held from the start: one frame, no decoder after it")


def gst_part(video, clip: Path) -> None:
    os.environ.pop("DIGITALIS_WALL_VIDEO")
    video._GST = None
    if video.gst_va() is None:
        print("skipped: gst-va:", _clips.why_no_gst(video))
        return
    # 1. across the seam: every frame shown is the newest due, and the clock times never go back
    src = video.VideoSource(sync=True, zero_copy=True)
    src.open({"kind": "feed", "path": str(clip)}, {})
    assert src.backend == "gst-va", src.backend
    src.clock = DUR - 1.0
    src.request(1, (W, H), 30.0)
    seen = []
    for i in range(150):
        src.clock = DUR - 1.0 + i / 30
        st, _slot, _k, t = src.current()
        assert t <= src.clock + 1e-3 and (i == 0 or t > src.clock - 2.0 / FPS), (src.clock, t)
        seen.append(t)
        for j in list(st.frames):                       # no GL here: what a screen would give back
            if j == st.shown:
                continue
            st.done(j) if st.users.get(j) else None
    assert all(b >= a for a, b in zip(seen, seen[1:])), "clock times went back"
    assert seen[-1] > DUR + 2.5, seen[-1]
    print(f"ok gst-va loop seam ({len(seen)} draws, {seen[0]:.3f} -> {seen[-1]:.3f} s)")
    # 2. the helper killed: replaced; frames go on from the clock
    os.kill(st.proc.pid, signal.SIGKILL)
    end = time.monotonic() + 3
    while time.monotonic() < end and not st.dead:
        time.sleep(0.02)
    src.advance(0.01, True, {})
    assert not src.error and src.stream is None, (src.error, src.stream)
    src.request(1, (W, H), 30.0)
    st2, _slot, _k, t = src.current()
    assert st2 is not st and src.backend == "gst-va", src.backend
    # killed before its first frame, as when memory runs out: the clip isn't left without zero copy
    src.fails = []
    for want in ("gst-va", "ffmpeg"):                                # at the second time in 30 s it is
        src._drop()
        src.stream = src._start(src.clock, (W, H), 30.0)
        src.stream.dead = "decoder exited (137)"
        with src.stream.cond:
            src.stream.made = 0
        src._check()
        assert src.backend.startswith(want) and not src.error, (want, src.backend, src.error)
    src.close()
    print("ok gst-va helper death: restarted")
    # 3. a helper that can't start (the wrong decoder for the clip): ffmpeg plays it, said once
    video._GST["decoders"] = {k: "vah265dec" for k in video._GST["decoders"]}
    src = video.VideoSource(sync=True, zero_copy=True)
    src.open({"kind": "feed", "path": str(clip)}, {})
    src.request(1, (W, H), 30.0)
    end = time.monotonic() + 10
    while time.monotonic() < end and not (src.stream and src.stream.dead):
        time.sleep(0.02)
    src.advance(0.01, True, {})
    assert src.backend.startswith("ffmpeg") and src.gst is None and not src.error, (src.backend, src.error)
    got = frames(src, 1.0, 5, 1 / 30)
    assert all(n == expect(c) for c, n in got), got
    src.close()
    video._GST = None
    print("ok gst-va that can't start falls back to ffmpeg")


if __name__ == "__main__":
    sys.exit(main())
