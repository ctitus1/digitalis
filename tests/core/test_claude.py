#!/usr/bin/env python3
"""The Claude plan's limits, with a stand-in for Claude Code.

What is kept of the status line and of `/usage`, how old a reading may be, and when it is asked for
again.
"""
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from unittest import mock

from _sandbox import REPO, digitalis, run, sandbox

sandbox()
dg = digitalis()
from common import claudeuse as cu  # noqa: E402  (digitalis has put widgets/ on sys.path)
from digitalis import claude as module  # noqa: E402

NOW = 1798011000.0                                   # 2026-12-23 02:30 in New York
WEEK_END = "2026-12-23T20:00:00+00:00"
USAGE = """You are currently using your subscription to power your Claude Code usage

Current session: 12% used · resets 4:59am (America/New_York)
Current week (all models): 67% used · day 7 of 7 · resets Dec 23, 3pm (America/New_York)
Current week (Fable): 16.5% used · resets Dec 23, 3pm (America/New_York)

What's contributing to your usage?
  57%  Check which model subagents use
"""


def line(sid: str, week: float, ms: int, hours: float | None = None, end: float = NOW + 9000) -> list:
    limits = {"seven_day": {"used_percentage": week, "resets_at": end}}
    if hours is not None:
        limits["five_hour"] = {"used_percentage": hours, "resets_at": NOW + 900}
    return cu.from_status_line({"session_id": sid, "cost": {"total_api_duration_ms": ms}, "rate_limits": limits})


def test_what_usage_prints() -> None:
    got = cu.from_usage(USAGE, NOW)
    assert got == [{"name": "5 HOURS", "pct": 12.0, "reset": "2026-12-23T09:59:00+00:00"}, {"name": "WEEK", "pct": 67.0, "reset": WEEK_END},
                   {"name": "FABLE", "pct": 16.5, "reset": WEEK_END}], got
    assert cu.from_usage("Showing last-known usage\n" + USAGE, NOW) == [] == cu.from_usage("Unknown command: /usage", NOW)
    assert cu.from_usage("Current week (all models): 0% used", NOW) == [{"name": "WEEK", "pct": 0.0, "reset": None}]
    assert cu.reset_time("resets Jan 2, 3:30pm (America/New_York)", NOW) == "2027-01-02T20:30:00+00:00"
    assert cu.reset_time("resets soon", NOW) is cu.reset_time("resets Dec 23, 3pm (No/Where)", NOW) is None


def test_an_idle_session_brings_no_news() -> None:
    """Claude Code hands every redraw the session's last figures: hours later they are no newer."""
    cu.forget()
    assert [x["pct"] for x in line("a", 60, 1000)] == [60]
    assert line("a", 60, 1000) == []
    assert [x["pct"] for x in line("b", 64, 10)] == [64] and line("a", 60, 1000) == []
    assert [x["pct"] for x in line("a", 60, 2000)] == [60]                      # an answer: the same figure, but of now
    assert [x["name"] for x in line("a", 60, 2000, hours=5)] == ["5 HOURS"]     # one limit moved
    assert line("a", 60, 2000) == []                                            # and went away: nothing new of the other
    assert cu.from_status_line({"session_id": "c"}) == cu.from_status_line({"rate_limits": {"seven_day": None}}) == []


def test_a_session_that_sat_idle_before_it_was_first_seen() -> None:
    cu.forget()
    cu.store([{"name": "WEEK", "pct": 68.0, "reset": cu.iso(NOW + 9000)}], "usage", NOW)
    assert line("old", 40, 9) == line("old", 40, 9) == [], "use only grows within a week"
    assert line("last week", 90, 9, end=NOW - 9e4) == []
    assert [x["pct"] for x in line("new", 67.6, 9)] == [67.6], "/usage rounds"
    assert [x["pct"] for x in line("next week", 2, 9, end=NOW + 6e5)] == [2]
    assert [x["pct"] for x in line("old", 50, 10)] == [50], "an answer says how it is now, whatever was kept"


def test_a_route_that_comes_wakes_the_watch() -> None:
    from digitalis import watch
    r, looks = watch.RouteWatch(), []
    r.fire(lambda: looks.append(1))
    assert r.fd >= 0 and not looks
    r.read()
    r.fire(lambda: looks.append(1))
    assert r.due and not looks, "a moment later, not in the middle of it"
    r.due -= r.SETTLE
    r.fire(lambda: looks.append(1))
    assert looks == [1] and r.due is None


def test_both_sources_in_one_reading() -> None:
    cu.forget()
    assert cu.store(cu.from_usage(USAGE, NOW), "usage", NOW) and [x["name"] for x in cu.read()["limits"]] == ["WEEK", "5 HOURS", "FABLE"]
    assert cu.store([{"name": "WEEK", "pct": 70.0, "reset": WEEK_END}], "statusline", NOW + 60)
    u = cu.read()
    assert u["week"] == 70 and u["at"] == NOW + 60 and u["asked"] == NOW and [x["active"] for x in u["limits"]] == [True, False, False]
    assert not cu.store([{"name": "WEEK", "pct": 70.0, "reset": WEEK_END}], "statusline", NOW + 90), "the same figures: the bar has nothing to draw"
    cu.store([{"name": "WEEK", "pct": 71.0, "reset": WEEK_END}], "statusline", NOW + 4 * 3600)
    assert [x["name"] for x in cu.read()["limits"]] == ["WEEK", "FABLE"], "the five hours are over"
    cu.LIVE.unlink()                                                            # the computer was restarted
    assert cu.read()["week"] == 71 and (cu.KEPT.stat().st_mode & 0o777) == 0o600


