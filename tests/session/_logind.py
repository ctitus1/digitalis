"""logind and polkitd on the rig's system bus, answering without any effect.

They take the calls of Digitalis, hypridle and loginctl, and write each to LOG, one a line.

A suspend goes like logind's up to the moment of sleep: PrepareForSleep, then a wait for the delay
locks (DELAY_MAX_S at most). There it writes "asleep", with what the compositor says of the
session's lock, and wakes. A backlight that a test has put into BACKLIGHT follows SetBrightness.

usage: _logind.py LOG
"""
from __future__ import annotations

import glob
import os
import select
import socket
import sys
import time
from pathlib import Path
import warnings

from gi.repository import Gio, GLib

MANAGER, SESSION, POLKIT = "org.freedesktop.login1.Manager", "org.freedesktop.login1.Session", "org.freedesktop.PolicyKit1.Authority"
REAL = "/org/freedesktop/login1/session/_31"         # the session's own path; "auto" is the caller's name for it
AUTO = "/org/freedesktop/login1/session/auto"


def method(name: str, takes: str = "", gives: str = "") -> str:
    args = "".join(f'<arg type="{t}" direction="{d}"/>' for ts, d in ((takes, "in"), (gives, "out")) for t in ts.split())
    return f'<method name="{name}">{args}</method>'


XML = f"""<node>
<interface name="{MANAGER}">
{method("GetSession", "s", "o")}{method("GetSessionByPID", "u", "o")}{method("GetUser", "u", "o")}
{method("LockSession", "s")}{method("UnlockSession", "s")}{method("Inhibit", "s s s s", "h")}
{method("Suspend", "b")}{method("SuspendWithFlags", "t")}{method("CanSuspend", "", "s")}
{method("ListInhibitors", "", "a(ssssuu)")}<property name="PreparingForSleep" type="b" access="read"/>
<property name="BlockInhibited" type="s" access="read"/>
{method("Reboot", "b")}{method("PowerOff", "b")}{method("SetRebootToFirmwareSetup", "b")}
<signal name="PrepareForSleep"><arg type="b"/></signal>
</interface>
<interface name="{SESSION}">
{method("Lock")}{method("Unlock")}{method("SetLockedHint", "b")}{method("SetIdleHint", "b")}{method("SetBrightness", "s s u")}
<signal name="Lock"/><signal name="Unlock"/>
<property name="LockedHint" type="b" access="read"/><property name="Active" type="b" access="read"/>
<property name="Id" type="s" access="read"/><property name="Type" type="s" access="read"/>
<property name="Class" type="s" access="read"/><property name="State" type="s" access="read"/>
</interface>
<interface name="{POLKIT}">
{method("RegisterAuthenticationAgent", "(sa{sv}) s s")}{method("UnregisterAuthenticationAgent", "(sa{sv}) s")}
{method("RegisterAuthenticationAgentWithOptions", "(sa{sv}) s s a{sv}")}
</interface>
</node>"""
props = {"LockedHint": False, "Active": True, "Id": "1", "Type": "wayland", "Class": "user", "State": "active", "PreparingForSleep": False, "BlockInhibited": ""}
BACKLIGHT = Path("/run/box/backlight")
DELAY_MAX_S = 20
# The locks handed out: the pipe's read end -> (what, who, why, mode, uid, pid).
held: dict[int, tuple] = {}
warnings.simplefilter("ignore", DeprecationWarning)  # the closures' newer names came with a newer PyGObject


def locked() -> str:
    """What a wake-up would show, in Hyprland's words."""
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
            s.settimeout(3)
            s.connect(glob.glob(os.environ["XDG_RUNTIME_DIR"] + "/hypr/*/.socket.sock")[0])
            s.sendall(b"j/locked")
            return "locked" if b"true" in s.recv(4096) else "OPEN"
    except (OSError, IndexError) as e:
        return f"unknown: {e}"


