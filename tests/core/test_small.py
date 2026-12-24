"""Single faults, a test for each: odd output of helpers, a hue that can't be drawn, the login."""
from __future__ import annotations

import contextlib
import io
import json
import os
import signal
import subprocess
import sys
import threading
import time

from _sandbox import digitalis, run, sandbox, unreadable

root = sandbox()
dg = digitalis()
dg.RUN.mkdir(parents=True, exist_ok=True)


@contextlib.contextmanager
def patched(**names):
    real = {k: getattr(dg, k) for k in names}
    for k, v in names.items():
        setattr(dg, k, v)
    out = io.StringIO()
    try:
        with contextlib.redirect_stderr(out), contextlib.redirect_stdout(out):
            yield out
    finally:
        for k, v in real.items():
            setattr(dg, k, v)


def program(name: str, body: str) -> None:
    f = root / "bin" / name
    f.write_text("#!/bin/sh\n" + body)
    f.chmod(0o755)


def test_one_window_per_tool() -> None:
    """If Hyprland is too busy to list its windows, no second btop starts. One can be open."""
    btop = {"class": "digitalis.btop", "address": "0x1", "workspace": {"id": 1}}
    opened, told = [], []
    for clients, inside, want in ((None, True, (0, 0)), (None, False, (1, 0)), ([], True, (1, 0)), ([btop], True, (0, 1))):
        opened.clear()
        told.clear()
        with patched(hypr_json=lambda what, c=clients: c if what == "clients" else {"id": 1}, in_hyprland=lambda i=inside: i,
                     hyprctl=lambda *a: told.append(a), terminal=lambda *a, **k: opened.append(a), quick_close=lambda: None):
            dg.cmd_btop([])
        assert (len(opened), len(told)) == want, (clients, inside, opened, told)


def test_output_that_is_not_utf8() -> None:
    """A clipboard entry copied from an old Latin-1 file, a title cut in the middle of a letter."""
    program("odd", "printf 'caf\\351\\n'\n")
    assert dg.sh("odd", capture=True).stdout == "caf\ufffd\n"
    program("cliphist", "printf '12\\tcaf\\351\\n11\\tplain\\n'\n")
    rows = dg.menu_clip()["rows"]
    assert [r["label"] for r in rows] == ["caf\ufffd", "plain"] and rows[0]["do"][0][-1].startswith("12\t")


def test_an_entry_picked_from_the_clipboard_history() -> None:
    """Text goes back as text, whatever it looks like; a picture as wl-copy knows it.

    One deleted since the menu came up leaves the clipboard alone. (cliphist finds an entry by its
    number, and says nothing of one it hasn't.)
    """
    rows = "7\t#!/usr/bin/perl\n8\tone\x1ctwo\n9\t[[ binary data 1 KiB png 3x2 ]]\n"
    entries = {"7": b"#!/usr/bin/perl\nprint 1;\n", "8": b"one\x1ctwo", "9": b"\x89PNG\r\n\x00\xff"}
    (root / "entries").mkdir()
    (root / "entries/list").write_text(rows)
    for n, data in entries.items():
        (root / "entries" / n).write_bytes(data)
    program("cliphist", f'cd {root}/entries\n[ "$1" = list ] && exec cat list\ncat "$(cut -f 1)" 2>/dev/null || :\n')
    program("wl-copy", f'echo "$*" > {root}/how\ncat > {root}/copied\n')
    program("notify-send", f'echo "$*" >> {root}/told\n')
    path, os.environ["PATH"] = os.environ["PATH"], f"{root}/bin:/usr/bin:/bin"        # cut, cat, head, iconv
    try:
        pick_each(entries)
    finally:
        os.environ["PATH"] = path


