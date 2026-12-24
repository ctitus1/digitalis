#!/usr/bin/env python3
"""tools/comments.py finds what the writing rules forbid and holds each file to its count.

tools/same_code.py tells a change of comments from a change of code.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "tools"))
import comments  # noqa: E402

FINE = '"""Do one thing."""\n\n# Wait: the server needs a moment.\nX = 1    # s\n'
FAULTS = {
    "block-long": "# a\n" * 6 + "X = 1\n",
    "trailing-long": f"X = 1  # {'long ' * 14}\n",
    "doc-long": f'def f():\n    """Do it.\n{"    More.\n" * 12}    """\n',
    "sentence-long": f"# {'word ' * 31}.\nX = 1\n",
    "history": "# This used to fail.\nX = 1\n",
    "private-reference": "# Late by 5 ms (r6).\nX = 1\n",
    "moved-symbol": "# As in bin/digitalis: CLOSE_HIDE.\nX = 1\n",
    "word": "# The keyboard is ours.\nX = 1\n",
    "aside": "# (as before)\nX = 1\n",
    "upstream-unlinked": "# Hyprland 0.54 does this alone.\nX = 1\n",
}
# file: (before, a change of comments, a change of code)
CHANGES = {
    "a.py": ('"""Old."""\n# one\nX = "# one"\n', '"""New."""\n\nX = "# one"  # two\n', '"""Old."""\n# one\nX = "# two"\n'),
    "help.py": ('"""Old."""\nprint(__doc__)\n', '"""Old."""\n# more\nprint(__doc__)\n', '"""New."""\nprint(__doc__)\n'),
    "a.sh": ("#!/bin/sh\n# one\ncat <<END\n# in the file\nEND\n", "#!/bin/sh\ncat <<END\n# in the file\nEND\n", "#!/bin/sh\n# one\ncat <<END\nEND\n"),
    "a.conf": ("# ── open ──\n# one\nbind = a\n", "# ── open ──\n\n# two\nbind = a\n", "# ── launch ──\n# one\nbind = a\n"),
    "a.css": ("/* one\n   two */\nb { c: d }\n", "/* three */\nb { c: d }\n", "/* one\n   two */\nb { c: e }\n"),
    "a.glsl": ('//! name "Rain"\n// one\nint a;\n', '//! name "Rain"\nint a;\n', '//! name "Snow"\n// one\nint a;\n'),
    "a.json": ('{"a": 1}\n', '{"a": 1}\n', '{"a": 2}\n'),
}
failed: list[str] = []


def check(what: str, ok: bool, more: object = "") -> None:
    if not ok:
        failed.append(what)
        print(f"FAIL {what} {more}")


def run(tree: Path, *cmd: str) -> tuple[int, str]:
    r = subprocess.run(cmd, cwd=tree, capture_output=True, text=True)
    return r.returncode, r.stdout + r.stderr


def main() -> int:
    check("nothing against a plain comment", not comments.check("x.py", FINE).findings, comments.check("x.py", FINE).findings)
    for kind, source in FAULTS.items():
        kinds = [f.kind for f in comments.check("x.py", source).findings]
        check(f"{kind} is found, and nothing else", kinds == [kind], kinds)
    long = '"""' + "Line.\n" * 30 + '"""\n'
    check("a help text can be long", not comments.check("x.py", long + "print(__doc__)\n").findings)

    with tempfile.TemporaryDirectory(prefix="dg-comments-") as d:
        tree = Path(d)
        (tree / "tools").mkdir()
        for name in ("comments.py", "same_code.py"):
            shutil.copy(REPO / "tools" / name, tree / "tools" / name)
        git = ("git", "-c", "user.name=test", "-c", "user.email=test", "-c", "commit.gpgsign=false")
        for name, (before, _comments, _code) in CHANGES.items():
            (tree / name).write_text(before)
        (tree / "old.py").write_text(FAULTS["history"])
        run(tree, "git", "init", "-q")
        run(tree, "git", "add", ".")
        rc, said = run(tree, *git, "commit", "-qm", "one")
        check("a repository to try it on", rc == 0, said)

        for name, (before, only_comments, other_code) in CHANGES.items():
            (tree / name).write_text(only_comments)
            rc, said = run(tree, "tools/same_code.py", "HEAD")
            check(f"{name}: a change of comments passes", (rc, said) == (0, ""), said)
            (tree / name).write_text(other_code)
            rc, said = run(tree, "tools/same_code.py", "HEAD")
            check(f"{name}: a change of code doesn't", (rc, said) == (1, f"{name}: the code differs\n"), said)
            (tree / name).write_text(before)
        (tree / "a.sh").unlink()
        check("a file that has gone is named", run(tree, "tools/same_code.py", "HEAD") == (1, "a.sh: gone\n"))
        (tree / "a.sh").write_text(CHANGES["a.sh"][0])

        check("no ratchet without its counts", run(tree, "tools/comments.py", "--ratchet")[0] == 1)
        run(tree, "tools/comments.py", "--lower")
        counts = json.loads((tree / "tools/comments.json").read_text())
        check("today's counts are kept", counts == {"old.py": {"history": 1}}, counts)
        check("and pass", run(tree, "tools/comments.py", "--ratchet") == (0, ""))
        (tree / "old.py").write_text(FAULTS["history"] + "\n" + FAULTS["history"])
        rc, said = run(tree, "tools/comments.py", "--ratchet")
        check("one more fails", rc == 1 and "old.py:1: history" in said, said)
        run(tree, "tools/comments.py", "--lower")
        check("--lower lets no count up", json.loads((tree / "tools/comments.json").read_text()) == counts)
        (tree / "old.py").write_text("X = 1\n")
        run(tree, "tools/comments.py", "--lower")
        check("and takes one down", json.loads((tree / "tools/comments.json").read_text()) == {})
    print(f"{len(failed)} failed" if failed else "comments and same code: ok")
    return bool(failed)


if __name__ == "__main__":
    sys.exit(main())
