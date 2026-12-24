"""Pages that take their facts from the code, and what Tab offers in zsh.

    python3 tools/docs write              fill the marked regions of every page and config/zsh/_digitalis, then check
    python3 tools/docs check              fail if one is behind the code, or a link, a command, an example or an import is wrong
    python3 tools/docs json [NAME [PART]]    the facts themselves: `json keys Windows`, `json effects blocks`
    python3 tools/docs site [FOLDER]      the pages as a site, in build/docs or FOLDER. `digitalis docs` opens it

A region is what stands between <!-- facts: NAME argument="VALUE" --> and <!-- /facts -->. Never edit it by hand:
change the source named by `tools/docs json`, then run write.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import completion
import facts
import pages


def write() -> None:
    """Fill every page and the completion.

    If one of them asks for something that isn't there, write nothing.
    """
    # Twice: the index repeats the first lines of other pages, which may hold a count.
    for _pass in range(2):
        texts = pages.pages()
        for page, text in pages.filled(texts).items():
            if text != texts[page]:
                (facts.REPO / page).write_text(text)
                print(f"{page}: filled")
    if completion.behind():
        (facts.REPO / completion.FILE).write_text(completion.fill())
        print(f"{completion.FILE}: filled")


def check() -> list[str]:
    """Return what is wrong with the pages and the completion."""
    texts = pages.pages()
    filled = pages.filled(texts)
    return [b for page in texts for b in pages.behind(page, texts[page], filled[page])] + pages.problems(filled) + completion.behind()


def show(args: list[str]) -> int:
    """Print the names of the facts, one fact, or the records of one that have a value."""
    if not args:
        for name, read in facts.FACTS.items():
            print(f"{name:10} {len(read()):4}  {read.__doc__}")
        return 0
    if args[0] not in facts.FACTS:
        sys.exit(f"tools/docs: no fact {args[0]!r}. There are {', '.join(facts.FACTS)}")
    records = facts.matching(args[0], " ".join(args[1:])) if args[1:] else facts.FACTS[args[0]]()
    if not records:
        sys.exit(f"tools/docs: no record of {args[0]} has the value {' '.join(args[1:])!r}")
    print(json.dumps(facts.plain(records), ensure_ascii=False, indent=1))
    return 0


def site(folder: str = "") -> int:
    """Build the site, for which alone two packages are needed."""
    import site_build
    out = Path(folder).resolve() if folder else site_build.OUT
    made, sources = site_build.build(out)
    print(f"{out}/index.html: {made} pages and {sources} source files")
    return 0


def main(args: list[str]) -> int:
    try:
        if args[:1] == ["json"]:
            return show(args[1:])
        if args[:1] == ["site"] and len(args) < 3:
            return site(*args[1:])
        if args not in (["write"], ["check"]):
            print(__doc__)
            return 2
        if args == ["write"]:
            write()
        bad = check()
    except facts.Missing as e:
        bad = [str(e)]
    print("\n".join(bad) or "the pages are as the code has it")
    return bool(bad)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
