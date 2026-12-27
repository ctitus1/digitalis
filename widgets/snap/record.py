"""Recording for the capture tool: the options in snap.json, the recorders, and the running one."""
from __future__ import annotations

import errno
import json
import os
import shutil
import signal
import subprocess
import sys
import sysconfig
import threading
import time
from pathlib import Path
from typing import TYPE_CHECKING

from common import env as _env, procs
from common.labels import mmss
from common import hw                   # reads sysfs only: no GPU wakes
from files import CASTS, CONF, notify, notify_open, short, stamp, unlink, why_not
from gi.repository import GLib

if TYPE_CHECKING:
    from snap import Snap

RUN = _env.runtime_dir()
SETTINGS = CONF / "digitalis" / "snap.json"
REC_LOG = RUN / "snap-rec.log"
# Allowed values in snap.json.
CODECS = ("h264", "hevc", "av1")
BACKENDS = ("gsr", "vaapi", "nvenc", "x264")
SOUNDS = ("off", "computer", "microphone")
# What each sound is called by PulseAudio, which wf-recorder asks, and by gpu-screen-recorder.
SOURCES = {"computer": ("@DEFAULT_MONITOR@", "default_output"), "microphone": ("@DEFAULT_SOURCE@", "default_input")}
# Bytes free on the disk below which a recording ends, while its file can still be finished.
SPARE = 200 << 20
NO_RECORDER = "No recorder is installed.\nsudo apt install wf-recorder adds one."
NOTHING = "Nothing was recorded"
# The VA-API drivers that can encode, by the kernel driver of a GPU that can drive the screens.
VA_DRIVERS = {"i915": ("iHD", "i965"), "xe": ("iHD",), "amdgpu": ("radeonsi",)}
VENDOR_NAMES = {"intel": "Intel", "amd": "AMD"}


def lib_dirs() -> tuple[str, ...]:
    """Return the system's library folders: Debian's, then Fedora's and Arch's."""
    arch = sysconfig.get_config_var("MULTIARCH")
    return (*([f"/usr/lib/{arch}"] if arch else []), "/usr/lib64", "/usr/lib")


LIBDIRS = lib_dirs()


def first_frame(video: Path) -> str | None:
    """Save a video's first frame for the notification, and return its path.

    Without an answer from ffmpeg, return the name of a video icon. None means that the file can't be
    played: a recorder that was killed leaves one without its index.
    Blocks for up to 5 s. ffmpeg decodes on the CPU, so no GPU wakes.
    """
    pic = RUN / "snap-rec.png"
    try:
        subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", str(video), "-frames:v", "1", "-vf", "scale=480:480:force_original_aspect_ratio=decrease", str(pic)],
                       timeout=5, check=True, env=_env.child_env(), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return str(pic)
    except subprocess.CalledProcessError:
        return None
    except (OSError, subprocess.SubprocessError):
        return "video-x-generic"


def settings() -> dict:
    try:
        s = json.loads(SETTINGS.read_text())
        return s if isinstance(s, dict) else {}
    except (OSError, ValueError):
        return {}


def save_setting(key: str, value) -> bool:
    s = settings()
    s[key] = value
    try:
        SETTINGS.parent.mkdir(parents=True, exist_ok=True)
        tmp = SETTINGS.with_suffix(".tmp")
        tmp.write_text(json.dumps(s, indent=1) + "\n")
        tmp.replace(SETTINGS)
        return True
    except OSError as e:
        print(f"snap: {SETTINGS.name}: {e!r}", file=sys.stderr, flush=True)
        return False


def options(cfg: dict) -> dict:
    """Return the recording options of snap.json, with the default for each invalid value.

    `gpu` puts hardware encoders first. It's off by default, so that starting a recording never
    waits for a GPU to wake.
    """
    try:
        fps = max(1, min(240, int(cfg.get("fps") or 60)))
    except (TypeError, ValueError):
        fps = 60
    audio = cfg.get("audio")
    return {"gpu": cfg.get("encoder") == "gpu",
            "codec": cfg.get("codec") if cfg.get("codec") in CODECS else "h264",
            "fps": fps,
            "audio": "computer" if audio in (True, "true", "yes", "on") else audio if audio in SOUNDS else "off",
            "backend": cfg.get("backend") if cfg.get("backend") in BACKENDS else None}


