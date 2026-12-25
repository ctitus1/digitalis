"""The skills in .agents/skills are found by the programs that load them, and name only what is there.

An agent follows a skill to the letter, so a command or a page that has moved costs it more than a reader.
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
FOLDER, LINKS = REPO / ".agents/skills", REPO / ".claude/skills"
fails = 0


def check(what: str, faults: object) -> None:
    global fails
    fails += bool(faults)
    print(f"FAIL {what}: {faults}" if faults else f"ok {what}")


def text_of(command: list[str]) -> str:
    done = subprocess.run([sys.executable, *command], cwd=REPO, capture_output=True, text=True, timeout=60)
    return done.stdout


skills = sorted(p.parent for p in FOLDER.glob("*/SKILL.md"))
check("there are skills", "" if skills else FOLDER)
check("each folder has its SKILL.md", [p.name for p in FOLDER.iterdir() if p not in skills])
check("Claude Code finds each through a link, and no other", sorted({s.name for s in skills} ^ {p.name for p in LINKS.iterdir()})
      + [p.name for p in LINKS.iterdir() if not p.is_symlink() or p.resolve() != FOLDER / p.name])
agents = (REPO / "AGENTS.md").read_text()
check("AGENTS.md names each, for a program that loads none", [s.name for s in skills if f"`{s.name}`" not in agents])
check("AGENTS.md stays a page", len(agents.splitlines()) if len(agents.splitlines()) > 100 else 0)

forms = "help " + " ".join(c["form"] for c in json.loads(text_of(["tools/docs", "json", "commands"])))
dev, tests = text_of(["tools/dev", "--help"]), text_of(["tools/check", "--help"])
for s in skills:
    whole = (s / "SKILL.md").read_text()
    head = re.match(r"---\nname: (\S+)\ndescription: (.+)\n---\n", whole)
    if not head:
        check(f"{s.name}: a head of name and description, a line each", "it hasn't one")
        continue
    faults = []
    if head[1] != s.name or not re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", s.name) or len(s.name) > 64:
        faults.append(f"the name {head[1]} isn't the folder's, or not lower case with hyphens")
    if not 80 < len(head[2]) <= 1024 or "Use " not in head[2] or ": " in head[2]:
        faults.append("the description says what it does and when to use it, in up to 1024 characters, without a colon and a space (YAML)")
    if len(whole.splitlines()) > 120:
        faults.append(f"{len(whole.splitlines())} lines: move some to a page of the docs")
    check(f"{s.name}: its head", faults)
    lost = [p for p in re.findall(r"`((?:docs|tests|tools|widgets|lib|config|palette|templates|install|boot)/[\w./-]+)`", whole) if not (REPO / p).exists()]
    lost += [n for n in re.findall(r"skill `([\w-]+)`", whole) if not (FOLDER / n).is_dir()]
    lost += [f"“{t}”" for t, page in re.findall(r'"([^"]+)" in `(docs/[\w/.-]+)`', whole) if f"## {t}" not in (REPO / page).read_text()]
    check(f"{s.name}: the pages, files and skills it names are there", lost)
    code = "\n".join(re.findall(r"```sh\n(.*?)```", whole, re.S) + re.findall(r"`(digitalis [^`\n]+)`", whole))
    said = [line.partition("#")[0].split()[1:] for line in code.splitlines() if line.startswith("digitalis ")]
    lost = [f"digitalis {' '.join(words)}" for words in said for w in words[:1] + [w for w in words[1:] if re.fullmatch(r"-*[a-z][a-z-]*", w)]
            if not re.search(rf"(?<![\w-]){re.escape(w)}(?![\w-])", forms)]
    lost += [f"tools/dev {c}" for c in re.findall(r"tools/dev (\w+)", whole) if f"tools/dev {c}" not in dev]
    lost += [f"tools/check {c}" for c in re.findall(r"tools/check (--\w+)", whole) if c not in tests]
    lost += [f"{c} of tools/dev" for line in re.findall(r"tools/dev [^`\n#]*", whole) for c in re.findall(r"(?<=\s)--\w+", line) if c not in dev]
    check(f"{s.name}: so are the commands and their options", lost)
sys.exit(fails > 0)
