"""`tools/dev reload` against a made-up desktop: what it restarts and how, and what it leaves alone. That the programs
really come back is in tests/session/test_doctor.py. Also what `try` takes for a key, and for a file of one's own.
tests/session/test_dev.py runs it."""
from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
import subprocess
import sys
from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec, spec_from_loader
from pathlib import Path

from _sandbox import REPO, run, sandbox

sandbox()
sys.path.append(str(REPO / "tests/session"))
import _rig  # noqa: E402

loader = SourceFileLoader("dev", str(REPO / "tools/dev"))
dev = module_from_spec(spec_from_loader("dev", loader))
sys.dont_write_bytecode = True
loader.exec_module(dev)
RUN = Path(os.environ["XDG_RUNTIME_DIR"]) / "digitalis"
RUN.mkdir(parents=True, exist_ok=True)
NAMES = ("bar", "modal", "snap", "hud", "menu", "kbd", "lock", "zones", "clip")


def reload(*names: str, old: tuple = (), state: dict[str, str] | None = None, stale: bool = False, locked: bool = False, checkout: Path = REPO, comes_back: bool = True):
    """Return the exit status or message, what was sent to Hyprland, and what was printed."""
    pids = {n: 100 + i for i, n in enumerate(NAMES)} | {"zones": 0} | dict.fromkeys(state or {}, 0)
    late, sent = set(old), []

    def doctor() -> dict:
        return {"checkout": str(checkout), "findings": [{"id": "templates", "what": "Changed.", "command": "x"}] * stale, "programs": [
            {"name": n, "state": "running" if pids[n] else (state or {}).get(n, "off"), "pid": pids[n], "old": n in late, "restart": f"digitalis {n} restart"} for n in NAMES]}

    def hyprctl(*args: str) -> str:
        if args == ("-j", "locked"):
            return json.dumps({"locked": locked})
        assert args[:2] == ("dispatch", "exec"), args
        sent.append(args[2].removeprefix("~/.local/bin/digitalis "))
        name = sent[-1].split()[0]
        if name == "theme":
            (RUN / "rendered").touch()
            os.utime(RUN / "rendered", (dev.time.time(),) * 2)
        elif comes_back:
            pids[name] += 1000
            late.discard(name)
        return "ok"
    dev.doctor, dev.hyprctl, dev.RELOAD_S = doctor, hyprctl, 0.3 if not comes_back else 5
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        try:
            rc = dev.reload(dev.argparse.Namespace(names=list(names)))
        except SystemExit as e:
            rc = e.code
    return rc, sent, out.getvalue()


def test_a_setting_for_a_picture() -> None:
    start = lambda pairs, mode="Neon": dev.start_state(argparse.Namespace(mode=mode, own=False), pairs)
    assert start(["gaps=false", "kbd_speed=40"]) == {"mode": "blue", "gaps": False, "kbd_speed": 40}
    for wrong, says in (("nope=1", "no setting called 'nope'"), ("gaps=7", "gaps can't be '7'"), ("fx=loud", "fx can't be 'loud'"), ("gaps", "gaps can't be ''")):
        try:
            start([wrong])
        except SystemExit as e:
            assert says in str(e.code), e.code
        else:
            raise AssertionError(wrong)
    try:
        start([], "lagoon")
    except SystemExit as e:
        assert "no mode called 'lagoon'. There are sodium, radium, argon, neon, lithium, iridium." in str(e.code), e.code
    else:
        raise AssertionError("lagoon")


def test_what_is_old() -> None:
    (RUN / "rendered").touch()
    assert reload() == (0, [], "Nothing was restarted.\n")
    rc, sent, out = reload(old=("bar", "hud", "modal"))
    assert rc == 0 and sent == ["modal restart", "bar restart", "hud restart"], (rc, sent, out)
    assert "Restarted modal, bar, hud." in out


