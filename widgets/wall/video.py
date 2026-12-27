"""Feeds: video clips for the wallpaper's looks, decoded in a child process on the screens' GPU.

VideoSource, one for the process, has the clip's clock and its decoder. VideoGL, one for each
screen, uploads or imports the frames. The first backend that works plays a clip:
  gst-va        a helper with GStreamer hands over dma-bufs, without a copy (GstStream)
  ffmpeg-vaapi  ffmpeg decodes and scales on the GPU and sends frames through a pipe (Stream)
  ffmpeg-sw     the same on the CPU

The children must never open another GPU, such as the NVIDIA card, or outlive the wallpaper: see
sandboxed(). `video.py --gst-build` and `--gst-helper` are the helper's own entry points.

All times are in seconds. VideoSource.clock runs only while a screen shows the clip at 10 fps or
more, so a clip behind a game waits. A stream started at clock T0 has frame k for T0 + k / fps with
ffmpeg. gst-va uses the frame's own time and lap. Each draw shows the newest frame that is due.

docs/decisions/0012-video-helper-process.md says why, and what the backends cost.
"""
from __future__ import annotations

import array
import ctypes
import fcntl
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

GST_PLUGINS = ("coreelements", "isomp4", "app", "va")
# Frames the helper has out at once: the one shown, one being read and those to come.
GST_HELD = 5
GST_CAPS = "video/x-raw(memory:DMABuf),format=DMA_DRM,drm-format=NV12:0x0100000000000009"


# ═══════════════════════════════════════════════════════════════════════════ the gst-va helper
# The helper runs as `python3 -I video.py --gst-build` or `--gst-helper ARGS` in the sandbox. It
# uses GStreamer only, so it stands before all other imports.
def _gst_main(argv: list[str]) -> int:
    import select
    import gi
    gi.require_version("Gst", "1.0")
    gi.require_version("GstVideo", "1.0")
    gi.require_version("GstAllocators", "1.0")
    gi.require_version("GstApp", "1.0")
    from gi.repository import Gst, GstAllocators, GstApp, GstVideo  # noqa: F401  (GstApp gives appsink its methods)
    Gst.init(None)
    if argv[0] == "--gst-build":
        # GST_REGISTRY_1_0 points at a new file, and the scan of the plugins has written it.
        reg = Gst.Registry.get()
        out = {"plugins": sorted(p.get_name() for p in reg.get_plugin_list()), "decoders": {}}
        for f in reg.get_feature_list(Gst.ElementFactory):
            if f.get_plugin_name() == "va" and f.get_name().endswith("dec"):
                e = f.create(None)
                if e is not None and e.find_property("device-path"):
                    out["decoders"][f.get_name()] = e.get_property("device-path")
        print(json.dumps(out), flush=True)
        return 0
    a = json.loads(argv[1])
    sock = socket.socket(fileno=a["fd"])
    try:
        return _gst_play(Gst, GstAllocators, GstVideo, select, a, sock)
    except Exception as e:  # noqa: BLE001  (sent to the wallpaper, which uses ffmpeg)
        try:
            sock.sendmsg([json.dumps({"e": f"{type(e).__name__}: {e}"[:160]}).encode()])
        except OSError:
            pass
        return 6


def _gst_play(Gst, GstAllocators, GstVideo, select, a: dict, sock) -> int:
    pl = Gst.parse_launch(f'filesrc name=src ! qtdemux ! {a["decoder"]} name=dec ! appsink name=out '
                          f'sync=false max-buffers=2 drop=false emit-signals=true caps="{GST_CAPS}"')
    pl.get_by_name("src").set_property("location", a["path"])
    dec, sink = pl.get_by_name("dec"), pl.get_by_name("out")

    def say(msg: dict, fds: list[int] = ()) -> bool:
        try:
            anc = [(socket.SOL_SOCKET, socket.SCM_RIGHTS, array.array("i", fds).tobytes())] if fds else []
            sock.sendmsg([json.dumps(msg).encode()], anc)
            return True
        except OSError:
            return False                                # the wallpaper is gone, so end

    # Refuse any device but the one the wallpaper named, before anything is decoded.
    dev = dec.get_property("device-path") if dec.find_property("device-path") else ""
    if dev != a["node"]:
        say({"e": f"the decoder is on {dev or 'no device'}, not {a['node']}"})
        return 2

    try:
        return _gst_loop(Gst, GstAllocators, GstVideo, select, a, sock, pl, dec, sink, say)
    finally:
        pl.set_state(Gst.State.NULL)                    # GStreamer crashes at exit if it stays PAUSED


def _gst_loop(Gst, GstAllocators, GstVideo, select, a, sock, pl, dec, sink, say) -> int:
    # The caps ask for DMA_DRM, which the decoder gives only to a sink that takes GstVideoMeta.
    def propose(_sink, query) -> bool:
        query.add_allocation_meta(GstVideo.VideoMeta.get_info().api, None)
        return True
    sink.connect("propose-allocation", propose)
    bus = pl.get_bus()
    pl.set_state(Gst.State.PAUSED)
    m = bus.timed_pop_filtered(10 * Gst.SECOND, Gst.MessageType.ASYNC_DONE | Gst.MessageType.ERROR)
    if m is None or m.type == Gst.MessageType.ERROR:
        say({"e": m.parse_error()[0].message if m else "the decoder didn't start"})
        return 3
    # Count from the clip's first frame. Without an edit list an MP4 starts at its B-frame delay
    # (0.033 s) here, but at 0 in ffmpeg. Both backends must show the same frame at the same clock.
    pre = sink.try_pull_preroll(0)
    origin = pre.get_buffer().pts / Gst.SECOND if pre is not None and pre.get_buffer().pts != Gst.CLOCK_TIME_NONE \
        else 0.0
    del pre
    seg = Gst.SeekFlags.SEGMENT
    pl.seek(1.0, Gst.Format.TIME, Gst.SeekFlags.FLUSH | Gst.SeekFlags.ACCURATE | seg, Gst.SeekType.SET,
            # A little early, because the seek may drop a frame or two.
            int(max(0.0, origin + a["start"] - 0.05) * Gst.SECOND), Gst.SeekType.NONE, -1)
    pl.set_state(Gst.State.PLAYING)
    held: dict[int, object] = {}
    n = loop = 0
    last = -1.0
    step, grid = 1.0 / float(a.get("fps") or 0) if a.get("fps") else 0.0, -1.0
    dur = float(a.get("dur") or 0.0)
    while True:
        while (m := bus.pop_filtered(Gst.MessageType.ERROR | Gst.MessageType.EOS | Gst.MessageType.SEGMENT_DONE)):
            if m.type == Gst.MessageType.SEGMENT_DONE:
                # Queue the next lap behind this one, so that there is no gap. The seek needs a
                # thread of its own: at SEGMENT_DONE the demuxer still pushes frames into the full
                # appsink. A seek waits for its lock, and on this thread, which empties the appsink,
                # forever.
                threading.Thread(target=pl.seek, args=(1.0, Gst.Format.TIME, seg, Gst.SeekType.SET, 0,
                                                      Gst.SeekType.NONE, -1), daemon=True).start()
            else:
                say({"e": m.parse_error()[0].message if m.type == Gst.MessageType.ERROR else "the clip ended"})
                return 4
        # With GST_HELD frames out, wait for the wallpaper to give one back. The socket wakes this
        # at once, and the pipeline is blocked anyway.
        r, _, _ = select.select([sock], [], [], 0 if len(held) < GST_HELD else 0.5)
        if r:
            try:
                data = sock.recv(65536)
            except OSError:
                data = b""
            if not data:
                break
            msg = json.loads(data)
            for i in msg.get("r", ()):
                held.pop(i, None)                       # the surface goes back to the decoder
            if msg.get("fps"):
                step = 1.0 / float(msg["fps"])
        if len(held) >= GST_HELD:
            continue
        smp = sink.try_pull_sample(20 * Gst.MSECOND)
        if smp is None:
            continue
        buf = smp.get_buffer()
        pts = buf.pts / Gst.SECOND - origin if buf.pts != Gst.CLOCK_TIME_NONE else last + 1 / 60
        if dur and pts < last - dur / 2:
            loop += 1                                   # a new lap
            grid = -1.0
        last = pts
        # Send only the frames at the rate the wallpaper asked for. The others must be decoded, but
        # neither side handles them.
        if step and grid >= 0 and pts < grid + step - 0.25 / 60:
            continue
        grid = pts if grid < 0 or pts > grid + 2 * step else grid + step
        meta = GstVideo.buffer_get_video_meta(buf)
        planes, fds = [], []
        for p in range(2):
            ok, idx, _length, skip = buf.find_memory(meta.offset[p], 1)
            mem = buf.peek_memory(idx) if ok else None
            if mem is None or not GstAllocators.is_dmabuf_memory(mem):
                say({"e": "the decoder's frames aren't dma-bufs"})
                return 5
            fd = GstAllocators.dmabuf_memory_get_fd(mem)
            if fd not in fds:
                fds.append(fd)
            planes.append([fds.index(fd), mem.offset + skip, meta.stride[p]])
        caps = smp.get_caps().get_structure(0)
        mod = int(str(caps.get_string("drm-format") or "NV12:0x0").split(":")[1], 16)
        if not say({"i": n, "p": pts, "l": loop, "w": meta.width, "h": meta.height, "m": mod, "pl": planes}, fds):
            break
        held[n] = smp
        n += 1
    pl.set_state(Gst.State.NULL)
    return 0


