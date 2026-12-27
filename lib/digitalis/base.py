"""The paths, and what most modules need: failures, usage errors, files written whole."""
from __future__ import annotations

import math
import os
import re
import sys
from pathlib import Path

TYPE_CHECKING = False       # not from typing, whose import takes 1.5 ms
if TYPE_CHECKING:
    from typing import NoReturn

# The XDG base directory rules count an empty variable as unset. Drop it, or this process and all
# that it starts would write to ./digitalis.
for _v in ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_STATE_HOME", "XDG_CACHE_HOME"):
    if os.environ.get(_v) == "":
        del os.environ[_v]
HOME = Path.home()
REPO = Path(os.environ.get("DIGITALIS_REPO", Path(__file__).resolve().parents[2]))
CONF = Path(os.environ.get("XDG_CONFIG_HOME", HOME / ".config"))
STATE_DIR = CONF / "digitalis"
CURRENT = STATE_DIR / "current"
# $XDG_RUNTIME_DIR/digitalis. Without it (a broken session), a private folder in the user's
# cache: another user could create a name in /tmp first. Keep in step with runtime_dir in
# widgets/common/env.py.
RUN = (Path(os.environ["XDG_RUNTIME_DIR"]) / "digitalis" if os.path.isdir(os.environ.get("XDG_RUNTIME_DIR", ""))
       else Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "digitalis" / "run")
WELCOME = RUN / "welcome"                # the number of the first login's card, while it is up
TEMPLATES = REPO / "templates"
SELF = str(Path(__file__).resolve().parents[2] / "bin" / "digitalis")

sys.path.insert(0, str(REPO / "widgets"))         # for `from common import ...`


def hw():
    """Return widgets/common/hw.py. It reads GPUs, power, backlight and sensors from sysfs only."""
    from common import hw as mod      # late: most commands never need it
    return mod


class Fail(Exception):
    """A failure to tell the user without a traceback. cli.main prints it and exits with `status`.

    The first line says what is the case, and a panel can show it alone. Lines of help follow,
    indented by two spaces.
    """
    status = 1


class NoSuch(Fail):
    """A word that names nothing that exists. Exit status 2, as for arguments that make no sense."""
    status = 2


def near(word: str, names) -> str:
    """Return " Did you mean sodium?" for a word that is nearly one of the names, else "".

    names: a list, or a dict from what someone might write to what the command takes.
    """
    from difflib import get_close_matches            # late: only for a mistake
    takes = {str(k).lower(): str(v) for k, v in (names.items() if isinstance(names, dict) else ((n, n) for n in names))}
    hit = get_close_matches(word.strip().lower(), takes, 1, 0.75)
    return f" Did you mean {takes[hit[0]]}?" if hit else ""


def usage(form: str, note: str = "") -> NoReturn:
    """Print how a command is written and exit with status 2. Call it before anything is changed.

    `form` is how its forms in commands.py begin: "zones", "wall playlist add". The note says what
    was wrong.
    """
    from .commands import usage_text        # late: a key press never needs the table
    print(usage_text(form, note), file=sys.stderr)
    sys.exit(2)


def point(text: str) -> str:
    """Return 1.25 for 1,25, which is what many keypads type. Any other text stays as it is."""
    return re.sub(r"^([+-]?\d*),(\d+)$", r"\1.\2", text)


def number(args: list[str], i: int = 0) -> float | None:
    """Return args[i] as a finite number, or None if it is missing, no number, inf or nan."""
    try:
        v = float(point(args[i]))
    except (IndexError, ValueError):
        return None
    return v if math.isfinite(v) else None


def write_atomic(path: Path, text: str, mode: int | None = None) -> bool:
    """Replace a file in one step, so that no reader sees half of it. Return whether it was written.

    A file that has this text already isn't touched, because Hyprland and Waybar reload after a
    write. The temporary file has this process's ID in its name, so that two writers can't share it.
    """
    try:
        if path.read_text() == text:
            return False
    except (OSError, ValueError):
        pass
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.dgtmp")
    try:
        tmp.write_text(text)
        if mode is not None:
            os.chmod(tmp, mode)
        tmp.replace(path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    return True


def backup_once(path: Path) -> None:
    """Copy the user's file to NAME.pre-digitalis before the first write over it.

    A link of the user's, such as a dotfiles manager's, is kept as a link. Not copied: a link into
    the repository or STATE_DIR, a file with DIGITALIS in its first 400 characters, and anything
    under CURRENT. A failure is ignored.
    """
    if path.is_relative_to(CURRENT):
        return
    bak = path.with_name(path.name + ".pre-digitalis")
    try:
        if bak.exists() or bak.is_symlink():
            return
        if path.is_symlink():
            target = path.resolve()
            if not (target.is_relative_to(REPO.resolve()) or target.is_relative_to(STATE_DIR.resolve())):
                os.symlink(os.readlink(path), bak)
        elif path.is_file() and "DIGITALIS" not in path.read_text(errors="ignore")[:400]:
            import shutil      # late: 2 ms, and most commands never need it
            shutil.copy2(path, bak)
    except (OSError, ValueError):
        pass


def on_ac() -> bool:
    """Return whether the computer runs on mains power. One without a battery always does."""
    return hw().on_ac()
