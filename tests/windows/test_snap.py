# long, covers: widgets/snap/
"""The capture overlay's plumbing, with grim and Hyprland made up: no display, nothing captured."""
import os
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from types import SimpleNamespace

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "widgets" / "snap"))

try:
    import gi
    gi.require_version("Gtk", "4.0")
except (ImportError, ValueError) as e:
    print(f"skipped: no GTK here ({e})")
    raise SystemExit(0) from None
import snap  # noqa: E402  (first: it sets the path)
import files  # noqa: E402
import frames  # noqa: E402
import record  # noqa: E402

BACKENDS = record.backends               # some tests put others in their place

files.to_clipboard = lambda _png: "no clipboard in a test"      # never the desk's own


def test_a_capture_that_cannot_start_leaves_nothing_running() -> None:
    real, thread, made, reading = subprocess.Popen, frames.threading.Thread, [], []
    room = [0, 0]                                # how many processes and threads there is room for

    def popen(_cmd, **k):
        if len(made) == room[0]:
            raise OSError(24, "Too many open files")
        made.append(real(["head", "-c", "9000000", "/dev/zero"], **k))
        return made[-1]

    def reader(**k):
        if len(reading) == room[1]:
            raise RuntimeError("can't start new thread")
        reading.append(thread(**k))
        return reading[-1]
    frames.subprocess.Popen, frames.threading.Thread = popen, reader
    try:
        for n in ((1, 9), (2, 0), (2, 1)):
            room[:] = n
            assert frames.grab([SimpleNamespace(name="X", pix=None, pix_c=None)]) is False
            assert all(p.poll() is not None for p in made), "a grim is still there, writing to a pipe nobody reads"
            assert all(p.stdout.closed for p in made) and not any(t.is_alive() for t in reading)
            made.clear()
            reading.clear()
    finally:
        frames.subprocess.Popen, frames.threading.Thread = real, thread
        for p in made:
            p.kill()


def spin(seconds: float, until=lambda: False) -> None:
    ctx, end = snap.GLib.MainContext.default(), time.monotonic() + seconds
    while time.monotonic() < end and not until():
        ctx.iteration(False)
        time.sleep(0.002)


def app(**k) -> snap.Snap:
    """A Snap that was never built (no windows, no sockets), and what it was asked to do."""
    a = snap.Snap(None)
    a.did = []
    for name in ("open", "instant"):
        setattr(a, name, lambda *args, name=name: a.did.append((name, *args)))
    for key, v in k.items():
        setattr(a, key, v)
    return a


def test_the_lock_cancels_a_capture_that_waits_for_the_fade() -> None:
    """A key while the last overlay fades out opens the next one after 80 ms.

    It doesn't if the screen locks.
    """
    fading = SimpleNamespace(win=SimpleNamespace(get_visible=lambda: True))
    for words, did in ((["toggle", "shot"], ("open", "shot", "area")), (["screen"], ("instant", "screen"))):
        a = app(views={"A": fading})
        a.unmap = a.views.clear
        a.command(words)
        a.locking()
        spin(0.12)
        assert not a.did, f"{words}: captured after the lock: {a.did}"
        a = app(views={"A": fading})
        a.unmap = a.views.clear
        a.command(words)
        spin(0.12)
        assert a.did == [did], a.did


