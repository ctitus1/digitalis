"""`digitalis docs`: open the documentation in the browser, and build it first if it is outdated."""
from __future__ import annotations

import json
import os
import subprocess
import sys

from .base import REPO, Fail
from .proc import have, spawn

# Not in ~/.cache: Ubuntu's Firefox can't open files in a hidden folder.
SITE = REPO / "build/docs"
SOURCES = ("*.md", "docs/**/*.md", "docs/docs.toml", "docs/images/*", "docs/style/*", "palette/*.md", "palette/spec.toml", "tests/session/*.md",
           "tools/docs/**/*")


def behind() -> bool:
    """Return whether a page, or what draws them, has changed since the site was built."""
    try:
        built = (SITE / "index.html").stat().st_mtime
    except OSError:
        return True
    return any(f.stat().st_mtime > built for pattern in SOURCES for f in REPO.glob(pattern) if "__pycache__" not in f.parts)


def build() -> None:
    r = subprocess.run([sys.executable, str(REPO / "tools/docs"), "site"], capture_output=True, text=True)
    if r.returncode:
        said = (r.stdout + r.stderr).strip().splitlines() or ["no reason given"]
        raise Fail(f"Couldn't build the pages: {said[-1]}\n  They're also plain text, in {REPO / 'docs'}")


def cmd_docs(args: list[str]) -> None:
    if behind():
        there = next(d for d in (SITE, *SITE.parents) if d.exists())
        if not os.access(there, os.W_OK):
            raise Fail(f"The pages can't be built, because {there} can't be written.\n  They're also plain text, in {REPO / 'docs'}")
        build()
    page = SITE / "index.html"
    if args:
        # xdg-open takes a file, and no question after it. This page asks it.
        page = SITE / "ask.html"
        words = json.dumps(" ".join(args)).replace("<", "\\u003c")
        page.write_text(f'<!DOCTYPE html><meta charset="utf-8"><title>Digitalis</title>'
                        f'<script>location.replace("index.html?q=" + encodeURIComponent({words}))</script>\n')
    print(page)
    if have("xdg-open"):
        spawn("xdg-open", str(page))
