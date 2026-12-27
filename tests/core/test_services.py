"""The table of what runs against the programs, the sockets, the settings and the login."""
from __future__ import annotations

import ast
import contextlib
import inspect
import os
import re
import sys
import time

from _sandbox import REPO, digitalis, patched, run, sandbox

sandbox()
dg = digitalis()

from common import protocol, settings  # noqa: E402

services = sys.modules["digitalis.services"]
SERVICES, SERVICE = services.SERVICES, services.SERVICE


def test_records() -> None:
    """Each points at what is there: a program, a command, a function, a switch, a socket."""
    assert len(SERVICE) == len(SERVICES)
    for s in SERVICES:
        assert not s.script or (REPO / s.script).is_file(), s
        assert not s.command or s.command.split()[0] in sys.modules["digitalis.cli"].COMMANDS, s
        assert s.at in ("login", "session", "demand") and s.stop_wait > 0, s
        assert not s.setting or type(settings.BY_KEY[s.setting].default) is bool, s
        assert not s.socket or s.socket in {**protocol.MESSAGES, **protocol.REQUESTS}, s
        assert s.about[0].isupper() and s.about[-1] != ".", s
        assert s.called and not s.called.startswith("The ") and s.called[-1] != ".", s
        assert not s.restyle or s.script.startswith("widgets/"), s
        assert all((REPO / folder).is_dir() for folder in s.loads) and bool(s.loads) == bool(s.script), s
    answering = {where for where in {**protocol.MESSAGES, **protocol.REQUESTS} if where.endswith(".sock")}
    assert {s.socket for s in SERVICES if s.socket} == answering


def test_each_has_a_way_to_start() -> None:
    """Its own function takes no arguments. Without one it is a widget with nothing to look for first."""
    for s in SERVICES:
        module, _, fn = s.start.partition(":")
        if s.start:
            assert not inspect.signature(getattr(sys.modules[f"digitalis.{module}"], fn)).parameters, s
        else:
            assert s.script.startswith("widgets/") or not s.watched, s
    for name, verb in (("lock", "start"), ("lock", "stop"), ("kbd", "stop"), ("mako", "restart")):       # refused, before anything is done
        with contextlib.suppress(ValueError):
            dg.service(name, verb)
            raise AssertionError((name, verb))


def test_each_can_be_started_restarted_and_stopped() -> None:
    """A widget by its command, with one process at work and none: what comes of each verb."""
    other = {"wall": {"start": "on", "stop": "off"}, "snap": {"stop": "quit"}}
    here, did = {}, []
    names = {"running_pid": here.get, "starting_pid": lambda _name: None, "widget_env": dict,
             "stop_proc": lambda pid, *_a: did.append("stop") or here.clear(), "start_daemon": lambda name, *_a, **_k: did.append(name)}
    with patched(**names):
        for s in (s for s in SERVICES if s.script.startswith("widgets/") and s.watched and not s.start):
            for verb, want in (("start", [s.name]), ("restart", ["stop", s.name]), ("stop", ["stop"])):
                here.clear()
                if verb != "start":
                    here[s.name] = 1000
                did.clear()
                dg.main([s.command.split()[0], other.get(s.name, {}).get(verb, verb)])
                assert did == want and (dg.RUN / f"{s.name}.off").exists() == (verb == "stop"), (s.name, verb, did)
                (dg.RUN / f"{s.name}.off").unlink(missing_ok=True)
    dg.STATE_FILE.unlink(missing_ok=True)


def test_the_bar_afresh() -> None:
    """Its supervisor ends first, because that one would start the old bar again."""
    did = []
    names = {"have": lambda _c: True, "running_pid": {"bar": 10}.get, "pids_of": lambda _n: [11, 12], "is_bar": lambda pid: pid == 11, "stop_proc": lambda pid, *_a: did.append(pid),
             "spawn": lambda *cmd, **_k: did.append(cmd[-1]), "single_instance": lambda *_a: did.append("runs it here")}
    with patched(**names):
        assert dg.main(["bar", "restart"]) == 0 and did == [10, 11, "bar"], did       # 12 is a Waybar of the user's own


def test_who_is_told_and_who_is_kept() -> None:
    assert dg.WIDGETS_THEMED[:2] == ("wall", "kbd") and len(set(dg.WIDGETS_THEMED)) == 10, dg.WIDGETS_THEMED
    assert dg.WATCHED[0] == "hypridle" and set(dg.WATCHED[-2:]) == {"kbd", "auth"}, dg.WATCHED      # the slow looks last


def test_every_pid_file_has_its_record() -> None:
    """A process that isn't in the table can't be stopped or signalled: running_pid finds none."""
    there = set()
    for f in [*(REPO / "lib/digitalis").glob("*.py"), *(REPO / "widgets").rglob("*.py")]:
        there |= set(re.findall(r'^[^#\n]*?\b(?:write_pid|single_instance)\("([\w-]+)"', ast.unparse(ast.parse(f.read_text())).replace("'", '"'), re.M))
    others = {"wall-manager", "screens", "session-end", "sleep", "update"}       # two windows and three commands: they end by themselves
    script_of_its_own = {"keys"}
    ours = {s.name for s in SERVICES if s.script}
    assert there - others == ours - script_of_its_own, there ^ ours


