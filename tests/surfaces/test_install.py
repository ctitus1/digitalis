"""The install scripts, in a scratch home and a scratch system.

install/boot.sh installs, finds itself up to date, keeps the working theme when a step fails, and
uninstalls. install/desktop.sh and uninstall.sh leave the user's bookmarks. With DIGITALIS_ROOT the
scripts only print the system's commands, and sudo here does nothing.
"""
from __future__ import annotations

import fcntl
import os
import shutil
import subprocess
import sys

import _rig
from _rig import check

tmp = _rig.sandbox()
repo, root, sysfs = tmp / "repo", tmp / "root", tmp / "sys"
(repo / "install").mkdir(parents=True)
(repo / "boot" / "grub").mkdir(parents=True)
for f in ("install/boot.sh", "boot/grub/05_digitalis"):
    shutil.copy2(_rig.REPO / f, repo / f)
(repo / "widgets/common").mkdir(parents=True)
for f in ("labels.py", "hw.py"):                               # the names of the modes
    shutil.copy2(_rig.REPO / "widgets/common" / f, repo / "widgets/common" / f)
# the art, made up (drawing it takes a while): generate.py writes boot/build
(repo / "boot" / "generate.py").write_text('''
import pathlib, sys
b = pathlib.Path(__file__).parent / "build"
for d, fs in (("plymouth", ("digitalis.plymouth", "a.png")), ("grub", ("theme.txt", "bg.png")), ("gdm/rain", ("extension.js", "s.css"))):
    (b / d).mkdir(parents=True, exist_ok=True)
    for f in fs:
        if not (b / d / f).exists(): (b / d / f).write_text(f + " 1")
for f in ("95-digitalis", "96-digitalis-rain"): (b / "gdm" / f).write_text("# DIGITALIS")
''')
shims = tmp / "bin"
shims.mkdir()
for name in ("sudo", "pkexec", "gsettings", "systemctl", "update-desktop-database", "fc-cache"):
    (shims / name).write_text(f"#!/bin/sh\nexit {int(name != 'sudo')}\n")     # sudo: does nothing, well
    (shims / name).chmod(0o755)
STOCK, OURS = "/usr/share/plymouth/themes/bgrt/bgrt.plymouth", "/usr/share/plymouth/themes/digitalis/digitalis.plymouth"
# the splash that is chosen: what the file says (the script only echoes what would choose another)
chosen = tmp / "alternative"
(shims / "update-alternatives").write_text(f'''#!/bin/sh
case "$1" in --query) echo "Status: manual"; echo "Value: $(cat {chosen})" ;; --list) printf '%s\n' {STOCK} {OURS} ;; *) exit 1 ;; esac
''')
# a full disk, or a cut: `mv`, `install` and `awk` fail where FAIL says, half done
for name, half in (("mv", ""), ("install", 'for f; do :; done; echo half > "$f"; '), ("awk", "echo half; ")):
    (shims / name).write_text(f'''#!/bin/sh
case " $FAIL " in *" {name} "*) for w in ${{FAIL#{name}}}; do case "$*" in *$w*) {half}exit 2 ;; esac; done ;; esac
exec /usr/bin/{name} "$@"
''')
for name in ("update-alternatives", "mv", "install", "awk"):
    (shims / name).chmod(0o755)
# numpy and Pillow are only for the real pictures
(shims / "python3").write_text(f'#!/bin/sh\ncase "$1 $2" in "-c import numpy"*) exit 0 ;; esac\nexec {sys.executable} "$@"\n')
(shims / "python3").chmod(0o755)


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


write(root / "etc/default/grub", "GRUB_TIMEOUT=0\n")
write(root / "etc/plymouth/plymouthd.conf", "[Daemon]\nTheme=bgrt\nUseSimpledrm=1\n")
(root / "usr/share/plymouth/themes").mkdir(parents=True)
panel = sysfs / "class/drm/card1-eDP-1"
write(panel / "status", "connected\n")
write(panel / "modes", "2560x1600\n1920x1200\n")
write(sysfs / "class/drm/card0/device/vendor", "0x10de\n")
(sysfs / "drivers/i915").mkdir(parents=True)
(panel / "device/device").mkdir(parents=True)
(panel / "device/device/driver").symlink_to(sysfs / "drivers/i915")
env = {**os.environ, "PATH": f"{shims}:/usr/bin:/bin", "DIGITALIS_ROOT": str(root), "DIGITALIS_SYSFS": str(sysfs), "XDG_CURRENT_DESKTOP": "ubuntu:GNOME"}


