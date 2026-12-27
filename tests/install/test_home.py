# long, covers: install/ templates/manifest.toml lib/digitalis/render.py lib/digitalis/looks.py
"""The installer on a made-up home: install/install.sh twice, then uninstall.sh.

The home is then as it was, and a later run leaves what the user changed since. It also runs from a
folder behind a link, and from one that was moved in between. The root commands, GNOME's settings,
apt and the downloads are stand-ins. Nothing of the machine is touched.
"""
from __future__ import annotations

import atexit
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
tmp = Path(tempfile.mkdtemp(prefix="dg-install-"))
atexit.register(shutil.rmtree, tmp, True)
fails = 0


def check(what: str, ok: bool, *why) -> None:
    global fails
    if not ok:
        fails += 1
        print(f"  FAILED: {what}", *why)


def put(path: Path, text: str, mode: int = 0o644) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    path.chmod(mode)


# the repo without its media, and with the lock screen's pictures (drawn in the background, ~2 s)
# left out
repo = tmp / "digitalis"
shutil.copytree(REPO, repo, ignore=shutil.ignore_patterns(".git", ".claude", "__pycache__", "assets", "docs", "tests", "wall", "build"))
put(repo / "boot/lock.py", "raise SystemExit(1)\n")

shims = tmp / "bin"
SHIMS = {
    # apt can't refresh one source; the rest of what root would do is only written down
    "python3": "exit 9",                              # a venv's or conda's, without gi
    # an account that may not use sudo has the file `nosudo`; `test` looks into the other homes
    "sudo": '[ ! -e "$GS/../nosudo" ] || exit 1; case "$*" in "-n test"*) shift; exec "$@" ;; esac; echo "$*" >>"$LOG"; case "$*" in *"apt-get "*" update "*) echo "Hit:1 http://archive.ubuntu.com"; exit 100 ;; tee*) cat >/dev/null ;; esac; exit 0',
    "getent": 'cat "$GS/../passwd" 2>/dev/null; exec /usr/bin/getent "$@" | head -n "$( [ "$#" = 1 ] && echo 0 || echo 9 )"',
    "id": '[ "$1" = -nG ] && [ -e "$GS/../nosudo" ] && echo ann || exec /usr/bin/id "$@"', "pkexec": "exit 1", "systemctl": "exit 1", "curl": "exit 6", "hyprctl": '[ "$1" != plugin ] || echo hyprbars', "update-desktop-database": "exit 0",
    "fc-cache": "exit 0", "dpkg-query": "echo installed", "xdg-user-dir": 'echo "$HOME"',
    "dpkg": "echo /usr/lib/hyprland/libhyprbars.so",
}
for name, body in SHIMS.items():
    put(shims / name, f"#!/bin/sh\n{body}\n", 0o755)
# GNOME's settings: a file a key
SETTINGS = '''#!/usr/bin/python3
import os, sys
from pathlib import Path
d, a = Path(os.environ["GS"]), sys.argv[1:]
def put(k, v):
    (d / k).write_text(v if v[:1] == "'" else f"'{v}'")
def stock(k):
    f = d.with_name("gs-stock") / k
    return f.read_text() if f.exists() else None
if a[0] == "get":
    f = d / a[2]
    print(f.read_text()) if f.exists() else sys.exit(1)
elif a[0] == "set":
    put(a[2], a[3])
elif a[0] == "reset":
    put(a[2], stock(a[2]) or "stock")
elif a[0] == "read":                             # says nothing of a key that was never set
    f = d / a[1].rpartition("/")[2]
    if f.exists() and f.read_text() != stock(f.name): print(f.read_text())
elif a[0] == "dump":
    print("[/]", *(f"{f.name}={f.read_text()}" for f in d.iterdir()), sep="\\n")
elif a[0] == "load":
    for line in sys.stdin:
        k, eq, v = line.strip().partition("=")
        if eq: put(k, v)
'''
for name in ("gsettings", "dconf"):
    put(shims / name, SETTINGS, 0o755)
