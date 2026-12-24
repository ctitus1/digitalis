"""`tools/dev reload` against a made-up desktop: what it restarts and how, and what it leaves alone. That the programs
really come back is in tests/session/test_doctor.py."""
from __future__ import annotations

import contextlib
import io
import json
import os
import sys
from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec, spec_from_loader
from pathlib import Path

from _sandbox import REPO, run, sandbox

sandbox()
loader = SourceFileLoader("dev", str(REPO / "tools/dev"))
dev = module_from_spec(spec_from_loader("dev", loader))
sys.dont_write_bytecode = True
loader.exec_module(dev)
RUN = Path(os.environ["XDG_RUNTIME_DIR"]) / "digitalis"
RUN.mkdir(parents=True, exist_ok=True)
NAMES = ("bar", "modal", "snap", "hud", "menu", "kbd", "lock", "zones")


def reload(*names: str, old: tuple = (), stale: bool = False, locked: bool = False, checkout: Path = REPO, comes_back: bool = True):
    """Return the exit status or message, what was sent to Hyprland, and what was printed."""
    pids = {n: 100 + i for i, n in enumerate(NAMES)} | {"zones": 0}
    late, sent = set(old), []

    def doctor() -> dict:
        return {"checkout": str(checkout), "findings": [{"id": "templates", "what": "Changed.", "command": "x"}] * stale, "programs": [
            {"name": n, "state": "running" if pids[n] else "off", "pid": pids[n], "old": n in late, "restart": f"digitalis {n} restart"} for n in NAMES]}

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
    assert dev.chosen(["gaps=false", "mode=neon", "kbd_speed=40"]) == {"gaps": False, "mode": "neon", "kbd_speed": 40}
    for wrong, says in (("nope=1", "no setting called 'nope'"), ("gaps=7", "gaps can't be '7'"), ("fx=loud", "fx can't be 'loud'"), ("gaps", "gaps can't be ''")):
        try:
            dev.chosen([wrong])
        except SystemExit as e:
            assert says in str(e.code), e.code
        else:
            raise AssertionError(wrong)


def test_what_is_old() -> None:
    (RUN / "rendered").touch()
    assert reload() == (0, [], "Nothing was restarted.\n")
    rc, sent, out = reload(old=("bar", "hud", "modal"))
    assert rc == 0 and sent == ["modal restart", "bar restart", "hud restart"], (rc, sent, out)
    assert "Restarted modal, bar, hud." in out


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


run(dict(globals()))
