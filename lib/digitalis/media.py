"""What the bar shows as playing (`digitalis media`): its window, and the user's own player."""
from __future__ import annotations

import json
import time
from pathlib import Path

from .base import STATE_DIR, Fail, usage
from .proc import sh
from .hypr import dispatch, hypr_ipc, hyprctl

# The user's own panels and their parts (widgets/quick); not in the repository.
LOCAL_PANEL = STATE_DIR / "quick.local.py"


# playerctl's fields end in a unit separator and its records in a record separator, because titles
# from web pages can hold tabs and newlines.
FIELD, RECORD = "\x1f", "\x1e"


def player_format(*fields: str) -> str:
    return FIELD.join(f"{{{{{f}}}}}" for f in fields) + RECORD


def player_records(buf: bytes) -> tuple[list[list[str]], bytes]:
    """Split playerctl's output into its whole records, each a list of fields, and the rest.

    An empty line, which stands for no player, becomes [""].
    """
    out, end = [], f"{RECORD}\n".encode()
    while buf:
        if buf.startswith(b"\n"):
            out.append([""])
            buf = buf[1:]
            continue
        line, found, rest = buf.partition(end)
        if not found:
            break
        out.append(line.decode(errors="replace").split(FIELD))
        buf = rest
    return out, buf


def media_window(raise_first: bool = False) -> dict | None:
    """Return the window that plays what the bar shows, or None.

    D-Bus names the player's process, and one of its parents has the window: for a player in a
    terminal, that terminal. Of several windows, take the one whose title has the track, or the one
    focused last (common/mediawin.py). The panels do the same in their own process.

    Args:
        raise_first: Have the player raise itself, so that a browser shows the tab. Takes 0.25 s.
    """
    r = sh("playerctl", "metadata", "--format", player_format("playerInstance", "title", "artist"), capture=True)
    said = player_records(r.stdout.encode())[0] if r and r.returncode == 0 else []
    if not said or len(said[0]) != 3 or not said[0][0]:
        return None
    inst, title, artist = said[0]
    bus = ("--user", f"org.mpris.MediaPlayer2.{inst}", "/org/mpris/MediaPlayer2", "org.mpris.MediaPlayer2")
    if raise_first:
        cr = sh("busctl", "get-property", *bus, "CanRaise", capture=True)
        if cr and cr.stdout.strip() == "b true":
            sh("busctl", "call", *bus, "Raise")
            time.sleep(0.25)                         # until the tab is in front and the title has changed
    try:
        clients = [c for c in json.loads(hypr_ipc("j/clients")) if c.get("mapped", True)]
    except (OSError, ValueError):
        return None
    by_pid: dict[int, list] = {}
    for c in clients:
        by_pid.setdefault(c["pid"], []).append(c)
    q = sh("busctl", "--user", "call", "org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
           "GetConnectionUnixProcessID", "s", f"org.mpris.MediaPlayer2.{inst}", capture=True)
    wins = []
    try:
        pid = int(q.stdout.split()[1])
        while pid > 1 and pid not in by_pid:
            pid = int(Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[1])   # its parent
        wins = by_pid.get(pid, [])
    except (AttributeError, IndexError, ValueError, OSError):
        pass
    if not wins:                                     # no process to follow: look for the player's name
        name = inst.split(".")[0].lower()
        wins = [c for c in clients if name and name in c["class"].lower()]
    if not wins:
        return None
    from common import mediawin
    return mediawin.pick(wins, title, artist, inst)


def own_player() -> str:
    """Return the user's own music player, a command, or "".

    It is MediaLocal.player in quick.local.py. This parses the file and doesn't run it.
    """
    import ast
    try:
        tree = ast.parse(LOCAL_PANEL.read_text())
    except (OSError, SyntaxError, ValueError):
        return ""
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name == "MediaLocal":
            for st in node.body:
                if not isinstance(st, ast.Assign):
                    continue
                for t in st.targets:                    # player = "…", or player, player_name = "…", "…"
                    pairs = (zip(t.elts, st.value.elts) if isinstance(t, ast.Tuple) and isinstance(st.value, ast.Tuple)
                             else [(t, st.value)])
                    for name, value in pairs:
                        if (isinstance(name, ast.Name) and name.id == "player" and isinstance(value, ast.Constant)
                                and isinstance(value.value, str)):
                            return value.value.strip()
    return ""


def cmd_media(args: list[str]) -> None:
    """Handle `digitalis media focus`: go to the window that is playing, on any workspace.

    If nothing plays or is paused, start the user's own player (own_player).
    """
    if args not in ([], ["focus"], ["focus", "--dry-run"]):
        usage("media")
    c = media_window(raise_first="--dry-run" not in args)
    if c is None:
        st = sh("playerctl", "status", capture=True)
        own = own_player()
        if own and not (st and st.returncode == 0 and st.stdout.strip() in ("Playing", "Paused")):
            if "--dry-run" in args:
                print("start", own)
            else:
                dispatch("exec", own)       # through Hyprland, for the session's environment
            return
        playing = bool(st and st.returncode == 0 and st.stdout.strip() in ("Playing", "Paused"))
        raise Fail("What's playing has no window that Digitalis can find." if playing else
                   "playerctl is missing or didn't answer, so there's no telling what is playing." if st is None else
                   "Nothing is playing, so there's no window to go to.")
    if "--dry-run" in args:
        print(c["address"], c["workspace"]["name"], c["title"])
        return
    hyprctl("dispatch", "focuswindow", f"address:{c['address']}")
