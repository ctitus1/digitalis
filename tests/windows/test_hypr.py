"""widgets/common/hypr.py against a stand-in for Hyprland's sockets that behaves as 0.53's do."""
import contextlib
import errno
import json
import os
import socket
import sys
import tempfile
import threading
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "widgets"))
from common import hypr  # noqa: E402


class Fake:
    """Hyprland's command socket, and an event socket that the test writes to.

    It reads commands as HyprCtl.cpp does: 1023 bytes at a time, until a short piece.
    """

    def __init__(self, folder: Path) -> None:
        self.asked: list[str] = []
        self.said: dict[str, object] = {}        # answers that matter to a test
        self.cmd, self.ev = (socket.socket(socket.AF_UNIX) for _ in range(2))
        self.cmd.bind(str(folder / ".socket.sock"))
        self.ev.bind(str(folder / ".socket2.sock"))
        self.cmd.listen(8)
        self.ev.listen(8)
        threading.Thread(target=self.serve, daemon=True).start()

    def serve(self) -> None:
        while True:
            try:
                c = self.cmd.accept()[0]
            except OSError:
                return
            data = b""
            while piece := c.recv(1023):
                data += piece
                if len(piece) < 1023:
                    break
            if data:
                what = data.decode()
                self.asked.append(what)
                parts = what.removeprefix("[[BATCH]]").split(";")
                try:
                    c.sendall("\n\n\n".join(self.answer(p.strip()) for p in parts).encode())
                except OSError:
                    pass
            c.close()

    def answer(self, q: str) -> str:
        if q == "j/binds":
            return "[]"
        if q.removeprefix("j/") in self.said:
            return json.dumps(self.said[q.removeprefix("j/")])
        if q.lstrip("/").startswith("dispatch"):
            return "ok"
        if q.startswith("j/getoption plugin:"):
            return "no such option"
        return json.dumps({"q": q.removeprefix("j/"), "title": "one\n\n\ntwo"}, indent=4)


def test_requests(f: Fake) -> None:
    for size in (1022, 1023, 1024, 2046, 5000):
        t = time.monotonic()
        assert hypr.request("dispatch " + "x" * (size - 9)) == "ok"
        assert time.monotonic() - t < 0.5, f"{size} bytes: Hyprland would have stood still"
        assert len(f.asked[-1]) == size
    assert [a["q"] for a in hypr.answers("monitors", "clients")] == ["monitors", "clients"]
    assert [a["q"] for a in hypr.ask("dispatch a", "j/clients", "dispatch b")] == ["clients"]
    o = hypr.options("general:gaps_in", "plugin:none:x", "general:gaps_out")
    assert o[0]["q"].endswith("gaps_in") and o[1] == {} and o[2]["q"].endswith("gaps_out"), o


def test_full_house(folder: Path) -> None:
    """Hyprland is busy, and its queue of waiting connections is full.

    A request waits in line for as long as it was given, and isn't refused at once.
    """
    full = socket.socket(socket.AF_UNIX)
    (folder / "full").mkdir()
    full.bind(str(folder / "full/.socket.sock"))
    full.listen(0)
    waiting = socket.socket(socket.AF_UNIX)
    waiting.connect(str(folder / "full/.socket.sock"))
    real, hypr.folder = hypr.folder, lambda: folder / "full"
    try:
        t = time.monotonic()
        assert hypr.get("monitors all", timeout=0.2) is None and 0.15 < time.monotonic() - t < 1

        def serve() -> None:
            time.sleep(0.2)
            full.accept()[0].close()
            # The follower in test_events asks now and then whether anybody is here: gone().
            while True:
                with full.accept()[0] as c:
                    if c.recv(1023):
                        return c.sendall(b"[1]")
        threading.Thread(target=serve, daemon=True).start()
        assert hypr.get("monitors all", timeout=3) == [1]
    finally:
        hypr.folder = real
        waiting.close()
        full.close()


def flags(request: str) -> str:
    """Return the letters that Hyprland takes for flags in a request (getReply in HyprCtl.cpp)."""
    out = ""
    for ch in request if "/" in request else "":
        if ch in "/ ":
            break
        out += ch if ch in "jrac" else ""
    return out


def test_answered(folder: Path) -> None:
    """A key's question outlasts a Hyprland that stands still, until it isn't wanted or Hyprland has ended."""
    (folder / "slow").mkdir()
    cmd = socket.socket(socket.AF_UNIX)
    cmd.bind(str(folder / "slow/.socket.sock"))
    cmd.listen(8)
    real, hypr.folder = hypr.folder, lambda: folder / "slow"
    try:
        def serve() -> None:
            time.sleep(1.2)                              # longer than one request waits
            while True:
                with cmd.accept()[0] as c, contextlib.suppress(OSError):
                    if c.recv(1023):                     # the first has been given up by now
                        c.sendall(b"[1]")
                        return
        threading.Thread(target=serve, daemon=True).start()
        assert hypr.answered("clients") == [[1]]
        end = time.monotonic() + 0.5                     # nobody answers from here on
        assert hypr.answered("clients", wanted=lambda: time.monotonic() < end) is None
        cmd.close()
        (folder / "slow/.socket.sock").unlink()
        assert hypr.answered("clients") is None, "Hyprland has ended"
    finally:
        hypr.folder = real