if __name__ == "__main__" and len(sys.argv) > 1 and sys.argv[1].startswith("--gst-"):
    sys.exit(_gst_main(sys.argv[1:]))

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # for common
from common import env as _env  # noqa: E402
from common import hw  # noqa: E402

from OpenGL import GL  # noqa: E402

import lookmeta  # noqa: E402
import media  # noqa: E402

RUN = _env.runtime_dir()
BACKENDS_FILE = RUN / "wall-media.json"
WALL_PID = RUN / "wall.pid"
RING = 4                        # frames read ahead, for the time a child takes to start
PIPE_SIZE = 1 << 20             # bytes; ffmpeg blocks when the pipe is full
HELD_END = 60.0                 # seconds a held clip keeps its decoder
# A decoder that crashed (SIGILL, ABRT, BUS, FPE or SEGV, and 128 + n from inside bwrap). It didn't
# give up on the clip and wasn't killed.
CRASHED = re.compile(r"exited \((?:-(?:4|6|7|8|11)|13[2456]|139)\)")
# Killed from outside, as the kernel does when memory runs out. bwrap says 137 for its command.
KILLED = re.compile(r"exited \((-9|137)\)")
FAILS = (2, 30.0)               # this many failures in so many seconds end the feed
START_MAX = 15.0                # seconds to a first frame; the helper gives up at 10
F_SETPIPE_SZ = 1031


def log(msg: str) -> None:
    print(f"wall: {msg}", file=sys.stderr, flush=True)


# ═══════════════════════════════════════════════════════════════════════════ the iGPU only
def igpu_env(base: dict | None = None) -> dict:
    """Return the environment for a child: `base` or the current one, with the iGPU's pins set."""
    return hw.igpu_env(base)


def sandboxed(cmd: list[str], node: Path | None, nice: int = 10) -> list[str]:
    """Return cmd to run niced, with only `node` in /dev/dri, and to be killed if this process dies.

    Only bwrap hides the other GPUs. Without it the command runs unprotected.
    The kill goes from setpriv's pdeathsig to bwrap, and from --die-with-parent to bwrap's init. The
    PID namespace then takes the command with it. A pdeathsig on the command itself would be lost,
    because entering the user namespace clears it.
    """
    inner = ["nice", "-n", str(nice), *cmd] if shutil.which("nice") else list(cmd)
    if node is not None and shutil.which("bwrap"):
        inner = ["bwrap", "--die-with-parent", "--unshare-pid", "--dev-bind", "/", "/", "--tmpfs", "/dev/dri",
                 "--dev-bind", str(node), str(node), *inner]
    if shutil.which("setpriv"):
        inner = ["setpriv", "--pdeathsig", "KILL", *inner]
    return inner


def known_backends() -> dict:
    try:
        return json.loads(BACKENDS_FILE.read_text())
    except (OSError, ValueError):
        return {}


def remember(key: str, value) -> None:
    data = known_backends()
    if data.get(key) == value:
        return
    data[key] = value
    try:
        RUN.mkdir(parents=True, exist_ok=True)
        tmp = BACKENDS_FILE.with_name(f".{BACKENDS_FILE.name}.{os.getpid()}")
        tmp.write_text(json.dumps(data))
        os.replace(tmp, BACKENDS_FILE)
    except OSError:
        pass


# ═══════════════════════════════════════════════════════════════════════════ probing
def matrix_of(space: str | None, h: int) -> str:
    """Return a clip's colour matrix (MATRICES) by its tag, or by its height if it has none."""
    if not space or space == "unknown":
        return "709" if h >= 720 else "601"
    return "601" if space in ("bt470bg", "smpte170m", "bt601") else "709"


def probe(path: Path, timeout: float = 15.0) -> dict:
    """Return the clip's size, rate, duration, codec, matrix and range. Blocks until it is read."""
    cmd = ["ffprobe", "-v", "error", "-protocol_whitelist", "file", "-select_streams", "v:0",
           "-show_entries", "stream=width,height,avg_frame_rate,r_frame_rate,codec_name,color_space,color_range,"
           "pix_fmt,duration:format=duration", "-of", "json", "file:" + str(path)]
    r = subprocess.run(sandboxed(cmd, None, 10), capture_output=True, text=True, timeout=timeout,
                       env=igpu_env(), stdin=subprocess.DEVNULL)
    if r.returncode != 0:
        raise RuntimeError(" ".join((r.stderr or "ffprobe failed").split())[:200])
    j = json.loads(r.stdout or "{}")
    st = (j.get("streams") or [{}])[0]
    if not st.get("width"):
        raise RuntimeError("no video stream")

    def rate(s: str) -> float:
        try:
            a, _, b = (s or "0/1").partition("/")
            return float(a) / float(b or 1)
        except (ValueError, ZeroDivisionError):
            return 0.0
    fps = rate(st.get("avg_frame_rate")) or rate(st.get("r_frame_rate")) or 30.0
    dur = float(st.get("duration") or (j.get("format") or {}).get("duration") or 0.0)
    w, h = int(st["width"]), int(st["height"])
    return {"width": w, "height": h, "fps": min(fps, 240.0), "duration": dur, "codec": st.get("codec_name", ""),
            "matrix": matrix_of(st.get("color_space"), h),
            "full": st.get("color_range") == "pc" or st.get("pix_fmt", "").startswith("yuvj")}


# ═══════════════════════════════════════════════════════════════════════════ a stream of frames
def heard(p: subprocess.Popen, kept: bytes = b"") -> bytes:
    """Return `kept` and what the child has said on stderr since, 4 KB at most, without waiting.

    Call it with every frame. A damaged clip can say 14 KB a lap, and a full pipe stops the decoder.
    """
    try:
        while chunk := os.read(p.stderr.fileno(), 65536):
            kept = (kept + chunk)[-4096:]
    except (OSError, ValueError):               # nothing more yet, or closed
        pass
    return kept


FREE, FILLING, READY, SHOWN = range(4)
LAPS = 20000                    # plays of a clip in one child, for _laps()


