"""Says which screens are off, so that what draws on them can stop.

A compositor needn't stop asking for frames when a screen goes off. zwlr_output_power_management
says at once when one does, and when it is back.
"""
from __future__ import annotations

import contextlib
import struct
import threading
import time
from collections.abc import Callable

from common.wayland import Client, read_string

MANAGER = "zwlr_output_power_manager_v1"


class _Screens(Client):
    """A connection to Hyprland that keeps `off`, the wl_output numbers of the screens that are off."""

    def __init__(self) -> None:
        self.names: dict[int, str] = {}              # wl_output's number -> the screen's name, such as eDP-1
        self.off: set[int] = set()
        self.manager = 0
        super().__init__()
        if MANAGER in self.globals:
            self.manager = self.bind(MANAGER, 1)
            for screen in list(self.names):
                self._listen(screen)

    def came(self, number: int, iface: str, version: int) -> None:
        if iface == "wl_output" and version >= 4:    # from 4 on it says its name
            self.names[number] = ""
            if self.manager:
                self._listen(number)

    def went(self, number: int) -> None:
        self.names.pop(number, None)
        self.off.discard(number)

    def _listen(self, number: int) -> None:
        def on_output(op: int, p: bytes) -> None:
            if op == 4 and number in self.names:     # name
                self.names[number] = read_string(p)

        def on_power(op: int, p: bytes) -> None:
            if op == 0 and number in self.names and not struct.unpack_from("<I", p)[0]:      # mode: 0 is off
                self.off.add(number)
            else:                                    # on, or failed: it can't be changed
                self.off.discard(number)
        output, power = self.bind("wl_output", 4, on_output, number), self.new(on_power)
        self.send(self.manager, 0, struct.pack("<II", power, output))        # get_output_power

    def dark(self) -> frozenset[str]:
        return frozenset(self.names[n] for n in self.off)


def follow(changed: Callable[[frozenset[str]], None]) -> None:
    """Call changed(the names of the screens that are off) on a thread, at each change. Without the protocol, never."""
    def work() -> None:
        said: frozenset[str] = frozenset()

        def say(now: frozenset[str]) -> None:
            nonlocal said
            if now != said:
                said = now
                changed(now)
        while True:
            with contextlib.suppress(OSError, struct.error):
                screens = _Screens()
                if screens.globals and not screens.manager:
                    return screens.close()
                while screens.manager:
                    say(screens.dark())
                    screens.dispatch(3600)
            say(frozenset())                         # nobody knows: draw
            time.sleep(2)
    threading.Thread(target=work, name="dark", daemon=True).start()
