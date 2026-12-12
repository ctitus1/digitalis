#!/usr/bin/env python3
"""digitalis-auth: the session's polkit authentication agent, the password prompt behind pkexec,
Settings, package tools and anything else that asks for an administrator. It replaces
hyprpolkitagent (a Qt dialog that ignores the theme) with a card in the console's style: the screen
dims, a graphite card with a slanted AUTHENTICATE tab says what is asking (and the command, for
pkexec), and one password field takes the keyboard. Enter authenticates, Esc or CANCEL dismisses,
a wrong password shakes the field and asks again. Requests that arrive together are shown in turn,
and none while the screen is locked: they wait for the unlock.

Resident: registered with polkitd for this login session at start (`digitalis auth start`, at login),
and again whenever polkitd restarts (a package upgrade does). If it can't register, or the system
lacks what it needs (gir1.2-polkit-1.0), it starts hyprpolkitagent instead and exits with status 3,
so the session always has an agent.
Signals: SIGUSR2 reload style (mode switch) · SIGTERM quit
"""
from __future__ import annotations

import math
import os
import re
import signal
import subprocess
import sys
import time
from pathlib import Path

EXIT_HANDED_OVER = 3                # hyprpolkitagent was started in our place (bin/digitalis auth_watch)


def fall_back(why: str) -> None:
    """Hand the session to hyprpolkitagent. The caller then exits with EXIT_HANDED_OVER."""
    print(f"digitalis-auth: {why}; starting hyprpolkitagent instead", file=sys.stderr, flush=True)
    try:
        subprocess.run(["systemctl", "--user", "start", "hyprpolkitagent"], timeout=10, check=False)
    except (OSError, subprocess.SubprocessError) as e:
        print(f"digitalis-auth: hyprpolkitagent didn't start either ({e})", file=sys.stderr, flush=True)


sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # widgets/: common
from common import env as _env  # noqa: E402  (first: gtk4-layer-shell must load before GTK)

_env.preload_layer_shell()

try:
    import gi
    gi.require_version("Gtk", "4.0")
    gi.require_version("Polkit", "1.0")
    gi.require_version("PolkitAgent", "1.0")
    from gi.repository import Gio, GLib, Gtk, Polkit, PolkitAgent
except (ImportError, ValueError) as e:            # a system without gir1.2-polkit-1.0 (it comes with GNOME only)
    fall_back(f"can't load polkit's GObject bindings ({e}; package gir1.2-polkit-1.0)")
    sys.exit(EXIT_HANDED_OVER)
from common import modal  # noqa: E402  (a layer holding the keyboard puts Hyprland's binds aside)
try:
    gi.require_version("Gtk4LayerShell", "1.0")
    from gi.repository import Gtk4LayerShell as LayerShell  # noqa: E402
except (ValueError, ImportError):
    LayerShell = None

HOME = Path.home()
CONF = Path(os.environ.get("XDG_CONFIG_HOME", HOME / ".config"))
CURRENT = CONF / "digitalis" / "current"
# a card arriving: the value every Digitalis card uses (widgets/common/labels.py PANEL_MS, and --panel
# in templates/hud.css). Kept as a number here so the password prompt imports nothing of ours.
PANEL_MS = 150
CARD_WIDTH = 460
RUN = _env.runtime_dir()
OBJECT_PATH = "/org/digitalis/PolicyKit1/AuthenticationAgent"
SHAKE_S = 0.32
WRONG = "Wrong password, try again"
LOCKERS = ("hyprlock", "swaylock", "gtklock")   # lock screens besides ours (widgets/lock)
# an executable that names a language, not the program: the header says the action instead
INTERPRETER = re.compile(r"(python|perl|ruby|node|bash|dash|sh|zsh|gjs|lua|java)[\d.]*")


def log(*a) -> None:
    print("digitalis-auth:", *a, file=sys.stderr, flush=True)


def lbl(text: str, cls: str = "", xalign: float = 0.0, wrap: bool = False) -> Gtk.Label:
    # plain text, never Pango markup: the message carries words of the caller's choosing (pkexec's
    # command line), and markup in them must show as typed
    w = Gtk.Label(label=text, xalign=xalign, use_markup=False)
    if cls:
        for c in cls.split():
            w.add_css_class(c)
    if wrap:
        w.set_wrap(True)
        w.set_max_width_chars(52)
    return w


