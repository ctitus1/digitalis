"""A whole Digitalis session in a sealed box, for the tests in this folder.

README.md here describes how it is made and what it can't show. A test calls `enter(__file__)`
first. That starts the same file again inside the box and exits with its result, so what follows
runs there. `Session()` logs in. The file can lie anywhere, and `tools/dev box FILE` needs neither.
"""
from __future__ import annotations

import contextlib
import json
import os
import re
import shutil
import signal
import socket
import struct
import subprocess
import sys
import tempfile
import time
import traceback
import tomllib
from itertools import islice
from pathlib import Path

import _room

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
INSIDE = "DIGITALIS_TEST_BOX"
PASSWORD = "right"                                   # what the box's PAM takes
PANEL, TV = "eDP-1", "HDMI-A-9"                      # its screens (the TV's port is one no machine has)
SAY = Path("/run/box")                               # what the stand-ins write down
OUT = Path("/run/out")                               # enter(out=…)
DG = str(Path.home() / ".local/bin/digitalis")
# s for what Hyprland has to do. It waits for the GPU, which it shares with the other tests: one request took up to 3 s
# there, and a menu 7 s to go. Give a shorter time only if the time is what the test is about.
SLOW = 10.0
fails: list[str] = []


# ───────────────────────────────────────────────────────────── outside: the box
def skip(why: str) -> None:
    """End a test that this computer can't run. For tools/dev, which was asked to show something, that is a failure."""
    print(f"  skipped: {why}", flush=True)
    sys.exit(1 if os.environ.get("BOX_WANTED") else 0)


def render_node() -> str:
    """The GPU to draw on: a render node of Mesa's, an integrated one first.

    Never NVIDIA's: a card that sleeps stays asleep, and its driver isn't in the box.
    """
    good = {"i915": 0, "xe": 0, "amdgpu": 1, "radeon": 1, "virtio-pci": 2}         # the last is a virtual machine's
    found = []
    for d in Path("/sys/class/drm").glob("renderD*"):
        driver = (d / "device/driver").resolve().name
        if driver in good and os.access(f"/dev/dri/{d.name}", os.R_OK | os.W_OK):
            boot = d / "device/boot_vga"
            found.append((not (boot.exists() and boot.read_text().strip() == "1"), good[driver], f"/dev/dri/{d.name}"))
    return min(found)[2] if found else skip("no Mesa render node")


