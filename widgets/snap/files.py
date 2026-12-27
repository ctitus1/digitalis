"""Where captures go: folders, file names, the clipboard and the notification that opens them.

Line runs the capture tool's jobs in order.
"""
from __future__ import annotations

import errno
import os
import queue
import re
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

from common import env as _env
from common import notify as asking     # asks and waits for a click; notify() below doesn't
from gi.repository import GdkPixbuf, GLib

HOME = Path.home()
CONF = Path(os.environ.get("XDG_CONFIG_HOME", HOME / ".config"))


def user_dir(which: GLib.UserDirectory, english: str) -> Path:
    """Return an XDG user folder under its name in the user's language, such as ~/Bilder.

    If it isn't set, return the English name in the home folder. The same if it is set to the home
    folder itself, which is how xdg-user-dirs turns one off. install/desktop.sh bookmarks the same
    folders.
    """
    d = GLib.get_user_special_dir(which)
    return Path(d) if d and Path(d) != HOME else HOME / english


SHOTS = user_dir(GLib.UserDirectory.DIRECTORY_PICTURES, "Pictures") / "Screenshots"
CASTS = user_dir(GLib.UserDirectory.DIRECTORY_VIDEOS, "Videos") / "Screencasts"
SUBJECT = "Capture"                    # the heading of all of snap's notifications


def launch(*cmd: str) -> None:
    """Start a program for the user, with the environment that apps get, not this widget's."""
    try:
        subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True, env=_env.child_env())
    except OSError:
        pass


def notify(title: str, body: str = "", icon: str = "", tag: str = "digitalis-snap", urgency: str = "normal") -> None:
    launch("notify-send", "-a", SUBJECT, "-u", urgency, "-h", "string:desktop-entry:digitalis", "-h", f"string:x-canonical-private-synchronous:{tag}",
           *(["-i", icon] if icon else []), "--", title, body)


