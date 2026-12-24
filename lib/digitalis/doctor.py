"""What is wrong with the desktop, and the command that repairs it (`digitalis doctor`).

It reads, and changes nothing: no file is written, and no program is started or signalled. A program
with a socket is asked for a sign of life. That takes ANSWER_S at most, because all of them are
asked at once.
"""
from __future__ import annotations

import contextlib
import json
import os
import re
import shlex
import socket
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from typing import NamedTuple

from .base import CONF, CURRENT, HOME, REPO, RUN, TEMPLATES, Fail, usage
from .proc import copies, have, in_session, pids_named, running_pid, sh, starting
from .services import SERVICES, Service
from .hypr import hypr_json, in_hyprland
from .state import DRIFT_MODE, STATE_FILE, THEMES_FILE, load_state
from .palette import PALETTE, load_palette, read_toml
from .iridium import drift_held
from .render import RENDERED, expand
from .residents import stock_agent_up
from .watch import STARTS, resident_wanted
from .session import and_list

from common.labels import MODE_ALIASES
from common.settings import BY_KEY, checked

# A program that needs longer is frozen, and one that is being started again is back by then.
ANSWER_S = 2.0
# Waybar reads its settings this long after it starts, and a first login writes them at the same
# time.
LOGIN_S = 0.5
OFTEN = 3               # starts in the last hour that are worth a word
HOUR_S = 3600


class Finding(NamedTuple):
    """One thing that is wrong."""
    id: str             # for scripts
    what: str           # what is the case and what it means, in sentences
    command: str        # repairs it, or shows where to
    about: tuple = ()   # the programs of services.py, the files or the packages
    log: str = ""


class Seen(NamedTuple):
    """One program of services.py."""
    name: str
    # running | starting | frozen | unreachable | missing | stopped (on purpose) | off (not wanted)
    state: str
    pid: int = 0
    old: bool = False   # its files have changed since it started
    error: str = ""     # the last line of its last traceback, from this run


# What it means for someone at the desk. The others are missed by their name.
MEANS = {
    "hypridle": "Nothing dims or locks the screen by itself, and the computer won't sleep.",
    "idle": "Nothing starts again what stops, and a low battery gives no warning.",
    "auth": "Apps can't ask for your password.",
    "modal": "If a menu crashes while it's open, the shortcuts stay off.",
    "thaw": "A terminal can stay frozen after a change of workspace.",
    "osd": "Volume and brightness still change, but nothing shows it.",
    "quick": "Resting the pointer on the bar opens nothing.",
}
# What doesn't follow from the table: a start of its own, or a command that would keep the terminal.
START = {"bar": "bar restart", "waybar": "bar restart", "drift": "theme reload"}
RESTART = {"hypridle": "idle apply", "idle": "idle apply", "bar": "bar restart", "waybar": "bar restart", "auth": "auth restart",
           "auth-watch": "auth restart"}
SOUND = {"pipewire": "PipeWire", "pipewire-pulse": "PipeWire's PulseAudio part", "wireplumber": "WirePlumber"}


# ── small things
def short(path: Path | str) -> str:
    """Return a path as someone would type it."""
    path = str(path)
    home = f"{HOME}/"
    return "~/" + shlex.quote(path.removeprefix(home)) if path.startswith(home) else shlex.quote(path)


def checkout() -> Path:
    """Return the checkout that the desktop runs from.

    It is the one that the `digitalis` command leads to, else this one.
    """
    link = (HOME / ".local/bin/digitalis").resolve()
    return link.parents[1] if link.name in ("dg", "digitalis") and link.is_file() else REPO


def capital(text: str) -> str:
    return text[:1].upper() + text[1:]


def edit(path: Path, line: int = 0, column: int = 0) -> str:
    """Return the command that opens a file at a place."""
    at = f"+{line},{column} " if column else f"+{line} " if line else ""
    return f"nano {at}{short(path)}"