def script(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    path.chmod(0o755)


STUBS = {
    # systemd: written down, and nothing else; `suspend` goes on to the box's logind, as the real
    # one does
    "systemctl": """#!/bin/sh
echo "$*" >> /run/box/systemctl
case "$*" in
    suspend) exec busctl call org.freedesktop.login1 /org/freedesktop/login1 org.freedesktop.login1.Manager Suspend b false ;;
    *is-active*) echo inactive; exit 3 ;;
esac
""",
    "notify-send": """#!/bin/sh
printf '%s\\n' "$*" >> /run/box/notify
exec /usr/bin/notify-send "$@"
""",
    # the watch's look round, which a power event brings forward: a line in the FIFO is one
    # (Session.look)
    "udevadm": """#!/bin/sh
[ -p /tmp/udev ] || mkfifo /tmp/udev
exec tail -f /tmp/udev
""",
    # these read the discrete GPU, which wakes it (Hyprland runs lspci as it starts)
    "lspci": "#!/bin/sh\nexit 0\n",
    "nvidia-smi": "#!/bin/sh\nexit 9\n",
}
USER_DIRS = ("Desktop", "Documents", "Downloads", "Music", "Pictures", "Public", "Templates", "Videos")
# Appended to the box's copy of modal.py, because Hyprland doesn't say which layer has the keyboard. It lists a layer
# and sets the submap at once, but hands over the keys with the layer's first frame. On a slow GPU that is up to 1 s later.
MODAL = "widgets/common/modal.py"
KEYS = f'''

_plain, _seen = keyboard, set()
def keyboard(win, *a, **k):
    if win not in _seen:
        _seen.add(win)
        note = Path(f"{SAY}/has-keys-{{os.getpid()}}-{{len(_seen)}}")
        win.connect("notify::is-active", lambda w, _p: note.write_text(str(int(w.is_active()))))
    return _plain(win, *a, **k)
'''
APP_FILES = 200                                      # more, and it's no configuration
OWN_PAGE = REPO / "docs/reference/files.md"          # its table "Your own files" says what a person has
X11_OFF = "xwayland {\n  enabled = false\n}\n"          # it adds a second to each start
# A program repeats a key that is held for 0.6 s. press() holds one for as long as Hyprland takes to answer it, so on a slow
# computer "move" came out as "movee", which finds nothing.
NO_REPEAT = "input:repeat_delay = 60000\n"
BOX_SCREENS = f"monitor = {PANEL}, 2560x1600@60, 0x0, 1.25\nmonitor = , 1920x1080@60, auto-right, 1\n{NO_REPEAT}{X11_OFF}"
MARK = "the person's own shortcuts are after this one"
PAM = "auth required pam_exec.so quiet expose_authtok {}/pam-check\naccount required pam_permit.so\n"


def make_home(home: Path, say: Path) -> None:
    """Make a home as install/link.sh leaves it, without what needs a desktop.

    Paths are the ones inside the box, where the checkout is ~/digitalis. The second screen gets 60
    Hz: a headless one prefers 0.06 Hz, and GTK then waits 17 s between two frames, so a card would
    never close.
    """
    real, repo = Path.home(), Path.home() / "digitalis"
    for d in ("digitalis", ".config/hypr", ".config/digitalis", ".local/bin", ".local/share/fonts", ".local/state",
              ".cache", ".pycache"):
        (home / d).mkdir(parents=True)
    for f in ("hyprland.conf", "rules.conf", "binds.conf", "hyprlock-safe.conf", "digitalis.xkb", "scripts"):
        (home / ".config/hypr" / f).symlink_to(repo / "config/hypr" / f)
    (home / ".config/hypr/hyprlock.conf").symlink_to(repo / "config/hypr/hyprlock-safe.conf")
    (home / ".local/bin/digitalis").symlink_to(repo / "bin/dg")
    (home / ".config/hypr/local.conf").write_text(BOX_SCREENS)
    # the launcher's entries, the folders and which app opens a file
    subprocess.run(["bash", str(REPO / "install/desktop.sh")], env={"HOME": str(home), "PATH": "/usr/bin:/bin", "LANG": "C.UTF-8"},
                   check=True, capture_output=True)
    for f in (*(home / ".local/share/applications").glob("*.desktop"), home / ".config/gtk-3.0/bookmarks"):
        f.write_text(f.read_text().replace(str(home), str(real)))
    plugins = real / ".config/hypr/plugins.conf"     # the title bars, where they are installed
    (home / ".config/hypr/plugins.conf").write_text(plugins.read_text() if plugins.exists() else "")
    for name, text in STUBS.items():
        script(say / "bin" / name, text)
    script(say / "pam-check", f'#!/bin/bash\nIFS= read -r p\necho try >> {SAY}/pam\n[ -e {SAY}/pam-wait ] && sleep "$(cat {SAY}/pam-wait)"\n'
                              f'[ "$p" = {PASSWORD} ]\n')
    (say / "pam").mkdir()


def in_box(f: Path) -> tuple[Path, bool]:
    """Return the path that a file or folder of the computer has in the box, and whether it has to be shown there."""
    f, user = f.absolute(), Path.home()
    if f.is_relative_to(REPO):
        return user / "digitalis" / f.relative_to(REPO), False
    if f == user or f in user.parents:               # that would hide the box's own home
        return user, False
    if f.is_relative_to(user / "digitalis"):         # where the checkout is, and nothing can be put
        return Path("/run/shown") / f.relative_to(user / "digitalis"), True
    return f, any(f.is_relative_to(top) for top in (user, "/tmp", "/run", "/dev"))


def own_files() -> list[Path]:
    """Return the person's own files that are in this home, by the table in OWN_PAGE."""
    table = re.search(r"^## Your own files\n(.*?)^## ", OWN_PAGE.read_text(), re.M | re.S)
    cells = [row.split("|")[1] for row in table[1].splitlines() if row.startswith("| `")]
    cells.append("`~/.config/digitalis/themes.json`")     # the modes that the person saved
    found = [f for cell in cells for name in re.findall(r"`~/([^`]+)`", cell) for f in Path.home().glob(name.rstrip("/"))]
    return sorted({f for one in found for f in ([one] if one.is_file() else one.rglob("*")) if f.is_file()})


def take_along(home: Path) -> list[Path]:
    """Copy the person's own files into the box's home, and the files of the home that they name.

    Return the first ones. A name in a comment doesn't count, nor a file of more than 4 MB. The
    screens are still the box's: its rules come after the person's.
    """
    real, own = Path.home(), own_files()
    named = re.compile(rf"(?:~|\$HOME|\$\{{HOME\}}|{re.escape(str(real))})/([\w.@%+/-]+)")
    todo, seen = list(own), set()
    while todo:
        f = todo.pop()
        to = home / f.relative_to(real)
        if f in seen or f.stat().st_size > 4 << 20:
            continue
        seen.add(f)
        if f not in own and (to.exists() or to.is_symlink()):       # the checkout's, which is there already
            continue
        to.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(f, to)
        text = f.read_text(errors="replace") if f.stat().st_size < 1 << 18 else ""
        code = "\n".join(ln for ln in text.splitlines() if not ln.lstrip().startswith(("#", "//")) or ln.startswith("#!"))
        todo += [x for name in named.findall(code) if (x := real / name).is_file() and not x.is_relative_to(real / "digitalis") and REPO not in x.parents]
    dirs = real / ".config/user-dirs.dirs"  # Documents and the others, as they are called here
    said = dirs.read_text(errors="replace") if dirs.is_file() else ""
    names = re.findall(r'^XDG_\w+_DIR="\$HOME/([^"]+)"', said, re.M) or USER_DIRS
    for name in names:
        if ".." not in Path(name).parts:
            (home / name).mkdir(parents=True, exist_ok=True)
    (home / ".config/user-dirs.dirs").write_text(said)
    main = home / ".config/hypr/hyprland.conf"       # so that an error keeps its file and its line
    main.unlink()
    main.write_text(f"source = {real}/digitalis/config/hypr/hyprland.conf\nsource = ~/.config/hypr/box.conf\n")
    (home / ".config/hypr/box.conf").write_text(BOX_SCREENS)
    with open(home / ".config/hypr/plugins.conf", "a") as f:     # the last one before local.conf
        f.write(f"\nbind = , XF86Launch9, exec, {MARK}\n")
    return own


def app_configs(home: Path) -> list[str]:
    """Copy the configuration of each app that the person's manifest names, and return a line for each.

    It is the folder ~/.config/APP. A large one is a profile with caches, and stays out.
    """
    out, manifest = [], Path.home() / ".config/digitalis/templates/manifest.toml"
    try:
        items = tomllib.loads(manifest.read_text())["t"]
        apps = {item["app"] for item in items if isinstance(item.get("app"), str) and re.fullmatch(r"[\w.+-]*\w", item["app"])}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):       # `digitalis render` says what is wrong with it
        return []
    for app in sorted(apps):
        there = Path.home() / ".config" / app
        if not there.is_dir():
            out.append(f"{app}: there is no ~/.config/{app}, so its own settings aren't here")
            continue
        files = list(islice((f for f in there.rglob("*") if f.is_file()), APP_FILES + 1))
        if len(files) > APP_FILES or sum(f.stat().st_size for f in files) > 4 << 20:
            out.append(f"{app}: ~/.config/{app} is too large and was left out")
            continue
        for f in files:
            to = home / f.relative_to(Path.home())
            if not to.exists() and not to.is_symlink():
                to.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy(f, to)
        out.append(f"{app}: ~/.config/{app} is here too")
    return out


def locale_folder(lang: str, base: Path) -> Path:
    """Return a folder with a locale that this computer may not have, such as de_DE.UTF-8. It is made once."""
    folder = base / "locales"
    if not (folder / lang).is_dir():
        folder.mkdir(exist_ok=True)
        name, _, charset = lang.partition(".")
        with tempfile.TemporaryDirectory(dir=folder) as d:       # two tests can want it at once
            subprocess.run(["localedef", "-i", name, "-f", charset or "UTF-8", f"{d}/new"], capture_output=True)      # it warns, and ends with 1
            if not Path(d, "new").is_dir():
                skip(f"no locale {lang} can be made (sudo apt install locales)")
            with contextlib.suppress(OSError):
                Path(d, "new").rename(folder / lang)
    return folder


def clear_out(base: Path) -> None:
    """Remove the homes that killed runs left a day ago or earlier. One can hold a person's own files."""
    for left in base.glob("box.*"):
        with contextlib.suppress(FileNotFoundError):         # another run removed it just now
            if left.stat().st_mtime < time.time() - 86400:
                shutil.rmtree(left, ignore_errors=True)


