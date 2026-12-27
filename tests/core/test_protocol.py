"""widgets/common/protocol.py against what sends and what handles.

A word, a request or a signal that only one side has fails.
"""
from __future__ import annotations

import ast
import json
import re
import sys
from pathlib import Path

from _sandbox import REPO, digitalis, run, sandbox

sandbox()
dg = digitalis()
from common import protocol  # noqa: E402  (digitalis has put widgets/ on the path)

WORDS = {where: {w.word for w in words} for where, words in protocol.MESSAGES.items()}
SCRIPTS = REPO / "config/hypr/scripts"


def compared(path: Path, function: str, *names: str) -> set[str]:
    """Return the text that a function compares one of these expressions with.

    Examples: `msg == "open"`, `cmd in ("a", "b")`.
    """
    found: set[str] = set()
    fn = next(n for n in ast.walk(ast.parse(path.read_text())) if isinstance(n, ast.FunctionDef) and n.name == function)
    for n in ast.walk(fn):
        if isinstance(n, ast.Compare) and ast.unparse(n.left) in names:
            found |= {c.value for c in ast.walk(n.comparators[0]) if isinstance(c, ast.Constant) and isinstance(c.value, str)}
    return found


def test_each_widget_handles_its_words() -> None:
    handled = {
        "osd.fifo": compared(REPO / "widgets/osd/osd.py", "command", "a[0]"),
        "overview.sock": compared(REPO / "widgets/overview/overview.py", "command", "msg"),
        "snap.sock": compared(REPO / "widgets/snap/snap.py", "command", "cmd"),
        "quick.sock": compared(REPO / "widgets/quick/panels/app.py", "command", "verb"),
        "zones.sock": compared(REPO / "widgets/zones/zones.py", "key", "said[0]"),
        "menu.fifo": compared(REPO / "widgets/menu/menu.py", "open", "what") | {n for n in dg.MENUS if "-" not in n},
        "hud.sock": set(),
    }
    tree = ast.parse((REPO / "widgets/menu/menu.py").read_text())
    tabs = next(n.value for n in tree.body if isinstance(n, ast.Assign) and ast.unparse(n.targets[0]) == "OPEN")
    handled["menu.fifo"] |= set(ast.literal_eval(tabs))
    assert set(handled) == set(WORDS)
    for where, words in handled.items():
        assert words - {"-"} == WORDS[where] - {"ping"}, (where, words ^ WORDS[where])


def test_each_word_that_is_sent_is_listed() -> None:
    sent: list[tuple[str, str]] = []
    keys = (SCRIPTS / "dg.sh").read_text()
    sent += [(f"{name}.sock", a or b) for name, a, b in re.findall(r'\bsay (\w+) (?:"([^"]+)"|(\w+))', keys)]
    sent += [("osd.fifo", w) for w in re.findall(r"""(?:say='|print ")(\w+)""", keys)]
    sent += [("osd.fifo", w) for w in re.findall(r"(?m)^\s*(?:osd|show) (\w+)|\|\| show (\w+)", (SCRIPTS / "hwkeys.sh").read_text()) for w in w if w]
    sent += [("menu.fifo", w.strip()) for ws in re.findall(r"(?m)^    ([a-z |]+)\)", (SCRIPTS / "menu.sh").read_text()) for w in ws.split("|")]
    called = {"menu_tell": "menu.fifo", "menu_say": "menu.fifo", "menu_open": "menu.fifo", "osd_say": "osd.fifo"}
    for f in (REPO / "lib/digitalis").glob("*.py"):
        for n in ast.walk(ast.parse(f.read_text())):
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Name):
                args = [a.value for a in n.args if isinstance(a, ast.Constant)]
                if n.func.id in called and args:
                    sent.append((called[n.func.id], args[0]))
                elif n.func.id == "send_word" and len(args) == 2:
                    sent.append((f"{args[0]}.sock", args[1]))
    assert {where for where, _w in sent} >= set(WORDS) - {"hud.sock"}, "a sender isn't read right"
    words = [(where, w.split()[0]) for where, w in sent if w != "$*"]         # "$*": snap and equalize, as they are typed
    assert len(words) > 40 and not [x for x in words if x[1] not in WORDS[x[0]]], [x for x in words if x[1] not in WORDS[x[0]]]


def test_requests_are_what_the_programs_take() -> None:
    asked = {where: [json.loads(r.example) for r in rows] for where, rows in protocol.REQUESTS.items()}
    assert {r["op"] for r in asked["menu.sock"]} == compared(REPO / "widgets/menu/menu.py", "from_cli", "op")
    text = (REPO / "widgets/wall/control.py").read_text()
    takes = {a or b for a, b in re.findall(r'if "(\w+)" in req|if req\.get\("(\w+)"\)', text)}
    assert {k for r in asked["wall.sock"] for k in r} == takes, takes


def test_the_bar_s_signals_have_one_number() -> None:
    names = {k: v for k, v in vars(protocol).items() if k.startswith("BAR_")}
    asked = {int(n) for n in re.findall(r'"signal": (\d+)', (REPO / "templates/waybar-config.jsonc").read_text())}
    assert asked | {protocol.BAR_OWN} == set(names.values()) == {s.signal for s in protocol.SIGNALS if isinstance(s.signal, int)}
    for f in [*(REPO / "lib/digitalis").glob("*.py"), *(REPO / "widgets").rglob("*.py")]:
        assert not re.search(r"SIGRTMIN ?\+ ?\d", f.read_text()) or f.name == "protocol.py", f


def test_who_takes_a_signal_is_listed() -> None:
    listed = {(s.signal, to) for s in protocol.SIGNALS for to in s.to}
    assert {("USR2", name) for name in sys.modules["digitalis.switch"].WIDGETS_THEMED} <= listed
    takes = set()
    for f in (REPO / "widgets").rglob("*.py"):
        name = f.relative_to(REPO / "widgets").parts[0]
        for n in ast.walk(ast.parse(f.read_text())):
            if isinstance(n, ast.Call) and ast.unparse(n.func).rsplit(".", 1)[-1] in ("on_signal", "unix_signal_add") \
                    and (m := re.search(r"signal\.SIG(USR[12])", ast.unparse(n))) and name != "common":
                takes.add((m[1], name))
    assert len(takes) > 8 and takes <= listed, takes - listed
    ours = {p.name for p in (REPO / "widgets").iterdir()} - {"bar"}
    left = {(s, w) for s, w in listed if w in ours} - takes - {("USR1", "kbd"), ("USR2", "kbd")}       # kbd.py has no GLib
    assert not left, left


if __name__ == "__main__":
    run(globals())
