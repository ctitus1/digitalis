"""`digitalis status`: the settings and what runs, as JSON."""
from __future__ import annotations

import fcntl
import json
import os
from pathlib import Path

from .proc import running_pid
from .state import load_state
from .gpu import dgpu_state


# ───────────────────────────────────────────────────────────── status
def display_blobs() -> dict[str, int]:
    """Return about how many DRM property blobs exist on each card that drives a screen.

    A few hundred are normal. Thousands slow down every frame, and only a new login clears them. A
    reload of Hyprland's config leaves three behind (docs/decisions/0008-no-tearing.md).

    This only reads, as a second client of the card. The kernel gives out the lowest free ID, and
    the leaked ones are never freed, so the highest ID in use is the count.
    """
    import struct
    out: dict[str, int] = {}
    cards = set()
    for conn in Path("/sys/class/drm").glob("card*-*"):
        try:
            if (conn / "status").read_text().strip() == "connected":
                cards.add(conn.name.split("-", 1)[0])
        except OSError:
            pass
    for card in sorted(cards):
        try:
            fd = os.open(f"/dev/dri/{card}", os.O_RDWR | os.O_CLOEXEC)
        except OSError:
            continue

        def live(first: int) -> bool:                # is one of 8 IDs from `first` a blob?
            for i in range(first, first + 8):
                try:
                    fcntl.ioctl(fd, 0xC01064AC, bytearray(struct.pack("IIQ", i, 0, 0)))   # DRM_IOCTL_MODE_GETPROPBLOB
                    return True
                except OSError:
                    pass
            return False
        try:
            # The card's own objects come first, with gaps. So look at each power of two, then close
            # in from the highest that is a blob.
            top = max((1 << p for p in range(6, 31) if live(1 << p)), default=0)
            step = top
            while step := step // 2:
                if live(top + step):
                    top += step
            out[card] = top
        finally:
            os.close(fd)
    return out


def cmd_status(_: list[str]) -> None:
    st = load_state()
    st["wall_running"] = bool(running_pid("wall"))
    st["dgpu"] = dgpu_state()
    st["display_blobs"] = display_blobs()            # thousands slow Hyprland down on every frame
    print(json.dumps(st, indent=2))
