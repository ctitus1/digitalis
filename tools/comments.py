#!/usr/bin/env python3
"""Check comments and docstrings against the writing rules that ruff has no rule for.

    tools/comments.py [FILE...]     list the findings (default: every tracked Python file)
    tools/comments.py --ratchet     fail for a file that has more of a kind than tools/comments.json allows
    tools/comments.py --lower       write today's counts there; none goes up. Without the file, it is made
    tools/comments.py --stats       words of prose for 100 lines of code, by file. About 150 is the aim, not a rule
"""
from __future__ import annotations

import argparse
import ast
import io
import json
import re
import subprocess
import sys
import tokenize
from collections import Counter
from pathlib import Path
from typing import NamedTuple

REPO = Path(__file__).resolve().parents[1]
ALLOWED = REPO / "tools/comments.json"
SCRIPTS = ("bin/digitalis", "bin/claude-statusline", "tools/dev")       # Python without .py

BLOCK_LINES = 5
TRAILING_CHARS = 60
SENTENCE_WORDS = 30
DOC_LINES = {"module": 20, "class": 12, "function": 10}
FORMATTING = {tokenize.NL, tokenize.NEWLINE, tokenize.INDENT, tokenize.DEDENT, tokenize.ENDMARKER}

RULES = {
    "history": r"(?i)\b(no longer|any ?more|used to|before this|until then|at first it|came back|the old (?:crash|way|one))\b",
    "private-reference": r"\(r\d+[a-z]?\)|\br\d+-[a-z]\w*|\bL\d-[\w.-]+|[,(] ?(?=[0-9a-f]*\d)[0-9a-f]{7,12}\)",
    "moved-symbol": r"\bbin/digitalis:? ?\(?(?:cmd_\w+|[A-Z][A-Z_]{3,}|[a-z]+_[a-z_]+)",
    "word": r"(?i:\b(?:ours|theirs|we|told|it goes|has gone|let be)\b|\be\.g\.|\bi\.e\.)|\bus\b",
    "aside": r"\A\(",
}
# a limit of another program without a link to who knows about it
UPSTREAM = re.compile(r"\b(Hyprland|GTK|aquamarine|hyprlock|libadwaita|waybar) \(?\d+\.\d+")
LINKED = re.compile(r"https?://|\b[\w-]+/[\w-]+#\d+|docs/[\w/.-]+\.md|docs/decisions/\d+")


class Finding(NamedTuple):
    file: str
    line: int
    kind: str
    text: str


class Checked(NamedTuple):
    findings: list[Finding]
    code: int               # lines
    words: int              # of prose


def sentences(text: str) -> list[str]:
    """Split prose into sentences, without the indented examples, lists and tables."""
    prose = "\n".join("" if re.match(r"\s{2,}|\s*[-*|]", line) else line for line in text.split("\n"))
    return [s for part in prose.split("\n\n") for s in re.split(r"(?<=[.!?])\s+", " ".join(part.split())) if s]


