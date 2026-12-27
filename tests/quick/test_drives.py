#!/usr/bin/env python3
"""USB sticks: what is offered, and what each step says and shows."""
import os

from _rig import App, panels, run, spin, world

root = world()
drives = panels("drives")
from _drives import Drive, Monitor, Volume  # noqa: E402

said, started = [], []
drives._say = lambda _k, title, body="", clicked=None: said.append((title, body, clicked))
drives.launch = lambda *cmd: started.append(cmd)
drives.shutil.which = lambda _name: "/usr/bin/nautilus"


def shown(shelf) -> list[tuple[str, str, bool]]:
    """Each row: its name, its tag and whether EJECT is there."""
    out = []
    for _w, (_k, row, tag, _free, eject) in shelf.rows.rows.values():
        out.append((row.get_child().get_first_child().get_next_sibling().get_text(), tag.get_text(), eject.get_visible()))
    return out


def test_from_the_plug_to_the_pocket() -> None:
    stick, inside = Volume("Thesis", str(root)), Volume("Windows", "/mnt", inside=True)
    drives._monitor = Monitor(stick, inside)
    shelf = drives.Shelf(App().close)
    assert shelf.get_visible() and shown(shelf) == [("Thesis", "OPEN", False)], shown(shelf)
    drives._came(inside)
    assert not said
    drives._came(stick)
    assert said[0][:2] == ("Thesis is plugged in", "Click to open it.") and not stick.mounted, "nothing is mounted by itself"
    said[0][2]()                                     # the click
    assert shown(shelf) == [("Thesis", "OPENING…", False)] and not started
    drives.open_it("/dev/Thesis")                    # a second click meanwhile
    stick.done(stick, None)
    assert started == [("nautilus", "--new-window", root.as_uri())] and shown(shelf) == [("Thesis", "", True)], (started, shown(shelf))
    free = next(iter(shelf.rows.rows.values()))[1][3]
    assert spin(lambda: free.get_text().endswith(" free")), free.get_text()

    del said[:]
    stick.drive.busy = True
    was = os.getcwd()
    os.chdir(root)                                   # this process uses it
    try:
        drives.eject("/dev/Thesis")
        assert shown(shelf) == [("Thesis", "EJECTING…", False)]
        stick.drive.done(stick.drive, None)
        assert spin(lambda: said)
    finally:
        os.chdir(was)
    assert said[0][0] == "Thesis is still in use" and "By python3" in said[0][1] and shown(shelf) == [("Thesis", "", True)], said
    stick.drive.busy = False
    drives.eject("/dev/Thesis")
    stick.drive.done(stick.drive, None)
    assert said[1][0] == "Thesis can be taken out" and shown(shelf) == [("Thesis", "OPEN", False)], said
    drives._monitor = Monitor(inside)
    drives._changed()
    assert not shelf.get_visible() and not shown(shelf)
    drives.open_it("/dev/Thesis")                    # its card is still up, and it has gone
    drives.eject("/dev/Thesis")


def test_a_program_that_ends_meanwhile() -> None:
    """It has a file there, and its name is gone a moment later: the card names no one, instead of an empty name."""
    was, name = os.getcwd(), drives.procs.name
    os.chdir(root)
    drives.procs.name = lambda _pid: ""
    try:
        assert drives.users(str(root)) == []
    finally:
        os.chdir(was)
        drives.procs.name = name


def test_two_on_one() -> None:
    d = Drive()
    drives._monitor = Monitor(Volume("A", str(root), True, drive=d), Volume("B", str(root), True, drive=d))
    shelf = drives.Shelf(App().close)
    drives.eject("/dev/A")
    d.done(d, None)
    assert [name for name, _t, out in shown(shelf) if out] == []


run(globals())