STOCK = {"color-scheme": "default", "gtk-theme": "Yaru", "icon-theme": "Yaru", "cursor-theme": "Yaru", "font-name": "Ubuntu Sans 11",
         "document-font-name": "Ubuntu Sans 11", "monospace-font-name": "Ubuntu Sans Mono 13", "font-rendering": "automatic",
         "accent-color": "blue", "button-layout": ":minimize,maximize,close"}
for k, v in STOCK.items():
    put(tmp / "gs" / k, f"'{v}'")
    put(tmp / "gs-stock" / k, f"'{v}'")
put(tmp / "gs/icon-theme", "'Papirus'")          # one that the user has set

home, here = tmp / "home", tmp / "here"
here.mkdir()
(tmp / "run").mkdir(mode=0o700)
env = {"HOME": str(home), "PATH": f"{shims}:/usr/bin:/bin", "XDG_RUNTIME_DIR": str(tmp / "run"), "LANG": "C.UTF-8", "GS": str(tmp / "gs"),
       "LOG": str(tmp / "root.log"), "DIGITALIS_ROOT": str(tmp / "root"), "DBUS_SESSION_BUS_ADDRESS": f"unix:path={tmp}/none",
       "PYTHONDONTWRITEBYTECODE": "1"}                # no USER: a cron job's or a container's environment


def run(script: str, *args: str, at: Path = repo, **more: str) -> subprocess.CompletedProcess:
    return subprocess.run([str(at / "install" / script), *args], env={**env, **more}, capture_output=True, text=True, cwd=here,
                          stdin=subprocess.DEVNULL, timeout=90)


def setting(key: str) -> str:
    return (tmp / "gs" / key).read_text().strip("'")


def files() -> dict[str, str]:
    """Every file and link in the home, by name: what it holds, or where it points.

    (fontconfig's own cache aside)
    """
    return {str(p.relative_to(home)): f"-> {os.readlink(p)}" if p.is_symlink() else p.read_bytes().hex()
            for p in home.rglob("*") if (p.is_symlink() or p.is_file()) and ".cache/fontconfig" not in str(p)}


# ── a home with things of its own ──
put(home / ".zshrc", "# mine\n")
put(home / ".config/hypr/hyprland.conf", "# mine\n")
put(home / ".config/hypr/plugins.conf", "plugin = /mine.so\n")
put(home / "dotfiles/kitty.conf", "# mine\n")
(home / ".config/kitty").mkdir()
(home / ".config/kitty/kitty.conf").symlink_to("../../dotfiles/kitty.conf")
put(home / ".config/gtk-3.0/bookmarks", "file:///srv Srv\n")
# a folder of links to dotfiles, one of them to nowhere yet
put(home / "dotfiles/systemd/user/mine.service", "# mine\n")
put(home / "dotfiles/systemd/user/xdg-desktop-portal-gnome.service", "# mine\n")
(home / ".config/systemd").symlink_to("../dotfiles/systemd")
(home / ".config/hypr/local.conf").symlink_to("../../dotfiles/not-yet.conf")
put(home / ".local/bin/prime-run", "#!/bin/sh\n", 0o755)
before = files()

r = run("link.sh", XDG_CONFIG_HOME=str(home / "elsewhere"))
check("a config folder elsewhere is refused before anything is changed", r.returncode == 1 and "XDG_CONFIG_HOME" in r.stderr and files() == before)

r = run("install.sh", "--yes", XDG_CONFIG_HOME=str(home / "elsewhere"))
check("by the whole installer too, before a package or a unit", r.returncode == 1 and "XDG_CONFIG_HOME" in r.stderr and files() == before
      and not (tmp / "root.log").exists())

UNSET = {f"XDG_{v}_HOME": "" for v in ("CONFIG", "DATA", "STATE", "CACHE")}         # set but empty is not set
r = run("install.sh", "--dry-run", "--with-boot", "--yes", **UNSET)
said = r.stdout
check("its dry run changes nothing and asks for no password", r.returncode == 0 and files() == before and not (tmp / "root.log").exists()
      and all(setting(k) == v for k, v in (STOCK | {"icon-theme": "Papirus"}).items()), r.stderr[-600:])
