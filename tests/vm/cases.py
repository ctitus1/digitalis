#!/usr/bin/env python3
"""Digitalis on new Ubuntu computers, from the installer to the uninstaller: `tools/check --vm [CASE...]`.

Each case gets a machine of its own and does what a person would: the commands of the README in a terminal, the login by the
keyboard. Its pictures go to ~/.cache/digitalis/vm/pictures. Look at them: a check can't say whether a desktop looks right.
"""
from __future__ import annotations

import json
import shlex
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _machine import HOME, IN_HYPRLAND, REPO, Machine, make_ubuntu, missing, until  # noqa: E402

INSTALL = "~/digitalis/install/install.sh"
# In GNOME's terminal, Ubuntu's own defaults for GNOME count. Over ssh they don't.
IN_GNOME = "export XDG_CURRENT_DESKTOP=ubuntu:GNOME; "
BUTTONS = f"{IN_GNOME}gsettings get org.gnome.desktop.wm.preferences button-layout"
CONSISTENT = "{ dconf dump /org/gnome/desktop/; systemctl --global list-unit-files --state=enabled --no-legend; ls -A ~ ~/.config ~/.local/share ~/.local/bin; } 2>/dev/null"


class Case:
    """The checks of one case, and what it says."""

    def __init__(self, name: str):
        self.name, self.failed, self.start = name, [], time.monotonic()

    def __call__(self, what: str, ok: object, why: object = "") -> bool:
        print(f"  {'ok    ' if ok else 'FAILED'} {self.name}: {what}" + (f"\n{indent(why)}" if not ok and why else ""), flush=True)
        if not ok:
            self.failed.append(what)
        return bool(ok)


def indent(why: object) -> str:
    return "\n".join(f"           {x[:240]}" for x in str(why).strip().splitlines()[-15:])


def newest() -> list[str]:
    """Return the tag of the newest release, or nothing."""
    return subprocess.run(["git", "-C", str(REPO), "tag", "--list", "v*", "--sort=-v:refname"], capture_output=True, text=True).stdout.split()[:1]


def clone(m: Machine) -> None:
    """Put this checkout's last commit on the machine, as `git clone` would."""
    bundle = HOME / "digitalis.bundle"
    subprocess.run(["git", "-C", str(REPO), "bundle", "create", "-q", str(bundle), "HEAD", *newest()], check=True)
    m.send(bundle)
    if not m.out("which git"):
        m.root("apt-get -o DPkg::Lock::Timeout=300 install -y -q git", 400)
    m.ssh("rm -rf ~/digitalis && git clone -q ~/digitalis.bundle ~/digitalis && cd ~/digitalis && git switch -q -c main 2>/dev/null || true", 120)


def desktop(m: Machine, check: Case, name: str) -> None:
    """The session that was just logged in to is whole, and leaves nothing behind when it ends."""
    until(lambda: "Nothing is wrong" in m.desk("digitalis doctor"), 20)
    said = m.desk("digitalis doctor")
    check("doctor finds nothing wrong", "Nothing is wrong" in said, said)
    check("Hyprland accepts its settings", not (said := m.desk("hyprctl configerrors")), said)
    time.sleep(6)                                       # the start-up card
    check(f"a picture: {m.shot(name)}", True)
    m.key("meta_l")
    check("Super opens the launcher", until(lambda: "digitalis-menu" in m.desk("hyprctl layers"), 5), m.desk("hyprctl layers"))
    m.type("terminal")
    time.sleep(0.6)
    m.key("ret")
    check("and a terminal from it", until(lambda: "ghostty" in m.desk("hyprctl clients"), 20), m.desk("hyprctl clients"))
    time.sleep(2)
    check(f"a picture: {m.shot(name + '-terminal')}", True)


def logout(m: Machine, check: Case) -> None:
    m.desk("DISPLAY=:0 python3 -c 'import ctypes; ctypes.CDLL(\"libX11.so.6\").XOpenDisplay(None)'")     # an X11 app has run
    check("Xwayland runs", until(lambda: m.out("pgrep -x Xwayland"), 10))
    m.desk("digitalis session end logout")
    check("logging out brings the login screen", m.greeter(20), m.shot("logout"))
    check("without a crash", not m.crashes(), m.crashes())
    left = m.out("pgrep -u demo -a 'waybar|hypridle|mako|xdg-desktop|Hyprland'")
    check("and leaves nothing running", not left, left)


