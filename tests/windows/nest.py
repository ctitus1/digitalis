"""A Hyprland of its own for tests: the real compositor with this repo's config, on made-up screens.

It doesn't touch the session: no window on it, no key or click to it, and no GPU but the one of the
screens. It has a runtime folder and a session bus of its own.

    with Nest() as n:                      # raises Unavailable where it can't run (the test skips)
        n.screen("A", "1920x1080@60,0x0,1")
        p = n.start("widgets/overview/overview.py")
        n.ask("monitors"); n.dispatch("workspace 3"); n.wait(lambda: ..., 2)

Hyprland takes headless screens only once it has started on a seat, which the session has, or inside
another Wayland compositor. Host is a minimal one: it says which GPU to draw with and answers
nothing else. So the "window" that Hyprland asks it for never appears and draws nothing.
"""
from __future__ import annotations

import array
import ctypes
import json
import os
import re
import resource
import shutil
import signal
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "widgets"))


_libc = ctypes.CDLL(None)


def _end_with_parent() -> None:
    """End this child with its parent, so that a killed test takes its compositor along.

    It also turns core files off. XWayland aborts when its compositor ends first, and would leave 95
    MB in the working folder.
    """
    _libc.prctl(1, signal.SIGTERM)                            # PR_SET_PDEATHSIG
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))


class Unavailable(Exception):
    """No Hyprland, or no GPU to draw with: nothing to test on."""


def _string(s: str) -> bytes:
    b = s.encode() + b"\0"
    return struct.pack("<I", len(b)) + b + b"\0" * (-len(b) % 4)


def render_node() -> Path:
    """The render node of the GPU the screens are on (the one the firmware booted on)."""
    nodes = sorted(Path("/sys/class/drm").glob("renderD*"))
    for n in nodes:
        try:
            if (n / "device" / "boot_vga").read_text().strip() == "1":
                return Path("/dev/dri") / n.name
        except OSError:
            continue
    if len(nodes) == 1:
        return Path("/dev/dri") / nodes[0].name
    raise Unavailable("no GPU to draw with")


def short_folder(base: Path) -> Path:
    """Make a private folder for a nest: in `base`, or in /tmp if a socket's path wouldn't fit there.

    The kernel takes 107 characters. Hyprland's own part of them is 82, and /nPID up to 9.
    """
    if len(os.fsencode(base)) > 107 - 82 - 9 or not os.access(base, os.W_OK):
        return Path(tempfile.mkdtemp(prefix="n", dir="/tmp"))
    folder = base / f"n{os.getpid() % 10**7}"
    folder.mkdir(mode=0o700)
    return folder