def pick_each(entries: dict[str, bytes]) -> None:
    menu = dg.menu_clip()["rows"]
    assert [r["label"] for r in menu] == ["#!/usr/bin/perl", "one two", "Image"], menu
    for n, row, how in zip(entries, menu, ("--type text/plain", "--type text/plain", ""), strict=True):
        subprocess.run(row["do"][0][1:], check=True)
        assert ((root / "how").read_text().strip(), (root / "copied").read_bytes()) == (how, entries[n]), n
    (root / "entries/8").unlink()
    (root / "how").unlink()
    subprocess.run(menu[1]["do"][0][1:], check=True)
    assert not (root / "how").exists() and "That entry is gone" in (root / "told").read_text()
    program("cliphist", "exit 1\n")
    subprocess.run(menu[1]["do"][0][1:], check=True)                  # one that couldn't be asked isn't one deleted
    assert not (root / "how").exists() and "couldn't be read" in (root / "told").read_text().splitlines()[-1]


def test_a_clipboard_history_that_fails_is_not_empty() -> None:
    for script, want in (("exit 127\n", "couldn't be read"), ("echo 'opening db: please store something first' >&2\nexit 1\n", "Nothing copied"),
                         ("exit 0\n", "Nothing copied")):
        said = []
        program("cliphist", script)
        with patched(notify=lambda title, *a, said=said, **k: said.append(title)):
            assert dg.menu_clip() is None
        assert len(said) == 1 and want in said[0], (script, said)


def test_a_hue_that_fails_is_let_go() -> None:
    """A hue that fails is dropped.

    `theme live` meets a template that doesn't render, such as one being edited. It says so and
    waits for the next hue, and doesn't try the same one for ever.
    """
    tries = []

    class Live(dg.LiveHue):
        def fast(self, hue):
            tries.append(hue)
            raise dg.Fail("waybar.css: unknown token 'x'")
    r, w = os.pipe()
    old = os.dup(0)
    os.dup2(r, 0)
    done = threading.Event()

    def body() -> None:
        with patched(LiveHue=Live) as out:
            dg.theme_live()
            assert "unknown token" in out.getvalue()
        done.set()
    try:
        t = threading.Thread(target=body, daemon=True)
        t.start()
        os.write(w, b"10\n")
        time.sleep(0.5)
        os.write(w, b"settle 20\n")
        os.close(w)
        assert done.wait(3), f"still at it after its input ended: {tries}"
        assert tries == [10, 20], tries
    finally:
        os.dup2(old, 0)


def test_iridium_ends_with_its_hyprland() -> None:
    """IRIDIUM's glide ends with its Hyprland.

    After a crash, an old glide on a dead socket would keep the next login from starting one, and
    IRIDIUM would stand still.
    """
    with dg.state_change() as st:
        st["mode"] = "rainbow"
    old = signal.getsignal(signal.SIGTERM)
    try:
        for sig, alive in (("gone", False), (None, True)):       # its Hyprland is gone; or there never was one
            os.environ.pop("HYPRLAND_INSTANCE_SIGNATURE", None)
            if sig:
                os.environ["HYPRLAND_INSTANCE_SIGNATURE"] = sig
            naps = []

            def nap(s, naps=naps) -> None:
                naps.append(s)
                assert len(naps) < 5, "it goes on with no Hyprland"
            clock = type("t", (), {"sleep": staticmethod(nap), "monotonic": staticmethod(time.monotonic), "strftime": staticmethod(time.strftime)})
            with patched(time=clock, hypr_alive=lambda alive=alive: alive, single_instance=lambda *a: True):
                dg.drift_glide()
    finally:
        os.environ.pop("HYPRLAND_INSTANCE_SIGNATURE", None)
        signal.signal(signal.SIGTERM, old)
        dg.STATE_FILE.unlink()