def enter(file: str, seconds: float = 90, writable: tuple = (), binds: dict | None = None, own: bool = False, shown: dict | None = None,
          out: Path | None = None, lang: str = "") -> None:
    """Returns inside the box.

    Outside, it makes the box, runs `file` in it and exits as that did; skipped (exit 0, says so)
    where something it is made of is missing. `seconds`: the longest time from one check to the next.
    `writable`: files of the checkout it may write over, in a copy. `binds`: a folder of the machine's
    and the one in SAY that stands there. `own`: the person's files and ~/.local/bin too. `shown`: files
    and folders of the computer to be read there, and the path that each has inside. `out`: a folder
    that the box writes to, as OUT. `lang`: the language of the session, such as de_DE.UTF-8.
    BOX_BRANCH=NAME runs it against that branch, as committed, in place of this checkout.
    """
    if os.environ.get("BOX_SESSION") and (writable or binds or lang or own and not os.environ.get("BOX_OWN")):
        sys.exit("This session is up already, so enter() can't change it. " + (
            "Start it with your own files: tools/dev box --own FILE.py" if own and not (writable or binds or lang) else
            "Its `writable`, `binds` and `lang` need a session that the script starts itself:\n"
            f"  PYTHONPATH={REPO}/tests/session python3 FILE.py, without tools/dev box"))
    if os.environ.get(INSIDE):
        global _patience
        _patience = int(seconds)

        def late(*_: object) -> None:
            check(f"the next check within {seconds:.0f} s", False)
            done()
        def crashed(kind, e, tb) -> None:            # the logs say why there was nothing to look at
            traceback.print_exception(kind, e, tb, file=sys.stdout)
            check(f"no {kind.__name__}: {e}", False)
            done()
        sys.excepthook = crashed
        signal.signal(signal.SIGALRM, late)
        signal.alarm(_patience)
        return
    # A program that ignores the hang-up, as nohup and some agents' shells do, hands that on to all it starts.
    signal.signal(signal.SIGHUP, signal.SIG_DFL)
    for exe in ("bwrap", "Hyprland", "hyprctl", "dbus-daemon", "waybar", "mako", "hypridle"):
        if shutil.which(exe) is None:
            skip(f"no {exe}")
    if subprocess.run(["bwrap", "--unshare-all", "--ro-bind", "/", "/", "true"], capture_output=True).returncode:
        skip("no sandbox to be had here (bwrap)")
    if not until(_room.desktops, 10):                # the test before this one may still be ending
        skip(f"this user's programs hold too many inotify instances for a second desktop ({_room.MORE})")
    node, user = render_node(), Path.home()
    base = Path(os.environ.get("XDG_CACHE_HOME") or user / ".cache") / "digitalis-tests"
    base.mkdir(parents=True, exist_ok=True)
    clear_out(base)
    root = Path(tempfile.mkdtemp(prefix="box.", dir=base))
    pyc = base / "session-pycache"                   # kept: a session starts in half the time with it
    pyc.mkdir(exist_ok=True)
    run = f"/run/user/{os.getuid()}"
    try:
        home, say = root / "home", root / "say"
        say.mkdir()
        make_home(home, say)
        mine = take_along(home) if own else []
        (say / "own").write_text("".join(f"{f}\n" for f in mine))
        (say / "apps").write_text("".join(f"{line}\n" for line in (app_configs(home) if own else ())))
        tree = REPO
        if branch := os.environ.get("BOX_BRANCH"):
            tree = root / "tree"
            tree.mkdir()
            tar = subprocess.run(["git", "-C", str(REPO), "archive", branch], capture_output=True, check=True).stdout
            subprocess.run(["tar", "x", "-C", str(tree)], input=tar, check=True)
            shutil.copytree(Path(__file__).parent, tree / "tests/session", dirs_exist_ok=True)
        (root / "pam.d").mkdir()
        for name in ("digitalis-lock", "hyprlock", "login", "other"):
            (root / "pam.d" / name).write_text(PAM.format(SAY))
        (say / "pam").rmdir()
        a11y = Path("/usr/share/defaults/at-spi2/accessibility.conf")
        if a11y.exists():
            (root / a11y.name).write_text(a11y.read_text().replace("</busconfig>", '<apparmor mode="disabled"/></busconfig>'))
        fonts = user / ".local/share/fonts"
        cmd = ["bwrap", "--unshare-all", "--die-with-parent", "--new-session", "--hostname", "box",
               "--ro-bind", "/", "/", "--dev", "/dev", "--dev-bind", node, node, "--proc", "/proc",
               "--tmpfs", "/tmp", "--tmpfs", "/run", "--dir", run, "--chmod", "0700", run, "--dir", "/run/dbus",
               "--dir", "/run/systemd/system",       # loginctl looks for it to know that systemd runs
               "--bind", str(say), str(SAY), "--ro-bind", str(root / "pam.d"), "/etc/pam.d",
               "--bind", str(home), str(user), "--ro-bind", str(tree), str(user / "digitalis"),
               "--bind", str(pyc), str(user / ".pycache")]
        if fonts.is_dir():
            cmd += ["--ro-bind", str(fonts), str(fonts)]
        if a11y.exists():
            cmd += ["--ro-bind", str(root / a11y.name), str(a11y)]
        for i, f in enumerate({MODAL: 0} | dict.fromkeys(writable)):
            shutil.copy(tree / f, root / f"own{i}")
            if f == MODAL:
                with open(root / f"own{i}", "a") as copy:
                    copy.write(KEYS)
            cmd += ["--bind", str(root / f"own{i}"), str(user / "digitalis" / f)]
        for there, name in (binds or {}).items():
            (say / name).mkdir()
            cmd += ["--bind", str(say / name), there]
        path = f"{SAY}/bin:/usr/local/bin:/usr/bin:/bin"
        if own:
            path += f":{user}/.local/bin"
            for f in (user / ".local/bin").glob("*"):
                if f.is_file() and f.name != "digitalis":
                    cmd += ["--ro-bind", str(f.resolve()), str(f)]
        for f, there in (shown or {}).items():
            cmd += ["--ro-bind", str(f), str(there)]
        if out:
            cmd += ["--bind", str(out), str(OUT)]
        inside = Path(file).resolve()
        if inside.is_relative_to(REPO):
            inside = user / "digitalis" / inside.relative_to(REPO)
        else:
            cmd += ["--ro-bind", str(inside), f"/run/probe/{inside.name}"]
            inside = Path("/run/probe", inside.name)
        cmd += ["--chdir", str(user), "--clearenv"]
        env = {INSIDE: "1", "HOME": str(user), "USER": os.environ.get("USER", "user"), "LOGNAME": os.environ.get("USER", "user"),
               "SHELL": "/bin/sh", "LANG": "C.UTF-8", "PATH": path, "BOX_GPU": node,
               "XDG_RUNTIME_DIR": run, "XDG_SESSION_ID": "1", "XDG_SESSION_TYPE": "wayland", "XDG_SESSION_CLASS": "user",
               "XDG_CURRENT_DESKTOP": "Hyprland", "XDG_SESSION_DESKTOP": "Hyprland", "PYTHONPYCACHEPREFIX": str(user / ".pycache"), "PYTHONPATH": str(user / "digitalis/tests/session"),
               "DBUS_SESSION_BUS_ADDRESS": f"unix:path={run}/bus"}
        if os.environ.get("BOX_SOFT"):               # the widgets draw as without a graphics driver
            env["LIBGL_ALWAYS_SOFTWARE"] = "1"
        if lang:
            env |= {"LANG": lang, "LOCPATH": str(locale_folder(lang, base))}
            cmd += ["--ro-bind", env["LOCPATH"], env["LOCPATH"]]
        for k, v in env.items():
            cmd += ["--setenv", k, v]
        rc = subprocess.run([*cmd, "python3", str(inside), *sys.argv[1:]], stdin=subprocess.DEVNULL).returncode
    finally:
        if keep := os.environ.get("BOX_KEEP"):       # a folder to leave the box's home and notes in, to look at
            shutil.rmtree(keep, ignore_errors=True)
            shutil.move(root, keep)
        shutil.rmtree(root, ignore_errors=True)
    sys.exit(rc)


