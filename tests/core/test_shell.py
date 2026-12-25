"""The shell: the prompt's short form in a narrow split, Tab's colours, the help at any width."""
from __future__ import annotations

import os
import re
import shutil
import subprocess

from _sandbox import REPO, digitalis, run, sandbox

ZSH, STARSHIP, GIT = (shutil.which(x) for x in ("zsh", "starship", "git"))
root = sandbox()
dg = digitalis()
ANSI = re.compile(r"%\{.*?%\}|\x1b\[[0-9;?]*[a-zA-Z]")


def rendered() -> None:
    dg.render_all("orange", apply=False)


def prompt(cols: int, cwd, *more: str) -> str:
    env = {**os.environ, "STARSHIP_CONFIG": str(dg.CURRENT / "starship-slots.toml"), "PATH": "/usr/bin:/bin", "STARSHIP_CACHE": str(root), "PWD": str(cwd)}
    p = subprocess.run([STARSHIP, "prompt", f"--terminal-width={cols}", *more], env=env, cwd=cwd, capture_output=True, text=True)
    assert not p.stderr.strip(), p.stderr
    return ANSI.sub("", p.stdout)


def repo_far_down():
    d = root / "home/Projects/lidar-tools/calibration/extrinsics"
    d.mkdir(parents=True, exist_ok=True)
    if not (d / ".git").exists():
        git = lambda *a: subprocess.run([GIT, "-c", "user.name=t", "-c", "user.email=t@t", *a], cwd=d, check=True, capture_output=True)
        git("init", "-q", "-b", "feature/a-branch-with-a-name-that-goes-on")
        (d / "CMakeLists.txt").write_text("project(x)\n")
        (d / "a.py").write_text("")
        git("add", ".")
        git("commit", "-q", "-m", "x")
        (d / "new").write_text("x")
    return d


def test_prompt_forms() -> None:
    if not STARSHIP or not GIT:
        return
    rendered()
    d = repo_far_down()
    wide, narrow = prompt(120, d), prompt(60, d, "--profile=narrow")
    for text in (wide, narrow):
        assert "extrinsics" in text and "lidar-tools" not in text, text
        assert "feature/a-branch-with-a-…" in text and "goes-on" not in text, text        # the branch cut at 24
    assert re.search(r"\d\d:\d\d", wide) and not re.search(r"\d\d:\d\d", narrow), narrow
    plain = d.parent / "notes/drafts"
    plain.mkdir(parents=True, exist_ok=True)
    assert "notes/drafts" in (text := prompt(120, plain)) and "calibration" not in text, text     # two folders
    assert wide.count("\n") == narrow.count("\n"), (wide, narrow)
    assert len(narrow.splitlines()[1]) <= 70, narrow


def test_zshrc_asks_for_it() -> None:
    if not ZSH or not STARSHIP:
        return
    rendered()
    d = repo_far_down() if GIT else root
    zdot = root / "zdot"                             # its own: /etc/zsh/zshrc writes a cache beside .zshrc
    zdot.mkdir()
    (zdot / ".zshrc").symlink_to(REPO / "config/zsh/.zshrc")
    # each width gets the longest form that fits: measured, so none wraps
    script = (f"cd {d}; prompt_starship_precmd; for COLUMNS in 60 80 140; do print -r -- \"[$COLUMNS:${{(e)PROMPT}}]\"; done; cd ~; prompt_starship_precmd; "
              "for COLUMNS in 69 70; do print -r -- \"[$COLUMNS:${(e)PROMPT}]\"; done; zstyle -L ':completion:*' list-colors; print -r -- \"EZA $EZA_COLORS\"")
    env = {**os.environ, "PATH": f"{root}/bin:/usr/bin:/bin", "TERM": "xterm-ghostty", "ZDOTDIR": str(zdot), "DIGITALIS_FETCHED": "1",
           "VIRTUAL_ENV": "/x/an-environment-with-a-name"}
    p = subprocess.run([ZSH, "-ic", script], env=env, capture_output=True, text=True, timeout=60)
    shown = dict(re.findall(r"\[(\d+):\n?(.*)", ANSI.sub("", p.stdout)))
    assert set(shown) == {"60", "80", "140", "69", "70"}, (p.stdout, p.stderr)
    for cols, line in shown.items():
        assert len(line) <= int(cols) or cols == "60", (cols, line)
        assert bool(re.search(r"\d\d:\d\d$", line)) == (cols in ("140", "70")), (cols, line)
    assert "di=38;5;18" in p.stdout and "ma=48;5;236" in p.stdout, p.stdout      # folders in the accent, not zsh's red
    # eza's columns name the mode's slots only, each with its key, and none of them reaches Tab's
    # list
    keys = dict(k.split("=") for k in re.search(r"^EZA (.*)$", p.stdout, re.M)[1].split(":"))
    assert {"da", "uu", "ur", "ux", "mp", "sn", "gm"} <= set(keys), keys
    assert {v.removeprefix("4;") for v in keys.values()} == {f"38;5;{n}" for n in (7, 15, 18, 19, 20, 21)}, keys
    assert "lc=" not in p.stdout.split("EZA ")[0], p.stdout
    # another terminal has colours by number only where the user says that it has the slots
    for more, slots in ({}, ""), ({"DIGITALIS_SLOT_TERMS": "foot alacritty"}, "1"), ({"DIGITALIS_SLOT_TERMS": "alacritty-direct"}, ""):
        p = subprocess.run([ZSH, "-ic", 'print -r -- "SLOTS[$DIGITALIS_SLOTS]"'], env=env | {"TERM": "alacritty"} | more, capture_output=True, text=True, timeout=60)
        assert f"SLOTS[{slots}]" in p.stdout, (more, p.stdout, p.stderr)
    # a starship.toml of your own keeps its prompt
    (root / "home/.config/starship.toml").write_text("add_newline = false\n")
    p = subprocess.run([ZSH, "-ic", "print -r -- $PROMPT"], env=env | {"TERM": "xterm"}, capture_output=True, text=True, timeout=60)
    assert "_dg_prompt" not in p.stdout and "starship" in p.stdout, (p.stdout, p.stderr)


def test_help_fits() -> None:
    from digitalis import commands
    text = commands.help_all()
    assert commands.help_all(max(map(len, text.splitlines()))) == text
    words = lambda t: re.sub(r"\s+", "", t)
    choices = lambda t: re.findall(r"(?<=\w\|)\w+", re.sub(r"\|\s+", "|", t))
    for cols in range(40, 130, 7):
        got = commands.help_all(cols)
        assert max(map(len, got.splitlines())) <= cols, cols
        assert max(map(len, commands.help_common(cols).splitlines())) <= cols, cols
        assert words(got) == words(text), cols
        # only a path longer than its line is cut, never a choice in a list of them
        assert choices(got) == choices(text), cols
    # what a command does stands under it, indented
    for cols in (50, 90):
        rows = commands.help_all(cols).splitlines()
        i = rows.index("  digitalis gaps [on|off|toggle]")
        assert rows[i + 1].startswith("      The space between windows."), (cols, rows[i + 1])


run(dict(globals()))