def test_a_slow_capture_holds_up_nothing() -> None:
    """An output doesn't answer grim. The UI thread runs on, and the lock still cancels it."""
    mon = {"name": "A", "x": 0, "y": 0, "width": 100, "height": 100, "scale": 1.0, "focused": True}
    held = [False]                               # Hyprland's word on whether the session is locked
    snap.hj = frames.hj = lambda what: [mon] if what == "monitors" else {"locked": held[0]} if what == "locked" else {}
    snap.screen_sizes = lambda: {"A": (100, 100)}
    snap.gdk_monitor = lambda name: object()
    snap.notify = lambda *a, **k: None

    def slow(_frames, **_k):
        time.sleep(0.1)
        return True
    snap.grab = slow
    for cancel, shown in ((lambda a: None, 1), (lambda a: a.locking(), 0), (lambda a: a.early_escape(), 0), (lambda a: a.command(["toggle", "shot"]), 0)):
        a = snap.Snap(None)
        a.layer, a.tools, up = True, {"grim": True}, []
        a.present = lambda *args, up=up: up.append(args)
        t = time.monotonic()
        a.open("shot", "area")
        assert time.monotonic() - t < 0.08, "the UI thread waited for grim"
        cancel(a)
        spin(2 if shown else 0.2, lambda shown=shown, up=up: shown and up)
        assert len(up) == shown and a.freezing is None, (len(up), shown)
    sent = []
    snap.save_shot = lambda wanted, *args: sent.append(args) if wanted() else None
    for lock in (False, True):
        a = snap.Snap(None)
        a.tools = {"grim": True}
        a.instant("screen")
        if lock:
            a.locking()
        spin(0.2 if lock else 2, lambda lock=lock: sent and not lock)
    assert len(sent) == 1, "a picture taken across the lock was kept"
    # a lock that sends no word: there before the capture, or while grim runs (hyprlock never tells)
    for before in (True, False):
        for ask in (lambda a: a.open("shot", "area"), lambda a: a.instant("screen")):
            a, up = snap.Snap(None), []
            a.layer, a.tools, held[0] = True, {"grim": True}, before
            a.present = lambda *args, up=up: up.append(args)
            ask(a)
            spin(0.05)
            held[0] = not before                 # locked by the end, or unlocked: neither is kept
            spin(0.15)
            assert not up and len(sent) == 1, f"kept across a lock (locked before: {before})"
    held[0] = False


def test_a_password_prompt_that_came_meanwhile() -> None:
    """The freeze takes a moment. Over a prompt that came in it, the toolbar would get the password."""
    a, was = app(), snap.modal.refused
    a.present = lambda *_a: a.did.append("shown")
    try:
        for prompt in (True, False):
            snap.modal.refused = lambda on=prompt: on
            asked = a.freezing = {"kind": "shot", "area": "area"}
            real, snap.gdk_monitor = snap.gdk_monitor, lambda _name: object()
            a.frozen(asked, [SimpleNamespace(name="X")], True, {"unlocked": True}, 0.0)
            snap.gdk_monitor = real
            assert ("shown" in a.did) != prompt, (prompt, a.did)
    finally:
        snap.modal.refused = was


def test_a_key_pressed_again_before_the_capture() -> None:
    """The same key again is one capture.

    Print closes the overlay, and Shift+Print takes the later picture. The recording's key turns a
    coming overlay into the recorder, as on an open one.
    """
    sent, up = [], []
    snap.save_shot = lambda wanted, *args: sent.append(args) if wanted() else None
    for first, then, want in ((["toggle", "shot"], ["toggle", "rec"], ["rec"]), (["toggle", "rec"], ["toggle", "shot"], ["shot"]),
                              (["toggle", "shot"], ["toggle"], []), (["toggle", "shot"], ["open"], ["shot"]),
                              (["screen"], ["screen"], [1]), (["toggle", "shot"], ["screen"], [1])):
        for settling in (False, True):           # while grim is at it, and while a window still glides
            a = snap.Snap(None)
            a.layer, a.tools = True, {"grim": True}
            a.settle = SimpleNamespace(escaped=0.0, wait=lambda settling=settling: 0.05 if settling else 0)
            a.present = lambda kind, *_: up.append(kind)
            a.command(first)
            a.command(then)
            spin(2, lambda want=want: len(up) + len(sent) >= len(want))
            spin(0.25 if want in ([], [1]) else 0.02)    # and no more than that
            assert up + [1] * len(sent) == want, (first, then, settling, up, len(sent))
            sent.clear()
            up.clear()
    # the second one waits for a window to come to rest, and the first is taken meanwhile: the later
    # one
    a, rest = snap.Snap(None), [0, 0.15]
    a.tools, a.settle = {"grim": True}, SimpleNamespace(escaped=0.0, wait=lambda: rest.pop(0))
    a.command(["screen"])
    a.command(["screen"])
    spin(0.5)
    assert len(sent) == 1, f"{len(sent)} pictures of one key pressed again"


