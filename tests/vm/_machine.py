"""An Ubuntu Desktop in a virtual machine, for tests/vm/cases.py: made from Ubuntu's own ISO, driven by keys, seen by pictures.

README.md here says what it needs and what it can't show. A machine reaches the internet and nothing of this computer: its
ssh port, its screen and its controls are on this user's sockets and on 127.0.0.1.
"""
from __future__ import annotations

import contextlib
import functools
import json
import os
import re
import shutil
import socket
import struct
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
HOME = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "digitalis/vm"
ISO_NAME = "ubuntu-26.04.1-desktop-amd64.iso"
ISO_URL = f"https://releases.ubuntu.com/26.04/{ISO_NAME}"
ISO_SHA = "601e30fbf5d97759367c632e2c33630665039b7e2158fd068403da3ccf1bda1f"
ISO = HOME / ISO_NAME
KEY = HOME / "key"
USER = WORD = "demo"                     # the account, and its password: the machine is thrown away
FIRMWARE = Path("/usr/share/OVMF")
SIZE = (1920, 1080)
TOOLS = {"qemu-system-x86_64": "qemu-system-x86", "qemu-img": "qemu-utils", "genisoimage": "genisoimage", "isoinfo": "genisoimage", "ssh": "openssh-client"}


def missing() -> list[str]:
    """Return what has to be done before a machine can be made, as commands or sentences."""
    out = []
    packages = {package for tool, package in TOOLS.items() if not shutil.which(tool)}
    if not (FIRMWARE / "OVMF_CODE_4M.fd").exists():
        packages.add("ovmf")
    if packages:
        out.append(f"sudo apt install {' '.join(sorted(packages))} qemu-system-modules-opengl")
    if not os.access("/dev/kvm", os.R_OK | os.W_OK):
        out.append("KVM can't be used: switch virtualisation on in the firmware, or add yourself to the group kvm.")
    if not ISO.exists() and not (HOME / "ubuntu.qcow2").exists():
        out.append(f"curl -fL --create-dirs -C - -o {ISO} {ISO_URL}      # 6.5 GB; its checksum is compared before it's used")
    if shutil.disk_usage(HOME if HOME.exists() else Path.home()).free < 40 << 30:
        out.append(f"Make room: the machines in {HOME} take up to 40 GB.")
    return out


def until(what: Callable[[], object], seconds: float, every: float = 0.4):
    """Return the first true answer of `what`, or its last one after `seconds`."""
    end = time.monotonic() + seconds
    while True:
        answer = what()
        if answer or time.monotonic() > end:
            return answer
        time.sleep(every)


@functools.cache
def drawing() -> list[str]:
    """Return QEMU's options for the picture: on the integrated GPU if QEMU can, or else by the processor."""
    sys.path.insert(0, str(REPO / "tests/session"))
    from _rig import render_node
    can = "egl-headless" in subprocess.run(["qemu-system-x86_64", "-display", "help"], capture_output=True, text=True).stdout
    with contextlib.suppress(SystemExit):        # no Mesa render node
        if can and (node := render_node()):
            return ["-device", f"virtio-vga-gl,xres={SIZE[0]},yres={SIZE[1]}", "-display", f"egl-headless,rendernode={node}"]
    return ["-device", f"virtio-vga,xres={SIZE[0]},yres={SIZE[1]}", "-display", "none"]


# The environment of a program that the Hyprland session started.
IN_HYPRLAND = ("export XDG_RUNTIME_DIR=/run/user/1000 DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/1000/bus WAYLAND_DISPLAY=wayland-1 XDG_CURRENT_DESKTOP=Hyprland "
               "XDG_SESSION_TYPE=wayland PATH=$HOME/.local/bin:$PATH; export HYPRLAND_INSTANCE_SIGNATURE=$(ls -t /run/user/1000/hypr 2>/dev/null | head -1); ")