def check(name: str, source: str) -> Checked:
    """Return the findings in one file."""
    found: list[Finding] = []
    texts: list[tuple[int, str]] = []           # each comment block and docstring, with its line
    code: set[int] = set()
    block: list[str] = []
    words = last = 0

    def close() -> None:
        if len(block) > BLOCK_LINES:
            found.append(Finding(name, last - len(block) + 1, "block-long", f"{len(block)} lines, at most {BLOCK_LINES}"))
        if block:
            texts.append((last - len(block) + 1, "\n".join(block)))
            block.clear()

    for token in tokenize.generate_tokens(io.StringIO(source).readline):
        line = token.start[0]
        if token.type != tokenize.COMMENT:
            if token.type not in FORMATTING:
                code.update(range(line, token.end[0] + 1))
            continue
        words += len(token.string.split())
        if token.line[:token.start[1]].strip():
            if len(token.string) > TRAILING_CHARS and "noqa" not in token.string:
                found.append(Finding(name, line, "trailing-long", f"{len(token.string)} characters, at most {TRAILING_CHARS}"))
            continue
        if line != last + 1:
            close()
        block.append(token.string.lstrip("# "))
        last = line
    close()

    tree = ast.parse(source)
    printed = any(isinstance(n, ast.Name) and n.id == "__doc__" for n in ast.walk(tree))
    for node in ast.walk(tree):
        if not isinstance(node, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef) or not (doc := ast.get_docstring(node)):
            continue
        at = node.body[0]
        code.difference_update(range(at.lineno, at.end_lineno + 1))
        if isinstance(node, ast.Module) and printed:
            continue                            # the text of --help: data
        words += len(doc.split())
        kind = {ast.Module: "module", ast.ClassDef: "class"}.get(type(node), "function")
        if (size := at.end_lineno - at.lineno + 1) > DOC_LINES[kind]:
            found.append(Finding(name, at.lineno, "doc-long", f"{kind}: {size} lines, at most {DOC_LINES[kind]}"))
        texts.append((at.lineno, doc))

    for line, text in texts:
        found += [Finding(name, line, "sentence-long", f"{n} words, at most {SENTENCE_WORDS}: {s[:60]}...")
                  for s in sentences(text) if (n := len(s.split())) > SENTENCE_WORDS]
        flat = " ".join(text.split())
        found += [Finding(name, line, kind, m[0]) for kind, rule in RULES.items() if (m := re.search(rule, flat))]
        if (m := UPSTREAM.search(flat)) and not LINKED.search(flat):
            found.append(Finding(name, line, "upstream-unlinked", f"{m[0]}: write WORKAROUND(program<version, LINK): effect"))
    return Checked(sorted(found, key=lambda f: f.line), len(code), words)


def tracked() -> list[str]:
    return subprocess.run(["git", "-C", REPO, "ls-files", "*.py", *SCRIPTS], capture_output=True, text=True, check=True).stdout.split("\n")[:-1]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("files", nargs="*", metavar="FILE")
    does = ap.add_mutually_exclusive_group()
    for option in ("--ratchet", "--lower", "--stats"):
        does.add_argument(option, action="store_true")
    a = ap.parse_args()
    if a.lower and a.files:
        ap.error("--lower takes no files: the counts are of all of them")
    names = [str(Path(f).resolve().relative_to(REPO)) for f in a.files] or tracked()
    checked = {name: check(name, (REPO / name).read_text()) for name in names}
    if a.stats:
        for density, name in sorted((100 * c.words / c.code, name) for name, c in checked.items() if c.code):
            print(f"{density:6.0f}  {name}")
        print(f"{sum(c.words for c in checked.values()):6} words in {sum(c.code for c in checked.values())} lines of code")
        return 0
    counts = {name: Counter(f.kind for f in c.findings) for name, c in checked.items()}
    allowed = json.loads(ALLOWED.read_text()) if ALLOWED.exists() else None
    if a.lower:
        kept = {name: {kind: n if allowed is None else min(n, allowed.get(name, {}).get(kind, 0)) for kind, n in sorted(count.items())}
                for name, count in sorted(counts.items())}
        kept = {name: left for name, count in kept.items() if (left := {k: n for k, n in count.items() if n})}
        ALLOWED.write_text(json.dumps(kept, indent=1) + "\n")
        return 0
    if a.ratchet and allowed is None:
        sys.exit(f"no {ALLOWED.relative_to(REPO)}. Make it with tools/comments.py --lower")
    over = [f for name, c in checked.items() for f in c.findings
            if not a.ratchet or counts[name][f.kind] > allowed.get(name, {}).get(f.kind, 0)]
    for f in over:
        print(f"{f.file}:{f.line}: {f.kind}: {f.text}")
    return bool(over)


if __name__ == "__main__":
    sys.exit(main())
