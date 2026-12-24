"""The music as scenes and looks read it, from cava, and made-up music for headless renders."""
from __future__ import annotations

import math
import os
import re
import shutil
import subprocess
import sys
import time

from gi.repository import GLib

from base import RUN
from common.keep import keep
from common.resident import fd_add_full


class Meter:
    """The bars of Rain · Equaliser: a height for each band, 0 to 1, and a peak that falls as drops.

    A peak holds for HOLD, then lets go: `fall` counts the seconds since, below zero before. The
    shader lets the letters of a peak fall one after another, the last LAST s after the first, by
    GRAVITY / 2 bar heights at 1 s. Once they are all down, `splash` starts to count and the next
    peak forms. Without music, a slow swell passes along the bars.
    """

    RISE, SINK, EASE = 0.03, 0.34, 0.035  # s: the level's way up and down, and how the bar follows it
    HOLD, LAST, GRAVITY = 0.4, 0.2, 1.6
    FOOT = 0.045                        # a bar in silence: about one row of letters

    def __init__(self, bands: int):
        self.bar = [self.FOOT] * bands
        self.cap = [self.FOOT] * bands
        self.goal = list(self.bar)
        self.fall = [-self.HOLD] * bands
        self.since = [99.0] * bands     # s since the last drops landed, and how hard
        self.force = [0.0] * bands
        self.t = 0.0

    def swell(self, b: int) -> float:
        wave = 0.5 + 0.5 * math.sin(b * 0.42 - self.t * 0.55)
        return 0.21 * wave * (0.62 + 0.38 * math.sin(b * 0.19 + self.t * 0.23 + 1.0))

    def frame(self, levels: list[float], music: float, dt: float) -> dict:
        self.t += dt
        up, down = 1.0 - math.exp(-dt / self.RISE), 1.0 - math.exp(-dt / self.SINK)
        ease = 1.0 - math.exp(-dt / self.EASE)
        for b, v in enumerate(levels):
            goal = self.FOOT + max((1.0 - self.FOOT) * min(1.0, v) ** 0.62, (1.0 - music) * self.swell(b))
            self.goal[b] += (goal - self.goal[b]) * (up if goal > self.goal[b] else down)
            h = self.bar[b] = self.bar[b] + (self.goal[b] - self.bar[b]) * ease
            self.since[b] = min(99.0, self.since[b] + dt)
            self.fall[b] += dt
            if h >= self.cap[b] or music < 0.05:
                self.cap[b], self.fall[b] = h, -self.HOLD
            elif self.fall[b] > self.LAST and self.cap[b] - self.GRAVITY / 2 * (self.fall[b] - self.LAST) ** 2 <= h:
                self.since[b], self.force[b] = 0.0, min(1.0, 1.6 * (self.cap[b] - h))
                self.cap[b], self.fall[b] = h, -self.HOLD
        return {"bar": list(self.bar), "cap": list(self.cap), "fall": list(self.fall),
                "splash": [v for pair in zip(self.since, self.force, strict=True) for v in pair]}