def test_a_picture_that_waits_to_be_saved_as_the_screen_locks() -> None:
    """The picture before it still goes to the clipboard.

    The lock is checked again when this one's turn comes.
    """
    snap.hj = frames.hj = lambda _what: {"locked": False}
    save = files.save_shot
    with tempfile.TemporaryDirectory() as t:
        files.SHOTS, files.notify_open = Path(t), lambda *a: None
        for lock, want in ((False, 2), (True, 1)):
            at, go = threading.Event(), threading.Event()
            files.to_clipboard = lambda _png, at=at, go=go: (at.set(), go.wait(3), "")[2]
            snap.save_shot = save
            pic = SimpleNamespace(pix=bytes(48), pix_c=None, pw=4)
            a = app(shown=True, target=lambda pic=pic: (pic, 0, 0, 4, 4), unmap=lambda: None)
            a.capture()
            assert at.wait(3)
            a.capture()
            time.sleep(0.05)
            if lock:
                a.locking()
            go.set()
            end = time.monotonic() + 0.3
            while len(list(Path(t).iterdir())) < 2 and time.monotonic() < end:
                time.sleep(0.01)
            assert len(list(Path(t).iterdir())) == want, (lock, list(Path(t).iterdir()))
            for f in Path(t).iterdir():
                f.unlink()


def test_a_recording_with_no_room_for_a_thread() -> None:
    """A recording is shown in the bar, and its end is noticed, also at the session's process limit.

    One that nothing could watch isn't left running.
    """
    told, thread, pidfd, popen = [], record.threading.Thread, record.os.pidfd_open, record.subprocess.Popen
    ran = []

    def full(*_a, **_k):
        raise RuntimeError("can't start new thread")

    def no_fd(_pid):
        raise OSError(24, "Too many open files")

    def start(cmd, **k):
        ran.append(popen(cmd, **k))
        return ran[-1]
    record.notify = lambda title, *_a, **_k: told.append(title)
    with tempfile.TemporaryDirectory() as t:
        record.CASTS, record.REC_LOG = Path(t), Path(t) / "log"
        record.backends = lambda *_a: [("a", ["sleep", "0.2"])]
        for watched in (True, False):
            marks: list = []
            r = record.Recorder(SimpleNamespace(tools={}, chip_show=lambda *_a, marks=marks: marks.append("rec"),
                                                chip_hide=lambda marks=marks: marks.append(None), refresh_tools=lambda: None))
            r.pending = True
            record.threading.Thread, record.subprocess.Popen = full, start
            record.os.pidfd_open = pidfd if watched else no_fd
            try:
                r.start("A", None, True)
                assert r.active() is watched and marks == (["rec"] if watched else [None]), marks
                spin(2, lambda r=r: not r.active())
            finally:
                record.threading.Thread, record.os.pidfd_open, record.subprocess.Popen = thread, pidfd, popen
            assert not r.active() and marks[-1] is None and told == ["Nothing was recorded"], (marks, told)
            assert all(p.returncode is not None for p in ran if p.args[0] == "sleep"), "still running"
            told.clear()
            ran.clear()


def test_a_recording_whose_screen_goes_ends() -> None:
    """A recording ends when its screen goes, and not when another screen does.

    wf-recorder then waits for a frame that never comes, and ignores SIGINT and SIGTERM. Without
    this, the bar would go on showing a recording, and stopping it would take 12 s.
    """
    told, real = [], (record.notify, snap.gdk_monitor, record.backends)
    record.notify = lambda title, *_a, **_k: told.append(title)
    record.backends = lambda *_a: [("a", ["sh", "-c", "trap '' INT TERM; echo up; while :; do sleep 0.1; done"])]
    plugged = {"A", "B"}
    snap.gdk_monitor = lambda name: name if name in plugged else None
    try:
        with tempfile.TemporaryDirectory() as t:
            record.CASTS, record.REC_LOG = Path(t), Path(t) / "log"
            a, marks = app(), []
            a.rec_mark, a.bar_tell, a.refresh_tools = marks.append, lambda: None, lambda: None
            a.rec.pending = True
            a.rec.start("B", None, True)
            spin(2, lambda: "up" in record.REC_LOG.read_text().split())
            plugged.discard("A")
            a.screens_changed()
            assert marks == ["rec"], marks
            plugged.discard("B")
            t0 = time.monotonic()
            a.screens_changed()
            a.screens_changed()                      # GTK tells of it once for each change
            assert marks == ["rec", "stopping"], marks
            spin(5, lambda: not a.rec.active())
            assert not a.rec.active() and marks[-1] is None and time.monotonic() - t0 < 3.5, marks
    finally:
        record.notify, snap.gdk_monitor, record.backends = real