def test_no_flags_by_chance(f: Fake) -> None:
    """A "/" in a request must not turn the letters before it into flags.

    The r of "setcursor" was read as `hyprctl -r`, which reloads everything and shows a frame twice.
    """
    assert flags("setcursor A/hyprland 24") == "crr", "(the reader here reads as Hyprland does)"
    for q in ("setcursor A/hyprland 24", "keyword decoration:screen_shader /a/b.frag", "dispatch exec cat /a"):
        hypr.request(q)
        assert f.asked[-1] == "/" + q and not flags(f.asked[-1])
    for q in ("j/clients", "/setcursor A/b 24", "setcursor A 24", "reload config-only"):
        hypr.request(q)
        assert f.asked[-1] == q
    hypr.batch("keyword a:b 1", "keyword decoration:screen_shader /a.frag", "dispatch exec [float;size 1 1] cat /a", "j/monitors")
    sent = f.asked[-1].removeprefix("[[BATCH]]")
    assert sent == "keyword a:b 1;/keyword decoration:screen_shader /a.frag;/dispatch exec [float;size 1 1] cat /a;j/monitors", sent
    hypr.request("[[BATCH]]keyword a rgb(1) ; keyword decoration:screen_shader /a.frag")
    assert [flags(q.strip()) for q in f.asked[-1].removeprefix("[[BATCH]]").split(";")] == ["", ""], f.asked[-1]


def test_events(f: Fake) -> None:
    """Lines cut anywhere, a line the reader can't take, and a connection dropped and made again."""
    seen, again = [], []

    def saw(ln: bytes) -> None:
        if ln == b"bad>>":
            raise ValueError("odd")
        seen.append(ln)
    jobs = hypr.Jobs()
    threading.Thread(target=hypr.follow, args=(saw, lambda: again.append(1), "events", jobs), daemon=True, name="follower").start()
    c = f.ev.accept()[0]
    for piece in (b"work", b"spacev2>>3,3\nbad>>\nopen", b"window>>1,2,3,\xc3", b"\xa4\n"):
        c.sendall(piece)
        time.sleep(0.02)
    c.close()
    f.ev.settimeout(2)
    c = f.ev.accept()[0]
    c.sendall(b"after>>\n")
    end = time.monotonic() + 2
    while len(seen) < 3 and time.monotonic() < end:
        time.sleep(0.01)
    assert seen == [b"workspacev2>>3,3", "openwindow>>1,2,3,ä".encode(), b"after>>"], seen
    assert again == [1]
    by, done = [], threading.Event()
    jobs.add(lambda: 1 / 0)
    jobs.add(lambda: (by.append(threading.current_thread().name), done.set()))
    assert done.wait(2) and by == ["follower"], f"a job wakes the thread, also after one that failed: {by}"


def test_busy_is_not_gone(folder: Path) -> None:
    """A Hyprland that stands still accepts nobody once enough are waiting. That isn't an exit.

    One that crashed leaves its socket's file. One that exited leaves nothing.
    """
    os.environ["HYPRLAND_INSTANCE_SIGNATURE"] = "still"
    (folder / "still").mkdir()
    path = folder / "still" / ".socket.sock"
    still = socket.socket(socket.AF_UNIX)
    still.bind(str(path))
    still.listen(0)
    waiting = []
    try:
        while True:
            waiting.append(s := socket.socket(socket.AF_UNIX))
            s.setblocking(False)
            s.connect(str(path))
    except BlockingIOError:
        pass
    assert not hypr.gone()
    real, time.sleep = time.sleep, lambda _s: None
    try:
        for s in (still, *waiting):
            s.close()
        assert hypr.gone()
        path.unlink()
        assert hypr.gone()
    finally:
        time.sleep = real


def test_out_of_descriptors(f: Fake) -> None:
    """A connection drops while this process can't open another socket. Hyprland still runs."""
    seen, real, tries = [], hypr.socket.socket, []

    def none_left(*_a):
        tries.append(1)
        raise OSError(errno.EMFILE, "Too many open files")
    t = threading.Thread(target=hypr.follow, args=(seen.append,), daemon=True)
    t.start()
    c = f.ev.accept()[0]
    hypr.socket.socket = none_left
    try:
        assert hypr.gone() is False
        c.close()
        end = time.monotonic() + 2
        while len(tries) < 6 and t.is_alive() and time.monotonic() < end:
            time.sleep(0.01)
    finally:
        hypr.socket.socket = real
    f.ev.settimeout(0.05)
    conns, end = [], time.monotonic() + 5                # test_events' follower still listens, and may come first
    while not seen and time.monotonic() < end:
        try:
            conns.append(f.ev.accept()[0])
            conns[-1].sendall(b"after>>\n")
        except TimeoutError:
            pass
    assert seen == [b"after>>"], "deaf once descriptors are to be had again"
    for c in conns:
        c.close()


def main() -> None:
    with tempfile.TemporaryDirectory() as t:
        d = Path(t) / "hypr" / "sig"
        d.mkdir(parents=True)
        os.environ.update(XDG_RUNTIME_DIR=t, HYPRLAND_INSTANCE_SIGNATURE="sig")
        f = Fake(d)
        test_requests(f)
        test_no_flags_by_chance(f)
        test_events(f)
        test_out_of_descriptors(f)
        f.cmd.close()
        test_full_house(d.parent)
        test_busy_is_not_gone(d.parent)
        test_answered(d.parent)
    assert hypr.get("clients") is None and hypr.options("a", "b") == [{}, {}]


if __name__ == "__main__":
    main()