def boot(*args, fail=""):
    return subprocess.run([str(repo / "install/boot.sh"), *args], env={**env, "FAIL": fail}, capture_output=True, text=True,
                          stdin=subprocess.DEVNULL, timeout=30)


def tree():
    return {str(p.relative_to(root)): p.read_bytes() for p in sorted(root.rglob("*"))
            if p.is_file() and not str(p.relative_to(root)).startswith("var/")}


chosen.write_text(STOCK + "\n")
before = tree()
r = boot("--dry-run")
check("a dry run changes nothing", r.returncode == 0 and tree() == before)
for given, name in ((), "SODIUM"), (("--mode", "blue"), "NEON"), (("--mode", "Argon"), "ARGON"), (("--mode", "mine"), "MINE"):
    said = boot("--dry-run", *given).stdout
    check(f"it says {name}", f" in {name}, at 2560x1600" in said)
r = boot()
installed = tree()
theme = "boot/grub/themes/digitalis/theme.txt"
check("it installs", r.returncode == 0 and installed.get(theme) == b"theme.txt 1" and
      b"GRUB_GFXMODE=2560x1600" in installed["etc/default/grub.d/99-digitalis.cfg"])
check("the panel's own driver is waited for, your setting kept aside",
      b"UseSimpledrm=0" in installed["etc/plymouth/plymouthd.conf"] and b"#digitalis-was: UseSimpledrm=1" in installed["etc/plymouth/plymouthd.conf"])
check("the splash there was is noted", f"plymouth_prev={STOCK}\n" in (root / "var/lib/digitalis/boot.state").read_text()
      and f"--set default.plymouth {OURS}" in r.stdout)
chosen.write_text(OURS + "\n")
r = boot()
check("again, it has nothing to do", r.returncode == 0 and tree() == installed and "up to date" in r.stdout and
      "update-grub" not in r.stdout and "initramfs already has it" in r.stdout)

# a run that was cut off by the power: every file is in place, and GRUB and the initramfs don't know yet
marks = [root / "var/lib/digitalis" / f"unfinished-{x}" for x in ("grub", "plymouth")]
check("a finished run leaves no mark", not any(m.exists() for m in marks))
for args in ((), ("--undo",), ()):
    if args:
        chosen.write_text(STOCK + "\n")
        boot("--undo")
    for m in marks:
        write(m, "")
    r = boot(*args)
    check(f"after a cut, {args or 'installing'} rebuilds both", r.returncode == 0 and "update-grub" in r.stdout and "update-initramfs" in r.stdout
          and not any(m.exists() for m in marks))
    boot()
    chosen.write_text(OURS + "\n")
check("(it's installed again)", tree() == installed)

# a step that fails (a full disk; here a file that can't be read)
build = repo / "boot/build"
for tree_, dst in (("grub", "boot/grub/themes/digitalis"), ("plymouth", "usr/share/plymouth/themes/digitalis")):
    first = sorted((build / tree_).iterdir())
    first[-1].write_text("new")
    first[0].write_text("new")
    first[0].chmod(0)
    r = boot("grub" if tree_ == "grub" else "plymouth")
    check(f"a failed copy leaves the {tree_} theme that works, and says so",
          r.returncode != 0 and tree() == installed and "stopped here" in r.stderr and "Done." not in r.stdout.splitlines())
    check(f"and nothing half done beside it ({tree_})", [p.name for p in (root / dst).parent.iterdir()] == ["digitalis"])
    first[0].chmod(0o644)
r = boot()
check("the next run finishes it", r.returncode == 0 and tree()[theme] == b"new")

# cut short between the two moves: what works is in .old alone, and must not be cleared away with it
grub = root / "boot/grub/themes/digitalis"
installed = tree()
for f in ("theme.txt", "bg.png"):
    (build / "grub" / f).write_text("newer")
grub.rename(grub.with_name("digitalis.old"))
r = boot("grub", fail="install digitalis.new")
check("after a cut and then a full disk the theme that works is there", r.returncode != 0 and tree() == installed)
r = boot("grub", fail="mv digitalis.new digitalis.old?*")
check("neither the new one nor the old one can be moved in: it says where the old one is",
      r.returncode != 0 and "themes/digitalis.old, and the next run" in r.stderr and (grub.with_name("digitalis.old") / "theme.txt").read_text() == "new")
r = boot("grub")
check("and the next run ends well", r.returncode == 0 and (grub / "theme.txt").read_text() == "newer" and
      [p.name for p in grub.parent.iterdir()] == ["digitalis"])

