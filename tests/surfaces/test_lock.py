"""The lock screen's attempts against a made-up PAM: the field always comes back.

Nothing is locked. The attempts run without a window, on the real threads and main loop.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import threading
from unittest.mock import MagicMock

import _rig
from _rig import check, spin

tmp = _rig.sandbox()
sys.path.insert(0, str(_rig.REPO / "widgets" / "lock"))
import lock  # noqa: E402
from gi.repository import Gio, GLib  # noqa: E402

lock.log = lambda *_a: None


class Quick:
    """GLib, its seconds a fifth as long."""
    def __getattr__(self, name): return getattr(GLib, name)
    def timeout_add_seconds(self, s, fn, *a): return GLib.timeout_add(int(s * 200), fn, *a)


lock.GLib = Quick()


class Field:
    """A Screen as the attempts see it."""
    def __init__(self, app):
        self.app, self.text, self.on, self.placeholder, self.shook = app, "", True, "Password", 0
        self.entry = self

    def get_text(self): return self.text
    def set_text(self, t): self.text = t
    def busy(self, on): self.on = not on
    def message(self, text): self.said = text
    def ask(self, prompt, echo): self.placeholder = prompt
    def checking(self, dots): self.placeholder = "●" * dots
    def settle(self): self.placeholder = "Password"
    def shake(self): self.shook += 1

    def type(self, text):
        """What a person can do: nothing while the field is off."""
        if self.on:
            self.text = text
            self.app.submit(self)
        return self.on


class CodePam:
    """The right password is "pw"; then a one-time code, "42"."""
    def check(self, _user, secret, talk):
        pw = bytes(secret[:-1])
        code = talk.ask("Code: ", True)
        ok = pw == b"pw" and code is not None and bytes(code[:-1]) == b"42"
        return ok, 0 if ok else 7, "", []


def asked(app):
    return app.talk is not None and app.talk.question is not None


def lock_with(pam):
    app = lock.Lock(None, True)
    app.pam, app.opened = pam, []
    app.unlock = lambda: (app.opened.append(1), app.opening.close())     # the process ends, in real life
    f = Field(app)
    app.screens.append(f)
    return app, f


# a question withdrawn with Esc: its two-minute timer goes with it. Left running, it greyed the
# field out later with no attempt to bring it back: nothing could be typed, and the session stayed
# locked
lock.PAM_ASK_S, lock.PAM_WATCHDOG_S = 1, 1
app, f = lock_with(CodePam())
f.type("pw")
check("the code is asked for", spin(2, lambda: asked(app)) and f.on)
app.escape()
check("Esc brings the password back", spin(2, lambda: app.talk is None) and f.on and f.placeholder == "Password")
spin(0.7)
check("the field stays on after the question's time is up", f.on)
f.type("pw")
spin(2, lambda: asked(app))
f.type("42")
check("and still unlocks", spin(2, lambda: bool(app.opened)))

# a question nobody answers is withdrawn by its timer, and half an answer with it
app, f = lock_with(CodePam())
f.type("pw")
spin(2, lambda: asked(app))
f.text = "4"
check("an unanswered question gives the password back", spin(3, lambda: app.talk is None) and f.on and f.said == lock.SLOW)
check("without what was typed of its answer", f.text == "")


# PAM may say success though its question was taken back (the module asking was optional): that
# attempt is over all the same, and the next one isn't
class OptionalPam:
    ended = 0

    def check(self, _user, secret, talk):
        ok = bytes(secret[:-1]) == b"pw"
        talk.ask("Anything else? ", True)
        lock.time.sleep(0.1)
        OptionalPam.ended += 1
        return ok, 0 if ok else 7, "", []


def taken_back(how):
    app, f = lock_with(OptionalPam())
    ended = OptionalPam.ended
    f.type("pw")
    spin(2, lambda: asked(app))
    talk = app.talk
    if how == "Esc":
        app.escape()
    check(f"a question taken back ({how}) gives the field back", spin(2, lambda: app.talk is None) and f.on
          and f.placeholder == "Password" and not any(talk.secret))
    limit, lock.PAM_ASK_S, app.patience = lock.PAM_ASK_S, 10, 10     # those that follow are answered, on a busy computer too
    f.type("no")
    spin(1, lambda: OptionalPam.ended > ended)
    spin(0.05)
    check(f"and that attempt unlocks nothing ({how})", not app.opened)
    app.escape()
    f.type("pw")
    spin(2, lambda: asked(app))
    f.type("")
    check(f"the next one does ({how})", spin(2, lambda: bool(app.opened)))
    lock.PAM_ASK_S = limit


taken_back("Esc")
taken_back("its timer")


# PAM stuck: the field comes back and that attempt is over. A right password that came through
# minutes later unlocked a laptop its owner had walked away from. The next attempt is given longer,
# so a PAM that is always slow lets its user in
class SlowPam:
    seen: list = []

    def check(self, _user, secret, _talk):
        self.seen.append(secret)
        ok = bytes(secret[:-1]) == b"pw"
        lock.time.sleep(0.3)
        return ok, 0 if ok else 7, "", []


app, f = lock_with(SlowPam())
f.type("pw")
check("off while PAM is asked", not f.on)
check("back when PAM is silent", spin(2, lambda: f.on) and f.said == lock.SLOW)
check("the password given up on is wiped", not any(SlowPam.seen[0]))
f.type("wrong")
spin(0.2)
check("the right password, too late, unlocks nothing", not app.opened and not f.on)
check("the next attempt is waited for longer", spin(2, lambda: f.on) and f.said == lock.WRONG and not app.opened)
f.type("pw")
check("so a slow PAM lets its user in", spin(2.5, lambda: bool(app.opened)))


# Esc gives a check up, but only once PAM has had time to say no: it is no way round the wait after
# a wrong one
now = [lock.seconds()]
seconds, lock.seconds = lock.seconds, lambda: now[0]
app, f = lock_with(SlowPam())
f.type("pw")
app.escape()
check("Esc does nothing right after Enter", not f.on and app.talk is not None)
now[0] += lock.PAM_ESC_S
app.escape()
check("and gives the field back later", f.on and app.talk is None)
spin(0.5)
check("that attempt unlocks nothing", not app.opened)


# PAM that goes on talking and never comes to an end
class ChattyPam:
    def check(self, _user, _secret, talk):
        while not talk.over:
            talk.show("Place your finger on the reader", False)
            lock.time.sleep(0.05)
        return False, 7, "", []


app, f = lock_with(ChattyPam())
f.type("pw")
spin(0.5)
check("one that goes on talking is waited for", not f.on)
now[0] += lock.PAM_LIMIT_S
check("not for ever", spin(1, lambda: f.on) and f.said == lock.SLOW)
lock.seconds = seconds


# the machine sleeps while a password is checked: it must not open to whoever wakes it. logind says
# so before (its real signal, on a bus of the test's own); a password entered after that is seen by
# the clocks
class HeldPam:
    """The right password is "pw", once `go` is set."""
    def __init__(self): self.go, self.ended = threading.Event(), 0

    def check(self, _user, secret, _talk):
        ok = bytes(secret[:-1]) == b"pw"
        self.go.wait(5)
        self.ended += 1
        return ok, 0 if ok else 7, "", []


# a stopped `digitalis sleep`, or guard, still has the lock that a password needs to open with
app, f = lock_with(HeldPam())
app.on_sleep(False)
f.type("pw")
app.pam.go.set()
other, looks = lock.sleeping.hold(shared=True), []
retire, lock.sleeping.retire = lock.sleeping.retire, lambda seen, _pids: looks.append(seen) or (other.close() if seen else 7)
spin(0.3)
app.look()
app.look()
app.look()
check("a right password waits for it, it is ended at the second look, and the password opens", looks == [None, 7] and bool(app.opened))
lock.sleeping.retire = retire


# a right answer that comes after its time, but before its timer
app, f = lock_with(HeldPam())
f.type("pw")
app.talk.until = lock.seconds()
app.pam.go.set()
check("a right answer after its time opens nothing", spin(1, lambda: f.on) and not app.opened and f.said == lock.SLOW)


# with a monitor there and a field on none, `digitalis lock` hears nothing: another lock screen
# takes over
r, app.ready = lock.os.pipe()
lock.os.set_blocking(r, False)
Gdk, monitors = lock.Gdk, [1]
lock.Gdk = MagicMock()
lock.Gdk.Display.get_default().get_monitors().get_n_items = lambda: monitors[0]
app.beat()
app.screens, was = [], app.screens
app.beat()
check("no beat without a field", lock.os.read(r, 9) == b"1")
monitors[0] = 0
app.beat()
check("but with no monitor either, yes", lock.os.read(r, 9) == b"1")
app.screens, lock.Gdk = was, Gdk


def bus():
    """A system bus for this test alone, with a logind on it that only says PrepareForSleep."""
    conf = tmp / "bus.conf"
    conf.write_text(f'''<busconfig><listen>unix:path={tmp}/bus</listen><policy context="default"><allow own="*"/>
        <allow send_destination="*"/><allow receive_sender="*"/></policy></busconfig>''')
    _rig.child("dbus-daemon", "--nofork", "--nopidfile", f"--config-file={conf}")
    spin(3, lambda: (tmp / "bus").exists())
    os.environ["DBUS_SYSTEM_BUS_ADDRESS"] = f"unix:path={tmp}/bus"
    c = Gio.DBusConnection.new_for_address_sync(os.environ["DBUS_SYSTEM_BUS_ADDRESS"], Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT
                                                | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION, None, None)
    c.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "RequestName",
                GLib.Variant("(su)", ("org.freedesktop.login1", 0)), None, Gio.DBusCallFlags.NONE, 2000, None)
    xml = """<node><interface name="org.freedesktop.login1.Manager"><property name="PreparingForSleep" type="b" access="read"/>
             </interface></node>"""
    add = getattr(c, "register_object_with_closures2", None) or c.register_object
    add("/org/freedesktop/login1", Gio.DBusNodeInfo.new_for_xml(xml).interfaces[0], None,
        lambda *_a: GLib.Variant("b", True), None)
    return lambda going: c.emit_signal(None, "/org/freedesktop/login1", "org.freedesktop.login1.Manager", "PrepareForSleep",
                                       GLib.Variant("(b)", (going,)))


lock.PAM_WATCHDOG_S = 25                             # 5 s here: not what ends these
app, f = lock_with(HeldPam())
sleeps = app.on_sleep
if shutil.which("dbus-daemon"):
    # the real question and signals. (Lock.build does the first step)
    sleeps = bus()
    app.await_sleep(True)
    logind = lock.Logind(app.on_sleep)
    f.text = "half"
    check("a lock put up for a sleep hears of it", spin(3, lambda: f.text == "") and app.going)
    sleeps(False)
    check("and that it is over", spin(2, lambda: not app.going))
f.type("pw")
talk = app.talk
sleeps(True)
check("going to sleep ends a check", spin(2, lambda: app.talk is None) and f.on and not any(talk.secret))
app.pam.go.set()
spin(1, lambda: app.pam.ended)
spin(0.05)
check("which then unlocks nothing", not app.opened)
f.type("pw")
spin(0.4)
check("a right password waits while the machine goes to sleep", app.pam.ended == 2 and not app.opened and app.talk is not None)
sleeps(False)
check("and opens as it stays up after all", spin(2, lambda: bool(app.opened)))
# test_lock_model.py has every other order of these

# the clocks tell of a sleep by themselves, a short one too
real, sleeping = lock.time, lock.sleeping


def slept_through(what, after):
    app, f = lock_with(HeldPam())
    f.type("pw")
    sleeping.time = type("Slept", (), {"__getattr__": lambda _s, n: getattr(real, n), "clock_gettime":
                                   lambda _s, c: real.clock_gettime(c) + (c == real.CLOCK_BOOTTIME) * after})()
    app.pam.go.set()
    check(f"a check from before {what} unlocks nothing", spin(2, lambda: app.talk is None) and not app.opened and f.on)
    f.type("pw")
    check(f"the password after {what} does", spin(2, lambda: bool(app.opened)))
    sleeping.time = real


slept_through("a short sleep", 0.05)
slept_through("a long one", 4000)
check("read twice, the clocks say the same", all(abs(lock.slept() - lock.slept()) < lock.SLEPT_S / 5 for _ in range(2000)))


class NoClock:
    """The clocks can't be read."""
    CLOCK_BOOTTIME = CLOCK_MONOTONIC = 0
    monotonic, sleep = real.monotonic, real.sleep
    def clock_gettime(self, _c): raise OSError(22, "Invalid argument")


