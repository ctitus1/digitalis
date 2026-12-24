"""The effects' files are parsed once.

The manager asks for all of them at every step of a dragged setting. A changed file is read again. A
broken one is read each time, because a library that it uses may have appeared. Run as `python3
tests/wall-manager/test_look_cache.py`.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "wall"))
from _sandbox import sandbox, wall_dir  # noqa: E402

ROOT = sandbox()
wall_dir()
import lookmeta  # noqa: E402

LOOK = "//! look mine\n//! name Mine\n//! sources feed\n//! pass a screen\n//! fragment\nvoid main() {}\n"


def test_cache() -> None:
    parsed = []
    real = lookmeta.parse
    lookmeta.parse = lambda text, path="", user=False: parsed.append(Path(path).name) or real(text, path, user)
    n = len(lookmeta.looks("feed"))
    assert parsed and n
    parsed.clear()
    assert len(lookmeta.looks("feed")) == n and lookmeta.looks("mesh") and not parsed, parsed
    d = ROOT / "looks"
    d.mkdir()
    f = d / "mine.glsl"
    f.write_text(LOOK)
    first = lookmeta.looks("feed", d)["mine"]
    assert not first.error, first.error
    f.write_text(LOOK.replace("Mine", "Yours"))
    os.utime(f, ns=(1, 1))
    assert lookmeta.looks("feed", d)["mine"].name == "Yours"
    # a library it uses that goes (its file unchanged): broken, and fine again when that is back
    real_dir, lookmeta.BUILTIN = lookmeta.BUILTIN, ROOT / "builtin"
    lib = lookmeta.BUILTIN / "lib" / "boxes.glsl"
    lib.parent.mkdir(parents=True)
    lib.write_text("float x;\n")
    f.write_text(LOOK.replace("//! pass", "//! use boxes\n//! pass"))
    assert not lookmeta.load(f, True).error, lookmeta.load(f, True).error
    lib.unlink()
    assert "boxes" in lookmeta.load(f, True).error
    lib.write_text("float x;\n")
    assert not lookmeta.load(f, True).error
    lookmeta.BUILTIN = real_dir
    f.write_text("//! nonsense\n")
    assert lookmeta.looks("feed", d)["mine"].error
    f.unlink()
    assert "mine" not in lookmeta.looks("feed", d)


if __name__ == "__main__":
    test_cache()
    print("look cache: ok")