def box(vertical: bool = False, spacing: int = 0, cls: str = "") -> Gtk.Box:
    b = Gtk.Box(orientation=Gtk.Orientation.VERTICAL if vertical else Gtk.Orientation.HORIZONTAL,
                spacing=spacing)
    if cls:
        b.add_css_class(cls)
    return b


def identity_name(ident) -> str:
    if isinstance(ident, Polkit.UnixUser):
        return ident.get_name() or str(ident.get_uid())
    if isinstance(ident, Polkit.UnixGroup):
        return f"group {ident.get_gid()}"
    return ident.to_string()


AGENT_XML = """
<node>
  <interface name="org.freedesktop.PolicyKit1.AuthenticationAgent">
    <method name="BeginAuthentication">
      <arg type="s" name="action_id" direction="in"/>
      <arg type="s" name="message" direction="in"/>
      <arg type="s" name="icon_name" direction="in"/>
      <arg type="a{ss}" name="details" direction="in"/>
      <arg type="s" name="cookie" direction="in"/>
      <arg type="a(sa{sv})" name="identities" direction="in"/>
    </method>
    <method name="CancelAuthentication">
      <arg type="s" name="cookie" direction="in"/>
    </method>
  </interface>
</node>
"""


def to_identity(kind: str, d: dict):
    if kind == "unix-user" and "uid" in d:
        return Polkit.UnixUser.new(int(d["uid"]))
    if kind == "unix-group" and "gid" in d:
        return Polkit.UnixGroup.new(int(d["gid"]))
    if kind == "unix-netgroup" and "name" in d:
        return Polkit.UnixNetgroup.new(str(d["name"]))
    return None


def asker(req: "Request") -> tuple[str, str]:
    """(what the header names, the command line or ''). For pkexec, what it will run, from the
    details it gives polkitd (polkit.subject-pid is pkexec's parent, a shell, never pkexec itself).
    For anything else the asking process's executable, which unlike its argv[0] it can't rename;
    for a script that is the interpreter, which says nothing, so then the action's own name."""
    tail = req.action_id.split(".")[-1].replace("-", " ")
    if req.action_id == "org.freedesktop.policykit.exec":
        return "pkexec", req.details.get("command_line") or req.details.get("program", "")
    try:
        exe = Path(os.readlink(f"/proc/{int(req.details.get('polkit.subject-pid', ''))}/exe")).name
    except (OSError, ValueError):
        return tail, ""
    exe = exe.removesuffix(" (deleted)")
    return (tail if INTERPRETER.fullmatch(exe) else exe), ""


def lock_screen_running() -> bool:
    """A lock screen of ours or a usual one is running as this user (a scan of /proc: done only
    when a request arrives or the hint changes, and every 2 s while requests wait)."""
    uid = os.getuid()
    for d in Path("/proc").iterdir():
        if not d.name.isdigit():
            continue
        try:
            if d.stat().st_uid != uid:
                continue
            argv = (d / "cmdline").read_bytes().split(b"\0")
        except OSError:
            continue
        if not argv or not argv[0]:
            continue
        if Path(argv[0].decode(errors="replace")).name in LOCKERS:
            return True
        if any(a.endswith(b"widgets/lock/lock.py") for a in argv[1:3]) and b"--preview" not in argv:
            return True
    return False


class LockWatch:
    """Whether the screen is locked: logind's LockedHint for this session (widgets/lock sets it while
    it holds the lock), believed only while a lock screen runs, so a hint left set by one that died
    can't hold the prompts back for good. Calls `changed` when the hint moves."""

    def __init__(self, changed):
        self.changed = changed
        self.hint = False
        self.proxy = None
        try:
            bus = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
            sid = os.environ.get("XDG_SESSION_ID") or "auto"
            (path,) = bus.call_sync("org.freedesktop.login1", "/org/freedesktop/login1", "org.freedesktop.login1.Manager",
                                    "GetSession", GLib.Variant("(s)", (sid,)), GLib.VariantType("(o)"),
                                    Gio.DBusCallFlags.NONE, 2000, None).unpack()
            self.proxy = Gio.DBusProxy.new_sync(bus, Gio.DBusProxyFlags.NONE, None, "org.freedesktop.login1", path,
                                                "org.freedesktop.login1.Session", None)
            v = self.proxy.get_cached_property("LockedHint")
            self.hint = bool(v.unpack()) if v is not None else False
            self.proxy.connect("g-properties-changed", self.on_props)
        except GLib.Error as e:
            log("no logind session to watch (prompts are not held back while locked):", e.message)

    def on_props(self, _proxy, changed, _invalidated) -> None:
        v = changed.lookup_value("LockedHint", None)
        if v is not None and bool(v.unpack()) != self.hint:
            self.hint = bool(v.unpack())
            self.changed()

    def locked(self) -> bool:
        return self.hint and lock_screen_running()


