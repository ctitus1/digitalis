#!/usr/bin/env python3
"""BLUETOOTH: an adapter that comes back is seen at the next look; bluetoothctl is asked rarely."""
from _rig import App, panels, run, spin, world

world()
q = panels("bluetooth")
BACK = {**q.NO_ADAPTER, "adapter": True, "powered": True, "hci": "/org/bluez/hci0"}


def look(p) -> bool:
    """One tick; is there an adapter?"""
    p.refresh()
    assert spin(lambda: p.d is not None and not p.reader.busy)
    return p.power.get_visible()


def test_adapter_back_after_a_suspend() -> None:
    p = q.Bluetooth(App())
    answers = [q.NO_ADAPTER, BACK]
    p.reader.read = lambda: answers.pop(0)
    assert not look(p)
    assert look(p)


def test_a_daemon_restarted() -> None:
    """While bluetoothd is away, the D-Bus call fails, and bluetoothctl finds nothing, slowly.

    bluetoothctl isn't asked again for a while. The call is made at every tick, so the adapter is
    seen at once.
    """
    p = q.Bluetooth(App())
    calls = []

    def bluez() -> dict:
        calls.append("bluez")
        if len(calls) < 4:
            raise q.GLib.Error("no such name")
        return BACK

    def ctl() -> dict:
        calls.append("ctl")
        return dict(q.NO_ADAPTER)
    q.Bluetooth.read_bluez, q.Bluetooth.read_ctl = bluez, ctl
    assert not look(p) and not look(p)
    assert calls == ["bluez", "ctl", "bluez"], calls
    calls.append("")
    assert look(p) and p.d["hci"] == BACK["hci"]
    calls[:] = []                                      # it was there: one call that fails is asked of bluetoothctl
    assert not look(p) and calls == ["bluez", "ctl"], calls
    calls[:] = []
    p.__class__.absent_at -= p.ABSENT_S                # and so is one a while after it said there is none
    assert not look(p) and calls == ["bluez", "ctl"], calls


class Ask:
    """bluez's side of a question: what it was answered."""
    said = None

    def return_value(self, v) -> None:
        self.said = v.unpack() if v is not None else "yes"

    def return_dbus_error(self, name: str, _text: str) -> None:
        self.said = name


def asking(method: str, *args):
    """The panel with a phone being paired, and bluez asking about it."""
    p = q.Bluetooth(App())
    p.d = {"near": [{"mac": "AA:01", "name": "Pixel 9"}], "devs": []}
    p.pairing, inv = "AA:01", Ask()
    kind = {"RequestConfirmation": "(ou)", "RequestPasskey": "(o)", "DisplayPasskey": "(ouq)"}[method]
    p.agent_call(None, None, None, None, method, q.GLib.Variant(kind, ("/org/bluez/hci0/dev_AA_01", *args)), inv)
    return p, inv


def test_a_code_to_compare() -> None:
    p, inv = asking("RequestConfirmation", 48213)
    assert p.ask_code.get_text() == "048 213" and p.ask_ok.get_visible() and p.holds()
    p.answer(True)
    assert inv.said == "yes" and not p.holds()
    p, inv = asking("RequestConfirmation", 1)
    p.closed()                                         # Esc on a question is a no
    assert inv.said == "org.bluez.Error.Rejected"


def test_a_code_to_type_in() -> None:
    p, inv = asking("RequestPasskey")
    p.answer(True)                                     # nothing typed: still asking, and the field says so
    assert inv.said is None and p.holds() and p.ask_entry.has_css_class("bad")
    p.ask_entry.set_text("048 213")
    p.answer(True)
    assert inv.said == (48213,)


def test_a_code_for_the_device() -> None:
    """A code that the user types on the device stays, with a CANCEL that informs bluez."""
    p, inv = asking("DisplayPasskey", 48213, 0)
    assert inv.said == "yes" and p.holds() and p.ask_row.get_visible() and not p.ask_ok.get_visible()
    told = []
    p.stop_pairing = lambda: told.append(1)
    p.answer(False)
    assert told == [1] and not p.holds()


def test_the_charge_is_its_own() -> None:
    """A device's battery is beside its state, in its own colour, and only while it is connected."""
    p = q.Bluetooth(App())
    dev = {"name": "Mouse", "paired": True, "icon": "input-mouse"}
    p.show({**BACK, "near": [], "devs": [{**dev, "mac": str(b), "connected": on, "battery": b}
                                         for b, on in ((64, True), (20, True), (9, True), (50, False))]})
    got = {}

    def walk(w) -> None:
        if isinstance(w, q.Gtk.Label) and w.get_text().endswith("%"):
            got[w.get_text()] = [c for c in ("warn", "bad") if w.has_css_class(c)]
        c = w.get_first_child()
        while c is not None:
            walk(c)
            c = c.get_next_sibling()
    walk(p.body)
    assert {k: v for k, v in got.items() if k != "50%"} == {"64%": [], "20%": ["warn"], "9%": ["bad"]}, got
    assert "50%" not in got


def test_what_failed_is_said_as_it_is() -> None:
    x = q.Bluetooth.explain
    assert x("org.bluez.Error.Failed", "connecting…") == "It didn't connect."
    assert x(q.PAIRED + "org.bluez.Error.Failed", "pairing…") == "Paired, but it didn't connect."
    assert x("br-connection-page-timeout", "connecting…").startswith("It didn't answer")
    assert set(q.FAILED) == {"connecting…", "disconnecting…", "pairing…"}


def test_still_off_only_while_it_is() -> None:
    p = q.Bluetooth(App())
    real, q.run = q.run, lambda *_a, **_k: (False, "Failed")
    answers = [{**BACK, "powered": False}, BACK]
    p.reader.read = lambda: answers.pop(0)
    try:
        p.set_power(True)
        assert spin(lambda: not answers[1:] and not p.reader.busy)
        assert p.problem.get_visible() and p.problem.get_text() == "Bluetooth is still off."
        assert look(p) and not p.problem.get_visible()
    finally:
        q.run = real


def test_a_scan_finds_the_eleventh() -> None:
    """A device that is switched on last is in the list, below those that were there."""
    p = q.Bluetooth(App())
    near = [{"mac": f"{i:02}", "name": f"D{i}"} for i in range(12)]
    p.show({**BACK, "devs": [], "near": near[:11]})
    p.show({**BACK, "devs": [], "near": near[::-1]})
    assert list(p.near_rows.rows) == [x["mac"] for x in near]


if __name__ == "__main__":
    run(globals())