def test_hyprland_starts_the_login_ones() -> None:
    lines = re.findall(r"^exec-once = (\S+)[ \t]*(.*?)[ \t]*(?:#.*)?$", (REPO / "config/hypr/hyprland.conf").read_text(), re.M)
    own, others = {rest for word, rest in lines if word == "$dg"}, {word for word, _rest in lines if word != "$dg"}
    login = [s for s in SERVICES if s.at == "login"]
    named = {s.command for s in login if s.command}
    assert own == {"session", *named}, (own, named)
    assert {s.name for s in login if not s.command} <= others


def test_the_session_starts_and_stops_them() -> None:
    """A login with every setting on starts all of its own, in order, and with every one off the rest.

    The end of a session stops all but the keyboard's lighting, and the supervisors before what they start.
    """
    session = [s for s in SERVICES if s.at == "session"]
    began, ended = [], []
    numbers = {s.name: 5_000_000 + i for i, s in enumerate(SERVICES)}       # past the highest a process can have
    names = {n: i for i, n in numbers.items()}
    stand_in = {"service": began.append, "terminal": lambda *_a, **_k: None, "running_pid": numbers.get, "bar_strays": list,
                "in_session": names.__contains__, "pids_named": lambda *asked: {n: [numbers[n]] for n in asked},
                "stop_proc": lambda pid, *_a: ended.append(names[pid])}
    real, real_kill = {k: getattr(dg, k) for k in stand_in}, os.kill
    os.kill = lambda pid, _sig: ended.append(names[pid])
    try:
        for k, v in stand_in.items():
            setattr(dg, k, v)
        for on in (True, False):
            with dg.state_change() as st:
                st.update({s.setting: on for s in session if s.setting})
            began.clear()
            dg.cmd_session([])
            assert began == [s.name for s in session if on or not s.setting], began
        dg.stop_residents()
        # Each supervisor hears of it before one of them is waited for: two of them start each other again.
        assert tuple(ended[:12]) == services.SUPERVISORS * 2 and sorted(ended[6:]) == sorted(numbers.keys() - {"kbd"}), ended
    finally:
        os.kill = real_kill
        for k, v in real.items():
            setattr(dg, k, v)
        dg.STATE_FILE.unlink()


def test_few_processors_take_turns() -> None:
    """No more start at a time than there are processors, and one that never answers doesn't keep the rest away."""
    order, answers, most = [], [], []

    def starts(name: str) -> None:
        order.append(name)
        answers.append(name)
        most.append(len(answers))

    def is_starting(name: str) -> bool:          # each look, the one that has waited longest answers
        if name == order[-1] and len(answers) > 1 and answers[0] != "stuck":
            answers.pop(0)
        return name in answers
    stand_in = {"service": starts, "starting": is_starting, "running_pid": lambda _name: None}
    real, real_count = {k: getattr(dg, k) for k in stand_in}, os.process_cpu_count
    try:
        for k, v in stand_in.items():
            setattr(dg, k, v)
        for processors, together in ((1, 2), (2, 2), (4, 4), (64, 9)):
            os.process_cpu_count = lambda n=processors: n
            for kept in (order, answers, most):
                kept.clear()
            for i in range(9):
                dg.wait_turn(order, time.monotonic() + 30)
                starts(f"p{i}")
            assert max(most) == together and len(order) == 9, (processors, most)
        order[:], answers[:] = ["stuck", "stuck too"], ["stuck", "stuck too"]
        os.process_cpu_count = lambda: 2
        dg.wait_turn(order, time.monotonic() + 0.1)
    finally:
        os.process_cpu_count = real_count
        for k, v in real.items():
            setattr(dg, k, v)


def imported(f, folders: list) -> set:
    """Return the files of these folders that a file imports."""
    found = set()
    for n in ast.walk(ast.parse(f.read_text())):
        names = [a.name for a in n.names] if isinstance(n, ast.Import) else []
        if isinstance(n, ast.ImportFrom):
            home = [f.parent] if n.level else folders
            names = [f"{n.module}.{a.name}" if n.module else a.name for a in n.names] + [n.module or ""]
        else:
            home = folders
        for name in names:
            path = name.replace(".", "/")
            found |= {p for d in home for p in (d / f"{path}.py", d / path / "__init__.py") if path and p.is_file()}
    return found


def test_loads_has_every_folder_it_takes_code_from() -> None:
    """Otherwise a change there would leave the old code running unnoticed."""
    widgets = REPO / "widgets"
    for s in SERVICES:
        if not s.script.startswith("widgets/"):
            continue
        script = REPO / s.script
        # Its own folder is first on its path, and then those that a file of it names.
        todo, seen = [script], set()
        while todo:
            f = todo.pop()
            if f not in seen:
                seen.add(f)
                extra = {widgets / m for m in re.findall(r'"widgets" / "(\w+)"|HERE\.parent / "(\w+)"|parents\[1\] / "(\w+)"', f.read_text()) for m in m if m}
                todo += imported(f, [script.parent, widgets, f.parent, *(d for d in extra if d.is_dir())])
        folders = {f"widgets/{f.relative_to(widgets).parts[0]}/" for f in seen}
        assert folders == set(s.loads), (s.name, folders ^ set(s.loads))


run(dict(globals()))
