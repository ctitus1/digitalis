"""The user's own effects, layers and scenes: whether the GPU's driver takes them, and the scenes' pictures.

lookmeta.py reads their headers. The commands, the manager and the bar's panel ask here for what
needs GL, which wall.py does without a window. The answers are kept in the cache for as long as a
file stays as it is, so only the first one takes a second.

No GTK, no GL and no library.py.
"""
from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import lookmeta
from common import labels
from lookmeta import Fault, LookMeta

HERE = Path(__file__).resolve().parent
CACHE = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "digitalis" / "wall"
CHECKED, PICTURES = CACHE / "own-checked.json", CACHE / "looks"
WAIT_S = 30                     # for a renderer that hangs
SIZE, KEPT = "1280x800", "640x400"          # as the built-in ones (tools/scene-stills.py)


def _wall(*args: str) -> subprocess.CompletedProcess | None:
    """Run wall.py without a window on the GPU of the screens. None if it can't start or hangs."""
    from common import hw
    env = hw.igpu_env() | {"PYOPENGL_PLATFORM": "egl", "GDK_BACKEND": "wayland"}
    try:
        return subprocess.run([sys.executable, str(HERE / "wall.py"), *args], env=env, capture_output=True, text=True,
                              errors="replace", stdin=subprocess.DEVNULL, timeout=WAIT_S)
    except (OSError, subprocess.SubprocessError):
        return None


def signature() -> tuple:
    """Return what changes when a file of the user's own does. Costs a stat() for each."""
    out = []
    for f in sorted(labels.OWN_LOOKS.glob("*.glsl")):
        with contextlib.suppress(OSError):
            st = f.stat()
            out.append((f.name, st.st_mtime_ns, st.st_size))
    return tuple(out)


def _stamp(path: Path) -> list:
    """Return what an answer about a file depends on: the file, and the code that is compiled with it."""
    st = path.stat()
    ours = (*(HERE / "looks" / "lib").glob("*.glsl"), HERE / "media.py", HERE / "lookmeta.py")
    return [st.st_mtime_ns, st.st_size, max(f.stat().st_mtime_ns for f in ours)]


def _write(path: Path, text: str) -> None:
    with contextlib.suppress(OSError):          # asked again next time
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
        tmp.write_text(text)
        os.replace(tmp, path)


def check(keep: bool = True) -> tuple[list[Fault], bool]:
    """Return the first mistake in each file of the user's own, and whether all of them could be compiled.

    Without a display or GL, only the headers can be judged. Takes about a second if a file is new
    or has changed, and none otherwise.

    Args:
        keep: Write the answers to the cache.
    """
    looks = lookmeta.own()
    found = {str(m.path): fault for m in looks if (fault := lookmeta.fault(m))}
    try:
        known = json.loads(CHECKED.read_text())
        known = known if isinstance(known, dict) else {}
    except (OSError, ValueError):
        known = {}
    stamps = {}
    for m in looks:
        if str(m.path) not in found:
            with contextlib.suppress(OSError):
                stamps[str(m.path)] = _stamp(m.path)
    if any(known.get(p, [None])[0] != s for p, s in stamps.items()):
        done = _wall("--compile-own")
        said = {}
        for line in done.stdout.splitlines() if done is not None else ():
            with contextlib.suppress(ValueError, KeyError, TypeError):
                r = json.loads(line)
                said[r["path"]] = [int(r["line"]), str(r["what"])]
        known = {p: [s, *said[p]] for p, s in stamps.items() if p in said}
        if keep and known:
            _write(CHECKED, json.dumps(known))
    for p in stamps:
        if p in known and known[p][2]:
            found[p] = Fault(Path(p), known[p][1], known[p][2])
    return [found[str(m.path)] for m in looks if str(m.path) in found], all(p in known for p in stamps)


def picture(meta: LookMeta) -> Path:
    """Return where the picture of a scene of the user's own is, drawn or not. It is grey, for a tint."""
    key = hashlib.sha1(f"{meta.path}|{meta.mtime}|{KEPT}|1".encode()).hexdigest()[:12]
    return PICTURES / f"scene-{meta.id}-{key}.png"


def draw_pictures() -> None:
    """Draw the pictures that the user's own scenes lack, at their default settings. Blocks for a second or two."""
    todo = [m for m in lookmeta.scenes().values() if not m.error and not picture(m).exists()]
    if not todo:
        return
    PICTURES.mkdir(parents=True, exist_ok=True)
    made = {str(PICTURES / f".scene-{m.id}.{os.getpid()}.png"): m for m in todo}
    batch = PICTURES / f".scenes.{os.getpid()}.json"
    try:
        batch.write_text(json.dumps([{"item": {"kind": "scene", "scene": m.id}, "out": out, "size": SIZE, "shrink": KEPT, "px": 0.8,
                                      "mode": "orange", "time": 12, "warm": 40, "fake_audio": "kicks", "grey": True} for out, m in made.items()]))
        done = _wall("--render-batch", str(batch), "--no-audio")
        for line in done.stdout.splitlines() if done is not None else ():
            with contextlib.suppress(ValueError, OSError):
                r = json.loads(line)
                if (m := made.get(r.get("out"))) is not None and not r.get("error"):
                    os.replace(r["out"], picture(m))
                    for old in PICTURES.glob(f"scene-{m.id}-*.png"):
                        if old != picture(m) and re.fullmatch(rf"scene-{re.escape(m.id)}-[0-9a-f]{{12}}\.png", old.name):
                            old.unlink(missing_ok=True)
    finally:
        for f in (batch, *map(Path, made)):
            f.unlink(missing_ok=True)