def vaapi_node() -> tuple[str, str] | None:
    """Return the render node and the maker's name of the GPU that drives the screens.

    None means that no VA-API driver that can encode is installed for it. NVIDIA's own driver has no
    VA-API encoder. Another GPU isn't offered here, because encoding would wake it. NVENC is the
    option for that.
    """
    gpu = hw.display_gpu()
    if not gpu or gpu["driver"] not in VA_DRIVERS:
        return None
    env_name = os.environ.get("LIBVA_DRIVER_NAME")
    names = [env_name] if env_name else VA_DRIVERS[gpu["driver"]]
    paths = [p for p in os.environ.get("LIBVA_DRIVERS_PATH", "").split(":") if p] or [d + "/dri" for d in LIBDIRS]
    if not any(Path(p, f"{n}_drv_video.so").exists() for p in paths for n in names):
        return None
    for node in sorted(Path("/sys/class/drm").glob("renderD*")):
        try:
            if (node / "device").resolve().name == gpu["pci"]:
                return f"/dev/dri/{node.name}", VENDOR_NAMES.get(gpu["vendor"], gpu["driver"])
        except OSError:
            continue
    return None


def nvenc_ok() -> bool:
    return any(Path(d, "libnvidia-encode.so.1").exists() for d in LIBDIRS) and Path("/dev/nvidiactl").exists()


def gsr_cmd() -> list[str] | None:
    if shutil.which("gpu-screen-recorder"):
        return ["gpu-screen-recorder"]
    if shutil.which("flatpak"):
        try:
            # Only a system-wide Flatpak works: the screen-capture helper is looked up in
            # /var/lib/flatpak. A per-user install exits at once ("kms server died or never
            # started").
            if subprocess.run(["flatpak", "info", "--system", "com.dec05eba.gpu_screen_recorder"], capture_output=True,
                              timeout=3).returncode == 0:
                return ["flatpak", "run", "--command=gpu-screen-recorder", "com.dec05eba.gpu_screen_recorder"]
        except (OSError, subprocess.SubprocessError):
            pass
    return None


def find_tools() -> dict:
    """Return which capture programs are installed.

    Asking flatpak takes about 10 ms, and 3 s at most. Once the overlay can open, call this off the
    UI thread.
    """
    return {"grim": bool(shutil.which("grim")), "wf-recorder": bool(shutil.which("wf-recorder")),
            "gsr": gsr_cmd(), "vaapi": vaapi_node(), "nvenc": nvenc_ok()}


def look_for(tools: dict) -> None:
    """Mark grim and wf-recorder as present if they were installed since find_tools() ran."""
    for name in ("grim", "wf-recorder"):
        tools[name] = tools.get(name) or bool(shutil.which(name))


def backends(tools: dict, o: dict, output: str, geom, cursor: bool, out: Path) -> list[tuple[str, list[str]]]:
    """Return the recorders to try as (label, command), best first. Each writes an MP4.

    A "backend" in snap.json is the only one tried. Otherwise the GPU option sets the order.

    Args:
        o: The result of options().
        geom: The area as (x, y, w, h) in layout px, or None for the whole output.
    """
    codec, fps = o["codec"], str(o["fps"])
    pulse, gsr_name = SOURCES.get(o["audio"], ("", ""))
    pref = o["backend"] or ("auto" if o["gpu"] else "cpu")
    res = []
    gsr = tools.get("gsr")

    def gsr_way(k: str, cpu: bool) -> list[str]:
        where = ["-w", "region", "-region", "{2}x{3}+{0}+{1}".format(*geom)] if geom else ["-w", output]
        return gsr + where + ["-c", "mp4", "-k", k, "-f", fps, "-q", "very_high", *(["-encoder", "cpu"] if cpu else []),
                              "-cursor", "yes" if cursor else "no", *(["-a", gsr_name] if gsr_name else []),
                              "-o", str(out)]
    if gsr and pref in ("auto", "gsr"):
        res.append((f"gpu-screen-recorder · {codec.upper()}", gsr_way(codec, False)))
    if tools.get("wf-recorder"):
        base = ["wf-recorder", "-y", "-r", fps, *(["-g", "{0},{1} {2}x{3}".format(*geom)] if geom else ["-o", output]),
                *([f"--audio={pulse}"] if pulse else []), "-f", str(out)]
        va = tools.get("vaapi") if pref in ("auto", "vaapi") else None
        if va:
            res.append((f"VA-API · {codec.upper()} ({va[1]})", base + ["-c", f"{codec}_vaapi", "-d", va[0]]))
        if pref in ("auto", "nvenc") and tools.get("nvenc"):
            res.append((f"NVENC · {codec.upper()} (dGPU)", base + ["-c", f"{codec}_nvenc", "-x", "yuv420p", "-p", "preset=p4",
                                                                  "-p", "rc=vbr", "-p", "cq=21", "-p", "b=0"]))
        if pref in ("auto", "x264", "cpu"):
            res.append(("x264 (CPU)", base + ["-c", "libx264", "-x", "yuv420p", "-p", "preset=veryfast", "-p", "crf=20"]))
    if gsr and pref == "cpu":
        # wf-recorder is missing or failed. This CPU encoder of gpu-screen-recorder does H.264 only.
        res.append(("gpu-screen-recorder · H264 (CPU)", gsr_way("h264", True)))
    return res


