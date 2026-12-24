"""The manager's pictures: a thread that decodes them, and previews of each effect on an item."""
from __future__ import annotations

import collections
import functools
import hashlib
import json
import os
import queue
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

from gi.repository import Gdk, GLib

import library as L
from manage.base import FX_RENDER, FX_WAIT_MS, HERE, STRIP_FPS, inks, mode_key

# An effect that builds its picture up is drawn at this size (_draw).
FX_LARGE = "1920x1080"
# A dark picture is lifted until its brightest hundredth has this value (of 255), at most this
# many times.
LIFT_TO, LIFT_MAX = 100, 4.0


# ───────────────────────────────────────────────────────────── the colours of a picture
def _linear(c):
    import numpy as np
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)


def _gamma(c):
    import numpy as np
    c = np.clip(c, 0.0, 1.0)
    return np.where(c <= 0.0031308, c * 12.92, 1.055 * c ** (1 / 2.4) - 0.055)


_LMS = ((0.4122214708, 0.5363325363, 0.0514459929), (0.2119034982, 0.6806995451, 0.1073969566),
        (0.0883024619, 0.2817188376, 0.6299787005))
_LAB = ((0.2104542553, 0.7936177850, -0.0040720468), (1.9779984951, -2.4285922050, 0.4505937099),
        (0.0259040371, 0.7827717662, -0.8086757660))


def ramp(accent: str):
    """Return 256 colours of the accent's hue, from black to white by OKLab lightness.

    The accent is there at its own lightness. The hue fades towards both ends, and is gone in what
    is as dark as the ground, as in the wallpaper's own drawing.
    """
    import numpy as np
    lms, lab = np.array(_LMS), np.array(_LAB)
    rgb = np.array([int(accent[i:i + 2], 16) / 255 for i in (1, 3, 5)])
    la, a, b = lab @ np.cbrt(lms @ _linear(rgb))
    light = np.linspace(0.0, 1.0, 256)
    low = 0.2                                       # about the ground's lightness, in every mode
    much = np.where(light <= la, np.clip((light - low) / (la - low), 0, 1) ** 1.3, 1.0 - (light - la) / max(1.0 - la, 1e-3))
    out = np.zeros((256, 3))
    todo = np.ones(256, bool)
    for k in np.linspace(1.0, 0.0, 41):             # as much of the hue as the screen can show
        c = np.linalg.solve(lab, np.stack([light, a * much * k, b * much * k])) ** 3
        lin = np.linalg.solve(lms, c).T
        ok = todo & ((lin >= -1e-3) & (lin <= 1.001)).all(axis=1)
        out[ok] = lin[ok]
        todo &= ~ok
    out[todo] = light[todo, None] ** 3
    return (np.clip(_gamma(out), 0.0, 1.0) * 255 + 0.5).astype("uint8")


def treated(path: str, tint: str, lift: bool, ground: str):
    """Return a picture's pixels for the current mode (h x w x 3, uint8).

    `tint` is the accent to draw its lightness in, '' to keep its colours. `lift` brightens a
    picture that is too dark for a tile; only here, not on the wallpaper.
    """
    return ramp(tint)[_lightness(path, os.stat(path).st_mtime_ns, lift, ground)] if tint else _pixels(path, lift, ground)


def _pixels(path: str, lift: bool, ground: str):
    import numpy as np
    from PIL import Image
    px = np.asarray(Image.open(path).convert("RGB"))
    if lift:
        g = np.array([int(ground[i:i + 2], 16) for i in (1, 3, 5)], "float32")
        top = float(np.percentile(px.max(axis=2), 99))
        base = float(g.max())
        k = min(LIFT_MAX, (LIFT_TO - base) / max(top - base, 1.0)) if top < LIFT_TO else 1.0
        if k > 1.0:
            f = px.astype("float32")
            px = np.clip(np.where(f > g, g + (f - g) * k, f), 0, 255).astype("uint8")
    return px


@functools.lru_cache(maxsize=24)
def _lightness(path: str, _mtime: int, lift: bool, ground: str):
    """Return a picture's OKLab lightness in 8 bits, for ramp().

    It is most of the time a tint takes (50 ms for a strip), so it is kept for the next accent:
    IRIDIUM's changes all the time.
    """
    import numpy as np
    lin = _linear(np.arange(256, dtype="float32") / 255).astype("float32")[_pixels(path, lift, ground)]
    light = (np.cbrt(lin @ np.array(_LMS, "float32").T) @ np.array(_LAB[0], "float32"))
    return np.clip(light * 255 + 0.5, 0, 255).astype("uint8")