check("it is one list, with one end", said.count("Nothing changed.") == 1 and said.count("dry run") == 1 and "\033" not in said and "Would run " not in said.split("Boot and login")[0], said)
wanted = ["Would link ~/.config/hypr/binds.conf", "Your ~/.zshrc stays"]
wanted += [f"Would move your ~/{f} aside" for f in (".config/hypr/hyprland.conf", ".local/bin/prime-run",
                                                  ".config/systemd/user/xdg-desktop-portal-gnome.service")]
wanted += ["~/.config/kitty/kitty.conf   over yours, kept as kitty.conf.pre-digitalis", "Would set the dark style", "Would write entries for Screenshot"]
check("it names your files that would make way", all(w in said for w in wanted), [w for w in wanted if w not in said], said)
r = run("install.sh", "--yes", **UNSET)
once = files()
aside = {k.split(".pre-digitalis")[0] for k in once if ".pre-digitalis" in k}
unsaid = sorted(k for k in aside if not any(k.removeprefix("dotfiles/") in line and ("aside" in line or "over yours" in line) for line in said.splitlines()))
check("and the real run moves no others", not unsaid, unsaid)
# themes, cursors and launchers go by kind, links by path
KINDS = (".icons/Digitalis-", ".local/share/icons/Digitalis-", ".local/share/themes/Digitalis-", ".local/share/applications/", "dotfiles/")
named = {w.strip(",.") for w in said.split() if w.startswith("~/")}
silent = [k for k in once if once[k] != before.get(k) and k not in aside and ".pre-digitalis" not in k and not k.startswith(KINDS)
          and not any(f"~/{k}" == n or f"~/{k}".startswith(f"{n}/") for n in named | {"~/.config/gtk-3.0/bookmarks", "~/.config/btop/btop.conf"})]
check("nor does it write anywhere the list doesn't say", not silent, silent)
wanted = [n for n in said.split("theirs:\n")[1].split("\n»")[0].split() if n.startswith("~/")]
check("and it writes all the list says", wanted and all((home / n[2:]).exists() for n in wanted), [n for n in wanted if not (home / n[2:]).exists()])
check("a folder variable that is empty is one that isn't set", not list(here.iterdir()), list(here.iterdir()))
check("it installs, one package source out of reach", r.returncode == 0 and "couldn't refresh" in r.stderr, r.stdout[-600:], r.stderr[-900:])
check("no script trips over a missing name", "unbound" not in r.stderr and "Traceback" not in r.stderr, r.stderr[-900:])
check("the links are the repo's", all((home / p).resolve().is_relative_to(repo) and (home / p).exists() for p in
      (".config/hypr/hyprland.conf", ".config/hypr/scripts", ".local/bin/digitalis", ".config/systemd/user/xdg-desktop-portal-gnome.service")))
check("GNOME's settings are ours", setting("font-name").startswith("Inter ") and setting("color-scheme") == "prefer-dark"
      and setting("cursor-theme") == "Digitalis-Cursor" and setting("accent-color") != "blue")
check("but its windows keep their buttons", setting("button-layout") == STOCK["button-layout"], setting("button-layout"))
check("nothing is written through a link that leads nowhere", not (home / "dotfiles/not-yet.conf").exists())
record = (home / ".local/state/digitalis/install.state").read_text()
check("and as they were in the record: a value of yours, or that there was none", " icon-theme 'Papirus'\n" in record
      and all(f" {k} (default)\n" in record for k in STOCK if k != "icon-theme"), record)

# ── again, as an update does ──
(tmp / "gs/font-name").write_text("'Cantarell 13'")
(tmp / "gs/color-scheme").write_text("'default'")
(tmp / "gs/cursor-theme").write_text("'Mine'")
r = run("install.sh", "--yes")
twice = files()
check("again: nothing to change", r.returncode == 0 and twice == once, sorted(k for k in {*once, *twice} if once.get(k) != twice.get(k)))
time.sleep(0.5)                                      # the cursor's is set by a process nobody waits for
check("a font, a style and a cursor you chose since stay", setting("font-name") == "Cantarell 13" and setting("color-scheme") == "default"
      and setting("cursor-theme") == "Mine", setting("cursor-theme"))

