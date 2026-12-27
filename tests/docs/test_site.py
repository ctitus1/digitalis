#!/usr/bin/env python3
"""The site: every link leads somewhere, and nothing needs the network.

Its text is readable in every hue, dark and light.
"""
import contextlib
import io
import json
import re
import shutil
import subprocess
import sys
import tempfile
from collections import Counter
from html.parser import HTMLParser
from importlib.util import find_spec
from pathlib import Path
from urllib.parse import unquote

REPO = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(REPO / d) for d in ("tests/core", "tools/docs", "lib")]
from _sandbox import sandbox  # noqa: E402

LOADS = {("script", "src"), ("img", "src"), ("link", "href"), ("source", "src"), ("video", "src"), ("iframe", "src")}


class Read(HTMLParser):
    """What a page links to, what it loads, and its ids."""

    def __init__(self, page: Path) -> None:
        super().__init__()
        self.links, self.loads, self.ids = [], [], Counter()
        self.feed(page.read_text())

    def handle_starttag(self, tag: str, attrs: list) -> None:
        for name, value in attrs:
            if name == "id":
                self.ids[value] += 1
            elif (tag, name) in LOADS:
                self.loads.append(value)
            elif name == "href":
                self.links.append(value)


def check_links(out: Path) -> list[str]:
    pages = {p: Read(p) for p in out.rglob("*.html")}
    bad = []
    for page, read in pages.items():
        name = page.relative_to(out)
        bad += [f"{name}: id {i!r} twice" for i, n in read.ids.items() if n > 1]
        bad += [f"{name}: loads {u} from the network" for u in read.loads if re.match(r"(\w+:)?//", u)]
        for link in [*read.links, *read.loads]:
            if re.match(r"\w+:", link):
                continue
            path, _, anchor = link.partition("#")
            to = (page.parent / unquote(path)).resolve() if path else page
            if not to.exists():
                # The foot of a page leads out of build/docs to its Markdown. From here that is
                # another place.
                if not path.endswith((".md", ".toml")) or not path.startswith("../"):
                    bad.append(f"{name}: {link}: no such file")
            elif anchor and to in pages and unquote(anchor) not in pages[to].ids and not str(name).startswith("source/"):
                bad.append(f"{name}: {link}: no such part")
    for sheet in (out / "site.css", out / "site.js", out / "index.js"):
        if m := re.search(r"url\((?!picture/)[^)]*\)|@import|https?://[^\"' ]+\.(?:js|css|woff2?)", sheet.read_text()):
            bad.append(f"{sheet.name}: {m[0]}")
    return bad


def check_search(out: Path) -> None:
    pages, entries = json.loads((out / "index.js").read_text().removeprefix("INDEX=").rstrip(";\n"))
    ids = {to: Read(out / to).ids for _title, to, _group in pages}
    lost = [e for e in entries if e[1] and e[1] not in ids[pages[e[0]][1]]]
    assert not lost, lost[:3]
    said = {(pages[p][0], name) for p, _anchor, name, _text, _row in entries}
    assert ("Shortcuts", "Super+T") in said and ("Commands", "digitalis theme list") in said, "a row of a table and a command are found"


# What people type, and the title or the row that has to be among the first three.
ASKED = {"how do I change the keyboard language": "Change the keyboard layout", "second monitor": "Use a second screen", "minimize": "To minimise a window",
         "where are my screenshots": "Take a screenshot or record the screen", "autostart": "digitalis autostart", "start a program at login": "Start a program when you log in", "uninstall": "Remove it", "customize the bar": "Bar and panels", "mirror the screen": "Duplicate",
         "natural scrolling": "Scroll the other way, or speed up the pointer", "wifi password": "Join a network", "super+t": "Super+T", "black screen": "A black screen after login, or the desktop comes and goes"}
ASK = """
const read = f => new TextDecoder().decode(imports.gi.GLib.file_get_contents(f)[1])
const js = read(ARGV[0] + "/site.js"), [pages, entries] = eval(read(ARGV[0] + "/index.js").replace("INDEX=", "").replace(/;\\s*$/, ""))
const [fold, asked, rank] = eval(`(() => { ${js.slice(js.indexOf("const fold"), js.indexOf("const lit"))}; return [fold, asked, rank] })()`)
const all = entries.map(([p, anchor, name, text, row]) => ({ anchor, row, name: fold(name), text: fold(text), page: fold(pages[p][0]), group: pages[p][2], shown: name || pages[p][0] }))
print(JSON.stringify(ARGV.slice(1).map(q => rank(all, asked(q)).slice(0, 3).map(x => x[1].shown))))
"""


def check_answers(out: Path) -> list[str]:
    """Ask the site's own search what people ask."""
    if not (gjs := shutil.which("gjs", path="/usr/bin")):
        print("skipped: the answers of the site's search (sudo apt install gjs)")
        return []
    (out / "ask-test.js").write_text(ASK)
    done = subprocess.run([gjs, str(out / "ask-test.js"), str(out), *ASKED], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    return [f"{q!r} finds {got}, and not {want!r}" for (q, want), got in zip(ASKED.items(), json.loads(done.stdout), strict=True) if want not in got]


def check_colours() -> list[str]:
    import site_colour
    bad = []
    for name, tones in [*site_colour.modes().items(), *enumerate(site_colour.hues())]:
        for tone, tok in zip(("dark", "light"), tones):
            for text, ground, least in site_colour.PAIRS:
                if (lc := abs(site_colour.palette.apca_lc(tok[text], tok[ground]))) < least:
                    bad.append(f"{tone} {name}: {text} on {ground} is Lc {lc:.1f}, under {least}")
    return bad


def check_command(home: Path) -> None:
    """`digitalis docs WORDS` builds what is missing, once, and opens the search for the words."""
    from digitalis import docs
    opened, built = [], []
    docs.SITE = home / "site"
    docs.SITE.mkdir()
    docs.build = lambda: (built.append(1), (docs.SITE / "index.html").write_text("x"))
    docs.have, docs.spawn = lambda _name: True, lambda *cmd: opened.append(cmd)
    with contextlib.redirect_stdout(io.StringIO()):
        docs.cmd_docs([])
        docs.cmd_docs(["second", "</script>"])
    assert len(built) == 1, "nothing changed, so nothing is built again"
    assert [Path(cmd[1]).name for cmd in opened] == ["index.html", "ask.html"], opened
    asked = (docs.SITE / "ask.html").read_text()
    assert "second \\u003c/script>" in asked and asked.count("</script>") == 1, asked


def main() -> int:
    home = sandbox()
    check_command(Path(home))
    if bad := check_colours():
        print("\n".join(bad[:10]))
        return 1
    if not find_spec("markdown_it") or not find_spec("pygments"):
        print("skipped: the site (sudo apt install python3-markdown-it python3-pygments)")
        return 0
    with tempfile.TemporaryDirectory(prefix="dg-site-") as tmp:
        out = Path(tmp) / "site"
        r = subprocess.run([sys.executable, str(REPO / "tools/docs"), "site", str(out)], capture_output=True, text=True)
        assert r.returncode == 0, r.stdout + r.stderr
        check_search(out)
        bad = check_links(out) + check_answers(out)
        print("\n".join(bad[:20]) or "site: ok")
        return bool(bad)


if __name__ == "__main__":
    sys.exit(main())
