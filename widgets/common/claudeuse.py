"""The limits of the Claude plan as last read, kept in one file for everything that shows them.

Two sources write it:

- Claude Code's status line (bin/claude-statusline), after each answer in any session.
- `claude -p /usage` (lib/digitalis/claude.py), at login and now and then. Claude Code answers this
  command itself. No model runs, and nothing counts towards the plan.

Standard library only, because the status line starts a Python for each call.
"""
from __future__ import annotations

import json
import os
import re
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

STALE_S = 3600                # a reading older than this says its age
WEEK, FIVE_HOURS = "WEEK", "5 HOURS"
KEYS = {"seven_day": WEEK, "five_hour": FIVE_HOURS}        # the status line's names


def run_dir() -> Path:
    base = os.environ.get("XDG_RUNTIME_DIR")
    if base and os.path.isdir(base):
        return Path(base) / "digitalis"
    return Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "digitalis" / "run"


LIVE = run_dir() / "claude-usage.json"
KEPT = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state") / "digitalis" / "claude-usage.json"
SESSIONS = run_dir() / "claude-sessions.json"      # what each session said last


def _load(path: Path) -> dict:
    try:
        got = json.loads(path.read_text())
    except (OSError, ValueError):
        return {}
    return got if isinstance(got, dict) else {}