class Audio:
    """The sound of the speakers: a spectrum, kicks and a history, read from a cava process.

    cava gives 40 bins in stereo. The left channel runs from treble to bass and the right one from
    bass to treble, so the bass is in the middle. Frames never queue up, so the picture stays with
    the music.

    While held (see hold), neither cava nor the CPU reading runs.
    Why cava listens passively and is replaced: docs/decisions/0013-hearing-the-music.md
    """

    # HIST rows of BINS at a steady RATE are 4.3 s, for the LiDAR's spectrogram.
    BINS = 40
    HIST = 256
    RATE = 60.0
    RELEASE = 0.10  # s, after an instant attack
    # A stream property, through libpulse's environment. An ordinary capture keeps the card awake.
    PASSIVE = {"PULSE_PROP": "node.passive=true"}
    # Seconds of identical frames that count as silence: cava repeats its last frame when a passive
    # stream ends, and music never repeats one.
    STILL = 0.25
    # WORKAROUND(cava 0.10.7, docs/decisions/0013-hearing-the-music.md): once it has heard sound,
    # cava never sleeps again. After this much silence (s), a fresh one takes over. Longer than
    # sleep_timer, so that a fresh one over a silent but open stream is asleep by then.
    QUIET = 3.0
    # s before a cava that exited is started again: the first wait, the longest. Over a suspended
    # sound card, cava gives up after 30 s.
    RETRY = (3.0, 120.0)
    CAVA = ("[general]\nframerate=60\nbars=40\nsleep_timer=2\n[input]\nmethod=pulse\n"
            "[output]\nmethod=raw\nraw_target=/dev/stdout\ndata_format=ascii\nascii_max_range=100\n"
            "[smoothing]\nnoise_reduction=10\n")
    ERR = RUN / "wall-cava.err"

    def __init__(self, enabled: bool):
        self.bins = [0.0] * self.BINS
        self.eq = [0.0] * self.BINS         # a calm equaliser for the rain
        half = self.BINS // 2
        self.meter = Meter(half)
        # Rain, for each band from bass to treble (both channels): the level against the band's
        # recent loudest, how far its rain has fallen (rows), and its onsets.
        self.rlv = [0.0] * half
        self.rnorm = [0.12] * half
        self.rflow = [0.0] * half
        self.rpulse = [0.0] * half
        self.rseed = 0.0
        self.bass = self.high = self.level = self.music = 0.0
        self.kicks: list[tuple[float, float]] = []
        self.heard = -1e9           # when anything was last audible
        self.stamp = time.monotonic()
        # Two bytes for each bin: its level and the flash of a kick.
        self.hist = bytearray(self.BINS * 2 * self.HIST)
        self.head = 0
        self.rows = 0                                   # rows ever written to hist, for the copy on the GPU
        self.next_row = self.stamp
        self.cpu = self.value = 0.0
        self._avg = 0.0
        self._last_kick = 0.0
        self._buf = b""
        self._line = b""                                # cava's newest frame, as written
        self._moved = 0.0                               # when it last differed from the one before
        self._seen = 0.0                                # when a frame last came
        self.proc = None
        self.born = 0.0                                 # when cava was started
        self.watch = 0                                  # the GLib source that reads cava's pipe
        self.retry = self.RETRY[0]
        self.retry_src = 0
        self.cpu_src = 0
        self.why = ""                                   # cava's last complaint, as logged
        self.held = True                                # until the first hold(False)
        self.enabled = enabled and bool(shutil.which("cava"))
        try:
            import psutil
            self.psutil = psutil
            psutil.cpu_percent(None)
        except ImportError:
            self.psutil = None

    # cava ---------------------------------------------------------------------
    def spawn(self) -> bool:
        self.retry_src = 0
        if not self.enabled or self.held or self.proc:
            return False
        try:
            RUN.mkdir(parents=True, exist_ok=True)
            cfg = RUN / "wall-cava.conf"
            cfg.write_text(self.CAVA)
            with open(self.ERR, "wb") as err:
                # If this process dies, so must cava: one stuck on its audio thread ignores SIGTERM.
                self.proc = subprocess.Popen(["setpriv", "--pdeathsig", "KILL", "cava", "-p", str(cfg)],
                                             stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=err,
                                             env={**os.environ, **self.PASSIVE})
        except OSError as e:
            self.proc = None
            self._said(f"can't start cava: {e}")
            self._later()
            return False
        self.born = time.monotonic()
        os.set_blocking(self.proc.stdout.fileno(), False)
        self._buf = self._line = b""
        self._listen(True)
        return False

    def _listen(self, on: bool) -> None:
        """Start or stop taking cava's frames as they come."""
        if not on and self.watch:
            GLib.source_remove(self.watch)
            self.watch = 0
        elif on and not self.watch and self.proc:
            self.watch = fd_add_full(GLib.PRIORITY_HIGH, self.proc.stdout.fileno(),
                                          GLib.IOCondition.IN | GLib.IOCondition.HUP, self._read)

    def _later(self) -> None:
        """Start cava after the current wait, and double the next wait."""
        if self.enabled and not self.held and not self.retry_src:
            self.retry_src = GLib.timeout_add(round(self.retry * 1000), self.spawn)
            self.retry = min(self.RETRY[1], self.retry * 2)

    def _said(self, why: str) -> None:
        if why and why != self.why:
            self.why = why
            print(f"wall: {why}", file=sys.stderr, flush=True)

    @staticmethod
    def _reap(proc) -> None:
        """Kill and reap a cava. Blocks the drawing thread for at most 1 s.

        SIGKILL, because cava can ignore SIGTERM, and raw output needs no flush. subprocess reaps a
        process that outlasts the wait.
        """
        if proc.poll() is None:
            proc.kill()
        try:
            proc.wait(timeout=1)
        except subprocess.TimeoutExpired:
            pass
        proc.stdout.close()

    def _gone(self) -> None:
        """Reap a cava that exited, log why, and start another later (soon if it had heard music).

        The caller's fd watch must already be gone, or end with this call.
        """
        self.watch = 0
        proc, self.proc = self.proc, None
        if proc is None:
            return
        self._reap(proc)
        if self.heard >= self.born:
            self.retry = self.RETRY[0]
        try:
            why = re.sub(r"\x1b\][^\x07]*\x07|\x1b\[[0-9;?]*[A-Za-z]", "", self.ERR.read_text(errors="replace"))
        except OSError:
            why = ""
        why = " ".join(why.split()).split(" To find ")[0][:240]
        self._said(f"cava exited after {time.monotonic() - self.born:.0f} s: {why or f'status {proc.returncode}'}")
        self._later()

    def _stop(self) -> None:
        self._listen(False)
        if self.proc:
            self._reap(self.proc)
            self.proc = None

    def _fresh(self) -> None:
        """Replace a cava that was still for QUIET with one that sleeps until there is sound."""
        self._stop()
        self.spawn()

    def wake(self) -> None:
        """Start cava now if none is running, because a player has started."""
        if self.proc or self.held or not self.enabled:
            return
        if self.retry_src:
            GLib.source_remove(self.retry_src)
            self.retry_src = 0
        self.retry = self.RETRY[0]
        self.spawn()

    def hold(self, on: bool) -> None:
        """Stop cava and the CPU reading, as nothing is drawn (True), or start them (False)."""
        if on == self.held:
            return
        self.held = on
        if on:
            if self.retry_src:
                GLib.source_remove(self.retry_src)
                self.retry_src = 0
            self._stop()
            if self.cpu_src:
                GLib.source_remove(self.cpu_src)
                self.cpu_src = 0
        else:
            self.retry = self.RETRY[0]
            self.spawn()
            if not self.cpu_src:
                self.cpu_src = GLib.timeout_add_seconds(1, keep(self._cpu))

    def _take(self, line: bytes, now: float) -> bool:
        """Feed one frame from cava, or silence once the frames have stopped changing.

        Return whether they have been still for so long that cava should be replaced.
        """
        try:
            vals = [int(x) / 100.0 for x in line.split(b";") if x]
        except ValueError:
            return False
        if len(vals) < self.BINS:
            return False
        # A repeated frame after a gap is new: cava slept in between.
        if line != self._line or now - self._seen > 0.75:
            self._line, self._moved = line, now
        self._seen = now
        still = now - self._moved
        self.feed(vals[:self.BINS] if still < self.STILL else [0.0] * self.BINS, now)
        return still >= self.QUIET

    def paced(self, slow: bool, now: float) -> None:
        """Choose how cava is read. Called with every frame.

        Behind a fullscreen window only two frames a second are drawn (slow). Then each frame reads
        cava's newest values here. Otherwise the fd watch takes every frame that cava writes.
        """
        if self.held:
            return
        if not slow:
            if not self.watch and self.proc:
                self._drain()
                self._listen(True)
            return
        self._listen(False)
        if not self.proc:
            return
        fd, data, gone = self.proc.stdout.fileno(), b"", False
        try:
            while True:
                chunk = os.read(fd, 65536)
                if not chunk:
                    gone = True
                    break
                data += chunk
        except BlockingIOError:
            pass
        except OSError:
            gone = True
        *lines, self._buf = (self._buf + data).split(b"\n")
        if gone:
            self._gone()
        elif lines and self._take(lines[-1], now):
            self._fresh()

    def _drain(self) -> None:
        """Drop what cava wrote while nothing read it: old sound."""
        try:
            while os.read(self.proc.stdout.fileno(), 65536):
                pass
        except OSError:                                 # nothing left (BlockingIOError)
            pass
        self._buf = b""

    def _read(self, fd, cond) -> bool:
        try:
            chunk = os.read(fd, 65536)
        except BlockingIOError:
            return True
        except OSError:
            chunk = b""
        if not chunk:
            self._gone()
            return False
        *lines, self._buf = (self._buf + chunk).split(b"\n")
        now = time.monotonic()
        if any([self._take(line, now) for line in lines]):
            self._fresh()                               # it has removed this watch and made a new one
            return False
        return True

    # features -------------------------------------------------------------------
    def feed(self, raw: list[float], now: float) -> None:
        dt = max(1e-3, now - self.stamp)
        self.stamp = now
        k = math.exp(-dt / self.RELEASE)
        self.bins = [max(r, b * k) for r, b in zip(raw, self.bins, strict=True)]
        mid = self.BINS // 2
        bass = max(raw[mid - 2:mid + 2])
        edge = raw[:6] + raw[-6:]
        self.bass = max(bass, self.bass * k)
        self.high = max(sum(edge) / len(edge), self.high * k)
        self.level = max(sum(raw) / len(raw), self.level * k)
        if self.level > 0.02:
            self.heard = now
        # A kick: the bass jumps well above its average of the last quarter second.
        rise = bass - self._avg
        self._avg += (bass - self._avg) * (1.0 - math.exp(-dt / 0.25))
        if rise > 0.2 and bass > 0.35 and now - self._last_kick > 0.2:
            self._last_kick = now
            self.kicks = (self.kicks + [(now, min(1.0, 0.45 + rise))])[-4:]

    def frame(self, now: float, dt: float = 0.0) -> dict:
        """Return the features for a frame drawn at `now`, and bring the history up to `now`.

        head is the history's newest row, and part how far (0 to 1 rows) `now` is past it. Light that
        travels by the history needs part, or it moves in whole rows.
        """
        k = math.exp(-max(0.0, now - self.stamp) / self.RELEASE)
        cur = [b * k for b in self.bins]
        self.music += ((1.0 if self.playing(now) else 0.0) - self.music) * (1.0 - math.exp(-dt * 2.5))
        if now - self.next_row > 1.0:       # after a stall, don't replay a second of rows
            self.next_row = now
        row = bytearray(self.BINS * 2)
        row[0::2] = bytes(min(255, int(v * 255)) for v in cur)
        while self.next_row <= now:
            t = self.next_row
            flash = max((a * math.exp(-(t - tk) / 0.09) for tk, a in self.kicks if t >= tk), default=0.0)
            row[1::2] = bytes([min(255, int(flash * 255))]) * self.BINS
            self.head = (self.head + 1) % self.HIST
            self.rows += 1
            o = self.head * self.BINS * 2
            self.hist[o:o + self.BINS * 2] = row
            self.next_row += 1.0 / self.RATE
        up, down = 1.0 - math.exp(-dt / 0.05), 1.0 - math.exp(-dt / 0.32)
        for i, v in enumerate(cur):
            self.eq[i] += (v - self.eq[i]) * (up if v > self.eq[i] else down)
        # Rain: fold the stereo layout into one spectrum from bass to treble. Each band is measured
        # against its own loudest of the last few seconds, so the treble moves as much as the bass,
        # and drives its own fall speed. A kick speeds up every band for a moment.
        half = self.BINS // 2
        dec = math.exp(-dt / 6.0)
        surge = max((a * math.exp(-(now - tk) / 0.16) for tk, a in self.kicks if now >= tk), default=0.0)
        fade = math.exp(-dt / 0.2)
        for b in range(half):
            v = max(self.eq[half - 1 - b], self.eq[half + b])
            self.rnorm[b] = max(v, self.rnorm[b] * dec, 0.12)
            lv = self.rlv[b] = min(1.0, 0.35 * v + 0.65 * v / self.rnorm[b]) * self.music
            self.rflow[b] += dt * 9.0 * (0.85 + 1.3 * lv + 0.8 * surge * self.music)
            # An onset: the band now is well above its smoothed self (instant attack, 0.2 s fade).
            hit = min(1.0, 1.8 * max(0.0, max(cur[half - 1 - b], cur[half + b]) - v) / self.rnorm[b]) * self.music
            self.rpulse[b] = max(hit, self.rpulse[b] * fade)
        self.rseed += dt * (0.25 + 4.0 * surge * self.music)
        ages = [now - t for t, _ in self.kicks] + [99.0] * (4 - len(self.kicks))
        amps = [a for _, a in self.kicks] + [0.0] * (4 - len(self.kicks))
        return {"bins": cur, "bass": self.bass * k, "high": self.high * k, "ages": ages, "amps": amps,
                "head": self.head, "part": min(1.0, max(0.0, 1.0 - (self.next_row - now) * self.RATE)),
                "music": self.music, "eq": list(self.eq),
                **self.meter.frame([max(cur[half - 1 - b], cur[half + b]) for b in range(half)], self.music, dt),
                "rlv": list(self.rlv), "rnorm": list(self.rnorm), "rflow": list(self.rflow), "rpulse": list(self.rpulse),
                "rseed": self.rseed}

    def rewind(self) -> None:
        """Restart the rain's clocks from zero: how far each band has fallen, and its noise seed.

        See CLOCK_LIMITS in wall.py.
        """
        self.rflow = [0.0] * len(self.rflow)
        self.rseed = 0.0

    def playing(self, now: float) -> bool:
        return now - self.heard < 2.0

    def _cpu(self) -> bool:
        if self.psutil:
            self.cpu = self.psutil.cpu_percent(None) / 100.0
        return True

    def step(self, dt: float) -> float:
        """Return a slow 0-1 drive for motion (speed, sweep, flow): music level or CPU load."""
        target = max(min(1.0, self.level * 1.6), self.cpu * 0.8)
        self.value += (target - self.value) * (1.0 - math.exp(-dt * (6.0 if target > self.value else 1.5)))
        return self.value

    def close(self) -> None:
        self.hold(True)
        self.enabled = False                           # so that nothing starts cava again


