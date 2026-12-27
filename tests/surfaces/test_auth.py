"""The password prompt (widgets/auth/auth.py) with a made-up polkit.

What is typed reaches only the question that it was typed for. The real card is on an off-screen
display. polkitd, PAM and the session's agent are never used.
"""
from __future__ import annotations

import shutil
import subprocess
import sys

import _rig
from _rig import check, spin

tmp = _rig.sandbox()
if not _rig.display():
    sys.exit(0)
sys.path.insert(0, str(_rig.REPO / "widgets" / "auth"))
import auth  # noqa: E402
from gi.repository import Gdk, Gtk  # noqa: E402

auth.log = lambda *_a: None
auth.LayerShell = None                               # an ordinary window: there is no layer shell here


class Session:
    """PolkitAgent.Session: the test asks the questions and ends it."""
    made: list = []

    def __init__(self, who):
        self.who, self.on, self.answers, self.ended = who, {}, [], False
        Session.made.append(self)

    @classmethod
    def new(cls, ident, _cookie): return cls(auth.identity_name(ident))
    def connect(self, name, fn): self.on[name] = fn
    def initiate(self): pass
    def response(self, text): self.answers.append(text)
    def cancel(self): self.ended = True
    def ask(self, prompt="Password: ", echo=False): self.on["request"](self, prompt, echo)
    def end(self, gained): self.on["completed"](self, gained)


class Reply:
    """The D-Bus call polkitd waits on."""
    def __init__(self): self.said = None
    def return_value(self, _v): self.said = "ok"
    def return_dbus_error(self, _name, _text): self.said = "dismissed"


class Who:
    def __init__(self, name): self.name = name


auth.PolkitAgent = type("PolkitAgent", (), {"Session": Session})
auth.identity_name = lambda who: who.name
auth.LockWatch = type("LockWatch", (), {"__init__": lambda self, changed: None, "locked": lambda self: False})
app = Gtk.Application(application_id=None)
app.register(None)
app.hold()
ui = auth.Prompt(app)
field = ui.entry.get_delegate()


def ask_for(*names):
    spin(0.1)                                        # the last one's card gone
    reply = Reply()
    ui.enqueue(auth.Request("org.test.run", "Authentication is needed", {}, f"c{len(Session.made)}",
                            [Who(n) for n in names], reply))
    spin(2, ui.win.get_mapped)
    spin(0.05)
    return reply, Session.made[-1]


def type_(text, enter=False):
    _rig.keys(*((ord(c), 0) for c in text), *(((Gdk.KEY_Return, 0),) if enter else ()))
    spin(1, (lambda: not ui.entry.get_sensitive()) if enter else (lambda: field.get_text() == text))


# the everyday way: typed before PAM has asked, entered, right
reply, s = ask_for("ct")
type_("pw", enter=True)
check("an answer typed ahead waits", ui.early == "pw" and not s.answers)
s.ask()
check("and is given when PAM asks", s.answers == ["pw"] and ui.early is None)
s.end(True)
check("a right one ends the request", reply.said == "ok" and spin(1, lambda: not ui.win.get_visible()))

# a wrong one is asked again, afresh, and the field takes the next try at once
reply, s = ask_for("ct")
s.ask()
type_("no", enter=True)
s.end(False)
check("a wrong one asks again", spin(1, lambda: Session.made[-1] is not s) and ui.entry.get_sensitive() and reply.said is None)
s = Session.made[-1]
type_("pw", enter=True)
s.ask()
s.end(True)
check("and the next is taken", s.answers == ["pw"] and reply.said == "ok")

# a first question that shows its answer (a name, a code) neither shows nor takes a password typed
# ahead
for enter in (False, True):
    reply, s = ask_for("ct")
    type_("pw", enter=enter)
    s.ask("Token: ", echo=True)
    check(f"a password typed ahead isn't shown (enter: {enter})", field.get_text() == "" and field.get_visibility())
    check(f"nor given (enter: {enter})", s.answers == [] and ui.early is None and ui.entry.get_sensitive())
    type_("123", enter=True)
    check(f"its own answer is (enter: {enter})", s.answers == ["123"])
    ui.cancel()

