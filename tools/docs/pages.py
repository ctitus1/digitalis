"""The pages: filling what is between the marks, and what is wrong with the rest."""
from __future__ import annotations

import ast
import difflib
import json
import os
import pwd
import re
import subprocess
import tomllib
from collections import Counter
from pathlib import Path
from typing import NamedTuple

import facts
import forms
import views
from facts import REPO, Missing

START = re.compile(r'<!-- facts: (\w+)((?: \w+="[^"]*")*) -->')
END = "<!-- /facts -->"
NUMBER = re.compile(r"(<!--n:(\w+)-->)[^<]*(<!--/n-->)")       # <!--n:effects-->54<!--/n-->, <!--n:ubuntu-->26.04<!--/n-->
FENCE = re.compile(r"^```(\w*)[^\n]*\n(.*?)^```", re.M | re.S)
INDEXES = ("docs/README.md", "docs/reference.md")
NAMING = ("README.md", "docs/start/", "docs/guides/", "docs/reference/")       # the pages that say where to click
SHOWN_LINES = 3                                 # of a difference, from each side


class Region(NamedTuple):
    name: str
    arguments: dict
    first: int              # index of the first line between the marks
    last: int               # index of the closing mark


def pages() -> dict[str, str]:
    """Return every page's text by its path from the repository's root."""
    paths = [REPO / p for p in ("README.md", "AGENTS.md", "CHANGELOG.md", "THIRD_PARTY.md", "tests/session/README.md", "docs/style/index.html")]
    return {str(p.relative_to(REPO)): p.read_text() for p in [*paths, *sorted((REPO / "docs").rglob("*.md"))] if p.exists()}


def regions(lines: list[str]) -> list[Region]:
    """Return the marked regions of a page. Marks inside a fenced example are text."""
    found, fenced, i = [], False, 0
    while i < len(lines):
        if lines[i].startswith("```"):
            fenced = not fenced
        elif not fenced and lines[i].startswith("<!-- facts:"):
            m = START.fullmatch(lines[i])
            if not m:
                raise Missing(f'{i + 1}: write the mark as <!-- facts: NAME argument="VALUE" -->')
            end = next((j for j in range(i + 1, len(lines)) if lines[j] == END), None)
            if end is None or any(line.startswith("<!-- facts:") for line in lines[i + 1:end]):
                raise Missing(f"{i + 1}: {END} is missing after this mark")
            found.append(Region(m[1], dict(re.findall(r'(\w+)="([^"]*)"', m[2])), i + 1, end))
            i = end
        elif not fenced and lines[i] == END:
            raise Missing(f"{i + 1}: this mark closes nothing")
        i += 1
    return found


def fill(page: str, text: str) -> str:
    """Return a page with every region and count as the code has them now.

    Missing names the line at fault.
    """
    lines = text.split("\n")
    for r in reversed(regions(lines)):
        try:
            lines[r.first:r.last] = views.render(r.name, r.arguments, page).rstrip("\n").split("\n")
        except Missing as e:
            raise Missing(f"{r.first}: {e}") from None

    known = facts.numbers()

    def count(m: re.Match) -> str:
        if m[2] in known:
            return f"{m[1]}{known[m[2]]}{m[3]}"
        if m[2] not in facts.FACTS:
            raise Missing(f"{text[:text.find(m[0])].count(chr(10)) + 1}: no count of {m[2]!r}. There are {', '.join([*known, *facts.FACTS])}")
        return f"{m[1]}{len(facts.FACTS[m[2]]())}{m[3]}"
    return NUMBER.sub(count, "\n".join(lines))


def filled(texts: dict[str, str]) -> dict[str, str]:
    """Return every page filled. Missing lists all that they ask for and can't have."""
    done, bad = dict(texts), []
    for page, text in texts.items():
        try:
            if page.endswith(".md"):
                done[page] = fill(page, text)
        except Missing as e:
            bad.append(f"{page}:{e}")
    if bad:
        raise Missing("\n".join(bad))
    return done


