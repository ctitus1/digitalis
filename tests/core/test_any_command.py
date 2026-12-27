"""`digitalis` with odd arguments, and beside a damaged file: it ends in time, in plain words, with the status 0, 1 or 2.

Commands change what they are named after. So this starts itself again in a bubblewrap without devices, buses, network or other
processes, where only a throwaway home can be written. A Hyprland that answers is made up.

    python3 tests/core/test_any_command.py SEED [TIMES]     other arguments and damage, or that many times as much
"""
from __future__ import annotations

import contextlib
import json
import os
import random
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
import traceback
from pathlib import Path

from _any import ODD, REPO, Check, main, spoilt

IN = "ANY_COMMAND_HOME"
LATE_S = 20             # for one command. The slowest takes 1 s on a quiet machine
if IN not in os.environ:
    if not shutil.which("bwrap"):
        print("skipped: bwrap isn't here (sudo apt install bubblewrap)")
        sys.exit(0)
    with tempfile.TemporaryDirectory(prefix="dg-any-command-") as own:
        os.makedirs(f"{own}/home")
        os.makedirs(f"{own}/run/hypr/any")
        env = {"PATH": "/usr/bin:/bin", "HOME": f"{own}/home", "XDG_RUNTIME_DIR": f"{own}/run", "LANG": "C.UTF-8", "HYPRLAND_INSTANCE_SIGNATURE": "any", IN: own,
               "DIGITALIS_RELAYED": "1"}      # or the made-up Hyprland is asked to run the command
        sys.exit(subprocess.run(["bwrap", "--ro-bind", "/", "/", "--dev", "/dev", "--proc", "/proc", "--tmpfs", "/run", "--tmpfs", "/tmp", "--bind", own, own, "--unshare-all",
                                 "--die-with-parent", "--clearenv", *(x for k, v in env.items() for x in ("--setenv", k, v)), "--chdir", str(REPO),
                                 sys.executable, "-B", *sys.argv]).returncode)
BOX, HOME = Path(os.environ[IN]), Path.home()
assert HOME.parent == BOX and not Path("/run/dbus").exists() and not Path("/run/user").exists(), "not in the sealed place"
sys.path.insert(0, str(REPO / "lib"))
from digitalis import cli, commands, theme, wall  # noqa: E402, F401  loaded once, and not by each command

SCREENS = [{"id": i, "name": n, "description": f"{n} screen", "make": "Acme", "model": n, "width": 2560, "height": 1600, "refreshRate": 60.0, "x": 2048 * i, "y": 0, "scale": 1.25,
            "activeWorkspace": {"id": i + 1, "name": str(i + 1)}, "specialWorkspace": {"id": 0, "name": ""}, "reserved": [0, 0, 0, 0], "transform": 0, "focused": not i, "dpmsStatus": True,
            "disabled": False, "mirrorOf": "none", "availableModes": ["2560x1600@60.00Hz"]} for i, n in enumerate(("eDP-1", "HDMI-A-1"))]
WINDOW = {"address": "0xa1", "mapped": True, "hidden": False, "at": [0, 0], "size": [800, 600], "workspace": {"id": 1, "name": "1"}, "floating": False, "monitor": 0, "class": "kitty",
          "title": "<b> & \u202e", "initialClass": "kitty", "initialTitle": "", "pid": 4, "xwayland": False, "pinned": False, "fullscreen": 0, "grouped": [], "focusHistoryID": 0}
SAYS = {"monitors all": SCREENS, "monitors": SCREENS, "clients": [WINDOW], "activewindow": WINDOW, "activeworkspace": {"id": 1, "name": "1", "windows": 1},
        "workspaces": [{"id": 1, "name": "1", "windows": 1, "monitor": "eDP-1", "monitorID": 0, "lastwindow": "0xa1"}], "devices": {"keyboards": []}, "binds": [], "configerrors": [""], "version": {"tag": "v0.53.3", "version": "0.53.3"}}


def answer(request: str) -> str:
    flags, _, what = request.strip().rpartition("/") if "/" in request.split(" ", 1)[0] else ("", "", request.strip())
    return json.dumps(SAYS.get(what, {"int": 0, "set": True} if what.startswith("getoption") else {})) if "j" in flags else "ok"


