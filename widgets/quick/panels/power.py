"""POWER: the battery, the power profile, the idle timers, and the session's end."""
from __future__ import annotations

import shutil
import time

from gi.repository import Gio, GLib, Gtk

from common import charge, hw, labels
from common.settings import IDLE_DEFAULT, IDLE_LOCK, IDLE_SLEEP

from .core import DG, bg, last_line, launch, out, read, Reader, run, state
from .ui import G, box, choice_row, group, lbl, meter, note, rule, section, Seg
from .values import NONE, Choice, colour, put, say
from .base import Panel


class Power(Panel):
    name = "power"
    ahead = True
    interval = 2000

    def build(self) -> None:
        # All the machine's own batteries, whatever the firmware calls them (BAT0, CMB0). Charge and
        # draw add up. A mouse's or a headset's battery isn't one of them.
        self.bats = hw.batteries()
        self.bat = self.bats[0] if self.bats else None
        self.busy = False                          # a battery reading runs
        # First, without a heading: the charge, how long it lasts, and the draw.
        self.pct = lbl("", "quick-big")
        put(self.pct, NONE)
        self.state = lbl("", "quick-status quick-num", 0.0)
        self.draw = lbl("", "quick-status quick-num", 0.0)
        for w in (self.state, self.draw):
            w.set_visible(False)
        info = box(True)
        info.append(self.state)
        info.append(self.draw)
        info.set_valign(Gtk.Align.CENTER)
        top = box(spacing=16, cls="quick-battery")
        figure = box(spacing=6)
        figure.append(self.pct)
        self.mark = charge.Mark(24)
        figure.append(self.mark)
        top.append(figure)
        top.append(info)
        self.level = meter()
        self.profile = Seg([("power-saver", "POWER SAVER"), ("balanced", "BALANCED"), ("performance", "PERFORMANCE")],
                           self.set_profile, name="Power profile")
        self.profile.set_sensitive(False)          # until the active one is known
        self.profile_note = note(bad=True)
        self.profile_to = Choice(lambda p: run("powerprofilesctl", "set", p), self.profile_set, self.profile)
        self.has_profiles = shutil.which("powerprofilesctl") is not None
        self.profile_reader = Reader(self.read_profile, self.reading("profile", self.show_profile))
        # The idle timers (`digitalis idle`). Plugged in, nothing dims, locks or sleeps by default.
        span = lambda k: k.upper() if k == "never" else f"{k[:-1]} {'MIN' if k[-1] == 'm' else 'H'}"   # noqa: E731
        self.ac_seg = Seg([("awake", "STAY AWAKE"), ("same", "SAME TIMERS")],
                          lambda v: self.idle_to["ac"](v), name="Plugged in")
        self.lock_seg = Seg([(k, span(k)) for k in IDLE_LOCK],
                            lambda v: self.idle_to["lock"](v), name="Lock after")
        self.sleep_seg = Seg([(k, span(k)) for k in IDLE_SLEEP],
                             lambda v: self.idle_to["sleep"](v), name="Sleep after")
        # Why a timer wasn't set, under its control, and each control's commands.
        self.idle_notes = {k: note(bad=True) for k in ("ac", "lock", "sleep")}
        self.idle_to = {k: Choice(lambda v, k=k: run(DG, "idle", k, v), lambda res, k=k: self.idle_set(k, res), seg)
                        for k, seg in (("ac", self.ac_seg), ("lock", self.lock_seg), ("sleep", self.sleep_seg))}
        self.arm: dict[str, float] = {}            # action -> when its first press armed it
        self.clicked: dict[str, float] = {}        # action -> its last press of any kind
        self.pressed: dict[str, float] = {}        # action -> its last press by the pointer
        acts = group("Session")
        self.act_btns = {}
        for key, gl, text in (("lock", G["lock"], "LOCK"), ("suspend", G["sleep"], "SLEEP"),
                              ("logout", G["logout"], "LOG OUT"), ("reboot", G["reboot"], "RESTART"),
                              ("poweroff", G["power"], "SHUT DOWN")):
            b = Gtk.Button()
            b.add_css_class("quick-act")
            inner = box(True, 2)
            inner.append(lbl(gl, "glyph", 0.5))
            t = lbl(text, "word", 0.5)
            inner.append(t)
            b.set_child(inner)
            b.set_cursor_from_name("pointer")
            b.connect("clicked", lambda _b, k=key: self.session(k))
            # Notice presses of the pointer without claiming them, for session().
            ptr = Gtk.GestureClick(button=0)
            ptr.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
            ptr.connect("pressed", lambda *_a, k=key: self.pressed.__setitem__(k, time.monotonic()))
            b.add_controller(ptr)
            self.act_btns[key] = (b, t, text)
            acts.append(b)
        if self.bat:
            for w in (top, self.level):
                self.body.append(w)
        keys = Gtk.SizeGroup(mode=Gtk.SizeGroupMode.HORIZONTAL)
        # Without power-profiles-daemon, the profile's buttons would do nothing.
        for w in (*((section("POWER PROFILE"), self.profile, self.profile_note) if self.has_profiles else ()),
                  section("WHEN IDLE"), choice_row("Lock after", self.lock_seg, keys), self.idle_notes["lock"],
                  choice_row("Sleep after", self.sleep_seg, keys), self.idle_notes["sleep"],
                  # Without a battery, the machine is always plugged in, and its timers always count
                  # (lib/digitalis/watch.py).
                  *((choice_row("Plugged in", self.ac_seg, keys), self.idle_notes["ac"]) if self.bat else ()), rule(), acts):
            self.body.append(w)
        self.show_idle()
        if self.bat:
            self.follow_charger()

    def follow_charger(self) -> None:
        """Refresh when UPower says that the charger came or went, not only at the next interval."""
        def bus_there(_src, res) -> None:
            try:
                self.system_bus = Gio.bus_get_finish(res)
            except GLib.Error:
                return
            self.system_bus.signal_subscribe("org.freedesktop.UPower", "org.freedesktop.DBus.Properties", "PropertiesChanged", None, None,
                                             Gio.DBusSignalFlags.NONE, lambda *_a: self.app.current == self.name and self.refresh())
        Gio.bus_get(Gio.BusType.SYSTEM, None, bus_there)

    def show_idle(self) -> None:
        idle = {**IDLE_DEFAULT, **state().get("idle", {})}
        for key, seg in (("ac", self.ac_seg), ("lock", self.lock_seg), ("sleep", self.sleep_seg)):
            seg.display(idle[key])

    def idle_set(self, key: str, res) -> None:
        # `digitalis idle` saves the setting, writes hypridle's config, and restarts hypridle and
        # the charger's watcher.
        ok, said = res if isinstance(res, tuple) else (False, str(res))
        self.show_idle()
        self.idle_notes[key].set_text("" if ok else last_line(said) or "That didn't take. The old timing still applies.")
        self.idle_notes[key].set_visible(not ok)

    @staticmethod
    def read_profile() -> str:
        """Return the active power profile, or "" if it is unknown.

        Asks the daemon over D-Bus, 0.25 ms. `powerprofilesctl get` is a Python program that costs
        65 ms of CPU, too much for every 2 s. It is the fallback.
        """
        try:
            bus = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
            for name, path in (("net.hadess.PowerProfiles", "/net/hadess/PowerProfiles"),
                               ("org.freedesktop.UPower.PowerProfiles", "/org/freedesktop/UPower/PowerProfiles")):
                try:
                    p = bus.call_sync(name, path, "org.freedesktop.DBus.Properties", "Get",
                                      GLib.Variant("(ss)", (name, "ActiveProfile")), GLib.VariantType("(v)"),
                                      Gio.DBusCallFlags.NONE, 500, None).unpack()[0]
                    if isinstance(p, str) and p:
                        return p
                except GLib.Error:
                    continue
        except GLib.Error:
            pass
        return out("powerprofilesctl", "get").strip()

    def set_profile(self, p: str) -> None:
        self.profile_reader.stale()
        self.profile_to(p)

    def profile_set(self, res) -> None:
        ok = isinstance(res, tuple) and res[0]
        self.profile_failed = not ok
        say(self.profile_note, "" if ok else "The power profile didn't change.")
        self.profile_reader.stale()                # read what is on now, also after a failure
        self.profile_reader()

    def show_profile(self, p) -> None:
        known = isinstance(p, str) and bool(p)
        if known:
            self.profile.display(p)
        if not self.profile.held():
            self.profile.set_sensitive(known)
        if not self.profile_failed:                # that note stays until the next try
            say(self.profile_note, "" if known else "Waiting for the power profile…")

    profile_failed = False    # the last choice failed, and its note stays
    ARM_S = 3.0               # how long an action waits for the second press
    ARM_GAP_S = 0.4           # a second press by key counts only after this pause

    def session(self, key: str) -> None:
        b, t, text = self.act_btns[key]
        now = time.monotonic()
        if key in ("logout", "reboot", "poweroff"):
            since = now - self.arm.get(key, -1e9)
            quiet = now - self.clicked.get(key, -1e9)
            self.clicked[key] = now
            # A click confirms at once. From the keyboard, the second press needs a pause, because
            # Enter held down repeats 30 times a second. See Arm in ui.py.
            by_pointer = now - self.pressed.get(key, -1e9) < 1.0
            if since <= self.ARM_S and quiet < self.ARM_GAP_S and not by_pointer:
                return                               # Enter is still held down
            if since > self.ARM_S:
                self.disarm_all()                    # only one action at a time
                self.arm[key] = now
                b.add_css_class("armed")
                t.set_text("SURE?")

                def disarm(at=now):
                    if self.arm.get(key) == at:      # no other press since
                        self.disarm_all()
                    return False
                GLib.timeout_add(int(self.ARM_S * 1000), disarm)
                return
            self.disarm_all()
        self.app.close()
        # LOCK starts the lock screen itself. `loginctl lock-session` needs hypridle to pass the
        # signal on, and does nothing if hypridle has ended.
        # SLEEP locks, and suspends only once the compositor says that it is locked.
        # `session end` closes the windows first, because Hyprland crashes if it exits with one
        # open. See session_end() in lib/digitalis/session.py.
        cmd = {"lock": [DG, "lock"], "suspend": [DG, "sleep"], "logout": [DG, "session", "end", "logout"],
               "reboot": [DG, "session", "end", "reboot"], "poweroff": [DG, "session", "end", "poweroff"]}[key]
        GLib.timeout_add(220, lambda: (launch(*cmd), False)[1])

    def disarm_all(self) -> None:
        for key in list(self.arm):
            b, t, text = self.act_btns[key]
            b.remove_css_class("armed")
            t.set_text(text)
        self.arm.clear()

    def closed(self) -> None:
        self.disarm_all()                            # the next first press only asks

    def opened(self) -> None:
        self.disarm_all()
        self.profile_failed = False                  # from the last time the panel was open
        for n in (self.profile_note, *self.idle_notes.values()):
            say(n, "")
        self.expect(*(("profile",) if self.has_profiles else ()), *(("battery",) if self.bat else ()))
        self.refresh()

    def refresh(self) -> None:
        if self.has_profiles:
            self.profile_reader()
        self.show_idle()
        if not self.bat:
            self.sub("no battery")
        if self.bat and not self.busy:
            # The first reading asks the embedded controller, about 100 ms. Not on the UI thread.
            self.busy = True
            bg(self.read_battery, self.reading("battery", self.show_battery))

    def read_battery(self) -> dict:
        """Return the draw (`pw`, µW), energy (`en`, `full`, µWh), charge (%) and status.

        Adds up all batteries. One that reports only current and charge (current_now, charge_*) is
        converted with its voltage. Charge and status are from hw.battery(), weighted by capacity.
        """
        d = {"pw": 0, "en": 0, "full": 0}
        for b in self.bats:
            def num(name: str, b=b) -> int:
                try:
                    return abs(int(read(b / name, "0") or 0))
                except ValueError:
                    return 0
            pw, en, full = num("power_now"), num("energy_now"), num("energy_full")
            if not (pw and en and full):
                v = num("voltage_now")
                pw = pw or num("current_now") * v // 10**6
                en = en or num("charge_now") * v // 10**6
                full = full or num("charge_full") * v // 10**6
            d["pw"] += pw
            d["en"] += en
            d["full"] += full
        cap, status = hw.battery() or (None, "Unknown")
        d.update(cap=cap, status=status or "Unknown")
        return d

    def show_battery(self, d) -> None:
        self.busy = False
        if not isinstance(d, dict):
            return
        cap, status = labels.finite(d.get("cap")), str(d.get("status") or "Unknown")
        pw, en, full = (labels.finite(d.get(k)) or 0 for k in ("pw", "en", "full"))
        watts = pw / 1e6
        left = ""
        # Near zero, the draw would give days. Over 99 h, show no time.
        if pw > 0 and status == "Discharging" and en and en / pw < 99:
            left = f"{labels.span(en / pw * 3600)} left"
        elif pw > 0 and status == "Charging" and full > en and (full - en) / pw < 99:
            left = f"Full in {labels.span((full - en) / pw * 3600)}"
        elif status == "Not charging":
            left = "Not charging"                      # the header and the mark say that it is plugged in
        words = labels.battery_word(status)
        self.mark.show_state(status)
        # The bar's thresholds, on battery only. The figure and the meter share the colour.
        lev = labels.level("battery", cap) if status == "Discharging" else ""
        put(self.pct, NONE if cap is None else f"{int(cap)}%", lev)
        self.state.set_text(left)
        self.state.set_visible(bool(left))
        # Held at a limit, some power still flows, and the kernel doesn't say in which direction.
        flow = {"Discharging": "Using {:.1f} W", "Charging": "Charging at {:.1f} W"}.get(status, "")
        self.draw.set_text(flow.format(watts) if watts > 0.05 else "")
        self.draw.set_visible(bool(self.draw.get_text()))
        self.level.set_visible(cap is not None)
        self.level.set_value(min(100.0, max(0.0, cap or 0)))
        colour(self.level, lev)
        self.sub(words)
