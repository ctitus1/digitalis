"""Diagrams drawn from the facts: as Mermaid for the pages on GitHub, as SVG for the site.

A diagram is boxes in ranks, with arrows from a rank to a later one. A long arrow gets a point in
each rank it passes. The ranks are put in an order that crosses little, and the boxes move towards
what they're joined to. The arrows of a box share one line until they part.
"""
from __future__ import annotations

import re
from collections import defaultdict
from html import escape
from pathlib import Path
from typing import NamedTuple

import facts


class Box(NamedTuple):
    id: str
    name: str
    lines: tuple[str, ...] = ()
    lead: bool = False      # where the reader starts: drawn with the accent


class Graph(NamedTuple):
    title: str              # says what is seen, for those who don't see it
    boxes: tuple[Box, ...]  # in the order that decides ties
    arrows: tuple[tuple[str, str], ...]
    down: bool = False      # ranks from top to bottom, not from left to right


# ── the diagrams
def reduced(arrows: set[tuple[str, str]]) -> set[tuple[str, str]]:
    """Return the arrows without those that a way through other boxes already implies."""
    to = defaultdict(set)
    for a, b in arrows:
        to[a].add(b)

    def reach(a: str) -> set[str]:
        return to[a].union(*(reach(b) for b in to[a])) if to[a] else set()
    return {(a, b) for a, b in arrows if not any(b in reach(c) for c in to[a] - {b})}


def areas() -> Graph:
    """The areas of lib/digitalis and what each imports"""
    names = [a["name"] for a in facts.config()["area"]]
    area = {m.name: m.area for m in facts.modules()}
    # An import that goes up would make a ring. The check reports it.
    arrows = {(m.area, area[u]) for m in facts.modules() for u in m.uses if names.index(area[u]) > names.index(m.area)}
    boxes = [Box(n, n, (", ".join(m.name for m in facts.modules() if m.area == n),)) for n in names]
    return Graph("The areas of lib/digitalis. Each imports only from areas further down",
                 tuple(boxes), tuple(sorted(reduced(arrows), key=lambda e: (names.index(e[0]), names.index(e[1])))), down=True)


def login() -> Graph:
    """What starts at login and what starts it"""
    boxes = [Box("Hyprland", "Hyprland", ("hyprland.conf",), lead=True)]
    first = {s.id: s for s in facts.login() if s.by == "Hyprland"}
    boxes += [Box(i, s.name) for i, s in first.items()]
    steps = list(enumerate((s for s in facts.login() if s.by == "session"), 1))
    for name, some in (("At every login", [s for s in steps if not s[1].setting]), ("If its setting is on", [s for s in steps if s[1].setting])):
        lines = tuple(f"{i:\xa0>2} {s.name.removeprefix('digitalis ')}" for i, s in some)
        boxes.append(Box(name, name, lines))
    arrows = [("Hyprland", i) for i in first] + [("session", b.id) for b in boxes[-2:]]
    return Graph("Hyprland starts the first programs. One of them, digitalis session, takes the numbered steps in order", tuple(boxes), tuple(arrows))


def messages() -> Graph:
    """Who sends words to which widget, and through what"""
    ends = [e for e in facts.endpoints() if e.senders]
    senders = list(dict.fromkeys(s for e in ends for s in e.senders))
    files = {"Hyprland": "binds.conf", "Waybar": "waybar-config.jsonc"}
    same: dict[tuple, list[str]] = defaultdict(list)    # those who run the same scripts share a box
    for start in files:
        same[tuple(s for s in senders if s in facts.callers()[start])].append(start)
    boxes = [Box(" and ".join(who), " and ".join(who), tuple(files[w] for w in who), lead=True) for who in same.values()] + [Box(s, s) for s in senders]
    by_owner: dict[str, list[str]] = defaultdict(list)
    for e in ends:
        by_owner[e.owner].append(e.name)
    boxes += [Box(f"widget {o}", o, (", ".join(names),)) for o, names in by_owner.items()]
    arrows = [(" and ".join(who), s) for run, who in same.items() for s in run]
    arrows += dict.fromkeys((s, f"widget {e.owner}") for e in ends for s in e.senders)
    return Graph("Keys and the bar reach the widgets through small scripts and the digitalis command", tuple(boxes), tuple(arrows))