def test_login_goes_on() -> None:
    """A part that can't start costs only itself, not the menus and panels after it.

    The cause can be a full disk or a broken library.
    """
    began = []

    def begin(name, err=None):
        def fn(*_a, **_k):
            began.append(name)
            if err:
                raise err
        return fn
    names = {f"cmd_{n}": begin(n) for n in ("thaw", "modal", "quick", "hud", "shot", "overview", "menus", "zones")}
    with patched(**names, cmd_wall=begin("wall", KeyError("clips")), render_all=begin("render", OSError(28, "No space left on device")),
                 terminal=begin("bootseq"), apply_font_rendering=begin("fonts"), check_hyprland=lambda: None) as out:
        dg.cmd_session([])
    assert began == ["render", "thaw", "modal", "wall", "fonts", "quick", "hud", "shot", "overview", "menus", "zones", "bootseq"], began
    assert "KeyError" in out.getvalue() and "No space left" in out.getvalue(), out.getvalue()


def test_login_goes_on_with_a_full_disk() -> None:
    """Not even the state can be written: everything still starts."""
    began = []

    def full(*_a) -> None:
        raise OSError(28, "No space left on device")
    names = {f"cmd_{n}": (lambda *_a, n=n: began.append(n)) for n in ("thaw", "modal", "quick", "hud", "shot", "overview", "menus", "zones", "wall")}
    with patched(**names, save_state=full, render_all=lambda *a, **k: None, terminal=lambda *a, **k: None,
                 apply_font_rendering=lambda: None, check_hyprland=lambda: None):
        dg.cmd_session([])
    assert len(began) == len(names), began


def during_a_switch(command, *args) -> None:
    """Run a command while a switch to purple holds the lock and hasn't written its mode yet.

    The mode changes once the command asks for the lock.
    """
    asks, real = threading.Event(), dg.theme_lock

    def lock(*a, **k):
        if threading.current_thread() is t:
            asks.set()
        return real(*a, **k)
    t = threading.Thread(target=command, args=args)
    with patched(theme_lock=lock):
        with real():
            t.start()
            assert asks.wait(5)
            with dg.state_change() as st:
                st["mode"] = "purple"
        t.join(5)
    dg.STATE_FILE.unlink()


def test_a_render_takes_the_mode_a_switch_has_just_set() -> None:
    """`digitalis render` wrote the old mode's files over the new one's."""
    drawn = []
    with patched(render_all=lambda mode, **k: drawn.append(mode), gtk_tool=lambda: None):
        during_a_switch(dg.cmd_render, [])
    assert drawn == ["purple"], drawn


def test_login_takes_the_mode_a_switch_has_just_set() -> None:
    """A mode switch runs as the session starts. The login waits for it and renders its mode."""
    drawn = []
    names = {f"cmd_{n}": lambda *_a: None for n in ("thaw", "modal", "quick", "hud", "shot", "overview", "menus", "zones", "wall")}
    with patched(**names, render_all=lambda mode, **k: drawn.append(mode), terminal=lambda *a, **k: None,
                 apply_font_rendering=lambda: None, check_hyprland=lambda: None):
        during_a_switch(dg.cmd_session, [])
    assert drawn == ["purple"], drawn


def test_login_with_the_state_unread() -> None:
    """The state can't be read, but the last session's files have the right mode.

    They aren't drawn again in the default one.
    """
    drawn, began = [], []
    names = {f"cmd_{n}": (lambda *_a, n=n: began.append(n)) for n in ("thaw", "modal", "quick", "hud", "shot", "overview", "menus", "zones", "wall")}
    dg.STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    dg.STATE_FILE.write_text('{"mode": "purple"}')
    with patched(**names, READ_AGAIN_S=0.1, render_all=lambda mode, **k: drawn.append(mode), terminal=lambda *a, **k: None,
                 apply_font_rendering=lambda: None, check_hyprland=lambda: None), unreadable(dg.STATE_FILE):
        dg.cmd_session([])
    dg.STATE_FILE.unlink()
    assert not drawn and len(began) == len(names), (drawn, began)


