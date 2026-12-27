"""USB sticks, disks, cards and phones: a card when one comes, and open and eject in SYSTEM.

GVfs and udisks do the work, as in GNOME. Nothing is mounted until somebody opens it, so what was
only plugged in can be pulled out at any time.
"""
from __future__ import annotations

import os
import shutil
import sys
import threading

from gi.repository import Gio, GLib, Gtk

from common import labels, notify, procs

from .core import bg, launch
from .ui import G, Keyed, box, button, item, lbl, section

_monitor: Gio.VolumeMonitor | None = None
_shown: list["Shelf"] = []                      # they follow what comes and goes
_busy: dict[str, str] = {}                      # a volume being opened or ejected -> the word for it


def follow() -> bool:
    """Begin to follow the drives. It starts GVfs's monitors, so the bar's panels come first."""
    global _monitor
    _monitor = Gio.VolumeMonitor.get()
    _monitor.connect("volume-added", lambda _m, v: (_changed(), _came(v)))
    for what in ("volume-removed", "volume-changed", "mount-added", "mount-removed", "drive-disconnected"):
        _monitor.connect(what, lambda *_: _changed())
    _changed()
    return False


def key(v: Gio.Volume) -> str:
    return v.get_identifier("unix-device") or v.get_identifier("uuid") or v.get_name()


def comes_out(v: Gio.Volume) -> bool:
    """Return whether it's a stick, a card, an outside disk, a disc or a phone, and not a disk of the computer's own."""
    if d := v.get_drive():
        return d.is_removable() or d.is_media_removable() or d.can_stop()
    root = v.get_activation_root()                   # phones and cameras have no drive
    return bool(root) and root.get_uri_scheme() in ("mtp", "gphoto2", "afc")


def there() -> dict[str, Gio.Volume]:
    """Return what can be taken out again."""
    return {key(v): v for v in _monitor.get_volumes() if comes_out(v) and (v.can_mount() or v.get_mount())} if _monitor else {}


def _changed() -> None:
    for shelf in _shown:
        shelf.refresh()


def _set_busy(k: str, word: str) -> None:
    if word:
        _busy[k] = word
    else:
        _busy.pop(k, None)
    _changed()


def _say(k: str, title: str, body: str = "", clicked=None) -> None:
    """Show a card in place of the last one of this volume. A click on it runs `clicked` on the UI thread."""
    def work() -> None:
        actions = (("default", "Open"),) if clicked else ()
        if notify.ask(title, body, actions, subject="Drive", tag=f"digitalis-drive-{k}") == "default" and clicked:
            GLib.idle_add(lambda: (clicked(), False)[1])
    threading.Thread(target=work, daemon=True).start()


def _came(v: Gio.Volume) -> None:
    if key(v) in there() and v.should_automount() and not v.get_mount():       # not one that was only formatted
        _say(key(v), f"{v.get_name()} is plugged in", "Click to open it.", lambda: open_it(key(v)))


# ── open
def open_it(k: str) -> None:
    """Show a volume in Files, and mount it first if it isn't."""
    v = there().get(k)
    if v is None or k in _busy:
        return
    if m := v.get_mount():
        return _show(m)

    def done(_v, result) -> None:
        try:
            v.mount_finish(result)
        except GLib.Error as e:
            # FAILED_HANDLED: the password window was closed. ALREADY_MOUNTED: something else was quicker.
            if not e.matches(Gio.io_error_quark(), Gio.IOErrorEnum.FAILED_HANDLED) and not v.get_mount():
                _failed(k, f"{v.get_name()} couldn't be opened", e)
        _set_busy(k, "")
        if m := v.get_mount():
            _show(m)
    _set_busy(k, "opening…")
    v.mount(Gio.MountMountFlags.NONE, Gtk.MountOperation(), None, done)       # it asks for an encrypted one's password


def _show(m: Gio.Mount) -> None:
    where = m.get_default_location()
    if shutil.which("nautilus"):
        launch("nautilus", "--new-window", where.get_uri())
    else:
        launch("xdg-open", where.get_path() or where.get_uri())