# ── what can be wrong. Each returns lines that start with PAGE:LINE or the file to change
def behind(page: str, now: str, should: str) -> list[str]:
    """Return where a page differs from what the code gives."""
    if now == should:
        return []
    a, b = now.split("\n"), should.split("\n")
    changes = [c for c in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes() if c[0] != "equal"]
    page_has = [f"    page  {x}" for _tag, i, i2, _j, _j2 in changes for x in a[i:i2]]
    code_has = [f"    code  {x}" for _tag, _i, _i2, j, j2 in changes for x in b[j:j2]]
    return [f"{page}:{changes[0][1] + 1}: behind the code. Run python3 tools/docs write",
            *page_has[:SHOWN_LINES], *code_has[:SHOWN_LINES]]


def unshown(texts: dict[str, str]) -> list[str]:
    """Return the parts of a view that no page shows, for each view that some page uses."""
    shown: dict[str, list] = {}
    for text in texts.values():
        for r in regions(text.split("\n")):
            shown.setdefault(r.name, []).append(r.arguments)
    return [f"no page shows this. Add <!-- facts: {views.mark(name, part)} --> to one" for name in shown
            for part in views.parts(name) if part not in shown[name]]


def unlisted(texts: dict[str, str]) -> list[str]:
    """Return the pages that docs/docs.toml doesn't list, and those it lists that don't exist."""
    listed, bad = set(), []
    for pattern in (p for g in facts.config()["group"] for p in g["pages"]):
        found = {str(p.relative_to(REPO)) for p in (REPO / "docs").glob(pattern)}
        listed |= found
        if not found and "*" not in pattern:
            bad.append(f"docs/docs.toml: no page docs/{pattern}")
    pages = (p for p in texts if p.startswith("docs/") and p.endswith(".md") and p not in INDEXES)
    return bad + [f"docs/docs.toml: give {p} a group" for p in pages if p not in listed]


def anchors(page: Path) -> set[str]:
    """Return the anchors of a page: those that GitHub makes from headings, and every id."""
    text = page.read_text()
    found = set(re.findall(r'\bid="([^"]+)"', text))
    if page.suffix == ".md":
        seen: Counter = Counter()
        for heading in re.findall(r"^#{1,6} +(.+?) *$", FENCE.sub("", text), re.M):
            name = re.sub(r"[^\w\- ]", "", heading.lower()).replace(" ", "-")
            found.add(f"{name}-{seen[name]}" if seen[name] else name)
            seen[name] += 1
    return found


def blank(text: str, pattern: re.Pattern) -> str:
    """Return the text with every match emptied, its lines kept."""
    return pattern.sub(lambda m: "\n" * m[0].count("\n"), text)


def broken_links(page: str, text: str) -> list[str]:
    bad = []
    prose = blank(blank(text, FENCE), re.compile(r"<script\b.*?</script>", re.S))
    for n, line in enumerate(prose.split("\n"), 1):
        for target in re.findall(r"\]\(([^)\s]+)\)", line) + re.findall(r'\b(?:src|href)="([^"]+)"', line):
            if re.match(r"[a-z]+:", target):
                continue
            path, _, anchor = target.partition("#")
            to = (REPO / page).parent / path if path else REPO / page
            if not to.exists():
                bad.append(f"{page}:{n}: {target}: no such file")
            elif anchor and to.suffix in (".md", ".html") and anchor not in anchors(to):
                bad.append(f"{page}:{n}: {target}: no such heading")
    return bad


def unknown_keys(page: str, text: str) -> list[str]:
    """Return the shortcuts with Super that a page names and Hyprland isn't given. The rest belong to a widget or an app."""
    if page.startswith("docs/keyboard/"):           # what its firmware sends
        return []
    known = {k.lower() for k in ({k.chord for k in facts.keys()} | forms.added(text) | {"Super+Ctrl", "Super+Alt", "Super+Shift"})}
    return [f"{page}:{n}: no shortcut in config/hypr/binds.conf is {said}" for n, line in enumerate(blank(text, FENCE).split("\n"), 1)
            for pair in re.findall(r"`` (Super\+.+?) ``|`(Super\+[^`]+)`|\*\*(Super\+[^* ]+)\*\*", line) for said in pair if said and said.lower() not in known]


