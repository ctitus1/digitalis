"""Facts as Markdown.

A page asks for a view with a mark, and tools/docs fills what is between the marks.

    <!-- facts: keys section="Windows" -->
    <!-- /facts -->

@view names a view's argument and the values it can have. The check wants each of them on some page
once one of them is.
"""
from __future__ import annotations

import json
import re
import textwrap
from pathlib import Path

import facts
import graph
from facts import REPO, Missing

VIEWS: dict = {}            # name -> function
PARTS: dict = {}            # name -> (argument, function for its values) or None


def view(**argument):
    """Register a view. Give at most one argument, as NAME=function that returns its values."""
    def add(fn):
        name = fn.__name__
        VIEWS[name], PARTS[name] = fn, next(iter(argument.items()), None)
        return fn
    return add


def parts(name: str) -> list[dict]:
    """Return the arguments with which a view shows everything it has."""
    if PARTS[name] is None:
        return [{}]
    argument, values = PARTS[name]
    return [{argument: v} for v in dict.fromkeys(values())]


def render(name: str, arguments: dict, page: str) -> str:
    """Return the Markdown of one view.

    `page` is the path of the page it's for, from the repository's root.
    """
    if name not in VIEWS:
        raise Missing(f"no view {name!r}. There are {', '.join(sorted(VIEWS))}")
    if arguments not in (there := parts(name)):
        raise Missing(f"{name} can be {' | '.join(mark(name, a) for a in there)}")
    return VIEWS[name](page, *arguments.values())


def mark(name: str, arguments: dict) -> str:
    return " ".join([name, *(f'{k}="{v}"' for k, v in arguments.items())])


# ── pieces
def plain(cell: str) -> str:
    """Return the cell with each `<` outside code escaped, unless it begins a link. A page would take `<name>` for HTML."""
    return "".join(part if i % 2 else re.sub(r"<(?!https?:)", "&lt;", part) for i, part in enumerate(re.split(r"(`+.+?`+)", cell)))


def table(head: tuple[str, ...], rows) -> str:
    """Return a table without the columns that are empty in every row."""
    rows = [tuple(plain(c).replace("|", "\\|").replace("\n", " ") for c in row) for row in rows]
    kept = [i for i in range(len(head)) if any(row[i] for row in rows)]
    lines = [f"| {' | '.join(row[i] for i in kept)} |\n" for row in (head, *rows)]
    return "".join([lines[0], "|" + "---|" * len(kept) + "\n", *lines[1:]])


def code(s: object) -> str:
    return f"`` {s} ``" if "`" in str(s) else f"`{s}`"


def codes(values) -> str:
    return ", ".join(map(code, values))


def link(label: str, target: str, page: str) -> str:
    """Return a link from a page to a file, both given from the repository's root."""
    return f"[{label}]({(REPO / target).relative_to((REPO / page).parent, walk_up=True)})"


# ── shortcuts
def chords(actions: list[list[facts.Key]]) -> str:
    """Return a row's keys, with what they share only once.

    Examples: `Super+Q` or `Alt+F4`; `Super+Left`, `Right`, `Up`, `Down`; `Super+1` … `Super+0`.
    """
    from common import binds
    out = []
    for part in binds.parts([[k.stroke for k in keys] for keys in actions]):
        names = [binds.name(k).text for k in part.keys]
        first = "+".join([*part.mods, names[0]])
        out.append(f"{code(first)} … {code('+'.join([*part.mods, names[-1]]))}" if part.run else codes([first, *names[1:]]))
    return " or ".join(out)


@view(section=lambda: [k.section for k in facts.keys()])
def keys(_page: str, section: str) -> str:
    from common import binds
    rows = binds.alike([k for k in facts.keys() if k.section == section], lambda k: k.action)
    return table(("Shortcut", "Action"), ((chords([*binds.alike(ks, lambda k: (k.dispatcher, k.argument)).values()]), action)
                                          for action, ks in rows.items()))


# ── tables
@view(kind=lambda: [e.kind for e in facts.effects()])
def effects(_page: str, kind: str) -> str:
    return table(("Name", "ID", "What you see", "Settings"),
                 ((f"**{e.name}**", code(e.id), e.about, ", ".join(p.label for p in e.params)) for e in facts.effects() if e.kind == kind))