# the two settings files that are worked out from what is there: whole, or as they were
conf, legacy = root / "etc/plymouth/plymouthd.conf", root / "etc/default/grub"
for what, fail in (("working them out", "awk"), ("writing them", "install")):
    write(conf, "[Daemon]\nTheme=mine\n")
    r = boot("plymouth", fail=f"{fail} {'digitalis' if fail == 'awk' else 'plymouthd.conf'}")
    check(f"{what} fails: plymouthd.conf is as it was", r.returncode != 0 and conf.read_text() == "[Daemon]\nTheme=mine\n" and "stopped here" in r.stderr)
    write(legacy, "GRUB_TIMEOUT=4\nGRUB_DEFAULT=0\n")
    write(legacy.with_name("grub.pre-digitalis"), "GRUB_TIMEOUT=0\n")
    r = boot("grub", fail=f"{fail} {'GRUB_' if fail == 'awk' else 'default/grub'}")
    check(f"{what} fails: /etc/default/grub is as it was", r.returncode != 0 and legacy.read_text() == "GRUB_TIMEOUT=4\nGRUB_DEFAULT=0\n" and "stopped here" in r.stderr)
check("(both go through after that)", boot().returncode == 0 and b"UseSimpledrm=0" in conf.read_bytes() and
      legacy.read_text() == "GRUB_TIMEOUT=0\nGRUB_DEFAULT=0\n")
# the copy an older version kept is empty (a disk that was full then): the file isn't emptied after
# it
write(legacy, "GRUB_TIMEOUT=7\nGRUB_DEFAULT=0\n")
write(legacy.with_name("grub.pre-digitalis"), "")
check("an empty old copy of /etc/default/grub empties nothing", boot("grub").returncode == 0
      and legacy.read_text() == "GRUB_TIMEOUT=7\nGRUB_DEFAULT=0\n")
write(legacy, "GRUB_TIMEOUT=0\n")
write(conf, "[Daemon]\nTheme=bgrt\nUseSimpledrm=1\n")
check("(back to where it was)", boot().returncode == 0)
shutil.copytree(grub, grub.with_name("digitalis.old"))

other = os.open(root, os.O_RDONLY)                    # as the script itself holds it
fcntl.flock(other, fcntl.LOCK_EX)
here = tree()
r = boot("--undo")
check("one at a time", r.returncode != 0 and "Another one is running" in r.stderr and tree() == here)
os.close(other)

# somebody's own folders beside our files
theirs = [root / "etc/grub.d/05_digitalis.old/mine", root / "etc/grub.d/05_digitalis.new/mine", root / "etc/dracut.conf.d/90-digitalis-kms.conf.old/mine"]
for f in theirs:
    write(f, "mine")
r = boot("--undo")
check("the splash there was is chosen again", f"--remove default.plymouth {OURS}" in r.stdout and f"--set default.plymouth {STOCK}" in r.stdout)
check("--undo leaves what isn't ours beside it", all(f.exists() for f in theirs))
for f in theirs:
    shutil.rmtree(f.parent)
chosen.write_text(STOCK + "\n")
check("--undo leaves the system as it was", r.returncode == 0 and tree() == before)
check("and again has nothing to do", "Nothing of Digitalis here" in boot("--undo").stdout and tree() == before)

# ── the Files bookmarks ──
for f in ("install/desktop.sh", "install/uninstall.sh", "templates/manifest.toml", "widgets/common/hw.py"):
    (repo / f).parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(_rig.REPO / f, repo / f)


(repo / "install/keyboard.sh").write_text("#!/bin/sh\n")          # the rule may be on this machine
(repo / "install/keyboard.sh").chmod(0o755)


def bookmarks(home, old, runs=2, forget=False, uninstalls=1):
    """The bookmarks after `runs` installs over `old` and an uninstall, and those in between."""
    e = {**env, "HOME": str(home)}
    for var in ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_STATE_HOME", "XDG_CACHE_HOME"):
        e.pop(var, None)
    f = home / ".config/gtk-3.0/bookmarks"
    write(f, "".join(ln.replace("~", str(home)) + "\n" for ln in old))
    for _ in range(runs):
        subprocess.run([str(repo / "install/desktop.sh")], env=e, capture_output=True, check=True, timeout=30)
    mid = f.read_text().replace(str(home), "~").splitlines()
    if forget:                                       # an install from before there was a record
        (home / ".local/state/digitalis/install.state").unlink(missing_ok=True)
    (home / ".local/share/fonts/digitalis").mkdir(parents=True, exist_ok=True)       # its cache can't be rebuilt here: no reason to stop
    for _ in range(uninstalls):
        r = subprocess.run([str(repo / "install/uninstall.sh"), "--yes"], env=e, capture_output=True, text=True, timeout=30)
        check(f"uninstall goes through to its end {r.stderr}", r.returncode == 0 and "Digitalis is uninstalled. Log out" in r.stdout)
        (home / "said").write_text(r.stdout)
    return mid, f.read_text().replace(str(home), "~").splitlines()


