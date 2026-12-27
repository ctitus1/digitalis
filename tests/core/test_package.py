"""lib/digitalis as a package: its commands and layers, and bin/digitalis loaded by path."""
from __future__ import annotations

import ast
import contextlib
import importlib.machinery
import importlib.util
import io
import os
import shutil
import subprocess
import sys

from _sandbox import REPO, digitalis, run, sandbox

root = sandbox()
dg = digitalis()
LIB = REPO / "lib" / "digitalis"


def test_every_command_is_there() -> None:
    cli, commands = sys.modules["digitalis.cli"], sys.modules["digitalis.commands"]
    for name, ref in cli.COMMANDS.items():
        module, _, fn = ref.partition(":")
        assert callable(getattr(sys.modules[f"digitalis.{module}"], fn)), name
        assert name in commands.help_of(name)
    assert set(cli.NO_ARGS) <= set(cli.COMMANDS)
    assert {u.command for u in commands.USES} == set(cli.COMMANDS), {u.command for u in commands.USES} ^ set(cli.COMMANDS)
    with contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(out):
        assert dg.main(["help"]) == 0 and dg.main(["nope"]) == 2 and dg.main(["theme", "--help"]) == 0


def imports(f) -> set[str]:
    return {n.module or a.name for n in ast.walk(ast.parse(f.read_text())) if isinstance(n, ast.ImportFrom) and n.level == 1
            for a in n.names}


def test_no_import_cycles() -> None:
    deps = {f.stem: imports(f) for f in LIB.glob("*.py")}
    done: set[str] = set()

    def visit(m: str, path: tuple) -> None:
        assert m not in path, " -> ".join([*path, m])
        if m not in done:
            for d in deps[m]:
                visit(d, (*path, m))
            done.add(m)
    for m in deps:
        visit(m, ())


def loaded_by(*args: str) -> set[str]:
    code = ("import sys; sys.path.insert(0, sys.argv[1]); from digitalis.cli import main\n"
            "try: main(sys.argv[2:])\nexcept SystemExit: pass\n"
            "print('\\n' + ' '.join(m for m in sys.modules if m.startswith('digitalis.') or m in ('shutil', 'typing', 'dataclasses')))")
    r = subprocess.run([sys.executable, "-c", code, str(LIB.parent), *args], capture_output=True, text=True, timeout=20)
    return {m.removeprefix("digitalis.") for m in r.stdout.splitlines()[-1].split()}


def test_a_key_loads_only_its_part() -> None:
    """What the keys and the bar run many times a day starts without the rest of the package."""
    heavy = {"render", "switch", "looks", "wall", "watch", "menus", "whole", "commands", "typing", "dataclasses", "shutil"}      # the last three: 2 to 6 ms each
    for args in (["quick", "close"], ["brightness", "get"], ["waybar", "perf"], ["gaps", "on"], ["overview", "close"], ["idle"]):
        got = loaded_by(*args)
        assert "cli" in got and not got & heavy, (args, got & heavy)


def test_the_collector_waits_for_the_imports() -> None:
    """It is off while a command's modules load, and on again when the command runs: some run for days."""
    code = ("import gc, sys; sys.path.insert(0, sys.argv[1]); from digitalis import cli, idle; seen = [];"
            "gc.disable(); idle.cmd_idle = lambda _args: seen.append((gc.isenabled(), gc.get_freeze_count() > 1000));"
            "cli.command(['idle']); print(seen)")
    assert "gc.disable()" in (REPO / "bin/dg").read_text()
    said = subprocess.run([sys.executable, "-c", code, str(REPO / "lib")], capture_output=True, text=True)
    assert said.stdout.strip() == "[(True, True)]", said


