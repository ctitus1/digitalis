"""Read the forms in lib/digitalis/commands.py as a grammar: what may be written, and after what.

Fixed words are lower case. What stands for something is in capitals.

    save NAME [HUE]              one after the other. In brackets: can be left out
    [--name NAME]                an option: it can come anywhere after the fixed words
    up|down   FILE…              one of these. One or more
"""
from __future__ import annotations

import ast
import re
from functools import cache
from pathlib import Path
from typing import NamedTuple

import facts


class Term(NamedTuple):
    """One argument of a form."""
    words: tuple[str, ...]          # what can stand here: "on", "off", "LAYER[+LAYER…]"
    optional: bool
    again: bool                     # it can be given more than once
    then: tuple["Term", ...] = ()   # what comes with it: NAME after --name

    @property
    def option(self) -> bool:
        """Whether it has no place of its own among the other arguments."""
        return self.optional and fixed(self.words[0]) and (bool(self.then) or self.words[0].startswith("--"))


def fixed(word: str) -> bool:
    return re.fullmatch(r"[a-z0-9-]+", word) is not None


def bare(word: str) -> str:
    """Return a word without what can follow it: LAYER of LAYER[+LAYER…]."""
    return re.sub(r"\[.*?\]|…", "", word)


def split(text: str, at: str) -> list[str]:
    """Split a form where it isn't in brackets."""
    parts, depth = [""], 0
    for ch in text:
        depth += (ch == "[") - (ch == "]")
        if ch == at and not depth:
            parts.append("")
        else:
            parts[-1] += ch
    return [p for p in parts if p]


@cache
def terms(args: str) -> tuple[Term, ...]:
    """Return the arguments of a form."""
    found = []
    for arg in split(args, " "):
        bare = arg.removesuffix("…")
        if bare.startswith("["):
            first, *then = terms(bare[1:-1])
            found.append(Term(first.words, True, first.again or bare != arg, (*first.then, *then)))
        else:
            found.append(Term(tuple(split(bare, "|")), False, bare != arg))
    return tuple(found)


# ── what the words in capitals stand for
@cache
def stands_for(word: str, command: str, args: str) -> dict[str, str]:
    """Return the words that can stand for one in capitals, each with a line about it.

    Empty if that is open.
    """
    if word == "COMMAND":
        found: dict[str, str] = {}
        for form in table():
            found.setdefault(form.command, form.summary)
        return found
    if word == "MODE":
        return {m.name.lower(): m.about for m in facts.modes()}
    if word == "SCENE":
        return {s.id: s.about for s in facts.scenes()}
    if word == "PANEL":
        return {p.name: p.about for p in facts.panels()}
    if word == "LAYER" and command == "kbd":
        return {r.id: r.about for r in facts.lighting()}
    if word == "LAYER":
        return {e.id: e.about for e in facts.effects() if e.kind == "layer"}
    if word == "EFFECT":
        kinds = ("shared", *(k for k in ("video", "model") if args.startswith((k, "effect"))))
        return {e.id: e.about for e in facts.effects() if e.kind in kinds} | {
            "cycle": "Another effect every so often.", "shuffle": "The same, in no order."}
    if word in ("CATEGORY", "MODULE"):              # the form's own list, in columns
        return dict.fromkeys(columns(command, args).split(), "")
    if word == "ITEM":
        return stands_for("SCENE", command, args) | {"current": "What is showing now."}
    if word == "KEY" and "VALUE" in args.split():
        return {key: about for key, _values, about in settings(command, args)}
    return {}


@cache
def table() -> list:
    from digitalis.commands import HELP, USES
    return [*USES, HELP]


def columns(command: str, args: str) -> str:
    """Return the list in columns that the help of a form has."""
    from digitalis.commands import paragraphs
    use = next(u for u in table() if (u.command, u.args) == (command, args))
    return "\n".join(p for p in paragraphs(use) if "  " in p)


def settings(command: str, args: str) -> list[tuple[str, tuple[str, ...], str]]:
    """Return what KEY VALUE of a form can be.

    For example ("order", ("loop", "shuffle"), "In order, or shuffled.").
    """
    if "KEY VALUE" not in args:
        return []
    rows = (re.match(r"(\S+) (\S+) +(.*)", line) for line in columns(command, args).split("\n"))
    return [(m[1], tuple(m[2].split("|")), m[3]) for m in rows if m]


# ── whether a line is one of them
def aliases() -> dict[str, tuple[str, ...]]:
    """Return the other words that the commands take in place of one in capitals."""
    return {"MODE": tuple(a for m in facts.modes() for a in (m.id, *m.aliases)), "SCENE": tuple(a for s in facts.scenes() for a in s.aliases)}


def fits(word: str, said: str, command: str, args: str) -> bool:
    """Return whether what was said can stand for one word of a form.

    A page may leave it in capitals.
    """
    if fixed(word) or re.fullmatch("[A-Z]+", said):
        return said == word or said.isupper()
    known = (*stands_for(bare(word), command, args), *aliases().get(bare(word), ()))
    first, *more = said.split("+")
    if known and bare(word) != "ITEM":          # an item can also be video:ID@2m and the like
        return first in known and all(m in stands_for("LAYER", command, args) for m in more)
    return re.fullmatch(re.sub(r"[A-Z]+", r"\\S+", re.escape(bare(word))), said) is not None


