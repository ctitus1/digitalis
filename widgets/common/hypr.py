"""Requests to Hyprland, and its events: the socket that `hyprctl` uses and the event socket.

    hypr.request("dispatch workspace 3")          the answer as text, or OSError
    hypr.get("clients")                           a JSON answer, or None
    hypr.ask("j/monitors", "dispatch ...")        several in one round trip: the JSON answers
    hypr.answers("monitors", "clients")           the same: all of them, or an exception
    hypr.answered("monitors", wanted=...)         the same for a key: once Hyprland answers, however busy it is
    hypr.options("general:gaps_in", ...)          options, as `getoption` gives them
    hypr.follow(saw)                              saw(line) for each event, on a thread, for good

Standard library only, and nothing that is slow to import: the scripts of keys load this.
Hyprland answers on its main thread, so a request that goes wrong stops the whole desktop.
docs/develop/windows.md#talk-to-hyprland has its limits.
"""
from __future__ import annotations

import contextlib
import json
import os
import queue
import select
import socket
import sys
import time
from collections.abc import Callable
from pathlib import Path


def folder() -> Path:
    """Return the folder with the sockets of the Hyprland that this process belongs to."""
    return (Path(os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")) / "hypr"
            / os.environ.get("HYPRLAND_INSTANCE_SIGNATURE", ""))


# ── the command socket ───────────────────────────────────────────────────────────────────────
def _no_flags(command: str) -> str:
    """Return the request, or each one of a batch, so that Hyprland reads no flags in it."""
    # WORKAROUND(hyprland 0.53, docs/develop/windows.md#talk-to-hyprland): Hyprland takes letters
    # before the first "/" for flags, also in "setcursor NAME/hyprland" (HyprCtl.cpp, getReply).
    # The "r" in it reloads everything and sets the screen's mode again. A "/" in front means "no
    # flags", as in hyprctl's own requests.
    if "/" not in command:
        return command
    if command.startswith("[[BATCH]]"):
        parts, depth, start = [], 0, len("[[BATCH]]")
        # Hyprland reads a ";" within [] as part of a request.
        for i, ch in enumerate(command):
            if i >= start and ch in "[];":
                depth += (ch == "[") - (ch == "]")
                if ch == ";" and depth == 0:
                    parts.append(command[start:i])
                    start = i + 1
        return "[[BATCH]]" + ";".join(map(_no_flags, [*parts, command[start:]]))
    said = command.lstrip()
    return command if "/" in said.split(" ", 1)[0] or "/" not in said else "/" + said


def _connect(s: socket.socket, end: float) -> None:
    """Connect to the command socket, by the time `end` (time.monotonic).

    Hyprland lets ten connections wait. While it is busy, as when it sets a mode, it refuses more at
    once with EAGAIN, whatever the timeout. So try again.
    """
    while True:
        try:
            return s.connect(str(folder() / ".socket.sock"))
        except BlockingIOError:
            if time.monotonic() >= end:
                raise
            time.sleep(0.005)


def request(command: str, timeout: float = 1.0) -> str:
    """Send one request and return the answer. `timeout` is for the whole answer, in seconds."""
    end = time.monotonic() + timeout
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
        s.settimeout(timeout)
        _connect(s, end)
        s.sendall(_no_flags(command).encode())
        # WORKAROUND(hyprland 0.53, docs/develop/windows.md#talk-to-hyprland): Hyprland waits for
        # more after a request of exactly 1,023 or 2,046 bytes, and the desktop stands still. It
        # reads pieces of 1,023 until one is shorter (HyprCtl.cpp, hyprCtlFDTick). Closing the
        # sending side ends the read.
        s.shutdown(socket.SHUT_WR)
        out = b""
        while True:
            s.settimeout(max(0.01, end - time.monotonic()))
            chunk = s.recv(65536)
            if not chunk:
                break
            out += chunk
    return out.decode(errors="replace")


def get(what: str, timeout: float = 1.0):
    """Return the answer of `hyprctl -j WHAT`, or None if there is none."""
    try:
        return json.loads(request("j/" + what, timeout))
    except (OSError, ValueError):
        return None


def batch(*commands: str, timeout: float = 1.0) -> list[str]:
    """Send several requests in one round trip, and return their answers in order.

    Hyprland does all of them before it draws again. It puts two blank lines between the answers,
    and JSON has none inside.
    """
    return request("[[BATCH]]" + ";".join(commands), timeout).split("\n\n\n")


def ask(*commands: str, timeout: float = 1.0) -> list:
    """Send one batch and return the JSON answers in order. An "ok" or a broken one is left out."""
    out = []
    for part in batch(*commands, timeout=timeout):
        part = part.strip()
        if part[:1] in ("[", "{"):
            try:
                out.append(json.loads(part))
            except ValueError:
                pass
    return out


def answers(*what: str, timeout: float = 1.0) -> list:
    """Return one `hyprctl -j` answer for each of `what`, from one round trip, so that they agree.

    OSError or ValueError means that one of them is missing.
    """
    got = [json.loads(part) for part in batch(*(f"j/{w}" for w in what), timeout=timeout)]
    if len(got) != len(what):
        raise ValueError(f"{len(got)} answers to {len(what)} requests")
    return got


def answered(*what: str, wanted: Callable[[], bool] = lambda: True) -> list | None:
    """Return what answers() does, once Hyprland gives it. Call it on a worker.

    For what a key opens. On a busy GPU, Hyprland can stand still for longer than the timeout of a
    request, and a key that takes no answer for "nothing there" opens nothing.

    Returns None once wanted() is false, if this Hyprland has ended, or for an answer that
    can't be read.
    """
    while wanted():
        try:
            return answers(*what)
        except OSError:
            if gone():
                return None
            time.sleep(0.05)
        except ValueError as e:
            print(f"hyprland: {', '.join(what)}: {e!r}", file=sys.stderr, flush=True)
            return None
    return None


def dark(mons: list[dict]) -> bool:
    """Return whether every screen is off. Without screens, or an answer, nothing is said to be."""
    return isinstance(mons, list) and bool(mons) and all(not m.get("dpmsStatus", True) for m in mons)


def options(*names: str, timeout: float = 1.0) -> list[dict]:
    """Return options as `getoption` gives them, such as {"int": 4}, in one round trip.

    {} stands for an option that couldn't be read, such as one of a plugin that isn't loaded.
    """
    try:
        parts = batch(*(f"j/getoption {n}" for n in names), timeout=timeout)
    except OSError:
        parts = []
    out = []
    for part in parts[:len(names)]:
        try:
            o = json.loads(part)
        except ValueError:
            o = {}
        out.append(o if isinstance(o, dict) else {})
    return out + [{}] * (len(names) - len(out))


def gone() -> bool:
    """Return whether the Hyprland that this process was started for has ended.

    It has if nobody listens at its command socket, or the socket is gone. No other failure counts:
    a busy Hyprland refuses connections (EAGAIN), and this process can be out of descriptors.
    A caller that took a busy one for gone could end the session with unsaved work.
    """
    for _ in range(3):
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
                s.settimeout(2)
                s.connect(str(folder() / ".socket.sock"))
            return False
        except (FileNotFoundError, ConnectionRefusedError):
            time.sleep(0.5)
        except OSError:
            return False
    return True


# ── the event socket ─────────────────────────────────────────────────────────────────────────
class Events:
    """One connection to the event socket, read in whole lines. OSError if it fails or ends."""

    def __init__(self) -> None:
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            self.sock.connect(str(folder() / ".socket2.sock"))
        except OSError:
            self.sock.close()
            raise
        self.buf = b""

    def lines(self, timeout: float | None = None, also: tuple = ()) -> list[bytes]:
        """Wait for the next burst of events, and return its lines.

        [] means that the time is up, that only part of a line came, or that `also` has something.

        Args:
            timeout: Seconds to wait. None waits until something comes.
            also: File descriptors that end the wait when they are readable.
        """
        if (timeout is not None or also) and self.sock not in select.select(
                [self.sock, *also], [], [], None if timeout is None else max(0.0, timeout))[0]:
            return []
        chunk = self.sock.recv(65536)
        if not chunk:
            raise ConnectionResetError("Hyprland closed the event socket")
        *lines, self.buf = (self.buf + chunk).split(b"\n")
        return lines

    def stop(self) -> None:
        """End a wait in lines() from another thread. That one gets an OSError."""
        try:
            self.sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass

    def close(self) -> None:
        self.sock.close()


class Jobs:
    """Work that other threads hand to the one in follow(), so that what it keeps needs no lock."""

    def __init__(self) -> None:
        self.todo: queue.SimpleQueue = queue.SimpleQueue()
        self.bell = os.eventfd(0, os.EFD_NONBLOCK | os.EFD_CLOEXEC)

    def add(self, fn: Callable[[], object]) -> None:
        self.todo.put(fn)
        os.eventfd_write(self.bell, 1)

    def run(self, name: str) -> None:
        with contextlib.suppress(BlockingIOError):
            os.eventfd_read(self.bell)
        while not self.todo.empty():
            _safely(name, self.todo.get())


def follow(saw, again=None, name: str = "events", jobs: Jobs | None = None) -> None:
    """Call saw(line) for every event while that Hyprland runs. This is the whole work of a thread.

    It also does the `jobs`, before the events that came meanwhile.

    Hyprland never waits for a reader, and drops one that falls behind by its socket's buffer and
    64 events (EventManager.cpp, postEvent). So a connection that ends is made again. Then again()
    is called, because the events in between are lost. An error in saw() is logged.
    """
    dropped, pause = False, 0.1
    while True:
        try:
            ev = Events()
        except OSError:
            if gone():
                return
            time.sleep(pause)
            pause = min(2.0, pause * 2)
            continue
        try:
            if dropped and again is not None:
                _safely(name, again)
            while True:
                lines = ev.lines(also=(jobs.bell,) if jobs else ())
                if jobs:
                    jobs.run(name)
                for ln in lines:
                    _safely(name, saw, ln)
                pause = 0.1
        except OSError:
            dropped = True
        finally:
            ev.close()
        time.sleep(pause)


def _safely(name: str, fn, *args) -> None:
    try:
        fn(*args)
    except Exception as e:  # noqa: BLE001 - an odd line: go on listening
        print(f"{name}: {args[0][:80] if args else 'again'}: {e!r}", file=sys.stderr, flush=True)