class Stream:
    """Frames of one size and rate from one clip, starting at clock t0, decoded by ffmpeg.

    A reader thread fills a ring of RING frames and never touches GL or GTK. self.cond guards all
    that the threads share. When the ring is full, the reader waits, the pipe fills and ffmpeg
    blocks, so a paused feed costs nothing.
    """

    def __init__(self, path: Path, info: dict, t0: float, size: tuple[int, int], fps: float, hwdec: bool):
        self.path, self.info, self.t0, self.size, self.fps, self.hwdec = path, info, t0, size, fps, hwdec
        w, h = size
        self.nbytes = w * h * 3 // 2
        self.ring = [bytearray(self.nbytes) for _ in range(RING)]
        self.state = [FREE] * RING
        self.num = [-1] * RING              # the frame number in each slot
        self.cond = threading.Condition()
        self.made = 0                       # frames read so far
        self.shown = -1                     # the slot on the screen, or -1; the reader skips it
        self.procs: list[subprocess.Popen] = []
        self.said: dict[int, bytes] = {}    # the end of each child's stderr, by PID
        self.stopping = False
        self.dead = ""                      # why it ended, "" if it didn't fail
        self.err_text = ""                  # the child's last words
        self.ended = False
        self.started = time.monotonic()
        self.thread = threading.Thread(target=self._run, name="wall-video", daemon=True)
        self.thread.start()

    # the children -------------------------------------------------------------------
    def _laps(self) -> bytes:
        """Return a list for ffmpeg's concat demuxer that repeats the clip for a day."""
        dur = self.info.get("duration") or 0.0
        name = str(self.path).replace("'", "'\\''")
        lap = f"file 'file:{name}'\n" + (f"duration {dur:.6f}\n" if dur > 0 else "")
        return os.fsencode("ffconcat version 1.0\n" + lap * (min(LAPS, int(86400 / dur) + 2) if dur > 0 else LAPS))

    def _cmd(self, start: float | None) -> list[str]:
        w, h = self.size
        node = hw.render_node()
        cmd = ["ffmpeg", "-nostdin", "-hide_banner", "-v", "error", "-protocol_whitelist", "file,pipe"]
        if self.hwdec and node is not None:
            cmd += ["-init_hw_device", f"vaapi=ig:{node}", "-hwaccel", "vaapi", "-hwaccel_device", "ig",
                    "-hwaccel_output_format", "vaapi"]
            vf = f"fps={self.fps:g},scale_vaapi=w={w}:h={h}:format=nv12,hwdownload,format=nv12"
        else:
            cmd += ["-threads", "4"]
            vf = f"fps={self.fps:g},scale={w}:{h}:flags=area,format=nv12"
        if start is not None:
            # A millisecond early: the time is rounded to four places, and rounded up it would skip
            # the frame that is due.
            cmd += ["-ss", f"{max(0.0, start - 0.001):.4f}", "-i", "file:" + str(self.path)]
        elif self.hwdec and node is not None:
            # WORKAROUND(intel-media-driver 26.1, docs/decisions/0012-video-helper-process.md):
            # -stream_loop ends the decoder at each lap while frames are still being copied, and the
            # driver crashes. The list keeps one decoder. It counts from the start of the sound,
            # about 20 ms before the picture, so setpts moves the first frame to 0. The map names
            # the first video stream: another one can be a cover picture.
            cmd += ["-f", "concat", "-safe", "0", "-i", "pipe:0", "-map", "0:v:0"]
            vf = "setpts=PTS-STARTPTS," + vf
        else:
            cmd += ["-stream_loop", "-1", "-i", "file:" + str(self.path)]
        cmd += ["-an", "-sn", "-dn", "-vf", vf, "-f", "rawvideo", "-pix_fmt", "nv12",
                "pipe:1"]
        return sandboxed(cmd, node if self.hwdec else None)

    def _spawn(self, start: float | None) -> subprocess.Popen | None:
        """Return a child that close() will end, or None if the stream is closing.

        If close() comes while the child starts, it can't see it, so the child is ended here.
        """
        if self.stopping:
            return None
        cmd = self._cmd(start)
        with tempfile.TemporaryFile() if "concat" in cmd else open(os.devnull, "rb") as given:
            if "concat" in cmd:
                given.write(self._laps())
                given.seek(0)
            p = subprocess.Popen(cmd, stdin=given, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=igpu_env(), bufsize=0)
        try:
            fcntl.fcntl(p.stdout.fileno(), F_SETPIPE_SZ, PIPE_SIZE)
        except OSError:
            pass
        os.set_blocking(p.stderr.fileno(), False)
        with self.cond:
            if not self.stopping:
                self.procs.append(p)
                return p
        p.kill()
        self._reap(p)
        return None

    def _run(self) -> None:
        dur = self.info.get("duration") or 0.0
        pos = self.t0 % dur if dur > 0 else 0.0
        try:
            # -ss with a loop would go back to the start time at each lap. So one child plays from
            # pos to the end, and the looping one is started now, to leave no gap.
            tail = self._spawn(pos) if pos > 0.5 / self.fps and dur - pos > 0.5 / self.fps else None
            loop = self._spawn(None)
            if loop is None:
                return
            for p in ([tail] if tail else []) + [loop]:
                if not self._pump(p):
                    return
                if p is loop:
                    break
                self._reap(p)
            self._finish(loop, "the clip stopped looping")
        except Exception as e:  # noqa: BLE001
            with self.cond:
                self.dead = self.dead or f"{type(e).__name__}: {e}"
                self.cond.notify_all()

    def _pump(self, p: subprocess.Popen) -> bool:
        """Read a child's frames into the ring until it ends. False on a failure or close()."""
        raw = p.stdout
        while True:
            with self.cond:
                while not self.stopping and FREE not in self.state:
                    self.cond.wait()
                if self.stopping:
                    return False
                i = self.state.index(FREE)
                self.state[i] = FILLING
            mv = memoryview(self.ring[i])
            got = 0
            while got < self.nbytes:
                n = raw.readinto(mv[got:])
                if not n:
                    break
                got += n
            with self.cond:
                if got < self.nbytes:               # the child ended
                    self.state[i] = FREE
                    self.cond.notify_all()
                    break
                self.state[i] = READY
                self.num[i] = self.made
                self.made += 1
                self.cond.notify_all()
        code = p.wait()
        if code != 0 and not self.stopping:
            self._finish(p, f"decoder exited ({code})")
            return False
        return not self.stopping

    def _finish(self, p: subprocess.Popen, why: str) -> None:
        with self.cond:
            err = heard(p, self.said.get(p.pid, b"")).decode(errors="replace")
            last = [ln.strip() for ln in err.splitlines() if ln.strip()]
            self.err_text = err[-2000:]
            if not self.stopping and not self.dead:
                self.dead = f"{why}: {last[-1][:160]}" if last else why
            self.ended = True
            self.cond.notify_all()

    def _reap(self, p: subprocess.Popen) -> None:
        try:
            p.wait(timeout=1)
        except subprocess.TimeoutExpired:
            p.kill()
        with self.cond:                             # poll() reads stderr under this lock
            for f in (p.stdout, p.stderr):
                try:
                    f.close()
                except OSError:
                    pass

    # the GL side's view -----------------------------------------------------------
    def time_of(self, k: int) -> float:
        return self.t0 + k / self.fps

    def take(self, clock: float) -> tuple[int, int] | None:
        """Return (slot, frame number) of the newest frame due at `clock`, or None if none is new.

        It is then the one shown. The one before it and older ones are freed.
        """
        with self.cond:
            best = -1
            for i in range(RING):
                if self.state[i] == READY and self.time_of(self.num[i]) <= clock + 1e-6:
                    if best < 0 or self.num[i] > self.num[best]:
                        best = i
            if best < 0:
                return None
            for i in range(RING):
                if i != best and (self.state[i] == SHOWN or
                                  (self.state[i] == READY and self.num[i] < self.num[best])):
                    self.state[i] = FREE
            self.state[best] = SHOWN
            self.shown = best
            self.cond.notify_all()
            return best, self.num[best]

    def wait_for(self, clock: float, timeout: float) -> bool:
        """Block until a frame due at `clock` is in, at most `timeout` seconds. For renders only."""
        end = time.monotonic() + timeout
        with self.cond:
            while True:
                # Due already: in the ring or shown.
                if self.made > 0 and self.time_of(self.made - 1) > clock - 1.0 / self.fps + 1e-9:
                    return True
                self.poll()                         # reads stderr, or a full pipe stops the child
                if self.dead or self.ended:
                    return False
                # Free frames older than the one wanted, so that the reader goes on.
                for i in range(RING):
                    if self.state[i] == READY and self.time_of(self.num[i]) <= clock - 1.0 / self.fps:
                        self.state[i] = FREE
                self.cond.notify_all()
                left = end - time.monotonic()
                if left <= 0:
                    return False
                self.cond.wait(min(left, 0.1))

    def poll(self) -> None:
        """Notice a child that died or gives no frame, and read what the children say.

        The reader itself notices nothing while it waits for room in the ring.
        """
        with self.cond:
            if self.dead or self.stopping or self.ended:
                return
            if not self.made and time.monotonic() - self.started > START_MAX:
                self.dead = f"no frame in {START_MAX:.0f} s"
                self.cond.notify_all()
                return
            for p in self.procs:
                rc = p.poll()                       # first, so that all it said is there if it has ended
                self.said[p.pid] = heard(p, self.said.get(p.pid, b""))
                if rc is not None and rc != 0:
                    # Its words tell _next_backend() whether VA-API itself is missing.
                    self._finish(p, f"decoder exited ({rc})")
                    return

    def ahead(self) -> float:
        """Return the clock time of the next frame to be read."""
        return self.time_of(self.made)

    def full(self) -> bool:
        with self.cond:
            return FREE not in self.state

    def has_frame(self) -> bool:
        with self.cond:
            return self.made > 0

    def close(self) -> None:
        with self.cond:
            self.stopping = True
            procs = list(self.procs)
            self.cond.notify_all()
        for p in procs:
            if p.poll() is None:
                try:
                    p.send_signal(signal.SIGKILL)       # raw output, so nothing to flush
                except OSError:
                    pass
        for p in procs:
            self._reap(p)
        if threading.current_thread() is not self.thread:
            self.thread.join(timeout=1.0)


# ═══════════════════════════════════════════════════════════════════════════ gst-va, the wall's side
GST_CACHE = media.CACHE / "gst"
GST_REGISTRY = GST_CACHE / "registry.bin"
GST_LIBDIRS = ("/usr/lib/x86_64-linux-gnu/gstreamer-1.0", "/usr/lib/aarch64-linux-gnu/gstreamer-1.0",
               "/usr/lib64/gstreamer-1.0", "/usr/lib/gstreamer-1.0")
DECODERS = {"h264": "h264", "hevc": "h265", "h265": "h265"}
_GST: dict | None = None
_GST_LOCK = threading.Lock()


def gst_libdir() -> Path | None:
    """Return the system's GStreamer plugin folder, or None if it has no VA plugin."""
    for d in GST_LIBDIRS:
        if (Path(d) / "libgstva.so").exists():
            return Path(d)
    return None


def gst_env() -> dict:
    """Return the helper's environment: four plugins, whose registry is never rescanned."""
    env = igpu_env()
    env.pop("GST_PLUGIN_PATH", None)
    env.update(GST_PLUGIN_SYSTEM_PATH_1_0=str(GST_CACHE / "plugins"), GST_PLUGIN_PATH_1_0="",
               GST_REGISTRY_1_0=str(GST_REGISTRY), GST_REGISTRY_UPDATE="no", GST_REGISTRY_FORK="no",
               GST_DEBUG="0")
    return env