def main() -> None:
    bus = Gio.bus_get_sync(Gio.BusType.SYSTEM)
    log = open(sys.argv[1], "a", buffering=1)
    info = Gio.DBusNodeInfo.new_for_xml(XML)

    def emit(path: str, iface: str, name: str, body: GLib.Variant | None = None) -> None:
        bus.emit_signal(None, path, iface, name, body)

    def inhibitors() -> list[tuple]:
        for fd in [fd for fd in held if select.select([fd], [], [], 0)[0]]:      # readable: let go
            os.close(fd)
            del held[fd]
        return list(held.values())

    def blocked(*_a) -> bool:
        """Signal what is blocked now, as it changes.

        A lock was handed out or released, which hangs up its pipe.
        """
        now = ":".join(sorted({w for what, _, _, mode, _, _ in inhibitors() if mode == "block" for w in what.split(":")}))
        if now != props["BlockInhibited"]:
            props["BlockInhibited"] = now
            emit("/org/freedesktop/login1", "org.freedesktop.DBus.Properties", "PropertiesChanged",
                 GLib.Variant("(sa{sv}as)", (MANAGER, {"BlockInhibited": GLib.Variant("s", now)}, [])))
        return False

    def sleep() -> None:
        if props["PreparingForSleep"]:
            return
        props["PreparingForSleep"] = True
        emit("/org/freedesktop/login1", MANAGER, "PrepareForSleep", GLib.Variant("(b)", (True,)))
        end = time.monotonic() + DELAY_MAX_S

        def look() -> bool:
            if any("sleep" in what.split(":") and mode == "delay" for what, _, _, mode, _, _ in inhibitors()) and time.monotonic() < end:
                return True
            print("asleep", locked(), file=log)
            nap = Path("/run/box/slept")                      # the kernel's own count of it can't be moved in here
            nap.write_text(str(int(nap.read_text() if nap.exists() else 0) + 60))
            GLib.timeout_add(300, back)               # the kernel is back a moment before logind says so
            return False

        def back() -> bool:
            props["PreparingForSleep"] = False
            emit("/org/freedesktop/login1", MANAGER, "PrepareForSleep", GLib.Variant("(b)", (False,)))
            return False
        GLib.timeout_add(20, look)

    def call(_bus, who, path, iface, name, args, inv) -> None:
        a = args.unpack()
        print(name, *a, file=log)
        if name == "Inhibit" and "sleep" in a[0].split(":") and props["PreparingForSleep"]:
            inv.return_dbus_error("org.freedesktop.login1.OperationInProgress",
                                  "The operation inhibition has been requested for is already running")
            return
        if name == "Inhibit":
            r, w = os.pipe()
            pid, = bus.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
                                 "GetConnectionUnixProcessID", GLib.Variant("(s)", (who,)), None, 0, -1, None)
            held[r] = (*a, os.getuid(), pid)
            fds = Gio.UnixFDList.new_from_array([w])         # the list's own from here: closed with it
            inv.return_value_with_unix_fd_list(GLib.Variant("(h)", (0,)), fds)
            GLib.unix_fd_add_full(GLib.PRIORITY_DEFAULT, r, GLib.IOCondition.HUP, blocked)
            blocked()
            return
        out = None
        if name in ("GetSession", "GetSessionByPID"):
            out = GLib.Variant("(o)", (REAL,))
        elif name == "GetUser":
            out = GLib.Variant("(o)", ("/org/freedesktop/login1/user/self",))
        elif name == "ListInhibitors":
            out = GLib.Variant("(a(ssssuu))", (inhibitors(),))
        elif name == "CanSuspend":
            out = GLib.Variant("(s)", ("yes",))
        elif name in ("Suspend", "SuspendWithFlags"):
            sleep()
        elif name == "SetBrightness" and (BACKLIGHT / a[1]).is_dir():
            new = BACKLIGHT / a[1] / "new"                # whole, as sysfs: a reader never finds it empty
            new.write_text(str(a[2]))
            new.replace(BACKLIGHT / a[1] / "brightness")
        elif name in ("LockSession", "Lock"):
            emit(REAL, SESSION, "Lock")
        elif name in ("UnlockSession", "Unlock"):
            emit(REAL, SESSION, "Unlock")
        elif name == "SetLockedHint" and props["LockedHint"] != a[0]:
            props["LockedHint"] = a[0]
            emit(REAL, "org.freedesktop.DBus.Properties", "PropertiesChanged",
                 GLib.Variant("(sa{sv}as)", (SESSION, {"LockedHint": GLib.Variant("b", a[0])}, [])))
        inv.return_value(out)

    def get(_bus, _who, _path, _iface, name) -> GLib.Variant:
        v = props[name]
        return GLib.Variant("b" if isinstance(v, bool) else "s", v)

    for path, iface in (("/org/freedesktop/login1", MANAGER), (REAL, SESSION), (AUTO, SESSION),
                        ("/org/freedesktop/PolicyKit1/Authority", POLKIT)):
        bus.register_object(path, info.lookup_interface(iface), call, get, None)
    for name in ("org.freedesktop.login1", "org.freedesktop.PolicyKit1"):
        bus.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "RequestName",
                      GLib.Variant("(su)", (name, 0)), None, 0, -1, None)
    print("ready", flush=True)
    GLib.MainLoop().run()


main()