def test_the_film_of_a_capture_tool_that_died_is_named() -> None:
    """The recorder finishes its file by itself when snap ends. The next snap says where that is, once."""
    told, real = [], (record.notify, record.notify_open, record.first_frame, snap.REC_MARK)
    record.notify = lambda title, *_a, **_k: told.append((title,))
    record.notify_open = lambda title, body, _pic, out, _tag: told.append((title, body, out))
    record.first_frame = lambda _v: "x"
    try:
        with tempfile.TemporaryDirectory() as t:
            film, snap.REC_MARK = Path(t) / "film.mp4", Path(t) / "recording"
            film.write_bytes(bytes(5000))
            snap.REC_MARK.write_text(f'rec {film.stat().st_mtime - 65.5:.3f}\n{{"pid": 1, "start": "gone", "out": "{film}", "label": "x"}}\n')
            a = app(tools={}, tools_t=time.monotonic(), bar_tell=lambda: None)
            assert a.adopt() and not a.rec.active() and not snap.REC_MARK.exists()
            spin(3, lambda: told)
            assert [(x[0], x[2]) for x in told] == [("Recording saved", film)] and told[0][1].startswith("1:05"), told
            assert not a.adopt() and len(told) == 1
    finally:
        record.notify, record.notify_open, record.first_frame, snap.REC_MARK = real


def test_the_hint_says_what_enter_does() -> None:
    t = object()
    for args, want in ((("shot", "area", t, True), ("CAPTURE", True)), (("rec", "screen", t, True), ("RECORD", True)),
                       (("shot", "area", None, True), ("SELECT", True)), (("shot", "window", None, True), ("NO WINDOW HERE", False)),
                       (("rec", "area", t, False), ("NO RECORDER", False)), (("shot", "area", t, False), ("CAPTURE", True))):
        assert snap.go_hint(*args) == want, args


def test_a_program_installed_since_is_found() -> None:
    """The message says what to install; the next capture finds it, with no restart.

    One that is there isn't looked for.
    """
    asked, real = [], record.shutil.which
    record.shutil.which = lambda name: asked.append(name) or "/usr/bin/" + name
    try:
        tools = {"grim": True, "wf-recorder": False}
        record.look_for(tools)
    finally:
        record.shutil.which = real
    assert tools == {"grim": True, "wf-recorder": True} and asked == ["wf-recorder"], (tools, asked)
    assert record.backends(tools, {**snap.options({}), "backend": ""}, "A", None, True, Path("/x.mp4"))


def test_enter_without_a_recorder_keeps_the_overlay() -> None:
    a = app(shown=True, kind="rec", can_record=False)
    a.target, a.unmap = lambda: (None, 0, 0, 10, 10), lambda: a.did.append("unmap")
    a.capture()
    assert not a.did
    a.latin = lambda keyval, _code: keyval       # it asks the display
    # nor does Enter put out a selection, with "NO RECORDER" on the toolbar
    a.target, a.start_sel = lambda: None, lambda: a.did.append("start_sel")
    for can, did in ((False, []), (True, ["start_sel"])):
        a.can_record = can
        for k in (snap.Gdk.KEY_Return, snap.Gdk.KEY_KP_Enter, snap.Gdk.KEY_space):
            a.did.clear()
            assert a.key(None, k, 0, snap.Gdk.ModifierType(0)) is True
            assert a.did == did, (can, a.did)