class Request:
    """One BeginAuthentication from polkitd: what is asking, who may answer, and the D-Bus call
    to answer when it ends."""

    def __init__(self, action_id, message, details: dict, cookie, identities: list, invocation):
        self.action_id, self.message, self.cookie = action_id, message, cookie
        self.details = dict(details or {})
        # yourself first: the usual answer is your own password
        me = os.environ.get("USER", "")
        self.identities = sorted(identities or [], key=lambda i: identity_name(i) != me)
        self.invocation = invocation
        self.done = False

    def reply(self, ok: bool) -> None:
        """Answer polkitd. A password that worked was already reported by the helper; this only
        ends the call. Anything else is a dismissal (pkexec: "Request dismissed")."""
        if self.invocation is None:
            return
        inv, self.invocation = self.invocation, None
        if ok:
            inv.return_value(None)
        else:
            inv.return_dbus_error("org.freedesktop.PolicyKit1.Error.Cancelled",
                                  "Authentication dialog was dismissed by the user")


class Agent:
    """polkit's authentication agent interface, on the system bus. Not PolkitAgent.Listener: its
    async vfunc lost the C callback's user_data on the way through Python, and libpolkit-agent
    crashed on it the moment a request ended (after the password, or on Cancel)."""

    def __init__(self, ui: "Prompt"):
        self.ui = ui
        self.bus = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
        info = Gio.DBusNodeInfo.new_for_xml(AGENT_XML).interfaces[0]
        reg = getattr(self.bus, "register_object_with_closures2", None) or self.bus.register_object
        self.reg_id = reg(OBJECT_PATH, info, self.on_call, None, None)
        self.polkitd = self.owner()

    def owner(self) -> str:
        try:
            return self.bus.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
                                      "GetNameOwner", GLib.Variant("(s)", ("org.freedesktop.PolicyKit1",)),
                                      GLib.VariantType("(s)"), Gio.DBusCallFlags.NONE, 2000, None).unpack()[0]
        except GLib.Error:
            return ""

    def on_call(self, _conn, sender, _path, _iface, method, params, invocation) -> None:
        if sender != self.polkitd:
            self.polkitd = self.owner()              # polkitd may have restarted
            if sender != self.polkitd:
                invocation.return_dbus_error("org.freedesktop.PolicyKit1.Error.Failed", "only polkitd may ask")
                return
        if method == "BeginAuthentication":
            action_id, message, _icon, details, cookie, idents = params.unpack()
            ids = [i for i in (to_identity(k, d) for k, d in idents) if i is not None]
            self.ui.enqueue(Request(action_id, message, details, cookie, ids, invocation))
        elif method == "CancelAuthentication":
            (cookie,) = params.unpack()
            for req in [self.ui.req, *self.ui.queue]:
                if req is not None and req.cookie == cookie:
                    self.ui.dismiss(req)
            invocation.return_value(None)
        else:
            invocation.return_dbus_error("org.freedesktop.DBus.Error.UnknownMethod", method)


class Registration:
    """Our place with polkitd, kept. polkitd holds its agents in memory only, and every upgrade of
    the package restarts it (polkitd.postinst: try-restart): libpolkit-agent's own listener
    registers again when polkitd's name gets a new owner, and this agent, not being one, does the
    same itself. What the old polkitd asked is void; its requests are dropped."""

    def __init__(self, agent: Agent, ui: "Prompt", gave_up):
        self.agent, self.ui, self.gave_up = agent, ui, gave_up
        sid = os.environ.get("XDG_SESSION_ID")
        self.subject = Polkit.UnixSession.new(sid) if sid else Polkit.UnixSession.new_for_process_sync(os.getpid(), None)
        self.authority = Polkit.Authority.get_sync(None)
        self.locale = os.environ.get("LC_ALL") or os.environ.get("LC_MESSAGES") or os.environ.get("LANG") or "C"
        self.authority.register_authentication_agent_sync(self.subject, self.locale, OBJECT_PATH, None)
        self.owner = self.authority.get_owner()
        self.authority.connect("notify::owner", self.on_owner)

    def on_owner(self, *_a) -> None:
        owner = self.authority.get_owner()
        if not owner:
            log("polkitd went away; dropping what it asked")
            self.ui.drop_all()
            return
        if owner == self.owner:
            return
        self.owner = self.agent.polkitd = owner
        self.ui.drop_all()
        self.authority.register_authentication_agent(self.subject, self.locale, OBJECT_PATH, None, self.on_registered)

    def on_registered(self, authority, res) -> None:
        try:
            authority.register_authentication_agent_finish(res)
            log("polkitd restarted: registered again")
        except GLib.Error as e:
            self.gave_up(f"polkitd restarted and won't take us back ({e.message})")

    def unregister(self) -> None:
        self.authority.unregister_authentication_agent_sync(self.subject, OBJECT_PATH, None)


