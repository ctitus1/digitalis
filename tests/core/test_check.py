# long, covers: tools/check
"""tools/check on a made-up repository: what runs in each tier, and what a failure and a skipped test look like."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
root = Path(tempfile.mkdtemp(prefix="dg-check-"))
os.environ["XDG_CACHE_HOME"] = str(root / "cache")           # where the times of earlier runs are
GIT = ["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false"]


def put(path: str, text: str) -> None:
    (root / path).parent.mkdir(parents=True, exist_ok=True)
    (root / path).write_text(text)


def check(*args: str) -> tuple[int, dict]:
    done = subprocess.run([sys.executable, str(root / "tools/check"), "--json", *args], capture_output=True, text=True, stdin=subprocess.DEVNULL)
    return done.returncode, json.loads(done.stdout) if done.stdout.startswith("{") else {"said": done.stdout + done.stderr}


def ended(pid: str) -> bool:
    """Return whether it ends within 5 s: on a busy computer a killed process takes a moment to go."""
    end = time.monotonic() + 5
    while time.monotonic() < end:
        try:
            if Path(f"/proc/{pid}/stat").read_text().split()[2] == "Z":
                return True
        except (FileNotFoundError, ProcessLookupError):
            return True
        time.sleep(0.05)
    return False


def commit(what: str) -> None:
    for args in (["add", "-A"], ["commit", "-qm", what]):
        subprocess.run([*GIT, *args], check=True)


try:
    # The other checks need the real repository, so here they only say yes.
    put("tools/check", (REPO / "tools/check").read_text())
    for tool in ("tools/comments.py", "tools/docs/__main__.py", "palette/build.py", "widgets/wall/wall.py", "bin/digitalis", "bin/claude-statusline", "tools/dev"):
        put(tool, "")
    put("pyproject.toml", (REPO / "pyproject.toml").read_text())
    put("bin/prime-run", "#!/bin/sh\n")
    put("palette/digitalis.toml", "")
    put("lib/a.py", "A = 1\n")
    put("tests/one/test_short.py", "print('fine')\n")
    put("tests/one/test_long.py", "# long, covers: lib/a.py\nprint('a long one')\n")
    put("tests/two/test_skips.py", "print('  skipped: no such device')\n")
    subprocess.run(["git", "init", "-q", "-b", "main", str(root)], check=True)
    commit("start")
    subprocess.run([*GIT, "checkout", "-qb", "work"], check=True)

    # Quick: the short tests, and a skipped one is named.
    rc, said = check()
    assert (rc, said["ok"], said["tests"]) == (0, True, 2), said
    assert any("no such device" in x for x in said["skipped"]), said

    # A change that a long test covers, not committed and committed: quick names it, --changed runs it.
    put("lib/a.py", "A = 2\n")
    for _ in range(2):
        rc, said = check()
        assert said["long_tests_for_your_change"] == ["tests/one/test_long.py"], said
        rc, said = check("--changed")
        assert (rc, said["tests"], said["long_tests_for_your_change"]) == (0, 3, []), said
        commit("a change") if subprocess.run([*GIT, "diff", "--quiet"]).returncode else None
    assert check("--full")[1]["tests"] == 3
    assert check("one")[1]["tests"] == 2, "an area runs its long tests too"
    assert check("tests/one/test_short.py")[1]["tests"] == 1

    # A failure: exit 1, its last words, and the command that runs it alone.
    put("tests/one/test_bad.py", "raise SystemExit('the panel is empty')\n")
    rc, said = check()
    assert (rc, len(said["failed"])) == (1, 1), said
    assert "the panel is empty" in said["failed"][0]["said"] and said["failed"][0]["alone"] == "python3 tests/one/test_bad.py", said
    (root / "tests/one/test_bad.py").unlink()

    # What a test leaves running neither holds the check up nor stays.
    put("tests/one/test_leaves.py", "import subprocess, pathlib\np = subprocess.Popen(['sleep', '50'])\npathlib.Path('left').write_text(str(p.pid))\n")
    rc, said = check("tests/one/test_leaves.py")
    assert rc == 0 and said["seconds"] < 30, said
    assert ended((root / 'left').read_text()), "still there"
    (root / "tests/one/test_leaves.py").unlink()

    # A long test for a file that moved away would never run again, so that fails.
    put("tests/one/test_long.py", "# long, covers: lib/gone.py\n")
    rc, said = check()
    assert rc == 1 and "lib/gone.py" in said["failed"][0]["said"], said

    assert check("nowhere")[0] == 2
    assert check("one/test_short")[1]["tests"] == check("test_short")[1]["tests"] == 1, "a test by a part of its path"

    # One reason that stops several tests is one line, and what can be installed is one command.
    for n, lacks in (("a", "no such device"), ("b", "no such device"), ("c", "no peas (sudo apt install peas beans)"), ("d", "no beans (sudo apt install beans)")):
        put(f"tests/three/test_{n}.py", f"print('skipped: {lacks}')\n")
    done = subprocess.run([sys.executable, str(root / "tools/check"), "three"], capture_output=True, text=True, stdin=subprocess.DEVNULL)
    assert "2 tests: no such device (tests/three/test_a.py, tests/three/test_b.py)" in done.stdout, done.stdout
    assert re.search(r"^To run what can run here: sudo apt install .*peas beans", done.stdout, re.M), done.stdout
    assert done.stdout.rstrip().splitlines()[-1].startswith("1 failed, of "), done.stdout

    # The check that failed is shown, however much comes after it.
    put("tests/seven/test_wordy.py", "print('FAIL the one that matters')\nprint('a line of a log\\n' * 40)\nraise SystemExit(1)\n")
    done = subprocess.run([sys.executable, str(root / "tools/check"), "seven"], capture_output=True, text=True, stdin=subprocess.DEVNULL)
    assert "    FAIL the one that matters\n    … 25 more lines before these\n" in done.stdout, done.stdout

    # --list runs nothing, and counts the time of earlier runs.
    put("tests/one/test_long.py", "# long, covers: lib/a.py\n")
    put("tests/four/test_mark.py", "import pathlib, time\ntime.sleep(1)\npathlib.Path('ran').touch()\n")
    assert check("four")[0] == 0 and (root / "ran").exists()
    (root / "ran").unlink()
    rc, said = check("--list", "four")
    assert (rc, said["tests"], (root / "ran").exists()) == (0, ["tests/four/test_mark.py"], False) and said["seconds_each"]["tests/four/test_mark.py"] >= 1, said

    # One that the kernel kills for memory says so. If it passes alone, that is a pass with a remark.
    put("tests/five/test_killed.py", "import os\nos.kill(os.getpid(), 9)\n")
    rc, said = check("five")
    assert rc == 1 and "killed, probably for memory" in said["failed"][0]["said"], said
    put("tests/five/test_killed.py", "import os, pathlib\nif not (p := pathlib.Path('once')).exists():\n    p.touch()\n    os.kill(os.getpid(), 9)\n")
    rc, said = check("five", "--jobs", "1")
    assert rc == 0 and "was killed, probably for memory" in said["notes"][0], said

    # Stopped halfway, it says so, doesn't look like a pass, and leaves nothing running.
    put("tests/six/test_sleeps.py", "import os, pathlib, time\npathlib.Path('pid').write_text(str(os.getpid()))\ntime.sleep(60)\n")
    for args in (["six"], ["--json", "six"]):
        (root / "pid").unlink(missing_ok=True)
        proc = subprocess.Popen([sys.executable, str(root / "tools/check"), *args], stdout=subprocess.PIPE, text=True, stdin=subprocess.DEVNULL)
        end = time.monotonic() + 20
        while not ((root / "pid").exists() and (root / "pid").read_text()) and time.monotonic() < end:
            time.sleep(0.05)
        proc.terminate()
        out = proc.communicate(timeout=10)[0]
        assert proc.returncode == 143 and "Stopped before the end: " in out and "All passed" not in out, (proc.returncode, out)
        assert ended((root / 'pid').read_text()), "still there"
finally:
    shutil.rmtree(root, ignore_errors=True)
