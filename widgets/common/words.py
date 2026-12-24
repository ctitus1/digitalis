"""The one server for the sockets of the widgets: overview, quick, snap, zones and the console.

    words.serve(SOCK, self.command)           calls command(["toggle", "shot"]) on the main loop
    words.serve(SOCK, self.key, worker=True)  calls key() on its own thread, one word at a time

common/protocol.py lists the words of each socket. A client connects and sends one word. The server
closes the connection, then handles the word. For `ping`, and for a word that isn't listed, it
answers with one line of JSON. It waits for no client: one that says nothing is dropped after
SILENT_S, and others are served meanwhile.
"""
from __future__ import annotations

import contextlib
import json
import math
import selectors
import socket
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path

from .keep import keep, report
from .protocol import MESSAGES
from .resident import GLib, fd_add_full
from .runfiles import listen

SILENT_S = 1.0
AGAIN_S = 0.2           # from an accept that failed to the next one
LONGEST = 256           # bytes


class Server:
    """The socket and its clients.

    One thread runs all of it, the main loop's or the worker's own. Only answer() runs on either.
    """

    def __init__(self, path: Path, handler: Callable[[list[str]], object], worker: bool) -> None:
        self.name, self.handler, self.worker = path.stem, handler, worker
        self.known = {w.word for w in MESSAGES[path.name]}
        self.srv = listen(path)
        self.srv.setblocking(False)
        # Its own descriptor is readable while one of its sockets is, so GLib can watch it.
        self.ready = selectors.EpollSelector()
        self.ready.register(self.srv, selectors.EVENT_READ)
        self.clients: dict[socket.socket, float] = {}   # and when each is dropped
        self.accept_at = 0.0                            # 0: accepting now
        self.timer = 0
        if worker:
            threading.Thread(target=self.run, daemon=True, name=f"{self.name}-words").start()
        else:
            fd_add_full(GLib.PRIORITY_HIGH, self.ready.fileno(), GLib.IOCondition.IN, keep(self.turn))

    def run(self) -> None:
        while True:
            try:
                self.step(self.wait())
            except Exception:  # noqa: BLE001 - the next key has to be heard
                report("words")
                time.sleep(AGAIN_S)

    def turn(self, *_source) -> bool:
        """Take what has come, and set a timer for the next client that has to be dropped."""
        try:
            self.step(0)
        finally:
            if self.timer:
                GLib.source_remove(self.timer)
            wait = self.wait()
            self.timer = 0 if wait is None else GLib.timeout_add(math.ceil(wait * 1000), self.late)
        return True

    def late(self) -> bool:
        self.timer = 0
        self.turn()
        return False

    def wait(self) -> float | None:
        """Return the seconds until something is due without a client's doing, or None."""
        due = [*self.clients.values(), *([self.accept_at] if self.accept_at else [])]
        return max(0.0, min(due) - time.monotonic()) if due else None

    def step(self, wait: float | None) -> None:
        for key, _events in self.ready.select(wait):
            if key.fileobj is self.srv:
                self.accept()
            else:
                self.read(key.fileobj)
        now = time.monotonic()
        for c in [c for c, end in self.clients.items() if end <= now]:
            # Its word may have come while another one was handled.
            self.read(c)
            self.drop(c)
        if self.accept_at and self.accept_at <= now:
            self.accept_at = 0.0
            self.ready.register(self.srv, selectors.EVENT_READ)

    def accept(self) -> None:
        try:
            c, _ = self.srv.accept()
        except BlockingIOError:             # the client has left again
            return
        except OSError as e:
            print(f"{self.name}: could not accept a client: {e}", file=sys.stderr, flush=True)
            self.ready.unregister(self.srv)
            self.accept_at = time.monotonic() + AGAIN_S
            return
        c.setblocking(False)
        self.clients[c] = time.monotonic() + SILENT_S
        self.ready.register(c, selectors.EVENT_READ)
        self.read(c)

    def read(self, c: socket.socket) -> None:
        """Handle what a client says, if it has said something."""
        if c not in self.clients:
            return
        try:
            words = c.recv(LONGEST).decode(errors="replace").split()
        except BlockingIOError:
            return
        except OSError:
            words = []
        if not words or words[0] in self.known and words[0] != "ping":
            self.drop(c)
            if words:
                self.handle(words)
            return
        self.forget(c)
        if words[0] == "ping":
            if self.worker:
                # The answer has to say that the main loop runs, and not only this thread.
                GLib.idle_add(self.answer, c, {"ok": True}, priority=GLib.PRIORITY_HIGH)
            else:
                self.answer(c, {"ok": True})
        else:
            print(f"{self.name}: unknown word {words[0]!r}", file=sys.stderr, flush=True)
            self.answer(c, {"error": f"unknown word {words[0]!r}"})

    def handle(self, words: list[str]) -> None:
        try:
            self.handler(words)
        except Exception:  # noqa: BLE001 - whatever a word did, the next one is heard
            report(words[0])

    def forget(self, c: socket.socket) -> None:
        if self.clients.pop(c, None) is not None:
            self.ready.unregister(c)

    def drop(self, c: socket.socket) -> None:
        self.forget(c)
        c.close()

    @staticmethod
    def answer(c: socket.socket, reply: dict) -> None:
        with contextlib.suppress(OSError), c:
            c.send(json.dumps(reply).encode() + b"\n")


def serve(path: Path, handler: Callable[[list[str]], object], worker: bool = False) -> Server:
    """Listen at RUN/NAME.sock for the words in protocol.py. Call this after write_pid()."""
    return Server(path, handler, worker)
