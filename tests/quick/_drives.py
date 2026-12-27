"""Made-up drives for the panels, in place of GVfs's: no stick is plugged in, and nothing is mounted."""
from gi.repository import Gio, GLib


class Drive:
    def __init__(self, inside: bool = False) -> None:
        self.inside, self.busy = inside, False
        self.volumes: list[Volume] = []

    is_removable = can_eject = lambda self: not self.inside
    is_media_removable = can_stop = lambda self: False

    def eject_with_operation(self, _flags, _op, _cancel, done) -> None:
        self.done = done

    def eject_with_operation_finish(self, _result) -> bool:
        if self.busy:
            raise GLib.Error("Device or resource busy", GLib.quark_to_string(Gio.io_error_quark()), Gio.IOErrorEnum.BUSY)
        for v in self.volumes:
            v.mounted = False
        return True


class Volume:
    """What Gio.Volume answers. It's its own mount."""

    def __init__(self, name: str, path: str, mounted: bool = False, inside: bool = False, drive: Drive | None = None) -> None:
        self.name, self.path, self.mounted, self.drive = name, path, mounted, drive or Drive(inside)
        self.drive.volumes.append(self)

    get_name = lambda self: self.name
    get_drive = lambda self: self.drive
    get_identifier = lambda self, kind: f"/dev/{self.name}" if kind == "unix-device" else None
    can_mount = should_automount = lambda self: True
    get_mount = lambda self: self if self.mounted else None
    get_root = get_default_location = lambda self: Gio.File.new_for_path(self.path)

    def mount(self, _flags, _op, _cancel, done) -> None:
        self.done = done

    def mount_finish(self, _result) -> bool:
        self.mounted = True
        return True


class Monitor:
    def __init__(self, *volumes: Volume) -> None:
        self.volumes = volumes

    def get_volumes(self) -> list[Volume]:
        return list(self.volumes)