# ───────────────────────────────────────────────────────────── pictures
class Pictures:
    """A thread that decodes pictures into textures, so that a tab of tiles never blocks the window.

    The last ones used are kept, up to KEEP bytes of pixels. That is about two clips in every
    effect.
    """
    KEEP = 64 << 20

    def __init__(self):
        self.q: queue.Queue = queue.Queue()
        self.cache: collections.OrderedDict = collections.OrderedDict()
        self.size = 0
        self.lock = threading.Lock()
        threading.Thread(target=self._loop, daemon=True).start()

    def get(self, path: str, frames: int, cb, wanted=None, failed=None, tint: bool = False, lift: bool = False) -> None:
        """Call cb(texture, frames), now or when the picture is decoded, on the main loop.

        `wanted()` is asked just before decoding, on the thread: False skips a picture that nobody
        waits for. `failed()` is called if the file can't be read, nothing at all if there is none.
        For `tint` and `lift` see treated().
        """
        accent, ground = inks()
        how = (accent if tint else "", lift, ground)
        try:
            key = (path, os.stat(path).st_mtime_ns, frames, how)
        except OSError:
            return
        if (had := self._had(key)) is not None:
            cb(*had)
            return
        self.q.put((key, path, frames, cb, wanted, failed))

    def _had(self, key: tuple):
        with self.lock:
            if key in self.cache:
                self.cache.move_to_end(key)
            return self.cache.get(key)

    def _keep(self, key: tuple, res: tuple) -> None:
        def pixels(t) -> int:
            return t.get_width() * t.get_height() * 4
        with self.lock:
            self.cache[key] = res
            self.size += pixels(res[0])
            while self.size > self.KEEP and len(self.cache) > 1:
                self.size -= pixels(self.cache.popitem(last=False)[1][0])      # a tile that shows it keeps it

    def _loop(self) -> None:
        while True:
            key, path, frames, cb, wanted, failed = self.q.get()
            if wanted is not None and not wanted():
                continue
            res = self._had(key)
            if res is None:
                try:
                    tint, lift, ground = key[3]
                    if tint or lift:
                        px = treated(path, tint, lift, ground)
                        h, w = px.shape[:2]
                        tex = Gdk.MemoryTexture.new(w, h, Gdk.MemoryFormat.R8G8B8, GLib.Bytes.new(px.tobytes()), w * 3)
                    else:
                        tex = Gdk.Texture.new_from_filename(path)
                    res = (tex, frames)
                except Exception as e:         # the tile keeps its glyph
                    print(f"manager: {path}: {e}", file=sys.stderr)
                    if failed is not None:
                        GLib.idle_add(lambda failed=failed: (failed(), False)[1])
                    continue
                self._keep(key, res)
            GLib.idle_add(lambda cb=cb, res=res: (cb(*res), False)[1])


