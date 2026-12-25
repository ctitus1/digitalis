#!/usr/bin/env python3
"""What `tools/docs check` doesn't compare on the pages.

Every command is in commands.md, and the example effect and panel can be read. No line grows into
a paragraph. Links to the headings that docs/reference.md was published with still end somewhere.
"""
from __future__ import annotations

import ast
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
DOCS = REPO / "docs"
PAGES = [DOCS / "README.md", DOCS / "reference.md", *sorted(p for d in ("start", "guides", "reference") for p in (DOCS / d).glob("*.md"))]
LINE_MAX = 400          # characters: a sentence. Table rows are left out
# The headings of docs/reference.md as published in 0.1.0. Other people's links have them.
PUBLISHED = """whats-in-it palette live-wallpaper system-console title-bars windows drag-zones overview menus cheat-sheet keyboard
    bar-menus-notifications lock-boot-and-login screenshots-and-recording terminal gtk-apps-icons-and-cursor performance-mode install
    supported hardware keys keyboard-lighting-experimental games-sims-gpus how-theming-works undo troubleshooting commands docs licence"""


def test_published_links() -> list[str]:
    there = set(re.findall(r'<a id="([^"]+)">', (DOCS / "reference.md").read_text()))
    return [f"docs/reference.md has no #{name}" for name in PUBLISHED.split() if name not in there]


def test_commands() -> list[str]:
    sys.path.insert(0, str(REPO / "lib"))
    from digitalis.cli import COMMANDS
    first = {w for code in re.findall(r"`([^`\n]+)`", (REPO / "docs" / "reference" / "commands.md").read_text())
             for w in code.removeprefix("digitalis ").split()[:1]}
    return [f"commands.md doesn't have `{c}`" for c in COMMANDS if c not in first]


def test_effect() -> list[str]:
    """The effect that write-an-effect.md has the user save.

    The wallpaper reads its header and its pass.
    """
    sys.path.insert(0, str(REPO / "widgets" / "wall"))
    import lookmeta
    found = re.findall(r"^```glsl\n(.*?)^```", (DOCS / "guides" / "write-an-effect.md").read_text(), re.M | re.S)
    bad = [] if found else ["write-an-effect.md has no example"]
    for text in found:
        try:
            lookmeta.parse(text, "example.glsl", user=True)
        except lookmeta.LookError as e:
            bad.append(f"write-an-effect.md's example: {e}")
    return bad


def test_panel() -> list[str]:
    """The classes that extend.md has people write are the ones the panels look for."""
    text = (DOCS / "guides" / "extend.md").read_text()
    made = {c.name: ast.unparse(c.bases[0]) for code in re.findall(r"^```python\n(.*?)^```", text, re.M | re.S)
            for c in ast.parse(code).body if isinstance(c, ast.ClassDef)}
    return [] if made == {"Local": "Panel", "MediaLocal": "Part"} else [f"extend.md's examples are {made}"]


def test_one_shortcut() -> list[str]:
    """`tools/docs json keys super+t` has the line that takes the key off, and the command that does the same."""
    sys.path.insert(0, str(REPO / "tools/docs"))
    import facts
    want = {"super+t": ("unbind = SUPER, T", "digitalis theme toggle", ()), "SUPER+Return": ("unbind = SUPER, Return", "ghostty", ("Ctrl+Alt+T",)),
            "Super+Shift+N": ("unbind = SUPER SHIFT, N", "makoctl restore", ())}
    found = {k: [(r.unbind, r.command, r.also) for r in facts.matching("keys", k)] for k in want}
    return [f"json keys {k}: {found[k]}" for k in want if found[k] != [want[k]]] + [
        f"{k.chord} has no command. docs/reference/keys.md says that every one but a drag has" for k in facts.keys() if not k.command and "mouse" not in k.stroke.key]


def test_lines() -> list[str]:
    return [f"{p.name}:{n}: {len(line)} characters: one sentence a line" for p in PAGES
            for n, line in enumerate(p.read_text().splitlines(), 1) if len(line) > LINE_MAX and not line.startswith("|")]


if __name__ == "__main__":
    failed = [f for t in (test_published_links, test_commands, test_effect, test_panel, test_one_shortcut, test_lines) for f in t()]
    print("\n".join(failed) or "reference: ok")
    sys.exit(bool(failed))