def write(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    tmp = path.with_name(f".{path.name}.{os.getpid()}")
    tmp.write_text(json.dumps(data))
    os.chmod(tmp, 0o600)
    tmp.replace(path)


def read() -> dict:
    """Return the last reading, or the one kept over a restart if none is newer. {} without any."""
    for path in (LIVE, KEPT):
        got = _load(path)
        if isinstance(got.get("limits"), list) and got["limits"]:
            return got
    return {}


def forget() -> None:
    for path in (LIVE, KEPT, SESSIONS):
        path.unlink(missing_ok=True)


def epoch(iso) -> float | None:
    try:
        return datetime.fromisoformat(iso).timestamp()
    except (TypeError, ValueError, OverflowError):
        return None


def iso(seconds) -> str | None:
    try:
        return datetime.fromtimestamp(float(seconds), timezone.utc).isoformat()
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def ended(reset, now: float | None = None) -> bool:
    """Return whether the limit has reset since, so that its percentage means nothing now."""
    at = epoch(reset)
    return at is not None and at <= (time.time() if now is None else now)


def merge(old: dict, fresh: list[dict], source: str, now: float) -> dict:
    """Return the reading after `fresh`, a list of {name, pct, reset}, has come in.

    A status line knows only the week and the five hours. The limits that `/usage` added stay
    until they reset.
    """
    limits = [{**x, "at": now} for x in fresh]
    if source == "statusline":
        names = {x["name"] for x in fresh}
        limits += [x for x in old.get("limits", []) if isinstance(x, dict) and x.get("name") not in names
                   and (x.get("name") == WEEK or not ended(x.get("reset"), now))]
    order = {WEEK: 0, FIVE_HOURS: 1}
    limits.sort(key=lambda x: order.get(x["name"], 2))
    open_ = [x for x in limits if not ended(x.get("reset"), now)]
    top = max(open_, key=lambda x: x["pct"], default=None)
    for x in limits:
        x["active"] = x is top                     # the one that is reached first
    week = next((x for x in limits if x["name"] == WEEK), None)
    return {"at": now, "asked": now if source == "usage" else old.get("asked"), "ok": True, "source": source, "limits": limits,
            "week": week["pct"] if week else None, "week_reset": week["reset"] if week else None}


def store(fresh: list[dict], source: str, now: float | None = None) -> bool:
    """Keep a reading, and return whether it is news.

    It is news if a figure or a reset has changed, or if the last reading was older than STALE_S.
    """
    now = time.time() if now is None else now
    old = read()
    new = merge(old, fresh, source, now)
    try:
        write(LIVE, new)
        write(KEPT, new)
    except OSError:
        return False

    def said(u: dict) -> list:
        return [(x.get("name"), x.get("pct"), x.get("reset")) for x in u.get("limits", []) if isinstance(x, dict)]
    return said(old) != said(new) or now - float(old.get("at") or 0) > STALE_S


# ── the status line ───────────────────────────────────────────────────────────────────
def from_status_line(session: dict) -> list[dict]:
    """Return the limits in what Claude Code hands the status line, if they are news.

    Claude Code repeats a session's last figures each time it redraws the line. In an idle session
    they can be hours old. So they count only once the session's API time or a figure has changed.
    """
    limits = session.get("rate_limits")
    if not isinstance(limits, dict):
        return []
    got = [{"name": name, "pct": float(b["used_percentage"]), "reset": iso(b.get("resets_at"))}
           for key, name in KEYS.items() if isinstance(b := limits.get(key), dict)
           and isinstance(b.get("used_percentage"), (int, float)) and abs(b["used_percentage"]) < 1e6]
    sid = session.get("session_id")
    if not got or not isinstance(sid, str):
        return got
    cost = session.get("cost")
    spent = cost.get("total_api_duration_ms") if isinstance(cost, dict) else None
    seen = _load(SESSIONS)
    was = seen.pop(sid, None)
    now = {"api_ms": spent, "limits": {x["name"]: [x["pct"], x["reset"]] for x in got}}
    if was == now:
        return []
    seen[sid] = now
    try:
        write(SESSIONS, dict(list(seen.items())[-40:]))
    except OSError:
        pass
    if isinstance(was, dict) and was.get("api_ms") == spent:
        # A limit that only disappeared is no news of the others.
        before = was.get("limits") or {}
        return [x for x in got if before.get(x["name"]) != [x["pct"], x["reset"]]]
    # A session seen for the first time may have been idle for hours.
    if was is None:
        known = {x.get("name"): x for x in read().get("limits", []) if isinstance(x, dict)}
        return [x for x in got if not overtaken(x, known.get(x["name"]))]
    return got


def overtaken(x: dict, known: dict | None) -> bool:
    """Return whether the kept reading is newer than this one.

    Use only grows until the limit resets, so the lower figure is the older one. One point and
    two minutes of difference don't count, because `/usage` prints both rounded.
    """
    here, there = epoch(x["reset"]), epoch((known or {}).get("reset"))
    if here is None or there is None:
        return False
    return here < there - 120 or here < there + 120 and x["pct"] < known["pct"] - 1


# ── /usage ────────────────────────────────────────────────────────────────────────────
LINE = re.compile(r"^Current (?P<what>session|week)(?: \((?P<model>[^)]*)\))?: (?P<pct>\d+(?:\.\d+)?)% used(?P<rest>.*)$", re.M)
RESET = re.compile(r"resets (?:(?P<month>[A-Z][a-z]{2}) (?P<day>\d{1,2})(?:,| at) )?(?P<hour>\d{1,2})(?::(?P<minute>\d\d))? ?(?P<half>[ap]m)"
                   r"(?: \((?P<zone>[^)]+)\))?")
MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()


def reset_time(text: str, now: float) -> str | None:
    """Return the next moment that "resets Dec 23, 3pm (America/New_York)" means, as ISO time."""
    m = RESET.search(text)
    if not m:
        return None
    try:
        from zoneinfo import ZoneInfo
        zone = ZoneInfo(m["zone"]) if m["zone"] else datetime.now().astimezone().tzinfo
        here = datetime.fromtimestamp(now, zone)
        t = here.replace(hour=int(m["hour"]) % 12 + (12 if m["half"] == "pm" else 0), minute=int(m["minute"] or 0), second=0, microsecond=0)
        if m["month"]:
            t = t.replace(month=MONTHS.index(m["month"]) + 1, day=int(m["day"]))
            if t < here - timedelta(days=30):
                t = t.replace(year=t.year + 1)
        elif t <= here:
            t += timedelta(days=1)
        return t.astimezone(timezone.utc).isoformat()
    except (ValueError, KeyError, OSError):
        return None


def from_usage(text: str, now: float) -> list[dict]:
    """Return the limits in what `/usage` prints. The list is empty if they are "last-known"."""
    if "last-known" in text:
        return []
    out = []
    for m in LINE.finditer(text):
        model = m["model"] or ""
        name = FIVE_HOURS if m["what"] == "session" else WEEK if model in ("", "all models") else model.upper()
        out.append({"name": name, "pct": float(m["pct"]), "reset": reset_time(m["rest"], now)})
    return out