class FxRenders:
    """Every effect's picture of one clip or model, drawn by a wallpaper process without a window.

    `wall.py --render-batch` starts GL once for all of them, on the display GPU, and prints a line
    for each. They stay in the cache, by item, import, effect file and hue. A newer ask() ends the
    batch that runs; what it has finished stays.
    """

    def __init__(self):
        self.gen = 0
        self.due = 0
        self.proc: subprocess.Popen | None = None
        self.lock = threading.Lock()

    @staticmethod
    def path(kind: str, sid: str, lid: str, meta, made: str | None = None) -> Path:
        """Return where an effect's picture is in the cache.

        `made` is the token of the item's import. A renderer still at work on an older file can't
        put its picture where the new one's is looked for.
        """
        src = f"{kind}|{made}|{getattr(meta, 'path', '')}|{getattr(meta, 'mtime', 0)}|{mode_key()}|{FX_RENDER}|3"
        return L.LOOK_THUMBS / f"fx-{sid}-{lid}-{hashlib.sha1(src.encode()).hexdigest()[:12]}.png"

    @staticmethod
    def item(kind: str, sid: str, lid: str) -> dict:
        if kind == "feed":
            return {"kind": "feed", "clip": sid, "look": lid, "fit": "fill", "params": {}}
        return {"kind": "mesh", "model": sid, "look": lid, "rig": "orbit", "floor": "grid", "params": {}}

    def ask(self, kind: str, sid: str, metas: dict, cb, made: str | None = None) -> None:
        """Call cb(look id, path) on the main loop for each effect of `metas`, None if it failed.

        Those in the cache come at once. The renderer starts only after FX_WAIT_MS, or arrows held
        through the list would start one for each clip that they pass.
        """
        self.stop()
        jobs = []
        for lid, m in metas.items():
            if getattr(m, "error", ""):
                continue
            out = self.path(kind, sid, lid, m, made)
            if out.exists():
                cb(lid, out)
            else:
                jobs.append((lid, out))
        if jobs:
            self.due = GLib.timeout_add(FX_WAIT_MS, self._start, self.gen, kind, sid, metas, jobs, cb)

    def _start(self, *args) -> bool:
        self.due = 0
        threading.Thread(target=self._run, args=args, daemon=True).start()
        return False

    def stop(self) -> None:
        """Stop drawing. Nothing that was asked for is reported after this."""
        self.gen += 1
        if self.due:
            GLib.source_remove(self.due)
            self.due = 0
        with self.lock:
            p, self.proc = self.proc, None
        if p is not None and p.poll() is None:
            p.terminate()

    def _run(self, gen: int, kind: str, sid: str, metas: dict, jobs: list, cb) -> None:
        left = {lid for lid, _out in jobs}

        def tell(lid: str, out: Path | None) -> None:
            left.discard(lid)
            GLib.idle_add(lambda: (cb(lid, out) if gen == self.gen else None, False)[1])
        try:
            self._draw(gen, kind, sid, metas, jobs, tell)
        except Exception as e:                      # no renderer, a full disk, a broken model
            print(f"manager: effects: {e}", file=sys.stderr)
        for lid in list(left):
            tell(lid, None)

    @staticmethod
    def builds_up(meta) -> bool:
        return any(p.swap or p.target == "feedback" for p in getattr(meta, "passes", ()))

    def _draw(self, gen: int, kind: str, sid: str, metas: dict, jobs: list, tell) -> None:
        L.LOOK_THUMBS.mkdir(parents=True, exist_ok=True)
        if kind == "mesh" and sid in L.BUILTINS:
            L.ensure_builtin(sid)                  # generated on first use
        batch = L.Nobody()                          # a stopped batch may still work on the same pictures
        tmp = {str(batch.working(out)): (lid, out) for lid, out in jobs}
        job_file = L.LOOK_THUMBS / f".fx-{os.getpid()}-{batch.token}.json"
        try:
            # An effect that builds its picture up (SWARM's points, a trail) runs for two seconds
            # first, and is drawn large: so many points on so few pixels are one blot.
            slow = {"size": FX_LARGE, "shrink": FX_RENDER, "warm": 60}
            job_file.write_text(json.dumps([{"item": self.item(kind, sid, lid), "out": part, "size": FX_RENDER,
                                             "frames": 1, "fps": STRIP_FPS, "time": 2, **(slow if self.builds_up(metas[lid]) else {})}
                                            for part, (lid, _o) in tmp.items()]))
            # In this process's environment: its Mesa settings keep the renderer on the display GPU.
            said = tempfile.TemporaryFile("w+", errors="replace", dir=L.LOOK_THUMBS)
            proc = subprocess.Popen([sys.executable, str(HERE / "wall.py"), "--render-batch", str(job_file)],
                                    stdout=subprocess.PIPE, stderr=said, text=True, stdin=subprocess.DEVNULL)
            drawn = 0
            with self.lock:
                if gen != self.gen:                # another item was asked for while this one started
                    proc.terminate()
                else:
                    self.proc = proc
            try:
                for line in proc.stdout:
                    try:
                        r = json.loads(line)
                    except ValueError:
                        continue
                    part = r.get("out") or ""
                    if part not in tmp:
                        continue
                    lid, out = tmp[part]
                    if r.get("error") or not Path(part).exists():
                        tell(lid, None)
                        continue
                    os.replace(part, out)
                    drawn += 1
                    tell(lid, out)
                proc.wait(timeout=120)
                if drawn < len(jobs) and gen == self.gen:       # to the manager's log
                    said.seek(0)
                    print(f"manager: effects: {len(jobs) - drawn} of {len(jobs)} pictures of {sid} weren't drawn "
                          f"(the renderer ended with {proc.returncode}):", *said.read().splitlines()[-20:], sep="\n  ", file=sys.stderr)
            finally:
                if proc.poll() is None:
                    proc.kill()
                said.close()
                with self.lock:
                    if self.proc is proc:
                        self.proc = None
        finally:
            job_file.unlink(missing_ok=True)
            for part in tmp:
                Path(part).unlink(missing_ok=True)

    @staticmethod
    def prune(keep: int = 1500) -> None:
        """Delete what sweep() finds and the oldest pictures beyond `keep`.

        IRIDIUM's hue makes a set of them for each 15 degrees.
        """
        try:
            L.sweep()
            files = sorted(L.LOOK_THUMBS.glob("*.png"), key=lambda f: f.stat().st_mtime, reverse=True)
            for f in files[keep:]:
                f.unlink(missing_ok=True)
        except OSError:
            pass
