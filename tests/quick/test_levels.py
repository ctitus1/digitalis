#!/usr/bin/env python3
"""The levels at which a reading gets a colour: the panels' table and the bar's config agree.

The table is in widgets/common/labels.py.
"""
import json
import re
import shutil
import subprocess
import tempfile

from _rig import REPO, run, world

world(display=False)
import sys  # noqa: E402

sys.path.insert(0, str(REPO / "widgets"))
from common import labels  # noqa: E402


def test_the_bar_has_the_same_numbers() -> None:
    bar = (REPO / "lib" / "digitalis" / "bar_modules.py").read_text()
    said: dict[str, set] = {}
    for name, warn, bad in re.findall(r"lvl\((cpu|mem|temp|ig)\b[^,]*, (\d+), (\d+)\)", bar):
        said.setdefault({"ig": "igpu"}.get(name, name), set()).add((int(warn), int(bad)))
    assert said == {k: {labels.LEVELS[k]} for k in ("cpu", "mem", "temp", "igpu")}, said
    assert re.search(rf'"hot" if t >= {labels.DGPU_HOT}\b', bar)
    assert f'"hot": "{labels.level("dgpu", labels.DGPU_HOT)}"' in bar        # and in the same colour
    conf = (REPO / "templates" / "waybar-config.jsonc").read_text()
    m = re.search(r'"battery": \{.*?"states": \{ "warning": (\d+), "critical": (\d+) \}', conf, re.S)
    assert m and (int(m[1]), int(m[2])) == labels.LEVELS["battery"], m


def test_fastfetch_has_them_too() -> None:
    """fastfetch's two numbers are the last good reading and the last that is only a warning.

    For the battery they are the first ones.
    """
    said = {k: (int(green), int(yellow)) for k, green, yellow in re.findall(
        r'"type": "(\w+)".*"percent": \{ "green": (\d+), "yellow": (\d+) \}', (REPO / "templates" / "fastfetch.jsonc").read_text())}
    want = {k: labels.LEVELS[k] for k in ("mem", "disk", "battery")}
    assert said == {"memory": tuple(n - 1 for n in want["mem"]), "disk": tuple(n - 1 for n in want["disk"]),
                    "battery": tuple(n + 1 for n in want["battery"])}, said


def test_fastfetch_bars_are_one_colour() -> None:
    """A fastfetch bar has one colour, by level.

    With percent type 11, a full battery's bar begins in the error's colour.
    """
    kind = int(re.search(r'"percent": \{ "type": (\d+)', (REPO / "templates" / "fastfetch.jsonc").read_text())[1])
    if not shutil.which("fastfetch"):
        return
    conf = {"logo": {"type": "none"}, "modules": [{"type": "memory", "key": "M", "percent": {"green": 1, "yellow": 100}}],
            "display": {"bar": {"char": {"elapsed": "#", "total": "-"}, "width": 100},
                        "percent": {"type": kind, "color": {"green": "32", "yellow": "33", "red": "31"}}}}
    with tempfile.NamedTemporaryFile("w", suffix=".jsonc") as f:
        json.dump(conf, f)
        f.flush()
        said = subprocess.run(["fastfetch", "-c", f.name, "--pipe", "false"], capture_output=True, text=True, timeout=20).stdout
    assert re.findall(r"\x1b\[(\d+)m#+", said) == ["33"], said


def test_level() -> None:
    for kind, value, want in (("cpu", 69, ""), ("cpu", 70, "warn"), ("cpu", 90, "bad"), ("disk", 97, "bad"),
                              ("plan", 69.9, ""), ("plan", 70, "warn"), ("plan", 90, "bad"),
                              ("battery", 26, ""), ("battery", 25, "warn"), ("battery", 13, "warn"), ("battery", 12, "bad"),
                              ("dgpu", 79, ""), ("dgpu", 80, "warn"), ("cpu", None, ""), ("cpu", float("nan"), ""), ("cpu", "x", "")):
        assert labels.level(kind, value) == want, (kind, value)


def test_a_disks_size() -> None:
    g = 2**30
    assert labels.capacity(812 * g) == "812.0 GiB" and labels.capacity(1980 * g) == "1.9 TiB"
    assert labels.capacity(612 * g, 1863 * g) == "0.6 / 1.8 TiB"


def test_a_track_without_an_end() -> None:
    """A live stream whose player gives the largest number there is as its length has none."""
    got = [labels.track_length(s) for s in ((2**63 - 1) / 1e6, -1, 0, float("nan"), 187.0, 36 * 3600)]
    assert got == [0.0, 0.0, 0.0, 0.0, 187.0, 36 * 3600], got


if __name__ == "__main__":
    run(globals())
