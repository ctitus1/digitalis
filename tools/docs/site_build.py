"""Build the site: the same pages as plain files.

The folder opens without a server and asks the network for nothing. Every page reads without its
script, which adds search, colours and keys.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import struct
import tempfile
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from functools import cache
from html import escape, unescape
from pathlib import Path
from typing import NamedTuple

import facts
import graph
import pages
import site_colour
from facts import REPO

from common.binds import KEYS, MODIFIERS

try:
    from markdown_it import MarkdownIt
    from pygments import highlight
    from pygments.formatters import HtmlFormatter
    from pygments.lexers import TextLexer, get_lexer_by_name, get_lexer_for_filename
    from pygments.util import ClassNotFound
except ImportError as e:
    raise facts.Missing(f"the site needs {e.name}. Run sudo apt install python3-markdown-it python3-pygments") from None

HERE = Path(__file__).resolve().parent / "site"
OUT = REPO / "build/docs"
ABOUT = ("CHANGELOG.md", "docs/style/index.html", "palette/report.md", "THIRD_PARTY.md", "AGENTS.md", "tests/session/README.md")
PICTURES = (".png", ".webp", ".avif", ".jpg", ".svg")
LONG_TITLE = 34                                 # letters. A longer one is cut at its bracket
MOST_SOURCE = 400_000                           # bytes of a source file that gets a page

HELD = {*MODIFIERS.values(), "Fn", "Left Ctrl", "Right Ctrl", "Left Shift"}
ALONE = {n.text for n in KEYS.values() if len(n.text) > 1} | {"PgUp", "PgDn", "Print Screen", *HELD}


class Page(NamedTuple):
    path: str               # from the repository's root
    to: str                 # in the site: "reference/keys.html"
    title: str
    group: str
    text: str


class Entry(NamedTuple):
    """What the search finds: a heading, or a row of a table."""
    page: int
    anchor: str
    name: str
    text: str
    row: bool


# ── which pages, and where they go
def place(path: str) -> str:
    """Return a page's path in the site."""
    if path in pages.INDEXES:
        return "index.html"
    return {"README.md": "overview.html"}.get(path) or re.sub(r"\.md$", ".html", path.removeprefix("docs/"))


def title(path: str, text: str) -> str:
    if path == "README.md":
        return "What it is"
    found = re.search(r"^# (.+)$", text, re.M) or re.search(r"<title>([^<]+)", text)
    name = re.sub(r"[`*]", "", unescape(found[1])) if found else Path(path).stem.capitalize()
    return name.partition(" (")[0] if len(name) > LONG_TITLE else name


def book() -> list[Page]:
    """Return the pages in reading order.

    That is the index, the README, the groups of docs.toml, then the rest.
    """
    texts = {**pages.pages(), "palette/report.md": facts.text("palette/report.md")}
    home = next(p for p in pages.INDEXES if p in texts)
    order = [(home, ""), ("README.md", "")]
    for g in facts.config()["group"]:
        for pattern in g["pages"]:
            order += [(str(p.relative_to(REPO)), g["name"]) for p in sorted((REPO / "docs").glob(pattern))]
    order += [(p, "About it") for p in ABOUT if p in texts]
    return [Page(p, place(p), "Contents" if p == home else title(p, texts[p]), group, texts[p]) for p, group in dict(order).items()]


# ── Markdown to HTML
def coloured(text: str, language: str, _attributes: str = "") -> str:
    try:
        return highlight(text, get_lexer_by_name({"sh": "bash"}.get(language, language)), HtmlFormatter(nowrap=True))
    except ClassNotFound:
        return escape(text)


def chord(text: str) -> str | None:
    """Return a shortcut as key caps, or None for text that isn't one."""
    *held, key = re.split(r"\+(?=.)", text.strip())
    if any(h not in HELD for h in held) or not (key in ALONE or held and (len(key) == 1 or re.fullmatch(r"F\d+", key))):
        return None
    return '<span class="keys">' + "<i>+</i>".join(f"<kbd>{escape(k)}</kbd>" for k in (*held, key)) + "</span>"


