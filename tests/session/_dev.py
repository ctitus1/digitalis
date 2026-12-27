"""What the two tests of `tools/dev` share: a home of its own, and the command run in it."""
import atexit
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
WINDOW = "python3 ~/digitalis/tests/session/_window.py"
failed: list[str] = []
_root = Path(tempfile.mkdtemp(prefix="digitalis-dev-"))
atexit.register(shutil.rmtree, _root, True)
home, work, out = _root / "home", _root / "work", _root / "out"
own = home / ".config/hypr/local.conf"
own.parent.mkdir(parents=True)
work.mkdir()
(home / ".local/share").mkdir(parents=True)
(home / ".local/share/fonts").symlink_to(Path.home() / ".local/share/fonts")      # the installed ones: they set the bar's widths


def check(what: str, ok: object, more: str = "") -> None:
    print(("ok   " if ok else "FAIL ") + what)
    if not ok:
        failed.append(what)
        print(more[-3000:])


def dev(*args: str) -> tuple[int, str]:
    env = {k: v for k, v in os.environ.items() if k not in ("DIGITALIS_REPO", "XDG_CACHE_HOME", "XDG_CONFIG_HOME", "XDG_DATA_HOME", "WAYLAND_DISPLAY")}
    done = subprocess.run([sys.executable, str(REPO / "tools/dev"), *args], env=env | {"HOME": str(home)}, cwd=work, capture_output=True, text=True)
    if "skipped: " in done.stdout + done.stderr:
        print(done.stdout + done.stderr)
        sys.exit(0)
    return done.returncode, done.stdout + done.stderr


def done() -> None:
    print(f"{len(failed)} failed" if failed else "all ok")
    sys.exit(1 if failed else 0)