def gst_va() -> dict | None:
    """Return {"decoders": {codec: element}, "node": path} for zero copy, or None without it.

    That needs the VA plugin, a render node, and bwrap, without which GStreamer would open every
    GPU. The first call, or a newer plugin, builds a registry in the helper. This can block for up
    to 30 s, so never call it on the GL thread. The answer is kept for the life of the process.
    """
    global _GST
    with _GST_LOCK:
        if _GST is not None:
            return _GST or None
        _GST = {}
        if os.environ.get("DIGITALIS_WALL_VIDEO") in ("ffmpeg", "ffmpeg-sw"):
            return None
        lib, node = gst_libdir(), hw.render_node()
        if lib is None or node is None or not shutil.which("bwrap"):
            return None
        plugins = [lib / f"libgst{n}.so" for n in GST_PLUGINS]
        if not all(p.exists() for p in plugins):
            return None
        stamp = max(p.stat().st_mtime for p in plugins)
        known = GST_CACHE / "registry.json"
        try:
            got = json.loads(known.read_text())
            if got.get("node") != str(node) or GST_REGISTRY.stat().st_mtime < stamp:
                got = None
        except (OSError, ValueError):
            got = None
        if got is None:
            got = _gst_build(lib, node)
            if got is None:
                return None
        decs = {codec: el for codec, short in DECODERS.items()
                for el, dev in got.get("decoders", {}).items()
                if dev == str(node) and el in (f"va{short}dec", f"va{node.name}{short}dec")}
        if not decs:
            log(f"gst-va: no VA decoder on {node}: playing with ffmpeg")
            return None
        _GST = {"decoders": decs, "node": str(node)}
        return _GST


def _gst_build(lib: Path, node: Path) -> dict | None:
    """Link the plugins into a folder of their own and let the sandboxed helper scan only those.

    Return its answer, or None if that fails.
    """
    try:
        plug = GST_CACHE / "plugins"
        plug.mkdir(parents=True, exist_ok=True)
        for f in plug.iterdir():
            f.unlink()
        for n in GST_PLUGINS:
            (plug / f"libgst{n}.so").symlink_to(lib / f"libgst{n}.so")
        tmp = GST_REGISTRY.with_name(f".registry.{os.getpid()}.bin")
        env = {**gst_env(), "GST_REGISTRY_1_0": str(tmp)}
        env.pop("GST_REGISTRY_UPDATE")                  # this run scans the folder
        r = subprocess.run(sandboxed([sys.executable, "-I", str(Path(__file__).resolve()), "--gst-build"], node),
                           capture_output=True, text=True, timeout=30, env=env, stdin=subprocess.DEVNULL)
        if r.returncode != 0:
            raise RuntimeError(" ".join(r.stderr.split())[-200:] or f"status {r.returncode}")
        got = json.loads(r.stdout.strip().splitlines()[-1])
        os.replace(tmp, GST_REGISTRY)
        got["node"] = str(node)
        (GST_CACHE / "registry.json").write_text(json.dumps(got))
        log(f"gst-va: registry built: {', '.join(sorted(got.get('decoders', {}))) or 'no VA decoders'}")
        return got
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as e:
        log(f"gst-va: can't build the registry ({e}): playing with ffmpeg")
        return None


class GstStream:
    """Frames of one clip from the gst-va helper, starting at clock t0. Used like a Stream.

    Each frame comes as dma-buf fds with its planes, its time and its lap. A frame goes back to the
    helper when a newer one is due and every screen that imported it has called done(). The helper
    has at most GST_HELD frames out, so a paused feed blocks the decoder and costs nothing.
    self.cond guards frames, users and shown.
    """

    zero_copy = True

    def __init__(self, path: Path, info: dict, t0: float, gst: dict):
        self.path, self.info, self.t0 = path, info, t0
        self.size = (int(info["width"]), int(info["height"]))
        self.fps = float(info.get("fps") or 60.0)
        self.dur = float(info.get("duration") or 0.0)
        self.pos = (t0 % self.dur) if self.dur > 0 else 0.0
        self.cond = threading.Condition()
        self.frames: dict[int, dict] = {}   # not given back yet: id -> {t, fds, planes, ...}
        self.users: dict[int, int] = {}     # id -> screens that use the frame
        self.want_fps = 0.0
        self.shown: int | None = None
        self.made = 0
        self.newest = -1e9
        self.dead = ""
        self.ended = False
        self.stopping = False
        self.started = time.monotonic()
        mine, theirs = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        self.sock = mine
        args = {"fd": theirs.fileno(), "path": str(path), "start": self.pos, "dur": self.dur,
                "decoder": gst["decoders"][DECODERS.get(info.get("codec", "h264"), "h264")], "node": gst["node"]}
        node = Path(gst["node"])
        self.proc = subprocess.Popen(
            sandboxed([sys.executable, "-I", str(Path(__file__).resolve()), "--gst-helper", json.dumps(args)], node),
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, env=gst_env(),
            pass_fds=(theirs.fileno(),))
        theirs.close()
        os.set_blocking(self.proc.stderr.fileno(), False)
        self.said = b""                     # the end of its stderr
        self.procs = [self.proc]
        self.thread = threading.Thread(target=self._run, name="wall-video", daemon=True)
        self.thread.start()

    def _run(self) -> None:
        fdsize = array.array("i").itemsize
        while True:
            try:
                data, anc, _flags, _addr = self.sock.recvmsg(4096, socket.CMSG_SPACE(4 * fdsize))
            except OSError:
                data, anc = b"", []
            fds = []
            for level, kind, raw in anc:
                if level == socket.SOL_SOCKET and kind == socket.SCM_RIGHTS:
                    fds += list(array.array("i", raw[:len(raw) - len(raw) % fdsize]))
            if not data:
                for fd in fds:
                    os.close(fd)
                break
            msg = json.loads(data)
            if "e" in msg:
                for fd in fds:
                    os.close(fd)
                with self.cond:
                    self.dead = self.dead or str(msg["e"])[:160]
                    self.cond.notify_all()
                continue
            t = self.t0 - self.pos + msg["l"] * self.dur + msg["p"]
            with self.cond:
                if self.stopping:
                    for fd in fds:
                        os.close(fd)
                    break
                self.frames[msg["i"]] = {"id": msg["i"], "t": t, "fds": fds, "w": msg["w"], "h": msg["h"],
                                         "mod": msg["m"], "planes": msg["pl"]}
                self.made += 1
                self.newest = max(self.newest, t)
                self.cond.notify_all()
        code = self.proc.wait()
        with self.cond:
            err = heard(self.proc, self.said).decode(errors="replace").strip().splitlines()[-1:]
            err = err[0][:160] if err else ""
            if not self.stopping and not self.dead:
                self.dead = f"decoder exited ({code}){': ' + err if err else ''}"
            self.ended = True
            self.cond.notify_all()

    def set_fps(self, fps: float) -> None:
        """Set the rate the screens draw at. The helper then sends only the frames for it."""
        if fps != self.want_fps:
            self.want_fps = fps
            try:
                self.sock.send(json.dumps({"r": [], "fps": min(fps, self.fps)}).encode())
            except OSError:
                pass

    def _give_back(self, ids: list[int]) -> None:
        """Close these frames' fds and give their surfaces back to the decoder. Needs self.cond."""
        if not ids:
            return
        for i in ids:
            f = self.frames.pop(i, None)
            self.users.pop(i, None)
            for fd in (f or {}).get("fds", ()):
                try:
                    os.close(fd)
                except OSError:
                    pass
        try:
            self.sock.send(json.dumps({"r": ids}).encode())
        except OSError:
            pass

    def take(self, clock: float) -> tuple[int, int] | None:
        """Return (id, id) of the newest frame due at `clock`, or None if none is new.

        It is then the one shown. Older ones go back, at once or when the screens are done.
        """
        with self.cond:
            due = [i for i, f in self.frames.items() if f["t"] <= clock + 1e-3]   # times are rounded to ns
            if not due and self.shown is None and self.frames:
                # Nothing is shown yet: take the first frame, even a little early.
                first = min(self.frames, key=lambda i: self.frames[i]["t"])
                if self.frames[first]["t"] - clock < 0.1:
                    due = [first]
            if not due:
                return None
            best = max(due, key=lambda i: self.frames[i]["t"])
            if best == self.shown:
                return None
            old = [i for i in due if i != best and self.users.get(i, 0) == 0 and i != self.shown]
            prev, self.shown = self.shown, best
            if prev is not None and self.users.get(prev, 0) == 0:
                old.append(prev)
            self._give_back(old)
            return best, best

    def use(self, i: int) -> dict | None:
        """Return frame i for a screen to import, or None. Its fds stay open until done()."""
        with self.cond:
            f = self.frames.get(i)
            if f is not None:
                self.users[i] = self.users.get(i, 0) + 1
            return f

    def done(self, i: int) -> None:
        """Release a screen's hold on frame i, once its fence has signalled."""
        with self.cond:
            n = self.users.get(i, 0) - 1
            if n > 0:
                self.users[i] = n
                return
            self.users.pop(i, None)
            if i != self.shown or self.stopping:
                self._give_back([i])

    def time_of(self, i: int) -> float:
        f = self.frames.get(i)
        return f["t"] if f else self.newest

    def wait_for(self, clock: float, timeout: float) -> bool:
        end = time.monotonic() + timeout
        with self.cond:
            while True:
                if self.newest > clock - 1.0 / self.fps + 1e-9:
                    return True
                self.poll()
                if self.dead or self.ended:
                    return False
                stale = [i for i, f in self.frames.items()
                         if f["t"] <= clock - 1.0 / self.fps and i != self.shown and not self.users.get(i)]
                self._give_back(stale)
                left = end - time.monotonic()
                if left <= 0:
                    return False
                self.cond.wait(min(left, 0.1))

    def poll(self) -> None:
        with self.cond:
            if self.dead or self.stopping:
                return
            rc = self.proc.poll()
            self.said = heard(self.proc, self.said)
            if rc not in (None, 0):
                last = self.said.decode(errors="replace").strip().splitlines()[-1:]
                self.dead = f"decoder exited ({rc})" + (f": {last[0][:160]}" if last else "")
            elif not self.made and time.monotonic() - self.started > START_MAX:
                self.dead = f"no frame in {START_MAX:.0f} s"

    def ahead(self) -> float:
        return self.newest if self.made else self.t0

    def full(self) -> bool:
        with self.cond:
            return len(self.frames) >= GST_HELD

    def has_frame(self) -> bool:
        with self.cond:
            return self.made > 0

    def close(self) -> None:
        with self.cond:
            self.stopping = True
            # Keep the fds of frames that a screen is importing. This runs on another thread, and a
            # number closed here could be another file's by the time the screen uses it.
            self._give_back([i for i in self.frames if not self.users.get(i)])
            self.cond.notify_all()
        try:
            self.sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        if self.proc.poll() is None:
            try:
                self.proc.send_signal(signal.SIGKILL)
            except OSError:
                pass
        try:
            self.proc.wait(timeout=1)
        except subprocess.TimeoutExpired:
            pass
        if threading.current_thread() is not self.thread:
            self.thread.join(timeout=1.0)
        self.sock.close()


