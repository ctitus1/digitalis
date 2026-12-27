"""The files under current/ that hyprland.conf sources follow state.json.

Also when two commands write them at the same moment.
"""
from __future__ import annotations

import contextlib
import io
import json
import threading

from _sandbox import digitalis, patched, run, sandbox, unreadable

root = sandbox()
dg = digitalis()
dg.wait_for = lambda done, seconds: dg.hypr_outputs()      # no Hyprland is here to settle, and each wait took 3 s


def quiet(fn, *a):
    with contextlib.redirect_stdout(io.StringIO()):
        return fn(*a)


def during(name: str, act, then) -> None:
    """Run `then` while another thread runs `act` from the moment dg.<name> is called."""
    real, seen = getattr(dg, name), []

    def hook(*a, **k):
        if not seen:
            seen.append(threading.Thread(target=act))
            seen[0].start()
            seen[0].join(0.3)             # its whole turn, unless it has to wait for this one
        return real(*a, **k)
    setattr(dg, name, hook)
    try:
        then()
        assert seen, f"{name} was not called"
        seen[0].join(5)
        assert not seen[0].is_alive()
    finally:
        setattr(dg, name, real)


def agree() -> None:
    st = dg.load_state()
    gaps, perf, fx, disp = ((dg.CURRENT / f).read_text() for f in ("gaps.conf", "perf.conf", "fx.conf", "display.conf"))
    assert ("gaps_in = 0" in gaps) == (not st["gaps"]) and "gaps_in = 4" not in gaps, (st["gaps"], gaps)     # on is what the user's files say
    assert ("animations:enabled = false" in perf) == st["perf"], (st["perf"], perf)
    assert ("crt.frag" in fx) == (st["fx"] == "crt"), (st["fx"], fx)
    assert f"mode {dg.display_settings(st)['mode']}," in disp, disp


def test_a_render_does_not_undo_a_key() -> None:
    """A key's change stays while a mode switch writes the same files from an older state.

    The key is Super+Alt+G, performance mode or an effect, and IRIDIUM's steps count as switches.
    """
    quiet(dg.render_all, "orange")
    agree()

    def keys() -> None:
        dg.cmd_gaps(["off"])
        dg.cmd_perf(["on"])
        dg.cmd_fx(["crt"])
    with contextlib.redirect_stdout(io.StringIO()):
        during("write_gpu_conf", keys, lambda: dg.render_all("orange", quiet=True))
    st = dg.load_state()
    assert (st["gaps"], st["perf"], st["fx"]) == (False, True, "crt")
    agree()


def test_two_keys_at_once() -> None:
    with contextlib.redirect_stdout(io.StringIO()):
        during("write_gaps", lambda: dg.cmd_gaps(["toggle"]), lambda: dg.cmd_gaps(["toggle"]))
        during("write_perf", lambda: dg.cmd_perf(["toggle"]), lambda: dg.cmd_perf(["toggle"]))
        during("write_fx", lambda: dg.cmd_fx(["off"]), lambda: dg.cmd_fx(["crt"]))
        during("display_rules", lambda: dg.cmd_display(["mirror"]), lambda: dg.cmd_display(["external"]))
    agree()


def test_a_choice_of_screens_is_applied_whoever_writes_it() -> None:
    """IRIDIUM writes display.conf between Super+P's choice and its own write.

    The file is right, and Hyprland must still read it.
    """
    sent = []
    quiet(dg.cmd_display, ["panel"])
    real = dg.display_sync

    def sync(*a, **k):
        with patched(display_sync=real):
            dg.render_all("orange", quiet=True)
        return real(*a, **k)
    with patched(display_sync=sync, in_hyprland=lambda: True, hypr_outputs=lambda **_k: [], hyprctl=lambda *a: sent.append(a)):
        quiet(dg.cmd_display, ["mirror"])
        assert sent == [("reload",)], sent
        quiet(dg.cmd_display, ["mirror"])                    # what is on already: nothing to read again
        assert len(sent) == 1, sent


def test_a_screen_that_comes_while_everything_is_rendered() -> None:
    """A screen is plugged in while only the other screen is chosen.

    IRIDIUM writes its rules before the session's watch does. Hyprland reads them all the same,
    once.
    """
    sent, outs = [], [{"name": "eDP-1"}]
    with patched(in_hyprland=lambda: True, hyprctl=lambda *a: sent.append(a), hypr_outputs=lambda *_a, **_k: outs, kernel_ports=lambda: {"eDP-1": True, "DP-1": True},
                 wait_for=lambda *_a: outs):
        quiet(dg.cmd_display, ["external"])
        for change in (lambda: outs.append({"name": "DP-1"}), lambda: outs.pop()):       # plugged in, and out again
            sent.clear()
            change()
            quiet(dg.render_all, "orange")
            dg.display_sync()
            assert sent == [("reload",)], sent
            assert ("eDP-1, disable" in (dg.CURRENT / "display.conf").read_text()) == (len(outs) == 2)
        quiet(dg.cmd_display, ["extend"])