# ───────────────────────────────────────────────────────────── inside
def own_bar() -> dict[str, dict]:
    """Return the readings that the person's bar.local.json adds, by their names without custom/."""
    from digitalis.own_parts import BAR_LOCAL, own_names, read_jsonc
    names = own_names()
    said = read_jsonc(BAR_LOCAL.read_text()) if names else {}
    return {n: said.get(f"custom/{n}") or said.get(f"custom/{n.removesuffix('-exec')}", {}) for n in names}


def save_modes(saved: dict | None) -> None:
    """Save modes of the person's own, {name: colour}, before the login."""
    if saved:
        (Path.home() / ".config/digitalis/themes.json").write_text(json.dumps({"saved": saved}))


def until(what, seconds: float = 5.0, every: float = 0.03):
    """what()'s first true answer within `seconds`, else its last one."""
    end = time.monotonic() + seconds
    while not (got := what()) and time.monotonic() < end:
        time.sleep(every)
    return got


_patience = 0             # seconds allowed from one check to the next


def check(what: str, ok) -> bool:
    if _patience:
        signal.alarm(_patience)         # slow is not the same as stuck
    if not ok:
        fails.append(what)
    print(("ok   " if ok else "FAIL ") + what, flush=True)
    return bool(ok)


def said(name: str) -> str:
    """What a stand-in has written down so far."""
    try:
        return (SAY / name).read_text()
    except OSError:
        return ""


def procs() -> dict[int, list[str]]:
    """Every process in the box that is running (no zombies), with its command line."""
    out = {}
    for p in Path("/proc").iterdir():
        if p.name.isdigit():
            try:
                if (p / "stat").read_text().rsplit(")", 1)[1].split()[0] != "Z":
                    out[int(p.name)] = [a.decode(errors="replace") for a in (p / "cmdline").read_bytes().split(b"\0")[:-1]]
            except OSError:
                pass
    return out


def running(*words: str) -> list[int]:
    """Return the processes whose command line has these arguments, one after the other.

    Examples: a script by its name ("lock.py"), a program ("waybar"), a supervisor ("digitalis",
    "idle", "watch").
    """
    out = []
    for pid, argv in procs().items():
        names = [Path(a).name for a in argv]
        if names[:1] in (["sh"], ["bash"]):          # Hyprland's `sh -c`, or a stand-in still waiting
            continue
        if any(names[i:i + len(words)] == list(words) for i in range(min(2, len(names)))):
            out.append(pid)
    return sorted(out)


# what `digitalis session` and the exec-once lines leave running, and how each is known
RESIDENTS = {"bar": ("digitalis", "bar"), "waybar": ("waybar",), "mako": ("mako",), "osd": ("osd.py",), "hypridle": ("hypridle",),
             "watch": ("digitalis", "idle", "watch"), "auth-watch": ("digitalis", "auth", "watch"), "auth": ("auth.py",),
             "thaw": ("thaw.py",), "modal": ("modal.py",), "clip": ("clip.py",), "wall": ("wall.py",), "quick": ("quick.py",), "hud": ("hud.py",),
             "snap": ("snap.py",), "overview": ("overview.py",), "menu": ("menu.py",), "zones": ("zones.py",)}

# Lines that other programs' code logs in passing, by the log they are in. waybar's GTK 3 as a bar
# goes with its screen, GTK 4 as the lock's window goes with the last monitor, and GDK as the
# wallpaper's does. gtk4-layer-shell maps a window again for another screen, and it is hidden by
# then.
MAP = "gtk_widget_map: assertion '_gtk_widget_get_visible"
QUIRKS = (("waybar.log", "gtk_container_forall: assertion 'GTK_IS_CONTAINER"), ("lock.log", "gtk_native_get_surface: assertion"),
          ("wall.log", "gdk_gl_context_ensure_egl_surface"), ("quick.log", MAP), ("hud.log", MAP),
          # each time the wallpaper goes from GTK's drawing to its own (docs/decisions/0032-drawing-past-gtk.md)
          ("wall.log", "is already rendered to by GdkWaylandGLContext"),
          # any window that draws with Vulkan while its screen goes, or gets another size
          ("", "A surface is no longer available. (VK_ERROR_SURFACE_LOST_KHR)"),
          ("", "no longer compatible with the swapchain. (VK_ERROR_OUT_OF_DATE_KHR)"))


class Compositor:
    """The Hyprland of a session that another process started, with what a test asks of a Popen."""

    def __init__(self, pid: int) -> None:
        self.pid = pid

    def poll(self) -> int | None:
        """Return None while it runs. Its exit code isn't known here, so 0 says only that it ended."""
        return None if self.pid in procs() else 0


def layout_codes(layout: str, variant: str = "") -> dict[str, int]:
    """Return the keys that a layout types without Shift or AltGr, each with its code. Their names are Keyboard's."""
    import ctypes
    x = ctypes.CDLL("libxkbcommon.so.0")
    keymap = Keyboard.compiled(x, layout, variant)
    x.xkb_keymap_key_get_syms_by_level.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_uint32, ctypes.POINTER(ctypes.POINTER(ctypes.c_uint32))]
    syms, name, out = ctypes.POINTER(ctypes.c_uint32)(), ctypes.create_string_buffer(64), {}
    for code in range(9, 256) if keymap else ():
        if x.xkb_keymap_key_get_syms_by_level(keymap, code, 0, 0, ctypes.byref(syms)) > 0:
            x.xkb_keysym_get_name(syms[0], name, 64)
            out.setdefault(Keyboard.canon(name.value.decode()), code - 8)
    return out