class Prompt:
    def __init__(self, app: Gtk.Application):
        self.app = app
        self.queue: list[Request] = []
        self.req: Request | None = None
        self.session = None
        self.responded = False           # the session was given an answer (a failure without one isn't a wrong password)
        self.said: list[str] = []        # what PAM said since the last answer
        self.retired: list = []          # sessions kept alive after they end (see retire)
        self.shake_t0 = 0.0
        self.lock_poll = 0
        self.css = Gtk.CssProvider()
        self.css_added = False
        self.build()
        self.lock = LockWatch(self.on_lock_change)

    # ── window ──────────────────────────────────────────────────────────────
    def build(self) -> None:
        win = Gtk.Window(application=self.app, decorated=False)
        win.add_css_class("auth")
        if LayerShell and LayerShell.is_supported():
            LayerShell.init_for_window(win)
            LayerShell.set_namespace(win, "digitalis-auth")
            LayerShell.set_layer(win, LayerShell.Layer.OVERLAY)
            for edge in (LayerShell.Edge.TOP, LayerShell.Edge.BOTTOM, LayerShell.Edge.LEFT, LayerShell.Edge.RIGHT):
                LayerShell.set_anchor(win, edge, True)
            LayerShell.set_exclusive_zone(win, -1)          # over the bar too
            modal.keyboard(win, LayerShell.KeyboardMode.NONE)
        self.win = win

        card = box(True, 0, "quick-card")
        card.add_css_class("auth-card")
        card.set_halign(Gtk.Align.CENTER)
        card.set_valign(Gtk.Align.CENTER)
        card.set_size_request(CARD_WIDTH, -1)
        head = box(spacing=10, cls="quick-head")
        head.append(lbl("AUTHENTICATE", "quick-tab"))
        self.sub = lbl("", "quick-sub", 1.0)
        self.sub.set_hexpand(True)
        self.sub.set_ellipsize(3)
        head.append(self.sub)
        card.append(head)

        body = box(True, 0, "auth-body")
        self.message = lbl("", "auth-message", wrap=True)
        self.message.set_lines(8)                           # the caller's words can be long: the card stays on screen
        self.message.set_ellipsize(3)
        self.command = lbl("", "auth-command")
        self.command.set_ellipsize(2)                        # middle: keep the program and its last argument
        # ellipsizing alone leaves the label's natural width at the whole command line, and the card
        # (centred, so given its natural width) grew with it: 939 px for a long apt install
        self.command.set_max_width_chars(52)
        body.append(self.message)
        body.append(self.command)

        who = box(spacing=10, cls="auth-who")
        self.avatar = lbl("", "auth-avatar", 0.5)
        self.avatar.set_valign(Gtk.Align.CENTER)
        self.who_name = lbl("", "auth-name")
        self.who_pick = Gtk.DropDown()
        self.who_pick.add_css_class("auth-pick")
        self.pick_hid = self.who_pick.connect("notify::selected", lambda *_: self.restart_session())
        who_text = box(True, 0)
        who_text.set_valign(Gtk.Align.CENTER)
        who_text.append(lbl("AS", "auth-as"))
        who_text.append(self.who_name)
        who_text.append(self.who_pick)
        who.append(self.avatar)
        who.append(who_text)
        body.append(who)

        self.entry = Gtk.PasswordEntry(show_peek_icon=True, hexpand=True)
        self.entry.set_property("placeholder-text", "Password")
        self.entry.connect("activate", lambda *_: self.submit())
        pw = box(cls="quick-pass")
        pw.add_css_class("auth-pass")
        pw.append(self.entry)
        body.append(pw)
        # the status line opens under the field when there is something to say (Checking…, a wrong
        # password) and takes no room otherwise: kept as an empty line it left 36 px between the
        # field and the buttons
        self.status = lbl("", "auth-status", wrap=True)
        self.status_rev = Gtk.Revealer(transition_type=Gtk.RevealerTransitionType.SLIDE_DOWN,
                                       transition_duration=PANEL_MS)
        self.status_rev.set_child(self.status)
        body.append(self.status_rev)

        acts = box(spacing=8, cls="auth-acts")
        acts.append(Gtk.Box(hexpand=True))
        cancel = Gtk.Button(label="CANCEL")
        cancel.add_css_class("quick-btn")
        cancel.connect("clicked", lambda *_: self.cancel())
        self.ok = Gtk.Button(label="AUTHENTICATE")
        for c in ("quick-btn", "on"):
            self.ok.add_css_class(c)
        self.ok.connect("clicked", lambda *_: self.submit())
        for b in (cancel, self.ok):
            b.set_cursor_from_name("pointer")
            acts.append(b)
        body.append(acts)
        card.append(body)
        self.card = card

        self.rev = Gtk.Revealer(transition_type=Gtk.RevealerTransitionType.CROSSFADE,
                                transition_duration=PANEL_MS)
        self.rev.set_child(card)
        self.rev.set_halign(Gtk.Align.CENTER)
        self.rev.set_valign(Gtk.Align.CENTER)
        self.rev.connect("notify::child-revealed", self.on_revealed)
        win.set_child(self.rev)

        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", self.on_key)
        win.add_controller(keys)
        self.load_css()

    def load_css(self) -> None:
        try:
            self.css.load_from_path(str(CURRENT / "hud.css"))
        except GLib.Error:
            return
        if not self.css_added:
            Gtk.StyleContext.add_provider_for_display(self.win.get_display(), self.css,
                                                      Gtk.STYLE_PROVIDER_PRIORITY_USER)
            self.css_added = True

    def on_key(self, _c, keyval, _code, _state) -> bool:
        if keyval == 0xff1b:                                  # Escape
            self.cancel()
            return True
        return False

    # ── requests ────────────────────────────────────────────────────────────
    def enqueue(self, req: Request) -> None:
        self.queue.append(req)
        if self.req is None:
            self.next()

    def next(self) -> None:
        while self.queue and self.queue[0].done:
            self.queue.pop(0)
        if not self.queue:
            self.req = None
            self.hide()
            return
        if self.lock.locked():                                # held back until the unlock
            self.req = None
            self.hide()
            self.wait_unlock()
            return
        self.req = self.queue.pop(0)
        self.show_request(self.req)

    # ── the lock screen ─────────────────────────────────────────────────────
    def on_lock_change(self) -> None:
        if self.lock.locked():
            self.pause()
        elif self.req is None:
            self.next()

    def pause(self) -> None:
        """The screen locked with a card up: put it away (its PAM conversation with it) until the
        unlock, when it is asked afresh. Nothing behind the lock may hold a password field."""
        req = self.req
        if req is None or req.done:
            return
        log("the screen locked: the request waits for the unlock")
        if self.session:
            old, self.session = self.session, None
            old.cancel()
            self.retire(old)
        self.entry.set_text("")
        self.queue.insert(0, req)
        self.req = None
        self.hide()
        self.wait_unlock()

    def wait_unlock(self) -> None:
        """Look again every 2 s: a lock screen that died with the hint set never says it is gone."""
        if self.lock_poll:
            return

        def poll():
            if self.lock.locked() and any(not r.done for r in self.queue):
                return True
            self.lock_poll = 0
            if self.req is None:
                self.next()
            return False
        self.lock_poll = GLib.timeout_add_seconds(2, poll)

    def drop_all(self) -> None:
        """polkitd went away or restarted: every request it made is void."""
        for req in [self.req, *self.queue]:
            if req is not None and not req.done:
                if req is self.req and self.session:
                    old, self.session = self.session, None
                    old.cancel()
                    self.retire(old)
                req.done = True
                req.reply(False)
        self.queue.clear()
        self.req = None
        self.entry.set_text("")
        self.hide()

    def show_request(self, req: Request) -> None:
        program, cmd = asker(req)
        self.sub.set_text(program)
        self.message.set_text(re.sub(r"`([^`']*)'", r"\1", req.message))
        self.command.set_text(cmd)
        self.command.set_visible(bool(cmd))
        names = [identity_name(i) for i in req.identities]
        many = len(names) > 1
        # filling the list fires notify::selected: without the block that started a second session
        # and cancelled the first one (polkit logged a failed attempt before you had typed anything)
        self.who_pick.handler_block(self.pick_hid)
        self.who_pick.set_model(Gtk.StringList.new(names))
        self.who_pick.set_selected(0)
        self.who_pick.handler_unblock(self.pick_hid)
        self.who_pick.set_visible(many)
        self.who_name.set_visible(not many)
        self.who_name.set_text(names[0] if names else "")
        self.avatar.set_text((names[0][:1] if names else "?").upper())
        self.status_rev.set_transition_duration(0)          # a new request starts without the line, at once
        self.say("")
        self.status.set_text("")
        self.status_rev.set_transition_duration(PANEL_MS)
        self.entry.set_text("")
        self.entry.set_sensitive(False)
        self.ok.set_sensitive(False)
        self.show()
        self.restart_session()

    def restart_session(self) -> None:
        req = self.req
        if not req or req.done or not req.identities:
            return
        if self.session:
            old, self.session = self.session, None
            old.cancel()
            self.retire(old)
        ident = req.identities[self.who_pick.get_selected() if self.who_pick.get_visible() else 0]
        name = identity_name(ident)
        self.avatar.set_text(name[:1].upper())
        s = PolkitAgent.Session.new(ident, req.cookie)
        s.connect("request", self.on_request)
        s.connect("show-error", lambda s, text: self.on_said(s, text, True))
        s.connect("show-info", lambda s, text: self.on_said(s, text, False))
        s.connect("completed", self.on_completed)
        self.session = s
        self.responded = False
        self.said = []
        s.initiate()

    def on_said(self, s, text: str, error: bool) -> None:
        if s is not self.session or not text.strip():
            return
        self.said.append(text.strip())
        self.say(text, error)

    def on_request(self, s, prompt: str, echo_on: bool) -> None:
        if s is not self.session:
            return
        p = prompt.strip().rstrip(":").strip()
        self.entry.set_property("placeholder-text", p[:1].upper() + p[1:] if p else "Password")
        # what PAM says to show as typed (a one-time code) shows; a password never does
        self.entry.get_delegate().set_visibility(bool(echo_on))
        self.entry.set_text("")
        if self.responded:
            # a further question in the same conversation (a one-time code): "Checking…" is over,
            # and what PAM said since the answer stays. (A first prompt leaves the line alone: it
            # may say why the last attempt failed.)
            self.say(self.pam_said())
        self.entry.set_sensitive(True)
        self.ok.set_sensitive(True)
        self.entry.grab_focus()

    def pam_said(self) -> str:
        """What PAM said since the last answer, its last two lines (faillock's reason and the
        minutes left)."""
        return "\n".join(list(dict.fromkeys(self.said))[-2:])

    def say(self, text: str, error: bool = False) -> None:
        text = text.strip()
        if text:                                  # going away, it keeps its words while it closes
            self.status.set_text(text)
        (self.status.add_css_class if error else self.status.remove_css_class)("error")
        self.status_rev.set_reveal_child(bool(text))

    def submit(self) -> None:
        if not self.session or not self.entry.get_sensitive():
            return
        answer = self.entry.get_text()
        self.entry.set_text("")                   # never sent twice: a second prompt starts empty
        self.entry.set_sensitive(False)
        self.ok.set_sensitive(False)
        self.say("Checking…")
        self.responded = True
        self.said = []
        self.session.response(answer)

    def retire(self, s) -> None:
        """Keep a finished or cancelled session alive a while. Dropping the last reference inside
        its own signal (or right after cancel()) freed it while libpolkit-agent was still using it:
        the agent segfaulted after a password was typed, and pkexec got "Not authorized"."""
        self.retired.append(s)

        def drop():
            if s in self.retired:
                self.retired.remove(s)
            return False
        GLib.timeout_add_seconds(10, drop)

    def on_completed(self, s, gained: bool) -> None:
        if s is not self.session:
            return
        self.session = None
        self.retire(s)
        req = self.req
        if not req or req.done:
            return
        if gained:
            self.finish(req, True)
            return
        self.entry.set_text("")
        self.entry.get_delegate().set_visibility(False)
        if not self.responded:
            # it ended before asking anything: the helper couldn't start, or the identity is of a
            # kind it can't check. Asking again would fail the same way at once, forever
            log(f"authentication unavailable for {req.action_id}: the helper gave up without asking")
            self.say("\n".join(["Authentication unavailable", *([self.pam_said()] if self.said else [])]), True)
            self.entry.set_sensitive(False)
            self.ok.set_sensitive(False)
            return
        # a wrong answer: PAM's own words when it gave any (faillock's "the account is locked"),
        # and ask again, as a fresh session
        self.say(self.pam_said() or WRONG, True)
        self.shake()
        GLib.idle_add(lambda: (self.restart_session(), False)[1])     # after this signal returns

    def cancel(self) -> None:
        if self.req:
            self.dismiss(self.req)

    def dismiss(self, req: Request) -> None:
        """Esc, CANCEL, or polkitd withdrawing the request (the asking program quit)."""
        if req.done:
            return
        if req is self.req and self.session:
            old, self.session = self.session, None
            old.cancel()
            self.retire(old)
        if req is self.req:
            self.finish(req, False)
        else:
            req.done = True
            req.reply(False)

    def finish(self, req: Request, ok: bool) -> None:
        req.done = True
        self.entry.set_text("")
        req.reply(ok)
        self.next()

    # ── showing ─────────────────────────────────────────────────────────────
    def show(self) -> None:
        if LayerShell and LayerShell.is_supported():
            modal.keyboard(self.win, LayerShell.KeyboardMode.EXCLUSIVE)
        self.win.add_css_class("shown")
        self.win.present()
        self.rev.set_reveal_child(True)

    def hide(self) -> None:
        self.win.remove_css_class("shown")
        self.rev.set_reveal_child(False)          # unmapped once the fade is done (on_revealed)

    def on_revealed(self, rev, _p) -> None:
        if not rev.get_child_revealed() and self.req is None:
            if LayerShell and LayerShell.is_supported():
                modal.keyboard(self.win, LayerShell.KeyboardMode.NONE)
            self.win.set_visible(False)

    def shake(self) -> None:
        self.shake_t0 = time.monotonic()
        self.card.add_tick_callback(self._shake_frame)

    def _shake_frame(self, w, _clock) -> bool:
        t = time.monotonic() - self.shake_t0
        if t >= SHAKE_S:
            w.set_margin_start(0)
            w.set_margin_end(0)
            return False
        dx = round(9 * math.sin(t / SHAKE_S * 6 * math.pi) * (1 - t / SHAKE_S))
        w.set_margin_start(max(0, dx) * 2)
        w.set_margin_end(max(0, -dx) * 2)
        return True


