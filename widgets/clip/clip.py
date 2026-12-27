#!/usr/bin/python3
"""digitalis-clip: keep what is copied, in the history and on the clipboard.

A Wayland program hands a copy over only when it is pasted, so what it copied would go when it
ends. This reads each copy at once. cliphist gets it for the history (Super+V), and if the
clipboard is empty once the program has ended, wl-copy offers it again.

What is marked as secret is neither read nor kept, and what a program takes off the clipboard
stays off: password managers do that.

`digitalis session` starts it, `digitalis clip [restart|stop]` controls it, SIGTERM ends it. It has
no window, and sleeps until something is copied. Log: $XDG_RUNTIME_DIR/digitalis/clip.log, which
never says what was copied.
"""
from __future__ import annotations

import contextlib
import os
import re
import select
import signal
import struct
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # widgets/: common
from common import env, hypr, runfiles  # noqa: E402
from common.wayland import Client, string  # noqa: E402

# KDE's clipboard began with this mark. KeePassXC, Firefox and others give it to a password.
SECRET = "x-kde-passwordManagerHint"
MANAGERS = ("zwlr_data_control_manager_v1", "ext_data_control_manager_v1")
TEXT = ("text/plain;charset=utf-8", "UTF8_STRING", "text/plain", "STRING", "TEXT")
ENTRIES = 500                       # docs/reference/files.md says so too
PICTURES = 250                      # MB of them, at most, in the history: there too
MOST = 64 << 20                     # bytes of one copy. More than that goes with its program
# What wl-copy offers for text. It stays by itself until its text is replaced or cleared.
WL_COPY = ["text/plain", "text/plain;charset=utf-8", "TEXT", "STRING", "UTF8_STRING"]
# WORKAROUND(hyprland 0.53): no event comes when a program ends or empties the clipboard, so ask. This many s after the end of
# the program, because Hyprland hears of that a moment later …
ASK_AFTER = (0.1, 0.5, 2.0)
# … and this often while it runs: what it took off the clipboard mustn't come back when it ends.
LOOK_S = 30.0


def log(msg: str) -> None:
    print(f"{time.strftime('%H:%M:%S')} {msg}", file=sys.stderr, flush=True)


def best(kinds: list[str]) -> str | None:
    """Return the type to keep: text if there is any, as one can paste that anywhere, or else a picture."""
    images = [k for k in kinds if k.startswith("image/")]
    return next((k for k in (*TEXT, "image/png", *images, *(k for k in kinds if k.startswith("text/"))) if k in kinds), None)


def front() -> int | None:
    """Return a pidfd of the program whose window has the focus: the one that has just copied."""
    try:
        return os.pidfd_open(int(hypr.get("activewindow")["pid"]))
    except (OSError, ValueError, KeyError, TypeError):
        return None