# what `digitalis update` runs: nothing for root to do, so sudo isn't even tried
script = (repo / "install/install.sh").read_text()
put(tmp / "pam", script.partition("pam_text='")[2].partition("'")[0] + "\n")
put(repo / "install/install.sh", script.replace("PAM_LOCK=/etc/pam.d/digitalis-lock", f"PAM_LOCK={tmp}/pam")
    .replace("WATCHES=/etc/sysctl.d/60-digitalis-inotify.conf", f"WATCHES={tmp}/watches").replace("WATCHES_NOW=/proc/sys/fs/inotify/max_user_instances", f"WATCHES_NOW={tmp}/now"),
    0o755)
put(tmp / "now", "1024\n")
(tmp / "root.log").unlink(missing_ok=True)
state = home / ".local/state/digitalis/install.state"
state.write_text("".join(x for x in state.read_text().splitlines(True) if not x.startswith("buttons ")))
(tmp / "gs/button-layout").write_text("'appmenu:close'")               # as 0.3.0 leaves them
r = run("install.sh", "--update")
check("an update from 0.3.0 gives GNOME's windows their buttons back", setting("button-layout") == STOCK["button-layout"], setting("button-layout"))
(tmp / "gs/button-layout").write_text("'appmenu:close'")               # your own choice, after it
run("install.sh", "--update")
check("and only once", setting("button-layout") == "appmenu:close", setting("button-layout"))
kept = state.with_name("window-buttons")                               # 0.3.1's note in a session of Hyprland
put(kept, "'close:'\n")
run("install.sh", "--update", HYPRLAND_INSTANCE_SIGNATURE="none")
check("an update in Hyprland keeps the note of your buttons", setting("button-layout") == "appmenu:close" and kept.read_text() == "'close:'\n", setting("button-layout"))
run("install.sh", "--update")
check("and one in GNOME gives them back", setting("button-layout") == "close:" and not kept.exists(), setting("button-layout"))
check("an update needs no password when nothing is missing", r.returncode == 0 and not (tmp / "root.log").exists() and "Log out" not in r.stdout, r.stdout, r.stderr[-300:])
r = run("install.sh", "--update", "--dry-run")
check("and its dry run says so", r.returncode == 0 and "Everything it needs is here" in r.stdout and "apt" not in r.stdout, r.stdout)
(tmp / "pam").unlink()
r = run("install.sh", "--update", "--dry-run")
check("the dry run too says what a missing system file needs", "Would write" in r.stdout and "Would refresh apt" in r.stdout and not (tmp / "root.log").exists(), r.stdout)
put(tmp / "now", "128\n")
r = run("install.sh", "--dry-run")
check("too few file watches are raised", f"Would write {tmp}/watches" in r.stdout, r.stdout)
r = run("install.sh", "--update")
check("and asks for it when a system file is", (tmp / "root.log").exists(), r.stdout)
put(repo / "install/install.sh", script, 0o755)

r = run("plugins.sh", HYPRLAND_INSTANCE_SIGNATURE="none")
aside = list((home / ".config/hypr").glob("plugins.conf.pre-digitalis.*"))
check("title bars keep plugins of your own aside", r.returncode == 0 and [f.read_text() for f in aside] == ["plugin = /mine.so\n"], r.stderr[-300:])
conf = home / ".config/hypr/plugins.conf"
(tmp / "gs/button-layout").write_text(f"'{STOCK['button-layout']}'")
with conf.open("a") as f:
    f.write("plugin = /added.so\nplugin = /usr/lib/hyprland/libhyprexpo.so\n")          # (0.1 wrote the second)
