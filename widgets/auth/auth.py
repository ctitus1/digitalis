#!/usr/bin/python3
"""digitalis-auth: the session's polkit agent, the password prompt for administrator rights.

It answers for pkexec, Settings, package tools and anything else that asks. The card says what is
asking and takes the password. Requests that come together are shown one by one, and none while the
screen is locked.

Resident: `digitalis auth start` runs it at login under auth_watch (lib/digitalis/residents.py),
which starts it again after a crash. It registers with polkitd for this login session, and again
when polkitd restarts. If it can't, or if gir1.2-polkit-1.0 is missing, it starts hyprpolkitagent
instead, so that the session always has an agent.

Exit status 3: hyprpolkitagent runs instead. 1: that one didn't start either.
SIGUSR2 reads the colours again, SIGTERM ends it.
"""
from __future__ import annotations

import math
import os
import re
import signal
import subprocess
import sys
import time
import unicodedata
from pathlib import Path

EXIT_HANDED_OVER = 3                # hyprpolkitagent runs instead: auth_watch ends


EXIT_NO_AGENT = 1                   # neither runs: auth_watch tries again, as after a crash


def fall_back(why: str) -> int:
    """Start hyprpolkitagent and return the exit status, EXIT_HANDED_OVER only if it started.

    Blocks for up to 10 s.
    """
    print(f"digitalis-auth: {why}; starting hyprpolkitagent instead", file=sys.stderr, flush=True)
    try:
        r = subprocess.run(["systemctl", "--user", "start", "hyprpolkitagent"], timeout=10, check=False,
                           stdin=subprocess.DEVNULL, capture_output=True, text=True)
        if r.returncode == 0:
            return EXIT_HANDED_OVER
        err = r.stderr.strip() or f"exit {r.returncode}"
    except (OSError, subprocess.SubprocessError) as e:
        err = str(e)
    print(f"digitalis-auth: hyprpolkitagent didn't start either ({err})", file=sys.stderr, flush=True)
    return EXIT_NO_AGENT


sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # widgets/: common
# Before GTK: gtk4-layer-shell has to load first.
from common import env as _env

_env.preload_layer_shell()

# GTK's own input method. The one for Wayland leaves dead keys to the compositor's, and without one
# they do nothing: the é of a password became e.
os.environ["GTK_IM_MODULE"] = "simple"

try:
    import gi
    gi.require_version("Gtk", "4.0")
    gi.require_version("Gdk", "4.0")
    gi.require_version("Polkit", "1.0")
    gi.require_version("PolkitAgent", "1.0")
    from gi.repository import Gdk, Gio, GLib, Gtk, Pango, Polkit, PolkitAgent
except (ImportError, ValueError) as e:            # without gir1.2-polkit-1.0, which only GNOME brings
    sys.exit(fall_back(f"can't load polkit's GObject bindings ({e}; package gir1.2-polkit-1.0)"))
from common import hypr  # noqa: E402
from common import modal
from common import paste  # drops a paste that comes late
from common import pixels  # puts the card on whole device pixels
from common import resident, sheets
from common.keep import keep  # keeps a frame tick that raised once
from common.which_layout import Layout
LayerShell = _env.layer_shell()

HOME = Path.home()
CONF = Path(os.environ.get("XDG_CONFIG_HOME", HOME / ".config"))
CURRENT = CONF / "digitalis" / "current"
# The time in which every Digitalis card arrives (PANEL_MS in widgets/common/labels.py, --panel in
# templates/hud.css). A copy, so that the prompt depends on fewer modules.
PANEL_MS = 150
CARD_WIDTH = 460                    # fixed: long words break, long names are shortened
COMMAND_HEIGHT = 132                # px, 8 lines: a longer command scrolls
COMMAND_MAX = 20_000                # characters laid out at most: more would hold up the card
CHECK_GLYPH = "\uf00c"              # marks the chosen account, as in the menus
RUN = _env.runtime_dir()
OBJECT_PATH = "/org/digitalis/PolicyKit1/AuthenticationAgent"
SHAKE_S = 0.32
WRONG = "Password not accepted. Try again."
REFUSED = "Answer not accepted. Try again."          # for a question after the password, such as a one-time code
NOBODY = "The system named no account that may allow this."
LOCKERS = ("hyprlock", "swaylock", "gtklock")   # lock screens besides widgets/lock
SYSTEM = ("/usr/", "/snap/", "/opt/")           # where root installs programs
# Executables that name a language and not the program. The header then names the action.
INTERPRETER = re.compile(r"(python|perl|ruby|node|bash|dash|sh|zsh|gjs|lua|java)[\d.]*")


