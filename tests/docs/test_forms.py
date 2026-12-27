#!/usr/bin/env python3
"""The forms of the commands: what they take, the desktop's own lines, and Tab in zsh and bash."""
from __future__ import annotations

import re
import shutil
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "tools/docs"))
import completion  # noqa: E402
import forms  # noqa: E402

ZSH = shutil.which("zsh")
YES = ("theme", "theme SODIUM", "theme orange", "theme save NAME", "wall rain layers rings+hud", "wall city", "wall video a fit fill",
       "wall video fit fill", "wall model knot effect ink+hud camera orbit", "wall bench --json rain model:knot:ink --secs 10",
       "wall playlist set Night order shuffle kick on", "kbd flow+music", "display res 1920x1080@60", "display res highres",
       "games gpu off a b --dry-run", "media focus --dry-run", "session end reboot", "help all", "zones --help")
NO = ("nonsense", "theme sodum", "theme save", "wall rian", "wall rain layers rings+ink", "wall video a b", "wall video a fit wide",
      "wall model knot effect nothing", "kbd flow+disco", "display res wide", "games gpu on", "media --dry-run", "session end", "lock now")

# Stand-ins that print what the real ones would offer: its words, without the lines about them.
STAND_INS = r"""
_describe() { shift; [[ $1 == -* ]] || print -rl -- "${(@)${(P@)1}%%:*}" }
_files() { print -r -- FILES }
_message() { print -r -- "<$2>"; return 1 }
compset() { : }
digitalis() { [[ $* == 'wall list videos' ]] && print -l ' * night-drive   Video · Night drive   0:10' '   sea           Video · Sea' }
"""


def test_what_the_forms_take() -> list[str]:
    from digitalis.commands import EXAMPLES, USES
    examples = [line for line, _what in EXAMPLES] + [u.example for u in USES if u.example]
    return [f"not taken: {line}" for line in (*YES, *examples) if not forms.takes(line)] + [f"taken: {line}" for line in NO if forms.takes(line)]


def test_the_command_of_each_shortcut() -> list[str]:
    """`tools/docs json keys` gives it, for a script or another key."""
    return [f"{k.chord}: no command takes this: {k.command}" for k in forms.facts.keys() if k.command.startswith("digitalis ")
            and not forms.right(k.command.removeprefix("digitalis "))]


def test_lines_in_the_code() -> list[str]:
    return forms.wrong_in_code()


def test_fixed_words_are_in_the_code() -> list[str]:
    """A word that a form says is a word of its handler's module, or of one that this uses."""
    from digitalis.cli import COMMANDS
    uses = {m.name: m.uses for m in forms.facts.modules()}
    shared = "".join((REPO / f"widgets/common/{m}.py").read_text() for m in ("labels", "settings"))
    widgets = {"wall": "wall/library.py", "kbd": "kbd/kbd.py", "windows": "zones/place.py"}         # and what checks the rest

    def fixed(terms) -> set[str]:
        return {w for t in terms for w in t.words if forms.fixed(w)} | {w for t in terms if t.then for w in fixed(t.then)}
    bad = []
    for u in forms.table()[:-1]:
        module = COMMANDS[u.command].partition(":")[0]
        text = shared + ((REPO / "widgets" / widgets[module]).read_text() if module in widgets else "") + "".join(
            (REPO / f"lib/digitalis/{m}.py").read_text() for m in (module, *uses[module]) if m != "commands")
        bad += [f"{module}.py has no {w!r} of digitalis {u.command} {u.args}" for w in sorted(fixed(forms.terms(u.args)))
                if not re.search(rf"""["'(|]{re.escape(w)}["')|]""", text)]
    return bad