@cache
def markdown() -> MarkdownIt:
    md = MarkdownIt("commonmark", {"html": True, "highlight": coloured}).enable(["table", "strikethrough"])

    def code(_self, tokens, i, _options, _env) -> str:
        return chord(tokens[i].content) or f"<code>{escape(tokens[i].content, quote=False)}</code>"
    md.add_render_rule("code_inline", code)
    return md


def plain(token) -> str:
    """Return the text of an inline token as it reads."""
    return " ".join("".join(c.content if c.type in ("text", "code_inline") else " " if c.type in ("softbreak", "hardbreak") else ""
                            for c in token.children or ()).split())


class Body:
    """One page's text as HTML, with its headings and what the search finds in it."""

    def __init__(self, page: Page, number: int) -> None:
        self.contents: list[tuple[str, str, str]] = []      # tag, anchor, text
        self.entries: list[Entry] = []
        self.number, self.path = number, page.path
        self.graphs: list[str] = []
        text = re.sub(r'<!-- facts: diagram name="(\w+)" -->\n.*?\n<!-- /facts -->', self.drawn, page.text, flags=re.S)
        text = re.sub(r"<!--.*?-->\n?" if page.path != "docs/style/index.html" else r"(?!)", "", text, flags=re.S)
        self.tokens = markdown().parse(text)
        self.anchors()
        html = markdown().renderer.render(self.tokens, markdown().options, {})
        html = re.sub(r"<strong>([^<]+)</strong>", lambda m: chord(unescape(m[1])) or m[0], html)
        html = re.sub(r"<table>.*?</table>", self.table, html, flags=re.S)
        self.html = re.sub(r"<p>@@(\d+)@@</p>", lambda m: self.graphs[int(m[1])], html)

    def drawn(self, m: re.Match) -> str:
        g = graph.GRAPHS[m[1]]()
        name = {b.id: b.name for b in g.boxes}
        # The same in words, for a screen reader and in place of the drawing on a phone.
        said = ""
        for b in g.boxes:
            to = ", ".join(name[n] for a, n in g.arrows if a == b.id)
            said += f"<li><b>{escape(b.name)}</b> <small>{escape(', '.join(line.strip() for line in b.lines))}</small>" + f"<br>to {escape(to)}" * bool(to) + "</li>"
        self.graphs.append(f'<figure class="drawing"><div class="scroll">{graph.svg(g, m[1])}</div>'
                           f'<figcaption>{escape(g.title)}.</figcaption><ul class="said">{said}</ul></figure>')
        return f"\n@@{len(self.graphs) - 1}@@\n"

    def anchors(self) -> None:
        """Give headings, table rows and commands an anchor, and note what is under each."""
        seen: Counter = Counter()
        rows, cells, head, opened = 0, None, True, None
        for i, t in enumerate(self.tokens):
            if t.type == "heading_open":
                said = plain(self.tokens[i + 1])
                slug = re.sub(r"[^\w\- ]", "", self.tokens[i + 1].content.lower()).replace(" ", "-")
                anchor = f"{slug}-{seen[slug]}" if seen[slug] else slug
                seen[slug] += 1
                t.attrs["id"] = anchor
                said = said.lstrip("◢ ")
                self.contents.append((t.tag, anchor, said))
                self.entries.append(Entry(self.number, "" if t.tag == "h1" else anchor, said, "", False))
            elif t.type in ("thead_open", "tbody_open"):
                head = t.type == "thead_open"
            elif t.type == "table_close":
                # What follows a table belongs to its heading again, not to the last row.
                self.entries.append(Entry(self.number, self.contents[-1][1], self.contents[-1][2], "", False))
            elif t.type == "tr_open":
                cells, opened = [], t
            elif t.type == "tr_close":
                if not head and any(cells):
                    rows += 1
                    opened.attrs["id"] = f"row-{rows}"
                    self.entries.append(Entry(self.number, f"row-{rows}", cells[0] or cells[1], " · ".join(c for c in cells[1:] if c), True))
                cells = None
            elif t.type == "inline":
                said = plain(t)
                if cells is not None:
                    cells.append(said)
                elif re.fullmatch(r"\*\*`[^`]+`\*\*", t.content):   # a command, with its text in what follows
                    rows += 1
                    self.tokens[i - 1].attrs.update({"id": f"row-{rows}", "class": "command"})
                    self.entries.append(Entry(self.number, f"row-{rows}", said, "", True))
                elif self.entries and self.tokens[i - 1].type != "heading_open":
                    self.entries[-1] = self.entries[-1]._replace(text=f"{self.entries[-1].text} {said}".strip())

    @staticmethod
    def table(m: re.Match) -> str:
        """Return a table that can scroll on its own.

        Its cells know their column, for a narrow window.
        """
        heads = [re.sub(r"<[^>]+>", "", h) for h in re.findall(r"<th[^>]*>(.*?)</th>", m[0], re.S)]
        if not heads:                           # one of the README's, for pictures side by side
            return m[0].replace("<table", '<table class="pictures"', 1)
        column = -1
        first = re.findall(r"<tr[^>]*>\s*<td[^>]*>(.*?)</td>", m[0], re.S)
        counted = " count" * (any(first) and all(re.fullmatch(r"\d*", f) for f in first))

        def cell(c: re.Match) -> str:
            nonlocal column
            column = (column + 1) % len(heads)
            return f'<td data-head="{escape(heads[column])}"'
        return f'<div class="scroll"><table class="c{len(heads)}{counted}">{re.sub(r"<td", cell, m[0][7:])}</div>'