def test_how_the_bar_writes_it() -> None:
    now = time.time()
    say = lambda age, reset: (cu.forget(), cu.write(cu.LIVE, cu.merge({}, [{"name": "WEEK", "pct": 67.0, "reset": cu.iso(now + reset)}], "usage", now - age)),
                              dg.bar_figure(dg.claude_usage()))[-1]
    assert (say(60, 9000), say(4 * 3600, 9000), say(3 * 86400, 9000), say(60, -5)) == ("67%", "67% · 4h", "67% · 3d", "reset")
    cu.forget()
    assert dg.bar_figure(dg.claude_usage()) == "" and not dg.claude_usage()["ok"]


def test_when_it_asks() -> None:
    def u(age: float, asked: float | None = None, reset: float = 9e5) -> dict:
        return {"at": NOW - age, "asked": NOW - (age if asked is None else asked), "limits": [{"reset": cu.iso(NOW + reset)}]}
    k = dg.UsageKeeper()
    assert k.due({}, NOW, True) and k.due(u(300), NOW, True) and not k.due(u(10), NOW, True), "at login, whatever is kept"
    k.tried, k.missed = NOW - 30, 1
    assert not k.due(u(9000), NOW, True), "nothing came of it: not again at once"
    k.tried = NOW - 61
    assert k.due(u(9000), NOW, True)
    k.missed = 3
    assert not k.due(u(9000), NOW, True), "further and further apart"
    k.tried = NOW - 3000
    assert not k.due(u(600), NOW, True) and k.missed == 0
    assert k.due(u(901), NOW, True) and not k.due(u(901), NOW, False), "less often on battery"
    assert k.due(u(60, asked=3601), NOW, True), "sessions don't bring every limit"
    assert k.due(u(60, reset=-10), NOW, True), "a limit has started afresh"


def test_asking_claude_code() -> None:
    """What it runs and what it keeps.

    A build that would spend some of the plan is asked once and never again.
    """
    home = Path(os.environ["HOME"])
    prog, args = home / "bin/claude", home / "args"
    prog.parent.mkdir(exist_ok=True)

    def claude(**said) -> None:
        prog.write_text(f"#!/bin/sh\nprintf '%s\\n' \"$*\" \"$PWD\" \"$CLAUDECODE$CLAUDE_X\" >> {args}\n/bin/cat <<'EOF'\n{json.dumps(said)}\nEOF\n")
        prog.chmod(0o755)
    told = []
    os.environ.update(CLAUDECODE="1", CLAUDE_X="1")
    with mock.patch.multiple(module, claude_program=lambda: str(prog), tell_bar=lambda: told.append(1)):
        cu.forget()
        claude(result=USAGE, num_turns=0, total_cost_usd=0)
        assert dg.claude_refresh() == "" and cu.read()["week"] == 67 and told == [1]
        cmd, cwd, inherited = args.read_text().splitlines()
        assert cmd.startswith("-p /usage ") and "--no-session-persistence" in cmd and cwd == str(dg.RUN / "claude") and inherited == ""
        assert dg.claude_refresh() == "" and len(args.read_text().splitlines()) == 3, "a reading of this minute isn't asked for again"
        cu.forget()
        claude(result="Not logged in", num_turns=0, total_cost_usd=0)
        assert dg.claude_refresh() == "Claude Code reported no limits" and not cu.read()
        claude(result="Usage of what?", num_turns=1, total_cost_usd=0.01)
        assert "took /usage for a prompt" in dg.claude_refresh()
        n = len(args.read_text().splitlines())
        assert "doesn't report" in dg.claude_refresh() and len(args.read_text().splitlines()) == n
        prog.write_text("#!/bin/sh\necho no JSON\n")                            # an update: asked afresh
        assert dg.claude_refresh() == "Claude Code gave no answer that can be read"


def test_the_status_line_command() -> None:
    cu.forget()
    said = {"session_id": "x", "cost": {"total_api_duration_ms": 5}, "rate_limits": {"seven_day": {"used_percentage": 23.5, "resets_at": NOW + 9000}}}
    r = subprocess.run([sys.executable, "-I", str(REPO / "bin/claude-statusline")], input=json.dumps(said), capture_output=True, text=True, timeout=20)
    assert r.returncode == 0 and not r.stdout + r.stderr and cu.read()["week"] == 23.5, r.stderr


def test_its_place_in_claude_codes_settings() -> None:
    """A Digitalis status line is redrawn on a timer.

    An older one is brought up to date, and a timer that the user set stays.
    """
    f = dg.CLAUDE_SETTINGS
    f.parent.mkdir(parents=True, exist_ok=True)
    line = lambda: json.loads(f.read_text())["statusLine"]
    f.write_text(json.dumps({"statusLine": {"type": "command", "command": str(dg.CLAUDE_HOOK)}}))
    dg.claude_hook(True)
    assert line() == {"type": "command", "command": str(dg.CLAUDE_HOOK), "refreshInterval": 60}
    f.write_text(json.dumps({"statusLine": {"type": "command", "command": "echo mine", "refreshInterval": 5}}))
    dg.claude_hook(True)
    assert line()["refreshInterval"] == 5
    dg.claude_hook(False)
    assert line() == {"type": "command", "command": "echo mine", "refreshInterval": 5}


if __name__ == "__main__":
    run(globals())