@view(place=lambda: [f.place for f in facts.files()])
def files(page: str, place: str) -> str:
    """The files of one place, by their names alone where the place is one folder."""
    folder = {"current": "~/.config/digitalis/current/", "runtime": "$XDG_RUNTIME_DIR/digitalis/"}.get(place, "")
    rows = [f for f in facts.files() if f.place == place]
    rendered = any(f.templates for f in rows)

    def source(f: facts.File) -> str:
        if f.templates:
            return ", ".join(link(code(t), f"templates/{t}", page) for t in f.templates)
        return link(code(Path(f.by).name), f.by, page) if rendered or place == "runtime" else ""
    return table(("File", "What it is", "Made from" if rendered else "Written by", "From when"),
                 ((code(f.path.removeprefix(folder)), f.about, source(f), f.takes_effect) for f in rows))


def named(records: list[facts.Named], head: tuple[str, ...] = ("Name", "What you see", "Names in commands")) -> str:
    return table(head, ((f"**{r.name}**", r.about, codes((r.id, *r.aliases))) for r in records))


@view()
def scenes(_page: str) -> str:
    return named(facts.scenes(), ("Scene", "What you see", "Names in commands"))


@view()
def screen_effects(_page: str) -> str:
    return named(facts.screen_effects(), ("Effect", "What you see", "Name in commands"))


@view(group=lambda: [r.group for r in facts.lighting()])
def lighting(_page: str, group: str) -> str:
    return named([r for r in facts.lighting() if r.group == group], ("Layer", "What the keys do", "Names in commands"))


@view(group=lambda: [c.group for c in facts.commands()])
def commands(_page: str, group: str) -> str:
    """The forms of a group with a line each, then the ones that there is more to say about."""
    forms = [c for c in facts.commands() if c.group == group]
    more = [f"\n**{code(c.form)}**\n\n{prose(c)}" for c in forms if c.detail or c.example]
    return table(("Command", "What it does"), ((code(c.form), c.summary) for c in forms)) + "".join(more)


@view()
def changes(_page: str) -> str:
    """What the `changes` of a form can be, for scripts."""
    from digitalis.commands import CHANGES
    return table(("`changes`", "What the form does"), ((code(name), about) for name, about in CHANGES.items()))


def prose(c: facts.Command) -> str:
    """Return what a command does as Markdown: paragraphs, and a list in columns as it stands."""
    first, *more = c.detail or ("",)
    text = [c.summary, first, *more] if "  " in first else [f"{c.summary} {first}".strip(), *more]
    out = [f"```text\n{p}\n```" if "  " in p else textwrap.fill(p, PROSE, break_long_words=False, break_on_hyphens=False) for p in text if p]
    return "\n\n".join(out + [f"Example: {code(c.example)}"] * bool(c.example)) + "\n"


@view()
def modes(_page: str) -> str:
    return table(("Mode", "What it looks like", "Accent", "Names in commands"),
                 ((f"**{m.name}**", m.about, code(m.accent) if m.accent else "changes", codes((m.id, *m.aliases))) for m in facts.modes()))


@view()
def mode_notes(_page: str) -> str:
    """Return the modes with the line each has in the menu, for a page that only shows them."""
    return table(("Mode", "Its colour"), ((f"**{m.name}**", m.about) for m in facts.modes()))


@view(name=lambda: graph.GRAPHS)
def diagram(_page: str, name: str) -> str:
    """The site draws it itself, from the same facts."""
    return f"```mermaid\n{graph.mermaid(graph.GRAPHS[name]())}\n```\n"


@view()
def modules(_page: str) -> str:
    by_area: dict[str, list] = {}
    for m in facts.modules():
        by_area.setdefault(m.area, []).append(m)
    return table(("Area", "Module", "What it does"),
                 ((area if not i else "", f"[`{m.name}`](../../lib/digitalis/{m.name}.py)", m.about) for area, ms in by_area.items() for i, m in enumerate(ms)))


@view()
def common(page: str) -> str:
    return table(("Module", "What it does"), ((link(code(m.name), f"widgets/common/{m.name}.py", page), m.about) for m in facts.common()))


@view()
def tokens(_page: str) -> str:
    return table(("Token", "What it's for", "Where you see it"), ((code(t.name), t.job, t.where) for t in facts.tokens()))


@view()
def packages(_page: str) -> str:
    groups = {"core": "Always", "optional": "Unless you say `--no-extras`", "intel": "With an Intel GPU"}
    return table(("When", "Packages"), ((said, codes(p.name for p in facts.packages() if p.group == g)) for g, said in groups.items()))


@view(script=lambda: [o.script for o in facts.options()])
def options(_page: str, script: str) -> str:
    return table(("Option", "What it does"), ((code(o.option), o.about) for o in facts.options() if o.script == script))


