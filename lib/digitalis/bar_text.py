"""What the bar's modules share: labels in Pango markup, colours, files to follow, the bar's end."""
from __future__ import annotations

import html
import json
import os
import re
import select
import sys
import time
import tomllib
from pathlib import Path

from .base import CURRENT, RUN
from .palette import PALETTE, load_palette


def wb_label(text: str, dim: bool = False) -> str:
    """Return Pango markup for a label in small capitals, a step quieter than its value.

    With `dim`, the whole reading is dim already, for off or idle, and the label takes that colour as
    it is. A second step down can't be read. The size is in px, because the values' is: in points it
    would grow with GNOME's text size, and alone.

    Alpha dims it, so the bar needs no reload on a mode switch, which would rebuild the bar and
    could change its height. The comma after the family is needed: without it, Pango reads "Barlow
    Semi Condensed SemiBold" as the family "Barlow Semi" and uses a fallback font.
    """
    # Keep the parsed palette until the file changes. Parsing takes 1 ms, and the streams draw five
    # labels every 2 s.
    global _WB_FONTS
    try:
        key = os.stat(PALETTE).st_mtime_ns
        if not _WB_FONTS or _WB_FONTS[0] != key:
            with open(PALETTE, "rb") as f:
                fonts = tomllib.load(f)["fonts"]
            _WB_FONTS = (key, fonts["display"], int(fonts.get("tracking_bar", 800)))
        _, disp, track = _WB_FONTS
    except Exception:
        disp, track = "sans", 800
    return f"<span font_desc='{disp}, SemiBold 12.667px' letter_spacing='{track}'{'' if dim else ALPHA}>{text}</span>"


_WB_FONTS = None
ALPHA = " alpha='78%'"


def bar_gone() -> bool:
    """Return whether Waybar has closed the pipe on this process's stdout.

    A broken pipe only shows on a write. A stream that prints on changes alone may not write for
    hours, so it checks this instead.
    """
    try:
        p = select.poll()
        p.register(1, 0)
        return any(ev & (select.POLLERR | select.POLLHUP | select.POLLNVAL) for _, ev in p.poll(0))
    except (OSError, ValueError):
        return False


def bar_safe(text: str) -> str:
    """Return a title without emoji and pictographs, and with control characters as spaces.

    The fallback font of those symbols is taller than the bar. Waybar would grow and push every
    window down.
    """
    import unicodedata
    return "".join(ch if ch.isprintable() or unicodedata.category(ch) != "Cc" else " " for ch in text if unicodedata.category(ch) not in ("So", "Cs", "Co", "Cn")
                   and not 0xFE00 <= ord(ch) <= 0xFE0F and ord(ch) not in (0x200D, 0x20E3)).strip()


def bar_folder() -> Path:
    """Return the folder of the bar that this module is on. Waybar names its screen."""
    return RUN / "ws" / (os.environ.get("WAYBAR_OUTPUT_NAME") or "none")


def bar_fit() -> tuple[float, frozenset[str]]:
    """Return this bar's width, and the readings hidden on it for want of room.

    A width of 0 means unknown. widgets/common/tabs.py decides, and names the readings in STEPS.
    """
    try:
        said = json.loads((bar_folder() / "fit").read_text())
        return float(said["width"]), frozenset(said["out"])
    except (OSError, ValueError, KeyError, TypeError):
        return 0.0, frozenset()