# another account chosen: what was typed for the first is gone
reply, s = ask_for("ct", "root")
s.ask()
type_("pw")
ui.who_pick.set_selected(1)
s2 = Session.made[-1]
check("choosing another account starts its own session", s2 is not s and s2.who == "root" and s.ended)
check("and the keys go to the field", spin(1, lambda: ui.win.get_focus() is field))
check("the chosen one has the check", all((c.get_opacity() == 1) == (it.get_position() == 1) for it, c in ui.checks.items()))
s2.ask()
check("without the first one's password", field.get_text() == "" and ui.entry.get_sensitive())
ui.cancel()
check("Cancel dismisses", reply.said == "dismissed" and s2.ended)

# a paste goes to the question it was begun for, or nowhere
ui.win.get_clipboard().set("secret")
ui.win.get_primary_clipboard().set("marked")
reply, s = ask_for("ct", "root")
s.ask()
_rig.keys((ord("v"), 4))
check("a password can be pasted", spin(1, lambda: field.get_text() == "secret"))
ui.entry.set_text("")
ok, at = ui.entry.compute_bounds(ui.win)
_rig.click(int(at.get_x() + 60), int(at.get_y() + at.get_height() / 2), button=2)
check("and with the middle button", spin(1, lambda: field.get_text() == "marked"))
# the clipboard's answer waits until the next question
held = []
read = Gdk.Clipboard.read_text_async
Gdk.Clipboard.read_text_async = lambda clip, cancel, done: read(clip, cancel, lambda *a: held.append((done, a)))
for what, then in (("another account is chosen", lambda: ui.who_pick.set_selected(1)),
                   ("it was dismissed and another asks", lambda: (ui.cancel(), ask_for("ct"))),
                   ("a first question shown as typed", lambda: Session.made[-1].ask("Token: ", echo=True))):
    ui.clear()
    held.clear()
    field.emit("paste-clipboard")
    then()
    check(f"({what}: the field waits, and the paste has come)", spin(2, lambda: held and ui.win.get_mapped() and ui.entry.get_sensitive()))
    for done, a in held:
        done(*a)
    check(f"a paste that arrives after {what} is dropped", field.get_text() == "")
Gdk.Clipboard.read_text_async = read
ui.cancel()

# entered, then dismissed before PAM asked: nothing keeps it
reply, s = ask_for("ct")
type_("pw", enter=True)
check("(entered)", ui.early == "pw")
ui.cancel()
check("a dismissed answer isn't kept", ui.early is None and field.get_text() == "" and reply.said == "dismissed")


# the card's edges on whole device pixels: every 4 logical ones on a screen at 1.25 (the first one,
# and the surface so far, at 1), whatever its height
ui.win.set_default_size(1000, 700)
geometry = type("Geometry", (), {"width": 1000, "height": 700})
ui.monitor = lambda: type("Monitor", (), {"get_geometry": lambda self: geometry, "get_scale": lambda self: 1.25})()
for text in ("Short", "A message that goes on for long enough to take a second line of the card, or a third " * 2):
    reply, s = ask_for("ct")
    ui.cancel()
    spin(0.1)
    ui.enqueue(auth.Request("org.test.run", text, {}, "g", [Who("ct")], reply))
    spin(0.3)
    ok, at = ui.card.compute_bounds(ui.win)
    edges = at.get_x(), at.get_y(), at.get_x() + at.get_width(), at.get_y() + at.get_height()
    check(f"on the grid {edges}", ok and all(e % 4 == 0 for e in edges))
    check("and centred", abs(edges[0] + edges[2] - ui.win.get_width()) <= 6 and abs(edges[1] + edges[3] - ui.win.get_height()) <= 10)
    ui.win.get_surface().notify("scale")             # which is 1 here: every pixel is one
    check("until the surface says what it is drawn at", auth.pixels.step(ui.card) == 1)
    ui.cancel()


