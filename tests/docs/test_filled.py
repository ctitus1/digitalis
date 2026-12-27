#!/usr/bin/env python3
# long, covers: tools/docs/ docs/docs.toml
"""tools/docs on a copy of the repository.

It fills a page, and each way of getting code and page apart fails the check.
"""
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
sys.path.insert(0, str(REPO / "tools/docs"))
import facts  # noqa: E402
import views  # noqa: E402

PAGE = "docs/develop/filled.md"
PICTURES = (".avif", ".webp", ".png", ".jpg", ".otf", ".ttf", ".bin")
failed: list[str] = []


def copy(to: Path) -> None:
    """Copy the repository as it is here, without its pages. The pictures are empty files."""
    tracked = subprocess.run(["git", "-C", str(REPO), "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
                             capture_output=True, text=True, check=True).stdout
    for name in tracked.split("\0"):
        if (REPO / name).is_file() and not name.endswith((".md", ".html")):
            (to / name).parent.mkdir(parents=True, exist_ok=True)
            if name.endswith(PICTURES):
                (to / name).touch()
            else:
                shutil.copyfile(REPO / name, to / name)


def stubs(tree: Path) -> None:
    """Write a short page for each one that a comment in the code names, with the headings it names."""
    named: dict[str, set] = {}
    for source in facts.comments().values():
        for name, anchor in re.findall(r"(docs/[\w/-]+\.md)(?:#([\w-]+))?", source):
            named.setdefault(name, set()).add(anchor)
    for name, anchors in named.items():
        (tree / name).parent.mkdir(parents=True, exist_ok=True)
        (tree / name).write_text(f"# {Path(name).stem}\n\nA page.\n" + "".join(f'\n<a id="{a}"></a>\n' for a in sorted(anchors - {""})))


def tool(tree: Path, *args: str) -> tuple[int, str]:
    r = subprocess.run([sys.executable, str(tree / "tools/docs"), *args], capture_output=True, text=True,
                       env={**os.environ, "DIGITALIS_REPO": "/nonexistent"})
    return r.returncode, r.stdout + r.stderr


def check(what: str, ok: bool, more: str = "") -> None:
    if not ok:
        failed.append(what)
        print(f"FAIL {what}\n{more}")


def line_of(text: str, words: str) -> int:
    return next(n for n, line in enumerate(text.split("\n"), 1) if words in line)


def mistakes(page: str) -> list[tuple]:
    """Return (what, file, old, new, words the message must have) for each mistake.

    An old of "" appends.
    """
    key = facts.keys()[0]
    section = facts.keys()[-1].section
    effect = next(e for e in facts.effects() if e.kind == "layer")
    other = facts.files()[0]
    here = f"{PAGE}:{{}}: "
    return [
        ("a shortcut reworded", "config/hypr/binds.conf", f", {key.action[0].lower()}{key.action[1:]}, ", ", another action, ", [here.format(line_of(page, f"| {key.action} |")), "nother action"]),
        ("a section renamed", "config/hypr/binds.conf", f"── {section[0].lower()}{section[1:]}", "── renamed",
         [here.format(line_of(page, f'section="{section}"')), 'section="Renamed"']),
        ("an effect described anew", effect.file, effect.about, "Something else.", [here.format(line_of(page, effect.about)), "Something else."]),
        ("a setting added", "widgets/common/settings.py", "SETTINGS = (", "SETTINGS = (\n    Setting('brand_new', 7, (1, 9), 'New', ''),", [PAGE, "`brand_new`"]),
        ("a template's output moved", "templates/manifest.toml", other.path.replace("~/.config/digitalis/current", "@current"), "@current/moved.conf",
         [here.format(line_of(page, f"| `{Path(other.path).name}` |")), "moved.conf"]),
        ("a file whose writer no longer names it", "lib/digitalis/games.py", "games.json", "toys.json", ["templates/manifest.toml", "games.json"]),
        ("a filled row edited by hand", PAGE, f"| {key.action} |", "| My own words |", [here.format(line_of(page, f"| {key.action} |")), "My own words"]),
        ("a region taken out", PAGE, '<!-- facts: effects kind="layer" -->', '<!-- facts: effects kind="video" -->', ['effects kind="layer"']),
        ("a count edited by hand", PAGE, f"-->{len(facts.effects())}<!--/n-->", "-->3<!--/n-->", [f"{PAGE}:3: "]),
        ("a view nobody has", PAGE, "facts: modes", "facts: moods", [here.format(line_of(page, "facts: modes")), "moods"]),
        ("a region that never ends", PAGE, "<!-- /facts -->", "", [PAGE, "is missing"]),
        ("an import upwards", "lib/digitalis/state.py", "", "\nfrom . import cli\n", ["lib/digitalis/state.py", "Entry"]),
        ("a module without an area", "lib/digitalis/brand_new.py", "", "", ["docs/docs.toml", "brand_new"]),
        ("a page without a group", "docs/brand_new.md", "", "# New\n", ["docs/docs.toml", "docs/brand_new.md"]),
        ("a link to nowhere", PAGE, "", "\n[Gone](gone.md)\n", [f"{PAGE}:", "gone.md: no such file"]),
        ("a link to no heading", PAGE, "", "\n[Gone](#gone)\n", [f"{PAGE}:", "#gone: no such heading"]),
        ("an example that can't be right", PAGE, "", "\n```toml\na = = 1\n```\n", [f"{PAGE}:", "toml example"]),
        ("a command that doesn't exist", PAGE, "", "\nRun `digitalis thme next`.\n", [f"{PAGE}:", "digitalis thme next"]),
        ("a shortcut that doesn't exist", PAGE, "", "\nPress `Super+Alt+F9`.\n", [f"{PAGE}:", "Super+Alt+F9"]),
        ("a panel that doesn't exist", "docs/guides/new.md", "", "# New\n\nIt's in the **LIGHTING** panel.\n", ["docs/guides/new.md:3: ", "LIGHTING"]),
        ("a button that doesn't exist", "docs/guides/new.md", "", "# New\n\nClick **PAINT IT**.\n", ["docs/guides/new.md:3: ", "PAINT IT"]),
        ("a row that doesn't exist", "docs/guides/new.md", "", "# New\n\nPick *Keyboard lights*.\n", ["docs/guides/new.md:3: ", "Keyboard lights"]),
        ("an installer's option reworded", "install/install.sh", "and do none of it.", "and do nothing.", [here.format(line_of(page, "and do none of it.")), "do nothing."]),
        ("a form with a new word", "lib/digitalis/commands.py", "", "\nUSES = (*USES, use('gaps', 'wider', 'nothing', 'More space.'))\n", ["config/zsh/_digitalis"]),
        ("a comment that names no page", "lib/digitalis/state.py", "", "\n# Why: docs/decisions/9999-gone.md\n", ["lib/digitalis/state.py", "9999-gone.md: no such page"]),
        ("a comment that names no heading", "lib/digitalis/state.py", "", f"\n# Why: {PAGE}#gone\n", ["lib/digitalis/state.py", "#gone: no such heading"]),
        ("a command that only a recipe's page may name", PAGE, "", "\nRun `digitalis tides`.\n", [f"{PAGE}:", "digitalis tides"]),
        ("a private path", PAGE, "", "\nSee /home/somebody/notes.\n", [f"{PAGE}:", "/home/somebody"]),
    ]


def make(tree: Path, todo: list[tuple]) -> None:
    """Make one mistake after the other in this copy, and look for what `check` says of it. Others take from `todo` too."""
    while True:
        try:
            what, name, old, new, words = todo.pop()
        except IndexError:
            return
        path = tree / name
        was = path.read_text() if path.exists() else None
        if old and old not in was:
            check(f"{what}: {old!r} isn't in {name}", False)
            continue
        path.write_text(was.replace(old, new, 1) if old else (was or "") + new)
        rc, said = tool(tree, "check")
        check(what, rc == 1 and all(w in said for w in words) and "Traceback" not in said, f"exit {rc}, wanted {words}\n{said}")
        path.unlink() if was is None else path.write_text(was)


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="dg-docs-") as d:
        tree = Path(d, "first")
        copy(tree)
        stubs(tree)
        toml = tree / "docs/docs.toml"
        toml.write_text('[[group]]\nname = "Only"\npages = ["*/*.md"]\n' + "".join(toml.read_text().partition("[[area]]")[1:]))
        (tree / PAGE).parent.mkdir(parents=True, exist_ok=True)
        marks = [f"<!-- facts: {views.mark(name, part)} -->\n<!-- /facts -->\n" for name in views.VIEWS for part in views.parts(name)]
        example = "```md\n<!-- facts: nothing -->\n```\n"
        (tree / PAGE).write_text("# Filled\n\nThere are <!--n:effects-->0<!--/n--> effects.\n\n" + example + "\n" + "\n".join(marks))
        rc, said = tool(tree, "write")
        page = (tree / PAGE).read_text()
        check("write fills an empty page", rc == 0 and f"{PAGE}: filled" in said, said)
        check("an example of a mark is left alone", example in page)
        check("every record is on the page", all(x in page for x in [k.action for k in facts.keys()] + [f"`{e.id}`" for e in facts.effects()]
                                                 + [f"`{s.key}`" for s in facts.settings()] + [m.name for m in facts.modes()]))
        rc, said = tool(tree, "check")
        check("and the check passes", rc == 0, said)
        again = tool(tree, "write")[1]
        check("a second write changes nothing", "filled" not in again, again)

        todo, hands = mistakes(page), max(1, min(6, (os.cpu_count() or 4) // 4))
        jobs = []
        with ThreadPoolExecutor(hands) as pool:
            for i in range(hands):
                shutil.copytree(tree, Path(d, f"copy{i}"))
                jobs.append(pool.submit(make, Path(d, f"copy{i}"), todo))
            for job in jobs:
                job.result()
        (tree / PAGE).write_text(page + "\n<!-- adds: tides Super+Alt+U -->\nRun `digitalis tides`, or press `Super+Alt+U`.\n")
        check("a word and a shortcut that a recipe adds are known on its page", tool(tree, "check")[0] == 0)
        (tree / PAGE).write_text(page)
        check("put back, the check passes", tool(tree, "check")[0] == 0)

    rc, said = tool(REPO, "json", "keys", "super+t")
    check("json gives a part", rc == 0 and [k["chord"] for k in json.loads(said)] == ["Super+T"], said)
    rc, said = tool(REPO, "json", "keys", "nothing like it")
    check("json says when there is none", rc == 1 and "no record" in said, said)

    print(f"{len(failed)} failed" if failed else "filled pages: ok")
    return bool(failed)


if __name__ == "__main__":
    sys.exit(main())