def case_new(check: Case) -> None:
    """A new computer, the README's commands, the first login, a second run, and off again."""
    with Machine("new") as m:
        clone(m)                                        # before a login: GNOME writes files of its own
        files = "cd ~ && find . -xdev -not -path './digitalis*' | sort"
        there = m.out(files)
        code, said, asked = m.tty(f"{INSTALL} --dry-run")
        check("the dry run lists and asks nothing", not code and not asked, said)
        check("and changes nothing", there == (now := m.out(files)), set(now.split()) ^ set(there.split()))
        check("GNOME comes up before", m.login("ubuntu"))
        before, buttons = m.out(CONSISTENT), m.out(BUTTONS)
        code, said, asked = m.tty(IN_GNOME + INSTALL)
        check("the installer finishes", not code and "Digitalis is installed" in said, said)
        check("with one password", asked == 1, asked)
        check("there are file watches enough", int(m.out("cat /proc/sys/fs/inotify/max_user_instances")) >= 512)
        check("in few lines", len(said.splitlines()) < 90, f"{len(said.splitlines())} lines")
        check("GNOME's windows keep their buttons", "minimize" in buttons and m.out(BUTTONS) == buttons, m.out(BUTTONS))
        code, said, _ = m.tty(IN_GNOME + INSTALL)
        check("a second run changes nothing", not code and "Moved your" not in said and "Linked" not in said, said)
        m.desk("gnome-session-quit --logout --no-prompt")
        check("Hyprland comes up", m.login())
        desktop(m, check, "first")
        logout(m, check)
        check("GNOME comes up after it", m.login("ubuntu"))
        check("and its windows still have their buttons", m.out(BUTTONS) == buttons, m.out(BUTTONS))
        time.sleep(5)
        check(f"a picture: {m.shot('gnome')}", True)
        code, said, _ = m.tty("~/digitalis/install/uninstall.sh --yes")
        check("the uninstaller finishes", not code, said)
        check("and leaves no system file", not (said := m.out("ls /etc/sysctl.d /etc/pam.d | grep digitalis")), said)
        check("and the buttons on GNOME's windows", m.out(BUTTONS) == buttons, m.out(BUTTONS))
        after = m.out(CONSISTENT)
        lost = sorted(set(before.splitlines()) - set(after.splitlines()))
        check("and GNOME's settings and the services are as before", not lost, "\n".join(lost))


def installed(m: Machine, check: Case, *options: str) -> None:
    """Install, which the case takes for granted."""
    clone(m)
    code, said, _ = m.tty(f"{INSTALL} {' '.join(options)}")
    check("the installer finishes", not code and "Digitalis is installed" in said, said)


def case_dotfiles(check: Case) -> None:
    """Somebody with a Hyprland setup of their own: it's moved aside, and the uninstaller puts it back."""
    own = {".config/hypr/hyprland.conf": "monitor=,preferred,auto,1", ".config/waybar/config.jsonc": "{}", ".config/mako/config": "font=mine",
           "dotfiles/ghostty": "font-size = 9"}
    with Machine("dotfiles") as m:
        for path, text in own.items():
            m.ssh(f"mkdir -p $(dirname ~/{path}); echo '{text}' > ~/{path}")
        m.ssh("mkdir -p ~/.config/ghostty; ln -s ~/dotfiles/ghostty ~/.config/ghostty/config")
        installed(m, check, "--no-extras")
        check("Hyprland comes up", m.login())
        until(lambda: "Nothing is wrong" in m.desk("digitalis doctor"), 20)
        check("with Digitalis's settings", "Nothing is wrong" in (said := m.desk("digitalis doctor")), said)
        logout(m, check)
        code, said, _ = m.tty("~/digitalis/install/uninstall.sh --yes")
        check("the uninstaller finishes", not code, said)
        for path, text in own.items():
            check(f"~/{path} is back", m.out(f"cat ~/{path}") == text, m.out(f"ls -la $(dirname ~/{path})"))
        check("the link is one again", m.out("readlink ~/.config/ghostty/config") == "/home/demo/dotfiles/ghostty")