def fake_bins(kind: str, t: float) -> list[float]:
    """Return the 40 bins of a headless render's music at time t (bass in the middle)."""
    sweep = (t * 0.25) % 1.0
    bins = [0.0] * Audio.BINS
    half = Audio.BINS // 2
    age = t % 0.5
    for b in range(half):
        x = b / (half - 1)
        if kind == "levels":
            v = 0.55 * math.exp(-((x - sweep) / 0.18) ** 2)
        else:                                   # kicks: the bass jumps on a steady spectrum
            v = 0.5 * (1.0 - 0.7 * x) * (1.0 + 0.6 * math.exp(-age * 9.0) * (1.0 - x))
            if kind == "song":
                v *= 1.0 + 0.8 * math.sin(b * 2.3 + math.sin(b * 0.9 + t * 1.7) * 1.4)
        bins[half - 1 - b] = bins[half + b] = min(1.0, v)
    return bins


def fake_audio(kind: str, t: float, audio: "Audio | None" = None) -> dict:
    """Return the features of made-up music at time t, the same on every run.

    Args:
        kind: "kicks" (one every 0.5 s on a steady spectrum), "levels" (a spectrum that sweeps from
            bass to treble), "song" (the spectrum of "kicks", uneven and moving) or "" (silence).
        audio: The wall's Audio, whose history (uHist) is filled with this music up to t.
    """
    f = Audio(enabled=False).frame(0.0)
    half = Audio.BINS // 2
    # The equaliser's bars and peaks, from the last two seconds.
    meter = Meter(half)
    meter.t = t - 2.0
    for s in range(-119, 1):
        f.update(meter.frame(fake_bins(kind, max(0.0, t + s / 60.0))[half:] if kind else [0.0] * half, 1.0 if kind else 0.0, 1 / 60.0))
    if not kind:
        return f
    bins = fake_bins(kind, t)
    age = t % 0.5
    # Each band's clock (uRF), as Audio.frame() integrates it from t = 0 in steps of a 60th: 9 rows
    # a second, faster with the band's level and on each kick.
    rflow = [0.0] * half
    for s in range(int(t * 60.0 + 0.5)):
        ts = s / 60.0
        sb = fake_bins(kind, ts)
        surge = 0.9 * math.exp(-(ts % 0.5) / 0.16) if kind == "kicks" else 0.0
        for b in range(half):
            rflow[b] += 9.0 / 60.0 * (0.85 + 1.3 * min(1.0, sb[half + b] * 1.6) + 0.8 * surge)
    # What evens the bands out (rnorm), from the loudest that each gets.
    top = [0.55] * half if kind == "levels" else fake_bins(kind, 0.0)[half:]
    # The kicks are oldest first, as in Audio.
    f.update({"bins": bins, "bass": max(bins), "high": bins[0], "music": 1.0, "eq": list(bins),
              "ages": [age + 1.5, age + 1.0, age + 0.5, age] if kind == "kicks" else [99.0] * 4,
              "amps": [0.6, 0.7, 0.8, 0.9] if kind == "kicks" else [0.0] * 4,
              "rlv": [min(1.0, bins[half + b] * 1.6) for b in range(half)], "rnorm": top, "rflow": rflow,
              "rpulse": [max(0.0, 1.0 - age * 4)] * half})
    if audio is not None:
        rb = Audio.BINS * 2
        for r in range(Audio.HIST):             # r / RATE seconds ago
            tr = t - r / Audio.RATE
            row = bytearray(rb)
            if tr >= 0.0:
                row[0::2] = bytes(min(255, int(v * 255)) for v in fake_bins(kind, tr))
                if kind == "kicks":
                    row[1::2] = bytes([min(255, int(0.9 * math.exp(-(tr % 0.5) / 0.09) * 255))]) * Audio.BINS
            o = ((audio.head - r) % Audio.HIST) * rb
            audio.hist[o:o + rb] = row
        audio.rows += Audio.HIST                # so that the whole history is uploaded
        f["head"] = audio.head
    return f