def clear_cards() -> None:
    """Take capture's own cards off the screen, so that the next picture doesn't have them in it.

    Blocks until they have faded, 0.2 s, but only if there was one. Cards of other programs stay.
    """
    try:
        said = subprocess.run(["makoctl", "list"], capture_output=True, text=True, timeout=1, env=_env.child_env()).stdout
        ours = re.findall(rf"^Notification (\d+):.*\n(?:  .*\n)*?  App name: {SUBJECT}$", said, re.M)
        for n in ours:
            subprocess.run(["makoctl", "dismiss", "-n", n], timeout=1, env=_env.child_env(), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if ours:
            time.sleep(0.2)                     # fadeLayersOut in hyprland.conf, and a frame
    except (OSError, subprocess.SubprocessError):
        pass


class Line(threading.Thread):
    """A thread that runs jobs one at a time, in the order they came.

    It starts with snap, so a capture never fails because no thread can start. The clipboard ends up
    with the last capture.
    """

    def __init__(self, name: str):
        super().__init__(daemon=True, name=name)
        self.jobs: queue.SimpleQueue = queue.SimpleQueue()
        self.start()

    def put(self, fn, *args) -> None:
        self.jobs.put((fn, args))

    def run(self) -> None:
        while True:
            fn, args = self.jobs.get()
            try:
                fn(*args)
            except Exception as e:  # noqa: BLE001  (the next job still runs)
                print(f"snap: {fn.__name__}: {e!r}", file=sys.stderr, flush=True)
            del fn, args                         # don't keep a screen's pixels until the next job


CARD_PX = 256              # of the picture on a card. mako draws 40, or what one sets


def notify_open(title: str, body: str, icon, path: Path, tag: str) -> None:
    """Show a notification that opens the file on a left click, and act on the click.

    Blocks until the notification closes, so call it on a worker thread. The actions of
    notify-send -A don't reach mako: see widgets/common/notify.py.
    """
    act = asking.ask(title, body, (("default", "Open"), ("folder", "Show in folder")), subject=SUBJECT, icon=icon, tag=tag)
    if act == "default":
        launch("xdg-open", str(path))
    elif act == "folder":
        if shutil.which("nautilus"):
            launch("nautilus", "--select", str(path))
        else:
            launch("xdg-open", str(path.parent))


def stamp(folder: Path, ext: str) -> Path:
    """Create an empty file named after the time, and return its path.

    Creating it at once reserves the name. Two captures in the same second can't overwrite each
    other.
    """
    folder.mkdir(parents=True, exist_ok=True)
    time.tzset()                                     # the time zone can change after login
    base = time.strftime("digitalis-%Y%m%d-%H%M%S")
    n = 1
    while True:
        out = folder / (f"{base}.{ext}" if n == 1 else f"{base}-{n}.{ext}")
        try:
            os.close(os.open(out, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_CLOEXEC, 0o644))
            return out
        except FileExistsError:
            n += 1


def short(name: str, n: int = 34) -> str:
    """Shorten a file name in its middle. The time and the extension at its end tell most."""
    return name if len(name) <= n else f"{name[:n - n // 2 - 1]}…{name[-(n // 2):]}"


def why_not(e: Exception, folder: Path) -> str:
    """Return why a capture couldn't be written to `folder`, as far as the error tells."""
    code = getattr(e, "errno", None)
    if code in (errno.ENOSPC, errno.EDQUOT):
        return "There's no space left on the disk."
    if code in (errno.EACCES, errno.EPERM, errno.EROFS):
        return f"The {folder.name} folder can't be written to."
    return f"Check the disk's free space and that the {folder.name} folder can be written to."


def unlink(path: Path | None) -> None:
    if path is not None:
        try:
            path.unlink()
        except OSError:
            pass


def crop(pix: bytes, stride: int, x: int, y: int, w: int, h: int) -> bytes:
    if x == 0 and w * 3 == stride:
        return pix[y * stride:(y + h) * stride]
    mv = memoryview(pix)
    return b"".join(mv[(y + r) * stride + x * 3:(y + r) * stride + (x + w) * 3] for r in range(h))


def save_shot(wanted, pix: bytes, pw: int, x: int, y: int, w: int, h: int, draw=None, keep: bool = True) -> None:
    """Crop a picture of a screen, save it as a PNG, copy it and show a notification.

    wanted() is asked right before the file is written: see Snap.wanted().

    Args:
        pix: The screen's pixels, packed RGB, `pw` pixels wide.
        draw: Puts the marks on the cropped picture: draw(data, w, h, x, y) returns it anew.
        keep: False only copies it.
    """
    out = png = None
    try:
        data = crop(pix, pw * 3, x, y, w, h)
        if draw:
            data = draw(data, w, h, x, y)
        pb = GdkPixbuf.Pixbuf.new_from_bytes(GLib.Bytes.new(data), GdkPixbuf.Colorspace.RGB, False, 8, w, h, w * 3)
        png = pb.save_to_bufferv("png", ["compression"], ["3"])[1]
        if not wanted():
            return
        if not keep:
            missed = to_clipboard(png)
            notify(*(("The screenshot wasn't copied", missed) if missed else
                     ("Screenshot copied", f"{w}\u202f×\u202f{h}. No file was saved.")), tag="digitalis-shot")
            return
        out = stamp(SHOTS, "png")
        out.write_bytes(png)
    except (GLib.Error, OSError, ValueError) as e:
        print(f"snap: saving the screenshot: {e!r}", file=sys.stderr, flush=True)
        unlink(out)
        copied = png is not None and not to_clipboard(png)      # so that it isn't lost
        notify("Screenshot copied, not saved" if copied else "The screenshot wasn't saved", why_not(e, SHOTS), urgency="critical")
        return
    missed = to_clipboard(png)
    by = min(1.0, CARD_PX / max(w, h))
    small = pb.scale_simple(max(1, round(w * by)), max(1, round(h * by)), GdkPixbuf.InterpType.BILINEAR)
    del data, pb, png
    said = (("Screenshot saved, not copied", f"{short(out.name)}\n{missed} Click to open it.") if missed else
            ("Screenshot saved and copied", f"{w}\u202f×\u202f{h}. Click to open it."))
    # The notification blocks until it closes. On a thread of its own, this job ends and frees the
    # screen's pixels.
    threading.Thread(target=notify_open, args=(*said, small, out, "digitalis-shot"), daemon=True).start()


def to_clipboard(png: bytes) -> str:
    """Copy a PNG with wl-copy. Return "", or the reason for the user if that failed."""
    if not shutil.which("wl-copy"):
        return "wl-clipboard isn't installed."
    try:
        subprocess.run(["wl-copy", "--type", "image/png"], input=png, timeout=5, env=_env.child_env(), check=True,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return ""
    except (OSError, subprocess.SubprocessError):
        return "The clipboard didn't take it."