class Keeper:
    def __init__(self) -> None:
        self.wl = Client(timeout=20.0)               # Hyprland can be busy at login
        self.offers: dict[int, list[str]] = {}       # what is offered -> its types
        self.kind, self.data = "", b""               # the last copy, once it is read. b"": nothing to give back
        self.pipe: int | None = None                 # it is being read from here
        self.source: int | None = None               # front() when it came, until that ends
        self.kinds: list[str] = []                   # all types of the last copy
        self.given = b""                             # offered again by give_back()
        self.asks: list[float] = []                  # when to ask what is on the clipboard
        self.missed = False                          # the last answer was "nothing", and the program runs
        if not (name := next((m for m in MANAGERS if m in self.wl.globals), None)):
            raise OSError("the compositor doesn't show the clipboard to other programs")
        self.manager, self.seat = self.wl.bind(name, 1), self.wl.bind("wl_seat", 1)
        self.device, self.asked = 0, False
        self.ask()

    def ask(self) -> None:
        """Take a new data device in place of the last one: it begins with what is on the clipboard now."""
        if self.device:
            self.wl.handlers.pop(self.device)
            self.wl.send(self.device, 1)             # destroy
        self.device, self.asked = self.wl.new(self.on_device), True
        self.wl.send(self.manager, 1, struct.pack("<II", self.device, self.seat))      # get_data_device

    # ── from the compositor
    def on_device(self, op: int, p: bytes) -> None:
        offer = struct.unpack_from("<I", p)[0] if p else 0
        if op == 0:                                  # data_offer(new id): its types follow
            self.offers[offer] = []
            self.wl.handlers[offer] = lambda _op, q: self.offers[offer].append(q[4:].split(b"\0")[0].decode(errors="replace"))
        elif op == 1:                                # selection(offer or nothing)
            self.selected(offer)
            self.drop_offers()
        elif op == 2:                                # finished
            raise OSError("the compositor took the clipboard away")
        elif op == 3:                                # primary_selection
            self.drop_offers()

    def drop_offers(self) -> None:
        for offer in self.offers:
            self.wl.handlers.pop(offer)
            self.wl.send(offer, 1)                   # destroy. What is being read still comes
        self.offers.clear()

    def selected(self, offer: int) -> None:
        kinds = self.offers.get(offer, [])
        asked, self.asked = self.asked, False
        if asked and self.data:
            if not offer:
                return self.gone()
            if kinds == self.kinds:                  # still there, or Hyprland hasn't noticed the end yet
                self.missed = False
                return
        self.stop_reading()
        self.asks, self.missed = [], False
        self.kinds, self.kind, self.data = kinds, best(kinds) or "", b""
        if self.source is not None:
            os.close(self.source)
        self.source = front()
        if SECRET in kinds or not self.kind:
            return
        self.pipe, theirs = os.pipe2(os.O_CLOEXEC | os.O_NONBLOCK)
        os.set_blocking(theirs, True)
        self.wl.send(offer, 0, string(self.kind), (theirs,))       # receive
        os.close(theirs)
        self.chunks: list[bytes] = []

    # ── the copy itself
    def stop_reading(self) -> None:
        if self.pipe is not None:
            os.close(self.pipe)
            self.pipe = None

    def read(self) -> None:
        """Take what has come. At the end, it is kept: half a copy never is."""
        try:
            chunk = os.read(self.pipe, 1 << 20)
        except BlockingIOError:
            return
        self.chunks.append(chunk)
        if chunk and sum(map(len, self.chunks)) <= MOST:
            return
        self.stop_reading()
        if not chunk:
            self.data = b"".join(self.chunks)
            if self.data and self.data != self.given:
                run(["cliphist", "-max-items", str(ENTRIES), "store"], self.data)
                if self.kind.startswith("image/"):
                    drop_pictures()
            self.given = b""                         # the same text copied anew is the newest entry again
            if self.kinds == WL_COPY:
                self.data = b""
            self.ask_later()
        self.chunks = []

    def gone(self) -> None:
        """Nothing is on the clipboard now. Its program has ended, or has taken it off."""
        if self.source is None:
            self.give_back()
        elif self.missed:
            self.data = b""
        else:
            self.missed = True                       # it may be ending just now: look once more
            self.asks = [time.monotonic() + ASK_AFTER[1]]

    def give_back(self) -> None:
        """Offer the last copy again. wl-copy stays for that until something else is copied."""
        self.asks, self.given = [], self.data
        kind = self.kind if "/" in self.kind else "text/plain"
        run(["wl-copy", "--type", kind.partition(";")[0]], self.data)

    def loop(self) -> None:
        while True:
            fds = {self.wl.sock: lambda: self.wl.dispatch(0)}
            if self.pipe is not None:
                fds[self.pipe] = self.read
            elif self.source is not None:
                fds[self.source] = self.ended
            ready = select.select(list(fds), [], [], max(0.0, self.asks[0] - time.monotonic()) if self.asks else None)[0]
            if ready:
                fds[ready[0]]()                      # it may close the others: look again
            elif self.asks and time.monotonic() >= self.asks[0]:
                self.asks.pop(0)
                self.ask()
                if not self.asks and self.source is not None and self.data:
                    self.ask_later()

    def ended(self) -> None:
        """The program that copied last has ended."""
        os.close(self.source)
        self.source = None
        self.ask_later()

    def ask_later(self) -> None:
        now = time.monotonic()
        self.asks = [] if not self.data else [now + LOOK_S] if self.source is not None else [now + s for s in ASK_AFTER]


def run(cmd: list[str], data: bytes) -> None:
    try:
        # Not for its output: wl-copy leaves a process behind that would hold the pipe.
        r = subprocess.run(cmd, input=data, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env.child_env(), timeout=10)
        if r.returncode:
            log(f"{cmd[0]} failed: status {r.returncode}")
    except (OSError, subprocess.TimeoutExpired) as e:
        log(f"{cmd[0]}: {type(e).__name__}")


def drop_pictures() -> None:
    """Forget the oldest pictures beyond PICTURES MB.

    cliphist counts entries only, so 500 screenshots took a gigabyte. Its file never shrinks, but new entries use the room.
    """
    with contextlib.suppress(OSError, subprocess.TimeoutExpired):
        rows = subprocess.run(["cliphist", "list"], capture_output=True, env=env.child_env(), timeout=10).stdout.splitlines(keepends=True)
        old, room = [], PICTURES << 20
        for row in rows:                             # the newest first
            if m := re.match(rb"\d+\t\[\[ binary data (\d+) ([KM])iB ", row):
                room -= int(m[1]) << (20 if m[2] == b"M" else 10)
                if room < 0:
                    old.append(row)
        if old:
            run(["cliphist", "delete"], b"".join(old))


def main() -> None:
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    runfiles.write_pid("clip")
    try:
        keeper = Keeper()
        log("keeping what is copied")
        keeper.loop()
    except (OSError, struct.error) as e:
        log(f"the connection to the compositor ended: {e}")
        sys.exit(0 if hypr.gone() else 1)
    finally:
        with contextlib.suppress(OSError):
            runfiles.drop_pid("clip")


if __name__ == "__main__":
    main()