def case_boot(check: Case) -> None:
    """The boot menu, the splash and the login screen: put on, seen at a restart, and taken off."""
    with Machine("boot") as m:
        installed(m, check, "--with-boot", "--yes")
        m.reboot()
        check("the computer starts with them", m.greeter())
        check("GRUB knows its theme", "themes/digitalis" in m.root("cat /boot/grub/grub.cfg").stdout)
        check("the splash is in the initramfs", "themes/digitalis" in m.root("lsinitramfs /boot/initrd.img-$(uname -r)", 90).stdout)
        check(f"a picture: {m.shot('greeter')}", True)
        check("logging in works", m.login())
        m.root("systemctl reboot --no-block")
        for n in range(10):                             # GRUB's menu and the splash, some of these show them
            time.sleep(1)
            m.shot(f"start-{n:02}")
        check(f"pictures of a start: {HOME / 'pictures/boot-start-*.png'}", m.answers(120))
        code, said, _ = m.tty("~/digitalis/install/boot.sh --undo")
        check("--undo finishes", not code, said)
        left = m.root("grep -l digitalis /boot/grub/grub.cfg; ls -d /usr/share/plymouth/themes/digitalis /usr/share/gnome-shell/extensions/digitalis* /etc/default/grub.d/*digitalis* 2>/dev/null").stdout
        check("and leaves nothing of them", not left, left)
        m.reboot()
        check("the computer starts without them", m.greeter())


def case_trouble(check: Case) -> None:
    """A computer that isn't ideal: apt busy, an interrupted update, a package on hold, universe off, no password, no network."""
    with Machine("trouble") as m:
        clone(m)
        nft = "nft delete table inet cut 2>/dev/null; nft add table inet cut; nft 'add chain inet cut out { type filter hook output priority 0; }'; nft add rule inet cut out"
        m.root(f"{nft} tcp dport '{{ 80, 443 }}' drop; {nft.split(';')[-1]} udp dport 53 drop; {nft.split(';')[-1]} tcp dport 53 drop")
        start = time.monotonic()
        code, said, _ = m.tty(INSTALL)
        check("without a network it stops within three minutes, and says why", code and "online" in said and time.monotonic() - start < 180, said)
        m.root("nft delete table inet cut")
        m.root("grep -rl universe /etc/apt/sources.list.d | xargs sed -i 's/ universe//; s/ multiverse//'; apt-mark hold nautilus; echo 'demo ALL=(ALL) NOPASSWD: ALL' > /etc/sudoers.d/demo")
        # another program that installs something, for 25 s, and an update that was cut off
        lock = "import fcntl, time; f = open('/var/lib/dpkg/lock-frontend', 'w'); fcntl.lockf(f, fcntl.LOCK_EX); time.sleep(25)"
        m.root(f"systemd-run --quiet python3 -c \"{lock}\"")
        time.sleep(1)
        answer = m.ssh(f"{INSTALL} --yes </dev/null 2>&1", 900)
        said = answer.stdout
        check("without a terminal, with a sudo that needs no password, it installs", not answer.returncode and "Digitalis is installed" in said, said)
        check("it waited for the other program, and said so", "Another program" in said, said)
        check("it left the package on hold alone", "nautilus" in m.out("apt-mark showhold"))
        check("an account of its own, without sudo, can log in and has all it needs", second(m), m.out("cat /tmp/second.log", 20))
        check("Hyprland comes up", m.login())
        check("doctor finds nothing wrong", until(lambda: "Nothing is wrong" in m.desk("digitalis doctor"), 20), m.desk("digitalis doctor"))


def second(m: Machine) -> bool:
    """Install for another account, one that may not use sudo."""
    m.root("useradd -m -s /bin/bash ann; cp ~demo/digitalis.bundle /tmp/d.bundle; chmod 644 /tmp/d.bundle", 60)
    m.root("runuser -l ann -c 'git clone -q /tmp/d.bundle digitalis; digitalis/install/install.sh --yes </dev/null >/tmp/second.log 2>&1; echo exit $? >>/tmp/second.log'", 300)
    return m.out("tail -n1 /tmp/second.log") == "exit 0"