# ── a page of the site
class Links:
    """Where the links of the pages go.

    That is another page, a picture, a source file with a page of its own, or the web.
    """

    def __init__(self, book: list[Page], out: Path) -> None:
        self.to = {p.path: p.to for p in book}
        self.out = out
        self.sources: dict[str, str] = {}

    def turn(self, html: str, page: str, to: str) -> str:
        """Return the HTML with its links as they are from the page `to` of the site."""
        up = "../" * to.count("/")

        def link(m: re.Match) -> str:
            kind, target = m[1], unescape(m[2])
            if re.match(r"[a-z]+:|#|$", target):
                return m[0]
            path, _, anchor = target.partition("#")
            file = Path(os.path.normpath((REPO / page).parent / path))
            name = str(file.relative_to(REPO)) if file.is_relative_to(REPO) else ""
            if name in self.to:
                return f'{kind}="{up}{self.to[name]}{f"#{anchor}" * bool(anchor)}"'
            if file.suffix in PICTURES and file.is_file():
                picture = "picture/" + name.replace("docs/images/", "").replace("/", "-")
                if not (self.out / picture).exists():
                    (self.out / picture).parent.mkdir(exist_ok=True)
                    shutil.copyfile(file, self.out / picture)
                return f'{kind}="{up}{picture}"{size(file) * (kind == "src")}'
            if not name or not file.exists():
                raise facts.Missing(f"{page}: {target}: no such file")
            self.sources[name] = f"source/{name}.html"
            return f'{kind}="{up}{self.sources[name]}{f"#{anchor}" * bool(anchor)}"'
        return re.sub(r'\b(href|src)="([^"]*)"', link, html)


@cache
def size(picture: Path) -> str:
    """Return a picture's size as attributes, so that the text below it doesn't jump."""
    try:
        if picture.suffix == ".avif":               # Pillow often can't read these. Its ispe box has the size.
            w, h = struct.unpack(">4xII", picture.read_bytes().partition(b"ispe")[2][:12])
        else:
            from PIL import Image
            with Image.open(picture) as i:
                w, h = i.size
        return f' data-size="{w}x{h}" style="aspect-ratio:{w}/{h}" loading="lazy" decoding="async"'
    except (ImportError, OSError, struct.error):
        return ' loading="lazy" decoding="async"'