# ═══════════════════════════════════════════════════════════════════════════ the source
# What ffmpeg says when VA-API itself is missing, not just this clip's format.
VA_GONE = re.compile(r"device creation failed|init_hw_device|no va display|failed to initiali[sz]e va", re.I)


def not_there(path: Path) -> str:
    """Return the reason for a missing file, in the same words as library.not_there()."""
    return f"The file isn't where it was: {str(path).replace(str(Path.home()), '~', 1)}"


class VideoSource:
    """A feed, one for the process and without GL: the clip, its clock and its decoder.

    Each screen's VideoGL calls request() for the size it wants and current() for the frame due.
    self.lock guards what the prober and timer threads share with the GTK thread.
    """

    kind = "feed"

    def __init__(self, sync: bool = False, zero_copy: bool | None = None):
        self.sync = sync                    # renders wait for each frame
        # Not for renders: the seek of gst-va drops a frame or two at random, so the same time would
        # not always give the same picture. ffmpeg's does.
        self.zero_copy = (not sync) if zero_copy is None else zero_copy
        self.lock = threading.RLock()
        self.item: dict = {}
        self.entry: dict = {}
        self.path: Path | None = None
        self.name = ""
        self.info: dict = {}
        self.info_err = ""
        self.clock = 0.0
        self.held = False
        self.stream: Stream | None = None
        self.pending: Stream | None = None
        self.asks: dict[int, tuple] = {}    # id of the VideoGL -> (time, size, fps)
        self.f_since = 0.0
        self.fails: list[float] = []
        self.not_before = 0.0               # don't start another stream before this time
        self.stills: set[int] = set()       # held screens without a first frame (request)
        self.error = ""
        self.hwdec = known_backends().get("vaapi", True) is not False
        self.backend = "ffmpeg-vaapi" if self.hwdec else "ffmpeg-sw"
        self.gst: dict | None = None        # from gst_va(), if zero copy plays this clip
        self.announced: tuple | None = None  # the last (backend, clip) in wall-media.json
        self.stat_t = 0.0                   # when the file was last looked for
        self.decided = False                # set by the prober: clip read, backend chosen
        self.seq = 0                        # counts the frames shown
        self.cur: tuple | None = None       # (stream, slot, frame number, clock)
        self.prober: threading.Thread | None = None
        self.end_timer: threading.Timer | None = None

    # Source ------------------------------------------------------------------------
    def open(self, item: dict, lib: dict) -> None:
        self.item, self.entry = dict(item), dict(lib or {})
        path = item.get("path") or self.entry.get("play_path") or self.entry.get("path")
        if not path:
            raw = media.library()
            if raw is not None and hasattr(raw, "play_path") and self.entry:
                try:
                    path = str(raw.play_path(self.entry))
                except Exception:  # noqa: BLE001
                    path = None
        if not path:
            raise RuntimeError(f"The library has no file for {item.get('clip', '?')}.")
        self.path = Path(path).expanduser()
        self.name = item.get("clip") or media.slug(self.path.name)
        self.clock = float(item.get("t", 0.0) or 0.0)
        # The library's entry saves a probe. For a converted clip it has the converted file's.
        e = self.entry
        pr = (e.get("proxy_probe") if e.get("proxy") and str(self.path) == str(e.get("proxy")) else None) \
            or e.get("probe") or {}
        if pr.get("w") and pr.get("h") and pr.get("fps") and pr.get("dur"):
            # An older entry of a converted clip has no range: go by the original's pixel format.
            pix = str(pr.get("pix") or (e.get("probe") or {}).get("pix", ""))
            self.info = {"width": int(pr["w"]), "height": int(pr["h"]), "fps": float(pr["fps"]),
                         "duration": float(pr["dur"]), "codec": pr.get("codec", ""),
                         "matrix": matrix_of(pr.get("space"), int(pr["h"])),
                         "full": pr.get("range") == "pc" or pix.startswith("yuvj")}
        self.prober = threading.Thread(target=self._probe, name="wall-probe", daemon=True)
        self.prober.start()
        if self.sync:
            self.prober.join(30)

    def _probe(self) -> None:
        """Read the clip, unless the library knew it, and choose its backend. Runs on a thread.

        gst-va takes H.264 and HEVC in MP4 or MOV, ffmpeg the rest.
        """
        info = self.info
        if not info:
            try:
                info = probe(self.path)
            except Exception as e:  # noqa: BLE001
                log(f"Video {self.name}: {e}")
                with self.lock:
                    self.info_err = not_there(self.path) if not self.path.exists() else \
                        f"{self.name} doesn't read as a video. wall.log has the details."
                return
        gst = None
        if self.zero_copy and self.path.suffix.lower() in (".mp4", ".mov", ".m4v") and \
                info.get("codec") in DECODERS and known_backends().get("gst-va", True) is not False:
            gst = gst_va()
        with self.lock:
            self.info = info
            self.gst = gst
            if gst is not None:
                self.backend = "gst-va"
            self.decided = True

    def update(self, item: dict) -> bool:
        self.item = dict(item)
        return True

    def hold(self, on: bool) -> None:
        with self.lock:
            if on == self.held:
                return
            self.held = on
            if self.end_timer:
                self.end_timer.cancel()
                self.end_timer = None
            if on:
                self.end_timer = threading.Timer(HELD_END, self._held_long)
                self.end_timer.daemon = True
                self.end_timer.start()

    def end_now(self) -> None:
        """End the decoder at once, for performance mode. The last frame stays."""
        self._held_long()

    def _held_long(self) -> None:
        with self.lock:
            if not self.held:
                return
            s, p = self.stream, self.pending
            self.stream = self.pending = None
        for x in (s, p):
            if x is not None:
                x.close()
        if s is not None or p is not None:
            log(f"feed {self.name}: decoder ended while held")

    def advance(self, dt: float, visible: bool, audio: dict) -> None:
        if self.held and self.stills:
            self._check()                       # a still may be on its way (request)
        if not visible or self.held:
            return
        self.clock += dt
        self._check()
        self._announce()

    def _announce(self, gone: bool = False) -> None:
        """Write the backend in use to "active" in wall-media.json, when it changes.

        `digitalis wall status` and the manager read it. Only the process in RUN/wall.pid writes it,
        so renders don't.

        Args:
            gone: Remove the entry, since the feed is closing.
        """
        said = None if gone or not self.backend or self.stream is None else (self.backend, self.name)
        if said == self.announced:
            return
        self.announced = said
        try:
            if int(WALL_PID.read_text().split()[0]) != os.getpid():
                return
        except (OSError, ValueError, IndexError):
            return
        data = known_backends()
        if said is None:
            if (data.get("active") or {}).get("pid") != os.getpid():
                return
            data.pop("active", None)
        else:
            data["active"] = {"backend": said[0], "clip": said[1], "pid": os.getpid()}
        try:
            tmp = BACKENDS_FILE.with_name(f".{BACKENDS_FILE.name}.{os.getpid()}")
            tmp.write_text(json.dumps(data))
            os.replace(tmp, BACKENDS_FILE)
        except OSError:
            pass

    def _check(self) -> None:
        """Replace a stream that died, or give up. Restart one that is half a second behind.

        The last frame stays up while the new stream starts.
        """
        with self.lock:
            s = self.stream
            if s is None or self.error:
                return
            now = time.monotonic()
            s.poll()
            if self.pending is not None:
                self.pending.poll()
            if (s.dead or now - self.stat_t >= 1.0) and self.path is not None:
                # A decoder keeps its file open, so it would play on after the file is deleted or
                # moved. That is looked for once a second, and is no fault of the decoder.
                self.stat_t = now
                if not self.path.exists():
                    self.error = not_there(self.path)
                    self._drop()
                    return
            if s.dead:
                if self._lost(s):
                    self.error = f"The decoder keeps stopping on {self.name}. wall.log has the details."
                self._drop()
                return
            if self.pending is None and not s.full() and s.ahead() < self.clock - 0.5 and now - s.started > 1.0:
                if now < self.not_before:
                    if len(self.fails) >= FAILS[0]:     # it stopped, and nothing can replace it
                        self.error = f"The decoder keeps stopping on {self.name}. wall.log has the details."
                        self._drop()
                    return
                log(f"feed {self.name}: decoder {self.clock - s.ahead():.1f} s behind: seeking")
                self.pending = self._start(self.clock + 0.15, s.size, s.fps)

    def _lost(self, s) -> bool:
        """Count a decoder that died. Return whether it is one too many (FAILS), to end the feed.

        It isn't if another backend can take over. That is tried at once if no frame came, unless it
        was killed, which says nothing about the backend: the clip would stay on the CPU. It is
        tried at the second failure for zero copy, and for a crashed driver, which isn't the clip's
        fault.
        """
        if not s.has_frame() and not KILLED.search(s.dead) and self._next_backend(s, s.dead):
            return False
        now = time.monotonic()
        self.fails = [t for t in self.fails if now - t < FAILS[1]] + [now]
        if len(self.fails) < FAILS[0]:
            log(f"feed {self.name}: {s.dead}: starting it again")
            return False
        other = getattr(s, "zero_copy", False) or CRASHED.search(s.dead) or not s.has_frame()
        return not (other and self._next_backend(s, s.dead))

    def _next_backend(self, s, why: str) -> bool:
        """Move this clip from gst-va to ffmpeg, or from the GPU to the CPU. False if none is left.

        Only if VA-API itself is missing, all clips stay on the CPU (wall-media.json).
        """
        if getattr(s, "zero_copy", False):
            log(f"feed {self.name}: gst-va failed ({why}): playing it with ffmpeg")
            self.gst = None
            self.backend = "ffmpeg-vaapi" if self.hwdec else "ffmpeg-sw"
        elif self.hwdec:
            log(f"feed {self.name}: VA-API decoding failed ({why}): decoding on the CPU")
            self.hwdec = False
            self.backend = "ffmpeg-sw"
            if VA_GONE.search(getattr(s, "err_text", "") or why):
                remember("vaapi", False)
        else:
            return False
        self.fails = []
        return True

    def _pending_lost(self, p) -> None:
        """Drop a replacement stream that died before its first frame. The one playing goes on.

        The next try waits a second, or FAILS[1] seconds after a second failure. Without that, a
        damaged clip starts a decoder at every frame.
        """
        self.pending = None
        threading.Thread(target=p.close, daemon=True).start()
        lost = self._lost(p)
        self.not_before = time.monotonic() + (FAILS[1] if lost else 1.0 if self.fails else 0.0)
        if lost:
            log(f"feed {self.name}: {p.dead}: not tried again for {FAILS[1]:.0f} s")

    def cant_import(self, why: str) -> None:
        """Go on with ffmpeg, because a zero-copy frame couldn't be made a texture."""
        with self.lock:
            if self.gst is not None and self.stream is not None:
                self._next_backend(self.stream, why)
                self._drop()

    def _drop(self) -> None:
        s, p = self.stream, self.pending
        self.stream = self.pending = None
        for x in (s, p):
            if x is not None:
                threading.Thread(target=x.close, daemon=True).start()

    def motion(self, look, music: bool) -> str:
        return "always" if look is not None and look.motion == "always" else "clip"

    def clip_fps(self) -> float:
        return float(self.info.get("fps") or 0.0)

    def ready(self) -> bool:
        return self.cur is not None or bool(self.stream and self.stream.has_frame())

    def status(self) -> dict:
        i = self.info
        val = self.name
        if i:
            # The clip's own size, not that of its converted copy.
            own = self.entry.get("probe") or {}
            val += f" · {own.get('w') or i['width']} × {own.get('h') or i['height']}"
        err = self.error or self.info_err
        st = {"val": val, "error": err, "backend": self.backend}
        if not self.ready():
            st["loading"] = f"{self.name} · loading…"
        return st

    def close(self) -> None:
        with self.lock:
            if self.end_timer:
                self.end_timer.cancel()
            self.held = True
            self._drop()
            self.cur = None
        self._announce(gone=True)

    def gl(self) -> VideoGL:
        return VideoGL(self)

    # what the GL halves ask --------------------------------------------------------
    def geometry(self, w: float, h: float, look: lookmeta.LookMeta, battery: bool) -> tuple:
        """Return (working size, panel, crop, decoding size) for a w x h screen.

        The panel is where the clip shows, in the screen's uv. The crop is the part of the clip that
        shows, in its uv. The working image is no larger than that part. The clip is decoded whole,
        in its own aspect, and the prep pass crops it.
        """
        info = self.info
        aspect = info["width"] / max(1, info["height"])
        panel, crop = fit(w, h, aspect, self.item.get("fit") or "fill")
        pw, ph = (panel[2] - panel[0]) * w, (panel[3] - panel[1]) * h
        size = media.working_size(pw, ph, look, battery, cap=(info["width"] * crop[2], info["height"] * crop[3]))
        dw, dh = size[0] / crop[2], size[1] / crop[3]
        return size, panel, crop, (max(2, int(round(dw / 2)) * 2), max(2, int(round(dh / 2)) * 2))

    def prefetch(self, w: float, h: float, look: lookmeta.LookMeta, battery: bool) -> None:
        """Start the decoder of a reel's next item for a w x h screen. Call it until the cut.

        It does nothing until the clip has been read, or once the decoder runs.
        """
        if self.decided and self.info and self.stream is None:
            self.request(-1, self.geometry(w, h, look, battery)[3], self.decode_fps(look, battery))

    def decode_fps(self, look: lookmeta.LookMeta, battery: bool) -> float:
        """Return the rate to decode at: 60 at most, or 30 on battery and for a still look."""
        clip = self.clip_fps() or 30.0
        cap = 30.0 if (battery or look.motion == "none") else 60.0
        f = min(clip, cap)
        return round(f, 3)

    def have_still(self, who: int) -> None:
        """Note that a screen has its first frame. If held, the last one ends the decoder."""
        with self.lock:
            if who in self.stills:
                self.stills.discard(who)
                if self.held and not self.stills:
                    self._drop()

    def request(self, who: int, size: tuple[int, int], fps: float, first: bool = False) -> None:
        """Ask for frames of `size` at `fps` for one screen.

        The largest size and rate asked for in the last second are decoded. If that changes, a
        second stream starts and takes over at its first frame. A new rate waits 3 s, or music that
        starts and stops would restart decoders. While held, only a screen without a `first` frame
        gets one.
        """
        now = time.monotonic()
        with self.lock:
            self.asks[who] = (now, size, fps)
            live = [a for a in self.asks.values() if now - a[0] < 1.0]
            size = max((a[1] for a in live), key=lambda s: s[0] * s[1])
            fps = max(a[2] for a in live)
            if self.held and first:
                self.stills.add(who)
            if (self.held and not first) or self.error or not self.decided or self.path is None:
                return
            cur = self.pending or self.stream
            if cur is None:
                self.stream = self._start(self.clock, size, fps)
                self.f_since = now
                return
            if getattr(cur, "zero_copy", False):
                cur.set_fps(fps)                # frames come in full size; the prep pass scales them
                return
            if now < self.not_before:
                return
            if cur.size != size or (cur.fps != fps and now - self.f_since > 3.0):
                if self.pending is not None:
                    threading.Thread(target=self.pending.close, daemon=True).start()
                self.pending = self._start(self.clock, size, fps)
                self.f_since = now
            elif cur.fps == fps:
                self.f_since = now

    def _start(self, t0: float, size: tuple[int, int], fps: float):
        if self.gst is not None:
            return GstStream(self.path, self.info, t0, self.gst)
        return Stream(self.path, self.info, t0, size, fps, self.hwdec)

    def current(self) -> tuple | None:
        """Return the frame for the clock as (stream, slot, number, time), or None before the first.

        A pending stream replaces the playing one once it has a frame due.
        """
        with self.lock:
            clock = self.clock
            p = self.pending
            if p is not None:
                if p.dead:
                    self._pending_lost(p)
                elif self.sync:
                    p.wait_for(clock, 15.0)
                if self.pending is not None and (got := p.take(clock)) is not None:
                    old, self.stream, self.pending = self.stream, p, None
                    if old is not None:
                        threading.Thread(target=old.close, daemon=True).start()
                    self.cur = (p, *got, p.time_of(got[1]))
                    self.seq += 1
                    return self.cur
            s = self.stream
            if s is None:
                return self.cur
            if self.sync:
                while not s.wait_for(clock, 15.0) and s.dead:
                    # Replace a dead decoder now, or give up: waiting on would give an old frame.
                    self._check()
                    if self.stream is None and not self.error:
                        self.stream = self._start(clock, s.size, s.fps)
                    if self.stream is None:
                        return self.cur
                    s = self.stream
            got = s.take(clock)
            if got is not None:
                slot, k = got
                self.cur = (s, slot, k, s.time_of(k))
                self.seq += 1
            return self.cur


