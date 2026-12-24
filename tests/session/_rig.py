"""A whole Digitalis session in a sealed box, for the tests in this folder.

README.md here describes how it is made and what it can't show. A test calls `enter(__file__)`
first. That starts the same file again inside the box and exits with its result, so what follows
runs there. `Session()` logs in.
"""
from __future__ import annotations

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
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
INSIDE = "DIGITALIS_TEST_BOX"
PASSWORD = "right"                                   # what the box's PAM takes
PANEL, TV = "eDP-1", "HDMI-A-9"                      # its screens (the TV's port is one no machine has)
SAY = Path("/run/box")                               # what the stand-ins write down
DG = str(Path.home() / ".local/bin/digitalis")
fails: list[str] = []


# ───────────────────────────────────────────────────────────── outside: the box
def skip(why: str) -> None:
    print(f"  skipped: {why}")
    sys.exit(0)


def render_node() -> str:
    """The GPU to draw on: a render node of Mesa's, an integrated one first.

    Never NVIDIA's: a card that sleeps stays asleep, and its driver isn't in the box.
    """
    good = {"i915": 0, "xe": 0, "amdgpu": 1, "radeon": 1, "virtio_gpu": 2}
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
    for f in ("hyprland.conf", "rules.conf", "binds.conf", "hyprlock.conf", "hyprlock-safe.conf", "digitalis.xkb", "scripts"):
        (home / ".config/hypr" / f).symlink_to(repo / "config/hypr" / f)
    (home / ".local/bin/digitalis").symlink_to(repo / "bin/dg")
    (home / ".config/hypr/local.conf").write_text(
        f"monitor = {PANEL}, 2560x1600@60, 0x0, 1.25\nmonitor = , 1920x1080@60, auto-right, 1\nxwayland {{\n  enabled = false\n}}\n")
    plugins = real / ".config/hypr/plugins.conf"     # the title bars, where they are installed
    (home / ".config/hypr/plugins.conf").write_text(plugins.read_text() if plugins.exists() else "")
    for name, text in STUBS.items():
        script(say / "bin" / name, text)
    script(say / "pam-check", f'#!/bin/bash\nIFS= read -r p\necho try >> {SAY}/pam\n[ -e {SAY}/pam-wait ] && sleep "$(cat {SAY}/pam-wait)"\n'
                              f'[ "$p" = {PASSWORD} ]\n')
    (say / "pam").mkdir()


def enter(file: str, seconds: float = 90, writable: tuple = (), binds: dict | None = None) -> None:
    """Returns inside the box.

    Outside, it makes the box, runs `file` in it and exits as that did; skipped (exit 0, says so)
    where something it is made of is missing. `writable`: files of the checkout the test may write
    over, in a copy (the rest of it is read-only there). `binds`: a folder of the machine's (/sys/…)
    and the one in SAY that stands there instead. BOX_BRANCH=NAME runs it against that branch, as
    committed, in place of this checkout.
    """
    if os.environ.get(INSIDE):
        def late(*_: object) -> None:
            check(f"done within {seconds:.0f} s", False)
            done()
        signal.signal(signal.SIGALRM, late)
        signal.alarm(int(seconds))
        return
    for exe in ("bwrap", "Hyprland", "hyprctl", "dbus-daemon", "waybar", "mako", "hypridle"):
        if shutil.which(exe) is None:
            skip(f"no {exe}")
    if subprocess.run(["bwrap", "--unshare-all", "--ro-bind", "/", "/", "true"], capture_output=True).returncode:
        skip("no sandbox to be had here (bwrap)")
    node, user = render_node(), Path.home()
    base = Path(os.environ.get("XDG_CACHE_HOME") or user / ".cache") / "digitalis-tests"
    base.mkdir(parents=True, exist_ok=True)
    root = Path(tempfile.mkdtemp(prefix="box.", dir=base))
    pyc = base / "session-pycache"                   # kept: a session starts in half the time with it
    pyc.mkdir(exist_ok=True)
    run = f"/run/user/{os.getuid()}"
    try:
        home, say = root / "home", root / "say"
        say.mkdir()
        make_home(home, say)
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
        for i, f in enumerate(writable):
            shutil.copy(tree / f, root / f"own{i}")
            cmd += ["--bind", str(root / f"own{i}"), str(user / "digitalis" / f)]
        for there, name in (binds or {}).items():
            (say / name).mkdir()
            cmd += ["--bind", str(say / name), there]
        cmd += ["--chdir", str(user), "--clearenv"]
        env = {INSIDE: "1", "HOME": str(user), "USER": os.environ.get("USER", "user"), "LOGNAME": os.environ.get("USER", "user"),
               "SHELL": "/bin/sh", "LANG": "C.UTF-8", "PATH": f"{SAY}/bin:/usr/local/bin:/usr/bin:/bin", "BOX_GPU": node,
               "XDG_RUNTIME_DIR": run, "XDG_SESSION_ID": "1", "XDG_SESSION_TYPE": "wayland", "XDG_SESSION_CLASS": "user",
               "XDG_CURRENT_DESKTOP": "Hyprland", "XDG_SESSION_DESKTOP": "Hyprland", "PYTHONPYCACHEPREFIX": str(user / ".pycache"),
               "DBUS_SESSION_BUS_ADDRESS": f"unix:path={run}/bus"}
        for k, v in env.items():
            cmd += ["--setenv", k, v]
        inside = user / "digitalis" / Path(file).resolve().relative_to(REPO)
        rc = subprocess.run([*cmd, "python3", str(inside), *sys.argv[1:]], stdin=subprocess.DEVNULL).returncode
    finally:
        if keep := os.environ.get("BOX_KEEP"):       # a folder to leave the box's home and notes in, to look at
            shutil.rmtree(keep, ignore_errors=True)
            shutil.move(root, keep)
        shutil.rmtree(root, ignore_errors=True)
    sys.exit(rc)


