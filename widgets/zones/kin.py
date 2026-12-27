"""A program's palettes and dialogs stay with its main window: above it, and on its workspace.

Hyprland raises a floating or maximised window over all others, its own dialogs too, moves it alone, and
`hyprctl clients` doesn't say which window is whose. A window with a parent opens floating. So a palette
is what opened floating, and its main window is a larger one of the same process that opened as a tile.
Two windows of a terminal or of Files share a process too, but both open as tiles.

This follows the events that zones.py passes on, and asks nothing until a palette is open.
"""
from __future__ import annotations

import re

from place import batch, hj, ours_to_place

# Steam's friends list and chats open floating, and are windows in their own right.
APART = re.compile(r"^steam$", re.I)


class Kin:
    def __init__(self) -> None:
        self.palettes: set[str] = set()         # addresses of what opened floating
        self.where: dict[str, str] = {}         # address -> the name of its workspace

    def opened(self, w: dict) -> None:
        if w["floating"] and not w.get("pinned") and ours_to_place(w) and not APART.match(w.get("class") or ""):
            self.palettes = self.palettes | {w["address"]}      # a new set: another thread may be reading

    def heard(self, ln: bytes, dragging: bool) -> None:
        name, _, data = ln.partition(b">>")
        if name == b"openwindow":
            addr, ws_name = data.decode(errors="replace").split(",", 2)[:2]
            self.where["0x" + addr] = ws_name
        elif name == b"closewindow":
            self.palettes = self.palettes - {"0x" + data.decode()}
            self.where.pop("0x" + data.decode(), None)
        elif name == b"movewindowv2":
            addr, ws, ws_name = data.decode(errors="replace").split(",", 2)
            was, self.where["0x" + addr] = self.where.get("0x" + addr), ws_name
            if was != ws_name and self.palettes and "0x" + addr not in self.palettes and not dragging:
                self.follow("0x" + addr, was, ws if int(ws) > 0 else ws_name if ws_name.startswith("special") else f"name:{ws_name}")
        elif not self.palettes:
            return
        elif name == b"activewindowv2" and data and "0x" + data.decode() not in self.palettes:
            self.lift("0x" + data.decode())
        elif ln in (b"fullscreen>>1", b"custom>>digitalis:press") or name == b"changefloatingmode" and data.endswith(b",1"):
            self.lift("")                       # a press raises also a window that has the focus

    def of(self, addr: str) -> tuple[dict | None, list[dict]]:
        """Return a window and its palettes, the last used one last. Without an address, the one with the focus."""
        clients = [k for k in hj("clients") or [] if k.get("mapped", True)]
        w = next((k for k in clients if k["address"] == addr or not addr and k.get("focusHistoryID") == 0), None)
        if not w or w["address"] in self.palettes:
            return None, []
        area = w["size"][0] * w["size"][1]
        mine = [k for k in clients if k["address"] in self.palettes and k["pid"] == w["pid"] and k["floating"] and not k.get("pinned")
                and not k.get("hidden") and not k.get("fullscreen") and k["size"][0] * k["size"][1] < area]
        return w, sorted(mine, key=lambda k: -k.get("focusHistoryID", 0))

    def lift(self, addr: str) -> None:
        """Put a window's palettes above it again. Over a tile they are already, and fullscreen hides them."""
        w, mine = self.of(addr)
        if w and (w["floating"] and not w.get("fullscreen") or w.get("fullscreen") == 1):
            here = [k for k in mine if k["workspace"]["id"] == w["workspace"]["id"]]
            if here:
                batch(*(f"dispatch alterzorder top,address:{k['address']}" for k in here))

    def follow(self, addr: str, was: str | None, to: str) -> None:
        """Take a window's palettes along from one workspace to another."""
        if away := [k for k in self.of(addr)[1] if k["workspace"]["name"] == was]:
            batch(*(f"dispatch movetoworkspacesilent {to},address:{k['address']}" for k in away))