class Host(threading.Thread):
    """The compositor Hyprland starts inside (see the top)."""
    GLOBALS = (("wl_compositor", 6), ("wl_shm", 1), ("wl_seat", 9), ("xdg_wm_base", 6), ("zwp_linux_dmabuf_v1", 4))
    FORMATS = (b"XR24", b"AR24", b"XB24", b"AB24")

    def __init__(self, path: Path, node: Path) -> None:
        super().__init__(daemon=True, name="nest-host")
        self.dev = os.stat(node).st_rdev
        self.srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM | socket.SOCK_CLOEXEC)
        self.srv.bind(str(path))
        self.srv.listen(1)

    def run(self) -> None:
        try:
            self.conn = self.srv.accept()[0]
            self.kind: dict[int, str] = {1: "wl_display"}
            buf = b""
            while True:
                data, anc, _f, _a = self.conn.recvmsg(1 << 16, socket.CMSG_SPACE(32 * 4))
                if not data:
                    return
                for level, typ, c in anc:
                    if level == socket.SOL_SOCKET and typ == socket.SCM_RIGHTS:
                        for fd in array.array("i", c[:len(c) - len(c) % 4]):
                            os.close(fd)
                buf += data
                while len(buf) >= 8:
                    obj, so = struct.unpack_from("<II", buf)
                    if len(buf) < so >> 16:
                        break
                    self.request(obj, so & 0xFFFF, buf[8:so >> 16])
                    buf = buf[so >> 16:]
        except OSError:
            pass                                              # Hyprland (or the test) has ended

    def event(self, obj: int, op: int, body: bytes = b"", fd: int | None = None) -> None:
        msg = struct.pack("<II", obj, (8 + len(body)) << 16 | op) + body
        self.conn.sendmsg([msg], [(socket.SOL_SOCKET, socket.SCM_RIGHTS, array.array("i", [fd]))] if fd is not None else [])

    def request(self, obj: int, op: int, p: bytes) -> None:
        kind = self.kind.get(obj)
        if kind == "wl_display":
            new = struct.unpack_from("<I", p)[0]
            if op == 0:                                       # sync
                self.event(new, 0, struct.pack("<I", 0))
                self.event(1, 1, struct.pack("<I", new))
            else:                                             # get_registry
                self.kind[new] = "wl_registry"
                for i, (name, ver) in enumerate(self.GLOBALS, 1):
                    self.event(new, 0, struct.pack("<I", i) + _string(name) + struct.pack("<I", ver))
        elif kind == "wl_registry":                           # bind(name, interface, version, id)
            n = struct.unpack_from("<I", p, 4)[0]
            new = struct.unpack_from("<I", p, 8 + n + (-n % 4) + 4)[0]
            self.kind[new] = p[8:8 + n - 1].decode()
            if self.kind[new] == "wl_seat":
                self.event(new, 0, struct.pack("<I", 0))      # no keyboard, no pointer: tests bring virtual ones
        elif kind == "zwp_linux_dmabuf_v1" and op == 2:       # get_default_feedback
            new = struct.unpack_from("<I", p)[0]
            table = b"".join(struct.pack("<4sIQ", f, 0, m) for f in self.FORMATS for m in (0, 0x00FFFFFFFFFFFFFF))
            fd = os.memfd_create("nest-formats", os.MFD_CLOEXEC)
            try:
                os.write(fd, table)
                self.event(new, 1, struct.pack("<I", len(table)), fd)
            finally:
                os.close(fd)
            dev = struct.pack("<IQ", 8, self.dev)
            idx = struct.pack(f"<I{len(table) // 16}H", len(table) // 8, *range(len(table) // 16))
            self.event(new, 2, dev)                           # main_device, then one tranche of it all
            self.event(new, 4, dev)
            self.event(new, 6, struct.pack("<I", 0))
            self.event(new, 5, idx + b"\0" * (-len(idx) % 4))
            self.event(new, 3)
            self.event(new, 0)


class Nest:
    def __init__(self, config: str | None = None, plugins: bool = True, keep: bool = False) -> None:
        """config: lines for the end of the config (they win).

        plugins: load the title bars, if installed.
        """
        self.extra, self.plugins, self.keep = config or "", plugins, keep
        self.procs: list[subprocess.Popen] = []
        self.dir: Path | None = None

    # ── up and down ───────────────────────────────────────────────────────────────────────────
    def __enter__(self) -> "Nest":
        if not shutil.which("Hyprland") or not shutil.which("dbus-daemon"):
            raise Unavailable("no Hyprland here")
        node = render_node()
        self.dir = short_folder(Path(os.environ.get("XDG_RUNTIME_DIR") or tempfile.gettempdir()))
        try:
            self._start(node)
        except BaseException:
            self.__exit__()
            raise
        return self

    def _start(self, node: Path) -> None:
        d = self.dir
        self.conf = d / "conf"
        cur = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "digitalis"
        (self.conf / "digitalis").mkdir(parents=True)
        if (cur / "current").is_dir():
            # copies: what a test makes `digitalis` write stays in here
            shutil.copytree(cur / "current", self.conf / "digitalis" / "current", symlinks=True)
            if (cur / "state.json").exists():
                shutil.copy(cur / "state.json", self.conf / "digitalis" / "state.json")
        # Captures go in here too, not in the user's Pictures.
        (self.conf / "user-dirs.dirs").write_text(f'XDG_PICTURES_DIR="{d}/pictures"\nXDG_VIDEOS_DIR="{d}/videos"\n')
        env = {k: v for k, v in os.environ.items()
               if not re.match(r"HYPRLAND_|AQ_|WAYLAND_|DISPLAY$|DBUS_|XDG_SESSION|XDG_ACTIVATION|GDK_|HL_|LD_PRELOAD", k)}
        env.update(XDG_RUNTIME_DIR=str(d), XDG_CONFIG_HOME=str(self.conf), XDG_CACHE_HOME=str(d / "cache"),
                   DBUS_SESSION_BUS_ADDRESS=f"unix:path={d}/bus", GSETTINGS_BACKEND="memory", GTK_A11Y="none",
                   NO_AT_BRIDGE="1", LIBSEAT_BACKEND="seatd", SEATD_SOCK=str(d / "no-seat"),
                   HYPRLAND_NO_SD_VARS="1", HYPRLAND_NO_SD_NOTIFY="1", HYPRLAND_NO_CRASHREPORTER="1", HYPRLAND_NO_RT="1",
                   DIGITALIS_REPO=str(REPO), XDG_CURRENT_DESKTOP="Hyprland", XDG_SESSION_TYPE="wayland", GDK_BACKEND="wayland", GDK_DISABLE="vulkan",
                   GSK_RENDERER="gl", VK_LOADER_DRIVERS_DISABLE="*nvidia*")
        # Hyprland lists the PCI devices for its log as it starts, which wakes a sleeping GPU (3 s)
        (d / "bin").mkdir()
        (d / "bin" / "lspci").symlink_to("/bin/true")
        env["PATH"] = f"{d}/bin:" + env.get("PATH", os.defpath)
        egl = cur / "current" / "egl"
        if egl.is_dir():
            env["__EGL_VENDOR_LIBRARY_DIRS"] = str(egl)      # the screens' GPU only: another isn't woken
        self.log = open(d / "log", "wb")
        # A bus that starts no services, so that no portal or gvfs of the test is left behind.
        (d / "bus.conf").write_text(
            '<!DOCTYPE busconfig PUBLIC "-//freedesktop//DTD D-Bus Bus Configuration 1.0//EN" '
            '"http://www.freedesktop.org/standards/dbus/1.0/busconfig.dtd"><busconfig><type>session</type>'
            f'<listen>unix:path={d}/bus</listen><policy context="default"><allow send_destination="*" eavesdrop="true"/>'
            '<allow eavesdrop="true"/><allow own="*"/></policy></busconfig>')
        self._run(["dbus-daemon", f"--config-file={d}/bus.conf", "--nofork", "--nopidfile"], env)
        Host(d / "host", node).start()
        # a copy: the installed one may carry a file capability (cap_sys_nice), and then the
        # libraries ignore the variables that keep it off the other GPU
        exe = shutil.copyfile(shutil.which("Hyprland"), d / "Hyprland")
        os.chmod(exe, 0o700)
        self.hypr = self._run([str(exe), "-c", str(self._config())], {**env, "WAYLAND_DISPLAY": str(d / "host")})
        self.env = env
        if not self.wait(lambda: next((d / "hypr").glob("*/.socket2.sock"), None), 10):
            raise Unavailable(f"Hyprland didn't start: {self.tail().strip() or 'it said nothing'}")
        self.sig = next((d / "hypr").glob("*/.socket2.sock")).parent
        env["HYPRLAND_INSTANCE_SIGNATURE"] = self.sig.name
        sock = self.wait(lambda: next((s for s in d.glob("wayland-*") if s.suffix != ".lock"), None), 5)
        env["WAYLAND_DISPLAY"] = sock.name if sock else "wayland-1"
        if not self.wait(lambda: self.ask("version"), 5):
            raise Unavailable(f"Hyprland doesn't answer: {self.tail()}")
        self.dispatch(f"exec printenv DISPLAY > {d}/display")   # XWayland's, which Hyprland alone knows
        if self.wait(lambda: (d / "display").exists() and (d / "display").read_text().strip(), 2):
            env["DISPLAY"] = (d / "display").read_text().strip()

    def __exit__(self, *_a) -> None:
        for p in reversed(self.procs):
            if p.poll() is None:
                p.terminate()
                try:
                    p.wait(3)
                except subprocess.TimeoutExpired:
                    p.kill()
                    p.wait()
        if self.dir is not None and not self.keep:
            shutil.rmtree(self.dir, ignore_errors=True)

    def _run(self, cmd: list[str], env: dict, fds: tuple = ()) -> subprocess.Popen:
        p = subprocess.Popen(cmd, env=env, stdin=subprocess.DEVNULL, stdout=self.log, stderr=self.log,
                             start_new_session=True, preexec_fn=_end_with_parent, pass_fds=fds)
        self.procs.append(p)
        return p

    def _config(self) -> Path:
        """Return the repo's config. It starts nothing and leaves out this machine's overrides.

        The scripts in it are this repo's.
        """
        out, home = self.dir / "hypr.conf", str(Path.home())
        text = []
        src = REPO / "config" / "hypr"
        for line in (src / "hyprland.conf").read_text().splitlines():
            s = line.strip()
            if s.startswith("exec-once") or s.endswith(("local.conf", "display.conf", "env.conf")):
                continue
            if s.endswith("plugins.conf") and not self.plugins:
                continue
            m = re.match(r"source = ~/\.config/hypr/(rules|binds|scripts/guard)\.conf", s)
            text += (src / f"{m[1]}.conf").read_text().splitlines() if m else \
                [line] if not s.startswith("source") or Path(s.split("=", 1)[1].strip().replace("~", home, 1)).exists() else []
        text = "\n".join(text).replace("~/.config/hypr/scripts", str(src / "scripts"))
        out.write_text(text + "\nmonitor = WAYLAND-1, disable\n" + self.extra + "\n")
        return out

    def tail(self) -> str:
        return (self.dir / "log").read_text(errors="replace")[-600:]

    def followed(self) -> bool:
        """Return whether a program is connected to the event socket. What happens before that, it never hears of."""
        sock = f"{self.env['HYPRLAND_INSTANCE_SIGNATURE']}/.socket2.sock"
        return any(ln.endswith(sock) and ln.split()[5] == "03" for ln in Path("/proc/net/unix").read_text().splitlines())

    # ── talking to it ─────────────────────────────────────────────────────────────────────────
    def raw(self, what: str) -> str:
        with socket.socket(socket.AF_UNIX) as s:
            s.settimeout(3)
            end = time.monotonic() + 3
            while True:
                try:
                    s.connect(str(self.sig / ".socket.sock"))
                    break
                except BlockingIOError:                      # a busy Hyprland has a full queue, as in common/hypr.py
                    if time.monotonic() > end:
                        raise
                    time.sleep(0.005)
            s.sendall(what.encode())
            out = b""
            while c := s.recv(65536):
                out += c
        return out.decode(errors="replace")

    def ask(self, what: str):
        try:
            return json.loads(self.raw("j/" + what))
        except (OSError, ValueError):
            return None

    def dispatch(self, what: str) -> str:
        return self.raw("dispatch " + what)

    def screen(self, name: str, rule: str = "1920x1080@60,auto,1") -> None:
        self.raw(f"keyword monitor {name},{rule}")
        self.raw(f"output create headless {name}")
        if not self.wait(lambda: any(m["name"] == name for m in self.ask("monitors") or []), 3):
            raise Unavailable(f"no screen {name}: {self.tail()}")

    def unplug(self, name: str) -> None:
        self.raw(f"output remove {name}")

    def start(self, script: str, *args: str, env: dict | None = None) -> subprocess.Popen:
        """One of the repo's programs, with this compositor's environment."""
        return self._run([sys.executable, str(REPO / script), *args], {**self.env, **(env or {})})

    def lock(self) -> subprocess.Popen:
        """Lock the session in here until the locker gets SIGTERM.

        The locker refuses any display that it finds by itself (locker.py), so it is handed a
        connection to this one. Return once it says that it holds the lock. If it is ended sooner,
        it has no lock to release.
        """
        held = self.dir / f"held{len(self.procs)}"
        with socket.socket(socket.AF_UNIX) as s:
            s.connect(str(self.dir / self.env["WAYLAND_DISPLAY"]))
            env = {k: v for k, v in self.env.items() if k not in ("WAYLAND_DISPLAY", "DISPLAY")}
            p = self._run([sys.executable, str(REPO / "tests/windows/locker.py"), str(held)], {**env, "WAYLAND_SOCKET": str(s.fileno())},
                          (s.fileno(),))
        if not self.wait(held.exists, 20):
            raise AssertionError(f"no lock: {self.tail()}")
        return p

    def run(self, *cmd: str) -> subprocess.Popen:
        return self._run(list(cmd), self.env)

    @property
    def rundir(self) -> Path:
        return self.dir / "digitalis"

    @staticmethod
    def wait(cond, seconds: float, step: float = 0.01):
        """cond()'s first true answer, asked every step; its last one when the time is up."""
        end = time.monotonic() + seconds
        while True:
            got = cond()
            if got or time.monotonic() >= end:
                return got
            time.sleep(step)


if __name__ == "__main__":                      # by hand: a nest with one screen until Ctrl+C
    with Nest(keep=True) as nest:
        nest.screen("A", "2560x1600@60,0x0,1.25")
        print("export " + " ".join(f"{k}={nest.env[k]}" for k in (
            "XDG_RUNTIME_DIR", "WAYLAND_DISPLAY", "HYPRLAND_INSTANCE_SIGNATURE", "DBUS_SESSION_BUS_ADDRESS",
            "XDG_CONFIG_HOME", "__EGL_VENDOR_LIBRARY_DIRS") if k in nest.env), flush=True)
        signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
        try:
            nest.hypr.wait()
        except KeyboardInterrupt:
            pass