# whatever it is asked to say, the card is 460 px wide
WORD = "https://example.org/a-path-without-a-space-" + "W" * 120
for msg, cmd, names in ((WORD, WORD * 5, ("ct",)), ("A long message. " * 60, "apt install x " * 50, ("ct",)), ("Short", "", (WORD, "ct")), ("Short", "", (WORD,))):
    ui.enqueue(auth.Request("org.freedesktop.policykit.exec", msg, {"command_line": cmd}, "w", [Who(n) for n in names], Reply()))
    spin(2, ui.win.get_mapped)
    spin(0.1)
    ok, at = ui.card.compute_bounds(ui.win)
    check(f"460 px wide ({at.get_width():.0f}: {msg[:8]}, {len(names)} names)", at.get_width() == auth.CARD_WIDTH)
    ui.cancel()
    spin(0.1)

# all of a command can be read, and no sign in it changes what it looks like or where the field is
def ask_to_run(cmd):
    ui.cancel()
    spin(0.1)
    ui.enqueue(auth.Request("org.freedesktop.policykit.exec", "Short", {"command_line": cmd}, "r", [Who("ct")], Reply()))
    spin(2, ui.win.get_mapped)
    spin(0.3)
    return ui.command.get_text()


check("a short command doesn't scroll", ask_to_run("apt install x") == "apt install x" and not ui.more.get_visible())
long = "sh -c '" + "echo a; " * 200 + "touch HIDDEN; " + "echo b; " * 200 + "'"
check("a long command is all there, and says that it goes on", ask_to_run(long) == long and ui.more.get_visible() and not ui.command.get_layout().is_ellipsized())
_rig.keys((Gdk.KEY_Page_Down, 0), (ord("p"), 0))
check("Page Down reads on, and the field keeps the keys", spin(1, lambda: ui.scroll.get_vadjustment().get_value() > 0 and field.get_text() == "p"))
check("line breaks stay on the line", ask_to_run("sh -c 'a" + "\n" * 60 + "b'") == "sh -c 'a" + "⏎ " * 60 + "b'")
check("and the card on the screen", ui.card.get_height() < 400)
check("a mark that turns the text round is written out", ask_to_run("sh a\u202egpj.b\u202c\u00a0c") == "sh a\\u202egpj.b\\u202c\\u00a0c")
check("an endless one says how much is left out", "[10000 characters aren't shown]" in ask_to_run("x" * (auth.COMMAND_MAX + 10_000)))
ui.cancel()

# a program of anybody's can have any name, so it's shown with its path
theirs = tmp / "gnome-control-center"
shutil.copy("/usr/bin/sleep", theirs)
for exe, want in ((str(theirs), str(theirs)), ("/usr/bin/sleep", None)):
    with subprocess.Popen([exe, "60"]) as p:
        name = auth.asker(auth.Request("org.test.run", "", {"polkit.subject-pid": str(p.pid)}, "n", [], None))[0]
        p.kill()
    check(f"who asks: {name}", name.replace("~", str(auth.HOME), 1) == want if want else "/" not in name)

# the account list shows whole names, whichever is chosen, and a long one chosen doesn't widen the
# card
ui.enqueue(auth.Request("org.test.run", "Short", {}, "l", [Who("ct"), Who("administrator"), Who(WORD)], Reply()))
spin(2, ui.win.get_mapped)
ui.who_pick.activate()
spin(2, lambda: len(ui.checks) == 3 and all(c.get_mapped() for c in ui.checks.values()))
spin(0.2)
names = {c.get_prev_sibling().get_text(): c.get_prev_sibling() for c in ui.checks.values()}
check("the list shows whole names", "administrator" in names and not any(names[n].get_layout().is_ellipsized() for n in ("ct", "administrator")))
ui.who_pick.set_selected([auth.identity_name(i) for i in ui.req.identities].index(WORD))
spin(0.4)
check("a long name chosen: still 460 px", ui.card.compute_bounds(ui.win)[1].get_width() == auth.CARD_WIDTH)
ui.cancel()
spin(0.1)

# however its list is closed, the keys go to the field
for key, name in ((Gdk.KEY_Escape, "Esc"), (Gdk.KEY_Return, "the same account again")):
    reply, s = ask_for("ct", "root")
    ui.who_pick.activate()
    spin(2, lambda: len(ui.checks) == 2 and all(c.get_mapped() for c in ui.checks.values()) and ui.win.get_focus() is not field)
    spin(0.1)
    _rig.keys((key, 0))
    check(f"the list closed by {name}: the keys go to the field", spin(1, lambda: ui.win.get_focus() is field) and reply.said is None)
    ui.cancel()