# ── the programs
def stat_of(pid: int) -> tuple[str, float]:
    """Return a process's state letter and when it started, in seconds since the epoch.

    Return ("", 0.0) if it has ended.
    """
    try:
        fields = Path(f"/proc/{pid}/stat").read_text().rpartition(")")[2].split()
    except OSError:
        return "", 0.0
    since_boot = time.clock_gettime(time.CLOCK_BOOTTIME) - int(fields[19]) / os.sysconf("SC_CLK_TCK")
    return fields[0], time.time() - since_boot


def tree_of(service: Service, pid: int) -> Path:
    """Return the checkout that a program was started from."""
    try:
        argv = Path(f"/proc/{pid}/cmdline").read_bytes().split(b"\0")
        script = next(Path(a.decode()) for a in argv[1:] if a and not a.startswith(b"-"))
        return Path(os.readlink(f"/proc/{pid}/cwd"), script).resolve().parents[service.script.count("/")]
    except (OSError, StopIteration, UnicodeDecodeError, IndexError):
        return checkout()


def newest(folder: Path) -> float:
    """Return when the code in a folder last changed."""
    return max((f.stat().st_mtime for pattern in ("*.py", "*.css") for f in folder.rglob(pattern)), default=0.0)


def error_in(log: Path, before: bool = False) -> str:
    """Return the last line of the last traceback of this run.

    With `before`, return that of the runs before it.
    """
    try:
        text = log.read_text(errors="replace")
    except OSError:
        return ""
    earlier, _mark, now = text.rpartition("── ")
    found = re.findall(r"^Traceback \(most recent call last\):\n(?:[ \t].*\n)*(\S.*)", earlier if before else now or text, re.M)
    return found[-1].strip()[:200] if found else ""


def answers(name: str) -> str:
    """Ask a program over its socket for a sign of life. Return running, frozen or unreachable."""
    ask = {"menu.sock": b'{"op": "ping"}\n', "wall.sock": b'{"status": true}\n'}.get(name, b"ping")
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
            s.settimeout(ANSWER_S)
            s.connect(str(RUN / name))
            s.sendall(ask)
            s.recv(64)              # nothing, from older code, is a sign of life too
    except TimeoutError:
        return "frozen"
    except (FileNotFoundError, ConnectionRefusedError):
        return "unreachable"
    except OSError:
        pass
    return "running"


def wanted(service: Service) -> bool:
    """Return whether it should be running now. D-Bus starts mako when a notification comes."""
    if service.name == "drift":
        return load_state()["mode"] == DRIFT_MODE and not drift_held()
    try:
        return resident_wanted(service.name) if service.watched else service.name in ("waybar", "idle")
    except Fail:                    # the settings can't be read, which is a finding of its own
        return False


def pid_of(service: Service, others: dict[str, list[int]]) -> int:
    return running_pid(service.name) or 0 if service.script else next(filter(in_session, others[service.name]), 0)


def look() -> list[Seen]:
    """Return every program of services.py as it is now.

    One that is missing gets ANSWER_S to come back.
    """
    names = [s.name for s in SERVICES if not s.script]
    pids: dict[str, int] = {}
    end = time.monotonic() + ANSWER_S
    while True:
        others = pids_named(*names)
        pids = {s.name: pid_of(s, others) for s in SERVICES}
        missing = [s for s in SERVICES if not pids[s.name] and wanted(s) and not (RUN / f"{s.name}.off").exists()]
        if pids["auth-watch"]:                              # it is about to start the prompt, or has the other one run
            missing = [s for s in missing if s.name != "auth"]
        if not missing or time.monotonic() >= end:
            break
        time.sleep(0.1)
    if any(s.name == "auth" for s in missing) and stock_agent_up():
        missing = [s for s in missing if s.name != "auth"]
    bar_file = expand(next(t["out"] for t in read_toml(TEMPLATES / "manifest.toml")["t"] if t["src"] == "waybar-config.jsonc"))
    changed: dict[Path, float] = {}

    def one(s: Service) -> Seen:
        pid = pids[s.name]
        letter, since = stat_of(pid) if pid else ("", 0.0)
        if not letter:
            return Seen(s.name, "stopped" if (RUN / f"{s.name}.off").exists() else "starting" if starting(s.name) else
                        "missing" if s in missing else "off")
        if s.script:
            files = max(changed[tree_of(s, pid) / folder] for folder in s.loads)
        else:
            files = bar_file.stat().st_mtime - LOGIN_S if s.name == "waybar" and bar_file.exists() else 0.0
        state = "frozen" if letter in "Tt" else answers(s.socket) if s.socket else "running"
        if state == "unreachable" and (time.time() - since < ANSWER_S or files > since):
            state = "running"                               # it listens in a moment, or older code did it elsewhere
        return Seen(s.name, state, pid, files > since, error_in(RUN / f"{s.name}.log"))
    for s in SERVICES:
        for folder in s.loads if pids[s.name] else ():
            path = tree_of(s, pids[s.name]) / folder
            changed[path] = changed.get(path) or newest(path)
    with ThreadPoolExecutor(len(SERVICES)) as pool:
        return list(pool.map(one, SERVICES))


