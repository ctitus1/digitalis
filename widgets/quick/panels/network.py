"""NETWORK: Wi-Fi on and off, the networks in range, a password, VPNs, and what is connected."""
from __future__ import annotations

import html
import re
import shutil
import time

from gi.repository import Gio, GLib, Gtk

from common.labels import SEP

from .core import NMCLI, bg, last_line, launch, out, Reader, run
from .ui import G, Arm, box, button, item, Keyed, lbl, name_it, no_tooltips, note, press, section, set_item, Toggle
from .base import Panel, Unread


HIDDEN = "Hidden network"
# nmcli's SECURITY where there is no password. OWE encrypts all the same.
OPEN = {"", "--", "OWE", "OWE-TM"}
# What a sign-in page answers in the place of. It is without TLS, which such a page couldn't do.
SIGN_IN = "http://connectivity-check.ubuntu.com"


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
    FEW = 10                                   # networks before "more"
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
        self.all = False                           # every network is listed, not only FEW
        self.seen: list[str] = []                  # the order while the panel is open. See stable
        self.d: dict | None = None
        self.reader = Reader(self.read, self.reading("read", self.show))
        self.sign_in = item(G["web"], "This network has a sign-in page", "sign in", False, lambda: self.open_app("xdg-open", SIGN_IN), "on")[0]
        self.rows = Keyed(self.list)               # ssid -> (wrap, (row, note, arm))
        self.more = press(lbl("", "about"), self.show_all, "quick-more")
        self.more.set_visible(False)
        # The password box moves under the row that asks.
        self.pass_box = box(spacing=8, cls="quick-pass")
        self.pass_box.append(button("CONNECT", "quick-btn", self.connect_to))
        self.pass_entry: Gtk.PasswordEntry | None = None
        self.new_entry()
        self.wifi_head = section("WI-FI", self.rescan, self.wifi)
        self.vpn_head, self.vpn_list = section("VPN"), box(True)
        self.vpns = Keyed(self.vpn_list)           # uuid -> the same
        for w in (self.wifi_head, self.status, self.sign_in, self.list, self.more, self.vpn_head, self.vpn_list):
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
    def profiles() -> tuple[dict[str, str], dict[str, str]]:
        """Return the saved Wi-Fi networks, SSID bytes in hex as nmcli's SSID-HEX -> UUID, and the VPNs, UUID -> name.

        Read over D-Bus each time, about 1 ms a profile. nmcli needs a process for each, and the
        connection editor can change an SSID at any time. Compare bytes, not text: an SSID needn't
        be UTF-8, and NetworkManager's text for one is a guess. Of two profiles for a network, the
        last used one counts.
        """
        nm = "org.freedesktop.NetworkManager"
        found: dict[str, tuple[int, str]] = {}
        vpns: dict[str, str] = {}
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
                if con.get("type") in ("vpn", "wireguard") and con.get("uuid"):
                    vpns[con["uuid"]] = con.get("id", "") or "VPN"
                if ssid and con.get("uuid"):
                    key, used = ssid.hex().upper(), int(con.get("timestamp", 0))
                    if key not in found or used > found[key][0]:
                        found[key] = (used, con["uuid"])
        except GLib.Error:                          # no NetworkManager
            pass
        return {key: uuid for key, (_used, uuid) in found.items()}, vpns

    @classmethod
    def read(cls, rescan: bool = False) -> dict:
        said = out("nmcli", "-t", "-f", "WIFI,WIFI-HW,CONNECTIVITY", "g", env=NMCLI).strip().split(":")
        if len(said) < 3:                      # no answer isn't "off"
            raise Unread("NetworkManager isn't answering. Still trying…")
        radio, switch, reach = said
        on = radio == "enabled" and switch != "disabled"
        dev, eth = "", ""
        for line in out("nmcli", "-t", "-f", "DEVICE,TYPE,STATE", "dev", env=NMCLI).splitlines():
            f = nm_split(line)
            if len(f) < 3:
                continue
            if f[1] == "wifi" and not dev:
                dev = f[0]
            elif f[1] == "ethernet" and f[2] == "connected":
                eth = f[0]
        saved, vpns = cls.profiles()
        up = set(out("nmcli", "-g", "UUID", "con", "show", "--active", env=NMCLI).split()) if vpns else set()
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
                n["secure"] = n["secure"] or not OPEN.issuperset(f[3].split())
                n["enterprise"] = n["enterprise"] or "802.1X" in f[3]
                n["used"] = n["used"] or f[0] == "*"
        return {"on": on, "dev": dev, "eth": eth, "ip": ip, "saved": saved, "rescan": rescan, "locked": switch == "disabled", "reach": reach,
                "vpns": {u: (name, u in up) for u, name in sorted(vpns.items(), key=lambda v: v[1].casefold())},
                "nets": sorted(nets.values(), key=lambda n: (not n["used"], n["hex"] not in saved, -n["signal"]))}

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
        it. The first reading is sorted, and a new network goes to the end. One whose password is
        being typed stays, also if a scan misses it.
        """
        by = {n["ssid"]: n for n in nets}
        if self.asking and self.asking not in by and self.d:
            by |= {n["ssid"]: n for n in self.d["nets"] if n["ssid"] == self.asking}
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
        self.wifi.set_sensitive(not d.get("locked"))
        self.rescan.set_sensitive(d["on"])
        used = next((n for n in d["nets"] if n["used"]), None)
        parts = []
        if d["eth"]:
            parts.append(f"Wired{SEP}{d['eth']}")
        if used:
            parts.append(f"{used['signal']}% signal")          # the header has its name
        if d["ip"]:
            parts.append(d["ip"])
        # "limited" is also NetworkManager's word while it connects, so only with an address.
        reach = d.get("reach") if d["ip"] else ""
        if reach == "limited":
            parts.append("no internet")
        if any(on for _name, on in d.get("vpns", {}).values()):
            parts.append("VPN")
        self.sign_in.set_visible(reach == "portal")
        idle = "Not connected" if d["on"] else "Wi-Fi is off" + (", by a key or a switch on the computer" if d.get("locked") else "")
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
        nets = d["nets"] if d["on"] else []
        few = nets if self.all or len(nets) <= self.FEW + 1 else nets[:self.FEW]
        by = {n["ssid"]: n for n in few}
        if self.asking not in by:                  # as when Wi-Fi went off
            self.asking = None
            self.place_pass()

        def fill(key: str, parts: tuple, glyph: str, used: bool, rest: str) -> None:
            row, nt, arm = parts
            err = self.errors.get(key, "")
            text, cls = (self.pending[key], "") if key in self.pending else ("disconnect?", "warn") if used and arm.on() else \
                ("failed", "bad") if err else ("connected", "on") if used else (rest, "")
            set_item(row, glyph, None, text, used, cls)
            nt.set_text(err)
            nt.set_visible(bool(err))

        def fill_net(ssid: str, parts: tuple) -> None:
            n = by[ssid]
            fill(ssid, parts, G["wifi"][min(4, 1 + n["signal"] // 25)], n["used"],
                 "saved" if n["hex"] in d["saved"] else G["lock"] if n["secure"] else "open")
        self.rows.sync(list(by), lambda ssid: self.make_row(ssid, shown_name(ssid), lambda: self.pick(ssid), lambda: self.d["dev"]), fill_net,
                       empty="" if not d["on"] else "Looking for networks…" if self.rescan.has_css_class("spin") else "No networks in range")
        self.more.get_child().set_text(f"{len(nets) - len(few)} more networks")
        self.more.set_visible(len(few) < len(nets))
        self.place_pass()
        vpns = d.get("vpns") or {}
        # The name is part of the key, so that a new one makes a new row.
        self.vpns.sync([(u, name) for u, (name, _on) in vpns.items()], lambda k: self.make_row(k[0], k[1], lambda: self.pick_vpn(k[0]), None),
                       lambda k, parts: fill(k[0], parts, G["lock"], vpns[k[0]][1], "off"))
        self.vpn_head.set_visible(bool(vpns))

    def make_row(self, key: str, name: str, pick, dev) -> tuple[Gtk.Widget, tuple]:
        """Build the row of a network, on the device that dev() names, or of a VPN without one."""
        wrap = box(True)
        row, _tag = item("", name or HIDDEN, "", False, pick)
        if not name:
            row.get_child().get_first_child().get_next_sibling().add_css_class("standin")
        nt = note(bad=True)
        nt.add_css_class("under-row")
        wrap.append(row)
        wrap.append(nt)
        # The connected network asks once more. A stray click on a panel that only peeked would
        # drop the connection, and with it a call or an SSH session.
        arm = Arm(row, lambda _on: self.render(),
                  lambda: self.do(key, "disconnecting…", "nmcli", *(("dev", "disconnect", dev()) if dev else ("con", "down", "uuid", key))))
        return wrap, (row, nt, arm)

    def pick_vpn(self, uuid: str) -> None:
        if uuid in self.pending:
            return
        self.errors.clear()
        name, on = self.d["vpns"][uuid]
        if on:
            self.vpns.rows[uuid, name][1][2].press()
        else:
            self.do(uuid, "connecting…", "nmcli", "con", "up", "uuid", uuid)

    def show_all(self) -> None:
        self.all = True
        self.render()
        self.rows.rows[self.seen[self.FEW]][1][0].grab_focus()       # the first new one, for the keyboard

    def unparent_pass(self) -> None:
        parent = self.pass_box.get_parent()
        if parent is not None:
            parent.remove(self.pass_box)

    def place_pass(self) -> None:
        """Move the password box to the row that asks for it, or remove it if none does.

        Each time, the box gets a new field: what was typed for one network can't go to another, and
        no password stays in a hidden field.
        """
        want, ssid = self.rows.rows.get(self.asking), self.asking
        if ssid != self.typed_for:
            self.typed_for = ssid
            self.new_entry()
        if want is None:
            self.unparent_pass()
            return
        if self.pass_box.get_parent() is not want[0]:
            self.unparent_pass()
            want[0].insert_child_after(self.pass_box, want[1][0])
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
            self.rows.rows[ssid][1][2].press()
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
            self.join(ssid)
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
        self.join(ssid, pw)

    def join(self, ssid: str, pw: str = "") -> None:
        """Connect to a network that isn't saved, or whose password is a new one.

        The password goes in on stdin (--ask). Other processes can read a command line. nmcli stores
        it in the network's saved profile, if there is one.
        """
        self.do(ssid, "connecting…", "nmcli", *(("--ask",) if pw else ()), "dev", "wifi", "connect", ssid, own=True, stdin=pw + "\n" if pw else None)

    @staticmethod
    def explain(said: str, enterprise: bool = False, doing: str = "") -> tuple[str, bool]:
        """Return a failed command's reason for the user, and whether the password was refused.

        `doing` is the row's message during the command.
        """
        low = said.lower()
        if "timed out after" in low:                # run() ended it
            return "It took too long. Try again.", False
        if "secrets were required" in low or "no secrets" in low:
            return ("It didn't connect. Check the sign-in details saved for it.", False) if enterprise else \
                ("It didn't connect. Check the password and enter it again.", True)
        if "psk" in low and "invalid" in low:
            return "A Wi-Fi password has 8 to 63 characters.", False
        if "no network with ssid" in low:
            return "It's no longer in range.", False
        return last_line(said) or ("It didn't disconnect." if doing == "disconnecting…" else "It didn't connect."), False

    @staticmethod
    def own_only() -> bool:
        """Return whether this user may keep networks only for themselves, as one without sudo.

        A profile for everybody would then ask for an administrator's password.
        """
        return bool(re.search(r"settings\.modify\.system:(auth|no)\b", out("nmcli", "-t", "-f", "PERMISSION,VALUE", "general", "permissions", env=NMCLI)))

    def do(self, ssid: str, msg: str, *cmd: str, own: bool = False, stdin: str | None = None) -> None:
        """Run a command for a row, a network's or a VPN's. `own`: it makes a profile."""
        self.pending[ssid] = msg
        self.errors.pop(ssid, None)
        self.reader.stale()
        self.render()

        def done(res) -> None:
            ok, said = res if isinstance(res, tuple) else (False, str(res))
            self.pending.pop(ssid, None)
            here = self.app.shown and self.app.current == self.name
            if not ok:
                n = next((n for n in (self.d or {}).get("nets", []) if n["ssid"] == ssid), None)
                self.errors[ssid], refused = self.explain(said, n is None or n["enterprise"], msg)
                # The password was refused, as after a change on the router: ask for it here.
                if refused and n and self.asking is None \
                        and here:
                    self.asking = ssid
                if not here:
                    name = shown_name(ssid) or HIDDEN if n else self.d["vpns"].get(ssid, ("VPN",))[0]
                    launch("notify-send", "-a", "Network", "-h", "string:desktop-entry:digitalis",
                           "-h", "string:x-canonical-private-synchronous:digitalis-network", "--", name, html.escape(self.errors[ssid], quote=False))
            self.reader.stale()
            self.render()
            self.refresh()
        bg(lambda: run(*cmd, *(("private", "yes") if own and self.own_only() else ()), stdin=stdin, timeout=45, env=NMCLI), done)

    def closed(self) -> None:
        self.asking = None
        self.errors.clear()
        self.place_pass()
        self.all = False
        self.seen = []                             # the next open sorts again
