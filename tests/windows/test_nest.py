"""The window widgets on a real Hyprland of their own (nest.py).

What holds the keyboard releases it whatever happens to it, and the placing keys place. Takes about
5 s. Skipped where it can't run.
"""
import os
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time

from nest import REPO, Nest, Unavailable

DG = str(REPO / "config" / "hypr" / "scripts" / "dg.sh")


def layers(n: Nest) -> list[str]:
    return [x["namespace"] for m in (n.ask("layers") or {}).values() for lv in m["levels"].values() for x in lv]


def say(n: Nest, name: str, word: str) -> None:
    with socket.socket(socket.AF_UNIX) as s:
        s.connect(str(n.rundir / f"{name}.sock"))
        s.sendall(word.encode())


def reachable(n: Nest, name: str) -> bool:
    try:
        say(n, name, "?")
        return True
    except OSError:
        return False


def submap(n: Nest, want: str, seconds: float = 5) -> None:
    assert n.wait(lambda: n.raw("submap").strip() == want, seconds), f"submap {n.raw('submap').strip()}, not {want}: {n.tail()}"


def main() -> None:
    with Nest() as n:
        n.screen("A", "1280x800@60,0x0,1")
        n.screen("B", "1280x800@60,1280x0,1")
        # nothing in here writes a core file (XWayland aborts when its compositor goes first)
        limits = open(f"/proc/{n.hypr.pid}/limits").read()
        assert next(x for x in limits.splitlines() if x.startswith("Max core file size")).split()[4:6] == ["0", "0"], limits
        n.start("widgets/common/modal.py", "watch")
        over = n.start("widgets/overview/overview.py")
        n.start("widgets/zones/zones.py")
        for f in ("overview.sock", "zones.sock", "modal.pid"):
            assert n.wait((n.rundir / f).exists, 10), f"no {f}: {n.tail()}"

        # Super+Shift+arrow through the running zones: a window alone takes the half, then fills. (A
        # home with no digitalis in it: the keys' script would have that do the same, and hide a
        # dead socket. Without nc the script can't say it to the socket, so it is said here)
        def key(word: str) -> None:
            if shutil.which("nc"):
                subprocess.run([DG, *word.split()], env={**n.env, "HOME": str(n.dir)}, timeout=5, check=True)
            else:
                say(n, "zones", word)
        n.dispatch("focusmonitor A")
        n.start("tests/windows/win.py")
        w = n.wait(lambda: n.ask("activewindow") or None, 10)
        assert w, f"no window: {n.tail()}"
        key("snap l")
        assert n.wait(lambda: (n.ask("activewindow") or {}).get("size", [0])[0] in range(560, 641), 5), n.ask("activewindow")
        key("snap l")
        assert n.wait(lambda: (n.ask("activewindow") or {}).get("fullscreen") == 1, 5), n.ask("activewindow")

        # a screen unplugged with the focus on it: the keyboard goes to the window now in front
        # The key's last step: the pointer moves along with the window.
        time.sleep(0.3)
        n.dispatch("focusmonitor B")
        n.start("tests/windows/win.py")
        assert n.wait(lambda: (n.ask("activewindow") or {}).get("address") not in (None, w["address"]), 10), n.tail()
        n.unplug("B")
        assert n.wait(lambda: (n.ask("activewindow") or {}).get("address") == w["address"], 3), n.ask("activewindow")
        submap(n, "default")

        # the submap follows the overview, and doesn't outlive one that is killed
        say(n, "overview", "open")
        submap(n, "modal")
        say(n, "overview", "close")
        submap(n, "default")
        say(n, "overview", "open")
        submap(n, "modal")
        over.send_signal(signal.SIGKILL)
        submap(n, "default")

        # one that gets to quitting only once its successor is up leaves that one its socket
        old = n.start("widgets/overview/overview.py")
        assert n.wait(lambda: reachable(n, "overview"), 10), n.tail()
        old.send_signal(signal.SIGSTOP)
        new = n.start("widgets/overview/overview.py")
        assert n.wait(lambda: (n.rundir / "overview.pid").read_text() == str(new.pid) and reachable(n, "overview"), 10), n.tail()
        time.sleep(0.1)
        old.send_signal(signal.SIGTERM)
        old.send_signal(signal.SIGCONT)
        old.wait(5)
        assert reachable(n, "overview"), "the old one took its successor's socket along"
        new.send_signal(signal.SIGTERM)
        new.wait(5)
        assert not (n.rundir / "overview.sock").exists() and not (n.rundir / "overview.pid").exists()


def deep() -> None:
    """Hyprland starts where XDG_RUNTIME_DIR is too long for the path of its socket."""
    kept = os.environ.get("XDG_RUNTIME_DIR")
    with tempfile.TemporaryDirectory(prefix="a-runtime-folder-with-quite-a-long-name-") as d:
        os.environ["XDG_RUNTIME_DIR"] = d
        try:
            with Nest() as n:
                assert n.ask("version"), n.tail()
        finally:
            os.environ.pop("XDG_RUNTIME_DIR") if kept is None else os.environ.update(XDG_RUNTIME_DIR=kept)


if __name__ == "__main__":
    try:
        main()
    except Unavailable as e:
        print(f"skipped: {e}")
        sys.exit(0)
    deep()                                          # not skipped: a nest has just run