r = run("plugins.sh", "--undo")
check("and come off, without a line of yours", r.returncode == 0 and conf.read_text().endswith("off.\nplugin = /added.so\n") and "next login" in r.stdout, r.stdout, r.stderr[-300:])
r = run("plugins.sh")
check("and on again from GNOME, before Hyprland has run", r.returncode == 0 and "plugin = /usr/lib/hyprland/libhyprbars.so" in conf.read_text() and conf.read_text().count("plugin =") == 2
      and "next login" in r.stdout, r.stdout, r.stderr[-300:])
check("and GNOME's windows keep their buttons", setting("button-layout") == STOCK["button-layout"], setting("button-layout"))

# ── and out ──
# the keyboard's rule is there, and its password prompt cancelled: the rest is done, and the record
# stays for the next run
put(tmp / "root/etc/udev/rules.d/70-digitalis-mysticlight.rules", "")
put(repo / "install/keyboard.sh", "#!/bin/sh\nexit 1\n", 0o755)
# a template of your own, whose file is over one of yours
put(home / ".config/digitalis/templates/manifest.toml", '[[t]]\nsrc = "app"\nout = "~/.config/own-app/colours"\n')
put(home / ".config/own-app/colours", "# DIGITALIS\n")
r = run("uninstall.sh", "--yes")
check("what your own template wrote goes, and the template stays", not (home / ".config/own-app/colours").exists()
      and (home / ".config/digitalis/templates/manifest.toml").exists())
check("a cancelled step is said, and doesn't stop the rest", r.returncode == 1 and "The keyboard's rule may still be there" in r.stderr
      and "What stays" in r.stdout and (home / ".local/state/digitalis/install.state").exists(), r.stdout[-400:], r.stderr[-600:])
put(repo / "install/keyboard.sh", "#!/bin/sh\n", 0o755)
# somebody else on this computer has it too: what both share stays, except with --everyone
rule = tmp / "root/etc/pam.d/digitalis-lock"
put(rule, "# DIGITALIS\n")
(tmp / "bob/.local/bin").mkdir(parents=True)
(tmp / "bob/.local/bin/digitalis").symlink_to("/nowhere/bin/dg")
put(tmp / "passwd", f"bob:x:59999:59999::{tmp}/bob:/bin/sh\n")
r = run("uninstall.sh", "--dry-run")
check("another account's desktop keeps what it shares", "in use by bob" in r.stdout and str(rule) not in r.stdout and "apt remove" not in r.stdout, r.stdout[-900:], r.stderr[-300:])
r = run("uninstall.sh", "--dry-run", "--everyone")
check("unless --everyone", f"Would remove {rule}" in r.stdout, r.stdout[-900:])
(tmp / "bob").chmod(0)
put(tmp / "nosudo", "")
put(tmp / "member/id", "#!/bin/sh\necho ann sudo\n", 0o755)          # sudo would ask for a password
r = run("uninstall.sh", "--dry-run", PATH=f"{tmp}/member:{env['PATH']}")
check("a dry run says whose home it can't see into", "in use by bob too" in r.stdout and f"Would remove {rule}" in r.stdout, r.stdout[-900:])
(tmp / "bob").chmod(0o755)
(tmp / "passwd").unlink()
(tmp / "gs/button-layout").write_text("'appmenu:'")                    # as a session that crashed leaves it
put(kept, "'close:'\n")
r = run("uninstall.sh", "--yes")
after = files()
check("it uninstalls", r.returncode == 0, r.stdout[-400:], r.stderr[-600:])
check("without sudo too, and says what stays", "may not use sudo" in r.stdout and rule.exists(), r.stdout[-600:])
(tmp / "nosudo").unlink()
check("only this home's boot screens are looked for", "boot screens" not in r.stdout + r.stderr and "Nothing of Digitalis here" not in r.stdout, r.stdout[-600:])
check("your files are back", {k: after.get(k) for k in before} == before, [k for k in before if after.get(k) != before[k]])
KEPT = (".config/btop/btop.conf", ".config/hypr/local.conf", ".config/digitalis/state.json", ".config/digitalis/templates/", ".config/user-dirs.")  # (the last is Ubuntu's own record of Pictures and the like)
check("and nothing of ours is left but what it says it leaves", not [k for k in after if k not in before and not k.startswith(KEPT)],
      [k for k in after if k not in before and not k.startswith(KEPT)])
