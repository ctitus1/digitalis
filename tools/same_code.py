#!/usr/bin/env python3
"""Check that a change touches only comments and docstrings.

    tools/same_code.py BASE [HEAD]      compare BASE with HEAD, or with the files as they are now

Exit status 1 names every file outside docs/ whose code differs. Python is compared as syntax trees without docstrings.
A docstring that its module reads (__doc__) is data and has to stay. In shell, config, CSS and GLSL only comments with
lines of their own may change. `//!` lines, section headings, `shellcheck` lines and all else that a program reads are code.
"""
from __future__ import annotations

import ast
import re
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
PYTHON = ("bin/digitalis", "bin/claude-statusline", "tools/dev")        # without .py
SLASHES = (".glsl", ".frag", ".vert", ".c", ".js", ".jsonc", ".xkb")    # // and /* */
BLOCKS = (".css", ".qss")                                               # /* */
DASHES = (".lua",)
EXACT = (".json", ".xml", ".html", ".svg", ".xpm", ".md")       # no comments, or no code
READ = re.compile(r"\s*(//!|#!|#\s*──|#\s*shellcheck|(#|//|/\*|--).*DIGITALIS)")
HEREDOC = re.compile(r"(?<!<)<<-?\s*(['\"]?)(\w+)\1")


def git(*args: str) -> bytes:
    return subprocess.run(["git", "-C", REPO, *args], capture_output=True, check=True).stdout


def python(source: str) -> str:
    """Return the syntax tree as text, without docstrings."""
    tree = ast.parse(source)
    reads_doc = any(isinstance(n, ast.Name) and n.id == "__doc__" for n in ast.walk(tree))
    for node in ast.walk(tree):
        if isinstance(node, ast.Module) and reads_doc:
            continue
        if isinstance(node, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef) and ast.get_docstring(node) is not None:
            del node.body[0]
    return ast.dump(tree)


def lines(source: str, suffix: str) -> list[str]:
    """Return the lines that aren't blank or a comment. A shell here-document is kept whole."""
    marks = {**dict.fromkeys(SLASHES, ("//", "/*")), **dict.fromkeys(BLOCKS, ("/*",)), **dict.fromkeys(DASHES, ("--",))}.get(suffix, ("#",))
    kept, end, inside = [], "", False
    for line in source.split("\n"):
        bare = line.strip()
        if end:                                 # in a here-document
            end = "" if bare == end else end
            kept.append(line)
        elif inside or ("/*" in marks and bare.startswith("/*") and not READ.match(line)):
            inside = "*/" not in bare
            if after := bare.partition("*/")[2].strip():
                kept.append(after)
        elif bare and (READ.match(line) or not bare.startswith(marks)):
            kept.append(line)
            if "#" in marks and (m := HEREDOC.search(line)):
                end = m[2]
    return kept


def code(name: str, data: bytes):
    """Return what has to stay the same in a file."""
    suffix = Path(name).suffix
    if suffix == ".py" or name in PYTHON:
        return python(data.decode())
    if suffix in EXACT:
        return data
    try:
        return lines(data.decode(), suffix)
    except UnicodeDecodeError:                  # a picture, a font
        return data


def main(args: list[str]) -> int:
    if len(args) not in (1, 2) or args[0].startswith("-"):
        print(__doc__)
        return 2
    base, *head = args
    bad = 0
    changes = git("diff", "--name-status", "--no-renames", "-z", base, *head).decode().split("\0")[:-1]
    for status, name in zip(changes[::2], changes[1::2]):
        if name.startswith("docs/") or name == "CHANGELOG.md":
            continue
        if status != "M":
            print(f"{name}: {'new' if status == 'A' else 'gone' if status == 'D' else 'not the same kind of file'}")
            bad = 1
            continue
        old = git("show", f"{base}:{name}")
        new = git("show", f"{head[0]}:{name}") if head else (REPO / name).read_bytes()
        if code(name, old) != code(name, new):
            print(f"{name}: the code differs")
            bad = 1
    return bad


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
