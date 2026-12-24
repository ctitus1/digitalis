"""The limits of the Claude plan (`digitalis claude-usage`): read, refresh, and Claude Code's hook.

Readings come from Claude Code's status line, which bin/claude-statusline hooks into, and from
`claude -p /usage` (claude_refresh). widgets/common/claudeuse.py keeps the last one in a file.
"""
from __future__ import annotations

import fcntl
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

from .base import HOME, REPO, RUN, SELF, STATE_DIR, Fail, on_ac, usage, write_atomic
from .proc import catches, pids_named, running_pid, say, spawn
from .state import load_state, state_change

from common import claudeuse, labels         # base has put widgets/ on sys.path
from common.hw import default_iface
from common.protocol import BAR_CLAUDE

CLAUDE_SETTINGS = HOME / ".claude" / "settings.json"
CLAUDE_HOOK = REPO / "bin" / "claude-statusline"
# The user's own status line, which the hook goes on running.
CLAUDE_CHAIN = STATE_DIR / "claude-statusline.json"
# s between two redraws of an idle session's status line (Claude Code's refreshInterval)
HOOK_EVERY = 60
REFRESH_AC, REFRESH_BATTERY = 900.0, 1800.0             # s: ask again for a reading this old
REFRESH_AGAIN = (60.0, 300.0, 900.0, 1800.0)            # s to wait after refreshes that brought nothing
REFRESH_GAP = 60.0            # s: don't ask again for a reading of `/usage` this young
ASK = ("-p", "/usage", "--output-format", "json", "--safe-mode", "--no-session-persistence", "--strict-mcp-config",
       "--tools", "", "--max-budget-usd", "0.01")


def claude_usage() -> dict:
    """Return the last reading, with `stale` and `error` if it is old. Never blocks.

    `reset` means that the week has started again since. Without a reading: {"ok": False, ...}.
    """
    u = claudeuse.read()
    if not u:
        return {"ok": False, "error": "no reading yet"}
    age = time.time() - (labels.finite(u.get("at")) or 0)
    if claudeuse.ended(u.get("week_reset")):
        u.update(stale=True, reset=True, error="the week has started afresh since")
    elif age > claudeuse.STALE_S:
        u.update(stale=True, error=f"{labels.span(age)} ago")
    return u


def bar_figure(u: dict) -> str:
    """Return the week as the bar shows it: 67%, "67% · 4h" if that is old, "reset", or ""."""
    week = labels.finite(u.get("week"))
    if u.get("reset") or week is None:
        return "reset" if u.get("reset") else ""
    figure = f"{week:.0f}%" if week.is_integer() else f"{week:.1f}%"
    if not u.get("stale"):
        return figure
    hours = (time.time() - (labels.finite(u.get("at")) or 0)) / 3600
    return f"{figure}{labels.SEP}{f'{hours:.0f}h' if hours < 47.5 else f'{hours / 24:.0f}d'}"


def tell_bar() -> None:
    """Have the bar's CLAUDE reading look at the file again."""
    sig = signal.SIGRTMIN + BAR_CLAUDE
    for pid in pids_named("waybar")["waybar"]:
        if catches(pid, sig):                  # it would end a bar that is still starting
            os.kill(pid, sig)


def claude_program() -> str | None:
    import shutil                              # only here: it takes 2 ms to import
    p = HOME / ".local/bin/claude"             # its installer's place, often not in PATH
    return shutil.which("claude") or (str(p) if os.access(p, os.X_OK) else None)


def unable_mark(program: str) -> tuple[Path, str]:
    """Return the file that marks a Claude Code build as unable to answer, and this build's text."""
    real = Path(program).resolve()
    return claudeuse.KEPT.with_name("claude-refresh-off"), f"{real} {real.stat().st_mtime_ns}"