class Session:
    """A login: the two buses, logind, Hyprland with the installed config, and whatever that starts.

    `state` is the start of state.json, and what it lacks is Digitalis's default. `without` names
    programs that aren't installed. `slow` ones take that many seconds to start. `bare` is Hyprland
    alone, up in a second: enough for a program that needs a display. `screen` is the panel's size and
    scale, such as "1366x768@1". `x11` starts XWayland, for windows of X11 programs.

    In a script that `tools/dev box` runs, it is the session that is up already.
    """

    def __init__(self, state: dict | None = None, without: tuple = (), slow: dict | None = None, wait: bool = True, bare: bool = False,
                 screen: str = "", x11: bool = False) -> None:
        if not (os.environ.get(INSIDE) and SAY.is_dir()):    # it would replace the session bus
            sys.exit("Session() works only in the box: call enter(__file__) before it. Nothing was touched.")
        self.run = Path(os.environ["XDG_RUNTIME_DIR"])
        self.dg = self.run / "digitalis"
        if pid := os.environ.get("BOX_SESSION"):
            if state or without or slow or screen or x11:
                sys.exit("This session is up already: its settings are for tools/dev box, as --set, --screen and --x11.")
            self.compositor, self.keys = Compositor(int(pid)), Keyboard()
            self.residents = {n for n in RESIDENTS if self.ready(n)}
            return
        if bare:
            main = Path.home() / ".config/hypr/hyprland.conf"
            main.unlink()
            main.write_text(BOX_SCREENS)
        self.configure(screen, x11)
        conf = Path.home() / ".config/digitalis/state.json"
        # no start-up sequence, a terminal over everything for 3 s
        st = {"mode": "sodium", "bootseq": False, "wall_on": False, "bar": True, **(state or {})}
        conf.write_text(json.dumps(st))
        self.residents = {n for n in RESIDENTS if n not in without and st[{"wall": "wall_on", "bar": "bar", "waybar": "bar"}.get(n, "mode")]}
        for name in without:
            script(SAY / "bin" / name, "#!/bin/sh\nexit 127\n")
        for name, s in (slow or {}).items():
            script(SAY / "bin" / name, f'#!/bin/sh\nsleep {s}\nexec /usr/bin/{name} "$@"\n')
        self._buses()
        if not bare:
            self.render()
        self.compositor = self._hyprland()
        self.keys = Keyboard()
        if wait and not bare:
            self.up()

    @staticmethod
    def configure(screen: str, x11: bool) -> None:
        """Set the panel's size and XWayland in the configuration itself, as a reload forgets what `keyword` set."""
        folder = Path.home() / ".config/hypr"
        for f in (folder / name for name in ("hyprland.conf", "local.conf", "box.conf")):
            if f.is_file() and BOX_SCREENS in (text := f.read_text()):
                size, _, scale = screen.partition("@")
                new = BOX_SCREENS.replace("2560x1600@60, 0x0, 1.25", f"{size}@60, 0x0, {scale or 1}") if screen else BOX_SCREENS
                f.write_text(text.replace(BOX_SCREENS, new.replace(X11_OFF, "") if x11 else new))

    @staticmethod
    def render() -> None:
        """Write the files from the templates, as install/link.sh does before the first login.

        They name the checkout that the command belongs to, which a test may have changed.
        """
        done = subprocess.run([DG, "render"], capture_output=True, text=True)
        (SAY / "render").write_text(done.stderr)

    def _buses(self) -> None:
        # AppArmor off: the sandbox can't ask the kernel for its policy
        busconf = {"system": "<listen>unix:path=/run/dbus/system_bus_socket</listen><auth>EXTERNAL</auth>"
                             '<policy context="default"><allow send_destination="*" eavesdrop="true"/>'
                             '<allow eavesdrop="true"/><allow own="*"/></policy>',
                   "session": f"<include>/usr/share/dbus-1/session.conf</include><listen>unix:path={self.run}/bus</listen>"}
        for name, text in busconf.items():
            conf = Path(f"/tmp/{name}-bus.conf")
            conf.write_text(f'<busconfig>{text}<apparmor mode="disabled"/></busconfig>')
            p = subprocess.Popen(["dbus-daemon", f"--config-file={conf}", "--nofork", "--nopidfile", "--print-address=1"],
                                 stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
            p.stdout.readline()                      # its address: it is listening
        # As install/link.sh sets it: without it, other programs' windows are white.
        subprocess.run(["gsettings", "set", "org.gnome.desktop.interface", "color-scheme", "prefer-dark"], stderr=subprocess.DEVNULL)
        p = subprocess.Popen([sys.executable, str(HERE / "_logind.py"), str(SAY / "logind")], stdout=subprocess.PIPE)
        p.stdout.readline()

    def _hyprland(self) -> subprocess.Popen:
        subprocess.Popen([sys.executable, str(HERE / "_parent.py"), str(self.run / "parent"), os.environ["BOX_GPU"]])
        until((self.run / "parent").exists)
        # As gdm starts it, but without the real-time scheduler, systemd, crash reports and a seat.
        # libseat's built-in one would leave a server of its own behind.
        env = {**os.environ, "WAYLAND_DISPLAY": "parent", "LIBSEAT_BACKEND": "logind", "HYPRLAND_NO_RT": "1", "HYPRLAND_NO_SD_NOTIFY": "1",
               "HYPRLAND_NO_SD_VARS": "1", "HYPRLAND_NO_CRASHREPORTER": "1"}
        with open(SAY / "hyprland.log", "a") as log:
            p = subprocess.Popen([shutil.which("start-hyprland") or "Hyprland"], env=env, stdout=log, stderr=log)
        self.t0 = time.monotonic()
        if not until(lambda: list(self.run.glob("hypr/*/.socket.sock")) and list(self.run.glob("wayland-?")), 15):
            sys.exit("Hyprland didn't start:\n" + said("hyprland.log")[-2000:])
        os.environ["HYPRLAND_INSTANCE_SIGNATURE"] = next(self.run.glob("hypr/*/.socket.sock")).parent.name
        os.environ["WAYLAND_DISPLAY"] = next(self.run.glob("wayland-?")).name
        if not self.json("getoption xwayland:enabled")["int"]:
            os.environ.pop("DISPLAY", None)
        elif until(lambda: list(Path("/tmp/.X11-unix").glob("X[0-9]*")), 5):
            os.environ["DISPLAY"] = ":" + min(f.name[1:] for f in Path("/tmp/.X11-unix").glob("X[0-9]*") if f.name[1:].isdigit())
        self.plug(PANEL)
        self.do("workspace 1")                       # Hyprland's stand-in for no screen at all had it
        return p

    def up(self, seconds: float = 20.0) -> list[str]:
        """Wait until everything the login starts is there and ready; returns what isn't."""
        missing = lambda: [n for n in sorted(self.residents) if not self.ready(n)]
        if not until(lambda: not missing(), seconds):
            print(f"     not up after {seconds:.0f} s: {', '.join(missing())}", flush=True)
        return missing()

    def ready(self, name: str) -> bool:
        """Return whether it runs and listens.

        A Digitalis widget writes its PID file once it listens.
        """
        if name in ("waybar", "mako", "hypridle"):
            return bool(running(*RESIDENTS[name]))
        file = {"watch": "idle"}.get(name, name)
        try:
            return int((self.dg / f"{file}.pid").read_text()) in running(*RESIDENTS[name])
        except (OSError, ValueError):
            return False

    def look(self) -> None:
        """Have the session's watch look round now, not at the end of its 30 s."""
        fd = os.open("/tmp/udev", os.O_WRONLY | os.O_NONBLOCK)
        os.write(fd, b"power\n")
        os.close(fd)

    # ── Hyprland
    @staticmethod
    def _connect(s: socket.socket, path: str) -> None:
        """Connect to Hyprland, and wait while it is busy.

        It refuses for a moment between making its socket and listening there. One that has ended refuses
        for good, as its socket stays: then this says so, with the last it said.
        """
        end = time.monotonic() + SLOW
        while True:
            try:
                return s.connect(path)
            except ConnectionRefusedError:
                if not running("Hyprland"):
                    raise RuntimeError("Hyprland has ended. Its last words:\n" + said("hyprland.log")[-1500:]) from None
                if time.monotonic() > end:
                    raise
                time.sleep(0.01)
            except BlockingIOError:                  # busy with a queue of callers, which says nothing about it
                if time.monotonic() > end:
                    raise
                time.sleep(0.01)

    def ask(self, what: str) -> str:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
            s.settimeout(SLOW)
            self._connect(s, str(self.run / "hypr" / os.environ["HYPRLAND_INSTANCE_SIGNATURE"] / ".socket.sock"))
            s.sendall(what.encode())
            out = b""
            while chunk := s.recv(65536):
                out += chunk
        return out.decode(errors="replace")

    def json(self, what: str):
        return json.loads(self.ask(f"j/{what}"))

    def do(self, dispatcher: str) -> str:
        return self.ask(f"dispatch {dispatcher}")

    def submap(self) -> str:
        return self.ask("submap").strip()

    def modal(self, on: bool, seconds: float = SLOW) -> bool:
        """Wait until a layer of Digitalis holds the keyboard, or none does."""
        return until(lambda: (self.submap() == "modal") == on, seconds)

    def open(self, key: str, seconds: float = SLOW) -> bool:
        """Wait until what this key opens is there, with the keyboard. A widget that isn't running takes longer."""
        for f in SAY.glob("has-keys-*"):             # what closed last may not have said so yet
            f.unlink(missing_ok=True)
        self.keys.press(key)
        return self.modal(True, seconds) and bool(until(self.cards)) and self.has_keys()

    @staticmethod
    def has_keys(seconds: float = SLOW) -> bool:
        """Wait until a layer of Digitalis gets the keys (KEYS). modal() is true before that."""
        def one() -> bool:
            return any(f.read_text() == "1" and Path(f"/proc/{f.name.split('-')[2]}").exists() for f in SAY.glob("has-keys-*"))
        return bool(until(one, seconds))

    def cards(self) -> list[str]:
        """Return the layers of Digitalis that open and close."""
        return [x for x in self.layers() if x.startswith("digitalis-") and x not in ("digitalis-edges", "digitalis-wall", "digitalis-warming", "digitalis-scrim")]

    def enter_keys(self, words: list[str]) -> None:
        """Press keys and type text, one after the other, each once what the last one did is there.

        A word that is no key, such as reboot, is typed. A key right after Return would still go to
        the old card of a menu.
        """
        def seen() -> tuple:
            try:
                return self.submap(), self.cards(), self.card()
            except OSError:
                return self.submap(), self.cards(), {}
        for word in words:
            was = seen()
            try:
                self.keys.press(word)
            except KeyError:
                for ch in word:
                    self.keys.press(ch)
            until(lambda was=was: seen() != was, 0.6)
            time.sleep(0.05)

    def card(self) -> dict:
        """Return what the open menu shows, by the menu itself."""
        with socket.socket(socket.AF_UNIX) as c:
            c.connect(str(self.dg / "menu.sock"))
            c.sendall(b'{"op": "state"}\n')
            return json.loads(c.recv(65536))

    def locked(self) -> bool:
        return self.json("locked")["locked"]

    def lock_screens(self) -> list[int]:
        return running("lock.py") + running("hyprlock")

    def lock(self, seconds: float = 8.0) -> bool:
        """Super+L, and the lock screen is there."""
        self.keys.press("super+l")
        return self.lock_up(seconds)

    def lock_up(self, seconds: float = 8.0) -> bool:
        """Wait until the session is locked and there is a field to type in.

        Hyprland says locked from the moment that a lock screen asks for it. That is 0.3 s before it
        has drawn, or 0.7 s on a busy machine. Before it has drawn, a key reaches nobody.
        """
        ok = until(lambda: self.locked() and self.lock_screens() and self.field(), seconds)
        time.sleep(1.2 if running("hyprlock") else 0.05)     # which says nothing of its own
        return bool(ok)

    def field(self) -> bool:
        """Return whether the last lock screen has the lock and the keyboard.

        It is Digitalis's own, or it is hyprlock.
        """
        try:
            log = (self.dg / "lock.log").read_text(errors="replace")
        except OSError:
            log = ""
        return bool(running("hyprlock")) or log.rfind("digitalis-lock: locked") > log.rfind("/widgets/lock/lock.py")

    def unlock(self, seconds: float = 6.0, new_screen: bool = False) -> bool:
        """Type the password once to open it.

        On a `new_screen`, or in hyprlock, nothing says when the field can be typed in. What was typed
        too early got there in part or not at all, so it is cleared and typed once more.
        """
        new_screen = new_screen or bool(running("hyprlock"))
        self.type(PASSWORD)
        if new_screen and not until(lambda: not self.locked(), 3):
            self.keys.press("Escape")
            self.type(PASSWORD)
        return until(lambda: not self.locked(), seconds)

    def layers(self) -> list[str]:
        """The namespaces of the layers on the screens (mapped ones: that is all Hyprland lists)."""
        return [x["namespace"] for m in self.json("layers").values() for lv in m["levels"].values() for x in lv]

    def screens(self) -> dict[str, dict]:
        """Return every screen by its name, also one that is off or mirrors."""
        return {m["name"]: m for m in self.json("monitors all")}

    def plug(self, name: str) -> None:
        said = self.ask(f"output create headless {name}")
        if not until(lambda: name in self.screens(), 5):
            raise RuntimeError(f"{name} couldn't be plugged in: {said}")

    def unplug(self, name: str) -> None:
        """Take a screen away. Hyprland can't remove a headless one that mirrors or is off."""
        said = self.ask(f"output remove {name}")
        if not until(lambda: name not in self.screens(), 5):
            raise RuntimeError(f"{name} couldn't be unplugged: {said}")

    def window(self, cls: str = "box.window", *how: str) -> int:
        """A plain window (how: _window.py's words). Its PID, once it is on the screen."""
        p = subprocess.Popen([sys.executable, str(HERE / "_window.py"), cls, *how],
                             env={**os.environ, "GDK_BACKEND": "wayland", "GSK_RENDERER": "cairo"}, stderr=subprocess.DEVNULL)
        until(lambda: any(c["pid"] == p.pid and c["mapped"] for c in self.json("clients")), 8)
        return p.pid

    # ── Digitalis
    def commands(self) -> list[str]:
        """The `digitalis …` commands still at work, short of the residents' supervisors."""
        out = []
        for argv in procs().values():
            i = next((i for i, a in enumerate(argv[:3]) if Path(a).name == "digitalis"), None)
            if i is not None and argv[i + 1:] and argv[i + 1] not in ("bar", "idle", "auth", "waybar", "lock", "peek") and "watch" not in argv:
                out.append(" ".join(argv[i + 1:]))
        return out

    def dg_run(self, *args: str, timeout: float = 30) -> subprocess.CompletedProcess:
        return subprocess.run([DG, *args], capture_output=True, text=True, timeout=timeout, env=self.env())

    def dg_start(self, *args: str) -> subprocess.Popen:
        return subprocess.Popen([DG, *args], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=self.env(), start_new_session=True)

    def env(self) -> dict:
        """What a key's program gets: Hyprland's own environment, its `env` lines included."""
        pid = self.compositor.pid
        return {**os.environ, "DIGITALIS_REPO": str(Path.home() / "digitalis"), "HYPRLAND_CMD": str(pid)}

    def type(self, text: str) -> None:
        """Text, then Enter, as typed."""
        for ch in text:
            self.keys.press(ch)
        self.keys.press("Return")

    def troubles(self) -> list[str]:
        """The end of each traceback, and GTK's criticals and warnings, in what the residents logged (QUIRKS aside)."""
        out = []
        for f in sorted(self.dg.glob("*.log")):
            text = f.read_text(errors="replace")
            for m in re.findall(r"Traceback \(most recent call last\):\n(?:[ \t].*\n)*.*|.*-(?:CRITICAL|WARNING) \*\*.*", text):
                # where it was raised, and what. The same warning about another widget, a moment later, is one.
                out.append(f"{f.name}: " + re.sub(r"0x[0-9a-f]+ |\d\d:\d\d:\d\d\.\d+: ", "", "\n".join(m.splitlines()[-4:])))
        return [x for x in dict.fromkeys(out) if not any(x.startswith(log) and what in x for log, what in QUIRKS)]


class Wire:
    """A connection to Hyprland as a Wayland client, for what no program here can do."""

    def __init__(self) -> None:
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(SLOW)
        self.sock.connect(str(Path(os.environ["XDG_RUNTIME_DIR"]) / os.environ["WAYLAND_DISPLAY"]))
        self.buf, self.last, self.names = b"", 1, {}
        self.reg = self.new()
        self.send(1, 1, struct.pack("<I", self.reg))
        for obj, op, a in self.sync():
            if (obj, op) == (self.reg, 0):
                name, n = struct.unpack_from("<II", a)
                self.names[a[8:8 + n - 1].decode()] = name

    def bind(self, iface: str) -> int:
        s = iface.encode() + b"\0"
        obj = self.new()
        self.send(self.reg, 0, struct.pack("<II", self.names[iface], len(s)) + s + b"\0" * (-len(s) % 4) + struct.pack("<II", 1, obj))
        return obj

    def new(self) -> int:
        self.last += 1
        return self.last

    def send(self, obj: int, op: int, body: bytes = b"", *fds: int) -> None:
        msg = struct.pack("<IHH", obj, op, 8 + len(body)) + body
        socket.send_fds(self.sock, [msg], fds) if fds else self.sock.sendall(msg)

    def sync(self) -> list[tuple[int, int, bytes]]:
        """Everything sent has been taken; returns the events that came meanwhile."""
        done, out = self.new(), []
        self.send(1, 0, struct.pack("<I", done))
        while True:
            while len(self.buf) >= 8 and len(self.buf) >= (n := struct.unpack_from("<H", self.buf, 6)[0]):
                obj, op = struct.unpack_from("<IH", self.buf)
                out.append((obj, op, self.buf[8:n]))
                self.buf = self.buf[n:]
                if obj == 1 and op == 0:
                    raise RuntimeError(f"the compositor refused: {out[-1][2]!r}")
                if obj == done:
                    return out
            if not (more := self.sock.recv(65536)):
                raise ConnectionError("the compositor has gone")
            self.buf += more


class LockWatch(Wire):
    """Every change of the lock, as Hyprland tells it (hyprland_lock_notifier_v1), however short it was."""

    def __init__(self) -> None:
        super().__init__()
        manager, self.note = self.bind("hyprland_lock_notifier_v1"), self.new()
        self.send(manager, 1, struct.pack("<I", self.note))
        self.sync()

    def changes(self) -> list[str]:
        """Return "locked" and "unlocked" for each change since the last call."""
        return [("locked", "unlocked")[op] for obj, op, _ in self.sync() if obj == self.note]


class Pointer(Wire):
    """A mouse on Hyprland's seat (zwlr_virtual_pointer_v1). Places are Hyprland's, in logical px.

    Making one plugs it in. A window asks for the pointer only once it hears of that, and gets no press from before. So make
    it ahead of the window, and keep it: it is unplugged with the object.
    """

    def __init__(self) -> None:
        super().__init__()
        manager, self.p = self.bind("zwlr_virtual_pointer_manager_v1"), self.new()
        self.send(manager, 0, struct.pack("<II", 0, self.p))
        self.sync()

    def say(self, op: int, *args: int) -> None:
        self.send(self.p, op, struct.pack(f"<{len(args) + 1}I", int(time.monotonic() * 1000) & 0xffffffff, *args))
        self.send(self.p, 4)                             # a frame
        self.sync()

    def move(self, x: float, y: float) -> None:
        """Move there. The protocol takes a share of all screens together."""
        got = subprocess.run(["hyprctl", "-j", "monitors"], capture_output=True, text=True).stdout
        ms = [(m["x"], m["y"], *((m["height"], m["width"]) if m["transform"] % 2 else (m["width"], m["height"])), m["scale"]) for m in json.loads(got)]
        x0, y0 = min(m[0] for m in ms), min(m[1] for m in ms)
        w, h = max(m[0] + m[2] / m[4] for m in ms) - x0, max(m[1] + m[3] / m[4] for m in ms) - y0
        self.say(1, round(x - x0), round(y - y0), round(w), round(h))

    def click(self, x: float, y: float) -> None:
        self.drag((x, y))

    def wheel(self, notches: int) -> None:
        """Turn the wheel: 1 is a notch down, towards you, and -1 one up."""
        self.send(self.p, 5, struct.pack("<I", 0))       # from a wheel, not from fingers
        self.say(7, 0, notches * 15 * 256 & 0xffffffff, notches & 0xffffffff)

    def drag(self, *points: tuple[float, float]) -> None:
        """Press at the first place, move through the others in small steps, and let go at the last."""
        self.move(*points[0])
        time.sleep(0.05)
        self.say(2, 0x110, 1)
        for (x0, y0), (x1, y1) in zip(points, points[1:]):
            for i in range(1, 13):
                self.move(x0 + (x1 - x0) * i / 12, y0 + (y1 - y0) * i / 12)
                time.sleep(0.01)
        time.sleep(0.03)
        self.say(2, 0x110, 0)


class Keyboard(Wire):
    """A keyboard on Hyprland's seat (zwp_virtual_keyboard_v1).

    It has the US layout, unless another is given, and the kernel's key codes, so binds resolve as for a real one. wtype can't
    do that: it sends a layout of its own, whose first key Hyprland reads as Escape.
    """
    ROWS = {1: ("Escape",), 2: "1234567890-=", 14: ("BackSpace",), 15: ("Tab",), 16: "qwertyuiop[]", 28: ("Return",), 29: ("ctrl",), 30: "asdfghjkl;'`",
            42: ("shift",), 43: "\\", 44: "zxcvbnm,./", 55: ("KP_Multiply",), 56: ("alt",), 57: (" ", "Caps_Lock", *(f"F{n}" for n in range(1, 11))),
            74: ("KP_Subtract",), 78: ("KP_Add",), 86: ("less", "F11", "F12"), 96: ("KP_Enter", "Control_R", "KP_Divide", "Print", "altgr"),
            102: ("Home", "Up", "Prior", "Left", "Right", "End", "Down", "Next", "Insert", "Delete"),
            113: ("XF86AudioMute", "XF86AudioLowerVolume", "XF86AudioRaiseVolume"), 119: ("Pause",), 125: ("super",), 127: ("Menu",),
            163: ("XF86AudioNext", "XF86AudioPlay", "XF86AudioPrev"), 190: ("XF86AudioMicMute",), 224: ("XF86MonBrightnessDown", "XF86MonBrightnessUp")}
    # What a character needs Shift for, and other names of a key: xkb's, or what people write.
    SHIFTED = dict(zip('!@#$%^&*()_+{}|:"~<>?', "1234567890-=[]\\;'`,./", strict=True))
    NAMES = {"page_up": "Prior", "pageup": "Prior", "pgup": "Prior", "page_down": "Next", "pagedown": "Next", "pgdn": "Next", "enter": "Return",
             "esc": "Escape", "space": " ", "del": "Delete", "ins": "Insert", "backspace": "BackSpace", "minus": "-", "equal": "=", "plus": "+",
             "comma": ",", "period": ".", "slash": "/", "backslash": "\\", "semicolon": ";", "apostrophe": "'", "grave": "`", "bracketleft": "[",
             "bracketright": "]", "control": "ctrl", "mod": "super", "win": "super"}
    MODS = {"shift": 1, "ctrl": 4, "alt": 8, "super": 64}

    def __init__(self, layout: str = "us") -> None:
        super().__init__()
        self.codes, self.mask = self.all_codes(), 0
        self.group = 0                               # the layout that a modifier's key reports, and so sets
        seat, manager, self.kb = self.bind("wl_seat"), self.bind("zwp_virtual_keyboard_manager_v1"), self.new()
        self.send(manager, 0, struct.pack("<II", seat, self.kb))
        keymap = self.keymap(layout)
        fd = os.memfd_create("keymap")
        os.write(fd, keymap + b"\0")
        self.send(self.kb, 0, struct.pack("<II", 1, len(keymap) + 1), fd)
        os.close(fd)
        self.sync()

    @classmethod
    def all_codes(cls) -> dict[str, int]:
        return {k: first + i for first, row in cls.ROWS.items() for i, k in enumerate(row)}

    @classmethod
    def split(cls, combo: str) -> list[str]:
        """Return the keys of "super+shift+t", modifiers first, as ROWS has them. KeyError names an unknown one."""
        words = [combo] if len(combo) == 1 else [*combo[:-1].split("+")[:-1], "+"] if combo.endswith("++") else combo.split("+")
        codes, out = {k.lower(): k for k in cls.all_codes()}, []
        for word in words:
            key = cls.NAMES.get(word.lower(), word)
            if base := cls.SHIFTED.get(key) or (key.lower() if len(key) == 1 and key.isupper() and len(words) == 1 else ""):
                out, key = [*out, *["shift"] * ("shift" not in out)], base
            if key.lower() not in codes:
                raise KeyError(word)
            out.append(codes[key.lower()])
        return out

    @classmethod
    def canon(cls, key: str) -> str:
        """Return one spelling for a key's names: Page_Up and Prior, slash and /."""
        return cls.NAMES.get(key.lower(), key).lower()

    @staticmethod
    def compiled(x, layout: str = "us", variant: str = ""):
        """Return libxkbcommon's keymap for a layout, None if it doesn't know it. x: the library."""
        import ctypes
        x.xkb_context_new.restype = x.xkb_keymap_new_from_names.restype = ctypes.c_void_p
        x.xkb_keymap_new_from_names.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int]
        names = (ctypes.c_char_p * 5)(b"evdev", b"pc105", layout.encode(), variant.encode(), None)
        return x.xkb_keymap_new_from_names(x.xkb_context_new(0), names, 0)

    @classmethod
    def keymap(cls, layout: str = "us") -> bytes:
        """Return a layout as text, from libxkbcommon. "de,il" is two."""
        import ctypes
        x = ctypes.CDLL("libxkbcommon.so.0")
        x.xkb_keymap_get_as_string.restype = ctypes.c_char_p
        x.xkb_keymap_get_as_string.argtypes = [ctypes.c_void_p, ctypes.c_int]
        return x.xkb_keymap_get_as_string(cls.compiled(x, layout), 1)

    def key(self, name: str, down: bool) -> None:
        self.send(self.kb, 1, struct.pack("<III", int(time.monotonic() * 1000) & 0xffffffff, self.codes[name], down))
        if name in self.MODS:
            self.mask = self.mask | self.MODS[name] if down else self.mask & ~self.MODS[name]
            self.send(self.kb, 2, struct.pack("<IIII", self.mask, 0, 0, self.group))
        self.sync()

    def press(self, combo: str) -> None:
        """"super+Tab", "a", "Return", "Page_Up": pressed and let go."""
        *mods, key = self.split(combo)
        for m in mods:
            self.key(m, True)
        self.key(key, True)
        time.sleep(0.01)
        self.key(key, False)
        for m in reversed(mods):
            self.key(m, False)


