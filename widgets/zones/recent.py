"""Alt+Tab in the order of last use, and fullscreen that comes back with its window.

Hyprland's own `cyclenext` goes by the place in its list of windows. It also takes a window out of
fullscreen when another one on the workspace gets the focus, and doesn't put it back. This follows
the events that zones.py passes on, and is only called from that thread: others hand it a job (hypr.Jobs).

- cycle: the first Alt+Tab goes to the window used last on this workspace, and each further one, while Alt is held, to
  the one before it, and then to the windows on other workspaces and the scratchpad. Those show only when Alt is let go,
  so that the screen doesn't change with each press. The order changes then too, so two taps lead back.
- A window that lost fullscreen to another gets it back when you return to it on purpose: with
  Alt+Tab, a click into it, the overview, or by closing the window in between. Passing over it with
  the pointer isn't enough. One that you or the app took out of fullscreen stays as it is.
"""
from __future__ import annotations

import re
import time

import place
from place import ask, batch, hypr, ipc

AFTER = 1.0                             # s after the overview that a focus may still be its choice
REACHED = ("special:scratch",)          # The drop-down terminal has its own key.
HOLD_MOST = 20.0                        # s: a longer hold means a lost release of Alt
# A browser that loses fullscreen ends the page's own, such as a video. Given back, it would show the
# whole page without its tabs.
BROWSERS = re.compile(r"^(brave|chromium|google-chrome|firefox|org\.mozilla\.firefox|vivaldi|microsoft-edge)", re.I)


def patiently(look):
    """Return what look() returns, tried once more. On a busy machine an answer can take over a second."""
    try:
        return look()
    except (TimeoutError, ValueError):
        return look()