check("GNOME's settings too", setting("gtk-theme") == "Yaru" and setting("icon-theme") == "Papirus" and setting("font-name") == "Cantarell 13")
check("and the buttons on GNOME's windows", setting("button-layout") == "close:", setting("button-layout"))
check("and the accent", setting("accent-color") == "blue", setting("accent-color"))
check("a cursor of yours stays", setting("cursor-theme") == "Mine")

# ── a home whose Hyprland folder is a link, with an empty list of plugins that is one too ──
put(home / ".config/hypr/plugins.conf", "plugin = /mine/libhyprbars.so\n")
run("plugins.sh", "--undo")
check("title bars that you set up yourself aren't taken off", (home / ".config/hypr/plugins.conf").read_text() == "plugin = /mine/libhyprbars.so\n")
shutil.rmtree(home)
put(home / "dotfiles/hypr/hyprland.conf", "# mine\n")
put(home / "dotfiles/plugins.conf", "")
(home / "dotfiles/hypr/plugins.conf").symlink_to("../plugins.conf")
(home / ".config").mkdir()
(home / ".config/hypr").symlink_to("../not-yet/hypr")
before = files()
r = run("install.sh", "--yes")
check("a folder that is a link to nowhere is named before anything is changed", r.returncode == 1 and "~/.config/hypr" in r.stderr and files() == before, r.stderr[-600:])
(home / ".config/hypr").unlink()
(home / ".config/hypr").symlink_to("../dotfiles/hypr")
marks = home / ".config/gtk-3.0/bookmarks"
marks.parent.mkdir()
marks.symlink_to(home / "not-yet/bookmarks")
r = run("desktop.sh")
check("nor do bookmarks that can't be written stop it", r.returncode == 0 and "can't be written" in r.stdout, r.stderr[-300:])
marks.unlink()
put(marks, "file:///srv Srv")                    # without an end of the line
run("desktop.sh")
check("a last bookmark without a line's end stays whole", marks.read_text().startswith("file:///srv Srv\nfile://"), marks.read_text())
put(marks, "file:///srv Srv\n")
shutil.rmtree(home / ".local")
before = files()
r = run("install.sh", "--yes")
check("it installs there", r.returncode == 0 and (home / ".config/hypr/hyprland.conf").resolve().is_relative_to(repo), r.stderr[-600:])
r = run("plugins.sh", HYPRLAND_INSTANCE_SIGNATURE="none")
check("title bars aren't written into your own file", r.returncode == 0 and (home / "dotfiles/plugins.conf").read_text() == "", r.stderr[-300:])
kept.unlink()                                        # that session is over
(tmp / "gs/button-layout").write_text("'appmenu:close'")
r = run("uninstall.sh", "--yes")
after = files()
check("and out of there", r.returncode == 0 and {k: after.get(k) for k in before} == before, r.stderr[-600:],
      [k for k in before if after.get(k) != before[k]])
check("a button layout of yours stays, even if Hyprland's is the same", setting("button-layout") == "appmenu:close", setting("button-layout"))
check("nothing of ours left in it", not [k for k in after if "pre-digitalis" in k or after[k].startswith("-> ") and str(repo) in after[k]],
      [k for k in after if k not in before])