def restart(service: Service, pid: int, hard: bool = False) -> str:
    """Return the command that starts a program again.

    One without a verb is ended: what keeps it starts it again.
    """
    if service.name in RESTART:
        return f"digitalis {RESTART[service.name]}"
    if service.script.startswith("widgets/") and service.watched and not service.start:
        return f"digitalis {service.command.split()[0]} restart"
    return f"kill -9 {pid}" if hard else f"kill {pid}"


def keyboard_node() -> Path | None:
    """Return the device of the keyboard's lighting."""
    return next(Path("/dev/input/by-id").glob("usb-MSI_MysticLight_MS-1605*-hidraw"), None)


def missing_one(s: Service, starts: int) -> Finding:
    """Return what to say of a program that should run and doesn't."""
    log = RUN / f"{s.name}.log"
    what = [f"{capital(s.called)} isn't running.", MEANS.get(s.name, "")]
    if s.name == "kbd":
        node = keyboard_node()
        if node and not os.access(node, os.W_OK):
            return Finding("permission", "The keyboard is there, but lighting it needs permission.", short(checkout() / "install/keyboard.sh"), (s.name,))
        command = f"digitalis kbd {load_state()['kbd']}"
    else:
        command = f"digitalis {START.get(s.name) or s.command}"
    if why := error_in(log):
        what.append(f"It ended with {why}")
    elif starts >= OFTEN:
        what.append(f"It has stopped {starts} times in the last hour.")
    return Finding("missing", " ".join(filter(None, what)), command, (s.name,), str(log) if log.exists() else "")


def lately() -> dict[str, int]:
    """Return how often the watch has started each program again in the last hour."""
    found: dict[str, int] = {}
    try:
        lines = STARTS.read_text(errors="replace").splitlines()
    except OSError:
        return found
    for line in lines:
        try:
            event = json.loads(line)
            if time.time() - datetime.fromisoformat(event["at"]).timestamp() < HOUR_S:
                found[event["name"]] = found.get(event["name"], 0) + 1
        except (ValueError, KeyError, TypeError):
            continue
    return found