sleeping.time = NoClock()
app, f = lock_with(HeldPam())
app.pam.go.set()
f.type("pw")
check("without clocks a password still unlocks", spin(2, lambda: bool(app.opened)))
app, f = lock_with(HeldPam())
app.on_sleep(True)
f.text = "half"
app.on_sleep(False)
check("and what was typed goes once logind says that the machine is back", f.text == "" and not app.going)
sleeping.time = real

# `digitalis sleep` has seen the session locked, and logind has said nothing yet
app, f = lock_with(HeldPam())
app.unlock = lambda: app.opened.append(1)
app.pam.go.set()
going = sleeping.hold()
f.type("pw")
spin(0.3)
app.look()
check("nothing opens while the machine is being sent to sleep", app.pam.ended and not app.opened and app.talk is not None)
going.close()
app.look()
check("and it does when that came to nothing", bool(app.opened))
check("after which the machine isn't sent to sleep on an old word", sleeping.hold() is None)
app.opening.close()

# logind has to have been asked before a password opens a lock that may be there for a sleep
app = lock.Lock(None, False)
app.opened, app.unlock, app.pam = [], lambda: (app.opened.append(1), app.opening.close()), HeldPam()
app.pam.go.set()
app.prepare = app.hold = lambda: None
f = Field(app)
app.screens.append(f)
Instance = type("Instance", (), {"new": classmethod(lambda c: c()), "connect": lambda *_a: 0, "lock": lambda _s: True})
library, lock.Gtk4SessionLock = lock.Gtk4SessionLock, type("Lib", (), {"Instance": Instance, "is_supported": staticmethod(lambda: True)})
logind, lock.Logind = lock.Logind, lambda _heard: None
app.build(None)
lock.Gtk4SessionLock, lock.Logind = library, logind
f.type("pw")
spin(0.4)
check("a right password waits for logind's first answer", app.pam.ended and not app.opened)
app.on_sleep(None)
check("which can't be had: it is asked for again", f.on and f.said == lock.SLOW and not app.opened)
f.type("pw")
check("and opens", spin(1, lambda: bool(app.opened)))