def stand_in(name: str) -> subprocess.Popen:
    """A process that has a program's name and does nothing."""
    code = f"open('/proc/self/comm', 'w').write({name!r}); print(1, flush=True); import time; time.sleep(1000)"
    p = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE)
    p.stdout.readline()
    return p


def last_words() -> str:
    """Return the end of what each program of Digitalis logged, and which ones ended without a word."""
    out = ""
    for log in sorted((Path(os.environ["XDG_RUNTIME_DIR"]) / "digitalis").glob("*.log")):
        said = [line[:400] for line in log.read_text(errors="replace").splitlines() if line.strip()]
        lines = [line for line in said if not line.startswith("──")]         # that is the mark of a start
        if not lines and len(said) > 1:
            out += f"{log.name}: started {len(said)} times, and nothing said\n"
        if lines:
            out += "\n".join((f"{log.name}, its last lines:", *(f"    {line}" for line in lines[-8:]), ""))
    return out


def done() -> None:
    """The test's exit, with every process of the box ended by its going. After a failure, the logs speak."""
    if fails:
        print(last_words(), end="")
    print(f"{len(fails)} failed: {'; '.join(fails)}" if fails else "all ok")
    sys.stdout.flush()
    logs = Path(os.environ["XDG_RUNTIME_DIR"]) / "digitalis"
    logs.mkdir(exist_ok=True)                       # a bare session has none
    shutil.copytree(logs, SAY / "run", dirs_exist_ok=True,
                    ignore=lambda d, names: [n for n in names if not n.endswith((".log", ".pid", ".off"))])
    os._exit(1 if fails else 0)