def programs(seen: list[Seen]) -> list[Finding]:
    """Return what is wrong with the programs."""
    found, starts, records = [], lately(), {s.name: s for s in SERVICES}
    for x in seen:
        s, log = records[x.name], RUN / f"{x.name}.log"
        name = capital(s.called)
        if x.state == "missing":
            found.append(missing_one(s, starts.get(s.name, 0)))
        elif x.state == "frozen":
            found.append(Finding("frozen", f"{name} is frozen: it runs, but doesn't answer.", restart(s, x.pid, hard=True), (s.name,),
                                 str(log) if log.exists() else ""))
        elif x.state == "unreachable":
            found.append(Finding("unreachable", f"{name} runs, but nothing can reach it. Its socket, {s.socket}, leads nowhere.",
                                 restart(s, x.pid), (s.name,), str(log) if log.exists() else ""))
        elif x.state == "running" and starts.get(s.name, 0) >= OFTEN:
            why = error_in(log, before=True)
            found.append(Finding("restarts", f"{name} has stopped {starts[s.name]} times in the last hour, and was started again."
                                 + (f" The last time with {why}" if why else ""), f"tail -n 40 {short(log)}", (s.name,), str(log)))
        elif x.state == "running" and x.error:
            found.append(Finding("error", f"{name} ran into an error and went on: {x.error}", restart(s, x.pid), (s.name,), str(log)))
    # The lock ends by itself, and tools/dev never touches the keyboard's controller.
    old = [x for x in seen if x.old and x.state != "frozen" and x.name != "lock"]
    if board := next((x for x in old if x.name == "kbd"), None):
        old.remove(board)
        found.append(Finding("old", f"{capital(records['kbd'].called)} still runs the code from before its files changed.",
                             restart(records["kbd"], board.pid), ("kbd",)))
    if old:
        called = [records[x.name].called for x in old]
        what = (f"{capital(called[0])} still runs the code from before its files changed." if len(old) == 1 else
                f"{len(old)} programs still run the code from before their files changed: {and_list(called)}.")
        found.append(Finding("old", what, f"{short(checkout() / 'tools/dev')} reload", tuple(x.name for x in old)))
    return found


def doubles(seen: list[Seen]) -> list[Finding]:
    """Return the programs that run more than once. The first copies are out of reach, and work on."""
    found, there = [], copies(*(s.name for s in SERVICES if s.script))
    for s, x in zip(SERVICES, seen):
        pids = list(dict.fromkeys([*there.get(s.name, ()), *([x.pid] if x.pid else [])]))
        if len(pids) > 1:
            command = restart(s, 0)
            if command.startswith("kill"):           # the last one is the one that `digitalis` reaches
                command = f"kill {' '.join(map(str, pids[:-1]))}"
            found.append(Finding("double", f"{capital(s.called)} runs {len(pids)} times at once. There should be one.", command, (s.name,)))
    return found


def leftovers(seen: list[Seen]) -> list[Finding]:
    """Return the sockets that a program left behind when it was killed.

    One that is wanted again takes its own away.
    """
    pending = {s.socket for s, x in zip(SERVICES, seen) if x.state in ("missing", "starting", "running", "frozen", "unreachable")}
    dead = [f for f in sorted(RUN.glob("*.sock")) if f.name not in pending and answers(f.name) == "unreachable"]
    if not dead:
        return []
    what = (f"{dead[0].name} was left behind by a program that was killed." if len(dead) == 1 else
            f"{and_list([f.name for f in dead])} were left behind by programs that were killed.")
    return [Finding("leftover", f"{what} Nothing answers there.", "rm " + " ".join(short(f) for f in dead), tuple(f.name for f in dead))]


# ── the files
def settings() -> list[Finding]:
    """Return what is wrong with state.json and themes.json."""
    found = []
    for path, lost in ((STATE_FILE, "every setting is at its default"), (THEMES_FILE, "your saved modes and the custom hue are missing")):
        try:
            raw = json.loads(path.read_text())
        except FileNotFoundError:
            continue
        except OSError as e:
            found.append(Finding("settings", f"{path.name} can't be read ({e.strerror}), so {lost}.",
                                 f'sudo chown "$USER": {short(path)} && chmod u+rw {short(path)}', (path.name,)))
            continue
        except ValueError as e:
            line, column = getattr(e, "lineno", 0), getattr(e, "colno", 0)
            where = f" Line {line}, column {column}: {getattr(e, 'msg', e)}." if line else ""
            found.append(Finding("settings", f"{path.name} isn't valid JSON, so {lost}.{where} The next setting you change starts it afresh, "
                                 f"and keeps this one as {path.name}.broken.", edit(path, line, column), (path.name,)))
            continue
        if path != STATE_FILE:
            continue
        raw = raw if isinstance(raw, dict) else {}
        wrong = [k for k, v in raw.items() if k in BY_KEY and checked(BY_KEY[k], v) is None]
        mode = raw.get("mode")
        if isinstance(mode, str) and load_state()["mode"] != MODE_ALIASES.get(mode, mode):
            wrong.append("mode")
        if wrong:
            found.append(Finding("settings", f"{path.name} has a value for {and_list(wrong)} that Digitalis doesn't know. The default is used.",
                                 edit(path), (path.name,)))
    return found