def left(form: tuple[Term, ...], words: tuple[str, ...], command: str, args: str):
    """Yield what can be left of the words once the form has taken its own."""
    def taken(t: Term, words: tuple[str, ...]):
        if words and any(fits(w, words[0], command, args) for w in t.words):
            for rest in left(t.then, words[1:], command, args):
                yield rest
                if t.again:
                    yield from taken(t, rest)
    for option in (t for t in form if t.option):
        for rest in taken(option, words):
            yield from left(form, rest, command, args)
    places = [t for t in form if not t.option]
    if not places:
        yield words
        return
    others = tuple(t for t in form if t is not places[0])
    for rest in taken(places[0], words):
        yield from left(others, rest, command, args)
    if places[0].optional:
        yield from left(others, words, command, args)


def takes(line: str) -> bool:
    """Return whether a line without its `digitalis` is a form of some command."""
    command, *words = split(line, " ") or [""]
    if words in (["--help"], ["-h"]):
        return any(u.command == command for u in table())
    return any(() in left(terms(u.args), tuple(words), u.command, u.args) for u in table() if u.command == command)


# ── the lines that the desktop and its pages have

# What the recipes of a page add, as in <!-- adds: uptime Super+Alt+U -->: commands and shortcuts.
ADDS = re.compile(r"^<!-- adds: ([\w +-]+) -->$", re.M)
FENCE = re.compile(r"^```sh\n(.*?)^```", re.M | re.S)
# where a file can have a command. In Python only strings are read, not comments
SOURCES = ("lib/digitalis/*.py", "widgets/**/*.py", "config/**/*", "templates/*", "install/*.sh")
AFTER = ("lists", "shows", "only", "has")   # a sentence goes on: "digitalis help lists the common ones"
NAMES = ("command", "live", "has")                          # Digitalis itself: "This digitalis has no …"


def added(text: str) -> set[str]:
    """Return the words and shortcuts that the recipes of a page add."""
    return {w for m in ADDS.finditer(text) for w in m[1].split()}


def right(line: str) -> bool:
    """Return whether a line is a form, or as much of the beginning of one as names it."""
    from digitalis.commands import forms
    return takes(line) or bool(forms(line)) or any(line == f"{u.command} {u.args}" for u in table())


def wrong_on(page: str, text: str) -> list[str]:
    """Return the commands of a page that Digitalis doesn't take."""
    from digitalis.cli import SAID
    bad = []
    own = re.findall(r"^//! look (\S+)", text, re.M)            # an effect that the page has people write
    for m in re.finditer(r"(?:^|`)digitalis ([a-z][^`\n#]*)", text, re.M):
        line = " ".join("EFFECT" if w in own else w for w in m[1].replace("\\|", "|").split())
        fenced = any(f.start() < m.start() < f.end() for f in FENCE.finditer(text))
        if (fenced or m[0][0] == "`") and not right(line) and line not in SAID and not added(text) & {*line.split()}:
            bad.append(f"{page}:{text[:m.start()].count(chr(10)) + 1}: no command takes this: digitalis {line}")
    return bad


def strings(path: Path) -> list[tuple[int, str]]:
    """Return the lines of a file that can have a command, with their numbers.

    In Python that is every string. Elsewhere it is a line that runs bin/digitalis.
    """
    text = path.read_text(errors="ignore")
    if path.suffix != ".py":
        return [(n, line) for n, line in enumerate(text.split("\n"), 1) if "/bin/digitalis " in line and not re.match(r"\s*(#|/|\*)", line)]
    tree = ast.parse(text)
    docs = {id(node.body[0].value) for node in ast.walk(tree) if isinstance(getattr(node, "body", None), list) and node.body
            and isinstance(node.body[0], ast.Expr)}
    return [(node.lineno, node.value) for node in ast.walk(tree) if isinstance(node, ast.Constant) and isinstance(node.value, str)
            and id(node) not in docs]


def wrong_in_code() -> list[str]:
    """Return the commands in a menu, a message, a key or the bar that Digitalis doesn't take."""
    bad = []
    for path in sorted({p for pattern in SOURCES for p in facts.REPO.glob(pattern) if p.is_file()}):
        for n, line in strings(path):
            for m in re.finditer(r"(?<![\w-])digitalis ([a-z][^\n`\"'&;]*)", line):
                words = [w.rstrip(".,)") for w in m[1].split()]
                known = next((i for i in range(len(words), 0, -1) if right(" ".join(words[:i]))), 0)
                # the first word alone is enough only if the sentence goes on after it
                if words[0] not in NAMES and words[0][-1] != ":" and (not known or known == 1 < len(words) and words[1] not in AFTER):
                    bad.append(f"{path.relative_to(facts.REPO)}:{n}: no command takes this: digitalis {m[1].strip()}")
    return bad