def test_a_render_of_the_files_only_reloads_nothing() -> None:
    """`digitalis render` writes display.conf only if there is none.

    hyprland.conf sources it. With a choice of screens that Hyprland has yet to read, it leaves the
    reload to the program that made the choice.
    """
    sent, conf = [], dg.CURRENT / "display.conf"
    with patched(in_hyprland=lambda: True, hypr_outputs=lambda **_k: [], hyprctl=lambda *a: sent.append(a)):
        with dg.state_change() as st:
            st["display"] = {"mode": "mirror"}
        quiet(dg.cmd_render, [])
        assert not sent and dg.display_sync() and sent == [("reload",)], sent
        conf.unlink()
        sent.clear()
        quiet(dg.cmd_render, [])
        assert not sent and "mode mirror" in conf.read_text()
        quiet(dg.cmd_display, ["extend"])


def test_the_screens_are_looked_at_again_after_a_failed_try() -> None:
    tries = []

    def sync(_before: list) -> None:
        tries.append(1)
        if len(tries) == 1:
            raise dg.Unread("state.json")
    with patched(display_sync=sync):
        w = dg.DisplayWatch()                                # no Hyprland: it looks once, as at login
        w.AGAIN = 0
        with contextlib.suppress(dg.Unread):
            w.fire()
        w.fire()
        w.fire()
    assert len(tries) == 2, tries


def test_performance_modes_border_stays() -> None:
    """Performance mode starts after a switch has read the state and before it sends its colours.

    A step of the hue is the same. The border that they send is the flat one.
    """
    def sends(name: str, change) -> list[str]:
        """The borders sent by change(), with performance mode switched on as it calls dg.<name>."""
        with dg.state_change() as st:
            st["perf"] = False
        sent, real, on = [], getattr(dg, name), []

        def hook(*a, **k):
            if not on:
                on.append(quiet(dg.cmd_perf, ["on"]))
            return real(*a, **k)
        with patched(in_hyprland=lambda: True, hypr_ipc=lambda c: sent.append(c) or "", hyprctl=lambda *a: None, **{name: hook}):
            change()
        assert on, f"{name} was not called"
        return [k for c in sent for k in c.removeprefix("[[BATCH]]").split(" ; ") if k.startswith("keyword general:col.active_border ")]

    def step() -> None:
        assert dg.LiveHue("custom").fast(120)

    def switch() -> None:
        with dg.theme_lock():
            dg.apply_mode("green", hypr=False)
    try:
        for name, change in (("render_all", step), ("apply_btop", switch)):
            got = sends(name, change)
            assert len(got) == 1 and "gradient" not in got[0] and got[0].count("rgb") == 1, (name, got)
    finally:
        with dg.state_change() as st:
            st["perf"] = False


def test_the_border_with_the_state_unread() -> None:
    """If performance mode can't be read, the border isn't sent. The next hue sends it."""
    kws = ["keyword a 1", "keyword general:col.active_border gradient"]
    dg.STATE_FILE.write_text('{"perf": true}')
    with patched(READ_AGAIN_S=0.1):
        with unreadable(dg.STATE_FILE):
            assert dg.perf_keywords(kws, {"primary": "#112233"}) == kws[:1]
        with unreadable(dg.STATE_FILE, 1):
            assert dg.perf_keywords(kws, {"primary": "#112233"}) == [kws[0], "keyword general:col.active_border rgb(112233)"]
    dg.STATE_FILE.unlink()


def test_what_cannot_be_read_is_not_written() -> None:
    """A state that can't be read never writes the defaults.

    Every setting differs from its default, and the state or the hues can't be read once, at any
    point, and then for good. The files that Hyprland and the bar follow never have the defaults.
    """
    dg.STATE_FILE.write_text(json.dumps({"mode": "custom", "gaps": False, "fx": "crt", "perf": True, "gpus": "igpu",
                                         "display": {"mode": "mirror"}}))
    dg.THEMES_FILE.write_text('{"hue": 90}')
    names = ("gaps.conf", "fx.conf", "perf.conf", "gpu.conf", "display.conf", "bar-mode.json", "palette.json")

    def files() -> dict:
        return {f: (dg.CURRENT / f).read_text() for f in names}

    def reload_() -> None:
        with contextlib.redirect_stdout(io.StringIO()):
            dg.cmd_theme(["reload"])
    with patched(READ_AGAIN_S=0.1, BAR_STEADY_S=0, BORDERS_AFTER_S=0, in_hyprland=lambda: True, hypr_outputs=lambda **_k: [],
                 hyprctl=lambda *a: None, hypr_ipc=lambda _c: ""):
        reload_()
        right, state = files(), dg.STATE_FILE.read_text()
        assert "mirror" in right["display.conf"] and "crt" in right["fx.conf"]
        for f in (dg.STATE_FILE, dg.THEMES_FILE):
            for n in range(40):
                with unreadable(f, 1, after=n) as left:
                    reload_()
                assert (files(), dg.STATE_FILE.read_text()) == (right, state), (f.name, n)
                if left[0]:                              # it reads it n times
                    break
            assert n > 2
            with unreadable(f), contextlib.suppress(dg.Unread):
                reload_()
                raise AssertionError("it went on")
            assert (files(), dg.STATE_FILE.read_text()) == (right, state), f.name
            for fn in (lambda: dg.cmd_gpus(["igpu"]), lambda: dg.write_ghostty_smear(), dg.display_sync):
                with unreadable(f), contextlib.suppress(dg.Unread), contextlib.redirect_stdout(io.StringIO()):
                    fn()
            assert (files(), dg.STATE_FILE.read_text()) == (right, state), f.name
    dg.STATE_FILE.unlink()
    dg.THEMES_FILE.unlink()