# ── eject
def eject(k: str) -> None:
    """Write out what is left, unmount, and switch the drive off if it can be. Then say so."""
    v = there().get(k)
    if v is None or k in _busy:
        return
    name, drive, m = v.get_name(), v.get_drive(), v.get_mount()
    path = m.get_root().get_path() if m else None
    if drive and drive.can_eject():
        go, finish = drive.eject_with_operation, drive.eject_with_operation_finish
    elif drive and drive.can_stop():
        go, finish = drive.stop, drive.stop_finish
    elif v.can_eject():
        go, finish = v.eject_with_operation, v.eject_with_operation_finish
    elif m:
        go, finish = m.unmount_with_operation, m.unmount_with_operation_finish
    else:
        return

    def done(_src, result) -> None:
        try:
            finish(result)
        except GLib.Error as e:
            if path and e.matches(Gio.io_error_quark(), Gio.IOErrorEnum.BUSY):
                bg(lambda: users(path), lambda names: _in_use(k, name, names))
            else:
                _failed(k, f"{name} couldn't be ejected", e)
        else:
            _say(k, f"{name} can be taken out")
        _set_busy(k, "")
    _set_busy(k, "ejecting…")
    go(Gio.MountUnmountFlags.NONE, None, None, done)


def _in_use(k: str, name: str, names: object) -> None:
    who = " and ".join(filter(None, (", ".join(names[:-1]), names[-1]))) if names and isinstance(names, list) else "a program"
    _say(k, f"{name} is still in use", f"By {who}. Close {'them' if ' and ' in who else 'it'}, and eject again.")


def _failed(k: str, title: str, e: GLib.Error) -> None:
    print(f"quick: drives: {title}: {e.message}", file=sys.stderr, flush=True)
    _say(k, title, e.message)


def users(path: str) -> list[str]:
    """Return the programs that have a file or their folder below `path`."""
    found = set()
    for p in procs.everyone():
        try:
            links = [f"/proc/{p}/cwd", *(f"/proc/{p}/fd/{fd}" for fd in os.listdir(f"/proc/{p}/fd"))]
        except OSError:                              # another user's, or it has ended
            continue
        for link in links:
            try:
                at = os.readlink(link)
                if at == path or at.startswith(f"{path}/"):
                    found.add(procs.name(p))
                    break
            except OSError:
                continue
    return sorted(found - {""})                       # one that has ended meanwhile has no name


class Shelf(Gtk.Box):
    """The drives in a panel: a row opens one, and EJECT is beside it while it's mounted. Hidden without any."""

    def __init__(self, close) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        self.close = close
        self.append(section("DRIVES"))
        holder = box(True, 2)
        self.append(holder)
        self.rows = Keyed(holder)
        _shown.append(self)
        self.refresh()

    def refresh(self) -> None:
        now = there()
        self.set_visible(bool(now))
        self.rows.sync(list(now), self.make, lambda k, parts: self.fill(now[k], *parts))

    def make(self, k: str) -> tuple:
        free = lbl("", "quick-tag")
        row, tag = item(G["usb"], "", "", False, lambda: (self.close(), open_it(k)), extra=free)
        out = button("EJECT", "quick-btn", lambda: eject(k))
        line = box(spacing=8)
        row.set_hexpand(True)
        line.append(row)
        line.append(out)
        return line, (k, row, tag, free, out)

    def fill(self, v: Gio.Volume, k: str, row: Gtk.Button, tag: Gtk.Label, free: Gtk.Label, out: Gtk.Button) -> None:
        inner, m, word = row.get_child(), v.get_mount(), _busy.get(k, "")
        inner.get_first_child().get_next_sibling().set_text(v.get_name())
        tag.set_text(word.upper() or ("" if m else "OPEN"))
        tag.set_visible(bool(tag.get_text()))
        out.set_visible(bool(m) and not word)
        path = m.get_root().get_path() if m else None
        if not path:
            return free.set_text("")

        def show(st: object) -> None:                 # an Exception if it has just gone
            free.set_text(f"{labels.capacity(st.f_bavail * st.f_frsize)} free" if isinstance(st, os.statvfs_result) else "")
        bg(lambda: os.statvfs(path), show)           # on a thread: a failing disk can take long