class Recent:
    def __init__(self, log=lambda *_a: None, show=lambda *_a: None, done=lambda: None) -> None:
        """show(windows, number, workspace, screen, at once) and done() draw the list of a hold (switcher.py)."""
        self.log, self.show, self.done = log, show, done
        self.order: list[str] = []              # addresses, the last used first
        self.last = ""                          # the window with the focus
        self.came = 0.0                         # when it got it
        self.hold: list[str] | None = None      # what Alt+Tab goes through while Alt is held
        self.held_at = 0.0
        self.at = self.presses = 0              # where Alt+Tab is in that, and after how many presses
        self.start = ""                         # the window that it began on
        self.due = False                        # the window it is on gets the focus only when Alt is let go
        # The last round: (where it went, where it came from), and when it ended.
        self.back, self.settled = ("", ""), 0.0
        # Fullscreen now: address -> (state, the state the app knows). Lost: also to which window.
        self.full: dict[str, tuple[int, int]] = {}
        self.lost: dict[str, tuple[int, int, str]] = {}
        self.ended: dict[str, tuple[int, int]] = {}     # ended by itself, as far as sync() could see
        self.synced = 0.0                       # when sync() last looked because of an end or a start
        self.overview = 0.0                     # until when a focus is the overview's choice

    # events --------------------------------------------------------------------
    def begin(self) -> None:
        """Read the order from Hyprland, at the start and after a gap in the events."""
        clients, active = self.look()
        self.order = [k["address"] for k in sorted(clients, key=lambda k: k.get("focusHistoryID", 0))]
        self.last, self.hold = active, None
        self.full = {k["address"]: (k["fullscreen"], k.get("fullscreenClient", 0)) for k in clients if k.get("fullscreen")}
        self.lost = {a: m for a, m in self.lost.items() if a in self.order}

    def heard(self, ln: bytes) -> None:
        name, _, data = ln.partition(b">>")
        if name == b"activewindowv2":
            if data and data != b",":
                self.focused("0x" + data.decode())
        elif name == b"fullscreen":
            self.sync()
            self.synced = time.monotonic()
        elif name == b"closewindow":
            addr = "0x" + data.decode()
            self.order = [a for a in self.order if a != addr]
            self.full.pop(addr, None)
            self.lost.pop(addr, None)
            # Hyprland may give the focus to whatever is under the pointer.
            if addr == self.last and (back := next((a for a, m in self.lost.items() if m[2] == addr), None)) and self.in_front(back):
                self.restore(back)
        elif ln == b"openlayer>>digitalis-overview":
            self.overview = float("inf")
        elif ln == b"closelayer>>digitalis-overview":
            self.overview = time.monotonic() + AFTER
        elif name == b"custom":
            self.ended = {}                     # a key came in between
            if data == b"digitalis:alt-up":
                self.settle()

    def focused(self, addr: str) -> None:
        if addr == self.last:
            return
        self.last, self.came = addr, time.monotonic()
        # The next event after the end of a fullscreen, which Hyprland sends first. On a busy machine this
        # window can be gone again by the time that sync() looks.
        if self.came - self.synced < 0.02:
            self.lost |= {a: (*mode, addr) for a, mode in self.ended.items() if a != addr}
        self.ended = {}
        # Before that, the workspace that comes up can give it to another window first.
        if addr != self.back[0] and self.came - self.settled > 0.5:
            self.back = "", ""
        if self.hold is not None and addr not in self.hold:             # a new window, or a click
            self.hold = None
            self.done()
        if self.hold is None:
            self.used(addr)
        if self.full:
            self.sync()
        if self.came < self.overview:
            self.restore(addr)

    @staticmethod
    def in_front(addr: str) -> bool:
        """Return whether a window's workspace is on a screen. It may have been moved since."""
        clients, mons = patiently(lambda: ipc.answers("clients", "monitors"))
        ws = next((k["workspace"]["id"] for k in clients if k["address"] == addr), None)
        return any((m.get("activeWorkspace") or {}).get("id") == ws and not (m.get("specialWorkspace") or {}).get("id") for m in mons)

    def used(self, addr: str) -> None:
        self.order = [addr, *(a for a in self.order if a != addr)]

    # fullscreen ----------------------------------------------------------------
    @staticmethod
    def look() -> tuple[list[dict], str]:
        res = patiently(lambda: ask("j/clients", "j/activewindow"))
        if len(res) < 2 or not isinstance(res[0], list):
            return [], ""
        return res[0], (res[1] or {}).get("address", "") if isinstance(res[1], dict) else ""

    def sync(self) -> None:
        """Note who is fullscreen now, and who lost it because another window on its workspace has the focus."""
        self.ended = {}
        clients, active = self.look()
        if not clients:
            return self.log("recent: no answer")
        by = {k["address"]: k for k in clients}
        for a, mode in self.full.items():
            k, front = by.get(a), by.get(active)
            if k and front and front is not k and not k["fullscreen"] and k["workspace"]["id"] == front["workspace"]["id"] \
                    and not BROWSERS.match(k.get("class") or ""):
                self.lost[a] = (*mode, active)
            elif k and front is k and not k["fullscreen"] and not BROWSERS.match(k.get("class") or ""):
                self.ended[a] = mode
        self.full = {a: (k["fullscreen"], k.get("fullscreenClient", 0)) for a, k in by.items() if k.get("fullscreen")}
        for a in self.full:
            self.lost.pop(a, None)
        self.log("recent: fullscreen", self.full, "lost", self.lost)

    def restore(self, addr: str) -> None:
        self.log("recent: back to", addr, self.lost.get(addr), "while Alt is held" if self.hold is not None else "")
        if self.hold is None and (mode := self.lost.pop(addr, None)):
            hypr(f"dispatch focuswindow address:{addr}")
            hypr(f"dispatch fullscreenstate {mode[0]} {mode[1]}")

    def clicked(self, addr: str) -> None:
        """Handle a press inside the window with the focus. Only true fullscreen comes back: a tile stays a tile."""
        if self.lost.get(addr, (0,))[0] & 2:
            self.restore(addr)

    # Alt+Tab -------------------------------------------------------------------
    def cycle(self, step: int) -> None:
        """Go one window on. One on this workspace gets the focus at once, another when Alt is let go."""
        res = ask("j/clients", "j/activewindow", "j/monitors")
        if len(res) < 3 or not isinstance(res[0], list):
            return
        active = res[1] if isinstance(res[1], dict) else {}
        mon = next((m for m in res[2] or [] if m.get("focused")), {})
        ws = (active.get("workspace") or {}).get("id") or (mon.get("specialWorkspace") or {}).get("id") \
            or (mon.get("activeWorkspace") or {}).get("id")
        wins = {k["address"]: k for k in res[0] if k.get("mapped", True) and not k.get("hidden") and place.ours_to_place(k)
                and (k["workspace"]["id"] == ws or k["workspace"]["id"] > 0 or k["workspace"]["name"] in REACHED
                     or not k["workspace"]["name"].startswith("special:"))}
        now = time.monotonic()
        if self.hold is None or now - self.held_at > HOLD_MOST:
            rank = {a: i for i, a in enumerate(self.order)}
            self.start = active.get("address", "")
            self.hold = sorted(wins, key=lambda a: (wins[a]["workspace"]["id"] != ws, rank.get(a, len(rank)), wins[a].get("focusHistoryID", 0)))
            # The window that Alt+Tab came from, on another workspace, is next: two taps lead back.
            if self.back[0] == self.start in self.hold and self.back[1] in self.hold:
                self.hold.remove(self.back[1])
                self.hold.insert(self.hold.index(self.start) + 1, self.back[1])
            self.at = self.hold.index(self.start) if self.start in self.hold else -1 if step > 0 else 0
            self.presses = 0
        elif gone := [a for a in self.hold if a not in wins]:
            on = self.hold[self.at]
            self.hold = [a for a in self.hold if a in wins]
            self.at = self.hold.index(on) if on not in gone else min(self.at, len(self.hold)) - 1
        self.held_at, self.presses = now, self.presses + 1
        if not self.hold:
            return
        self.at = (self.at + step) % len(self.hold)
        to = self.hold[self.at]
        self.due = wins[to]["workspace"]["id"] != ws
        if not self.due and to != active.get("address"):
            batch(f"dispatch focuswindow address:{to}", f"dispatch alterzorder top,address:{to}")
        if len(self.hold) > 1:
            self.show([wins[a] for a in self.hold], self.at, ws, mon.get("name", ""), self.due or self.presses > 1)

    def settle(self) -> None:
        """End a hold. The window it ended on is the last used now, and gets its fullscreen back."""
        if self.hold is None:
            return
        to = self.hold[self.at] if self.at < len(self.hold) else ""
        self.hold = None
        self.done()
        if not to:
            return
        if self.due:
            batch(f"dispatch focuswindow address:{to}", f"dispatch alterzorder top,address:{to}")
        self.back, self.settled = (to, self.start), time.monotonic()
        self.used(to)
        self.restore(to)

    def choose(self, addr: str) -> None:
        """Go to a window that was clicked in the list."""
        if self.hold and addr in self.hold:
            self.at, self.due = self.hold.index(addr), True
            self.settle()

    def stay(self) -> None:
        """Go back to where a hold began, after Esc."""
        if self.hold and self.start in self.hold:
            self.choose(self.start)
        else:
            self.hold = None
            self.done()