SHOTS, CASTS = "file://~/Pictures/Screenshots Screenshots", "file://~/Videos/Screencasts Screencasts"
mine = "file://~/Work Work"
check("bookmarks added are taken out again", bookmarks(tmp / "h1", [mine]) == ([mine, SHOTS, CASTS], [mine]))
check("ones that were there stay", bookmarks(tmp / "h2", [SHOTS, CASTS]) == ([SHOTS, CASTS], [SHOTS, CASTS]))
check("one of each", bookmarks(tmp / "h3", [CASTS]) == ([CASTS, SHOTS], [CASTS]))
check("without a record, the two it writes go", bookmarks(tmp / "h4", [mine], forget=True)[1] == [mine])
check("a second uninstall leaves yours alone too", bookmarks(tmp / "h5", [SHOTS, CASTS], uninstalls=2)[1] == [SHOTS, CASTS])
# A launcher of the user's that has the same name is no sign of an install.
home = tmp / "h7"
write(home / ".local/share/applications/digitalis-notes.desktop", "[Desktop Entry]\nName=Notes on foxgloves\n")
check("never installed, the two it writes are yours", bookmarks(home, [SHOTS, CASTS], runs=0)[1] == [SHOTS, CASTS])
# A file of that name that can't be written, and a list that is a link.
home = tmp / "h8"
write(home / ".config/gtk-3.0/bookmarks.tmp", "file:///other Other\n")
(home / ".config/gtk-3.0/bookmarks.tmp").chmod(0o444)
write(home / "dotfiles/bookmarks", "")
(home / ".config/gtk-3.0/bookmarks").symlink_to(home / "dotfiles/bookmarks")
check("the list is never swapped for another file", bookmarks(home, [mine])[1] == [mine]
      and (home / ".config/gtk-3.0/bookmarks.tmp").read_text() == "file:///other Other\n")
check("a list that is a link stays one", (home / ".config/gtk-3.0/bookmarks").is_symlink()
      and [p.name for p in (home / "dotfiles").iterdir()] == ["bookmarks"])

# What the record says about packages: their services stay off, and the login shell stays.
home = tmp / "h9"
unit = home / ".local/state/digitalis/install.state"
(shims / "dpkg-query").write_text("#!/bin/sh\ncase \"$*\" in *hypridle*) echo 'hypridle: /usr/lib/systemd/user/hypridle.service' ;; *) echo 'other: /x' ;; esac\n")
(shims / "getent").write_text("#!/bin/sh\necho 'me:x:1000:1000::/home/me:/usr/bin/zsh'\n")
for name in ("dpkg-query", "getent"):
    (shims / name).chmod(0o755)
write(unit, "package hypridle\npackage zsh\npackage waybar\nunit-disabled hypridle.service\nunit-disabled mine.service\n")
bookmarks(home, [mine])
said = (home / "said").read_text()
apt = said[said.index("sudo apt remove hypridle"):].split("\n\n")[0] if "sudo apt remove hypridle" in said else ""
check("a service of a package it added stays off, one of yours goes on again", "mine.service" in said and "hypridle.service" not in said)
check("the login shell isn't in the apt line, and the others are", "waybar" in apt and " zsh " not in f" {apt.splitlines()[0]} " and "chsh" in said)
check("the packages stay on record for the next uninstall", unit.read_text().splitlines() == ["package hypridle", "package zsh", "package waybar"])
env["XDG_CURRENT_DESKTOP"] = "Hyprland"
r = subprocess.run([str(repo / "install/uninstall.sh"), "--yes"], env={**env, "HOME": str(home)}, capture_output=True, text=True, timeout=30)
check("inside Hyprland it says how to log out without a menu", "hyprctl dispatch exit" in r.stdout)
env["XDG_CURRENT_DESKTOP"] = "ubuntu:GNOME"
for name in ("dpkg-query", "getent"):
    (shims / name).unlink()

# an install from before the record, updated: whose they are nobody can say, so they stay
home = tmp / "h6"
write(home / ".local/share/applications/digitalis-power.desktop", "[Desktop Entry]\n# DIGITALIS generated by install/desktop.sh\n")
check("updating an old install claims nothing it finds", bookmarks(home, [SHOTS, mine, CASTS]) == ([SHOTS, mine, CASTS],) * 2)
sys.exit(_rig.done())