# ───────────────────────────────────────────────────────────── inside
def until(what, seconds: float = 5.0, every: float = 0.03):
    """what()'s first true answer within `seconds`, else its last one."""
    end = time.monotonic() + seconds
    while not (got := what()) and time.monotonic() < end:
        time.sleep(every)
    return got


def check(what: str, ok) -> bool:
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
             "thaw": ("thaw.py",), "modal": ("modal.py",), "wall": ("wall.py",), "quick": ("quick.py",), "hud": ("hud.py",),
             "snap": ("snap.py",), "overview": ("overview.py",), "menu": ("menu.py",), "zones": ("zones.py",)}

# Lines that other programs' code logs in passing, by the log they are in. waybar's GTK 3 as a bar
# goes with its screen, GTK 4 as the lock's window goes with the last monitor, and GDK as the
# wallpaper's does. gtk4-layer-shell maps a window again for another screen, and it is hidden by
# then.
MAP = "gtk_widget_map: assertion '_gtk_widget_get_visible"
QUIRKS = (("waybar.log", "gtk_container_forall: assertion 'GTK_IS_CONTAINER"), ("lock.log", "gtk_native_get_surface: assertion"),
          ("wall.log", "gdk_gl_context_ensure_egl_surface"), ("quick.log", MAP), ("hud.log", MAP))


