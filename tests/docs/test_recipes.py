#!/usr/bin/env python3
# long, covers: docs/develop/recipes.md lib/digitalis/ widgets/ templates/ config/hypr/ tools/
"""Every recipe of docs/develop/recipes.md, made in a copy of the repository: the pages fill, the checks pass and the new thing works."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
PAGE = REPO / "docs/develop/recipes.md"
PICTURES = (".png", ".jpg", ".otf", ".ttf")
BLOCK = re.compile(r"^(In|Save as) `([^`]+)`:\n\n```\w+\n(.*?)^```$", re.M | re.S)
failed: list[str] = []


def check(what: str, ok: bool, more: str = "") -> None:
    if not ok:
        failed.append(what)
        print(f"FAIL {what}\n{more[-3000:]}")


def recipes() -> dict[str, list[tuple[str, str, str]]]:
    """Return the blocks (In or Save as, file, text) of each recipe by its heading."""
    parts = re.split(r"^## (Add .+)$", PAGE.read_text().partition("## How the recipes")[0], flags=re.M)
    return {title: BLOCK.findall(body) for title, body in zip(parts[1::2], parts[2::2], strict=True)}


def copy(to: Path) -> None:
    """Copy the repository as it is here, with empty files for the pictures no recipe draws with."""
    names = subprocess.run(["git", "-C", str(REPO), "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
                           capture_output=True, text=True, check=True).stdout.split("\0")
    for name in filter(None, names):
        if (REPO / name).is_file():
            (to / name).parent.mkdir(parents=True, exist_ok=True)
            if name.endswith(PICTURES) and "looks/lib" not in name:
                (to / name).touch()
            else:
                shutil.copy(REPO / name, to / name)


def change(tree: Path, how: str, name: str, block: str) -> str:
    """Make one block's change. Return what is wrong with it, "" if nothing is."""
    path = tree / name
    if how == "Save as":
        if path.exists():
            return f"{PAGE.relative_to(REPO)} makes {name}, which exists already. Give the recipe another name"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(block)
        return ""
    text = path.read_text()
    for hunk in block.split("@@\n"):
        lines = hunk.splitlines()
        old = "".join(line[1:] + "\n" for line in lines if not line.startswith("+"))
        new = "".join(line[1:] + "\n" for line in lines if not line.startswith("-"))
        if text.count("\n" + old) != 1:
            return (f"{PAGE.relative_to(REPO)} shows these lines of {name}, which has them {text.count(chr(10) + old)} times, not once.\n"
                    f"If they have changed, put them into the recipe as they are now:\n{old}")
        text = text.replace("\n" + old, "\n" + new)
    path.write_text(text)
    return ""


def world(home: Path) -> dict[str, str]:
    """Return an environment with folders of its own and no desktop."""
    env = {k: v for k, v in os.environ.items()
           if k not in ("DIGITALIS_REPO", "HYPRLAND_INSTANCE_SIGNATURE", "WAYLAND_DISPLAY", "DISPLAY", "DBUS_SESSION_BUS_ADDRESS")}
    for k, d in (("HOME", ""), ("XDG_CONFIG_HOME", ".config"), ("XDG_DATA_HOME", ".local/share"), ("XDG_CACHE_HOME", ".cache"),
                 ("XDG_STATE_HOME", ".local/state"), ("XDG_RUNTIME_DIR", "run")):
        (home / d).mkdir(parents=True, exist_ok=True)
        env[k] = str(home / d)
    return env


def run(tree: Path, env: dict, *cmd: str, secs: float = 60) -> tuple[int, str]:
    r = subprocess.run(cmd, cwd=tree, env=env, capture_output=True, text=True, timeout=secs)
    return r.returncode, r.stdout + r.stderr


SPAN = r"(\d+ days? )?\d+ (h|min)( \d\d min)?"