def hyprland(at: socket.socket) -> None:
    while True:
        conn, _ = at.accept()
        with contextlib.suppress(OSError), conn:
            conn.settimeout(1)
            conn.sendall("\n\n\n".join(map(answer, conn.recv(1 << 16).decode(errors="replace").removeprefix("[[BATCH]]").split(";"))).encode())


# What runs until it is ended, waits for somebody, or belongs to a session.
STAY = set("session idle drift auth modal osd waybar peek thaw zones overview bootseq update lock sleep power menu menus win launcher emoji clip keys llm quick hud shot close agent docs".split())
RUN = [c for c in cli.COMMANDS if c not in STAY]
WORDS = {c: sorted({w for u in commands.USES if u.command == c for w in re.findall(r"[a-z][a-z0-9-]+|--[a-z]+", u.args)}) for c in RUN}
TYPED = ["1920x1080", "HDMI-A-1", "eDP-1", "1.5", "0x0", "a=b", "rain", "layers", "x.y=1", "video:a", "@5", "+5", "-5%", "50%", "\udcff",
         *(x.replace("\ud83c", "\udcff") for x in ODD if isinstance(x, str) and "\0" not in x)]       # an argument that isn't UTF-8 comes as \udcff
FILES = {
    ".config/digitalis/state.json": {"mode": "orange", "wall": "feed", "wall_feed": {"clip": "a", "look": "glyph", "params": {"glyph": {"density": 1}}, "layers": ["rain"]}, "kbd": "flow",
                                     "display": {"mode": "extend", "res": "", "scale": "", "screens": {"HDMI-A-1 screen": {"as": "extend", "at": "0x0"}}}, "idle": {"lock": "5m"}},
    ".config/digitalis/themes.json": {"hue": 200, "rainbow": 5, "saved": {"dusk": {"hue": 5, "ground": 3, "strength": 5}}},
    ".config/digitalis/bar.local.json": {"clock": {"time": "%H"}, "custom/a": {"exec": "x"}}, ".config/digitalis/menu.local.json": [{"label": "a", "do": [["spawn", "x"]]}],
    ".config/digitalis/wall/reels/night.json": {"name": "Night", "items": [{"kind": "scene", "scene": "rain", "dur": 5}, {"kind": "feed", "clip": "a", "layers": ["rain"]}]},
    ".local/share/digitalis/wall/library.json": {"version": 1, "models": {}, "ignored": [], "clips": {"a": {
        "name": "A", "state": "ready", "src": "/usr/bin/env", "look": "glyph", "used": 5, "probe": {"codec": "h264", "w": 1, "h": 1, "fps": 30, "dur": 5}}}},
    ".config/mako/local": "anchor=top-right\n[urgency=low]\nborder-size=1\n",
    ".config/hypr/local.conf": "$x = y\nsource = ~/a.conf\nbindd = SUPER, T, x, exec, y\nunbind = SUPER, T\nmonitor = eDP-1, preferred, auto, 1\n",
    ".config/digitalis/templates/manifest.toml": '[[t]]\nsrc = "a"\nout = "~/a.conf"\n',
    ".config/digitalis/quick.local.py": "from panels.base import Panel\nclass MediaLocal:\n    player = 'x'\n",
    ".config/digitalis/wall/looks/mine.glsl": "//! look mine\n//! role scene\n//! param a float 0 1 0.5\n//! pass p screen\nvoid main(){}\n"}
BESIDE = [x.split() for x in ("status", "doctor", "doctor --json", "theme list", "theme next", "theme reload", "render", "wall list", "wall status", "wall playlist", "wall video", "wall rain", "wall check",
                              "wall playlist night", "wall layers", "wall effect", "wall cycle", "display", "display json", "display extend", "idle", "fx crt", "perf", "gaps", "kbd status",
                              "gpus", "waybar mode", "waybar perf", "waybar kbd", "waybar claude", "waybar screens")]


class Broke(Exception):
    """What a command did wrong. `at` tells one fault from another."""

    def __init__(self, at: str, said: str) -> None:
        super().__init__(said)
        self.at = at