def main() -> int:
    sys.setswitchinterval(0.001)
    app = Gtk.Application(application_id="org.digitalis.Auth", flags=Gio.ApplicationFlags.NON_UNIQUE)
    state: dict = {}

    def give_up(why: str) -> None:
        fall_back(why)
        state["exit"] = EXIT_HANDED_OVER
        app.quit()

    def activate(app):
        if state:
            return
        state["started"] = True
        app.hold()
        try:
            ui = Prompt(app)
            agent = Agent(ui)
            state["reg"] = Registration(agent, ui, give_up)
        except GLib.Error as e:
            give_up(f"can't register with polkitd ({e.message})")
            return
        state["ui"], state["agent"] = ui, agent
        RUN.mkdir(parents=True, exist_ok=True)
        (RUN / "auth.pid").write_text(str(os.getpid()))
        try:
            gi.require_version("GLibUnix", "2.0")
            from gi.repository import GLibUnix
            sig_add = GLibUnix.signal_add
        except (ValueError, ImportError):
            sig_add = GLib.unix_signal_add
        sig_add(GLib.PRIORITY_DEFAULT, signal.SIGUSR2, lambda: (ui.load_css(), True)[1])
        sig_add(GLib.PRIORITY_DEFAULT, signal.SIGTERM, lambda: (app.quit(), False)[1])

    app.connect("activate", activate)
    try:
        app.run([sys.argv[0]])
    finally:
        try:
            if "reg" in state:
                state["reg"].unregister()
        except GLib.Error:
            pass
        try:
            if (RUN / "auth.pid").read_text().strip() == str(os.getpid()):
                (RUN / "auth.pid").unlink()
        except OSError:
            pass
    return state.get("exit", 0)


if __name__ == "__main__":
    sys.exit(main())