def test_what_should_run_and_does_not() -> None:
    """After an update from 0.3.1: the clipboard keeper is new, and `zones off` had stopped the program that now has Alt+Tab."""
    (RUN / "rendered").touch()
    settings = Path.home() / ".config/digitalis/state.json"
    settings.parent.mkdir(parents=True, exist_ok=True)
    mark = f"test_dev-{os.getpid()}"            # no other program may have this command line: it is ended
    old = [subprocess.Popen([mark, "60"], executable="/usr/bin/sleep") for _ in range(2)]
    dev.OLD_KEEPERS, was = [[mark, "60"]], dev.OLD_KEEPERS
    try:
        assert reload(state={"hud": "missing", "kbd": "missing"})[1] == ["hud restart"] and old[0].poll() is None
        assert reload(state={"clip": "missing"})[:2] == (0, ["clip restart"])
        assert [p.wait(5) for p in old] == [-15, -15], "0.3.1's way to keep the clipboard still runs"
        for setting, sent in ((False, ["zones restart"]), (True, [])):      # on, and stopped: somebody's wish
            settings.write_text(json.dumps({"zones": setting}))
            assert reload(state={"zones": "stopped"})[1] == sent, setting
    finally:
        dev.OLD_KEEPERS = was
        settings.unlink(missing_ok=True)
        for p in old:
            p.kill()


def test_the_templates() -> None:
    (RUN / "rendered").touch()
    os.utime(RUN / "rendered", (1, 1))
    assert reload(stale=True)[1] == ["theme reload"]
    (RUN / "rendered").unlink()
    rc, sent, out = reload()
    assert rc == 0 and sent == ["theme reload"] and "The templates are rendered." in out, (rc, sent, out)


def test_names() -> None:
    assert reload("menu")[1] == ["menu restart"]
    rc, sent, _out = reload("menu", "nothing")
    assert "No program called nothing" in rc and not sent
    assert "zones is left alone: it isn't running." in reload("zones")[2]


def test_what_it_leaves_alone() -> None:
    rc, sent, out = reload("kbd", "lock", old=("kbd", "lock"))
    assert not sent and "kbd is left alone" in out and "lock is left alone" in out
    (RUN / "modal.d").mkdir()
    (RUN / "modal.d/104.5").touch()                 # the menus have the keyboard
    (RUN / "recording").touch()
    (RUN / "snap.pid").write_text("102\n")
    try:
        rc, sent, out = reload(old=("snap", "menu", "hud"))
        assert sent == ["hud restart"] and "snap is left alone: it's recording." in out and "menu is left alone: it's open." in out, (sent, out)
    finally:
        for f in (RUN / "modal.d/104.5", RUN / "recording", RUN / "snap.pid"):
            f.unlink()
        (RUN / "modal.d").rmdir()


def test_what_it_refuses() -> None:
    rc, sent, _out = reload(old=("hud",), locked=True)
    assert "locked" in rc and not sent
    rc, sent, _out = reload(old=("hud",), checkout=Path("/elsewhere"))
    assert "/elsewhere/tools/dev reload" in rc and not sent


def test_one_that_stays_away() -> None:
    rc, sent, out = reload(old=("hud",), comes_back=False)
    assert rc == 1 and sent == ["hud restart"] and "Not back after 0.3 s: hud." in out, (rc, out)


def test_the_keys_of_the_sealed_session() -> None:
    for combo, want in {"super+shift+T": "super shift t", "End": "End", "Page_Up": "Prior", "pgdn": "Next", "super+Home": "super Home", "SUPER+slash": "super /",
                        "+": "shift =", "A": "shift a", "super++": "super shift =", "F12": "F12", "XF86AudioMute": "XF86AudioMute", "enter": "Return"}.items():
        assert _rig.Keyboard.split(combo) == want.split(), (combo, _rig.Keyboard.split(combo))
    try:
        _rig.Keyboard.split("reboot")
    except KeyError:
        return
    raise AssertionError("reboot isn't a key")


def test_what_a_layout_types() -> None:
    """A shortcut is pressed where the layout has its key, and a key that needs Shift there can't be."""
    us, swiss = _rig.layout_codes("us"), _rig.layout_codes("ch")
    assert us["/"] == 53 and us["prior"] == 104 and us["z"] == 44, us
    assert "/" not in swiss and "]" not in swiss and swiss["z"] == 21 and swiss["f1"] == us["f1"], swiss
    assert len({_rig.Keyboard.canon(k) for k in ("Page_Up", "Prior", "pgup")}) == 1


