"""Hears the next input, so that what asks where the pointer is can stop asking while nobody is there.

Hyprland has no event for the pointer, but ext-idle-notify says when a key, the pointer or a finger
moves again. At rest that takes the place of five to seven looks a second, and it comes at once.
"""
from __future__ import annotations

import contextlib
import os
import select
import struct
import time

from common.wayland import Client

# Seconds after an input before it listens again: typing would arm it with every key.
AWAKE_S = 1.0


class Bell:
    """A threading.Event for one waiting thread, which can wait for a file descriptor beside it."""

    def __init__(self) -> None:
        self.rung = os.eventfd(0, os.EFD_NONBLOCK | os.EFD_CLOEXEC)

    def set(self) -> None:
        os.eventfd_write(self.rung, 1)

    def wait(self, seconds: float, fd: int = -1) -> None:
        """Wait for set(), for `fd` to have something to read, or for the time to pass. Then set() counts anew."""
        select.select([self.rung, *([fd] if fd >= 0 else [])], [], [], seconds)
        with contextlib.suppress(BlockingIOError):
            os.eventfd_read(self.rung)


class NextInput:
    """One connection to Hyprland that waits for input. For one thread.

        if at_rest and nxt.ask():       # asked again and again, with a look at the pointer in between
            wait for nxt.fd, then nxt.heard()

    ask() is False until Hyprland says that it listens, and then once more. So the look that follows
    sees what moved before.
    """

    def __init__(self) -> None:
        self.client: Client | None = None
        self.notice = 0                          # the wayland object that waits, 0 for none
        self.quiet = self.told = False           # Hyprland listens, and ask() has seen that before
        self.input = False
        self.after = 0.0                         # ask() does nothing before this time

    @property
    def fd(self) -> int:
        return self.client.sock.fileno() if self.client else -1

    def _event(self, op: int, _p: bytes) -> None:
        if op == 0:                              # idled
            self.quiet = True
        elif self.quiet:                         # resumed
            self.input = True

    def _drop(self) -> None:
        if self.client:
            self.client.close()
        self.client, self.notice, self.quiet, self.told = None, 0, False, False

    def _arm(self) -> None:
        if self.client is None:
            self.client = c = Client()
            # Version 2 has the one that a film or a call doesn't hold off.
            if c.globals.get("ext_idle_notifier_v1", (0, 0))[1] < 2 or "wl_seat" not in c.globals:
                raise OSError("no ext-idle-notify")
            self.seat, self.notifier = c.bind("wl_seat", 1), c.bind("ext_idle_notifier_v1", 2)
        self.notice = self.client.new(self._event)
        self.client.send(self.notifier, 2, struct.pack("<III", self.notice, 1, self.seat))   # after 1 ms without input

    def _read(self) -> None:
        while self.client and self.client.dispatch(0):
            pass

    def ask(self) -> bool:
        """Return whether the caller can sleep until `fd` has something to read. False without ext-idle-notify."""
        if time.monotonic() < self.after:
            return False
        try:
            if not self.notice:
                self._arm()
            self._read()
        except (OSError, KeyError, struct.error):
            self._drop()
            self.after = time.monotonic() + 30.0         # Hyprland is too old, busy or gone
            return False
        if self.input:
            self.heard()
            return False
        ready, self.told = self.told, self.quiet
        return ready

    def heard(self) -> bool:
        """Read what has come. Return whether there was input, or the connection has ended."""
        try:
            self._read()
            if not self.input:
                return False
            self.client.send(self.notice, 0)             # destroy: it would report every pause of 1 ms
            self.client.handlers.pop(self.notice, None)
        except OSError:
            self._drop()
        self.notice, self.quiet, self.told, self.input = 0, False, False, False
        self.after = time.monotonic() + AWAKE_S
        return True