# ═══════════════════════════════════════════════════════════════════════════ the GL half
PREP_FS = """
in vec2 vUV;
out vec4 outColor;
uniform sampler2D uY, uUV;      // NV12: luma (R8), chroma (RG8), rows top first
uniform vec4 uCrop;             // the part of the decoded picture shown: x0 y0 w h (uv)
uniform vec3 uRange;            // luma offset, luma scale, chroma scale
uniform vec4 uMat;              // R from V, G from U, G from V, B from U
uniform vec2 uFoot;             // one working-image pixel, in the decoded picture's uv
uniform float uTaps;            // taps a side: 1, or 2-4 when it is that many times smaller (a box filter:
                                // SCAN's 1/8 of a full-size frame must not alias)
float Y(vec2 uv) {
    if (uTaps < 1.5) return texture(uY, uv).r;
    float s = 0.0;
    for (int j = 0; j < 4; j++)
        for (int i = 0; i < 4; i++)
            if (float(i) < uTaps && float(j) < uTaps)
                s += texture(uY, uv + ((vec2(float(i), float(j)) + 0.5) / uTaps - 0.5) * uFoot).r;
    return s / (uTaps * uTaps);
}
void main() {
    vec2 uv = uCrop.xy + vUV * uCrop.zw;
    uv.y = 1.0 - uv.y;
    float y = (Y(uv) - uRange.x) * uRange.y;
    vec2 c = (texture(uUV, uv).rg - 128.0 / 255.0) * uRange.z;
    vec3 rgb = vec3(y + uMat.x * c.y, y - uMat.y * c.x - uMat.z * c.y, y + uMat.w * c.x);
    outColor = vec4(clamp(rgb, 0.0, 1.0), clamp(y, 0.0, 1.0));
}
"""
MATRICES = {"709": (1.5748, 0.1873, 0.4681, 1.8556), "601": (1.402, 0.344136, 0.714136, 1.772)}


