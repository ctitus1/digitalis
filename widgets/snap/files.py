"""Where captures go: folders, file names, the clipboard and the notification that opens them.

Line runs the capture tool's jobs in order.
"""
from __future__ import annotations

import errno
import os
import queue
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
           *(["-i", icon] if icon else []), title, body)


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


def notify_open(title: str, body: str, icon: str, path: Path, tag: str) -> None:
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


def save_shot(wanted, pix: bytes, pw: int, x: int, y: int, w: int, h: int) -> None:
    """Crop a picture of a screen, save it as a PNG, copy it and show a notification.

    wanted() is asked right before the file is written: see Snap.wanted().

    Args:
        pix: The screen's pixels, packed RGB, `pw` pixels wide.
    """
    out = None
    try:
        data = crop(pix, pw * 3, x, y, w, h)
        pb = GdkPixbuf.Pixbuf.new_from_bytes(GLib.Bytes.new(data), GdkPixbuf.Colorspace.RGB, False, 8, w, h, w * 3)
        png = pb.save_to_bufferv("png", ["compression"], ["3"])[1]
        if not wanted():
            return
        out = stamp(SHOTS, "png")
        out.write_bytes(png)
    except (GLib.Error, OSError, ValueError) as e:
        print(f"snap: saving the screenshot: {e!r}", file=sys.stderr, flush=True)
        unlink(out)
        notify("The screenshot wasn't saved", why_not(e, SHOTS), urgency="critical")
        return
    del data, pb, png
    missed = to_clipboard(out)
    said = (("Screenshot saved, not copied", f"{short(out.name)}\n{missed}") if missed else
            ("Screenshot saved and copied", f"{w}\u202f×\u202f{h}. Click to open it."))
    # The notification blocks until it closes. On a thread of its own, this job ends and frees the
    # screen's pixels.
    threading.Thread(target=notify_open, args=(*said, str(out), out, "digitalis-shot"), daemon=True).start()


def to_clipboard(png: Path) -> str:
    """Copy a PNG with wl-copy. Return "", or the reason for the user if that failed."""
    if not shutil.which("wl-copy"):
        return "wl-clipboard isn't installed."
    try:
        with open(png, "rb") as fh:
            subprocess.run(["wl-copy", "--type", "image/png"], stdin=fh, timeout=5, env=_env.child_env(), check=True,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return ""
    except (OSError, subprocess.SubprocessError):
        return "The clipboard didn't take it. Click to open it."