def switch() -> Graph:
    """What a mode switch writes, and whom it tells"""
    places = {"current": "current/", "config": "Apps, in ~/.config", "elsewhere": "Elsewhere"}
    boxes = [Box("theme", "digitalis theme", ("theme.py",), lead=True), Box("apply", "apply_mode", ("switch.py",)),
             Box("render", "Files", (f"{len(facts.templates())} from templates",)), Box("tell", "Signals", ("once all is written",))]
    arrows = [("theme", "apply"), ("apply", "render"), ("apply", "tell")]
    for place, name in places.items():
        there = [f.path for f in facts.templates() if f.place == place]
        # An app's folder says whose file it is. In current/ every file is Digitalis's own.
        whose = dict.fromkeys(re.sub(r"\.\w+$", "", Path(p).relative_to("~").parts[1].lstrip(".")) for p in there) if place == "config" else ()
        boxes.append(Box(place, name, (", ".join(whose),) if whose else (f"{len(there)} files",)))
        arrows.append(("render", place))
    by_signal: dict[str, list[str]] = defaultdict(list)
    for t in facts.told():
        by_signal[t.signal if not t.own else f"{t.signal} to the widgets"].append(t.name)
    for signal, names in by_signal.items():
        boxes.append(Box(signal, signal, (", ".join(names),)))
        arrows.append(("tell", signal))
    return Graph("digitalis theme writes the files of every app, then signals each program that is running", tuple(boxes), tuple(arrows))


GRAPHS = {g.__name__: g for g in (areas, login, messages, switch)}


# ── Mermaid
def mermaid(g: Graph) -> str:
    """Return a diagram as GitHub draws it."""
    ids = {b.id: f"n{i}" for i, b in enumerate(g.boxes)}
    out = [f"flowchart {'TD' if g.down else 'LR'}", f"  accTitle: {g.title}"]
    out += [f'  {ids[b.id]}["{"<br>".join([f"<b>{b.name}</b>", *b.lines])}"]' for b in g.boxes]
    out += [f"  {ids[a]} --> {ids[b]}" for a, b in g.arrows]
    return "\n".join(out)


# ── SVG. `along` runs from rank to rank, `across` within one
WIDE, WIDE_DOWN = 200, 236   # px at which a box's lines break
SMALLEST = 0.85             # least scale before a drawing scrolls
LETTER = 7.4                # px of a letter of a box's name, at most
NAME_H, LINE_H, PAD = 32, 16, 9
CHAR = 6.65                 # px of a letter of the 11 px mono text
GAP, LANE, ROOM = 14, 12, 20  # between boxes; between lines; around the lines
CUT = 11                    # of a box's corner, at the 20 degrees of the desktop's tabs
SWEEPS = 40
STIFF = 8                   # a long arrow's hold on its line; a box's is 1


def fold(lines: tuple[str, ...], width: float) -> list[str]:
    """Return the lines broken after commas and spaces to fit a box."""
    out = []
    most = int((width - 24) / CHAR)
    for line in lines:
        now = ""
        for word in re.findall(r"\s*\S+\s*", line):
            if now and len(now) + len(word.rstrip()) > most:
                out.append(now.rstrip())
                now = ""
            now += word
        out.append(now.rstrip())
    return out