class Machine:
    """One machine. Its disk is a layer over the one it was made from, which stays as it is."""

    def __init__(self, name: str, of: str = "ubuntu", memory: str = "4G", bios: bool = False):
        self.name, self.of, self.memory, self.bios = name, of, memory, bios
        self.disk, self.vars = HOME / f"{name}.qcow2", HOME / f"{name}.vars"
        self.run = HOME / "run"
        self.run.mkdir(parents=True, exist_ok=True)
        self.proc: subprocess.Popen | None = None
        self.port = 0

    def __enter__(self) -> Machine:
        self.drop()
        subprocess.run(["qemu-img", "create", "-q", "-f", "qcow2", "-b", str(HOME / f"{self.of}.qcow2"), "-F", "qcow2", str(self.disk)], check=True)
        shutil.copy(HOME / f"{self.of}.vars", self.vars)
        self.start()
        return self

    def __exit__(self, *_: object) -> None:
        self.drop()

    # ───────────────────────────────────────────────────────── power
    def start(self, *more: str, wait: bool = True) -> None:
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        for old in ("qmp", "vnc"):
            (self.run / f"{self.name}.{old}").unlink(missing_ok=True)
        firmware = [] if self.bios else ["-drive", f"if=pflash,format=raw,readonly=on,file={FIRMWARE}/OVMF_CODE_4M.fd", "-drive", f"if=pflash,format=raw,file={self.vars}"]
        log = open(self.run / f"{self.name}.log", "w")
        # Mesa alone: NVIDIA's EGL would wake a card that sleeps.
        env = os.environ | {"__EGL_VENDOR_LIBRARY_FILENAMES": "/usr/share/glvnd/egl_vendor.d/50_mesa.json"}
        cores = str(max(2, min(8, (os.cpu_count() or 4) // 2)))
        self.proc = subprocess.Popen(
            ["nice", "-n", "10", "qemu-system-x86_64", "-name", self.name, "-machine", "q35,accel=kvm", "-cpu", "host", "-smp", cores, "-m", self.memory,
             *firmware, "-drive", f"file={self.disk},if=virtio,cache=unsafe,discard=unmap", *drawing(),
             "-nic", f"user,model=virtio-net-pci,hostfwd=tcp:127.0.0.1:{self.port}-:22", "-device", "virtio-rng-pci", "-device", "qemu-xhci",
             "-device", "usb-tablet", "-device", "usb-kbd", "-audiodev", "none,id=a", "-device", "ich9-intel-hda", "-device", "hda-duplex,audiodev=a",
             "-vnc", f"unix:{self.run / self.name}.vnc", "-qmp", f"unix:{self.run / self.name}.qmp,server,nowait",
             "-serial", f"file:{self.run / self.name}.serial", *more], stdout=log, stderr=log, stdin=subprocess.DEVNULL, env=env)
        if not until(lambda: (self.run / f"{self.name}.qmp").exists() or self.proc.poll() is not None, 20) or self.proc.poll() is not None:
            raise RuntimeError(f"QEMU didn't start: {Path(log.name).read_text()[-600:]}")
        if wait and not self.answers(180):
            raise RuntimeError(f"{self.name} started, and ssh doesn't answer. Its screen: {self.shot('no-ssh')}")

    def answers(self, seconds: float) -> bool:
        def one() -> bool:
            with contextlib.suppress(subprocess.TimeoutExpired):
                return self.ssh("true", 8).returncode == 0
            return False
        return bool(until(one, seconds, 1))

    def off(self) -> None:
        """Switch it off as its menu would, or after half a minute by the plug."""
        if not self.proc or self.proc.poll() is not None:
            return
        with contextlib.suppress(OSError, subprocess.TimeoutExpired):
            self.root("systemctl poweroff", 15)
            self.proc.wait(45)
        self.kill()

    def kill(self) -> None:
        if self.proc and self.proc.poll() is None:
            self.proc.kill()
            self.proc.wait()

    def reboot(self) -> None:
        boot = self.ssh("cat /proc/sys/kernel/random/boot_id").stdout
        with contextlib.suppress(subprocess.TimeoutExpired):
            self.root("systemctl reboot", 15)

        def back() -> bool:
            with contextlib.suppress(subprocess.TimeoutExpired):
                now = self.ssh("cat /proc/sys/kernel/random/boot_id", 8)
                return now.returncode == 0 and now.stdout != boot
            return False
        if not until(back, 240, 1):
            raise RuntimeError(f"{self.name} didn't come back from a restart. Its screen: {self.shot('no-restart')}")

    def drop(self) -> None:
        """Take the plug out and delete the disk."""
        self.kill()
        for x in (self.disk, self.vars):
            x.unlink(missing_ok=True)

    def keep(self, name: str) -> None:
        """Switch it off and keep its disk, for others to start from."""
        self.off()
        for old, new in ((self.disk, HOME / f"{name}.qcow2"), (self.vars, HOME / f"{name}.vars")):
            old.replace(new)

    # ───────────────────────────────────────────────────────── commands
    def line(self, command: str, tty: bool = False) -> list[str]:
        return ["ssh", *(["-tt"] if tty else []), "-q", "-i", str(KEY), "-p", str(self.port), "-F", "none", "-o", "StrictHostKeyChecking=no", "-o", "UserKnownHostsFile=/dev/null",
                "-o", "ConnectTimeout=5", "-o", "IdentitiesOnly=yes", f"{USER}@127.0.0.1", command]

    def ssh(self, command: str, seconds: float = 60) -> subprocess.CompletedProcess[str]:
        return subprocess.run(self.line(command), capture_output=True, text=True, errors="replace", timeout=seconds, stdin=subprocess.DEVNULL)

    def out(self, command: str, seconds: float = 60) -> str:
        return self.ssh(command, seconds).stdout.strip()

    def root(self, command: str, seconds: float = 60) -> subprocess.CompletedProcess[str]:
        return self.ssh(f"echo {WORD} | sudo -S -p '' sh -c {quoted(command)}", seconds)

    def desk(self, command: str, seconds: float = 60) -> str:
        """Run a command with the environment of the Hyprland session, and return what it said."""
        return self.out(IN_HYPRLAND + command, seconds)

    def tty(self, command: str, seconds: float = 900, answers: tuple[tuple[str, str], ...] = ()) -> tuple[int, str, int]:
        """Run it in a terminal, as a person does. Return its exit code, what it said, and how often it asked for the password."""
        import pexpect
        line = self.line(command, tty=True)
        p = pexpect.spawn(line[0], line[1:], encoding="utf-8", codec_errors="replace", timeout=seconds, dimensions=(50, 120))
        said, asked = "", 0
        wanted = [r"[Pp]assword[^\n]*: ?$", *(question for question, _ in answers), pexpect.EOF]
        while (i := p.expect(wanted)) < len(wanted) - 1:
            said += p.before + p.after
            asked += not i
            p.sendline(WORD if not i else answers[i - 1][1])
        p.close()
        return p.exitstatus or 0, plain(said + p.before), asked

    def send(self, file: Path) -> None:
        subprocess.run(["scp", "-q", "-i", str(KEY), "-P", str(self.port), "-F", "none", "-o", "StrictHostKeyChecking=no", "-o", "UserKnownHostsFile=/dev/null", str(file),
                        f"{USER}@127.0.0.1:"], check=True, timeout=300)

    # ───────────────────────────────────────────────────────── hands and eyes
    def qmp(self, *commands: dict) -> None:
        with socket.socket(socket.AF_UNIX) as s:
            s.settimeout(20)
            s.connect(str(self.run / f"{self.name}.qmp"))
            f = s.makefile("rw")
            f.readline()
            for c in ({"execute": "qmp_capabilities"}, *commands):
                f.write(json.dumps(c) + "\n")
                f.flush()
                while "event" in (said := json.loads(f.readline())):
                    pass
                if "error" in said:
                    raise RuntimeError(f"{c}: {said['error']}")

    def key(self, *keys: str) -> None:
        """Press keys by their QEMU names: ret, ctrl-alt-f3, meta_l-slash."""
        for k in keys:
            self.qmp({"execute": "send-key", "arguments": {"keys": [{"type": "qcode", "data": x} for x in k.split("-")], "hold-time": 60}})
            time.sleep(0.12)

    def type(self, text: str) -> None:
        named = {" ": "spc", "\n": "ret", "-": "minus", "/": "slash", ".": "dot", "~": "shift-grave_accent", ",": "comma", "=": "equal", "_": "shift-minus"}
        self.key(*(named.get(c) or (f"shift-{c.lower()}" if c.isupper() else c) for c in text))

    def shot(self, name: str) -> Path:
        """Take a picture of the screen, into the folder of this run's pictures. It comes through VNC: QMP sees nothing that is drawn with OpenGL."""
        from PIL import Image
        to = HOME / "pictures" / f"{self.name}-{name}.png"
        to.parent.mkdir(exist_ok=True)
        with socket.socket(socket.AF_UNIX) as s:
            s.settimeout(20)
            s.connect(str(self.run / f"{self.name}.vnc"))
            f = s.makefile("rwb")

            def say(b: bytes) -> None:
                f.write(b)
                f.flush()
            f.read(12)
            say(b"RFB 003.008\n")
            f.read(f.read(1)[0])
            say(b"\x01")                                        # no password: the socket is this user's
            f.read(4)
            say(b"\x01")
            w, h = struct.unpack(">HH", f.read(4))
            f.read(16)
            f.read(struct.unpack(">I", f.read(4))[0])
            say(struct.pack(">B3xBBBBHHHBBB3x", 0, 32, 24, 0, 1, 255, 255, 255, 16, 8, 0) + struct.pack(">BxHi", 2, 1, 0))
            picture = Image.new("RGB", (w, h))
            for _ in range(2):                                  # the first answer can be the frame before
                say(struct.pack(">BBHHHH", 3, 0, 0, 0, w, h))
                while f.read(1)[0]:                             # 3: the clipboard, before the picture
                    f.read(3)
                    f.read(struct.unpack(">I", f.read(4))[0])
                f.read(1)
                for _ in range(struct.unpack(">H", f.read(2))[0]):
                    x, y, rw, rh, _enc = struct.unpack(">HHHHi", f.read(12))
                    picture.paste(Image.frombuffer("RGB", (rw, rh), f.read(rw * rh * 4), "raw", "BGRX", 0, 1), (x, y))
                time.sleep(0.3)
        picture.save(to)
        return to

    # ───────────────────────────────────────────────────────── the desktop
    def greeter(self, seconds: float = 60) -> bool:
        return bool(until(lambda: "greeter" in self.out("loginctl list-sessions --no-legend | grep seat0"), seconds)) and not time.sleep(3)

    def login(self, session: str = "hyprland") -> bool:
        """Log in at GDM with the keyboard. Return whether the desktop came up. The gear menu's choice is made through AccountsService."""
        self.greeter()
        self.root(f"busctl call org.freedesktop.Accounts /org/freedesktop/Accounts/User1000 org.freedesktop.Accounts.User SetSession s {session}")
        self.key("ret")
        time.sleep(1.5)
        self.type(WORD)
        self.key("ret")
        up = "pgrep -x waybar" if session == "hyprland" else "pgrep -x gnome-shell -u demo"
        return bool(until(lambda: self.out(up), 40))

    def crashes(self) -> list[str]:
        return self.out("ls /var/crash 2>/dev/null | grep crash$").split()


def quoted(text: str) -> str:
    return "'" + text.replace("'", "'\\''") + "'"


def plain(text: str) -> str:
    """Return a terminal's text without its colours, and of a line that was written over only the last state."""
    text = re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", text).replace("\r\n", "\n")
    return "\n".join(line.rsplit("\r", 1)[-1] for line in text.split("\n"))


def make_ubuntu(say: Callable[[str], None]) -> None:
    """Install Ubuntu from its ISO, once: the default desktop, one user, and sshd to reach it by, which the desktop hasn't got."""
    if (HOME / "ubuntu.qcow2").exists():
        return
    say("Comparing the ISO's checksum…")
    if subprocess.run(["sha256sum", str(ISO)], capture_output=True, text=True).stdout[:64] != ISO_SHA:
        raise RuntimeError(f"{ISO} isn't the file that Ubuntu publishes. Delete it and download it again.")
    if not KEY.exists():
        subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "digitalis-vm", "-f", str(KEY)], check=True)
    seed = HOME / "seed"
    seed.mkdir(exist_ok=True)
    hashed = subprocess.run(["openssl", "passwd", "-6", WORD], capture_output=True, text=True, check=True).stdout.strip()
    (seed / "meta-data").write_text("instance-id: digitalis\n")
    (seed / "user-data").write_text(f"""#cloud-config
autoinstall:
  version: 1
  source: {{id: ubuntu-desktop-minimal}}
  locale: en_US.UTF-8
  keyboard: {{layout: us}}
  timezone: Etc/UTC
  identity: {{hostname: ubuntu, realname: Demo, username: {USER}, password: "{hashed}"}}
  ssh: {{install-server: true, allow-pw: false, authorized-keys: ["{KEY.with_suffix('.pub').read_text().strip()}"]}}
  storage: {{layout: {{name: direct}}}}
  shutdown: poweroff
""")
    subprocess.run(["genisoimage", "-quiet", "-output", str(HOME / "seed.iso"), "-volid", "cidata", "-joliet", "-rock", str(seed / "user-data"), str(seed / "meta-data")], check=True)
    for f in ("vmlinuz", "initrd"):
        with open(HOME / f, "wb") as to:
            subprocess.run(["isoinfo", "-R", "-i", str(ISO), "-x", f"/casper/{f}"], stdout=to, check=True)
    m = Machine("installing", memory="6G")
    m.drop()
    subprocess.run(["qemu-img", "create", "-q", "-f", "qcow2", str(m.disk), "60G"], check=True)
    shutil.copy(FIRMWARE / "OVMF_VARS_4M.fd", m.vars)
    say("Installing Ubuntu, about ten minutes. This happens once.")
    m.start("-drive", f"file={ISO},media=cdrom,readonly=on", "-drive", f"file={HOME / 'seed.iso'},media=cdrom,readonly=on", "-kernel", str(HOME / "vmlinuz"),
            "-initrd", str(HOME / "initrd"), "-append", "autoinstall console=ttyS0 ---", wait=False)
    # The desktop's installer ends on a page with a button, whatever `shutdown` says. By then its disk has 5 GB
    # and writes nothing more, for longer than the kernel holds anything back.
    size = 0
    since = begin = time.monotonic()
    while m.proc.poll() is None and (size < 5 << 30 or time.monotonic() - since < 150):
        if time.monotonic() - begin > 3600:
            picture = m.shot("stuck")
            m.kill()
            raise RuntimeError(f"Ubuntu's installer isn't done after an hour. Its screen: {picture}")
        time.sleep(5)
        now = m.disk.stat().st_blocks * 512
        if now - size > 1 << 20:
            since = time.monotonic()
            size = now
    m.kill()
    # The installation above talks to a serial port. A computer's own start has a splash.
    m.start()
    m.root("sed -i 's/^GRUB_CMDLINE_LINUX_DEFAULT=.*/GRUB_CMDLINE_LINUX_DEFAULT=\"quiet splash\"/; s/console=ttyS0//' /etc/default/grub && update-grub", 120)
    m.keep("ubuntu")