def test_an_effect_switched_off_stays_off() -> None:
    """Super+Shift+X (off) while IRIDIUM draws the effect's shader again. The effect isn't sent."""
    sent = []
    with patched(hypr_ipc=lambda c: sent.append(c) or "", in_hyprland=lambda: True, hyprctl=lambda *a: sent.append(" ".join(a))):
        quiet(dg.cmd_perf, ["off"])
        quiet(dg.cmd_fx, ["crt"])
        sent.clear()
        dg.drift_shader()
        assert len(sent) == 1 and "crt.frag" in sent[0], sent
        real = dg.render_all
        with patched(render_all=lambda *a, **k: (real(*a, **k), quiet(dg.cmd_fx, ["off"]))[0]):
            dg.drift_shader()
    assert "EMPTY" in " ".join(sent[1:]) and not any("crt.frag" in s for s in sent[1:]), sent


def test_a_built_pointer_while_hyprland_stands_still() -> None:
    """X11 programs still get their size, and nothing falls over."""
    tool = type("t", (), {"available": staticmethod(lambda: True), "build": staticmethod(lambda *_c: "x"), "built": staticmethod(lambda _n: True)})
    did = []

    def still(_c, timeout=2):
        raise TimeoutError("timed out")
    with patched(cursor_tool=lambda: tool, cursor_large=lambda: False, apply_cursor=lambda _m, _large: did.append("shown"), in_hyprland=lambda: True, hypr_ipc=still,
                 apply_x_resources=lambda: did.append("x")):
        quiet(dg.cmd_cursor, [])
    assert did == ["shown", "x"], did


def test_how_large_the_pointer_can_be() -> None:
    """Hyprland takes a picture of the size times the largest scale, rounded up, and there is none above 96 pixels."""
    from digitalis import comfort
    screens = lambda *scales: [{"scale": s} for s in scales]
    for outs, most, large in ((screens(1), 96, {96}), (screens(1.25), 48, {48, 64, 96}), (screens(1, 2), 48, {48, 64, 96}), (screens(2.25), 32, {24, 48, 64, 96}),
                              ([*screens(1), {"scale": 2, "disabled": True}], 96, {96}), ([], 96, {96})):
        assert comfort.cursor_most(outs) == most, (outs, most)
        assert {n for n in (16, 24, 48, 64, 96) if dg.cursor_large(outs, n)} == large, (outs, large)
    started = []
    with patched(spawn=lambda *cmd, **_k: started.append(cmd[2:]), cursor_size=lambda _now=None: 48, cursor_shown=lambda: ("Digitalis-Cursor-1", 48)):
        for outs in (screens(1), [], screens(1.25)):
            dg.cursor_follow(outs)
    assert started == [("cursor",)], started


def test_the_wallpaper_hears_what_is_on_at_last() -> None:
    """The wallpaper hears the last state of performance mode.

    It is switched off before the wallpaper has heard that it is on. A pause that came after the
    resume would stop it for good.
    """
    told = []
    with patched(tell=lambda name, sig: told.append((name, sig.name)) or True):
        with contextlib.redirect_stdout(io.StringIO()):
            during("tell", lambda: dg.cmd_perf(["off"]), lambda: dg.cmd_perf(["on"]))
    assert told[-1] == ("kbd", "SIGUSR2") and not dg.load_state()["perf"], told


def test_smear_follows_the_charger_and_perf() -> None:
    """Ghostty's smear follows the charger and performance mode, which both write its file."""
    power = [True]
    real = dg.on_ac
    dg.on_ac = lambda: power[0]
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            dg.cmd_perf(["off"])
            assert "gtk-custom-css" in (dg.CURRENT / "ghostty-smear").read_text()
            power[0] = False
            assert dg.write_ghostty_smear() and "on battery" in (dg.CURRENT / "ghostty-smear").read_text()
            power[0] = True
            assert dg.write_ghostty_smear()
            assert dg.hw().note_driver("llvmpipe (LLVM 22.1.2, 256 bits)") and dg.write_ghostty_smear()
            assert "no graphics driver" in (dg.CURRENT / "ghostty-smear").read_text()
            assert not dg.hw().note_driver("Mesa Intel(R) HD Graphics 5500") and dg.write_ghostty_smear()
            dg.cmd_perf(["on"])
            assert "performance mode" in (dg.CURRENT / "ghostty-smear").read_text()
    finally:
        dg.on_ac = real


run(dict(globals()))
