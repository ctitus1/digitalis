"""The command line: wrong or extra arguments, names, a closed pipe, an unsaved setting.

Also the addresses that Ollama takes.
"""
from __future__ import annotations

import contextlib
import io
import os
import subprocess
import sys

from _sandbox import REPO, digitalis, run, sandbox

root = sandbox()
dg = digitalis()
dg.wall_lib()                       # it puts widgets/wall on sys.path


def said(*args: str) -> tuple[int, str]:
    """A command's exit status and what it said, on both streams."""
    with contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(out):
        try:
            rc = dg.main(list(args))
        except SystemExit as e:
            rc = e.code
    return rc, out.getvalue()


@contextlib.contextmanager
def patched(**names):
    real = {k: getattr(dg, k) for k in names}
    for k, v in names.items():
        setattr(dg, k, v)
    try:
        yield
    finally:
        for k, v in real.items():
            setattr(dg, k, v)


def switching():
    """`theme` without the switch itself: only the mode is saved."""
    def apply_mode(mode: str, **_k) -> None:
        with dg.state_change() as st:
            st["mode"] = mode
    return patched(apply_mode=apply_mode)


def test_mode_names_as_they_show() -> None:
    with switching():
        for word, mode in (("SODIUM", "orange"), ("Green", "green"), ("argon", "purple")):
            assert said("theme", word) == (0, f"{mode}\n") and dg.load_state()["mode"] == mode
    with patched(render_all=lambda *a, **k: None, interface_now=lambda *_a: {}, interface_set=lambda *_a: None):
        assert said("render", "ARGON")[0] == 0


def test_more_than_was_understood() -> None:
    before = dg.load_state()
    with switching(), patched(start_daemon=lambda *a, **k: None, kbd_probe=lambda: {}):      # never the real keyboard
        for line in ("theme custom 200", "theme toggle x y", "theme reload x", "kbd flow music", "kbd off x", "kbd stop x", "kbd status x"):
            rc, out = said(*line.split())
            assert rc == 2 and out.startswith("usage: digitalis "), (line, rc, out)
    assert dg.load_state() == before


def test_two_long_names_are_two_modes() -> None:
    with switching():
        assert said("theme", "save", "My very long name one", "10") == (0, "my-very-long-n\n")
        rc, out = said("theme", "save", "my-very-long-name-two", "200")
        assert rc == 2 and "my-very-long-n" in out and dg.load_themes()["saved"] == {"my-very-long-n": {"hue": 10}}, out
        assert said("theme", "save", "my-very-long-n", "20")[0] == 0         # the name itself: replaced, as asked
        assert dg.load_themes()["saved"]["my-very-long-n"]["hue"] == 20
        assert said("theme", "remove", "nobody")[0] == 2
        assert said("theme", "remove", "my-very-long-name-one")[0] == 0 and not dg.load_themes()["saved"]
        assert dg.load_state()["mode"] == "custom"                            # it was the one on screen


def test_a_background_for_a_mode() -> None:
    colour = {"hue": 182, "ground": 250, "strength": 40}
    with switching():
        assert said("theme", "save", "mine", "182", "--ground", "250") == (0, "mine\n")
        assert dg.load_themes()["saved"]["mine"] == colour and dg.load_state()["mode"] == "mine"
        assert "hue 182  background 250 at 40%" in said("theme", "list")[1]
        for wrong in ("--ground", "--ground blue", "--strength 101", "--ground 1 --ground 2", "--grund 250"):
            for form in ("hue 30", "save mine 30"):
                assert said("theme", *form.split(), *wrong.split())[0] == 2, (form, wrong)
        assert dg.load_themes()["saved"]["mine"] == colour
        said("theme", "remove", "mine")                                        # it was in use: CUSTOM has all of it
        assert {k: dg.load_themes()[k] for k in colour} == colour
        said("theme", "save", "again")
        assert dg.load_themes()["saved"]["again"] == colour
        said("theme", "save", "plain", "182")                                  # a hue alone: the greys follow it
        said("theme", "hue", "30")
        assert dg.load_themes()["saved"]["plain"] == {"hue": 182} and "ground" not in dg.load_themes()
        said("theme", "again")
        with patched(render_all=lambda *a, **k: None, pids_named=lambda *n: dict.fromkeys(n, []), apply_cursor_live=lambda *_a: None):
            assert dg.LiveHue().fast(190)                                      # the slider, from a mode with a background
        assert {k: dg.load_themes()[k] for k in colour} == {**colour, "hue": 190}
        for name in ("again", "plain"):
            said("theme", "remove", name)