# The prompt lives as long as the session. A field that lost the window's focus while hidden would
# come up without caret and focus border from the second request on, because GTK sees no change. So
# the focus is dropped as the card closes.
ask_for("ct")
check("up, the field has the focus", ui.win.get_focus() is field)
ui.cancel()
check("gone, nothing has", spin(2, lambda: not ui.win.get_visible() and ui.win.get_focus() is None))

# Closing: first a frame without the card, then the keyboard. At 0 GTK sends no frame, and the card
# would stay until the unmap, 0.6 s after a click on it. Opened again before that frame, the card
# stays.
def closing(again=False):
    ask_for("ct")
    did, frames, real = [], [], (auth.LayerShell, auth.modal)
    auth.LayerShell = type("LayerShell", (), {"is_supported": staticmethod(lambda: True)})
    auth.modal = type("modal", (), {"after_frame": staticmethod(lambda _w, fn: frames.append(fn)),
                                    "let_go": staticmethod(lambda win, done: (did.append(("the keyboard", win.get_opacity())), done()))})
    try:
        ui.cancel()
        spin(1, lambda: frames)
        did.append(("a frame", 0 < ui.win.get_opacity() < 0.01))
    finally:
        auth.LayerShell, auth.modal = real
        if again:
            ask_for("ct")
        auth.modal = type("modal", (), {"let_go": staticmethod(lambda win, done: (did.append(("the keyboard", win.get_opacity())), done()))})
        frames[0]()
        auth.modal = real[1]
    return did


check("a closed card goes in the next frame, and the keyboard after it", closing() == [("a frame", True), ("the keyboard", 0.0)])
check("one asked for again before that stays", closing(again=True) == [("a frame", True)] and ui.win.get_opacity() == 1 and ui.win.get_visible())
ui.cancel()

# nobody may answer: that is said at once, there is nothing to type in, and Enter is CANCEL
reply = Reply()
ui.enqueue(auth.Request("org.test.run", "Short", {}, "n", [], reply))
spin(2, ui.win.get_mapped)
check("nobody to answer: said", ui.status.get_text() == auth.NOBODY and ui.status_rev.get_reveal_child() and not ui.who.get_visible())
check("and nothing to type in", not ui.entry.get_sensitive() and not ui.ok.get_sensitive())
check("Enter takes CANCEL, the lit button", spin(1, lambda: ui.win.get_focus() is ui.no) and ui.no.has_css_class("on"))
_rig.keys((Gdk.KEY_Return, 0))
check("which dismisses it", spin(2, lambda: reply.said == "dismissed"))

# requests that come together are counted
reply, s = ask_for("ct")
check("one alone isn't counted", not ui.nth_lbl.get_visible() and ui.entry.get_sensitive())
for cookie in "ab":
    ui.enqueue(auth.Request("org.test.run", "Another", {}, cookie, [Who("ct")], Reply()))
check("three at once: 1 of 3", ui.nth_lbl.get_visible() and ui.nth_lbl.get_text() == "1 of 3")
ui.dismiss(ui.queue[0])
check("one withdrawn: 1 of 2", ui.nth_lbl.get_text() == "1 of 2")
ui.cancel()
check("the next: 2 of 2", ui.nth_lbl.get_text() == "2 of 2" and ui.req is not None)
ui.cancel()
reply, s = ask_for("ct")
check("and the count starts again", not ui.nth_lbl.get_visible())
ui.cancel()


# hyprpolkitagent takes over: the watch may end only if it did start
def systemctl(code):
    def run(*_a, **_k):
        if code is None:
            raise OSError("no systemctl")
        return auth.subprocess.CompletedProcess([], code, "", "Unit not found")
    return type("subprocess", (), {**vars(auth.subprocess), "run": staticmethod(run)})


real, sys.stderr = auth.subprocess, open("/dev/null", "w")
for code, want in ((0, 3), (5, 1), (None, 1)):
    auth.subprocess = systemctl(code)
    check(f"hyprpolkitagent's start giving {code} exits {want}", auth.fall_back("a test") == want)
    auth.subprocess = real
sys.exit(_rig.done())
