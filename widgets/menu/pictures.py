"""Small pictures on a menu's rows. Each is what a command prints, read and scaled on another thread.

Reading a screenshot takes a few hundredths of a second, so only the rows in view ask for one.
Nothing is written to the disk: a picture can be as private as a text.
"""
from __future__ import annotations

import subprocess
import sys
import threading
from collections.abc import Callable

import gi

gi.require_version("Gdk", "4.0")
gi.require_version("GdkPixbuf", "2.0")
from gi.repository import Gdk, GdkPixbuf, Gio, GLib  # noqa: E402

HIGH, WIDE = 44, 220                # px of the largest one


def fit(width: int, height: int, high: float = HIGH, wide: float = WIDE) -> tuple[int, int]:
    """Return the size on the row of a picture of this size. A small one stays as it is."""
    k = min(1.0, high / max(1, height), wide / max(1, width))
    return max(1, round(width * k)), max(1, round(height * k))


class Pictures:
    def __init__(self, env: dict | None = None) -> None:
        self.env = env
        self.have: dict[tuple, Gdk.Texture | None] = {}      # None: it can't be shown
        self.asked: list[tuple] = []                         # (command, size, done)
        self.due: set[tuple] = set()                         # asked for, and not in `have` yet
        self.more = threading.Condition()
        self.thread: threading.Thread | None = None

    def ask(self, cmd: tuple, size: tuple[int, int], done: Callable) -> None:
        """Read one, and call done() on the UI thread once it is in `have`."""
        if cmd in self.due:
            return
        self.due.add(cmd)
        with self.more:
            self.asked.append((cmd, size, done))
            if self.thread is None:
                self.thread = threading.Thread(target=self.work, daemon=True, name="pictures")
                self.thread.start()
            self.more.notify()

    def keep(self, cmds: set[tuple]) -> None:
        """Drop all but these, also from what is still to be read."""
        self.have = {c: t for c, t in self.have.items() if c in cmds}
        with self.more:
            self.due -= {a[0] for a in self.asked} - cmds
            self.asked = [a for a in self.asked if a[0] in cmds]

    def work(self) -> None:
        while True:
            with self.more:
                while not self.asked:
                    self.more.wait()
                cmd, size, done = self.asked.pop(0)
            made = self.read(cmd, size)

            def tell(cmd=cmd, done=done, made=made) -> bool:
                self.have[cmd] = made
                self.due.discard(cmd)
                done()
                return False
            GLib.idle_add(tell)

    def read(self, cmd: tuple, size: tuple[int, int]) -> Gdk.Texture | None:
        """Read one, twice as large as it is shown, for a screen at 200 %."""
        try:
            data = subprocess.run(cmd, capture_output=True, timeout=5, env=self.env).stdout
            stream = Gio.MemoryInputStream.new_from_bytes(GLib.Bytes.new(data))
            return Gdk.Texture.new_for_pixbuf(GdkPixbuf.Pixbuf.new_from_stream_at_scale(stream, 2 * size[0], 2 * size[1], True, None))
        except (OSError, subprocess.SubprocessError, GLib.Error) as e:
            print("menu: a picture:", type(e).__name__, file=sys.stderr, flush=True)
            return None
