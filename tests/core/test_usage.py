"""The table of commands against the code that answers them.

A wrong line ends with 2, changes nothing, and gets the forms that it could have meant.
"""
from __future__ import annotations

import ast
import contextlib
import io
import os
import sys

from _sandbox import REPO, digitalis, run, sandbox

root = sandbox()
dg = digitalis()
commands = sys.modules["digitalis.commands"]
LIB = REPO / "lib" / "digitalis"
WORDS = ["nonsense", "x", "y", "z", "-"]            # more than any form without a list takes


def files() -> dict:
    """Every file of the sandbox but the locks, which a command may take to read what it needs."""
    return {p: p.read_bytes() for p in root.rglob("*") if p.is_file() and p.suffix != ".lock"}


def said(*args: str) -> tuple[int, str, str]:
    with contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()) as err:
        try:
            rc = dg.main(list(args))
        except SystemExit as e:
            rc = e.code
    return rc, out.getvalue(), err.getvalue()


def never(*args, **_k):
    raise AssertionError(f"this would have started {args}")


def test_wrong_words_change_nothing() -> None:
    dg.start_daemon, dg.kbd_probe, os.execv = never, dict, never
    dg.load_state()
    before = files()
    lines = {(u.command,) for u in commands.USES}
    for u in commands.USES:                         # and after the first word of a form, if that is a fixed one
        first = (commands.args_of(u) or ["["])[0]
        if first.isascii() and first.islower() and "[" not in first and "…" not in u.args and u.args != "rename ID NAME":
            lines |= {(u.command, word) for word in first.split("|")}
    lines -= {("kbd", word) for word in ("test", "bench", "probe")}         # the lighting's own program reads these
    lines -= {("docs",)}                            # any words are a search, and it opens a browser
    assert len(lines) > 80, len(lines)
    for line in sorted(lines):
        rc, out, err = said(*line, *WORDS)
        assert rc == 2 and not out and err.startswith((f"usage: digitalis {line[0]}", "digitalis: There's no ")), (line, rc, out, err)
        assert files() == before, line


def test_every_usage_error_has_forms() -> None:
    """usage() takes the first words of a form: each call in the code finds one."""
    seen = 0
    for f in LIB.glob("*.py"):
        for call in ast.walk(ast.parse(f.read_text())):
            if isinstance(call, ast.Call) and isinstance(call.func, ast.Name) and call.func.id == "usage":
                for start in (n.value for n in ast.walk(call.args[0]) if isinstance(n, ast.Constant) and " " in str(n.value).strip()):
                    assert commands.forms(start), f"{f.name}:{call.lineno}: no form begins with {start!r}"
                seen += 1
    assert seen > 60, seen


def test_the_forms_that_are_meant() -> None:
    text = commands.usage_text
    assert text("gaps") == "usage: digitalis gaps [on|off|toggle]\n  The space between windows."
    assert text("wall list").splitlines()[1:] == ["  What there is, all of it or one category.",       # and what can be written
                                                  "  scenes  videos  models  effects  layers  cameras  playlists"]
    assert text("brightness up", "a note") == "usage: digitalis brightness up|down\n  a note"
    assert text("zones").splitlines() == ["usage: digitalis zones [on|off|toggle]", "       digitalis zones start|restart|stop"]
    assert text("wall").splitlines()[1:] == ["  digitalis help wall has the rest."]
    for use in commands.USES:
        assert all(len(line) <= 80 for line in commands.form(use, "usage: ", " " * 11, 80)), use


def test_what_changes_nothing() -> None:
    """A form that says it only reads: run as it stands, it leaves every file as it was.

    An agent relies on this.
    """
    dg.start_daemon, dg.kbd_probe = never, dict
    os.execv = lambda *_a: sys.exit(0)              # `kbd probe` becomes the lighting's own program
    dg.load_state()
    before, seen = files(), 0
    assert {u.changes for u in commands.USES} == set(commands.CHANGES)
    for u in commands.USES:
        if u.changes == "nothing" and u.command != "waybar":                # some of the bar's readings go on for ever
            words = [w for w in commands.args_of(u) if not w.startswith("[")]
            rc, _out, err = said(u.command, *words)
            assert rc in ((0, 1) if u.command == "doctor" else (0,)) and files() == before, (u, rc, err)
            seen += 1
    assert seen > 10, seen


def test_records() -> None:
    import json
    rc, out, _err = said("help", "--json", "zones")
    zones = json.loads(out)
    assert rc == 0 and [z["form"] for z in zones] == ["digitalis zones [on|off|toggle]", "digitalis zones start|restart|stop"], zones
    assert zones[1]["changes"] == "session" and set(zones[0]) == {"form", *commands.Use._fields}
    assert said("help", "zones", "--json")[1] == out and len(json.loads(said("help", "--json")[1])) == len(commands.USES) + 1
    assert said("help", "--json", "nonsense")[0] == said("help", "--json", "a", "b")[0] == 2
    for u in commands.USES:                         # one sentence, which stands alone in a list
        assert u.summary[0].isupper() and u.summary[-1] in ".a" and len(u.summary) <= 130, u.summary


run(dict(globals()))