def fit(w: float, h: float, aspect: float, mode: str) -> tuple[tuple, tuple]:
    """Return (the panel in the screen's uv, the crop in the clip's uv) for a clip of `aspect`.

    "fill" covers the screen and crops the clip. "panel" fits the whole clip into 88 % of the
    screen, centred and on whole pixels.
    """
    sa = w / h
    if mode == "panel":
        pw, ph = 0.88 * w, 0.88 * h
        if aspect > pw / ph:
            ph = pw / aspect
        else:
            pw = ph * aspect
        pw, ph = round(pw), round(ph)
        x0, y0 = round((w - pw) / 2), round((h - ph) / 2)
        return (x0 / w, y0 / h, (x0 + pw) / w, (y0 + ph) / h), (0.0, 0.0, 1.0, 1.0)
    if aspect > sa:                        # wider than the screen, so crop its sides
        k = sa / aspect
        return (0.0, 0.0, 1.0, 1.0), ((1 - k) / 2, 0.0, k, 1.0)
    k = aspect / sa
    return (0.0, 0.0, 1.0, 1.0), (0.0, (1 - k) / 2, 1.0, k)


class VideoGL:
    """One screen's half of a feed: the decoded planes, and the pass that makes the working image.

    That pass turns YUV into RGB, crops, and puts luma into alpha.
    """

    def __init__(self, source: VideoSource):
        self.source = source
        ctx = media.CURRENT
        self.prog = ctx.compile(media.FULLSCREEN_VS, PREP_FS, with_lib=False)
        self.loc = {n: GL.glGetUniformLocation(self.prog, n) for n in
                    ("uY", "uUV", "uCrop", "uRange", "uMat", "uFoot", "uTaps")}
        GL.glUseProgram(self.prog)
        GL.glUniform1i(self.loc["uY"], media.STAGE_UNITS[0])
        GL.glUniform1i(self.loc["uUV"], media.STAGE_UNITS[1])
        GL.glUseProgram(0)
        self.ytex = self.uvtex = self.work = self.fbo = self.pbo = 0
        self.plane_size = (0, 0)
        self.work_size = (0, 0)
        self.seq = -1
        self.t = 0.0
        self.panel = (0.0, 0.0, 1.0, 1.0)
        self.crop = (0.0, 0.0, 1.0, 1.0)
        self.made = False
        self.key = None
        # Zero copy: each surface of the decoder is imported once and found again by its dma-buf's
        # inode. A frame goes back once the fence after the pass that read it has signalled.
        self.up_y, self.up_uv = 0, 0        # the planes uploaded from ffmpeg
        self.images: dict[tuple, list] = {}     # key -> [EGL image, texture]
        self.images_of = None               # the GstStream they belong to
        self.fences: list[tuple] = []       # (sync, stream, frame id)
        self.egl = None

    def fbo_of(self, _frame) -> int:
        return self.fbo

    def prepare(self, app, w: int, h: int, px: float, look) -> media.Frame | None:
        src = self.source
        info = src.info
        if not info:
            return self._frame(False) if self.made else None
        battery = bool(getattr(app, "on_battery", False))
        size, panel, crop, dsize = src.geometry(w, h, look, battery)
        src.request(id(self), dsize, src.decode_fps(look, battery), first=not self.made)
        cur = src.current()
        if cur is None:
            return self._frame(False) if self.made else None
        stream, slot, _k, t = cur
        self._reap()
        new = src.seq != self.seq
        key = (size, panel, crop, stream.size)
        if new or key != self.key or not self.made:
            zero = getattr(stream, "zero_copy", False)
            used = None
            if new and zero:
                used = self._import(stream, slot)
                if used is None:
                    return self._frame(False) if self.made else None
            elif new:
                self._upload(stream, slot)
            elif zero:
                # The decoder may have this frame back already. Wait for the next one.
                return self._frame(False) if self.made else None
            self.seq = src.seq
            try:
                self._prep(size, crop, info, stream.size)
                if used is not None:
                    # Give the frame back once the GPU has read it, without waiting for that.
                    self.fences.append((GL.glFenceSync(GL.GL_SYNC_GPU_COMMANDS_COMPLETE, 0), stream, slot))
            except Exception:
                if used is not None:
                    stream.done(slot)               # without a fence, nothing else would give it back
                raise
            self.key = key
            self.panel, self.t, self.made = panel, t, True
            src.have_still(id(self))
            return self._frame(True)
        return self._frame(False)

    def _reap(self) -> None:
        """Give back the frames whose fence has signalled, without waiting for the others."""
        keep = []
        for sync, stream, i in self.fences:
            r = GL.glClientWaitSync(sync, 0, 0)
            if r in (GL.GL_ALREADY_SIGNALED, GL.GL_CONDITION_SATISFIED):
                GL.glDeleteSync(sync)
                stream.done(i)
            else:
                keep.append((sync, stream, i))
        self.fences = keep

    def _import(self, stream, i: int):
        """Make a zero-copy frame's planes the textures of the prep pass: Y as R8, UV as GR88.

        If it can't be done, give the frame back, let ffmpeg play the clip and return None.
        """
        f = stream.use(i)
        if f is None:
            return None
        try:
            if self.images_of is not stream:
                self._drop_images()
                self.images_of = stream
            if self.egl is None:
                self.egl = Egl()
            texs = []
            for p, (fmt, div) in enumerate(((DRM_R8, 1), (DRM_GR88, 2))):
                fi, off, pitch = f["planes"][p]
                fd = f["fds"][fi]
                key = (os.fstat(fd).st_ino, off, pitch, f["w"], f["h"], f["mod"], p)
                got = self.images.get(key)
                if got is None:
                    got = self.images[key] = [self.egl.image(fd, off, pitch, (f["w"] + div - 1) // div,
                                                             (f["h"] + div - 1) // div, fmt, f["mod"]), 0]
                    got[1] = GL.glGenTextures(1)
                    GL.glBindTexture(GL.GL_TEXTURE_2D, got[1])
                    self.egl.target(GL.GL_TEXTURE_2D, got[0])
                    for k, v in ((GL.GL_TEXTURE_MIN_FILTER, GL.GL_LINEAR), (GL.GL_TEXTURE_MAG_FILTER, GL.GL_LINEAR),
                                 (GL.GL_TEXTURE_WRAP_S, GL.GL_CLAMP_TO_EDGE), (GL.GL_TEXTURE_WRAP_T, GL.GL_CLAMP_TO_EDGE)):
                        GL.glTexParameteri(GL.GL_TEXTURE_2D, k, v)
                    while len(self.images) > 48:        # a limit only: decoders reuse a few surfaces
                        old = next(iter(self.images))
                        oi, ot = self.images.pop(old)
                        GL.glDeleteTextures([ot])
                        self.egl.destroy(oi)
                texs.append(got[1])
        except Exception as e:  # noqa: BLE001  (ffmpeg's frames need no import)
            self._drop_images()                 # also those that worked: this decoder is done
            stream.done(i)
            self.source.cant_import(f"{type(e).__name__}: {e}"[:160])
            return None
        self.ytex, self.uvtex = texs
        return i

    def _drop_images(self) -> None:
        for img, tex in self.images.values():
            GL.glDeleteTextures([tex])
            self.egl.destroy(img)
        self.images = {}
        self.images_of = None

    def _frame(self, new: bool) -> media.Frame:
        return media.Frame(self.work, self.work_size, self.t, new, panel=self.panel)

    def _upload(self, stream: Stream, slot: int) -> None:
        w, h = stream.size
        buf = stream.ring[slot]
        if (w, h) != self.plane_size:
            self.up_y = media.new_texture(w, h, GL.GL_R8, tex=self.up_y)
            self.up_uv = media.new_texture(w // 2, h // 2, GL.GL_RG8, tex=self.up_uv)
            self.plane_size = (w, h)
        self.ytex, self.uvtex = self.up_y, self.up_uv
        n = len(buf)
        if not self.pbo:
            self.pbo = GL.glGenBuffers(1)
        GL.glBindBuffer(GL.GL_PIXEL_UNPACK_BUFFER, self.pbo)
        # Give the buffer new storage each frame, since the GPU may still be reading the last one.
        GL.glBufferData(GL.GL_PIXEL_UNPACK_BUFFER, n, None, GL.GL_STREAM_DRAW)
        GL.glBufferSubData(GL.GL_PIXEL_UNPACK_BUFFER, 0, n, (GL.GLubyte * n).from_buffer(buf))
        GL.glPixelStorei(GL.GL_UNPACK_ALIGNMENT, 1)
        GL.glActiveTexture(GL.GL_TEXTURE0 + media.STAGE_UNITS[0])
        GL.glBindTexture(GL.GL_TEXTURE_2D, self.ytex)
        GL.glTexSubImage2D(GL.GL_TEXTURE_2D, 0, 0, 0, w, h, GL.GL_RED, GL.GL_UNSIGNED_BYTE, ctypes_offset(0))
        GL.glActiveTexture(GL.GL_TEXTURE0 + media.STAGE_UNITS[1])
        GL.glBindTexture(GL.GL_TEXTURE_2D, self.uvtex)
        GL.glTexSubImage2D(GL.GL_TEXTURE_2D, 0, 0, 0, w // 2, h // 2, GL.GL_RG, GL.GL_UNSIGNED_BYTE,
                           ctypes_offset(w * h))
        GL.glBindBuffer(GL.GL_PIXEL_UNPACK_BUFFER, 0)
        GL.glActiveTexture(GL.GL_TEXTURE0)

    def _prep(self, size, crop, info, dsize) -> None:
        if size != self.work_size:
            if self.fbo:
                GL.glDeleteFramebuffers(1, [self.fbo])
            self.work = media.new_texture(size[0], size[1], mip=True, tex=self.work)
            self.fbo, _ = media.new_fbo(self.work)
            self.work_size = size
        was = media.gl_int(GL.glGetIntegerv(GL.GL_DRAW_FRAMEBUFFER_BINDING))
        vp = GL.glGetIntegerv(GL.GL_VIEWPORT)
        GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, self.fbo)
        GL.glViewport(0, 0, size[0], size[1])
        GL.glUseProgram(self.prog)
        L = self.loc
        GL.glUniform4f(L["uCrop"], *crop)
        if info.get("full"):
            GL.glUniform3f(L["uRange"], 0.0, 1.0, 1.0)
        else:
            GL.glUniform3f(L["uRange"], 16.0 / 255.0, 255.0 / 219.0, 255.0 / 224.0)
        GL.glUniform4f(L["uMat"], *MATRICES.get(info.get("matrix", "709"), MATRICES["709"]))
        GL.glUniform2f(L["uFoot"], crop[2] / size[0], crop[3] / size[1])
        shrink = dsize[0] * crop[2] / size[0]
        GL.glUniform1f(L["uTaps"], 1.0 if shrink < 1.8 else min(4.0, float(round(shrink / 2.0 + 0.49))))
        GL.glActiveTexture(GL.GL_TEXTURE0 + media.STAGE_UNITS[0])
        GL.glBindTexture(GL.GL_TEXTURE_2D, self.ytex)
        GL.glActiveTexture(GL.GL_TEXTURE0 + media.STAGE_UNITS[1])
        GL.glBindTexture(GL.GL_TEXTURE_2D, self.uvtex)
        GL.glDrawArrays(GL.GL_TRIANGLES, 0, 3)
        GL.glActiveTexture(GL.GL_TEXTURE0)
        GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, was)
        GL.glViewport(int(vp[0]), int(vp[1]), int(vp[2]), int(vp[3]))

    def draw(self, kind: str, prog: int, frame, locs: dict) -> None:
        pass

    def close(self) -> None:
        for sync, stream, i in self.fences:          # deleting a fence never waits
            GL.glDeleteSync(sync)
            stream.done(i)
        self.fences = []
        if self.egl is not None:
            self._drop_images()
        if self.prog:
            GL.glDeleteProgram(self.prog)
        if self.fbo:
            GL.glDeleteFramebuffers(1, [self.fbo])
        texs = [t for t in (self.up_y, self.up_uv, self.work) if t]
        if texs:
            GL.glDeleteTextures(texs)
        if self.pbo:
            GL.glDeleteBuffers(1, [self.pbo])
        self.prog = self.fbo = self.ytex = self.uvtex = self.up_y = self.up_uv = self.work = self.pbo = 0
        self.source.asks.pop(id(self), None)
        self.source.have_still(id(self))


def ctypes_offset(n: int):
    return ctypes.c_void_p(n)


# ═══════════════════════════════════════════════════════════════════════════ EGL dma-buf import
EGL_WIDTH, EGL_HEIGHT, EGL_NONE = 0x3057, 0x3056, 0x3038
EGL_LINUX_DMA_BUF_EXT, EGL_LINUX_DRM_FOURCC_EXT = 0x3270, 0x3271
EGL_PLANE0_FD, EGL_PLANE0_OFFSET, EGL_PLANE0_PITCH = 0x3272, 0x3273, 0x3274
EGL_PLANE0_MOD_LO, EGL_PLANE0_MOD_HI = 0x3443, 0x3444
DRM_R8 = int.from_bytes(b"R8  ", "little")
DRM_GR88 = int.from_bytes(b"GR88", "little")


class Egl:
    """EGL's calls for importing dma-bufs, through ctypes.

    They use the current display, GTK's. Raise RuntimeError without one, or if it can't import.
    """

    def __init__(self):
        lib = ctypes.CDLL("libEGL.so.1")
        gpa = lib.eglGetProcAddress
        gpa.restype, gpa.argtypes = ctypes.c_void_p, [ctypes.c_char_p]
        cur = lib.eglGetCurrentDisplay
        cur.restype, cur.argtypes = ctypes.c_void_p, []
        self.dpy = cur()
        if not self.dpy:
            raise RuntimeError("no current EGL display")
        names = (b"eglCreateImageKHR", b"eglDestroyImageKHR", b"glEGLImageTargetTexture2DOES")
        ptrs = [gpa(n) for n in names]
        if not all(ptrs):
            raise RuntimeError("no EGL image import here")
        self._create = ctypes.CFUNCTYPE(ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint,
                                        ctypes.c_void_p, ctypes.POINTER(ctypes.c_int))(ptrs[0])
        self._destroy = ctypes.CFUNCTYPE(ctypes.c_uint, ctypes.c_void_p, ctypes.c_void_p)(ptrs[1])
        self._target = ctypes.CFUNCTYPE(None, ctypes.c_uint, ctypes.c_void_p)(ptrs[2])

    def image(self, fd: int, offset: int, pitch: int, w: int, h: int, fourcc: int, mod: int):
        attrs = [EGL_WIDTH, w, EGL_HEIGHT, h, EGL_LINUX_DRM_FOURCC_EXT, fourcc, EGL_PLANE0_FD, fd,
                 EGL_PLANE0_OFFSET, offset, EGL_PLANE0_PITCH, pitch]
        if mod not in (None, -1):
            attrs += [EGL_PLANE0_MOD_LO, mod & 0xFFFFFFFF, EGL_PLANE0_MOD_HI, (mod >> 32) & 0xFFFFFFFF]
        attrs.append(EGL_NONE)
        arr = (ctypes.c_int * len(attrs))(*[a - (1 << 32) if a >= 1 << 31 else a for a in attrs])
        img = self._create(self.dpy, None, EGL_LINUX_DMA_BUF_EXT, None, arr)
        if not img:
            raise RuntimeError(f"EGL can't import this frame ({w}x{h}, modifier {mod:#x})")
        return img

    def target(self, kind: int, img) -> None:
        self._target(kind, img)

    def destroy(self, img) -> None:
        self._destroy(self.dpy, img)