class FileWatch:
    """Wake a stream when one of some files is replaced. write_atomic renames into the folder.

    It uses inotify through libc, because the streams don't load GLib. If inotify can't be had,
    wait() only waits. A folder that is missing, or is removed and made again, is followed from
    the next wait() on.
    """
    IN_CLOSE_WRITE, IN_MOVED_TO, IN_IGNORED = 0x8, 0x80, 0x8000

    def __init__(self, *paths: Path) -> None:
        self.paths, self.names, self.fd = paths, {os.fsencode(p.name) for p in paths}, -1
        self.open()

    def open(self) -> None:
        try:
            import ctypes
            libc = ctypes.CDLL(None, use_errno=True)
            self.fd = libc.inotify_init1(os.O_NONBLOCK | os.O_CLOEXEC)
            # All folders or none, and then open() is tried again. Otherwise a missing one would
            # never be followed.
            if self.fd >= 0 and any(libc.inotify_add_watch(self.fd, os.fsencode(d), self.IN_CLOSE_WRITE | self.IN_MOVED_TO) < 0
                                    for d in {p.parent for p in self.paths}):
                os.close(self.fd)
                self.fd = -1
        except (OSError, AttributeError):
            self.fd = -1

    def wait(self, timeout: float) -> bool:
        """Return True as soon as a file has changed, or False after at most `timeout` seconds."""
        if self.fd < 0:
            self.open()
        if self.fd < 0:
            select.select([], [], [], timeout)
            return False
        end = time.monotonic() + timeout
        while (left := end - time.monotonic()) > 0:
            if not select.select([self.fd], [], [], left)[0]:
                return False
            try:
                buf = os.read(self.fd, 65536)
            except BlockingIOError:
                continue
            i = 0
            while i + 16 <= len(buf):
                # struct inotify_event: wd, mask, cookie, len (4 bytes each), then the name
                n = int.from_bytes(buf[i + 12:i + 16], sys.byteorder)
                if int.from_bytes(buf[i + 4:i + 8], sys.byteorder) & self.IN_IGNORED:
                    os.close(self.fd)                # the folder is gone: the next wait() looks again
                    self.fd = -1
                    return False
                if buf[i + 16:i + 16 + n].rstrip(b"\0") in self.names:
                    return True
                i += 16 + n
        return False


def bar_colors() -> dict:
    """Return the bar's own colours by name (fg, fg_dim, warn, error, ...) from waybar.css.

    Readings that colour one value need them. Read at each update, they follow a mode switch
    without a reload of the bar.
    """
    try:
        return dict(re.findall(r"@define-color (\w+) (#[0-9a-fA-F]{6});", (CURRENT / "waybar.css").read_text()))
    except OSError:
        return {}


def pango_gap(px: float, edge: str = "") -> str:
    """Return Pango markup for px of empty space: a zero-width space with letter spacing.

    Pango trims half of the spacing at either end of a line. With `edge` "start" or "end", a plain
    zero-width space stands outside, so that the gap keeps its width.
    """
    gap = f"<span letter_spacing='{round(px * 1024)}'>\u200b</span>"
    return "\u200b" + gap if edge == "start" else gap + "\u200b" if edge == "end" else gap


def text_width(text: str) -> float:
    """Return the width of a value on the bar in px, or an estimate if Pango can't be loaded."""
    return markup_width(html.escape(text), text)


def reading_width(text: str) -> float:
    """Return the px that a reading such as "TEMP 88°" takes on the bar, with the room beside it.

    A word in capitals is a label, drawn as one. Each label begins another figure of the same module.
    """
    figures = re.sub(r"(?<=\S) (?=[A-Z]{2,} )", "\n", text).split("\n")
    drawn = [re.sub(r"^([A-Z]{2,})(?= |$)", lambda m: wb_label(m[1]), html.escape(one)) for one in figures]
    return sum(markup_width(markup, one) + 16 for markup, one in zip(drawn, figures, strict=True))


def markup_width(markup: str, text: str) -> float:
    """Return the width of Pango markup in the bar's own font. `text` is what it says."""
    if markup not in _WIDTHS:
        try:
            import gi
            gi.require_version("Pango", "1.0")
            gi.require_version("PangoCairo", "1.0")
            import cairo
            from gi.repository import Pango, PangoCairo
            layout = PangoCairo.create_layout(cairo.Context(cairo.ImageSurface(cairo.FORMAT_ARGB32, 4, 4)))
            layout.set_font_description(Pango.FontDescription.from_string(f"{load_palette()['fonts']['ui']}, 13px"))
            layout.set_markup(f"<span font_features='tnum'>{markup}</span>", -1)
            _WIDTHS[markup] = layout.get_extents()[1].width / Pango.SCALE
        except Exception:  # noqa: BLE001 - a wrong width only moves the text a little
            _WIDTHS[markup] = 8.2 * len(text)
    return _WIDTHS[markup]


_WIDTHS: dict[str, float] = {}