def no_recorder(o: dict) -> str:
    """Return why there is nothing to record with, and what to do about it."""
    if o["backend"]:
        return f'{SETTINGS.name} sets the recorder to "{o["backend"]}", which can\'t run here. Change it to "auto".'
    return NO_RECORDER


# The reaper runs this with the recorder's process group in $1. Unless it reads "done", it sends
# SIGINT, SIGTERM 8 s later and SIGKILL 4 s after that. It exits as soon as the group is gone.
# dash refuses `kill -INT -- -PGID`, so the signal needs `-s`.
REAPER = """read -r word
[ "$word" = "done" ] && exit 0
g="-$1"
for sig in INT TERM KILL; do
    kill -s "$sig" -- "$g" 2>/dev/null || exit 0
    n=4; [ "$sig" = INT ] && n=8
    while [ "$n" -gt 0 ]; do sleep 1; kill -s 0 -- "$g" 2>/dev/null || exit 0; n=$((n - 1)); done
done"""


class Reaper:
    """Stops a recorder if snap ends without doing so, even by a crash or kill -9.

    A small sh waits on a pipe whose write end only snap holds. When snap ends, the kernel closes
    that end, and sh stops the recorder's process group as Recorder.stop() does.

    PR_SET_PDEATHSIG isn't enough. The Flatpak's recorder runs under bwrap, whose exec into an
    AppArmor profile drops that signal, and the sandbox lives on.
    """

    def __init__(self, pgid: int):
        self.proc: subprocess.Popen | None = None
        self.w = -1
        # Close-on-exec: if another process held the write end, sh would never see snap end.
        r, w = os.pipe2(os.O_CLOEXEC)
        try:
            self.proc = subprocess.Popen(["sh", "-c", REAPER, "digitalis-snap-reaper", str(pgid)], stdin=r,
                                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                         start_new_session=True)      # stop() kills the recorder's group, not this
            self.w = w
        except OSError:
            os.close(w)
        finally:
            os.close(r)

    def done(self) -> None:
        """Tell sh that the recorder has ended, and wait up to 2 s for sh to exit."""
        if self.w >= 0:
            try:
                os.write(self.w, b"done\n")
            except OSError:
                pass
            os.close(self.w)
            self.w = -1
        if self.proc is not None:
            try:
                self.proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                pass


class Adopted:
    """A recorder that an earlier snap started and left running when it died.

    It isn't a child process, so its exit status is unknown. The file it wrote shows the result.
    """

    def __init__(self, pid: int, start: str):
        self.pid, self.start = pid, start

    def wait(self) -> int:
        return 0