def test_the_interface_of_the_default_route() -> None:
    """IPv4's, or IPv6's where that is all there is; never the line the kernel keeps for lo."""
    from common import hw
    v4, v6, real, to = root / "route", root / "ipv6_route", hw.ROUTES, "0" * 32
    head = "Iface\tDestination\tGateway \tFlags\tRefCnt\tUse\tMetric\tMask\n"
    lan, way = "eth0\t0001A8C0\t00000000\t0001\t0\t0\t100\t00FFFFFF\n", "wlan0\t00000000\t0101A8C0\t0003\t0\t0\t600\t00000000\n"

    def six(dest: str, size: str, metric: str, dev: str) -> str:
        return f"{dest} {size} {to} 00 {'fe80'.ljust(32, '1')} {metric} 00000001 00000000 00000003 {dev:>8}\n"
    lo, net = six(to, "00", "ffffffff", "lo"), six("2001".ljust(32, "0"), "40", "00000001", "eth0")
    hw.ROUTES = v4, v6
    try:
        for four, sixes, want in ((head + lan + way, six(to, "00", "00000001", "eth0"), "wlan0"), (head + lan, lo + net, None),
                                  (head, net + six(to, "00", "00000400", "eth0") + six(to, "00", "00000258", "wlan1") + lo, "wlan1"), ("", "", None)):
            v4.write_text(four)
            v6.write_text(sixes)
            assert hw.default_iface() == want, (want, hw.default_iface())
        v4.unlink()
        v6.unlink()
        assert hw.default_iface() is None
    finally:
        hw.ROUTES = real


def waits(step):
    """A FileWatch whose wait() is step()."""
    return lambda *_paths: type("w", (), {"wait": staticmethod(step)})


def test_net_rates_come_from_good_readings_only() -> None:
    """The first reading fails, because 50 GB since the start is no rate.

    Later one between two good ones does.
    """
    dev = root / "eth1"
    (dev / "statistics").mkdir(parents=True)
    now, count = [100.0], [0]
    MB = 1 << 20
    plan = [None, 50 << 30, (50 << 30) + 2 * MB, None, (50 << 30) + 6 * MB]     # 1 MB/s from the second on

    def put(v) -> None:
        for f in ("rx_bytes", "tx_bytes"):
            p = dev / "statistics" / f
            p.unlink(missing_ok=True)
            if v is not None:
                p.write_text(str(v))

    def step(_s) -> None:
        now[0] += 2
        count[0] += 1
        if count[0] == len(plan):
            raise KeyboardInterrupt
        put(plan[count[0]])
    put(plan[0])
    clock = type("t", (), {"monotonic": staticmethod(lambda: now[0])})
    with patched(time=clock, default_iface=lambda: str(dev), wb_label=str,
                 FileWatch=waits(step)) as out, contextlib.suppress(KeyboardInterrupt):
        dg.wb_net()
    text = [json.loads(x)["text"] for x in out.getvalue().splitlines()]
    want = [dg.rate_short(r * MB) for r in (0, 0.6, 0.84)]               # smoothed: 0.6 of the way each time
    assert len(text) == 3 and all(f">{w}" in t.replace("</span>", ">") for w, t in zip(want, text)), (want, text)


def test_another_interface_starts_from_nothing() -> None:
    """Unplugged in the middle of a download: the Wi-Fi is not shown with the cable's rate."""
    now, on, lines = [100.0], [], []
    for name in ("cable", "wifi"):
        d = root / name / "statistics"
        d.mkdir(parents=True)
        on.append(d.parent)
        for f in ("rx_bytes", "tx_bytes"):
            (d / f).write_text("0")

    def step(_s) -> None:
        now[0] += 2
        lines.append(1)
        for f in ("rx_bytes", "tx_bytes"):
            (on[0] / "statistics" / f).write_text(str(len(lines) * (20 << 20)))
        if len(lines) == 4:
            raise KeyboardInterrupt
    clock = type("t", (), {"monotonic": staticmethod(lambda: now[0])})
    with patched(time=clock, default_iface=lambda: str(on[len(lines) > 2]), wb_label=str,
                 FileWatch=waits(step)) as out, contextlib.suppress(KeyboardInterrupt):
        dg.wb_net()
    text = [json.loads(x)["text"] for x in out.getvalue().splitlines()]
    assert "M" in text[-2] and "M" not in text[-1], text