def offered_in_bash(line: str) -> list[str]:
    """Return what the completion offers in bash at the end of a line."""
    words = line.split(" ")
    code = (f"digitalis() {{ [[ $* == 'wall list videos' ]] && printf '%s\n' ' * night-drive   Video · Night drive   0:10' '   sea           Video · Sea'; }}\n"
            f"cd {REPO / 'palette'}; source {REPO / completion.BASH}\nCOMP_WORDS=({' '.join(map(completion.quoted, words))}); COMP_CWORD={len(words) - 1}\n"
            "_digitalis; printf '%s\\n' \"${COMPREPLY[@]}\"")
    r = subprocess.run(["bash", "--norc", "-c", code], capture_output=True, text=True, timeout=20)
    return [f"bash: {r.stderr}"] if r.stderr else r.stdout.split()


def test_completion_in_bash() -> list[str]:
    """As in zsh, with what is typed already in front."""
    from digitalis.cli import COMMANDS
    layers = {e.id for e in forms.facts.effects() if e.kind == "layer"}
    wanted = {
        "digitalis ": {*COMMANDS, "help"}, "digitalis gap": {"gaps"}, "digitalis gaps ": {"on", "off", "toggle"},
        "digitalis wall video a fit ": {"fill", "panel"}, "digitalis wall playlist set N order loop kick ": {"on", "off"},
        "digitalis games gpu off ": {"--dry-run"}, "digitalis wall video n": {"night-drive"}, "digitalis wall add dig": {"digitalis.toml"},
        "digitalis snap l ": set(), "digitalis kbd flow+": {f"flow+{r.id}" for r in forms.facts.lighting()},
        "digitalis wall model knot effect ink+": {f"ink+{layer}" for layer in layers}, "digitalis wall bench --json rain --secs ": set(),
    }
    return [f"after {line!r}: {got} for {want}" for line, want in wanted.items() if set(got := offered_in_bash(line)) != want]


def offered(line: str) -> list[str]:
    """Return what the completion offers at the end of a line."""
    words = line.split(" ")
    code = f"{STAND_INS}\nwords=({' '.join(map(completion.quoted, words))}); CURRENT={len(words)}; PREFIX=${{words[-1]}}\nsource {REPO / completion.ZSH}"
    r = subprocess.run([ZSH, "-fc", code], capture_output=True, text=True, timeout=20)
    return [f"zsh: {r.stderr}"] if r.stderr else r.stdout.split()


def test_completion() -> list[str]:
    if not ZSH:
        return []
    from digitalis.cli import COMMANDS
    wanted = {
        "digitalis ": {*COMMANDS, "help"}, "digitalis gaps ": {"on", "off", "toggle"},
        "digitalis wall list ": {"--json", *"scenes videos models effects layers cameras playlists".split()},
        "digitalis wall video a fit ": {"fill", "panel"}, "digitalis wall playlist set N order loop kick ": {"on", "off"},
        "digitalis games gpu off ": {"--dry-run", "<GAME>"}, "digitalis wall video ": {"night-drive", "sea", "FILES", "effect", "fit", "overlay", "layers"},
        "digitalis snap l ": set(), "digitalis kbd flow+": {r.id for r in forms.facts.lighting()},
        "digitalis wall model knot effect ink+": {e.id for e in forms.facts.effects() if e.kind == "layer"},
    }
    bad = [f"after {line!r}: {got} for {want}" for line, want in wanted.items() if set(got := offered(line)) != want]
    some = {"digitalis theme ": {"sodium", "save", "toggle"}, "digitalis wall ": {"rain", "model", "add", "off"}, "digitalis help ": {"all", "theme"},
            "digitalis wall model x effect ": {"ink"}, "digitalis fx ": {"crt"}}
    return bad + [f"after {line!r}: no {want - set(got)}" for line, want in some.items() if not want <= set(got := offered(line))]


if __name__ == "__main__":
    failed = [f"{name}: {line}" for name, test in list(globals().items()) if name.startswith("test_") for line in test()]
    print("\n".join(failed) or "forms: ok")
    sys.exit(bool(failed))
