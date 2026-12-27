"""The programs that start at login (`digitalis autostart`), as you, an app or Ubuntu set them to.

The files are the ones that GNOME and every other desktop read (XDG autostart): NAME.desktop in
~/.config/autostart, and in /etc/xdg/autostart for all users. systemd makes a service of each, by
the rules for such files. This picks the ones to start, and leaves out what Digitalis does itself.
"""
from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import sys
import time
from pathlib import Path
from typing import NamedTuple

from .base import CONF, HOME, Fail, NoSuch, near, usage, write_atomic
from .gpu import app_gpu_env
from .proc import notify, sh

LOGIN_OWN = CONF / "autostart"
LOGIN_SYSTEM = tuple(Path(d) / "autostart" for d in (os.environ.get("XDG_CONFIG_DIRS") or "/etc/xdg").split(":") if d)
# The programs that a notification has named: one that is new here is said once.
LOGIN_KNOWN = Path(os.environ.get("XDG_STATE_HOME", HOME / ".local/state")) / "digitalis/autostart.json"
# What the services get beside systemd's variables. In the runtime folder, so it ends with the login.
DROP_IN = Path(os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")) / "systemd/user/app-@autostart.service.d/digitalis.conf"
SERVICES_GLOB = "app-*@autostart.service"
# These belong to one process, or are about systemd's own services.
NOT_PASSED = {"_", "PWD", "OLDPWD", "SHLVL", "INVOCATION_ID", "JOURNAL_STREAM", "MANAGERPID", "MANAGERPIDFDID", "SYSTEMD_EXEC_PID", "NOTIFY_SOCKET",
              "LISTEN_FDS", "LISTEN_PID", "LISTEN_FDNAMES", "MEMORY_PRESSURE_WATCH", "MEMORY_PRESSURE_WRITE"}
TRAY = "org.kde.StatusNotifierWatcher"
TRAY_WAIT_S = 15.0          # an app that is there before the tray never shows its icon

# What Digitalis does itself, or can't use, by the name of the program or of its file: a second one gets in the way.
_NOTICES, _PROMPT, _LOCKS = "Digitalis has notifications", "Digitalis asks for the password", "Digitalis locks the screen"
INSTEAD = {
    "nm-applet": "Digitalis has NETWORK on the bar", "blueman-applet": "Digitalis has BLUETOOTH on the bar",
    "waybar": "Digitalis starts the bar", "nvidia-settings-autostart": "its settings are for X11, and it wakes the graphics card",
    **dict.fromkeys(("redshift", "redshift-gtk"), "it works with X11 only, and Digitalis has night light"),
    "geoclue-demo-agent": "a demonstration", "ubuntu-report": "it sends Ubuntu a report on this computer",
    **dict.fromkeys(("dunst", "mako", "swaync", "notify-osd", "xfce4-notifyd", "mate-notification-daemon", "notification-daemon"), _NOTICES),
    **dict.fromkeys(("hyprpolkitagent", "polkit-gnome-authentication-agent-1", "polkit-mate-authentication-agent-1", "polkit-kde-authentication-agent-1",
                     "lxqt-policykit-agent", "lxpolkit", "xfce-polkit"), _PROMPT),
    **dict.fromkeys(("hypridle", "swayidle", "xss-lock", "light-locker", "xscreensaver", "gnome-screensaver", "mate-screensaver", "xfce4-screensaver"), _LOCKS),
    **dict.fromkeys(("picom", "compton"), "Hyprland does this"),
}
# These start another program, so their name says nothing about it.
LAUNCHERS = ("env", "sh", "bash", "flatpak", "snap", "python3", "gtk-launch")


class Login(NamedTuple):
    id: str                 # the file's name without .desktop
    name: str
    path: Path
    why: str                # why it doesn't start. "" if it does
    off: bool = False       # it is switched off
    listed: bool = True     # a program that somebody chose, not a part of the system

    @property
    def service(self) -> str:
        """The name that systemd's generator gives it (systemd-escape)."""
        name = "".join(c if c.isascii() and (c.isalnum() or c in ":_" or c == "." and i) else "".join(f"\\x{b:02x}" for b in c.encode())
                       for i, c in enumerate(self.id))
        return f"app-{name}@autostart.service"


# ── the files
def keys_of(text: str) -> dict[str, str]:
    """Return the keys of the [Desktop Entry] group."""
    part = re.search(r"^\[Desktop Entry\][ \t]*$(.*?)(?=^\[|\Z)", text, re.M | re.S)
    lines = (line.partition("=") for line in (part[1] if part else "").splitlines() if "=" in line and not line.lstrip().startswith("#"))
    return {k.strip(): v.strip() for k, _, v in lines}


def text_of(path: Path) -> str:
    try:
        return path.read_text(errors="replace")
    except OSError:
        return ""


def local_name(keys: dict[str, str]) -> str:
    """Return the name in the language of the session."""
    lang = (os.environ.get("LC_ALL") or os.environ.get("LC_MESSAGES") or os.environ.get("LANG") or "").partition(".")[0]
    return keys.get(f"Name[{lang}]") or keys.get(f"Name[{lang.partition('_')[0]}]") or keys.get("Name", "")


def program(command: str) -> str:
    """Return the name of the program that a line starts, past env and its variables. "" if it can't be read."""
    try:
        words = shlex.split(command)
    except ValueError:
        return ""
    while words and (words[0] == "env" or "=" in words[0]):
        words.pop(0)
    return os.path.basename(words[0]) if words else ""


def started_by_hand() -> set[str]:
    """Return the programs that the user's local.conf starts. A second one would be too many."""
    lines = re.findall(r"^\s*exec(?:-once)?\s*=\s*(?:\[[^]]*\])?(.*)", text_of(CONF / "hypr/local.conf"), re.M)
    return {program(part) for line in lines for part in re.split(r"[;&|]+", line)} - {"", *LAUNCHERS}


def is_true(value: str | None) -> bool:
    return (value or "").lower() in ("true", "1")


def why_not(name: str, keys: dict[str, str], desktops: set[str], by_hand: set[str]) -> str:
    """Return why a program doesn't start here, in a few words, or "" if it does."""
    here = lambda key: bool(desktops & {d for d in keys[key].split(";") if d})
    does = program(keys.get("Exec", ""))
    if not does:
        return "its file names no program"
    if why := INSTEAD.get(does) or INSTEAD.get(name):
        return why
    if "OnlyShowIn" in keys and not here("OnlyShowIn") or "NotShowIn" in keys and here("NotShowIn"):
        return "it's for another desktop"
    if is_true(keys.get("X-systemd-skip")) or keys.get("X-GNOME-Autostart-Phase"):
        return "systemd or GNOME starts it"          # the generator leaves these out
    for needs in filter(None, (keys.get("TryExec"), shlex.split(keys["Exec"])[0])):
        if not shutil.which(needs):
            return f"{os.path.basename(needs)} isn't installed"
    if does in by_hand:
        return "your local.conf starts it"
    return ""


def login_programs() -> list[Login]:
    """Return every program that is set to start at login, by name. A file of the user's own hides the system's of that name."""
    files: dict[str, Path] = {}
    for folder in (LOGIN_OWN, *LOGIN_SYSTEM):
        for f in sorted(folder.glob("*.desktop")):
            files.setdefault(f.stem, f)
    desktops, by_hand = set((os.environ.get("XDG_CURRENT_DESKTOP") or "Hyprland").split(":")), started_by_hand()
    found = []
    for name, path in files.items():
        keys = keys_of(text_of(path))
        off = is_true(keys.get("Hidden")) or keys.get("X-GNOME-Autostart-enabled", "").lower() == "false"
        # A copy that only switches a part of the system off stays one of its parts.
        listed = not is_true(keys.get("NoDisplay")) or path.parent == LOGIN_OWN and not any((d / path.name).exists() for d in LOGIN_SYSTEM)
        found.append(Login(name, local_name(keys) or name, path, why_not(name, keys, desktops, by_hand), off, listed))
    return sorted(found, key=lambda e: e.name.casefold())


# ── at login, and at its end
def drop_in() -> str:
    """Return what gives the services the variables that an app has when a key starts it.

    The others are in systemd's environment. Those for Qt or the pointer aren't, because it can
    outlive this session, and GNOME's apps would get them.
    """
    quoted = (f"{k}={v}".replace("\\", "\\\\").replace('"', '\\"').replace("%", "%%")
              for k, v in sorted({**os.environ, **app_gpu_env()}.items()) if k not in NOT_PASSED and v.isprintable())
    return "[Service]\n" + "".join(f'Environment="{q}"\n' for q in quoted)


def autostart() -> None:
    """Start the programs, once the bar has a place for their icons. Say so if one of them is new."""
    chosen = [e for e in login_programs() if not e.why and not e.off]
    if not chosen:
        return
    DROP_IN.parent.mkdir(parents=True, exist_ok=True)
    write_atomic(DROP_IN, drop_in(), 0o600)
    # systemd made the services when the user logged in first, which can be a while ago.
    if not (r := sh("systemctl", "--user", "daemon-reload", timeout=30)) or r.returncode:
        return
    end = time.monotonic() + TRAY_WAIT_S
    while time.monotonic() < end and (r := sh("busctl", "--user", "status", TRAY)) and r.returncode:
        time.sleep(0.25)
    # restart, because one may be left from a session that ended without a logout
    sh("systemctl", "--user", "--no-block", "restart", *(e.service for e in chosen), timeout=15)
    tell_new([e for e in chosen if e.listed])


def tell_new(chosen: list[Login]) -> None:
    """Name the programs that start here for the first time."""
    try:
        known = set(json.loads(LOGIN_KNOWN.read_text()))
    except (OSError, ValueError, TypeError):
        known = set()
    new = [e for e in chosen if e.id not in known]
    if not new:
        return
    names = ", ".join(e.name for e in new[:4]) + (f" and {len(new) - 4} more" if len(new) > 4 else "")
    notify("New at login" if known else "These start at login", f"{names}\nTo switch one off: Super+Shift+T, then type login.",
           tag="digitalis-autostart", subject="Programs")
    write_atomic(LOGIN_KNOWN, json.dumps(sorted(known | {e.id for e in new})) + "\n", 0o600)


def autostart_end() -> None:
    """End the programs. As services of systemd they would outlive the session."""
    # Not waited for: a restart is due in SESSION_END_MARGIN seconds, and Hyprland has to be gone by then.
    sh("systemctl", "--user", "--no-block", "stop", SERVICES_GLOB)
    DROP_IN.unlink(missing_ok=True)


# ── the switch
def switched(text: str, to: bool) -> str:
    """Return a file with its program switched on or off, as GNOME's own tools do it."""
    head, group, rest = text.partition("[Desktop Entry]")
    main, bracket, others = rest.partition("\n[")
    main = re.sub(r"\n(Hidden|X-GNOME-Autostart-enabled)[ \t]*=[^\n]*", "", main)
    return head + group + (main if to else "\nX-GNOME-Autostart-enabled=false" + main) + bracket + others


def login_switch(e: Login, to: bool) -> None:
    """Switch a program on or off. It counts in GNOME too, because the file is the same one."""
    own = LOGIN_OWN / f"{e.id}.desktop"
    text = switched(text_of(e.path), to)
    system = next((f for d in LOGIN_SYSTEM if (f := d / own.name).exists()), None)
    if to and system and keys_of(text) == keys_of(text_of(system)):
        own.unlink(missing_ok=True)                  # the copy was only there to switch it off
        return
    if own.is_symlink():
        own.unlink()                                 # often a link to the app's own file, which stays as it is
    write_atomic(own, text)


def installed_apps() -> dict[str, tuple[str, Path]]:
    """Return the installed apps that a menu would show: ID -> name and file."""
    data = [os.environ.get("XDG_DATA_HOME") or str(HOME / ".local/share"), *(os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share").split(":")]
    found: dict[str, tuple[str, Path]] = {}
    for folder in dict.fromkeys(data):
        for f in Path(folder, "applications").glob("*.desktop"):
            if f.stem not in found and (keys := keys_of(text_of(f))).get("Exec"):
                found[f.stem] = "" if is_true(keys.get("NoDisplay")) or is_true(keys.get("Hidden")) or is_true(keys.get("Terminal")) else local_name(keys) or f.stem, f
    return {k: v for k, v in found.items() if v[0]}


def login_named(word: str, names: dict[str, str]) -> str:
    """Return the ID that a word means: an ID or a whole name, else a part of one name."""
    if word in names:
        return word
    low = word.casefold()
    hits = [k for k, n in names.items() if low == n.casefold()] or [k for k, n in names.items() if low in n.casefold()]
    if len(hits) == 1:
        return hits[0]
    if hits:
        raise Fail(f"{word} could be any of these: {', '.join(f"{names[k]} ({k})" for k in hits)}.\n  Use the full name, or what is in the brackets.")
    return ""


def cmd_autostart(args: list[str]) -> None:
    """Handle `digitalis autostart [on|off|toggle NAME]`."""
    if args and (args[0] not in ("on", "off", "toggle") or len(args) < 2):
        usage("autostart")
    there = {e.id: e for e in login_programs()}
    if not args:
        return login_listing(list(there.values()))
    word = " ".join(args[1:])
    if hit := login_named(word, {k: e.name for k, e in there.items()}):
        e = there[hit]
        to = e.off if args[0] == "toggle" else args[0] == "on"
        if to and e.why:
            raise Fail(f"{e.name} doesn't start here: {e.why}.")
        if to == e.off:
            login_switch(e, to)
        return switch_said(e.name, to)
    apps = installed_apps()
    if args[0] == "off" or not (hit := login_named(word, {k: n for k, (n, _f) in apps.items()})):
        raise NoSuch(f"There's no {'program at login' if args[0] == 'off' else 'app'} called {word}."
                   f"{near(word, [e.name for e in there.values()] if args[0] == 'off' else [n for n, _f in apps.values()])}")
    name, path = apps[hit]
    write_atomic(LOGIN_OWN / path.name, text_of(path))
    switch_said(name, True)


def switch_said(name: str, to: bool) -> None:
    said = f"{name} {'starts at every login' if to else 'no longer starts at login'}"
    print(f"{said}, in GNOME too.")
    if not sys.stdout.isatty():                      # the menu has closed, and nothing else shows it
        notify(said, "In GNOME too.", tag="digitalis-autostart", subject="Programs")


def login_listing(found: list[Login]) -> None:
    def rows(some: list[Login], word) -> None:
        width = min(36, max((len(e.name) for e in some), default=0))
        for e in some:
            print(f"  {e.name if len(e.name) <= width else e.name[:width - 1] + "…":<{width}}  {word(e)}")
    mine, parts = [e for e in found if e.listed], [e for e in found if not e.listed]
    said = lambda e: "off" if e.off else f"doesn't start: {e.why}" if e.why else "on"
    print("Programs that start at login:" if mine else "No program of yours starts at login. digitalis autostart on NAME adds one.")
    rows(mine, said)
    print("\nParts of the system:")
    rows(parts, said)
