"""The built-in modes: MODES in widgets/common/labels.py is the list, and nothing else falls behind it.

What can't take a mode from there is named, with the mode that it lacks.
"""
from __future__ import annotations

import re
import subprocess
import sys

from _sandbox import REPO, digitalis, run, sandbox

sandbox()
dg = digitalis()
from common import labels  # noqa: E402

FIXED = labels.MODES[:-1]                       # the last one's hue moves, so it has no colours of its own
FOLDERS = ("bin", "boot", "config", "docs", "install", "lib", "palette", "templates", "tests", "tools", "widgets")
NOT_LISTS = ("CHANGELOG.md", "docs/style/index.html", "boot/build/", "palette/icons.py")       # the last has folder colours
SOME = 4                                        # so many modes within NEAR lines are a list of them
NEAR = 3


def lists(text: str, words: dict[str, str]) -> set[str]:
    """Return the modes that a text lacks although it lists others, by the word for each."""
    lines = [set(re.findall(r"[\w-]+", line)) for line in text.splitlines()]
    if not any(sum(w in set().union(*lines[i:i + NEAR]) for w in words) >= SOME for i in range(len(lines))):
        return set()
    return {mode for w, mode in words.items() if not any(w in line for line in lines)}


def test_every_mode_is_everywhere() -> None:
    assert set(dg.palette_builder().SPEC["mode"]) == {m.id for m in FIXED}, "palette/spec.toml and MODES have different modes"
    lacking = []
    files = [REPO / "README.md", *(f for d in FOLDERS for f in (REPO / d).rglob("*") if f.is_file() and f.suffix not in (".pyc", ".png", ".jpg"))]
    for f in files:
        name = str(f.relative_to(REPO))
        if name.startswith(NOT_LISTS) or f.stat().st_size > 1 << 19:
            continue
        try:
            text = f.read_text()
        except ValueError:
            continue
        for words in ({m.name: m.name for m in FIXED}, {m.aliases[0]: m.name for m in FIXED}, {m.id: m.name for m in FIXED}):
            lacking += [f"{name} lacks {mode}" for mode in sorted(lists(text, words))]
    assert not lacking, "\n".join(lacking)


def test_the_shell_has_a_word_for_each() -> None:
    zshrc = (REPO / "config/zsh/.zshrc").read_text()
    names = re.search(r"^for m in (.*); do alias \$m=\"digitalis theme \$m\"", zshrc, re.M)[1].split()
    assert names == [m.aliases[0] for m in labels.MODES], "config/zsh/.zshrc, the loop that makes the aliases"


def test_the_palette_is_compared_with_the_spec() -> None:
    """Not with the last commit. It names what is behind, and the command."""
    build = """import sys; sys.path.insert(0, "palette"); import build
build.generate = lambda: ("other", (build.HERE / "report.md").read_text(), [])
sys.argv = ["build.py", "--check"]; build.main()"""
    r = subprocess.run([sys.executable, "-c", build], cwd=REPO, capture_output=True, text=True, timeout=60)
    assert r.returncode == 1 and r.stdout == "palette/digitalis.toml: not what palette/spec.toml gives. Run python3 palette/build.py\n", r


run(dict(globals()))