def links() -> list[Finding]:
    """Return the links into the checkout that are missing or lead elsewhere.

    ~/.zshrc may be a file of the user's.
    """
    tree, bad = checkout(), []
    for f in read_toml(TEMPLATES / "manifest.toml")["file"]:
        if f["place"] != "linked":
            continue
        path = expand(f["path"])
        if path.resolve() != (tree / f["to"]).resolve() and (path.name != ".zshrc" or path.is_symlink()):
            bad.append((path, "isn't there" if not path.is_symlink() and not path.exists() else "leads nowhere" if not path.exists() else "is another file"))
    if not bad:
        return []
    what = " ".join(f"{short(path)} {how}." for path, how in bad[:3]) + (f" So it is with {len(bad) - 3} more." if len(bad) > 3 else "")
    return [Finding("links", f"{what} The installer links {'it' if len(bad) == 1 else 'them'} into {short(tree)}.",
                    short(tree / "install/link.sh"), tuple(short(path) for path, _how in bad))]


def packages() -> list[Finding]:
    """Return the packages of the [core] group that aren't there.

    A program that came some other way counts.
    """
    try:
        core = (REPO / "install/packages.txt").read_text().partition("\n[core]\n")[2].partition("\n[")[0]
    except OSError:
        return []
    names = [line.strip() for line in core.splitlines() if line.strip() and not line.startswith("#")]
    r = sh("dpkg-query", "-W", "-f=${db:Status-Status} ${Package}\n", *names, capture=True)
    if r is None or not r.stdout:                           # another system, or dpkg is busy
        return []
    there = {line.partition(" ")[2] for line in r.stdout.splitlines() if line.startswith("installed ")}
    gone = [name for name in names if name not in there and not have(name)]
    if not gone:
        return []
    what = (f"{gone[0]} isn't installed, and Digitalis needs it." if len(gone) == 1 else
            f"{len(gone)} packages that Digitalis needs aren't installed: {and_list(gone)}.")
    return [Finding("packages", what, f"sudo apt install {' '.join(gone)}", tuple(gone))]


def colours() -> list[Finding]:
    """Return whether the palette can be read, and its files are there and up to date."""
    build = [Finding("palette", "The palette can't be read, so no mode has its colours and a switch does nothing.",
                     f"python3 {short(checkout() / 'palette/build.py')}", (short(PALETTE),))]
    try:
        load_palette()
        manifest = read_toml(TEMPLATES / "manifest.toml")
    except Fail:
        return build
    made = {expand(t["out"]) for t in manifest["t"] if t["out"].startswith("@current/")} | {CURRENT / "bar-mode.json"}
    with contextlib.suppress(OSError):              # and those that Hyprland reads
        lines = (CONF / "hypr/hyprland.conf").read_text().splitlines()
        made |= {Path(os.path.expanduser(line.split("=")[1].strip())) for line in lines if re.match(r"source = \S+/current/", line)}
    gone = sorted(p.name for p in made if not p.exists())
    try:
        if "modes" not in json.loads((CURRENT / "palette.json").read_text()):
            gone.append("palette.json")
    except (OSError, ValueError):
        gone.append("palette.json")
    if gone:
        listed = and_list(gone) if len(gone) < 4 else f"{len(gone)} files"
        return [Finding("colours", f"The colours of the mode aren't complete: {listed} can't be read in {short(CURRENT)}. What starts now looks wrong.",
                        "digitalis theme reload", tuple(gone))]
    sources = [f for d in (checkout() / "templates", checkout() / "palette") for f in d.rglob("*") if f.suffix != ".pyc" and f.is_file()]
    if RENDERED.exists() and max(f.stat().st_mtime for f in sources) > RENDERED.stat().st_mtime:
        return [Finding("templates", "The templates have changed since the apps' settings were last written.", "digitalis theme reload")]
    return []