def run(argv: list[str]) -> tuple[int, str]:
    """Run one command in a fork of this process. Return its status and what it said."""
    said = BOX / "said"
    pid = os.fork()
    if not pid:
        rc = 99
        try:
            os.setsid()
            os.dup2(os.open(os.devnull, os.O_RDONLY), 0)
            out = os.open(said, os.O_WRONLY | os.O_CREAT | os.O_TRUNC)
            os.dup2(out, 1), os.dup2(out, 2)
            sys.stdout, sys.stderr = os.fdopen(1, "w"), os.fdopen(2, "w", buffering=1)
            for name, module in list(sys.modules.items()):
                if name.startswith("digitalis") and "spawn" in vars(module):
                    module.spawn = lambda *_a, **_k: True             # nothing stays behind
            try:
                rc = cli.main(argv) or 0
            except SystemExit as e:
                rc = e.code if isinstance(e.code, int) else int(e.code is not None)
            except BaseException:                                     # noqa: BLE001
                traceback.print_exc()
            sys.stdout.flush(), sys.stderr.flush()
        finally:
            os._exit(rc)
    end = time.monotonic() + LATE_S
    while time.monotonic() < end:
        got, status = os.waitpid(pid, os.WNOHANG)
        if got:
            return os.waitstatus_to_exitcode(status), said.read_text(errors="replace")
        time.sleep(0.002)
    os.killpg(pid, signal.SIGKILL)
    os.waitpid(pid, 0)
    raise Broke(f"{argv[0]} doesn't end", said.read_text(errors="replace")[-300:])


def fresh() -> None:
    shutil.rmtree(HOME, True)
    shutil.copytree(BOX / "used", HOME, symlinks=True)


def judge(argv: list[str]) -> None:
    rc, said = run(argv)
    if "Traceback" in said:
        lines = [f"{f}:{n}" for f, n in re.findall(r'File "([^"]+)", line (\d+)', said) if str(REPO) in f and "/tests/" not in f]
        last = said.strip().splitlines()[-1]
        raise Broke(f"{last.split(':')[0]} at {lines[-1].rpartition('/')[2] if lines else '?'}", last)
    if rc not in (0, 1, 2) or rc and (not said.strip() or "[Errno" in said):
        raise Broke(f"{argv[0]}: status {rc}, not in plain words", said[-300:])


def arguments(R: random.Random) -> list[str]:
    command = R.choice([*RUN, "help", "-h", "xyz", ""])
    return [command, *(str(R.choice(R.choice((WORDS.get(command) or TYPED, TYPED, ["0", "-1", "1e999", "9" * 40])))) for _ in range(R.randint(0, 4)))]


def typed(argv: list[str]) -> None:
    if argv:                    # none left, while it is made smaller
        fresh()
        judge(argv)


def damaged(R: random.Random) -> tuple:
    name = R.choice(list(FILES))
    right = FILES[name]
    return R.choice(BESIDE), name, spoilt(R, right if isinstance(right, str) else json.dumps(right))


def beside(case: tuple) -> None:
    argv, damaged_one, data = case
    if argv not in BESIDE or damaged_one not in FILES:       # while it is made smaller
        return
    fresh()
    for name in {damaged_one, *(f for f in FILES if "wall" in f or "state" in f)}:
        what = data if name == damaged_one else FILES[name]
        (HOME / name).parent.mkdir(parents=True, exist_ok=True)
        (HOME / name).write_bytes(what if isinstance(what, bytes) else what.encode() if isinstance(FILES[name], str) and isinstance(what, str) else json.dumps(what).encode())
    judge(argv)


if __name__ == "__main__":
    at = socket.socket(socket.AF_UNIX)
    at.bind(f"{BOX}/run/hypr/any/.socket.sock")
    at.listen(50)
    if not os.fork():           # not a thread, because run() forks
        hyprland(at)
    run(["theme", "orange"])                                         # the desktop has been in use once
    shutil.copytree(HOME, BOX / "used", symlinks=True)
    sys.exit(main({"arguments": Check(arguments, typed, 30), "damaged files": Check(damaged, beside, 20)}))