@view()
def panels(_page: str) -> str:
    return table(("Panel", "Opens from", "What's in it", "Command"),
                 ((f"**{p.title}**", ", ".join(f"**{r}**" if r.isupper() else r for r in p.readings), p.about, code(f"digitalis quick {p.name}"))
                  for p in facts.panels()))


@view()
def settings(_page: str) -> str:
    kinds = {"bool": codes(("true", "false")), "str": "a name", "dict": "an object", "list": "a list, or an object"}

    def choices(s: facts.Setting) -> str:
        return " to ".join(map(str, s.choices)) if s.type == "int" else codes(s.choices) or kinds[s.type]
    return table(("Setting", "What it is", "Default", "Choices", "Set by"),
                 ((code(s.key), s.about, "none" if s.default in ({}, []) else code(json.dumps(s.default)), choices(s), code(s.set_by) if s.set_by else "hand")
                  for s in facts.settings()))


@view(at=lambda: [s.at for s in facts.services()])
def services(_page: str, at: str) -> str:
    """`at` is what starts them: login (hyprland.conf), session (`digitalis session`) or demand."""
    return table(("Program", "What it is", "Command", "Setting"),
                 ((code(s.name), s.about, code(f"digitalis {s.command}") if s.command else "", code(s.setting) if s.setting else "")
                  for s in facts.services() if s.at == at))


@view()
def messages(_page: str) -> str:
    return sent(facts.messages(), "Message")


@view()
def requests(_page: str) -> str:
    return sent(facts.requests(), "Request")


def sent(rows: list[facts.Message], what: str) -> str:
    return table(("Endpoint", what, "What it does"), ((code(m.endpoint), code(m.message), m.about) for m in rows))


@view()
def signals(_page: str) -> str:
    return table(("Signal", "To", "What it does"), ((code(s.signal), codes(s.to), s.about) for s in facts.signals()))


@view()
def workarounds(page: str) -> str:
    def record(w: facts.Workaround) -> str:
        if w.record.startswith("docs/"):
            name = Path(w.record.partition("#")[0]).stem
            return link(name[:4] if name[0].isdigit() else name, w.record, page)
        issue = re.fullmatch(r"([\w.-]+/[\w.-]+)#(\d+)", w.record)
        return f"[{w.record}](https://github.com/{issue[1]}/issues/{issue[2]})" if issue else f"<{w.record}>"
    return table(("What the other program does", "Seen on", "Worked around in", "Why"),
                 ((w.effect, w.program, link(code(w.file), w.file, page), record(w)) for w in facts.workarounds()))


@view()
def removals(page: str) -> str:
    """The records that a new version of another program can make unnecessary."""
    return table(("Decision", "Remove when"),
                 ((link(d.title, d.file, page), re.sub(r"\]\((?=[\w.-]+\.md)", "](../decisions/", d.remove_when)) for d in facts.decisions() if d.remove_when))


@view()
def index(page: str) -> str:
    """Every page by group, with its own heading and how it opens.

    A group with `on` is only on that page.
    """
    out, groups = [], facts.config()["group"]
    for group in [g for g in groups if g.get("on") == page] or [g for g in groups if "on" not in g]:
        if there := [p for pattern in group["pages"] for p in sorted((REPO / "docs").glob(pattern))]:
            rows = ((link(title, str(p.relative_to(REPO)), page), about) for p in there for title, about in [opening(p.read_text())])
            out.append(f"## {group['name']}\n\n" + table(("Page", "What's in it"), rows))
    return "\n".join(out)


PROSE = 150                 # characters of a filled line of prose
OPENING = 190               # characters of an opening that fit an index row


def opening(page: str) -> tuple[str, str]:
    """Return a page's heading and its first sentences, as many as fit a row.

    They come without their links and marks.
    """
    title = re.search(r"^# (.+)$", page, re.M)
    if not title:
        raise Missing("a page in docs/docs.toml has no heading")
    prose = re.search(r"^[A-Z`*].*?(?=\n\n|\Z)", page[title.end():], re.M | re.S)
    if not prose:
        return title[1], ""
    first, *more = re.split(r"(?<=[.!?])\s+", re.sub(r"\[([^]]+)\]\([^)]*\)|<!--.*?-->", r"\1", " ".join(prose[0].split())))
    for sentence in more:
        if len(first) + len(sentence) >= OPENING:
            break
        first += " " + sentence
    return title[1], first