def test_loaded_by_path_as_the_menus_do() -> None:
    """widgets/menu loads bin/digitalis without registering it, and asks it for MENUS each time."""
    loader = importlib.machinery.SourceFileLoader("digitalis_cli", str(REPO / "bin" / "digitalis"))
    m = importlib.util.module_from_spec(importlib.util.spec_from_loader("digitalis_cli", loader))
    loader.exec_module(m)
    assert set(m.MENUS) == {"win", "menu", "power", "clip", "clip-ask", "clip-keep", "win-move", "power-ask", "menu-ask", "menu-mode", "menu-wall", "menu-fx", "menu-kbd", "menu-comfort", "menu-login", "menu-login-add", "find-rows"} and m.MENUS["power"]()["tag"] == "POWER"
    for gone in ("no_such_name", "__path__"):
        assert not hasattr(m, gone)


def test_a_stand_in_reaches_every_module() -> None:
    real = dg.notify
    said = []
    dg.notify = lambda title, *a, **k: said.append(title)
    try:
        assert sys.modules["digitalis.effects"].notify is dg.notify
        with contextlib.redirect_stdout(io.StringIO()):
            dg.cmd_fx(["crt"])
        assert said == ["CRT"]
    finally:
        dg.notify = real
    dg.mine = 3                                     # a name of the caller's own stays with the module
    assert dg.mine == 3 and not hasattr(sys.modules["digitalis.base"], "mine")


def test_an_update_reaches_a_running_menu() -> None:
    """A copy of the package changes while a process has it loaded.

    A broken file changes nothing.
    """
    copy = root / "copy"
    shutil.copytree(REPO / "bin", copy / "bin")
    shutil.copytree(REPO / "lib", copy / "lib", ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copytree(REPO / "widgets" / "common", copy / "widgets" / "common", ignore=shutil.ignore_patterns("__pycache__"))
    (copy / "palette").symlink_to(REPO / "palette")
    code = f"""
import importlib.machinery, importlib.util, os, pathlib, sys
loader = importlib.machinery.SourceFileLoader("cli", {str(copy / 'bin' / 'digitalis')!r})
m = importlib.util.module_from_spec(importlib.util.spec_from_loader("cli", loader)); loader.exec_module(m)
f = pathlib.Path({str(copy / 'lib' / 'digitalis' / 'menus.py')!r}); src = f.read_text()
def put(text, t, f=f):
    f.write_text(text); os.utime(f, (t, t))
assert m.MENUS["power"]()["tag"] == "POWER"
put(src.replace('"tag": "POWER", "rows"', '"tag": "ENERGY", "rows"'), 2_000_000_000)
assert m.MENUS["power"]()["tag"] == "ENERGY"
put("def broken(:", 2_000_000_100)
assert m.MENUS["power"]()["tag"] == "ENERGY" and m.load_state()["mode"]
f.unlink()                                          # (as an update has it for a moment)
assert m.MENUS["power"]()["tag"] == "ENERGY"
put(src, 2_000_000_200)
assert m.MENUS["power"]()["tag"] == "POWER"
table = pathlib.Path({str(copy / 'widgets' / 'common' / 'labels.py')!r}); names = table.read_text()     # a table, and a module that names what is new in it
put(names.replace('"CRT"', '"TUBE"') + "NEW = 1\\n", 2_000_000_300, table)
put(src + "from common.labels import NEW\\n", 2_000_000_300)
assert m.NEW == 1 and m.FX_NAMES["crt"] == "TUBE"
put("def broken(:", 2_000_000_400, table)
from common import labels
assert m.FX_NAMES["crt"] == labels.FX_NAMES["crt"] == "TUBE"
"""
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=30, env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1", "DIGITALIS_REPO": str(copy)})
    assert r.returncode == 0, r.stderr[-1500:]



def test_two_checkouts_are_not_mixed_in_silence() -> None:
    """The session's DIGITALIS_REPO is the running checkout, and a worktree's command would take its widgets from there."""
    for repo, warns in (("/", True), (str(REPO), False), ("", False)):
        r = subprocess.run([sys.executable, str(REPO / "bin/digitalis"), "help"], capture_output=True, text=True, timeout=30,
                           env={**{k: v for k, v in os.environ.items() if k != "DIGITALIS_REPO"}, **({"DIGITALIS_REPO": repo} if repo else {})})
        assert ("mixes that checkout" in r.stderr) == warns, (repo, r.stderr)


run(dict(globals()))