def test_the_card_of_a_screenshot_has_a_small_picture() -> None:
    """mako keeps the pictures of its last 50 cards as they came, and 50 whole screens are 600 MB."""
    cards, real = [], (files.notify_open, files.SHOTS, files.to_clipboard)
    files.notify_open, files.to_clipboard = lambda *a: cards.append(a), lambda _png: ""
    try:
        with tempfile.TemporaryDirectory() as d:
            files.SHOTS = Path(d)
            for w, h, small in ((2560, 1600, (256, 160)), (2000, 2, (256, 1)), (30, 20, (30, 20))):
                files.save_shot(lambda: True, bytes(w * h * 3), w, 0, 0, w, h)
                spin(2, lambda: cards)
                _title, _body, pic, _out, _tag = cards.pop()
                assert (pic.get_width(), pic.get_height()) == small
    finally:
        files.notify_open, files.SHOTS, files.to_clipboard = real


def test_a_file_has_the_time_of_the_present_zone() -> None:
    """The toolbar's program is as old as the session. (TZ stands in for /etc/localtime: the C library keeps both.)"""
    was = os.environ.get("TZ")
    try:
        with tempfile.TemporaryDirectory() as d:
            for zone, off in (("AAA+3", -3), ("BBB-4", 4)):
                os.environ["TZ"] = zone
                hour = time.strftime("%Y%m%d-%H", time.gmtime(time.time() + off * 3600))
                assert files.stamp(Path(d), "png").name.startswith(f"digitalis-{hour}"), zone
    finally:
        os.environ.pop("TZ") if was is None else os.environ.update(TZ=was)
        time.tzset()


def test_a_failure_says_what_the_error_tells() -> None:
    """The disk is full, there is no right to write, or neither is known.

    Then the message names both, as things to check. The picture is on the clipboard, if that took it.
    """
    said, real = [], (files.stamp, files.notify, files.SHOTS, files.to_clipboard)
    files.SHOTS = Path("/nowhere/Screenshots")
    files.notify = lambda title, body, **_k: said.append((title, body))

    def fails(e):
        def stamp(*_a):
            raise e
        return stamp
    try:
        files.to_clipboard = lambda _png: "no clipboard here"
        for e, word in ((OSError(28, "No space left on device"), "no space left"), (OSError(13, "Permission denied"), "The Screenshots folder can't be written to"),
                        (OSError(5, "Input/output error"), "Check the disk's free space and that the Screenshots folder")):
            files.stamp = fails(e)
            files.save_shot(lambda: True, bytes(48), 4, 0, 0, 4, 4)
            title, body = said.pop()
            assert title == "The screenshot wasn't saved" and word in body, body
        files.to_clipboard = lambda _png: ""
        files.save_shot(lambda: True, bytes(48), 4, 0, 0, 4, 4)
        assert said.pop()[0] == "Screenshot copied, not saved"
    finally:
        files.stamp, files.notify, files.SHOTS, files.to_clipboard = real


def test_a_film_without_sound_is_better_than_none() -> None:
    """The recorders are tried with the sound asked for, and then again without."""
    assert [snap.options({"audio": v})["audio"] for v in (None, False, True, "yes", "microphone", ["x"])] == [
        "off", "off", "computer", "computer", "microphone", "off"]
    real, tried = (record.settings, record.stamp, record.CASTS, record.REC_LOG), []
    with tempfile.TemporaryDirectory() as t:
        record.settings, record.backends = lambda: {"audio": "microphone"}, BACKENDS
        record.CASTS, record.REC_LOG = Path(t), Path(t) / "log"
        try:
            a = app(tools={"wf-recorder": True})
            a.rec.next = lambda: tried.extend(cmd for _label, cmd in a.rec.chain)
            a.rec.pending = True
            a.rec.start("A", None, True)
        finally:
            record.settings, record.stamp, record.CASTS, record.REC_LOG = real
    assert [[w for w in cmd if "audio" in w] for cmd in tried] == [["--audio=@DEFAULT_SOURCE@"], []], tried