class Recorder:
    """The running recorder, its indicator on the bar, and what happens when it ends.

    If a recorder fails within its first 6 seconds, the next one starts with the same file and area.
    """

    def __init__(self, app: "Snap"):
        self.app = app
        self.proc: subprocess.Popen | Adopted | None = None
        self.start_id = ""                    # procs.born(), for the mark
        self.silent = True                    # the running recorder takes no sound
        self.chain: list = []
        self.out: Path | None = None
        self.output = ""                      # the screen it records; "" for an adopted recorder
        self.label = ""
        self.t0 = 0.0
        self.stopping = False
        self.pending = False                  # asked for; starts once the overlay is hidden
        self.why = ""                         # for the notification: why it ended, if nobody stopped it
        self.sound = "off"                    # which sound was asked for
        self.on_exit = None

    def active(self) -> bool:
        return self.proc is not None or self.pending

    def start(self, output: str, geom, cursor: bool) -> None:
        """Start recording. A timer on the UI thread calls this once the overlay is hidden."""
        if not self.pending:
            return                            # stopped before it began
        self.pending, self.output, self.why, self.out = False, output, "", None
        o = options(settings())
        self.sound = o["audio"]
        try:
            self.out = stamp(CASTS, "mp4")
            REC_LOG.write_text("")             # empties the log; each attempt appends to it
            if self.disk_full():
                raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC))
        except OSError as e:
            print(f"snap: starting a recording: {e!r}", file=sys.stderr, flush=True)
            unlink(self.out)
            notify(NOTHING, why_not(e, REC_LOG.parent if e.filename == str(REC_LOG) else CASTS), urgency="critical")
            return
        self.chain = backends(self.app.tools, o, output, geom, cursor, self.out)
        if self.sound != "off":
            # A film without sound is better than none: no sound server runs, or no microphone is there.
            self.chain += backends(self.app.tools, {**o, "audio": "off"}, output, geom, cursor, self.out)
        if not self.chain:
            unlink(self.out)
            notify(NOTHING, no_recorder(o), urgency="critical")
            return
        self.next()

    def disk_full(self) -> bool:
        try:
            v = os.statvfs(self.out)
        except (OSError, TypeError):
            return False
        return v.f_bavail * v.f_frsize < SPARE

    def next(self) -> None:
        while self.chain:
            self.label, cmd = self.chain.pop(0)
            self.silent = not any(a == "-a" or a.startswith("--audio") for a in cmd)
            try:
                with open(REC_LOG, "a") as log:
                    log.write(f"── {time.strftime('%H:%M:%S')} {self.label}\n{' '.join(cmd)}\n")
                    log.flush()
                    # Keep the widget's environment. On a hybrid laptop it keeps the EGL of
                    # gpu-screen-recorder on the GPU that drives the screens. (Flatpak drops it.)
                    # Each recorder leads a process group, which stop() and the reaper signal.
                    proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                                            start_new_session=True)
            except OSError:
                continue
            if not self._watch(proc):
                os.killpg(proc.pid, signal.SIGKILL)
                proc.wait()
                continue
            self.proc = proc
            self.start_id = procs.born(proc.pid)
            self.t0 = time.monotonic()
            self.stopping = False
            self.app.chip_show()
            print(f"snap: recording with {self.label}", file=sys.stderr, flush=True)
            return
        self.proc = None
        self.app.chip_hide()
        unlink(self.out)
        notify(NOTHING, f"No recorder would start. {REC_LOG.name} lists what was tried.", urgency="critical")

    def adopt(self, proc: Adopted | None, out: Path | None, label: str, t0: float, stopping: bool) -> None:
        """Take over a recorder that an earlier snap left running, or the film of one that has ended.

        t0: its start, in epoch s.
        """
        self.out, self.label, self.chain, self.output, self.sound = out, label, [], "", "off"
        self.why = "" if stopping else "It ended as the capture tool had to start again."
        self.stopping, self.t0 = False, time.monotonic() - max(0.0, time.time() - t0)
        if proc is None or not self._watch(proc):
            if out and out.is_file():         # it ended with its last write
                self.t0 += max(0.0, time.time() - out.stat().st_mtime)
                self._exited(0)
            else:
                self.app.rec_mark(None)
            return
        self.proc, self.start_id = proc, proc.start
        self.app.chip_show(t0)
        print(f"snap: took over a recording left running ({label}, pid {proc.pid})", file=sys.stderr, flush=True)
        if stopping:
            self.stop()                       # make sure that it ends

    def mark(self) -> str:
        """Return line 2 of snap.REC_MARK, by which Snap.adopt() finds this recorder again."""
        p = self.proc
        if p is None:
            return ""
        return json.dumps({"pid": p.pid, "start": self.start_id, "out": str(self.out or ""), "label": self.label})

    def _watch(self, proc) -> bool:
        """Have the main loop call _exited() once the recorder ends. Return False if it can't.

        Don't use a thread. At the session's limit of processes none can start, and the recorder
        would run on with nothing on the bar.
        """
        try:
            fd = os.pidfd_open(proc.pid)      # readable when it ends
        except OSError:
            return False
        reaper = Reaper(proc.pid)

        def ended(*_a) -> bool:
            os.close(fd)
            reaper.done()
            self._exited(proc.wait())
            return False
        GLib.io_add_watch(fd, GLib.PRIORITY_DEFAULT, GLib.IOCondition.IN, ended)
        return True

    def _exited(self, rc: int) -> None:
        self.proc = None
        took = time.monotonic() - self.t0
        if not self.stopping and rc != 0 and took < 6 and self.chain:
            print(f"snap: {self.label} failed ({rc}); next recorder", file=sys.stderr, flush=True)
            unlink(self.out)
            self.next()
            return
        self.app.chip_hide()
        out, label = self.out, self.label
        size = out.stat().st_size if out and out.is_file() else 0
        if size > 2048:
            why = self.why or ("" if self.stopping else "The recorder stopped by itself.")
            if self.silent and self.sound != "off":
                what = "the microphone" if self.sound == "microphone" else "the computer's sound"
                why = f"{why}\nNo sound: {what} couldn't be recorded.".strip()
            body = f"{mmss(took)} · {size / 1e6:,.1f} MB · {label}\n{why}\nClick to open it.".replace("\n\n", "\n")

            def tell() -> None:
                pic = first_frame(out)
                if pic is None:
                    notify("The recording is damaged", f"{short(out.name)} wasn't finished and may not play.\n{why}".strip(), urgency="critical")
                else:
                    notify_open("Recording saved", body, pic, out, "digitalis-rec")
            threading.Thread(target=tell, daemon=True).start()
        else:
            notify(NOTHING, f"The recorder left an empty file. {REC_LOG.name} has what it said.", urgency="critical")
            if out and out.is_file():
                unlink(out)
        self.app.refresh_tools()
        if self.on_exit:
            self.on_exit()

    def screen_gone(self) -> None:
        """End the recording and keep its file, because its screen was unplugged."""
        self.output = ""
        if self.proc is not None:
            print("snap: the screen being recorded has gone: the recording ends", file=sys.stderr, flush=True)
            self.stop("It ended as its screen was disconnected.", gone=True)

    def watch_disk(self) -> None:
        """End the recording while its file can still be finished. Called every second."""
        if not self.stopping and self.disk_full():
            print("snap: the disk is nearly full: the recording ends", file=sys.stderr, flush=True)
            self.stop("It ended because the disk is nearly full.")

    def stop(self, why: str = "", gone: bool = False) -> None:
        """Ask the recorder to finish its file. Later, send SIGTERM and SIGKILL if it still runs.

        Args:
            why: A sentence for the notification, if it wasn't the user who stopped it.
            gone: Its screen was unplugged. wf-recorder then finishes the file but waits for ever
                for the next frame, so it gets 2.5 s instead of 12, even if stop() ran before.
        """
        p = self.proc
        if p is None:
            self.pending = False              # asked for but not started: don't start it
            return
        if self.stopping and not gone:
            return
        self.stopping, self.why = True, self.why or why
        self.app.chip_stopping()
        try:
            os.killpg(p.pid, signal.SIGINT)        # both recorders finish the MP4 on SIGINT
        except OSError:
            pass

        def hard(sig):
            if self.proc is p:
                try:
                    os.killpg(p.pid, sig)
                except OSError:
                    pass
            return False
        GLib.timeout_add(1500 if gone else 8000, hard, signal.SIGTERM)
        GLib.timeout_add(2500 if gone else 12000, hard, signal.SIGKILL)
