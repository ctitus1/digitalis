"""BLUETOOTH: power, paired devices, scanning, and pairing with its codes."""
from __future__ import annotations

import os
import re
import time

from gi.repository import Gio, GLib, Gtk

from common import labels
from common.keep import keep

from .core import bg, launch, out, Reader, run
from .ui import G, Arm, box, button, item, Keyed, lbl, name_it, note, section, set_item, spacer, Toggle
from .values import colour
from .base import Panel

AGENT_PATH = "/org/digitalis/quick/agent"
AGENT_XML = """<node><interface name="org.bluez.Agent1">
  <method name="Release"/>
  <method name="RequestPinCode"><arg type="o" direction="in"/><arg type="s" direction="out"/></method>
  <method name="DisplayPinCode"><arg type="o" direction="in"/><arg type="s" direction="in"/></method>
  <method name="RequestPasskey"><arg type="o" direction="in"/><arg type="u" direction="out"/></method>
  <method name="DisplayPasskey"><arg type="o" direction="in"/><arg type="u" direction="in"/><arg type="q" direction="in"/></method>
  <method name="RequestConfirmation"><arg type="o" direction="in"/><arg type="u" direction="in"/></method>
  <method name="RequestAuthorization"><arg type="o" direction="in"/></method>
  <method name="AuthorizeService"><arg type="o" direction="in"/><arg type="s" direction="in"/></method>
  <method name="Cancel"/>
</interface></node>"""
NO_ADAPTER = {"adapter": False, "powered": False, "devs": [], "near": [], "hci": None}

PAIRED = "paired: "                          # prefix: it paired, but the connection after it failed
FAILED = {"connecting…": "It didn't connect.", "disconnecting…": "It didn't disconnect.", "pairing…": "It didn't pair."}