def shell(to: str, **parts: str) -> str:
    """Return page.html with its parts in."""
    up = "../" * to.count("/")
    html = (HERE / "page.html").read_text()
    return re.sub(r"\{\{(\w+)\}\}", lambda m: {"up": up, "version": version(), "body_class": "", "side": "", "contents": "", **parts}[m[1]], html)


@cache
def version() -> str:
    ubuntu, hyprland = facts.versions()
    number = re.search(r'^version = "(.+)"', facts.text("pyproject.toml"), re.M)[1]
    return f"Digitalis {number} · Ubuntu {ubuntu.version} · Hyprland {hyprland.version}"


def side(book: list[Page], here: Page) -> str:
    """Return the list of pages, by group.

    A group that another page lists is only shown there and on its own pages.
    """
    shut = {g["name"] for g in facts.config()["group"] if g.get("on", here.path) != here.path} - {here.group}
    out, group = [], None
    for p in (p for p in book if p.group not in shut):
        if p.group != group:
            out.append(f"<h2>{escape(p.group)}</h2>" * bool(p.group))
            group = p.group
        current = ' aria-current="page"' * (p == here)
        out.append(f'<a href="{"../" * here.to.count("/")}{p.to}"{current}>{escape(p.title)}</a>')
    return "".join(out)


def turned(book: list[Page], here: Page) -> str:
    """Return the links to the pages before and after."""
    i, up, out = book.index(here), "../" * here.to.count("/"), []
    for n, rel, word in ((i - 1, "prev", "Before"), (i + 1, "next", "Next")):
        if 0 <= n < len(book):
            out.append(f'<a rel="{rel}" href="{up}{book[n].to}"><small>{word}</small>{escape(book[n].title)}</a>')
    return "".join(out)


def written(book: list[Page], page: Page, body: Body, links: Links) -> str:
    """Return a page of the site."""
    home = page.to == "index.html"
    shown = [c for c in body.contents if c[0] in ("h2", "h3")]
    if len(shown) > 24:
        shown = [c for c in shown if c[0] == "h2"]
    contents = "".join(f'<a class="{tag}" href="#{anchor}">{escape(said)}</a>' for tag, anchor, said in shown) if len(shown) > 1 else ""
    html = body.html
    if home:
        claim = re.search(r"^\*\*(.+?)\*\*$", facts.text("README.md"), re.M)[1]
        html = (HERE / "home.html").read_text().replace("{{claim}}", escape(claim)) + re.sub(r"<h1.*?</h1>", "", html, count=1, flags=re.S)
    first = re.search(r"<p>(.+?)</p>", body.html, re.S)
    about = " ".join(re.sub(r"<[^>]+>", "", first[1]).split()) if first else ""
    origin = os.path.relpath(REPO / page.path, (OUT / page.to).parent)
    return shell(page.to, title=escape(f"{page.title} · Digitalis" if not home else "Digitalis · docs"), about=about, body=links.turn(html, page.path, page.to),
                 side=side(book, page), contents=contents, body_class="home" if home else "", group=escape(page.group), name=escape(page.title),
                 turn=turned(book, page), origin=f'<a href="{origin}">{escape(page.path)}</a>')


def source(name: str, to: str) -> str:
    """Return the page of a source file, or of a folder's list."""
    file = REPO / name
    if file.is_dir():
        text = "\n".join(sorted(f.name + "/" * f.is_dir() for f in file.iterdir() if f.name != "__pycache__"))
        code = escape(text)
    else:
        text = file.read_text(errors="replace")[:MOST_SOURCE]
        try:
            lexer = get_lexer_for_filename(name, stripnl=False)
        except ClassNotFound:
            lexer = TextLexer(stripnl=False)
        code = highlight(text, lexer, HtmlFormatter(nowrap=True))
        code = "".join(f'<span id="L{i}">{line}</span>\n' for i, line in enumerate(code.rstrip("\n").split("\n"), 1))
    return shell(to, title=escape(f"{name} · Digitalis"), about="", body_class="source", group="", name=escape(name), turn="", origin="",
                 body=f"<h1>{escape(name)}</h1><pre><code>{code}</code></pre>")