def test_a_scale_the_screen_can_have() -> None:
    for scale in ("0", "0.0", "0.1", "0.24", "4.5", "5", "9.9", "1.", "25"):
        assert said("display", "scale", scale)[0] == 2, scale
    for scale in ("0.25", "0.3", "0.333", "1", "1.25", "1.3333", "4", "4.0", "auto"):
        assert dg.display_settings({"display": {"scale": scale}})["scale"] == scale
    assert dg.display_settings({"display": {"scale": "0"}})["scale"] == ""    # saved before: dropped


def test_a_check_installs_nothing() -> None:
    ran = []
    with patched(va_plugin=lambda: None):
        real, sys.modules["digitalis.wall_tools"].subprocess = subprocess, type("s", (), {"run": lambda *a, **k: ran.append(a)})
        try:
            rc, out = said("wall", "setup", "--check")
        finally:
            sys.modules["digitalis.wall_tools"].subprocess = real
    assert rc == 0 and "digitalis wall setup" in out and not ran, out


def test_a_reader_that_has_gone() -> None:
    for args in (["help"], ["theme", "list"], ["theme", "--help"]):
        r, w = os.pipe()
        os.close(r)
        p = subprocess.run([sys.executable, str(REPO / "bin" / "digitalis"), *args], stdout=w, stderr=subprocess.PIPE, text=True, timeout=20)
        os.close(w)
        assert (p.returncode, p.stderr) == (0, ""), (args, p)
    with open("/dev/full", "w") as full:                    # no room for its output: one line, and no traceback
        p = subprocess.run([sys.executable, str(REPO / "bin" / "digitalis"), "help"], stdout=full, stderr=subprocess.PIPE, text=True, timeout=20)
    assert p.returncode == 1 and p.stderr.startswith("digitalis: Couldn't save") and p.stderr.count("\n") == 1, p


def test_a_setting_that_cannot_be_saved() -> None:
    said("gaps", "on")
    dg.STATE_DIR.chmod(0o555)
    try:
        rc, out = said("gaps", "off")
    finally:
        dg.STATE_DIR.chmod(0o755)
    assert rc == 1 and out.startswith("digitalis: Couldn't save") and str(dg.STATE_DIR) in out and "dgtmp" not in out, out
    assert dg.load_state()["gaps"] is True

    def odd(_args) -> None:
        raise OSError(5, "Input/output error")
    with patched(cmd_gaps=odd):                     # anything else is a fault to be traced
        try:
            said("gaps")
            raise AssertionError("hidden")
        except OSError:
            pass


def test_a_word_that_is_nearly_one() -> None:
    """The message names the right word, but nothing guesses it.

    Status 2, one line for a panel, the rest indented under it.
    """
    was = dg.load_state()
    for args, near in ((["wal"], "wall"), (["help", "wal"], "wall"), (["theme", "sodum"], "sodium"), (["fx", "crtt"], "crt"),
                       (["fx", "chromatic"], "chroma"), (["wall", "rian"], "rain"), (["wall", "scene", "citi"], "city")):
        rc, out = said(*args)
        assert rc == 2 and out.splitlines()[0].endswith(f"Did you mean {near}?"), (args, rc, out)
        assert out.startswith("digitalis: ") and all(ln.startswith("  ") for ln in out.splitlines()[1:]), out
    rc, out = said("theme", "zebra")
    assert rc == 2 and "Did you mean" not in out, out
    assert dg.load_state() == was


def test_help() -> None:
    """The short help names ten commands that exist, with arguments they take.

    `all` or a command's name gives the rest.
    """
    from digitalis import cli, commands
    rc, short = said("help")
    tens = [ln.split("  ")[1].split()[1:] for ln in short.splitlines() if ln.startswith("  digitalis ")]
    assert rc == 0 and len(tens) == 10 and all(t[0] in cli.COMMANDS for t in tens), tens
    assert all(len(ln) <= 76 for ln in short.splitlines()) and said() == said("-h") == (0, short)
    assert "crt" in dg.FX_ORDER and "extend" in commands.help_of("display")
    rc, whole = said("help", "all")
    assert rc == 0 and "Exit status" in whole and len(whole) > 10 * len(short)
    assert said("help", "gaps") == said("gaps", "--help") and said("help", "gaps")[0] == 0
    assert said("help", "a", "b")[0] == 2


