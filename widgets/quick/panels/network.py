"""NETWORK: Wi-Fi on and off, the networks in range, a password, and what is connected."""
from __future__ import annotations

import re
import shutil
import time

from gi.repository import Gio, GLib, Gtk

from common.labels import SEP

from .core import NMCLI, bg, last_line, out, Reader, run
from .ui import G, Arm, box, button, clear, item, lbl, name_it, no_tooltips, note, section, Toggle
from .base import Panel, Unread


HIDDEN = "Hidden network"


def nm_split(line: str) -> list[str]:
    """Split a line of nmcli -t at its colons. A backslash escapes a colon or a backslash.

    Read from left to right, because an SSID can end in a backslash.
    """
    return [re.sub(r"\\(.)", r"\1", f) for f in re.findall(r"(?:^|:)((?:[^:\\]|\\.)*)", line)]


def shown_name(ssid: str) -> str:
    """Return the name to show for a network, or "" for a hidden one, which has none or zero bytes.

    Commands always get the SSID itself.
    """
    return ssid if any(c.isprintable() and not c.isspace() for c in ssid) else ""


class Network(Panel):
    name = "network"
    ahead = True
    interval = 5000
    scan_done = -1e9                           # when the last scan's results were in

    def build(self) -> None:
        self.scanned = -1e9                        # when a scan was last asked for
        self.wifi = Toggle(self.set_wifi)
        self.rescan = button(G["refresh"], "quick-icon", lambda: self.refresh(rescan=True))
        name_it(self.rescan, "Scan for Wi-Fi networks")
        self.status = lbl("", "quick-status", 0.0, ellipsize=True)
        self.list = box(True)
        self.pending: dict[str, str] = {}          # ssid -> the message in its row
        self.errors: dict[str, str] = {}           # ssid -> why its last action failed
        # Why the switch failed: (what it was set to, the message).
        self.problem: tuple[bool, str] | None = None
        self.asking: str | None = None             # the ssid whose password box is open
        self.typed_for: str | None = None          # the ssid that the box's text is for
        self.rows: dict[str, tuple] = {}           # ssid -> (wrap, row, glyph, tag, note, arm)
        self.order = None
        self.seen: list[str] = []                  # the order while the panel is open. See stable
        self.d: dict | None = None
        self.reader = Reader(self.read, self.reading("read", self.show))
        # The password box moves under the row that asks. While it is open, rows are updated in
        # place and the list isn't rebuilt, so a refresh keeps the text and the focus.
        self.pass_box = box(spacing=8, cls="quick-pass")
        self.pass_box.append(button("CONNECT", "quick-btn", self.connect_to))
        self.pass_entry: Gtk.PasswordEntry | None = None
        self.new_entry()
        self.wifi_head = section("WI-FI", self.rescan, self.wifi)
        for w in (self.wifi_head, self.status, self.list):
            self.body.append(w)
        self.foot("Connection editor", lambda: self.open_app("nm-connection-editor"), needs="nm-connection-editor")

    def new_entry(self) -> None:
        """Put a new, empty password field in the box. Each network needs a field of its own.

        A paste arrives in the field where it was asked for, whenever the clipboard's owner answers.
        In a reused field, a slow one could put A's password where B's is typed.
        """
        if self.pass_entry is not None:
            self.pass_entry.set_text("")               # it can live on until such a paste comes
            self.pass_box.remove(self.pass_entry)
        self.pass_entry = Gtk.PasswordEntry(show_peek_icon=True, hexpand=True)
        self.pass_entry.set_property("placeholder-text", "Password")
        no_tooltips(self.pass_entry)
        self.pass_entry.connect("activate", lambda *_: self.connect_to())
        self.pass_entry.connect("changed", lambda e: e.remove_css_class("bad"))
        self.pass_box.prepend(self.pass_entry)

    def set_wifi(self, on: bool) -> None:
        self.reader.stale()

        def done(res) -> None:
            ok, said = res if isinstance(res, tuple) else (False, str(res))
            self.problem = None if ok else (on, f"Wi-Fi is still {'off' if on else 'on'}.")
            self.wifi.settle()
            self.reader.stale()                    # a reading beside the command had the old state
            self.refresh()
        bg(lambda: run("nmcli", "radio", "wifi", "on" if on else "off", env=NMCLI), done)

    @staticmethod
    def saved_networks() -> dict[str, str]:
        """Return the saved Wi-Fi profiles: SSID bytes in hex, as nmcli's SSID-HEX -> UUID.

        Read over D-Bus each time, about 1 ms a profile. nmcli needs a process for each, and the
        connection editor can change an SSID at any time. Compare bytes, not text: an SSID needn't
        be UTF-8, and NetworkManager's text for one is a guess. Of two profiles for a network, the
        last used one counts.
        """
        nm = "org.freedesktop.NetworkManager"
        found: dict[str, tuple[int, str]] = {}
        try:
            bus = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)

            def ask(path: str, iface: str, method: str, rtype: str):
                return bus.call_sync(nm, path, iface, method, None, GLib.VariantType(rtype),
                                     Gio.DBusCallFlags.NO_AUTO_START, 2000, None).unpack()[0]
            for path in ask("/org/freedesktop/NetworkManager/Settings", f"{nm}.Settings", "ListConnections", "(ao)"):
                try:
                    s = ask(path, f"{nm}.Settings.Connection", "GetSettings", "(a{sa{sv}})")
                except GLib.Error:                  # deleted just now
                    continue
                con, ssid = s.get("connection", {}), bytes(s.get("802-11-wireless", {}).get("ssid", ()))
                if ssid and con.get("uuid"):
                    key, used = ssid.hex().upper(), int(con.get("timestamp", 0))
                    if key not in found or used > found[key][0]:
                        found[key] = (used, con["uuid"])
        except GLib.Error:                          # no NetworkManager
            pass
        return {key: uuid for key, (_used, uuid) in found.items()}

    @classmethod
    def read(cls, rescan: bool = False) -> dict:
        radio = out("nmcli", "-t", "-f", "WIFI", "g", env=NMCLI).strip()
        if not radio:                          # no answer isn't "off"
            raise Unread("NetworkManager isn't answering. Still trying…")
        on = radio == "enabled"
        dev, eth = "", ""
        for line in out("nmcli", "-t", "-f", "DEVICE,TYPE,STATE", "dev", env=NMCLI).splitlines():
            f = nm_split(line)
            if len(f) < 3:
                continue
            if f[1] == "wifi" and not dev:
                dev = f[0]
            elif f[1] == "ethernet" and f[2] == "connected":
                eth = f[0]
        ip = ""
        for d in (eth, dev):
            if d and not ip:
                ip = out("nmcli", "-g", "IP4.ADDRESS", "dev", "show", d, env=NMCLI).split("/")[0].split("|")[0].strip()
        nets: dict[str, dict] = {}
        # Without an adapter, the radio can still say "enabled".
        if on and dev:
            # Wait for a new scan. The list below is NetworkManager's cache. A command makes a
            # reading stale and it runs again, but its scan is still good: no second one within 8 s.
            if rescan and time.monotonic() - cls.scan_done > 8:
                run("nmcli", "dev", "wifi", "rescan", timeout=4, env=NMCLI)
                time.sleep(2.5)
                cls.scan_done = time.monotonic()
            for line in out("nmcli", "-t", "-f", "IN-USE,SSID,SIGNAL,SECURITY,SSID-HEX", "dev", "wifi", "list",
                            "--rescan", "no", env=NMCLI).splitlines():
                f = nm_split(line)
                if len(f) < 5 or not f[1]:
                    continue
                n = nets.setdefault(f[1], {"ssid": f[1], "signal": 0, "secure": False, "used": False,
                                           "enterprise": False, "hex": f[4].upper()})
                try:
                    n["signal"] = max(n["signal"], int(f[2] or 0))
                except ValueError:
                    pass
                n["secure"] = n["secure"] or f[3] not in ("", "--")
                n["enterprise"] = n["enterprise"] or "802.1X" in f[3]
                n["used"] = n["used"] or f[0] == "*"
        return {"on": on, "dev": dev, "eth": eth, "ip": ip, "saved": cls.saved_networks(), "rescan": rescan,
                "nets": sorted(nets.values(), key=lambda n: (not n["used"], -n["signal"]))[:12]}

    def opened(self) -> None:
        if time.monotonic() - self.got_at.get("read", -1e9) > self.FRESH_S:
            self.seen = []                 # from a read_ahead() without an open: sort again
        self.expect("read")
        self.refresh()                     # the cached list, at once
        # Then a scan, unless the last one is less than 45 s old. It takes the radio off its
        # channel, and this panel also opens when the pointer only rests on the bar. The refresh
        # button always scans. Without an adapter there is nothing to scan.
        if time.monotonic() - self.scanned > 45 and not (self.d and not self.d["dev"]):
            self.refresh(rescan=True)

    def refresh(self, rescan: bool = False) -> None:
        if rescan:
            self.scanned = time.monotonic()
            self.rescan.add_css_class("spin")
        self.reader(rescan)

    def stable(self, nets: list[dict]) -> list[dict]:
        """Return the networks in the order in which the open panel first had them.

        The signal changes all the time. Sorted by it, a row could move away just before a click on
        it. The first reading is sorted, and a new network goes to the end.
        """
        by = {n["ssid"]: n for n in nets}
        self.seen = [s for s in self.seen if s in by] + [n["ssid"] for n in nets if n["ssid"] not in self.seen]
        return [by[s] for s in self.seen]

    def show(self, d) -> None:
        if isinstance(d, Exception) or d.get("rescan"):
            self.rescan.remove_css_class("spin")
        if isinstance(d, Exception):
            self.fail(d)
            return
        d = {**d, "nets": self.stable(d["nets"])}
        self.d = d
        # Without a Wi-Fi adapter, show only the wired connection.
        wifi = bool(d["dev"])
        for w in (self.wifi_head, self.list):
            w.set_visible(wifi)
        self.wifi.display(d["on"])
        self.rescan.set_sensitive(d["on"])
        used = next((n for n in d["nets"] if n["used"]), None)
        parts = []
        if d["eth"]:
            parts.append(f"Wired{SEP}{d['eth']}")
        if used:
            parts.append(f"{used['signal']}% signal")          # the header has its name
        if d["ip"]:
            parts.append(d["ip"])
        idle = "Not connected" if d["on"] else "Wi-Fi is off"
        if not wifi:
            idle = f"Not connected{SEP}no Wi-Fi adapter"
            if parts:
                parts.append("no Wi-Fi adapter")
        if self.problem and self.problem[0] == d["on"]:        # it worked after all
            self.problem = None
        self.status.set_text(self.problem[1] if self.problem else SEP.join(parts) if parts else idle)
        # Without the Wi-Fi heading above it, this is the panel's first line.
        (self.status.remove_css_class if wifi else self.status.add_css_class)("lead")
        (self.status.add_css_class if self.problem else self.status.remove_css_class)("bad")
        self.sub(shown_name(used["ssid"]) or HIDDEN if used else ("wired" if d["eth"] else "offline"))
        self.render()

    def render(self) -> None:
        d = self.d
        if not d:
            return
        nets = d["nets"]
        if not d["on"]:
            self.asking = None                     # Wi-Fi went off with the password box open
        # An empty list during a scan says so. It is rebuilt after the scan.
        order = (tuple(n["ssid"] for n in nets), d["on"], not nets and self.rescan.has_css_class("spin"))
        # Rebuild only for another set or order of networks, and never with the password box open.
        # Until it closes, the present rows are updated in place, and new ones wait.
        typing = self.asking is not None and self.asking in self.rows
        if order != self.order and not typing:
            self.rebuild(nets, order)
        by_ssid = {n["ssid"]: n for n in nets}
        for ssid, (_wrap, row, glyph, tag, nt, arm) in self.rows.items():
            n = by_ssid.get(ssid)
            if n is None:
                continue
            err = self.errors.get(ssid, "")
            if ssid in self.pending:
                text, cls = self.pending[ssid], ""
            elif n["used"] and arm.on():
                text, cls = "disconnect?", "warn"
            elif err:
                text, cls = "failed", "bad"
            elif n["used"]:
                text, cls = "connected", "on"
            elif n["hex"] in d["saved"]:
                text, cls = "saved", ""
            else:
                text, cls = (G["lock"] if n["secure"] else "open"), ""
            glyph.set_text(G["wifi"][min(4, 1 + n["signal"] // 25)])
            tag.set_text(text.upper())
            for c in ("on", "warn", "bad"):
                (tag.add_css_class if c == cls else tag.remove_css_class)(c)
            (row.add_css_class if n["used"] else row.remove_css_class)("current")
            nt.set_text(err)
            nt.set_visible(bool(err))
        self.place_pass()

    def rebuild(self, nets: list[dict], order) -> None:
        self.unparent_pass()
        clear(self.list)
        self.rows = {}
        for n in nets:
            ssid = n["ssid"]
            wrap = box(True)
            row, tag = item("", shown_name(ssid) or HIDDEN, "", False, lambda s=ssid: self.pick(s))
            if not shown_name(ssid):
                row.get_child().get_first_child().get_next_sibling().add_css_class("standin")
            nt = note(bad=True)
            nt.add_css_class("under-row")
            wrap.append(row)
            wrap.append(nt)
            self.list.append(wrap)
            # The connected network asks once more. A stray click on a panel that only peeked would
            # drop the connection, and with it a call or an SSH session.
            arm = Arm(row, lambda _on: self.render(),
                      lambda s=ssid: self.do(s, "disconnecting…", "nmcli", "dev", "disconnect", self.d["dev"]))
            self.rows[ssid] = (wrap, row, row.get_child().get_first_child(), tag, nt, arm)
        if not nets and self.d["on"]:
            self.list.append(lbl("Looking for networks…" if order[2] else "No networks in range", "quick-empty"))
        self.order = order
        if self.asking not in self.rows:
            self.asking = None

    def unparent_pass(self) -> None:
        parent = self.pass_box.get_parent()
        if parent is not None:
            parent.remove(self.pass_box)

    def place_pass(self) -> None:
        """Move the password box to the row that asks for it, or remove it if none does.

        Each time, the box gets a new field: what was typed for one network can't go to another, and
        no password stays in a hidden field.
        """
        want = self.rows.get(self.asking) if self.asking else None
        ssid = self.asking if want is not None else None
        if ssid != self.typed_for:
            self.typed_for = ssid
            self.new_entry()
        if want is None:
            self.unparent_pass()
            return
        if self.pass_box.get_parent() is not want[0]:
            self.unparent_pass()
            want[0].insert_child_after(self.pass_box, want[1])
            GLib.idle_add(lambda: (self.pass_entry.grab_focus(), False)[1])

    def pick(self, ssid: str) -> None:
        d = self.d
        n = next((n for n in d["nets"] if n["ssid"] == ssid), None) if d else None
        if not n or ssid in self.pending:
            return
        failed = ssid in self.errors
        self.errors.clear()                        # an error stays until the next action
        if self.asking == ssid:
            self.asking = None
            self.render()
        elif n["used"]:
            self.rows[ssid][5].press()
        elif n["enterprise"] and n["hex"] not in d["saved"]:
            # 802.1X needs an identity and often a certificate. The connection editor asks for them.
            if shutil.which("nm-connection-editor"):
                self.open_app("nm-connection-editor")
            else:
                self.errors[ssid] = "This network needs nm-connection-editor, which isn't installed."
                self.render()
        elif n["hex"] in d["saved"] and not (failed and n["secure"] and not n["enterprise"]):
            self.do(ssid, "connecting…", "nmcli", "con", "up", "uuid", d["saved"][n["hex"]])
        elif not n["secure"]:
            self.do(ssid, "connecting…", "nmcli", "dev", "wifi", "connect", ssid)
        else:
            self.asking = ssid
            self.render()

    def connect_to(self) -> None:
        ssid, pw = self.asking, self.pass_entry.get_text()
        if not ssid:
            return
        if not pw:                                 # mark the field, and focus it
            self.pass_entry.add_css_class("bad")
            self.pass_entry.grab_focus()
            return
        self.asking = None
        # The password goes in on stdin (--ask). Other processes can read a command line. nmcli
        # stores it in the network's saved profile, if there is one.
        self.do(ssid, "connecting…", "nmcli", "--ask", "dev", "wifi", "connect", ssid, stdin=pw + "\n")

    @staticmethod
    def explain(said: str, enterprise: bool = False, doing: str = "") -> tuple[str, bool]:
        """Return a failed command's reason for the user, and whether the password was refused.

        `doing` is the row's message during the command.
        """
        low = said.lower()
        if "secrets were required" in low or "no secrets" in low:
            return ("It didn't connect. Check the sign-in details saved for it.", False) if enterprise else \
                ("It didn't connect. Check the password and enter it again.", True)
        if "psk" in low and "invalid" in low:
            return "A Wi-Fi password has 8 to 63 characters.", False
        if "no network with ssid" in low:
            return "It's no longer in range.", False
        return last_line(said) or ("It didn't disconnect." if doing == "disconnecting…" else "It didn't connect."), False

    def do(self, ssid: str, msg: str, *cmd: str, stdin: str | None = None) -> None:
        self.pending[ssid] = msg
        self.errors.pop(ssid, None)
        self.reader.stale()
        self.render()

        def done(res) -> None:
            ok, said = res if isinstance(res, tuple) else (False, str(res))
            self.pending.pop(ssid, None)
            if not ok:
                n = next((n for n in (self.d or {}).get("nets", []) if n["ssid"] == ssid), None)
                self.errors[ssid], refused = self.explain(said, bool(n and n["enterprise"]), msg)
                # The password was refused, as after a change on the router: ask for it here.
                if refused and n and self.asking is None \
                        and self.app.shown and self.app.current == self.name:
                    self.asking = ssid
            self.reader.stale()
            self.render()
            self.refresh()
        bg(lambda: run(*cmd, stdin=stdin, timeout=45, env=NMCLI), done)

    def closed(self) -> None:
        self.asking = None
        self.errors.clear()
        self.place_pass()
        self.order = None
        self.seen = []                             # the next open sorts again