def test_net_rate_after_a_missed_reading() -> None:
    """The counters can't be read once, as the interface goes down.

    That isn't a burst of all bytes ever sent.
    """
    dev = root / "eth0"
    (dev / "statistics").mkdir(parents=True)
    now, said = [100.0], []

    def step(_s) -> None:
        now[0] += 2
        said.append(1)
        for f in ("rx_bytes", "tx_bytes"):
            p = dev / "statistics" / f
            if len(said) == 1:
                p.unlink()
            else:
                p.write_text(str(50 << 30))
        if len(said) == 4:
            raise KeyboardInterrupt
    for f in ("rx_bytes", "tx_bytes"):
        (dev / "statistics" / f).write_text(str(50 << 30))
    clock = type("t", (), {"monotonic": staticmethod(lambda: now[0])})
    with patched(time=clock, default_iface=lambda: str(dev), wb_label=str,
                 FileWatch=waits(step)) as out, contextlib.suppress(KeyboardInterrupt):
        dg.wb_net()
    lines = [json.loads(x)["text"] for x in out.getvalue().splitlines()]
    assert lines and all("G" not in x and "M" not in x for x in lines), lines


def test_a_second_peek_press_is_heard_at_once() -> None:
    """The PID file says "press me again".

    The signal must not meet its default action, which ends the process.
    """
    handler = []

    def single(name) -> bool:
        handler.append(signal.getsignal(signal.SIGUSR1))
        return False
    olds = [(s, signal.getsignal(s)) for s in (signal.SIGUSR1, signal.SIGTERM, signal.SIGHUP)]
    try:
        with patched(bar_surface=lambda: (4242, 1, "0x1"), covered=lambda: "eDP-1", single_instance=single):
            dg.cmd_peek([])
    finally:
        signal.set_wakeup_fd(-1)
        for s, h in olds:
            signal.signal(s, h)
    assert callable(handler[0]), handler


def test_both_peek_presses_at_once() -> None:
    """The second press loses the race for the lock before the first has written its PID.

    It says so then.
    """
    tries = []

    def tell(name, sig) -> bool:
        tries.append((name, sig))
        return len(tries) == 3
    olds = [(s, signal.getsignal(s)) for s in (signal.SIGUSR1, signal.SIGTERM, signal.SIGHUP)]
    try:
        with patched(bar_surface=lambda: (4242, 1, "0x1"), covered=lambda: "eDP-1", single_instance=lambda _n: False, tell=tell):
            dg.cmd_peek([])
    finally:
        signal.set_wakeup_fd(-1)
        for s, h in olds:
            signal.signal(s, h)
    assert tries == [("peek", signal.SIGUSR1)] * 3, tries


def test_a_title_with_a_tab_or_a_newline() -> None:
    """What playerctl prints, in pieces as a pipe gives them, whatever is in a title."""
    whole = "Playing\x1fa\ttab\nand a line\x1f\x1f\x1ffirefox\x1e\n\nPaused\x1fb\x1fc\x1fd\x1fe\x1e\n".encode()
    want = [["Playing", "a\ttab\nand a line", "", "", "firefox"], [""], ["Paused", "b", "c", "d", "e"]]
    for cut in range(len(whole)):
        first, rest = dg.player_records(whole[:cut])
        second, rest = dg.player_records(rest + whole[cut:])
        assert first + second == want and rest == b"", (cut, first, second, rest)
    assert dg.player_format("status", "title") == "{{status}}\x1f{{title}}\x1e"
    assert dg.bar_safe("a\ttab\nline \U0001f600 é") == "a tab line  é"
    program("playerctl", "printf 'vlc.instance7\\037a\\ttab\\037\\036\\n'\n")
    seen = []
    from common import mediawin
    real, mediawin.pick = mediawin.pick, lambda *a: seen.append(a[1:]) or a[0][0]
    try:
        with patched(hypr_ipc=lambda c: json.dumps([{"address": "0x1", "pid": 1, "class": "vlc", "title": "a\ttab"}])):
            assert dg.media_window()["address"] == "0x1" and seen == [("a\ttab", "", "vlc.instance7")], seen
    finally:
        mediawin.pick = real