def case_update(check: Case) -> None:
    """The last release, updated in its running desktop to this commit by its own `digitalis update`, as docs/start/install.md says."""
    with Machine("update") as m:
        clone(m)
        if not check("there's a release before this", tags := newest()):
            return
        tag = tags[0]
        # A release is one commit on top of the last one, so this commit's files become that.
        r = m.ssh(f"cd ~/digitalis && next=$(git -c user.name=x -c user.email=x@example.invalid commit-tree -p {tag}^0 -m next 'main^{{tree}}') && git switch -q -C main {tag} && "
                  "git clone -q --bare . ~/public.git && git remote set-url origin ~/public.git && git fetch -q && git branch -q -u origin/main && git push -q origin $next:refs/heads/main")
        check(f"it's checked out ({tag})", not r.returncode and m.out("git -C ~/digitalis describe --tags") == tag, r.stderr)
        code, said, _ = m.tty(IN_GNOME + INSTALL)
        check(f"{tag} installs", not code, said)
        check("Hyprland comes up", m.login())
        m.desk("digitalis theme radium; digitalis zones off; echo 'bind = SUPER, F12, exec, true' >> ~/.config/hypr/local.conf")
        code, said, asked = m.tty(IN_HYPRLAND + "digitalis update")
        check("digitalis update goes through, and restarts what runs", not code and "Restarted " in said and "Not all of the desktop" not in said, said)
        check("without a password", not asked, said)
        until(lambda: "Nothing is wrong" in m.desk("digitalis doctor"), 10)
        said = m.desk("digitalis doctor")
        check("all of the desktop runs, and runs the new version", "Nothing is wrong" in said and "Stopped on purpose" not in said and "off" in m.desk("digitalis zones"), said)
        check("nothing of the old version is left", not (left := m.out("pgrep -a wl-paste")), left)
        check(f"a picture: {m.shot('update-at-once')}", True)
        m.desk("digitalis session end logout")
        m.greeter(20)
        check("GNOME's windows have their buttons, whatever the old version did, once the session is over", "minimize" in m.out(BUTTONS), m.out(BUTTONS))
        check("Hyprland comes up again", m.login())
        desktop(m, check, "updated")
        check("in the mode it was in", "green" in m.desk("digitalis theme"), m.desk("digitalis theme"))
        check("with the user's own settings", "F12" in m.out("cat ~/.config/hypr/local.conf"))


def case_suite(check: Case) -> None:
    """`tools/check --full` on a new Ubuntu: what the tests take from the computer they were written on shows here."""
    with Machine("suite") as m:
        installed(m, check)
        check("Hyprland comes up", m.login())
        m.desk("digitalis idle lock never; digitalis idle sleep never")
        said = m.desk("cd ~/digitalis && tools/check --full 2>&1; echo exit $?", 2400)
        (HOME / "suite.log").write_text(said)
        check(f"every test passes: {HOME / 'suite.log'}", said.endswith("exit 0"), said)
        print(indent(said[said.find("Skipped"):] if "Skipped" in said else ""))