class Session:
    """A login: the two buses, logind, Hyprland with the installed config, and whatever that starts.

    `state` is the start of state.json, and what it lacks is Digitalis's default. `without` names
    programs that aren't installed. `slow` ones take that many seconds to start.
    """

    def __init__(self, state: dict | None = None, without: tuple = (), slow: dict | None = None, wait: bool = True) -> None:
        self.run = Path(os.environ["XDG_RUNTIME_DIR"])
        self.dg = self.run / "digitalis"
        conf = Path.home() / ".config/digitalis/state.json"
        # no start-up sequence, a terminal over everything for 3 s
        conf.write_text(json.dumps({"mode": "sodium", "bootseq": False, "wall_on": False, **(state or {})}))
        self.residents = {n for n in RESIDENTS if n not in without and (n != "wall" or json.loads(conf.read_text())["wall_on"])}
        for name in without:
            script(SAY / "bin" / name, "#!/bin/sh\nexit 127\n")
        for name, s in (slow or {}).items():
            script(SAY / "bin" / name, f'#!/bin/sh\nsleep {s}\nexec /usr/bin/{name} "$@"\n')
        self._buses()
        self.compositor = self._hyprland()
        self.keys = Keyboard()
        if wait:
            self.up()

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
        self.plug(PANEL)
        self.do("workspace 1")                       # Hyprland's stand-in for no screen at all had it
        return p

    def up(self, seconds: float = 20.0) -> list[str]:
        """Wait until everything the login starts is there and ready; returns what isn't."""
        missing = lambda: [n for n in sorted(self.residents) if not self.ready(n)]
        until(lambda: not missing(), seconds)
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
        end = time.monotonic() + 3
        while True:
            try:
                return s.connect(path)
            except BlockingIOError:                  # busy with a queue of callers, which says nothing about it
                if time.monotonic() > end:
                    raise
                time.sleep(0.01)

    def ask(self, what: str) -> str:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
            s.settimeout(3)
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

    def modal(self, on: bool, seconds: float = 3.0) -> bool:
        """Wait until a layer of Digitalis holds the keyboard, or none does."""
        return until(lambda: (self.submap() == "modal") == on, seconds)

    def open(self, key: str) -> bool:
        """Wait until what this key opens is there, with the keyboard.

        The keyboard reaches it a frame after the submap is set. An Esc within some 20 ms reaches
        the window behind.
        """
        self.keys.press(key)
        ok = self.modal(True) and bool(until(self.cards))
        time.sleep(0.15)
        return ok

    def cards(self) -> list[str]:
        """Return the layers of Digitalis that open and close."""
        return [x for x in self.layers() if x.startswith("digitalis-") and x not in ("digitalis-edges", "digitalis-wall", "digitalis-warming")]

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

        On a `new_screen` nothing says when its field can be typed in. What was typed too early got
        there in part or not at all, so it is cleared and typed once more.
        """
        self.type(PASSWORD)
        if new_screen and not until(lambda: not self.locked(), 3):
            self.keys.press("Escape")
            self.type(PASSWORD)
        return until(lambda: not self.locked(), seconds)

    def layers(self) -> list[str]:
        """The namespaces of the layers on the screens (mapped ones: that is all Hyprland lists)."""
        return [x["namespace"] for m in self.json("layers").values() for lv in m["levels"].values() for x in lv]

    def plug(self, name: str) -> None:
        self.ask(f"output create headless {name}")
        until(lambda: any(m["name"] == name for m in self.json("monitors all")), 3)

    def unplug(self, name: str) -> None:
        self.ask(f"output remove {name}")
        until(lambda: not any(m["name"] == name for m in self.json("monitors all")), 3)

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
        """Tracebacks and GTK criticals in what the residents logged (QUIRKS aside)."""
        out = []
        for f in sorted(self.dg.glob("*.log")):
            text = f.read_text(errors="replace")
            out += [f"{f.name}: {m}" for m in re.findall(r"Traceback \(most recent call last\):\n(?:[ \t].*\n)*.*|.*-CRITICAL \*\*.*", text)]
        return [x for x in out if not any(x.startswith(log) and what in x for log, what in QUIRKS)]


class Keyboard:
    """A keyboard on Hyprland's seat (zwp_virtual_keyboard_v1).

    It has the US layout and the kernel's key codes, so binds resolve as for a real one. wtype can't
    do that: it sends a layout of its own, whose first key Hyprland reads as Escape.
    """
    ROWS = {1: ("Escape",), 2: "1234567890-=", 14: ("BackSpace",), 15: ("Tab",), 16: "qwertyuiop[]", 28: ("Return",), 29: ("ctrl",), 30: "asdfghjkl;'`",
            42: ("shift",), 44: "zxcvbnm,./", 56: ("alt",), 57: (" ",), 99: ("Print",), 103: ("Up",), 105: ("Left", "Right"),
            108: ("Down",), 125: ("super",)}
    MODS = {"shift": 1, "ctrl": 4, "alt": 8, "super": 64}

    def __init__(self) -> None:
        self.codes = {k: first + i for first, row in self.ROWS.items() for i, k in enumerate(row)}
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(5)
        self.sock.connect(str(Path(os.environ["XDG_RUNTIME_DIR"]) / os.environ["WAYLAND_DISPLAY"]))
        self.buf, self.last, self.mask = b"", 1, 0
        reg, names = self.new(), {}
        self.send(1, 1, struct.pack("<I", reg))
        for obj, op, a in self.sync():
            if (obj, op) == (reg, 0):
                name, n = struct.unpack_from("<II", a)
                names[a[8:8 + n - 1].decode()] = name

        def bind(iface: str) -> int:
            s = iface.encode() + b"\0"
            obj = self.new()
            self.send(reg, 0, struct.pack("<II", names[iface], len(s)) + s + b"\0" * (-len(s) % 4) + struct.pack("<II", 1, obj))
            return obj
        seat, manager, self.kb = bind("wl_seat"), bind("zwp_virtual_keyboard_manager_v1"), self.new()
        self.send(manager, 0, struct.pack("<II", seat, self.kb))
        keymap = self.keymap()
        fd = os.memfd_create("keymap")
        os.write(fd, keymap + b"\0")
        self.send(self.kb, 0, struct.pack("<II", 1, len(keymap) + 1), fd)
        os.close(fd)
        self.sync()

    @staticmethod
    def keymap() -> bytes:
        """Return the US layout as text, from libxkbcommon."""
        import ctypes
        x = ctypes.CDLL("libxkbcommon.so.0")
        x.xkb_context_new.restype = x.xkb_keymap_new_from_names.restype = ctypes.c_void_p
        x.xkb_keymap_get_as_string.restype = ctypes.c_char_p
        x.xkb_keymap_new_from_names.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int]
        x.xkb_keymap_get_as_string.argtypes = [ctypes.c_void_p, ctypes.c_int]
        names = (ctypes.c_char_p * 5)(b"evdev", b"pc105", b"us", b"", None)
        return x.xkb_keymap_get_as_string(x.xkb_keymap_new_from_names(x.xkb_context_new(0), names, 0), 1)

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

    def key(self, name: str, down: bool) -> None:
        self.send(self.kb, 1, struct.pack("<III", int(time.monotonic() * 1000) & 0xffffffff, self.codes[name], down))
        if name in self.MODS:
            self.mask = self.mask | self.MODS[name] if down else self.mask & ~self.MODS[name]
            self.send(self.kb, 2, struct.pack("<IIII", self.mask, 0, 0, 0))
        self.sync()

    def press(self, combo: str) -> None:
        """"super+Tab", "a", "Return": pressed and let go."""
        *mods, key = combo.split("+") if len(combo) > 1 else [combo]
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
    shutil.copytree(Path(os.environ["XDG_RUNTIME_DIR"]) / "digitalis", SAY / "run", dirs_exist_ok=True,
                    ignore=lambda d, names: [n for n in names if not n.endswith((".log", ".pid", ".off"))])
    os._exit(1 if fails else 0)