def log(*a) -> None:
    print("digitalis-auth:", *a, file=sys.stderr, flush=True)


def shown(text: str, keep: str = "") -> str:
    """Return text from outside with its control and format characters as signs.

    A direction mark can make a file look like another one, and line breaks can push the password
    field off the screen. `keep` names those to leave as they are.
    """
    def sign(c: str) -> str:
        if c in keep or c == " " or unicodedata.category(c) not in ("Cc", "Cf", "Zl", "Zp", "Zs"):
            return c
        return "⏎ " if c == "\n" else f"\\u{ord(c):04x}"
    return "".join(map(sign, text))


def cut(text: str) -> str:
    """Leave out the middle of an endless command, and say how much of it."""
    if len(text) <= COMMAND_MAX:
        return text
    half = COMMAND_MAX // 2
    return f"{text[:half]}\n[{len(text) - 2 * half} characters aren't shown]\n{text[-half:]}"


def lbl(text: str, cls: str = "", xalign: float = 0.0, wrap: bool = False) -> Gtk.Label:
    # Plain text, never Pango markup. The message contains words that the caller chose, such as
    # pkexec's command line, and markup in them has to show as typed.
    w = Gtk.Label(label=text, xalign=xalign, use_markup=False)
    if cls:
        for c in cls.split():
            w.add_css_class(c)
    if wrap:
        w.set_wrap(True)
        w.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
        w.set_max_width_chars(1)             # asks for no width of its own and fills the card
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
    """Return what the header names, and the command line or "".

    For pkexec, that is what it will run, from the details it gives polkitd: polkit.subject-pid is
    its parent, a shell. For others it is the process's executable: its name if root installed it,
    or else its path, because anybody can call a file of their own "gnome-control-center". For a
    script that is only the interpreter, so use the name of the action.
    """
    tail = req.action_id.split(".")[-1].replace("-", " ")
    if req.action_id == "org.freedesktop.policykit.exec":
        return "pkexec", req.details.get("command_line") or req.details.get("program", "")
    try:
        link = f"/proc/{int(req.details.get('polkit.subject-pid', ''))}/exe"
        exe, roots = os.readlink(link).removesuffix(" (deleted)"), os.stat(link).st_uid == 0
    except (OSError, ValueError):
        return tail, ""
    if not roots or not exe.startswith(SYSTEM):
        return re.sub(rf"^{re.escape(str(HOME))}(?=/)", "~", exe), ""
    name = os.path.basename(exe)
    return (tail if INTERPRETER.fullmatch(name) else name), ""


def lock_screen_running() -> bool:
    """Return whether a lock screen of this user runs. Reads all of /proc.

    Call it only when a request comes, when the hint changes, and every 2 s while requests wait.
    """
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
    """Whether the screen is locked, from logind's LockedHint, which widgets/lock sets.

    The hint counts only while a lock screen runs. One that died can leave it set, which would hold
    the prompts back for good. `changed` is called on the main loop when the hint changes.
    """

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
    """One BeginAuthentication from polkitd: what asks, who may answer, and the call to answer."""

    def __init__(self, action_id, message, details: dict, cookie, identities: list, invocation):
        self.action_id, self.message, self.cookie = action_id, message, cookie
        self.details = dict(details or {})
        # The user first: the usual answer is one's own password.
        me = os.environ.get("USER", "")
        self.identities = sorted(identities or [], key=lambda i: identity_name(i) != me)
        self.invocation = invocation
        self.done = False

    def reply(self, ok: bool) -> None:
        """End polkitd's call. It has the right password from the helper already.

        ok=False reports a dismissal (pkexec prints "Request dismissed").
        """
        if self.invocation is None:
            return
        inv, self.invocation = self.invocation, None
        if ok:
            inv.return_value(None)
        else:
            inv.return_dbus_error("org.freedesktop.PolicyKit1.Error.Cancelled",
                                  "Authentication dialog was dismissed by the user")