app, f = lock_with(HeldPam())                        # the main loop held up past PAM's time, its answer waiting
app.patience = 1                                     # 0.2 s here
f.type("pw")
app.pam.go.set()
lock.time.sleep(0.4)
check("a right password past its time unlocks nothing", spin(2, lambda: f.on) and not app.opened and f.said == lock.SLOW)
f.type("pw")
check("and the next one does", spin(2, lambda: bool(app.opened)))

# A log on a full disk raises nothing, also as the process ends. The exit status would be 120, and
# another lock screen would come up over an open session.
if os.path.exists("/dev/full"):
    with open("/dev/full", "w") as full:
        r = subprocess.run([sys.executable, "-c", "import sys; sys.path.insert(0, sys.argv[1]); import lock; lock.log('x', 1)",
                            str(_rig.REPO / "widgets" / "lock")], stderr=full)
    check("a log that can't be written changes nothing", r.returncode == 0)


# PAM failing in any way is a wrong password, not a dead field
class BrokenPam:
    def check(self, *_a):
        raise OSError("no such library")


app, f = lock_with(BrokenPam())
f.type("pw")
check("a broken PAM gives the field back", spin(2, lambda: f.on and f.shook == 1) and not app.opened)

# The conversation itself, through the real libpam with a service of the test's own: a script that
# knows the password. No account of this machine is asked about, and nothing is logged as a failure.
svc = tmp / "pam"
svc.mkdir()
(svc / "ask").write_text('#!/bin/sh\nread -r p; [ "$p" = "pw é" ]\n')
(svc / "ask").chmod(0o755)
(svc / "test").write_text(f"auth required pam_exec.so quiet expose_authtok {svc}/ask\n")
pam = lock.Pam("test")
if hasattr(pam.pam, "pam_start_confdir"):
    real = pam.pam

    class Lib:
        def __getattr__(self, name): return getattr(real, name)

        def pam_start(self, service, user, conv, handle):
            return real.pam_start_confdir(service, user, conv, str(svc).encode(), handle)
    pam.pam = Lib()

    def ask(password, over=False):
        secret = bytearray(password.encode() + b"\0")
        talk = lock.Talk(app, secret)
        talk.over = over                             # alone: end() wipes the password as well, wrong for that
        return pam.check("nobody", secret, talk)
    check("PAM takes the right password", ask("pw é")[0])
    check("and no other", not ask("pw")[0])
    check("an attempt that is over tells PAM nothing", not ask("pw é", over=True)[0])

# A monitor that goes while its lock screen is made: the window is hidden, or Hyprland crashes.
for stays in (True, False):
    win, monitor = MagicMock(), MagicMock()
    # only at the sync does GTK hear of it
    win.get_display().sync.side_effect = lambda m=monitor, keep=stays: m.is_valid.configure_mock(return_value=keep)
    lock.Lock.still_there(MagicMock(), win, monitor)
    check(f"a monitor that {'stays' if stays else 'has gone'}: its window is {'shown' if stays else 'hidden'}",
          [c.args for c in win.set_visible.call_args_list] == ([] if stays else [(False,)]))

sys.exit(_rig.done())