def test_there_is_always_a_password_prompt() -> None:
    """The agent hands over to hyprpolkitagent, which isn't there.

    Digitalis's own is tried again and not given up.
    """
    program("agent", f"echo x >> {root}/agent.ran\nread rc < {root}/agent.rc\nexit $rc\n")
    naps = []

    def nap(s) -> None:
        naps.append(s)
        if len([n for n in naps if n >= 30]) == 2:
            (root / "agent.rc").write_text("0")           # and at last it runs, until it is stopped
    clock = type("t", (), {"sleep": staticmethod(nap), "monotonic": staticmethod(time.monotonic)})
    none, crashed = ["Apps can't ask for your password right now"], ["The standard password prompt has taken over"]
    # What the agent ends with, what systemd says of hyprpolkitagent at each look, how often
    # Digitalis's own ran, what was said, and the waits.
    for rc, stock, runs, notes, waits in (
            ("3", ["failed 0 a"], 3, none, [30, 60]), ("3", ["active 0 a"], 1, [], [2]), ("1", ["active 0 a"], 3, crashed, [0.5, 0.5, 2]),
            ("1", ["inactive 0"], 7, none, [0.5, 0.5, 30, 0.5, 0.5, 60]),
            # it crashed once, an hour ago, and has worked since
            ("3", ["active 1 b"], 1, [], [2]),
            # it starts and ends again: "active" is not enough
            ("1", ["active 0 a", "active 1 b", "active 2 c", "active 3 d"], 7, none, [0.5, 0.5, 2, 30, 0.5, 0.5, 2, 60]),
            ("3", ["active 0 a", "failed 5 a"], 3, none, [2, 30, 60])):
        (root / "agent.ran").write_text("")
        (root / "agent.rc").write_text(rc)
        (root / "looks").write_text("")
        program("systemctl", f"[ $2 = show ] || exit 0\nask=$*\nset -- {' '.join(repr(x) for x in stock)}\n"
                             f"while read -r _; do [ $# -gt 1 ] && shift; done < {root}/looks\necho x >> {root}/looks\nasked=$ask\nset -- $1\n"
                             'case "$asked" in *InvocationID*) echo "$1 $3" ;; *) echo "$1 $2" ;; esac\n')
        naps.clear()
        dg.notes.clear()
        with patched(AUTH_AGENT=["agent"], time=clock, single_instance=lambda *a, **k: True):
            dg.auth_watch()
        assert ((root / "agent.ran").read_text().count("x"), dg.notes, naps) == (runs, notes, waits), (rc, stock, dg.notes, naps)


def test_a_restarted_password_prompt_doesn_t_wait_for_the_old_watch() -> None:
    """Neither agent could start, and the watch sleeps before it tries again.

    `auth restart` and `auth stock` end that watch, and the agent that it has just started.
    """
    agent = subprocess.Popen([sys.executable, "-c", "import subprocess; subprocess.run(['/usr/bin/sleep', '60'])"])
    end = time.monotonic() + 5
    while not dg.children(agent.pid) and time.monotonic() < end:
        time.sleep(0.01)
    kid, = dg.children(agent.pid)
    for want in ("restart", "stock"):
        watch, asked, spawned = agent if want == "restart" else subprocess.Popen(["/usr/bin/sleep", "60"]), [], []
        with patched(running_pid=lambda n, w=watch: w.pid if n == "auth-watch" and w.poll() is None else None,
                     sh=lambda *a, to=asked, **k: to.append(a[2]),
                     spawn=lambda *a, w=watch, to=spawned, **k: to.append(w.poll() is not None)):
            dg.cmd_auth([want])
        assert watch.poll() is not None and (asked, spawned) == ((["stop"], [True]) if want == "restart" else (["start"], [])), (want, asked, spawned)
    assert dg.gone(kid)


run(dict(globals()))