# ── a folder behind a link, moved between two installs ──
# The Claude readout is on, and Steam starts a game through prime-run.
(tmp / "my place").symlink_to(repo)
r = run("link.sh", "--check", at=tmp / "my place")
check("a path the bar's commands would break on is refused", r.returncode == 1 and "my place" in r.stderr, r.stderr)
check("and one with other letters isn't", run("link.sh", "--check", at=repo).returncode == 0)
shutil.rmtree(home)
(tmp / "disk").mkdir()
home.symlink_to(tmp / "disk")                        # and the home itself is on another disk
put(home / ".config/hypr/hyprland.conf", "# mine\n")
put(home / "dot/config/gamemode/gamemode.ini", "# mine\n")       # named as in the repo, and not ours
(home / ".config/gamemode.ini").symlink_to("../dot/config/gamemode/gamemode.ini")
put(home / "dot/claude.json", json.dumps({"env": {"KEY": "x"}, "statusLine": {"type": "command", "command": "echo mine"}}, indent=2) + "\n", 0o600)
(home / ".claude").mkdir()
(home / ".claude/settings.json").symlink_to("../dot/claude.json")
runner = home / ".local/bin/prime-run"
put(home / ".local/share/Steam/userdata/1/config/localconfig.vdf", f'"LaunchOptions"\t\t"{runner} %command%"\n')
before = files()
via, moved = tmp / "via", tmp / "src" / "digitalis"
via.symlink_to(repo)
r = run("install.sh", "--yes", at=via)
check("it installs through a link", r.returncode == 0, r.stderr[-600:])
r = subprocess.run([home / ".local/bin/digitalis", "claude-usage", "on"], env=env, capture_output=True, text=True, cwd=here, timeout=20)
check("the readout is on, in the file your link leads to", r.returncode == 0 and "claude-statusline" in (home / "dot/claude.json").read_text()
      and (home / ".claude/settings.json").is_symlink() and (home / "dot/claude.json").stat().st_mode & 0o777 == 0o600, r.stderr[-300:])
via.unlink()
moved.parent.mkdir()
repo.rename(moved)
via = tmp / "via2"
via.symlink_to(moved)
r = run("link.sh", "--dry-run", at=via)
check("moved: its dry run says the status line will follow", r.returncode == 0 and "Claude Code status line" in r.stdout, r.stdout, r.stderr[-300:])
r = run("install.sh", "--yes", at=via)
aside = [p.name for p in home.rglob("*.pre-digitalis.*")]
check("moved and installed again: our old links aren't taken for yours", r.returncode == 0 and len(aside) == 2, aside, r.stderr[-600:])
check("and lead to the new place", all((home / p).resolve().is_relative_to(moved) for p in (".zshrc", ".local/bin/digitalis")))
check("the status line too", Path(json.loads((home / "dot/claude.json").read_text())["statusLine"]["command"]).resolve() == moved / "bin/claude-statusline",
      (home / "dot/claude.json").read_text())
was = files()
r = run("uninstall.sh", "--dry-run", at=via)
check("a dry run says it all and does nothing", r.returncode == 0 and files() == was and "Claude Code status line" in r.stdout
      and "prime-run, as a copy" in r.stdout, r.stdout[-900:], r.stderr[-300:])
r = run("uninstall.sh", "--yes", at=via)
after = files()
check("started through a link too, it uninstalls", r.returncode == 0 and "prime-run, as a copy" in r.stdout, r.stdout[-600:], r.stderr[-600:])
check("your files are back again", {k: after.get(k) for k in before} == before, [k for k in before if after.get(k) != before[k]])
check("no link of ours is left", not [k for k in after if after[k].startswith("-> ") and k not in before], [k for k in after if k not in before])
check("Steam's games still find prime-run", runner.is_file() and not runner.is_symlink() and os.access(runner, os.X_OK))
r = run("link.sh", at=via)
check("installed again, that copy isn't taken for yours", r.returncode == 0 and runner.is_symlink() and not list(runner.parent.glob("*.pre-digitalis*")), r.stderr[-300:])

# ── the package list ──
listed: dict[str, list[str]] = {}
for line in (REPO / "install/packages.txt").read_text().splitlines():
    if line.startswith("["):
        group = listed.setdefault(line.strip("[]"), [])
    elif line.strip() and not line.startswith("#"):
        group.append(line)
names = [p for g in listed.values() for p in g]
check("three groups, no package twice", list(listed) == ["core", "optional", "intel"] and len(names) == len(set(names)))
sys.exit(1 if fails else 0)