class Agent:
    """polkit's agent interface on the system bus."""

    # WORKAROUND(PyGObject 3.56, docs/develop/security.md#the-password-prompt): the async callback of
    # PolkitAgent.Listener loses its user_data on the way through Python, and libpolkit-agent crashes
    # when a request ends. So speak D-Bus here.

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
    """The registration with polkitd, kept for as long as the agent runs.

    polkitd keeps its agents in memory only, and each upgrade of its package restarts it. So
    register again when its name gets a new owner. All requests from before are void.
    """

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
        # The session got an answer. A failure without one isn't a wrong password.
        self.responded = False
        self.said: list[str] = []        # what PAM said since the last answer
        self.retired: list = []          # ended sessions, kept for a while (retire)
        self.asked = False               # PAM has asked and waits for the answer
        self.early: str | None = None    # an answer typed before PAM asked, given once it does
        self.turn = 0                    # changes with each emptying (widgets/common/paste.py)
        self.leaving = False             # hidden, with the surface still mapped (on_revealed)
        self.nth = 0                     # number of the request shown, for "1 of 2"
        self.shake_t0 = 0.0
        self.lock_poll = 0
        self.css = Gtk.CssProvider()
        self.css_added = False
        self.css_dirty = False          # the style changed while hidden (restyle)
        self.steady = resident.Steady()  # changes all colours in one frame (restyle)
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
            # system=True: no Digitalis layer opens over the prompt, or a password would be typed
            # into it. The prompt gives way only to Super+Ctrl+Escape.
            modal.keyboard(win, LayerShell.KeyboardMode.NONE, close=self.cancel, system=True)
        win.connect("realize", lambda w: w.get_surface().connect("notify::scale", self.on_scale))
        self.win = win
        self.mw = self.mh = 0                               # size of the monitor that it is on

        card = box(True, 0, "quick-card")
        card.add_css_class("auth-card")
        card.set_halign(Gtk.Align.CENTER)
        card.set_valign(Gtk.Align.CENTER)
        card.set_size_request(sheets.px(CARD_WIDTH), -1)
        card.set_layout_manager(pixels.Whole(orientation=Gtk.Orientation.VERTICAL))
        head = box(spacing=10, cls="quick-head")
        head.append(lbl("PASSWORD", "quick-tab"))
        self.sub = lbl("", "quick-sub", 1.0)
        self.sub.set_hexpand(True)
        self.sub.set_ellipsize(2)                            # in the middle: a path keeps its folder and its name
        self.sub.set_max_width_chars(1)
        head.append(self.sub)
        self.nth_lbl = lbl("", "quick-sub", 1.0)
        head.append(self.nth_lbl)
        card.append(head)

        body = box(True, 0, "auth-body")
        self.message = lbl("", "auth-message", wrap=True)
        self.message.set_lines(8)                           # the caller's words can be long
        self.message.set_ellipsize(3)
        self.command = lbl("", "auth-command", wrap=True)
        # All of a command can be read, or root would be allowed something that wasn't shown.
        self.scroll = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, overlay_scrolling=False, propagate_natural_height=True,
                                         max_content_height=COMMAND_HEIGHT, focusable=False, child=self.command)
        self.scroll.add_css_class("auth-scroll")
        self.more = lbl("Scroll, or press Page Down, to read all of it.", "auth-more")
        self.scroll.get_vadjustment().connect("changed", lambda a: GLib.idle_add(self.show_more, a))
        body.append(self.message)
        body.append(self.scroll)
        body.append(self.more)

        who = box(spacing=10, cls="auth-who")
        self.avatar = Gtk.Image(icon_name="avatar-default-symbolic", pixel_size=20)
        self.avatar.add_css_class("auth-avatar")
        self.avatar.set_valign(Gtk.Align.CENTER)
        self.who_name = lbl("", "auth-name")
        self.who_name.set_ellipsize(2)
        self.who_name.set_max_width_chars(1)                 # takes the width there is
        self.checks: dict = {}           # visible rows of the list: item -> its check mark
        self.who_pick = Gtk.DropDown(factory=self.names(False), list_factory=self.names(True))
        self.who_pick.add_css_class("auth-pick")
        self.pick_hid = self.who_pick.connect("notify::selected", lambda *_: self.picked())
        self.who_pick.connect("notify::selected", self.mark)
        # When its list closes, by a choice or by Esc, focus goes to the field. On the drop-down, a
        # typed password would go nowhere.
        drop = self.who_pick.get_first_child()
        while not isinstance(drop, Gtk.Popover):
            drop = drop.get_next_sibling()
        drop.connect("closed", lambda *_: GLib.idle_add(lambda: (self.req is not None and self.focus(), False)[1]))
        # As wide as the field, because a drop-down's list is as wide as its button. With the width
        # of a short name there would be no room for the others.
        who_text = box(True, 0)
        who_text.set_hexpand(True)
        who_text.set_valign(Gtk.Align.CENTER)
        who_text.append(lbl("AS", "auth-as"))
        who_text.append(self.who_name)
        who_text.append(self.who_pick)
        who.append(self.avatar)
        who.append(who_text)
        self.who = who
        body.append(who)

        self.entry = Gtk.PasswordEntry(show_peek_icon=True, hexpand=True)
        self.entry.set_property("placeholder-text", "Password")
        resident.no_tooltips(self.entry)
        pages = Gtk.EventControllerKey(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        pages.connect("key-pressed", self.on_page)
        self.entry.add_controller(pages)
        self.entry.connect("activate", lambda *_: self.submit())
        paste.guard(self.entry.get_delegate(), lambda: self.turn if self.entry.get_sensitive() else None)
        pw = self.pw = box(cls="quick-pass")
        pw.add_css_class("auth-pass")
        pw.append(self.entry)
        body.append(pw)
        # The status line takes no room until it has something to say.
        self.status = lbl("", "auth-status", wrap=True)
        self.status_rev = Gtk.Revealer(transition_type=Gtk.RevealerTransitionType.SLIDE_DOWN,
                                       transition_duration=PANEL_MS)
        self.status_rev.set_child(self.status)
        body.append(self.status_rev)

        acts = box(spacing=8, cls="auth-acts")
        self.layout = Layout()
        acts.append(self.layout)
        acts.append(Gtk.Box(hexpand=True))
        cancel = self.no = Gtk.Button(label="CANCEL")
        cancel.add_css_class("quick-btn")
        cancel.connect("clicked", lambda *_: self.cancel())
        self.ok = Gtk.Button(label="ALLOW")
        for c in ("quick-btn", "on"):
            self.ok.add_css_class(c)
        self.ok.connect("clicked", lambda *_: self.submit())
        for b in (cancel, self.ok):
            b.set_cursor_from_name("pointer")
            acts.append(b)
        body.append(acts)
        card.append(body)
        self.card = card

        # The card is whole in its first frame and goes at once, as the menus' card does. Only the
        # dim fades. place_card() sets the top; centred, the card would move each time the status
        # line opens.
        self.rev = Gtk.Revealer(transition_type=Gtk.RevealerTransitionType.NONE)
        self.rev.set_child(card)
        self.rev.set_halign(Gtk.Align.CENTER)
        self.rev.set_valign(Gtk.Align.START)
        self.rev.connect("notify::child-revealed", self.on_revealed)
        win.set_child(self.rev)

        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", self.on_key)
        win.add_controller(keys)
        self.load_css()

    def names(self, listed: bool) -> Gtk.SignalListItemFactory:
        """Return the factory for the accounts, on the button or in the list with a check mark."""
        def setup(_f, item) -> None:
            row, name = box(), lbl("")
            name.set_ellipsize(2)
            name.set_max_width_chars(1)
            name.set_hexpand(True)
            row.append(name)
            if listed:
                row.append(lbl(CHECK_GLYPH, "auth-check"))
            item.set_child(row)

        def bind(_f, item) -> None:
            name = item.get_child().get_first_child()
            name.set_text(item.get_item().get_string())
            if listed:
                self.checks[item] = name.get_next_sibling()
                self.mark()
        f = Gtk.SignalListItemFactory()
        f.connect("setup", setup)
        f.connect("bind", bind)
        if listed:
            f.connect("unbind", lambda _f, item: self.checks.pop(item, None))
        return f

    def mark(self, *_a) -> None:
        for item, check in self.checks.items():
            check.set_opacity(item.get_position() == self.who_pick.get_selected())   # opacity, so that it keeps its room

    def restyle(self) -> None:
        """Handle SIGUSR2, new styles. The hue slider and IRIDIUM send it many times a second.

        A hidden prompt only notes it and reads the file when it next shows. A visible one changes
        all colours in one frame, with its fades held off.
        """
        if not self.win.get_visible():
            self.css_dirty = True
            return
        with self.steady:
            self.load_css()

    def load_css(self) -> None:
        self.css_dirty = False
        if not sheets.load(self.css, CURRENT / "hud.css"):
            self.css_dirty = True                            # read it again when the prompt next shows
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

    def on_page(self, _c, keyval, _code, _state) -> bool:
        """Scroll the command from the field, which has the keyboard and no use for these keys."""
        if keyval in (Gdk.KEY_Page_Up, Gdk.KEY_Page_Down):
            a = self.scroll.get_vadjustment()
            a.set_value(a.get_value() + (1 if keyval == Gdk.KEY_Page_Down else -1) * a.get_page_size() * 0.8)
            return True
        return False

    def show_more(self, a: Gtk.Adjustment) -> bool:
        """Say that the command goes on, if it does. The card grows by the line, so place it again."""
        on = self.scroll.get_visible() and a.get_upper() > a.get_page_size() + 1
        if on != self.more.get_visible():
            self.more.set_visible(on)
            self.place_card()
        return False

    def clear(self) -> None:
        """Empty the field. A paste that is still on its way was meant for the old question."""
        self.turn += 1
        self.entry.set_text("")

    # ── requests ────────────────────────────────────────────────────────────
    def enqueue(self, req: Request) -> None:
        self.queue.append(req)
        if self.req is None:
            self.next()
        self.count()

    def count(self) -> None:
        """Show which request this is ("1 of 2"), if several came together."""
        total = self.nth + sum(not r.done for r in self.queue)
        self.nth_lbl.set_text(f"{self.nth} of {total}")
        self.nth_lbl.set_visible(total > 1)

    def next(self) -> None:
        while self.queue and self.queue[0].done:
            self.queue.pop(0)
        if not self.queue:
            self.req, self.nth = None, 0
            self.hide()
            return
        if self.lock.locked():                                # hold it back until the unlock
            self.req = None
            self.hide()
            self.wait_unlock()
            return
        self.req = self.queue.pop(0)
        self.nth += 1
        self.count()
        self.show_request(self.req)

    # ── the lock screen ─────────────────────────────────────────────────────
    def on_lock_change(self) -> None:
        if self.lock.locked():
            self.pause()
        elif self.req is None:
            self.next()

    def pause(self) -> None:
        """Put the card away because the screen was locked, and ask again after the unlock.

        This also ends its PAM conversation. No password field may be open behind the lock.
        """
        req = self.req
        if req is None or req.done:
            return
        log("the screen locked: the request waits for the unlock")
        if self.session:
            old, self.session = self.session, None
            old.cancel()
            self.retire(old)
        self.clear()
        self.early = None
        self.queue.insert(0, req)
        self.nth -= 1
        self.req = None
        self.hide()
        self.wait_unlock()

    def wait_unlock(self) -> None:
        """Look every 2 s for the unlock. A lock screen that died leaves the hint set."""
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
        """Drop every request. polkitd is gone or restarted, so they are void."""
        for req in [self.req, *self.queue]:
            if req is not None and not req.done:
                if req is self.req and self.session:
                    old, self.session = self.session, None
                    old.cancel()
                    self.retire(old)
                req.done = True
                req.reply(False)
        self.queue.clear()
        self.req, self.nth = None, 0
        self.clear()
        self.early = None
        self.hide()

    def show_request(self, req: Request) -> None:
        program, cmd = asker(req)
        self.sub.set_text(shown(program))
        # Some languages need the two joiners. A message only repeats what the command shows.
        self.message.set_text(shown(re.sub(r"`([^`']*)'", r"\1", req.message), keep="\u200c\u200d\u00a0\u202f"))
        self.command.set_text(cut(shown(cmd)))
        self.scroll.set_visible(bool(cmd))
        self.scroll.get_vadjustment().set_value(0)
        self.more.set_visible(False)                         # show_more() says otherwise
        names = [identity_name(i) for i in req.identities]
        many = len(names) > 1
        # Filling the list emits notify::selected, which would start a second session and cancel the
        # first. polkit logs that as a failed attempt.
        self.who_pick.handler_block(self.pick_hid)
        self.who_pick.set_model(Gtk.StringList.new(names))
        self.who_pick.set_selected(0)
        self.who_pick.handler_unblock(self.pick_hid)
        self.who_pick.set_visible(many)
        self.who_name.set_visible(not many)
        self.who_name.set_text(names[0] if names else "")
        self.who.set_visible(bool(names))
        (self.pw.remove_css_class if names else self.pw.add_css_class)("alone")
        self.status_rev.set_transition_duration(0)          # the new request starts without the line, at once
        self.status.set_text("")
        self.say("" if names else NOBODY, not names)         # without an account there is nothing to type
        self.status_rev.set_transition_duration(PANEL_MS)
        self.clear()
        self.entry.get_delegate().set_visibility(False)
        self.entry.set_property("placeholder-text", "Password")
        # Ready at once. PAM's helper is a process and asks a moment later, so an answer given
        # before waits in self.early. A field that is off meanwhile would lose the first keys.
        self.entry.set_sensitive(bool(names))
        self.ok.set_sensitive(bool(names))
        (self.no.remove_css_class if names else self.no.add_css_class)("on")     # highlight the button that Enter presses
        self.early = None
        self.show()
        self.restart_session()

    def picked(self) -> None:
        """Start again for another account. Drop what was typed or entered for the one before.

        Given to the new session, it would count as a wrong attempt on the other account.
        """
        self.early = None
        self.clear()
        self.entry.get_delegate().set_visibility(False)
        self.entry.set_property("placeholder-text", "Password")
        self.say("")
        self.entry.set_sensitive(True)
        self.ok.set_sensitive(True)
        self.restart_session()
        self.focus()

    def restart_session(self) -> None:
        req = self.req
        if not req or req.done or not req.identities:
            return
        if self.session:
            old, self.session = self.session, None
            old.cancel()
            self.retire(old)
        ident = req.identities[self.who_pick.get_selected() if self.who_pick.get_visible() else 0]
        s = PolkitAgent.Session.new(ident, req.cookie)
        s.connect("request", self.on_request)
        s.connect("show-error", lambda s, text: self.on_said(s, text, True))
        s.connect("show-info", lambda s, text: self.on_said(s, text, False))
        s.connect("completed", self.on_completed)
        self.session = s
        self.responded = self.asked = False
        self.answers = 0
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
        self.asked = True
        if echo_on and not self.responded:
            # What was typed ahead is a password. This question isn't for one and would show it.
            if self.early is not None:
                self.early = None
                self.say("")
            self.clear()
        if self.early is not None and not self.responded:
            answer, self.early = self.early, None             # Enter came first
            self.respond(answer)
            return
        p = prompt.strip().rstrip(":").strip()
        self.entry.set_property("placeholder-text", p[:1].upper() + p[1:] if p else "Answer" if echo_on else "Password")
        # PAM decides whether the answer shows, as a one-time code does. A password never does.
        self.entry.get_delegate().set_visibility(bool(echo_on))
        if self.responded:
            # Another question in the same conversation: replace "Checking…" by what PAM said since
            # the answer. A first question leaves the line, which can say why the last attempt
            # failed, and the field, which may be in use.
            self.clear()
            self.say(self.pam_said())
        self.entry.set_sensitive(True)
        self.ok.set_sensitive(True)
        self.focus()

    def focus(self) -> None:
        """Focus the field, or CANCEL if there is no account to answer.

        Don't select the text: the next key would replace what was typed ahead.
        """
        if self.req is not None and not self.req.identities:
            self.no.grab_focus()
        elif not self.entry.get_delegate().has_focus():
            self.entry.get_delegate().grab_focus_without_selecting()

    def pam_said(self) -> str:
        """Return the last two lines that PAM said since the answer, such as faillock's reason."""
        return "\n".join(list(dict.fromkeys(self.said))[-2:])

    def say(self, text: str, error: bool = False) -> None:
        text = text.strip()
        if text:                                  # an empty line keeps its words while it closes
            self.status.set_text(text)
        (self.status.add_css_class if error else self.status.remove_css_class)("error")
        self.status_rev.set_reveal_child(bool(text))

    def submit(self) -> None:
        if self.req is None or self.req.done or not self.entry.get_sensitive():
            return
        answer = self.entry.get_text()
        self.clear()                   # never send it twice: a second question starts empty
        self.entry.set_sensitive(False)
        self.ok.set_sensitive(False)
        self.say("Checking…")
        if self.session is not None and self.asked:
            self.respond(answer)
        else:
            self.early = answer                   # PAM hasn't asked yet: on_request() gives it

    def respond(self, answer: str) -> None:
        self.asked = False
        self.responded = True
        self.answers += 1
        self.said = []
        self.session.response(answer)

    def retire(self, s) -> None:
        """Keep a session for 10 s after it ended or was cancelled.

        libpolkit-agent still uses it after its last signal and after cancel(). If Python drops the
        last reference, the agent crashes and pkexec reports "Not authorized".
        """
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
        self.asked = False
        req = self.req
        if not req or req.done:
            return
        if gained:
            self.finish(req, True)
            return
        self.clear()
        self.entry.get_delegate().set_visibility(False)
        self.early = None
        if not self.responded:
            # It ended before it asked: the helper couldn't start, or can't check this kind of
            # account. Another try would fail at once, and so on forever.
            log(f"authentication unavailable for {req.action_id}: the helper gave up without asking")
            self.say("\n".join(["The password can't be checked.", "Cancel, then start again from the app that asked.",
                                *([self.pam_said()] if self.said else [])]), True)
            self.entry.set_sensitive(False)
            self.ok.set_sensitive(False)
            return
        # A wrong answer. Show PAM's own words if there are any ("the account is locked"), and ask
        # again in a new session. The field takes the next try at once.
        self.say(self.pam_said() or (WRONG if self.answers < 2 else REFUSED), True)
        self.entry.set_property("placeholder-text", "Password")
        self.entry.set_sensitive(True)
        self.ok.set_sensitive(True)
        self.focus()
        self.shake()
        GLib.idle_add(lambda: (self.restart_session(), False)[1])     # after this signal has returned: see retire()

    def cancel(self) -> None:
        if self.req:
            self.dismiss(self.req)

    def dismiss(self, req: Request) -> None:
        """End a request after Esc or CANCEL, or because polkitd withdrew it (its app has quit)."""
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
            self.count()

    def finish(self, req: Request, ok: bool) -> None:
        req.done = True
        self.clear()
        self.early = None                         # entered before PAM asked, and never used
        req.reply(ok)
        self.next()

    # ── showing ─────────────────────────────────────────────────────────────
    def show(self) -> None:
        layer = LayerShell and LayerShell.is_supported()
        up = self.win.get_visible()
        if self.leaving and up:
            # The surface of the last request is still up (on_revealed). Use it as it is, or map it
            # again if there are several monitors, because it may belong on another one.
            if self.win.get_display().get_monitors().get_n_items() > 1:
                self.win.set_visible(False)
                up = False
            else:
                GLib.idle_add(lambda: (not self.leaving and self.win.add_css_class("shown"), False)[1])
        self.leaving = False
        self.win.set_opacity(1.0)
        if self.css_dirty:
            self.load_css()
        if not up:
            mon = self.monitor()
            if mon is not None:
                self.mw, self.mh = mon.get_geometry().width, mon.get_geometry().height
                pixels.opens_on(self.win, mon)       # the surface learns its scale only later
                self.card.queue_resize()
                if layer:
                    LayerShell.set_monitor(self.win, mon)
        self.place_card()
        if layer:
            modal.keyboard(self.win, LayerShell.KeyboardMode.EXCLUSIVE)
        self.rev.set_reveal_child(True)
        self.focus()
        if not up:
            # Set the class after the first frame, or the dim has nothing to fade from.
            self.win.remove_css_class("shown")
            self.win.present()
            GLib.idle_add(lambda: (self.win.get_visible() and self.win.add_css_class("shown"), False)[1])

    def monitor(self):
        """Return the monitor that Hyprland has focused, or the first. place_card() needs its size.

        Blocks for a request to Hyprland.
        """
        mons = self.win.get_display().get_monitors()
        try:
            name = next((m.get("name") for m in hypr.get("monitors") or () if m.get("focused")), None)
        except (AttributeError, TypeError):
            name = None
        found = next((m for m in mons if m.get_connector() == name), None)
        return found or (mons.get_item(0) if mons.get_n_items() else None)

    def on_scale(self, *_a) -> None:
        """Place the card again: the surface has learned its scale, or has a new one."""
        pixels.opens_on(self.win, None)
        self.card.queue_resize()
        self.place_card()

    def place_card(self) -> None:
        """Centre the card without its status line, which opens downwards without moving the rest.

        The top and left edges go on whole device pixels (widgets/common/pixels.py). Halfway into
        one, at a scale of 1.25, the border is drawn as two faint rows.
        """
        if not self.mh:
            self.rev.set_valign(Gtk.Align.CENTER)
            return
        w = self.card.measure(Gtk.Orientation.HORIZONTAL, -1)[1]
        h = self.card.measure(Gtk.Orientation.VERTICAL, w)[1]
        if self.status_rev.get_reveal_child() or self.status_rev.get_child_revealed():
            h -= self.status_rev.measure(Gtk.Orientation.VERTICAL, self.status_rev.get_width() or w)[1]
        self.rev.set_valign(Gtk.Align.START)
        n = pixels.step(self.win)
        self.rev.set_margin_top(max(0, (self.mh - h) // 2 // n * n))
        # GTK centres it across, as shake() needs. A margin moves it left by the part of a pixel.
        self.rev.set_margin_end(2 * (max(0, self.mw - w) // 2 % n))

    def hide(self) -> None:
        self.win.remove_css_class("shown")
        self.rev.set_reveal_child(False)          # on_revealed() goes on from here

    def on_revealed(self, rev, _p) -> None:
        if not rev.get_child_revealed() and self.req is None:
            # Hide the card now and unmap the surface once the keyboard is released (let_go in
            # widgets/common/modal.py). Unmapped at once, GTK doesn't notice that it loses the
            # keyboard. From the second request on, the field would have no caret and no border.
            self.leaving = True
            self.win.set_opacity(resident.UNSEEN)
            if LayerShell and LayerShell.is_supported():
                modal.after_frame(self.win, self.let_go)
            else:
                self.gone()

    def let_go(self) -> None:
        """Release the keyboard after a frame without the card, as widgets/menu/card.py does."""
        if self.leaving and self.win.get_visible():
            self.win.set_opacity(0.0)
            modal.let_go(self.win, self.gone)

    def gone(self) -> None:
        if self.leaving:
            self.win.set_visible(False)
            self.win.set_focus(None)              # the next show() sets it again

    def shake(self) -> None:
        self.shake_t0 = time.monotonic()
        self.card.add_tick_callback(keep(self._shake_frame))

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
        state["exit"] = fall_back(why)
        app.quit()

    def activate(app):
        if state:
            return
        state["started"] = True
        app.hold()
        _env.steady_icons()
        _env.panel_theme()                   # the colours of hud.css
        try:
            ui = Prompt(app)
            agent = Agent(ui)
            state["reg"] = Registration(agent, ui, give_up)
        except GLib.Error as e:
            give_up(f"can't register with polkitd ({e.message})")
            return
        state["ui"], state["agent"] = ui, agent
        resident.on_signal(signal.SIGUSR2, ui.restyle, stay=True)
        resident.on_signal(signal.SIGTERM, app.quit)
        resident.write_pid("auth")

    app.connect("activate", activate)
    try:
        app.run([sys.argv[0]])
    finally:
        try:
            if "reg" in state:
                state["reg"].unregister()
        except GLib.Error:
            pass
        resident.drop_pid("auth")
    return state.get("exit", 0)


if __name__ == "__main__":
    sys.exit(main())