class Bluetooth(Panel):
    name = "bluetooth"
    ahead = True
    interval = 2500
    BLUEZ_MS = 2000                            # timeout of a D-Bus call, on a thread
    ABSENT_S = 15.0                            # ask bluetoothctl again after this. See read
    absent_at = -1e9                           # when it last found no adapter
    system_bus: Gio.DBusConnection | None = None

    def build(self) -> None:
        self.power = Toggle(self.set_power)
        self.scan = button(G["refresh"], "quick-icon", self.start_scan)       # the icon of NETWORK's scan
        name_it(self.scan, "Scan for devices")
        self.list, self.near = box(True), box(True)
        self.paired_rows, self.near_rows = Keyed(self.list), Keyed(self.near)
        self.near_head = section("NEARBY")
        self.pending: dict[str, str] = {}
        self.errors: dict[str, str] = {}           # mac -> why its last action failed
        self.problem = note(bad=True)              # why the power switch failed
        self.wanted: bool | None = None            # and what it was set to
        self.scan_until = 0.0
        self.scanning = False
        self.looked = False                        # a scan has run since the panel opened
        self.key = None
        self.d: dict | None = None
        self.near_seen: list[str] = []             # NEARBY's order while open. See stable
        self.reader = Reader(self.read, self.reading("read", self.show))
        # Pairing: bluez asks this process, its agent, to show or confirm a code.
        self.agent_id = 0
        self.pairing: str | None = None            # the only device that the agent answers for
        self.refused = False                       # the user turned its code down
        self.stop_pairing = None                   # cancels this pairing in bluez
        self.asked = None                          # (kind, invocation) that waits for an answer
        self.showing = False                       # a code to type on the device is visible
        self.ask_text = note()
        self.ask_code = lbl("", "quick-code", 0.0)
        self.ask_code.set_selectable(False)
        self.ask_entry = Gtk.Entry(hexpand=True, placeholder_text="Code shown on the device",
                                   input_purpose=Gtk.InputPurpose.DIGITS)
        self.ask_entry.connect("activate", lambda *_: self.answer(True))
        self.ask_entry.connect("changed", lambda e: e.remove_css_class("bad"))
        self.ask_ok = button("CONFIRM", "quick-btn on", lambda: self.answer(True))
        self.ask_no = button("CANCEL", "quick-btn", lambda: self.answer(False))
        ask_row = box(spacing=8)
        for w in (spacer(), self.ask_no, self.ask_ok):
            ask_row.append(w)
        self.ask_row = box(True, spacing=8, cls="quick-pass ask")     # as wide as the panel, for the field's hint
        self.ask_row.append(self.ask_entry)
        self.ask_row.append(ask_row)
        self.ask = box(True, cls="quick-ask")
        for w in (self.ask_text, self.ask_code, self.ask_row):
            self.ask.append(w)
        self.ask.set_visible(False)
        # The panel's title says BLUETOOTH already, so the switch is beside DEVICES.
        self.head = section("DEVICES", self.scan, self.power)
        name_it(self.power, "Bluetooth")          # a screen reader needs the switch's real name
        for w in (self.head, self.problem, self.ask, self.list, self.near_head, self.near):
            self.body.append(w)
        self.near_head.set_visible(False)         # until a reading has some
        self.foot("Bluetooth manager", lambda: self.open_app("blueman-manager"), needs="blueman-manager")

    def set_power(self, on: bool) -> None:
        self.reader.stale()

        def go():
            if on:
                run("rfkill", "unblock", "bluetooth")
            return run("bluetoothctl", "power", "on" if on else "off")

        def done(res) -> None:
            ok, said = res if isinstance(res, tuple) else (False, str(res))
            self.wanted = None if ok else on
            self.problem.set_text("" if ok else f"Bluetooth is still {'off' if on else 'on'}.")
            self.problem.set_visible(not ok)
            self.power.settle()
            self.reader.stale()
            self.refresh()
        bg(go, done)

    def start_scan(self) -> None:
        self.scan_until = time.monotonic() + 15
        self.scan.add_css_class("spin")
        self.looked = True
        launch("bluetoothctl", "--timeout", "15", "scan", "on")
        if not self.scanning:                  # a second click extends the scan, not the refreshes
            self.scanning = True
            GLib.timeout_add(1200, keep(self._scan_tick))

    def _scan_tick(self) -> bool:
        if self.app.current != self.name or not self.app.shown or time.monotonic() > self.scan_until:
            self.scanning = False
            self.scan.remove_css_class("spin")
            if self.d:
                self.show(self.d)              # what NEARBY says without a device
            return False
        self.refresh()
        return True

    @staticmethod
    def devices(*filt: str) -> dict[str, str]:
        res = {}
        for line in out("bluetoothctl", "devices", *filt).splitlines():
            m = re.match(r"Device ([0-9A-F:]{17}) (.+)", line.strip())
            if m:
                res[m.group(1)] = m.group(2)
        return res

    @classmethod
    def read(cls) -> dict:
        """Return bluez's state from one D-Bus call, or else from bluetoothctl.

        bluetoothctl needs a process for each device, and waits 4 s for a bluez that isn't there. So
        after it has found no adapter, it isn't asked for ABSENT_S. The D-Bus call is still made,
        and finds an adapter that comes back, as after a suspend.
        """
        try:
            d = cls.read_bluez()
            if d["adapter"]:
                cls.absent_at = -1e9           # an adapter: bluetoothctl may be asked again
            return d
        except Exception:  # noqa: BLE001 - no bluez on the bus, a timeout, an odd reply: the old way
            cls.system_bus = None
        if time.monotonic() - cls.absent_at < cls.ABSENT_S:
            return dict(NO_ADAPTER)
        d = cls.read_ctl()
        if not d["adapter"]:
            cls.absent_at = time.monotonic()
        return d

    @classmethod
    def read_bluez(cls) -> dict:
        if cls.system_bus is None or cls.system_bus.is_closed():
            cls.system_bus = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
        objs = cls.system_bus.call_sync("org.bluez", "/", "org.freedesktop.DBus.ObjectManager", "GetManagedObjects",
                                        None, GLib.VariantType("(a{oa{sa{sv}}})"), Gio.DBusCallFlags.NO_AUTO_START,
                                        cls.BLUEZ_MS, None).unpack()[0]
        adapters = sorted(p for p, ifs in objs.items() if "org.bluez.Adapter1" in ifs)
        if not adapters:
            return dict(NO_ADAPTER)
        hci = adapters[0]
        devs, near = [], []
        for path, ifs in objs.items():
            dev = ifs.get("org.bluez.Device1")
            if dev is None or not path.startswith(hci + "/"):
                continue
            mac = str(dev.get("Address", ""))
            if dev.get("Paired"):
                bat = (ifs.get("org.bluez.Battery1") or {}).get("Percentage")
                devs.append({"mac": mac, "name": str(dev.get("Alias") or dev.get("Name") or mac),
                             "connected": bool(dev.get("Connected")),
                             "battery": int(bat) if bat is not None else None, "icon": str(dev.get("Icon", ""))})
            elif dev.get("Name"):                  # most without a name are phones and beacons that pass by
                near.append((-int(dev.get("RSSI", -999)), {"mac": mac, "name": str(dev["Name"])}))
        # All with a name, the strongest first. stable() keeps their order while the panel is open.
        return {"adapter": True, "powered": bool(objs[hci]["org.bluez.Adapter1"].get("Powered")), "hci": hci,
                "devs": sorted(devs, key=lambda d: (not d["connected"], d["name"])),
                "near": [d for _rssi, d in sorted(near, key=lambda x: (x[0], x[1]["name"]))][:30]}

    @classmethod
    def read_ctl(cls) -> dict:
        show = out("bluetoothctl", "show", timeout=4)
        if "Controller" not in show:
            return dict(NO_ADAPTER)
        allv, paired = cls.devices(), cls.devices("Paired")
        devs = []
        for mac, name in paired.items():
            info = out("bluetoothctl", "info", mac, timeout=4)
            bat = re.search(r"Battery Percentage: \S+ \((\d+)\)", info)
            icon = re.search(r"Icon: (\S+)", info)
            devs.append({"mac": mac, "name": name, "connected": "Connected: yes" in info,
                         "battery": int(bat.group(1)) if bat else None, "icon": icon.group(1) if icon else ""})
        near = [{"mac": m, "name": n} for m, n in allv.items()
                if m not in paired and n.replace("-", ":") != m]
        return {"adapter": True, "powered": "Powered: yes" in show, "hci": None,
                "devs": sorted(devs, key=lambda d: (not d["connected"], d["name"])), "near": near[:30]}

    def opened(self) -> None:
        if time.monotonic() - self.got_at.get("read", -1e9) > self.FRESH_S:
            self.near_seen = []            # from a read_ahead() without an open: sort again
        self.expect("read")
        self.refresh()

    def refresh(self) -> None:
        self.reader()

    def stable(self, near: list[dict]) -> list[dict]:
        """Return NEARBY in the order in which the open panel first had it.

        Sorted by signal, two devices could change places during a click, and the wrong one would
        be paired. A new one goes to the end.
        """
        by = {x["mac"]: x for x in near}
        self.near_seen = [m for m in self.near_seen if m in by] + [x["mac"] for x in near if x["mac"] not in self.near_seen]
        return [by[m] for m in self.near_seen]

    @staticmethod
    def glyph(icon: str) -> str:
        return {"audio-headset": G["head"], "audio-headphones": G["head"], "audio-card": G["speaker"],
                "input-mouse": G["mouse"], "input-keyboard": G["keyboard"], "phone": G["phone"]}.get(icon, G["dev"])

    def show(self, d) -> None:
        if isinstance(d, Exception):
            self.fail(d)
            return
        d = {**d, "near": self.stable(d["near"])}
        self.d = d
        adapter = d.get("adapter", True)
        self.power.display(d["powered"])
        if self.wanted == d["powered"]:            # it worked after all
            self.problem.set_visible(False)
        for w in (self.power, self.scan):          # without an adapter, there is nothing to switch or scan
            w.set_visible(adapter)
        self.scan.set_sensitive(d["powered"])
        n = sum(1 for x in d["devs"] if x["connected"])
        self.sub(f"{n} connected" if n else ("on" if d["powered"] else "off" if adapter else "no adapter"))
        if d["powered"] and not d["devs"] and not d["near"] and not self.looked and self.app.shown and self.app.current == self.name:
            self.start_scan()                      # nothing here yet, so it can only be a new device
        key = (tuple(tuple(x.values()) for x in d["devs"]), tuple(tuple(x.values()) for x in d["near"]),
               tuple(sorted(self.pending.items())), tuple(sorted(self.errors.items())), d["powered"], adapter,
               self.scanning, self.looked)
        if key == self.key:
            return
        self.key = key
        devs, near = {x["mac"]: x for x in d["devs"]}, {x["mac"]: x for x in d["near"]}

        def under(nt: Gtk.Label, mac: str) -> None:
            err = self.errors.get(mac, "")
            nt.set_text(err)
            nt.set_visible(bool(err))

        def fill_dev(mac: str, parts) -> None:
            row, nt, arm, charge = parts
            x = devs[mac]
            sure = x["connected"] and arm.on() and mac not in self.pending
            state = self.pending.get(mac) or ("disconnect?" if sure else "failed" if mac in self.errors
                                               else "connected" if x["connected"] else "paired")
            # The battery is a value of its own beside the state, and only while connected: bluez
            # keeps the last one. A row that asks "disconnect?" shows only that.
            bat = x["battery"] if x["connected"] and not sure and mac not in self.pending else None
            charge.set_text(f"{bat}%" if bat is not None else "")
            charge.set_visible(bat is not None)
            colour(charge, labels.level("battery", bat))
            cls = "warn" if sure else "bad" if mac in self.errors and mac not in self.pending else \
                "on" if x["connected"] else ""
            set_item(row, self.glyph(x["icon"]), x["name"], state, x["connected"], cls)
            under(nt, mac)

        def fill_near(mac: str, parts) -> None:
            row, nt, *_ = parts
            failed = mac in self.errors and mac not in self.pending
            set_item(row, G["bt"], near[mac]["name"], self.pending.get(mac) or ("failed" if failed else "pair"),
                     False, "bad" if failed else "")
            under(nt, mac)
        self.paired_rows.sync(list(devs), lambda mac: self.row(lambda: self.toggle(mac), mac), fill_dev,
                              empty="Nothing paired yet" if d["powered"] else "Bluetooth is off" if adapter
                              else "No Bluetooth adapter")
        self.near_rows.sync(list(near), lambda mac: self.row(lambda: self.pair(mac)), fill_near,
                            empty="Looking for devices…" if self.scanning else "Nothing found. Is the device in pairing mode?")
        around = d["powered"] and (bool(near) or self.looked)
        self.near_head.set_visible(around)
        self.near.set_visible(around)

    def row(self, action, paired: str = "") -> tuple[Gtk.Widget, tuple]:
        """Build a device's row and the note under it. A paired one asks before it disconnects."""
        wrap = box(True)
        charge = lbl("", "quick-tag charge", 1.0)
        charge.set_visible(False)
        row, _tag = item("", "", "", False, action, extra=charge)
        nt = note(bad=True)
        nt.add_css_class("under-row")
        wrap.append(row)
        wrap.append(nt)
        arm = None
        if paired:
            def armed(_on: bool) -> None:
                self.key = None
                if self.d:
                    self.show(self.d)
            arm = Arm(row, armed, lambda: self.act(paired, "disconnecting…",
                                                   lambda: run("bluetoothctl", "--timeout", "20", "disconnect", paired)))
        return wrap, (row, nt, arm, charge)

    @staticmethod
    def explain(said: str, doing: str = "") -> str:
        """Return a failed command's reason for the user. `doing` is the row's message meanwhile."""
        if said.startswith(PAIRED):
            return "Paired, but it didn't connect."
        low = said.lower()
        if "page-timeout" in low or "page timeout" in low or "host-down" in low or "host is down" in low:
            return "It didn't answer. Check that it's on and nearby."
        if "authenticationcanceled" in low:
            return "The device cancelled the pairing."
        if "authenticationtimeout" in low:
            return "The pairing ran out of time."
        if "authentication" in low:
            return "The pairing wasn't confirmed."
        if "not available" in low:
            return "Bluetooth can't see it any more."
        return FAILED.get(doing, "That didn't work.")

    def act(self, mac: str, msg: str, fn, after=None) -> None:
        """Run fn on a thread for a device. `after`, on the UI thread, can replace its result."""
        self.errors.clear()                        # an error stays until the next action
        self.pending[mac] = msg
        self.reader.stale()
        self.key = None
        self.show(self.d)

        def done(res) -> None:
            if after is not None:
                res = after(res)
            ok, said = res if isinstance(res, tuple) else (False, str(res))
            self.pending.pop(mac, None)
            if not ok:
                self.errors[mac] = self.explain(said, msg)
            self.reader.stale()
            self.show(self.d)
            self.refresh()
        bg(fn, done)

    def toggle(self, mac: str) -> None:
        x = next((x for x in (self.d or {}).get("devs", []) if x["mac"] == mac), None)
        if x is None or mac in self.pending:
            return
        if x["connected"]:
            self.paired_rows.rows[mac][1][2].press()       # asks once more. See row
            return
        self.act(mac, "connecting…", lambda: run("bluetoothctl", "--timeout", "20", "connect", mac))

    def pair(self, mac: str) -> None:
        if mac in self.pending or self.pairing:
            return
        hci, bus = (self.d or {}).get("hci"), self.system_bus
        if not hci or bus is None or not self.agent_on(bus):
            def old():                            # no bluez on the bus: pair without an agent
                ok, msg = run("bluetoothctl", "--timeout", "25", "pair", mac)
                if not ok and "AlreadyExists" not in msg:
                    return ok, msg
                run("bluetoothctl", "trust", mac)
                ok, msg = run("bluetoothctl", "--timeout", "20", "connect", mac)
                return ok, msg if ok else PAIRED + msg
            self.act(mac, "pairing…", old)
            return
        self.pairing = mac
        dev = f"{hci}/dev_{mac.replace(':', '_')}"

        def call(path: str, iface: str, method: str, args=None, ms: int = 3000):
            return bus.call_sync("org.bluez", path, iface, method, args, None, Gio.DBusCallFlags.NONE, ms, None)

        def go():
            """Pair, trust and connect over D-Bus, so that bluez asks agent_call() for a code.

            Without a terminal, bluetoothctl registers no agent. A keyboard's passkey or a phone's
            confirmation would reach nobody.
            """
            try:
                call("/org/bluez", "org.bluez.AgentManager1", "RegisterAgent",
                     GLib.Variant("(os)", (AGENT_PATH, "KeyboardDisplay")))
                try:
                    call(dev, "org.bluez.Device1", "Pair", ms=60000)
                except GLib.Error as e:
                    if "AlreadyExists" not in e.message:
                        return False, e.message
                finally:
                    try:
                        call("/org/bluez", "org.bluez.AgentManager1", "UnregisterAgent", GLib.Variant("(o)", (AGENT_PATH,)))
                    except GLib.Error:
                        pass
                try:
                    call(dev, "org.freedesktop.DBus.Properties", "Set",
                         GLib.Variant("(ssv)", ("org.bluez.Device1", "Trusted", GLib.Variant("b", True))))
                    call(dev, "org.bluez.Device1", "Connect", ms=20000)
                except GLib.Error as e:
                    return False, PAIRED + e.message
                return True, ""
            except GLib.Error as e:
                return False, e.message

        def stop() -> None:
            def cancel() -> None:
                try:
                    call(dev, "org.bluez.Device1", "CancelPairing")
                except GLib.Error:                 # already over
                    pass
            bg(cancel)
        self.stop_pairing = stop

        def done_pairing(res):
            refused, self.pairing, self.refused, self.stop_pairing = self.refused, None, False, None
            self.show_ask(None)
            # bluez reports a code that the user turned down as the device's refusal. That is no error.
            return (True, "") if refused else res
        self.refused = False
        self.act(mac, "pairing…", go, after=done_pairing)

    # bluez's agent ----------------------------------------------------------------
    def agent_on(self, bus: Gio.DBusConnection) -> bool:
        """Export the org.bluez.Agent1 object. Only pair() registers it with bluez, for its time."""
        if self.agent_id:
            return True
        try:
            info = Gio.DBusNodeInfo.new_for_xml(AGENT_XML).interfaces[0]
            reg = getattr(bus, "register_object_with_closures2", None) or bus.register_object
            self.agent_id = reg(AGENT_PATH, info, self.agent_call, None, None)
        except (GLib.Error, TypeError):
            self.agent_id = 0
        return bool(self.agent_id)

    def agent_call(self, _conn, _sender, _path, _iface, method: str, params, inv) -> None:
        """Answer bluez, on the UI thread, about the device that is being paired and no other.

        Anything else is refused, such as a stranger's request to pair.
        """
        args = params.unpack() if params is not None else ()
        if method in ("Release", "Cancel"):
            self.show_ask(None)
            inv.return_value(None)
            return
        mac = str(args[0]).rsplit("/dev_", 1)[-1].replace("_", ":") if args else ""
        if mac != self.pairing:
            inv.return_dbus_error("org.bluez.Error.Rejected", "Not pairing that device")
            return
        name = next((x["name"] for x in (self.d or {}).get("near", []) + (self.d or {}).get("devs", [])
                     if x["mac"] == mac), "the device")
        if method in ("RequestAuthorization", "AuthorizeService"):
            inv.return_value(None)                    # the user has just asked to pair this device
        elif method == "RequestConfirmation":
            self.show_ask(("confirm", inv), f"Confirm on both only if {name} shows this code.", f"{args[1]:06d}")
        elif method == "DisplayPasskey":
            self.show_ask(None, f"Type this code and press Enter on {name}.", f"{args[1]:06d}")
            inv.return_value(None)
        elif method == "DisplayPinCode":
            self.show_ask(None, f"Type this code and press Enter on {name}.", str(args[1]))
            inv.return_value(None)
        elif method == "RequestPinCode":
            # An older keyboard: this side chooses the PIN, and the user types it on the keyboard.
            pin = f"{int.from_bytes(os.urandom(3), 'big') % 1000000:06d}"
            self.show_ask(None, f"Type this code and press Enter on {name}.", pin)
            inv.return_value(GLib.Variant("(s)", (pin,)))
        elif method == "RequestPasskey":
            self.show_ask(("passkey", inv), f"Enter the code shown on {name}.")
        else:
            inv.return_dbus_error("org.bluez.Error.Rejected", "Not supported")

    def show_ask(self, asked, text: str = "", code: str = "") -> None:
        """Show what pairing needs from the user, above the lists, or hide it without arguments.

        `asked` waits for CONFIRM or CANCEL. A code to type on the device has only CANCEL. An open
        question is refused first.
        """
        if self.asked is not None and asked is not self.asked:
            old, self.asked = self.asked, None
            try:
                old[1].return_dbus_error("org.bluez.Error.Canceled", "Superseded")
            except GLib.Error:
                pass
        self.asked = asked
        self.ask_text.set_text(text)
        self.ask_text.set_visible(bool(text))
        self.showing = bool(code) and asked is None
        self.ask_code.set_text(f"{code[:3]} {code[3:]}" if len(code) == 6 and code.isdigit() else code)
        self.ask_code.set_visible(bool(code))
        self.ask_row.set_visible(asked is not None or self.showing)
        self.ask_ok.set_visible(asked is not None)
        self.ask_entry.set_visible(asked is not None and asked[0] == "passkey")
        self.ask_entry.set_text("")
        self.ask.set_visible(bool(text) or asked is not None)
        if self.holds() and self.app.shown and self.app.current == self.name:
            # A question gets the keyboard, so Enter answers it, and keeps the panel open (holds).
            # Without that, bluez would wait when the pointer leaves for the phone. A code to type
            # elsewhere has no focus here, because Enter is meant for the device.
            self.app.set_pinned(True)
            if asked is None:
                self.app.win.set_focus(None)
            else:
                (self.ask_entry if asked[0] == "passkey" else self.ask_ok).grab_focus()
                self.app.win.set_focus_visible(True)

    def holds(self) -> bool:
        return self.asked is not None or self.showing

    def answer(self, yes: bool) -> None:
        if self.asked is None:
            if self.showing and not yes:            # a code that is only shown: Pair() ends
                self.refused = True
                if self.stop_pairing is not None:
                    self.stop_pairing()
                self.show_ask(None)
            return
        kind, inv = self.asked
        self.asked = None
        digits = re.sub(r"\D", "", self.ask_entry.get_text())
        if not yes:
            self.refused = True
            inv.return_dbus_error("org.bluez.Error.Rejected", "Rejected by you")
        elif kind == "passkey":
            if not 1 <= len(digits) <= 6:
                self.asked = (kind, inv)               # not a code: keep asking, and mark the field
                self.ask_entry.add_css_class("bad")
                self.ask_entry.grab_focus()
                return
            inv.return_value(GLib.Variant("(u)", (int(digits),)))
        else:
            inv.return_value(None)
        self.show_ask(None, "Pairing…" if yes else "")

    def closed(self) -> None:
        if self.asked is not None:                  # closed with a question open, as by Esc: a "no"
            self.answer(False)
        self.errors.clear()
        self.looked = False
        self.near_seen = []                         # the next open sorts again
