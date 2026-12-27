"""The Git checkout that the desktop runs from: which files in it are edited, and where such a change belongs."""
from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path
from typing import NamedTuple

from .base import HOME, REPO

# Where a change of someone's own goes, so that no update touches it: (how the file's path begins,
# their own file). The first that fits counts. docs/reference/files.md#your-own-files lists them.
OWN_PLACES = (
    ("config/hypr/", "~/.config/hypr/local.conf"),
    ("templates/hyprland-colors.conf", "~/.config/hypr/local.conf"),
    ("templates/ghostty", "~/.config/ghostty/local"),
    ("templates/kitty.conf", "~/.config/kitty/kitty.local.conf"),
    ("templates/mako", "~/.config/mako/local"),
    ("templates/waybar-config.jsonc", "~/.config/digitalis/bar.local.json"),
    ("templates/", "~/.config/digitalis/templates/"),
    ("config/zsh/", "~/.zshrc.local"),
    ("lib/digitalis/menus.py", "~/.config/digitalis/menu.local.json"),
    ("widgets/quick/", "~/.config/digitalis/quick.local.py"),
    ("widgets/wall/looks/", "~/.config/digitalis/wall/looks/*.glsl"),
)


class Edit(NamedTuple):
    """A file of the checkout that differs from the last commit."""
    file: str           # from the checkout's top
    own: str            # where such a change belongs, or ""


def checkout() -> Path:
    """Return the checkout that the desktop runs from.

    It is the one that the `digitalis` command leads to, else this one.
    """
    link = (HOME / ".local/bin/digitalis").resolve()
    return link.parents[1] if link.name in ("dg", "digitalis") and link.is_file() else REPO


def own_place(file: str) -> str:
    """Return the user's own file for a change in a file of the checkout, or ""."""
    return next((own for start, own in OWN_PLACES if file.startswith(start)), "")


def git(tree: Path, *args: str, timeout: float | None = 60, env: dict | None = None) -> subprocess.CompletedProcess:
    """Run git on a checkout. It never waits for a user name or a password.

    OSError means that there is no git, and subprocess.TimeoutExpired that it took too long.
    """
    clean = {k: v for k, v in os.environ.items() if not k.startswith("GIT_") or k.startswith(("GIT_SSH", "GIT_SSL", "GIT_CONFIG"))}
    clean |= {"LC_ALL": "C", "GIT_TERMINAL_PROMPT": "0", "GIT_EDITOR": "true", **(env or {})}
    return subprocess.run(["git", "-C", str(tree), *args], env=clean, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                          errors="surrogateescape", timeout=timeout)


def version(text: str) -> str:
    """Return the newest version that a CHANGELOG.md names, such as 0.3.0, or ""."""
    found = re.search(r"^## \[(\d[^\]]*)\]", text, re.M)
    return found[1] if found else ""


def commit(tree: Path) -> str:
    """Return the commit that a checkout stands on, or "" if git can't say."""
    try:
        return git(tree, "rev-parse", "--short=9", "HEAD", timeout=5).stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        return ""


def edits(tree: Path) -> list[Edit]:
    """Return the tracked files that are edited. [] also if this is no checkout or git isn't there."""
    try:
        # Without the lock, this can't get in the way of a commit that runs at the same time.
        said = git(tree, "--no-optional-locks", "diff", "--name-only", "--no-renames", "-z", "HEAD", "--", timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return []
    return [Edit(f, own_place(f)) for f in said.stdout.split("\0") if f] if said.returncode == 0 else []


def named(files: list[Edit]) -> list[str]:
    """Return a line for each file, with the user's own one beside it."""
    wide = max((len(e.file) for e in files), default=0)
    return [f"{e.file:<{wide}}   your own lines go in {e.own}" if e.own else e.file for e in files]