def test_the_files_of_ones_own() -> None:
    """Each file that the page lists goes into the sealed session, and what one of them names."""
    home = Path.home()
    files = {".config/hypr/local.conf": f"# exec ~/secret\nsource = ~/.config/hypr/more.conf\nbind = SUPER, B, exec, {home}/bin/b.sh\n",
             ".config/hypr/more.conf": "bind = SUPER, C, exec, $HOME/bin/c.sh\n", "bin/b.sh": "", "bin/c.sh": "", "secret": "", ".zshrc.d/x.zsh": "",
             ".config/digitalis/menu.local.json": "[]", ".config/digitalis/templates/app/x.conf": ""}
    for name, text in files.items():
        (home / name).parent.mkdir(parents=True, exist_ok=True)
        (home / name).write_text(text)
    box = home / "box"
    (box / ".config/hypr").mkdir(parents=True)
    for name in ("hyprland.conf", "plugins.conf"):
        (box / ".config/hypr" / name).touch()
    own = [str(f.relative_to(home)) for f in _rig.take_along(box)]
    assert own == [".config/digitalis/menu.local.json", ".config/digitalis/templates/app/x.conf", ".config/hypr/local.conf", ".zshrc.d/x.zsh"], own
    assert (box / "Documents").is_dir() and not list((box / "Documents").iterdir())
    there = {name for name in files if (box / name).exists()}
    assert there == files.keys() - {"secret"}, there


def test_the_settings_of_an_app_with_a_template() -> None:
    """The box gets ~/.config/APP of each app in the person's manifest, or says why not."""
    home, box = Path.home(), Path.home() / "box2"
    config = home / ".config"
    (config / "digitalis/templates").mkdir(parents=True, exist_ok=True)
    (config / "digitalis/templates/manifest.toml").write_text("".join(f'[[t]]\nsrc = "a"\nout = "~/{app}"\napp = "{app}"\n' for app in ("small", "big", "none", "..")))
    for app, size in (("small", 10), ("big", 5 << 20)):
        (config / app).mkdir()
        (config / app / "conf").write_bytes(b"x" * size)
    said = _rig.app_configs(box)
    assert [line.split(":")[0] for line in said] == ["big", "none", "small"], said
    assert "left out" in said[0] and "there is no" in said[1] and "here too" in said[2], said
    assert [str(f.relative_to(box)) for f in box.rglob("*") if f.is_file()] == [".config/small/conf"]


def test_why_a_bar_never_settles() -> None:
    import _bar

    class Fake:
        def __init__(self, width: float, outs: tuple = ((),), wide: tuple = (40,)) -> None:
            self.width, self.outs, self.wide, self.n = width, outs, wide, 0

        def frame(self) -> tuple:
            self.n += 1
            return self.width, None, [], [(0, self.wide[self.n % len(self.wide)], "CPU 9%")]

        def fit(self) -> dict:
            return {"width": 1366, "out": self.outs[self.n % len(self.outs)]}
    for bar, why in ((Fake(1400), "too wide: 1400 px on a screen of 1366"), (Fake(1366, (("llm",), ("llm", "temp"))), "comes and goes: TEMP"),
                     (Fake(1366, wide=(40, 48)), "the width of CPU keeps changing"), (Fake(1366), "")):
        settled = _bar.Bar.fitted(bar, 1366, 0.6, 0.2)
        assert settled == (not why) and why in bar.unrest, (why, bar.unrest)


def test_what_killed_runs_leave() -> None:
    base = Path.home() / "boxes"
    for name in ("box.old", "box.new", "other"):
        (base / name / "home").mkdir(parents=True)
    for name in ("box.old", "other"):
        os.utime(base / name, (1, 1))
    (base / "box.gone").symlink_to(base / "nothing")         # as one that goes while this looks
    _rig.clear_out(base)
    assert {p.name for p in base.iterdir()} == {"box.new", "box.gone", "other"}, list(base.iterdir())


run(dict(globals()))