def style_sheet(page: Page, links: Links) -> str:
    """Return docs/style/index.html with its links turned. It has a look and a script of its own."""
    return links.turn(page.text, page.path, page.to)


# ── the whole
def answers(entries: list[Entry], body: Body, there: list[Page]) -> list[Entry]:
    """Return the index page's rows that ask for something, each leading to its answer.

    The rest of it is in the other pages.
    """
    number = {p.to: i for i, p in enumerate(there)}
    found = []
    for row, cells in re.findall(r'<tr id="(row-\d+)">(.*?)</tr>', body.html, re.S):
        to = re.search(r'href="([^"#]+)(?:#([^"]*))?"', cells)
        e = next(e for e in entries if e.anchor == row)
        if to and (page := number.get(place(os.path.normpath(Path(body.path).parent / to[1])))) and there[page].title != e.name:
            found.append(e._replace(page=page, anchor=to[2] or "", row=True))
    return found


def llms(book: list[Page], out: Path) -> str:
    """Return the pages for a program that reads: links to the Markdown, with what each is about."""
    lines = ["# Digitalis", "", f"> {version()}. The tables in these pages are filled from the code and checked against it.", ""]
    for i, p in enumerate(book):
        if p.group and p.group != book[i - 1].group:
            lines += ["", f"## {p.group}", ""]
        lines.append(f"- [{p.title}]({os.path.relpath(REPO / p.path, out)})")
    return "\n".join(lines) + "\n"


def build(out: Path = OUT) -> tuple[int, int]:
    """Build the site into a new folder beside `out`, then swap the two.

    Return how many pages and source files it has.
    """
    out.parent.mkdir(parents=True, exist_ok=True)
    new = Path(tempfile.mkdtemp(prefix=f".{out.name}-", dir=out.parent))
    try:
        new.chmod(0o755)
        there = book()
        links, entries = Links(there, new), []
        for i, page in enumerate(there):
            if page.path.endswith(".html"):
                html = style_sheet(page, links)
            else:
                body = Body(page, i)
                entries += answers(body.entries, body, there) if page.to == "index.html" else body.entries
                html = written(there, page, body, links)
            (new / page.to).parent.mkdir(parents=True, exist_ok=True)
            (new / page.to).write_text(html)
        with ProcessPoolExecutor(max_workers=min(8, os.cpu_count() or 1)) as pool:
            made = dict(links.sources)
            for (_name, to), html in zip(made.items(), pool.map(source, made, made.values(), chunksize=4)):
                (new / to).parent.mkdir(parents=True, exist_ok=True)
                (new / to).write_text(html)
        (new / "site.css").write_text(site_colour.css() + (HERE / "site.css").read_text())
        (new / "site.js").write_text(f"const MODES={json.dumps({m.id: m.name for m in facts.modes()})};\n" + (HERE / "site.js").read_text())
        (new / "hues.js").write_text(site_colour.script())
        found = [[p.title, p.to, p.group] for p in there], [[e.page, e.anchor, e.name, e.text, int(e.row)] for e in entries if e.name or e.text]
        (new / "index.js").write_text(f"INDEX={json.dumps(found, ensure_ascii=False, separators=(',', ':'))};\n")
        shutil.copyfile(REPO / "widgets/wall/stills/rain.webp", new / "picture/still.webp")
        (new / "llms.txt").write_text(llms(there, OUT))
        old = out.with_name(f".{out.name}-old")
        shutil.rmtree(old, ignore_errors=True)
        if out.exists():
            out.rename(old)
        new.rename(out)
        shutil.rmtree(old, ignore_errors=True)
        return len(there), len(links.sources)
    finally:
        shutil.rmtree(new, ignore_errors=True)