def test_a_recording_ends_while_its_file_can_still_be_finished() -> None:
    """A full disk leaves an MP4 without its index, which nothing plays."""
    real, r = record.os.statvfs, app().rec
    stopped = []
    r.out, r.stop = Path("/x.mp4"), lambda why: stopped.append(why)
    try:
        for free in (1 << 40, 100 << 20):
            record.os.statvfs = lambda _p, free=free: SimpleNamespace(f_bavail=free >> 12, f_frsize=4096)
            r.watch_disk()
            assert bool(stopped) == (free < record.SPARE), (free, stopped)
    finally:
        record.os.statvfs = real


def test_a_black_bar_leaves_nothing_of_what_it_covers() -> None:
    import marks
    pic = bytes(range(1, 241)) * 5               # 20 x 20 px, none of them black
    bar = marks.Mark("A", "hide", 104.6, 53.2, 108.3, 56.9, 1.25)
    got = marks.paint(pic, 20, 20, 100, 50, [bar], (1, 0, 0), "Sans")
    for i in range(400):
        x, y, was, now = i % 20, i // 20, pic[i * 3:i * 3 + 3], got[i * 3:i * 3 + 3]
        assert now == (bytes(3) if 4 <= x < 9 and 3 <= y < 7 else was), (x, y, was, now)


def test_a_large_box_is_drawn_whole_in_its_parts() -> None:
    import cairo
    import marks
    box = marks.Mark("A", "box", 50.4, 60.2, 420.7, 330.9, 1.25)
    drawn = []
    for parts in ([(0, 0, 500, 400)], box.parts("Sans")):
        s = cairo.ImageSurface(cairo.FORMAT_ARGB32, 500, 400)
        for part in parts:
            cr = cairo.Context(s)
            cr.rectangle(*part)
            cr.clip()
            box.draw(cr, (1, 0, 0), "Sans")
        drawn.append(bytes(s.get_data()))
    assert len(box.parts("Sans")) == 4 and drawn[0] == drawn[1]


def test_a_slip_of_the_pointer_selects_nothing() -> None:
    """A press that moves a few px is a click. The drag after it, from the same place, selects."""
    a, f = app(shown=True, area="area"), SimpleNamespace(name="A", k=1.0, pw=1000, ph=800)
    v = SimpleNamespace(frame=f, canvas=SimpleNamespace(get_native=lambda: SimpleNamespace(get_surface=lambda: None)))
    a.redraw, a.place_bar, a.bar = lambda light=False: None, lambda: None, SimpleNamespace(remove_css_class=lambda _c: None)

    def drag(x, y, dx, dy):
        a.drag_begin(v, x, y)
        a.drag_update(v, dx, dy)
        a.drag_end(v)
        return a.sel
    for slip in ((3, 1), (3, 0), (0, 3), (90, 2)):
        assert drag(100, 100, *slip) is None, (slip, a.sel)
    big = ["A", 100, 100, 100, 80]
    assert drag(100, 100, 100, 80) == big
    assert drag(500, 500, 3, 2) == big, "a slip took the selection that was there"
    assert drag(200, 140, -99, 0) is None, "an edge drawn onto the other one"


def test_a_long_name_keeps_both_its_ends() -> None:
    assert files.short("digitalis-20261222-044359.mp4") == "digitalis-20261222-044359.mp4"
    cut = files.short("digitalis-" + "x" * 40 + "-044359-12.mp4")
    assert len(cut) == 34 and cut.startswith("digitalis-") and cut.endswith("-044359-12.mp4") and "…" in cut, cut


def test_a_card_whose_words_look_like_an_option() -> None:
    """A recorder's last words can. notify-send then prints its usage, and no card comes."""
    said, real = [], files.launch
    files.launch = lambda *cmd: said.append(subprocess.run(cmd, env={"PATH": "/usr/bin", "DBUS_SESSION_BUS_ADDRESS": "unix:path=/nonexistent"},
                                                           capture_output=True, text=True, check=False).stdout)
    try:
        files.notify("Nothing was recorded", "--help")
    finally:
        files.launch = real
    assert said == [""], said


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