def test_the_end_of_the_start_up_check() -> None:
    from digitalis import bootseq
    ok, look = ("ok", "sound", "x"), [("!!", n, "x") for n in ("battery", "screen", "network", "wallpaper")]
    for lines, says in (([ok, ("--", "GPU", "asleep")], "Ready."), ([ok, look[0]], "Ready, but look at the battery."),
                        ([look[0], ok, look[1]], "Ready, but look at two things: battery, screen."),
                        (look, "Ready, but look at 4 things: battery, screen, network, wallpaper."),
                        ([], "Ready, but nothing could be checked.")):
        assert bootseq.ready_line(lines) == says, bootseq.ready_line(lines)
    assert [bootseq.first_starts() for _ in range(5)] == [True, True, True, False, False]
    assert (dg.STATE_DIR / "boots").read_text() == "3\n"
    (dg.STATE_DIR / "boots").write_text("what?")              # a file of nonsense counts as a new desktop
    assert bootseq.first_starts() and (dg.STATE_DIR / "boots").read_text() == "1\n"


def test_a_battery_worth_a_look() -> None:
    """A low battery is worth a look while it runs down, but not on the charger.

    The last line would send the user to look at it.
    """
    from common import hw
    from digitalis import bootseq
    was = hw.battery
    try:
        for now, tag in (((9, "Discharging"), "!!"), ((9, "Not charging"), "!!"), ((9, "Charging"), "OK"), ((60, "Discharging"), "OK")):
            hw.battery = lambda now=now: now
            assert [t for t, label, _ in bootseq.boot_report() if label == "battery"] == [tag], now
    finally:
        hw.battery = was


def test_what_the_desktop_calls_it() -> None:
    """`digitalis mode` is no command, though every surface says mode.

    The message names the right one.
    """
    from digitalis import cli
    assert set(cli.SAID.values()) <= {*cli.COMMANDS, "help"} and not set(cli.SAID) & set(cli.COMMANDS)
    for word, takes in (("mode", "theme"), ("wallpaper", "wall"), ("screenshots", "shot"), ("theem", "theme"), ("hepl", "help")):
        assert cli.near(word, cli.SAID | {c: c for c in cli.COMMANDS}) == f" Did you mean {takes}?", word


def test_the_idle_times_in_words() -> None:
    hw = lambda b: lambda: type("hw", (), {"batteries": staticmethod(lambda: b)})      # noqa: E731
    with patched(on_ac=lambda: False, hw=hw(["BAT"])):
        assert said("idle") == (0, "On battery (now): lock after 5 min, sleep after 30 min\nPlugged in: stay awake\n"), said("idle")
    with patched(on_ac=lambda: True, hw=hw([])):
        assert said("idle") == (0, "Lock after 5 min, sleep after 30 min\n"), said("idle")


def test_whose_status_line() -> None:
    """Digitalis's own status line is recognised.

    It can be this copy's, another's, or in a folder that was moved. A script of the user's with
    that name isn't one.
    """
    own = root / "own" / "claude-statusline"
    own.parent.mkdir()
    own.touch()
    for cmd, ours in ((str(dg.CLAUDE_HOOK), True), ("/gone/bin/claude-statusline", True), (str(own), False),
                      ("~/.claude/claude-statusline", False), ("echo mine", False)):
        assert dg.claude_ours({"type": "command", "command": cmd}) is ours, cmd
    assert not dg.claude_ours(None) and not dg.claude_ours("x")


def test_where_ollama_listens() -> None:
    from common import ollama
    here = "http://127.0.0.1:11434"
    try:
        for host, url in ((None, here), ("", here), ("0.0.0.0", here), ("[::]", here), ("::", here), ("[::]:11434", here), (":8080", "http://127.0.0.1:8080"),
                          ("::1", "http://[::1]:11434"), ("[::1]:99", "http://[::1]:99"), ("localhost:", "http://localhost:11434"),
                          ("http://127.0.0.1:11434/v1", here), ("box:nonsense", "http://box:11434"), ("box:99999", "http://box:11434"),
                          ("https://box", "https://box:443"), ('"box:1"', "http://box:1"), ("[", here), ("box:²", "http://box:11434")):
            os.environ.pop("OLLAMA_HOST", None)
            if host is not None:
                os.environ["OLLAMA_HOST"] = host
            assert ollama.url() == url, (host, ollama.url())
        os.environ["OLLAMA_HOST"] = "[::1]:1"                  # nothing listens there: off, not a crash
        assert dg.ollama_loaded(0.2) is None
    finally:
        os.environ.pop("OLLAMA_HOST", None)


run(dict(globals()))