class Layout:
    """Where the boxes and lines of one diagram are."""

    def __init__(self, g: Graph) -> None:
        self.g = g
        self.rank: dict = {}
        for b in g.boxes:
            self.rank[b.id] = max((self.rank[a] + 1 for a, to in g.arrows if to == b.id), default=0)
        # Boxes in one column are equally wide, which going down is all of them.
        most = WIDE_DOWN if g.down else WIDE
        needs = {b.id: max(26 + LETTER * len(b.name), *(min(most, 26 + CHAR * len(line)) for line in b.lines), 0) for b in g.boxes}
        self.box = {b.id: max(needs[o.id] for o in g.boxes if g.down or self.rank[o.id] == self.rank[b.id]) for b in g.boxes}
        self.text = {b.id: fold(b.lines, self.box[b.id]) for b in g.boxes}
        self.tall = {b.id: NAME_H + (LINE_H * len(self.text[b.id]) + PAD - 3 if b.lines else 0) for b in g.boxes}
        self.links: dict = defaultdict(list)    # from a point to those of the next rank
        for a, b in g.arrows:
            at = a
            for r in range(self.rank[a] + 1, self.rank[b]):
                through = (a, r)                # one point a rank for all long arrows of a box
                self.rank.setdefault(through, r)
                if through not in self.links[at]:
                    self.links[at].append(through)
                at = through
            self.links[at].append(b)
        self.back = defaultdict(list)
        for a, to in self.links.items():
            for b in to:
                self.back[b].append(a)
        self.ranks = [[n for n in self.rank if self.rank[n] == r] for r in range(max(self.rank.values()) + 1)]
        self.across()
        self.along()

    def size(self, n) -> float:
        """Return how much room a point takes across."""
        if isinstance(n, tuple):
            return LANE
        return self.box[n] if self.g.down else self.tall[n]

    def across(self) -> None:
        for _ in range(SWEEPS // 2):
            for near, ranks in ((self.back, self.ranks[1:]), (self.links, self.ranks[-2::-1])):
                for rank in ranks:
                    there = {n: i / len(r) for r in self.ranks for i, n in enumerate(r)}
                    rank.sort(key=lambda n: sum(there[m] for m in near[n]) / len(near[n]) if near[n] else there[n])  # noqa: B023
        self.at: dict = {}
        for rank in self.ranks:
            x = -sum(self.size(n) + GAP for n in rank) / 2
            for n in rank:
                self.at[n] = x + self.size(n) / 2
                x += self.size(n) + GAP
        for i in range(SWEEPS):
            for rank in self.ranks if i % 2 else self.ranks[::-1]:
                self.settle(rank, {n: self.pull(n) for n in rank})
        self.straighten()
        least = min(self.at[n] - self.size(n) / 2 for n in self.at)
        self.at = {n: x - least for n, x in self.at.items()}
        self.wide = max(self.at[n] + self.size(n) / 2 for n in self.at)

    def straighten(self) -> None:
        """Take small bends out of the long arrows, as far as the boxes beside them leave room."""
        for start in {n[0] for n in self.at if isinstance(n, tuple)}:
            run, low, high = [], -1e9, 1e9
            wish = self.at[start]
            for r in range(self.rank[start] + 1, len(self.ranks)):
                if (start, r) not in self.at:
                    break
                rank = self.ranks[r]
                i = rank.index((start, r))
                left = self.at[rank[i - 1]] + (self.size(rank[i - 1]) + LANE) / 2 + GAP / 2 if i else -1e9
                right = self.at[rank[i + 1]] - (self.size(rank[i + 1]) + LANE) / 2 - GAP / 2 if i + 1 < len(rank) else 1e9
                if max(low, left) > min(high, right):
                    wish, run, low, high = self.at[start, r], [], -1e9, 1e9
                run, low, high = [*run, (start, r)], max(low, left), min(high, right)
                for n in run:
                    self.at[n] = min(max(wish, low), high)

    def pull(self, n) -> float:
        """Return where what a point is joined to wants it.

        The points of a long arrow hold on to each other, so it runs straight.
        """
        near = [(self.at[m], STIFF if isinstance(m, tuple) and isinstance(n, tuple) else 1) for m in self.back[n] + self.links[n]]
        return sum(x * w for x, w in near) / sum(w for _x, w in near) if near else self.at[n]

    def settle(self, rank: list, want: dict) -> None:
        """Move a rank to where it wants to be, as near as the boxes beside each other let it."""
        groups: list[list] = []                 # [points, middle]: those that touch move as one
        for n in rank:
            groups.append([[n], want[n]])
            while len(groups) > 1:
                (left, a), (right, b) = groups[-2:]
                if a + self.width(left) / 2 + GAP <= b - self.width(right) / 2:
                    break
                both = left + right
                shift, middles = -self.width(both) / 2, []
                for m in both:
                    middles.append(want[m] - shift - self.size(m) / 2)
                    shift += self.size(m) + GAP
                stiff = [STIFF if isinstance(m, tuple) else 1 for m in both]
                groups[-2:] = [[both, sum(x * w for x, w in zip(middles, stiff)) / sum(stiff)]]
        for members, middle in groups:
            x = middle - self.width(members) / 2
            for n in members:
                self.at[n] = x + self.size(n) / 2
                x += self.size(n) + GAP

    def width(self, members: list) -> float:
        return sum(self.size(n) for n in members) + GAP * (len(members) - 1)

    def along(self) -> None:
        """Place the ranks, with a lane between them for each box whose arrows turn there."""
        self.port = {}                          # where an arrow meets a box: (from, to) -> across
        for n, froms in self.back.items():
            froms.sort(key=lambda m: self.at[m])
            step = 0 if isinstance(n, tuple) else min(LANE + 3, (self.size(n) - 2 * CUT - 12) / max(1, len(froms)))
            for i, m in enumerate(froms):
                self.port[m, n] = self.at[n] + step * (i - (len(froms) - 1) / 2)
            # An arrow that can go straight does.
            if len(froms) == 1 and abs(self.at[froms[0]] - self.at[n]) < self.size(n) / 2 - CUT - 6 and len(self.links[froms[0]]) == 1:
                self.port[froms[0], n] = self.at[froms[0]]
        self.start, self.lane = [0.0], {}
        for r, rank in enumerate(self.ranks[:-1]):
            deep = max(self.deep(n) for n in rank)
            lanes: list[list[tuple[float, float]]] = []
            for n in sorted((n for n in rank if self.links[n]), key=lambda n: self.at[n]):
                ends = [self.at[n], *(self.port[n, m] for m in self.links[n])]
                low, high = min(ends) - 4, max(ends) + 4
                if high - low <= 8.5:
                    continue
                free = next((i for i, spans in enumerate(lanes) if all(high < a or low > b for a, b in spans)), len(lanes))
                if free == len(lanes):
                    lanes.append([])
                lanes[free].append((low, high))
                self.lane[n] = self.start[r] + deep + ROOM + free * LANE
            self.start.append(self.start[r] + deep + 2 * ROOM + max(0, len(lanes) - 1) * LANE)
        self.long = self.start[-1] + max(self.deep(n) for n in self.ranks[-1])

    def deep(self, n) -> float:
        """Return how much room a point takes along."""
        if isinstance(n, tuple):
            return 0
        return self.tall[n] if self.g.down else self.box[n]

    def line(self, a, b) -> str:
        """Return the path from a box, or a point of a long arrow, to one of the next rank."""
        x1, x2 = self.at[a], self.port[a, b]
        y1, y2 = self.start[self.rank[a]] + self.deep(a), self.start[self.rank[b]]
        if abs(x1 - x2) < 1:
            points = [(x1, y1), (x1, y2)]
        else:
            y, c = self.lane[a], min(4, abs(x2 - x1) / 2)
            s = c if x2 > x1 else -c
            points = [(x1, y1), (x1, y - c), (x1 + s, y), (x2 - s, y), (x2, y + c), (x2, y2)]
        return "M" + "L".join(f"{x:.1f} {y:.1f}" if self.g.down else f"{y:.1f} {x:.1f}" for x, y in points)


def svg(g: Graph, name: str) -> str:
    """Return a diagram as SVG that takes its colours and fonts from the page's style sheet."""
    p = Layout(g)
    wide, high = (p.wide, p.long) if g.down else (p.long, p.wide)
    out = [f'<svg class="graph" viewBox="-1 -1 {wide + 2:.0f} {high + 2:.0f}" width="{wide + 2:.0f}" height="{high + 2:.0f}" role="img" '
           f'style="min-width:{wide * SMALLEST:.0f}px" aria-label="{escape(g.title)}">',
           f'<marker id="tip-{name}" viewBox="0 0 8 8" refX="7" refY="4" markerWidth="8" markerHeight="8" orient="auto"><path d="M1 1 7 4 1 7"/></marker>']
    number = {b.id: i for i, b in enumerate(g.boxes)}
    for a, to in p.links.items():
        first = a[0] if isinstance(a, tuple) else a
        for b in to:
            # A stretch of a long arrow belongs to every arrow that passes it.
            ends = [n for f, n in g.arrows if f == first and p.rank[n] >= p.rank[b]] if isinstance(b, tuple) else [b]
            tip = "" if isinstance(b, tuple) else f' marker-end="url(#tip-{name})"'
            out.append(f'<path class="line" data-of="{" ".join(str(number[n]) for n in (first, *ends))}" d="{p.line(a, b)}"{tip}/>')
    for b in g.boxes:
        w, h = p.box[b.id], p.tall[b.id]
        x, y = p.at[b.id] - p.size(b.id) / 2, p.start[p.rank[b.id]]
        x, y = (x, y) if g.down else (y, x)
        slant = CUT * 2.75                      # 20 degrees from the upright
        shape = f"M{CUT} 0H{w:.0f}V{h}H0V{min(slant, h):.0f}Z"
        texts = "".join(f'<text x="13" y="{NAME_H + 10 + LINE_H * i}">{escape(t)}</text>' for i, t in enumerate(p.text[b.id]))
        out.append(f'<g class="box{" lead" * b.lead}" data-n="{number[b.id]}" transform="translate({x:.1f} {y:.1f})"><path d="{shape}"/>'
                   f'<text class="name" x="13" y="21">{escape(b.name)}</text>{texts}</g>')
    return "\n".join([*out, "</svg>"])