def claude_refresh() -> str:
    """Ask Claude Code for the limits and keep them. Return what went wrong, or "".

    `claude -p /usage` is a command of its own and runs no model. A build that takes it for a prompt
    would spend some of the plan each time, so one that reports a turn or a cost is never asked
    again (unable_mark). Blocks for up to 90 s, and while another refresh runs.
    """
    program = claude_program()
    if program is None:
        return "Claude Code isn't installed"
    mark, build = unable_mark(program)
    if mark.exists() and mark.read_text() == build:
        return "this version of Claude Code doesn't report usage by itself"
    RUN.mkdir(parents=True, exist_ok=True, mode=0o700)
    with open(RUN / "claude-refresh.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if time.time() - (labels.finite(claudeuse.read().get("asked")) or 0) < REFRESH_GAP:
            return ""
        empty = RUN / "claude"                 # an empty folder, so that it reads no project's files
        empty.mkdir(exist_ok=True, mode=0o700)
        env = {k: v for k, v in os.environ.items() if k != "CLAUDECODE" and (not k.startswith("CLAUDE_") or k == "CLAUDE_CONFIG_DIR")}
        try:
            r = subprocess.run([program, *ASK], cwd=empty, env={**env, "DISABLE_AUTOUPDATER": "1"}, stdin=subprocess.DEVNULL,
                               capture_output=True, text=True, timeout=90, check=False, preexec_fn=lambda: os.nice(19))
            said = json.loads(r.stdout)
            text = str(said.get("result") or "")
        except subprocess.TimeoutExpired:
            return "Claude Code took too long to answer"
        except (OSError, ValueError, AttributeError):
            return "Claude Code gave no answer that can be read"
        now = time.time()
        if said.get("num_turns") or said.get("total_cost_usd"):
            mark.parent.mkdir(parents=True, exist_ok=True)
            mark.write_text(build)
            return "this version of Claude Code took /usage for a prompt: it isn't asked again"
        fresh = claudeuse.from_usage(text, now)
        if not fresh:
            return "Claude Code reported no limits"
        if claudeuse.store(fresh, "usage", now):
            tell_bar()
    return ""


class UsageKeeper:
    """Decides when the session's watch refreshes the limits.

    That is at login, when a limit has started again, and when no session has brought a reading for
    a while. Never without a network, behind the lock screen or in performance mode.
    """

    def __init__(self) -> None:
        self.tried: float | None = None        # when it last asked (time.time)
        self.missed = 0                        # how many times in a row that brought nothing
        self.shown: str | None = None          # what the bar showed at the last look

    def due(self, u: dict, now: float, ac: bool) -> bool:
        at, asked = (labels.finite(u.get(k)) or 0.0 for k in ("at", "asked"))
        if self.tried is None:
            return now - at > REFRESH_GAP
        if at < self.tried:
            return now - self.tried >= REFRESH_AGAIN[min(self.missed, len(REFRESH_AGAIN)) - 1]
        self.missed = 0
        every = REFRESH_AC if ac else REFRESH_BATTERY
        over = any((claudeuse.epoch(x.get("reset")) or now) < now - 5 for x in u.get("limits", []))
        return over and now - self.tried >= REFRESH_AGAIN[1] or now - at >= every or now - asked >= 4 * every

    def look(self) -> None:
        if not claude_present():
            self.__init__()
            return
        u, now = claude_usage(), time.time()
        shown = bar_figure(u)
        if self.shown not in (None, shown):    # the reading has aged, or the week is over
            tell_bar()
        self.shown = shown
        if self.due(u, now, on_ac()) and default_iface() and not running_pid("lock") and not load_state().get("perf"):
            self.tried, self.missed = now, self.missed + 1
            spawn(sys.executable, SELF, "claude-usage", "refresh", log=RUN / "claude.log")


def claude_ours(cur) -> bool:
    """Return whether a `statusLine` is Digitalis's own.

    That is bin/claude-statusline by its full path, in any copy of the repository, or in a folder
    that the repository has left. A script of the user's with the same name doesn't count.
    """
    cmd = str(cur.get("command", "")) if isinstance(cur, dict) else ""
    return (cmd.startswith("/") and cmd.endswith("/claude-statusline")
            and (os.path.exists(cmd.removesuffix("claude-statusline") + "dg") or not os.path.exists(cmd)))


def claude_hook_on() -> bool:
    """Return whether Claude Code's settings name Digitalis's status line."""
    try:
        cur = json.loads(CLAUDE_SETTINGS.read_text()).get("statusLine")
    except (OSError, ValueError, AttributeError):
        return False
    return claude_ours(cur)


def claude_hook(on: bool) -> None:
    """Put bin/claude-statusline into Claude Code's settings, or take it out.

    A status line of the user's own is kept in CLAUDE_CHAIN. The hook runs it, so it still shows,
    and switching off puts it back. Every other setting stays. Raise Fail if the file can't be read.
    """
    try:
        s = json.loads(CLAUDE_SETTINGS.read_text())
    except FileNotFoundError:
        s = {}
    except (OSError, ValueError) as e:
        raise Fail(f"Claude Code's settings couldn't be read, so nothing was changed.\n  {CLAUDE_SETTINGS}: {e}") from None
    if not isinstance(s, dict):
        raise Fail(f"Claude Code's settings aren't a JSON object, so nothing was changed.\n  {CLAUDE_SETTINGS}")
    path = CLAUDE_SETTINGS.resolve()             # write through a link, into the user's dotfiles
    cur = s.get("statusLine")
    ours = claude_ours(cur)
    if on and not ours:
        if cur:
            write_atomic(CLAUDE_CHAIN, json.dumps({"statusLine": cur}, indent=1) + "\n")
        keep = CLAUDE_SETTINGS.with_name(CLAUDE_SETTINGS.name + ".pre-digitalis")
        if path.exists() and not (keep.exists() or keep.is_symlink()):
            import shutil                        # the content: backup_once would keep the link
            shutil.copy2(path, keep)
        kept = {k: cur[k] for k in ("padding", "refreshInterval") if k in cur} if isinstance(cur, dict) else {}
        s["statusLine"] = {"type": "command", "command": str(CLAUDE_HOOK), "refreshInterval": HOOK_EVERY, **kept}
    elif on and (not os.path.exists(cur["command"]) or "refreshInterval" not in cur):
        if not os.path.exists(cur["command"]):           # the repository has moved
            cur["command"] = str(CLAUDE_HOOK)
        cur.setdefault("refreshInterval", HOOK_EVERY)
    elif not on and ours:
        try:
            prev = json.loads(CLAUDE_CHAIN.read_text()).get("statusLine")
        except (OSError, ValueError, AttributeError):
            prev = None
        if prev:
            s["statusLine"] = prev
        else:
            s.pop("statusLine", None)
        CLAUDE_CHAIN.unlink(missing_ok=True)
    else:
        return
    try:
        mode = path.stat().st_mode & 0o777       # it can hold keys, so keep it as private
    except FileNotFoundError:
        mode = 0o600
    write_atomic(path, json.dumps(s, indent=2) + "\n", mode)


def claude_present() -> bool:
    """Return whether the limits are wanted: `digitalis claude-usage on`, and the hook is there."""
    return bool(load_state().get("claude_usage")) and claude_hook_on()


def cmd_claude_usage(args: list[str]) -> None:
    """Handle `digitalis claude-usage`: print the limits as JSON, refresh them, or switch on/off."""
    if args in (["on"], ["off"]):
        on = args[0] == "on"
        claude_hook(on)
        with state_change() as st:
            st["claude_usage"] = on
        if not on:
            claudeuse.forget()
        tell_bar()
        print(f"Claude usage {args[0]}")
        if on and (why := claude_refresh()):
            print(f"No reading yet: {why}. The next answer in a Claude Code session brings one.")
        return
    if args not in ([], ["refresh"]):
        usage("claude-usage")
    if not claude_present():
        print(json.dumps({"ok": False, "off": True, "error": "off: `digitalis claude-usage on` shows the plan's limits"}))
        return
    if args and (why := claude_refresh()):
        say(f"Claude usage: {why}")
        print(json.dumps({**claude_usage(), "refresh": why}))
        return
    print(json.dumps(claude_usage()))