def hyprland() -> list[Finding]:
    """Return what Hyprland rejects of its settings."""
    said = hypr_json("configerrors")
    if not isinstance(said, list):
        return [Finding("hyprland", "Hyprland doesn't answer.", "hyprctl version")]
    errors = [e.strip() for e in said if isinstance(e, str) and e.strip() not in ("", "no errors")]
    # An error in a sourced file comes a second time, quoted by an error for the line that sources
    # it.
    errors = [e for e in errors if not any(e != other and e.endswith(other) for other in errors)]
    if not errors:
        return []
    first = " ".join(errors[0].split())
    many = f"Hyprland objects to {len(errors)} lines of its settings. The first:" if len(errors) > 1 else "Hyprland objects to a line of its settings:"
    at = re.search(r"in file (\S+) at line (\d+)", first)
    path, line = (Path(at[1]), int(at[2])) if at else (HOME / ".config/hypr/hyprland.conf", 0)
    command = "digitalis theme reload" if path.is_relative_to(CURRENT) else edit(path, line)
    return [Finding("hyprland", f"{many} {first.removeprefix('Config error ')}", command, (short(path),))]


def sound() -> list[Finding]:
    """Return which part of the sound server isn't running."""
    there = pids_named(*SOUND)
    gone = [name for name in SOUND if not any(map(in_session, there[name]))]
    if not gone:
        return []
    who = "PipeWire isn't" if "pipewire" in gone else f"{capital(and_list([SOUND[n] for n in gone]))} {'is' if len(gone) == 1 else 'are'}n't"
    return [Finding("sound", f"{who} running, so there's no sound and the volume keys do nothing.",
                    "systemctl --user restart pipewire pipewire-pulse wireplumber", tuple(gone))]


# ── the report
def examine() -> tuple[list[Finding], list[Seen]]:
    """Return what is wrong, causes before what they cause, and the programs."""
    found = [*packages(), *settings(), *links(), *colours()]
    if not in_hyprland():
        return found, []
    seen = look()
    return [*found, *hyprland(), *sound(), *programs(seen), *doubles(seen), *leftovers(seen)], seen


def report(found: list[Finding], seen: list[Seen]) -> str:
    """Return the findings as text, or the one line of a desktop that is well."""
    asked = sum(bool(s.socket) for s, x in zip(SERVICES, seen) if x.pid)
    records = {s.name: s for s in SERVICES}
    out = [f"{len(found)} things are wrong." if len(found) > 1 else "One thing is wrong." if found else
           f"Nothing is wrong. {sum(bool(x.pid) for x in seen)} programs run, and the {asked} that can be asked answer." if seen else
           "Nothing is wrong with the files."]
    for f in found:
        out += ["", f.what, f"  {f.command}"] + ([f"  Log: {f.log}"] if f.log else [])
    notes = []
    if off := [records[x.name].called for x in seen if x.state == "stopped"]:
        notes.append(f"Stopped on purpose: {and_list(off)}.")
    if not seen:
        notes.append("This isn't a Digitalis session, so only the files were checked.")
    return "\n".join([*out, *([""] if found and notes else []), *notes])


def cmd_doctor(args: list[str]) -> None:
    """Handle `digitalis doctor`. The exit status is 1 if anything is wrong."""
    if args not in ([], ["--json"]):
        usage("doctor")
    found, seen = examine()
    if args:
        records = {s.name: s for s in SERVICES}
        print(json.dumps({"ok": not found, "checkout": str(checkout()), "findings": [f._asdict() for f in found],
                          "programs": [x._asdict() | {"restart": restart(records[x.name], x.pid) if x.pid else ""} for x in seen]},
                         ensure_ascii=False, indent=1))
    else:
        print(report(found, seen))
    if found:
        sys.exit(1)