# Each proof is a program run in the changed copy, and what it has to print.
RIG = "import sys; sys.path[:0] = ['tests/quick', 'tests/core']; "
PROOFS = {
    "Add a command": (["bin/digitalis", "uptime"], SPAN),
    "Add a shortcut": ([sys.executable, "tools/docs", "json", "keys", "Super+Alt+U"], "How long the computer has been on"),
    "Add a reading": (["bin/digitalis", "waybar", "uptime"], rf'"text": ".*UP.* {SPAN}"'),
    "Add a panel": ([sys.executable, "-c", RIG + """
from _rig import App, panels, spin, world
world()
p = panels("registry").PANELS["uptime"](App())
p.refresh()
assert spin(lambda: p.release.get_label() not in ("", "—"))
print(p.last_sub, p.release.get_label())"""], rf"{SPAN} {re.escape(os.uname().release)}"),
    "Add a switch to a panel": ([sys.executable, "-c", RIG + """
import os, pathlib
from _rig import App, panels, world
world()
state = pathlib.Path(os.environ["XDG_CONFIG_HOME"], "digitalis/state.json")
state.parent.mkdir()
p = panels("registry").PANELS["display"](App())
for on in ("false", "true"):
    state.write_text('{"zones": %s}' % on)
    p.refresh()
    print(p.zones.get_active())"""], r"False\s+True"),
    "Add a menu row": ([sys.executable, "-c", RIG + """
from _sandbox import digitalis, sandbox
sandbox()
print([r for r in digitalis().menu_control()["rows"] if r["label"] == "System panel"])"""], r"\['digitalis', 'quick', 'system'\]"),
    "Add a wallpaper effect": (["bin/digitalis", "wall", "list", "effects"], "duotone.*Duotone(?!.*broken)"),
    "Add a scene": (["bin/digitalis", "wall", "list", "--json"], '"tide"'),
    "Add a template": ([sys.executable, "-c", RIG + """
from _sandbox import digitalis, sandbox
sandbox()
dg = digitalis()
dg.render_all("green", apply=False)
print((dg.CURRENT / "zathurarc").read_text())"""], 'default-bg "#[0-9a-f]{6}"'),
    "Add a setting": (["sh", "-c", "bin/digitalis uptime off && bin/digitalis status"], '"uptime": false'),
    "Add a service": ([sys.executable, "-c", """
import os, pathlib, socket, subprocess, sys, time
sock = pathlib.Path(os.environ["XDG_RUNTIME_DIR"]) / "digitalis/uptime.sock"
p = subprocess.Popen([sys.executable, "widgets/uptime/uptime.py"])
end = time.monotonic() + 10
while time.monotonic() < end and not sock.exists():
    time.sleep(0.02)
with socket.socket(socket.AF_UNIX) as s:
    s.connect(str(sock))
    s.sendall(b"ping")
    print(s.recv(99).decode())
p.terminate()
print("ended", p.wait(5), sock.exists(), sock.with_suffix(".pid").exists())"""], r'"ok": true}\s+ended 0 False False'),
}
# A test of the repository that has to pass with the change.
TESTS = {"Add a command": "core/test_usage.py", "Add a shortcut": "windows/test_binds_read.py",
         "Add a reading": "quick/test_bar_room.py", "Add a panel": "quick/test_local.py", "Add a switch to a panel": "quick/test_controls.py",
         "Add a menu row": "core/test_menus.py", "Add a wallpaper effect": "wall/test_lookmeta.py", "Add a scene": "wall/test_names.py",
         "Add a template": "core/test_render.py", "Add a setting": "core/test_state.py", "Add a service": "core/test_protocol.py"}


def picture(tree: Path, env: dict, item: dict) -> None:
    """The wallpaper draws the item, where there is a display to get OpenGL from. Its colours are the copy's own."""
    display = os.environ.get("WAYLAND_DISPLAY")
    if not display:
        print("no Wayland display: the shaders weren't drawn")
        return
    env = {**env, "WAYLAND_DISPLAY": str(Path(os.environ["XDG_RUNTIME_DIR"]) / display)}
    png = Path(env["HOME"]) / "picture.png"
    rc, said = run(tree, env, sys.executable, "widgets/wall/wall.py", "--item", json.dumps(item), "--render", str(png),
                   "--size", "640x400", "--time", "12", "--mode", "orange", "--no-audio", "--fake-audio", "kicks")
    if not png.exists():
        check(f"{item} is drawn", False, f"exit {rc}\n{said}")
        return
    from PIL import Image
    colours = Image.open(png).convert("RGB").getcolors(1 << 24)
    check(f"{item} isn't blank", len(colours) > 50 and "can't be drawn" not in said, f"{len(colours)} colours\n{said}")


def recipe(title: str, blocks: list[tuple[str, str, str]]) -> None:
    with tempfile.TemporaryDirectory(prefix="dg-recipe-") as d:
        tree, env = Path(d) / "repo", world(Path(d) / "home")
        copy(tree)
        for how, name, block in blocks:
            if wrong := change(tree, how, name, block):
                check(title, False, wrong)
                return
        docs = [sys.executable, "tools/docs"]
        rc, said = run(tree, env, *docs, "write")
        check(f"{title}: the pages fill", rc == 0, said)
        rc, said = run(tree, env, *docs, "check")
        check(f"{title}: the docs check passes", rc == 0, said)
        changed = [name for _how, name, _block in blocks if name.endswith(".py")]
        if changed and shutil.which("ruff"):
            rc, said = run(tree, {**env, "PATH": os.environ["PATH"]}, "ruff", "check", "--no-cache", *changed)
            check(f"{title}: ruff has nothing to say", rc == 0, said)
        command, wanted = PROOFS[title]
        rc, said = run(tree, env, *command)
        check(f"{title}: it works", rc == 0 and re.search(wanted, said) is not None, f"exit {rc}, wanted {wanted}\n{said}")
        rc, said = run(tree, env, sys.executable, f"tests/{TESTS[title]}")
        check(f"{title}: {TESTS[title]} passes", rc == 0, said)
        if title == "Add a scene":
            picture(tree, env, {"kind": "scene", "scene": "tide"})


def main() -> int:
    found = recipes()
    only = sys.argv[1:]
    check("every recipe has a proof", set(found) == set(PROOFS) == set(TESTS), f"{set(found) ^ set(PROOFS)}")
    body = PAGE.read_text().partition("## How the recipes")[0]
    check("every block says which file it is for", len(re.findall(r"^```(diff|python|glsl|sh)$", body, re.M)) - 1 == sum(map(len, found.values())))
    todo = [(title, blocks) for title, blocks in found.items() if title in PROOFS and (not only or any(w in title for w in only))]
    with ThreadPoolExecutor(max(1, min(4, (os.cpu_count() or 4) // 4))) as pool:         # each has a copy of its own
        list(pool.map(lambda one: recipe(*one), todo))
    print(f"{len(failed)} failed" if failed else "recipes: ok")
    return bool(failed)


if __name__ == "__main__":
    sys.exit(main())