def unknown_names(page: str, text: str) -> list[str]:
    """Return the names in **CAPITALS** and *Italics* that a page gives to something on the screen and no program shows.

    Any other use of the two on these pages looks like such a name, and is found as well.
    """
    if not page.startswith(NAMING):
        return []
    shown, titles = facts.shown(), {p.title for p in facts.panels()}
    prose = blank(blank(text, FENCE), re.compile(r"<details>.*?</details>", re.S))
    bad = []
    for n, line in enumerate(prose.split("\n"), 1):
        for m in re.finditer(r"(?<![*\w])(\*\*|\*)(?=\S)([^*`]+)\1(?![*\w])( panel\b)?", line):
            name = m[2].rstrip(".:")
            capitals = name.upper() == name and len(re.findall(r"[A-Z]", name)) > 1
            if m[3] and capitals and name not in titles:
                bad.append(f"{page}:{n}: no panel is called {name}. There are {', '.join(sorted(titles))}")
            elif (capitals or m[1] == "*" and name[0].isupper()) and name not in shown:
                bad.append(f"{page}:{n}: nothing on the screen is called {name}")
    return bad


def lost_pages() -> list[str]:
    """Return the comments that name a page or a heading that isn't there."""
    bad = []
    for name, source in facts.comments().items():
        for n, line in enumerate(source.split("\n"), 1):
            for path, anchor in re.findall(r"(?<![\w/\"'])(docs/[\w/-]+\.md)(?:#([\w-]+))?", line):
                if not (REPO / path).exists():
                    bad.append(f"{name}:{n}: {path}: no such page")
                elif anchor and anchor not in anchors(REPO / path):
                    bad.append(f"{name}:{n}: {path}#{anchor}: no such heading")
    return bad


def private_names() -> list[str]:
    """Return what must not be in a page.

    That is this machine's name, its owner's, and the private folders of the project.
    """
    own = (os.uname().nodename, pwd.getpwuid(os.getuid()).pw_gecos.split(",")[0])
    # A computer that is called what its maker or Ubuntu's installer suggests gives nobody away.
    common = {"ubuntu", "localhost", "laptop", "desktop", "computer", "digitalis", "hyprland"}
    return [re.escape(n) for n in own if len(n) > 4 and n.lower() not in common] + ["digitalis-qa", "digitalis-promo"]


def private(page: str, text: str) -> list[str]:
    rule = re.compile(rf"\b({'|'.join(private_names())})\b|/home/\w+|\b[\w.+-]+@[\w-]+\.(?:com|org|net|de|io)\b|\b(?:192\.168|10\.\d+)\.\d+\.\d+")
    return [f"{page}:{n}: {m[0]!r} is private" for n, line in enumerate(text.split("\n"), 1) if (m := rule.search(line))]


def bad_examples(page: str, text: str) -> list[str]:
    """Return the fenced examples that their own language refuses."""
    bad = []
    for m in FENCE.finditer(text):
        try:
            if m[1] == "sh":
                r = subprocess.run(["bash", "-n"], input=m[2], capture_output=True, text=True)
                if r.returncode:
                    raise ValueError(r.stderr.strip())
            elif parse := {"json": json.loads, "toml": tomllib.loads, "python": ast.parse}.get(m[1]):
                parse(m[2])
        except (ValueError, SyntaxError) as e:
            bad.append(f"{page}:{text[:m.start()].count(chr(10)) + 1}: this {m[1]} example is wrong: {e}")
    return bad


def problems(texts: dict[str, str]) -> list[str]:
    """Return everything wrong with the pages, short of being behind the code."""
    bad = [*unshown(texts), *unlisted(texts), *facts.upward_imports(), *lost_pages()]
    for page, text in texts.items():
        bad += [*broken_links(page, text), *private(page, text), *(bad_examples(page, text) if page.endswith(".md") else ())]
        bad += (*forms.wrong_on(page, text), *unknown_keys(page, text), *unknown_names(page, text)) if page != "CHANGELOG.md" else ()             # it also has what is gone
    return bad