def case_own(check: Case) -> None:
    """Somebody's own shortcut, colour, clock, notifications and wallpaper settings, an edited file, and an update over all of it."""
    own = {".config/hypr/local.conf": "unbind = SUPER, T\nbindd = SUPER, T, my editor, exec, gnome-text-editor --new-window\n",
           ".config/mako/local": "anchor=bottom-right\ndefault-timeout=10000\n",
           ".config/digitalis/bar.local.json": '{"clock": {"time": "%H:%M:%S"}, "custom/home": {"label": "HOME", "exec": "echo 42", "interval": 60, "after": "custom/system"}}\n'}

    def there(when: str) -> None:
        until(lambda: "Nothing is wrong" in m.desk("digitalis doctor"), 30)
        check(f"{when}: the doctor finds nothing wrong", "Nothing is wrong" in (said := m.desk("digitalis doctor")), said)
        check(f"{when}: the mode is their own", '"mode": "lagoon"' in m.desk("digitalis status"), m.desk("digitalis status"))
        said = m.desk("notify-send mine; sleep 1; hyprctl -j layers")
        spots = [(x["x"], x["y"]) for screen in json.loads(said).values() for x in sum(screen["levels"].values(), []) if x["namespace"] == "notifications"]
        check(f"{when}: a notification comes at the bottom right", spots and spots[0][0] > 700 and spots[0][1] > 300, spots)
        check(f"a picture: {m.shot('own-' + when.replace(' ', '-'))}", True)
        m.key("meta_l-t")
        check(f"{when}: Super+T opens their editor", until(lambda: "org.gnome.TextEditor" in m.desk("hyprctl clients"), 20), m.desk("hyprctl clients"))
        m.desk("hyprctl dispatch killactive")

    with Machine("own") as m:
        installed(m, check, "--no-extras")
        check("Hyprland comes up", m.login())
        until(lambda: "Nothing is wrong" in m.desk("digitalis doctor"), 30)
        for path, text in own.items():
            m.ssh(f"mkdir -p $(dirname ~/{path}); printf %s {shlex.quote(text)} > ~/{path}")
        m.desk("digitalis theme save lagoon 182 --ground 250; digitalis theme reload; digitalis bar restart", 60)
        there("at once")

        # A new version that changes a line that the user has edited in place.
        edit = "cd ~/digitalis && sed -i 's/^bindd = $mod, Return, terminal, exec, .*/bindd = $mod, Return, terminal, exec, kitty/' config/hypr/binds.conf"
        m.out("git clone -q ~/digitalis ~/newer && cd ~/newer && git config user.name x && git config user.email x@example.invalid && "
              "sed -i 's/^bindd = $mod, Return, terminal, exec, .*/&   # here/' config/hypr/binds.conf && git commit -qam 'binds: a note'")
        m.out(f"git -C ~/digitalis remote set-url origin ~/newer && {edit}")
        code, said, _ = m.tty("~/.local/bin/digitalis update")
        check("an update that can't go through changes nothing and names their file", code and "local.conf" in said and "--set-aside" in said, said)
        check("and leaves the edit", "exec, kitty" in m.out("cat ~/digitalis/config/hypr/binds.conf"))
        code, said, asked = m.tty("~/.local/bin/digitalis update --set-aside")
        check("--set-aside goes through", not code, said)
        check("without a password", not asked, asked)
        check("on the new version, with the edit on a branch", "# here" in m.out("cat ~/digitalis/config/hypr/binds.conf")
              and "my-changes-" in m.out("git -C ~/digitalis branch"), m.out("git -C ~/digitalis status; git -C ~/digitalis branch"))
        there("after the update")
        logout(m, check)
        check("Hyprland comes up again", m.login())
        there("at the next login")


CASES = {name.removeprefix("case_"): f for name, f in list(globals().items()) if name.startswith("case_")}


def listing() -> str:
    return "\n".join(f"  {n:10} {f.__doc__.splitlines()[0]}" for n, f in CASES.items())


def main() -> int:
    names = sys.argv[1:] or list(CASES)
    if names == ["list"]:
        print(listing())
        return 0
    if unknown := [n for n in names if n not in CASES]:
        print(f"There's no case called {unknown[0]}. There are:\n{listing()}", file=sys.stderr)
        return 2
    if need := missing():
        print("The machines need something first:\n" + "\n".join(f"  {x}" for x in need), file=sys.stderr)
        return 2
    make_ubuntu(lambda x: print(x, flush=True))
    failed = []
    for n in names:
        check = Case(n)
        try:
            CASES[n](check)
        except (RuntimeError, OSError, subprocess.SubprocessError) as e:
            check("the case ran to its end", False, e)
        failed += [f"{n}: {x}" for x in check.failed]
        print(f"  {n} took {(time.monotonic() - check.start) / 60:.1f} min", flush=True)
    print(f"Failed: {'; '.join(failed)}" if failed else f"All passed: {', '.join(names)}. Now look at the pictures in {HOME / 'pictures'}")
    return bool(failed)


if __name__ == "__main__":
    sys.exit(main())
