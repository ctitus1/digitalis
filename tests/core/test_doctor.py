"""What of `digitalis doctor` a sealed session doesn't reach.

An answer that never comes, the logs, the list of deaths, settings that are half wrong, and where its commands come from.
"""
from __future__ import annotations

import contextlib
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import time

from _sandbox import REPO, digitalis, run, sandbox

root = sandbox()
dg = digitalis()
doctor = sys.modules.get("digitalis.doctor") or __import__("digitalis.doctor").doctor
SERVICE = {s.name: s for s in doctor.SERVICES}
Seen = doctor.Seen
dg.RUN.mkdir(parents=True, exist_ok=True)


@contextlib.contextmanager
def listening(name: str, reply: bytes | None):
    """A socket that takes a client and says `reply`, or nothing at all."""
    with socket.socket(socket.AF_UNIX) as srv:
        srv.bind(str(dg.RUN / name))
        srv.listen()
        srv.settimeout(5)
        if reply is not None:
            import threading
            threading.Thread(target=lambda: srv.accept()[0].sendall(reply), daemon=True).start()
        yield
    (dg.RUN / name).unlink()


def test_a_sign_of_life() -> None:
    real, doctor.ANSWER_S = doctor.ANSWER_S, 0.3
    try:
        assert doctor.answers("hud.sock") == "unreachable"
        with listening("hud.sock", b'{"ok": true}\n'):
            assert doctor.answers("hud.sock") == "running"
        with listening("hud.sock", None):
            assert doctor.answers("hud.sock") == "frozen"
        with listening("hud.sock", None):
            shutil.move(dg.RUN / "hud.sock", dg.RUN / "left.sock")       # one that is killed leaves it like this
            (dg.RUN / "hud.sock").touch()
        found, = doctor.leftovers([Seen(s.name, "off") for s in doctor.SERVICES])
        assert found.about == ("left.sock",) and found.command == f"rm {dg.RUN}/left.sock", found
    finally:
        doctor.ANSWER_S = real
        (dg.RUN / "left.sock").unlink(missing_ok=True)


def test_every_ping_is_a_word_of_the_protocol() -> None:
    from common import protocol
    for s in doctor.SERVICES:
        if s.socket and s.socket not in ("menu.sock", "wall.sock"):
            assert protocol.PING in protocol.MESSAGES[s.socket], s
    asked = {json.dumps(json.loads(r.example)) for name in ("menu.sock", "wall.sock") for r in protocol.REQUESTS[name]}
    assert {'{"op": "ping"}', '{"status": true}'} <= asked


def test_the_last_error_of_this_run() -> None:
    log = dg.RUN / "hud.log"
    trace = 'Traceback (most recent call last):\n  File "hud.py", line 1, in draw\n    x\nKeyError: {}\n'
    log.write_text("── 2026-01-01 10:00:00 started\n" + trace.format("'old'") + "── 2026-01-01 11:00:00 started\nready\n")
    assert doctor.error_in(log) == "" and doctor.error_in(log, before=True) == "KeyError: 'old'"
    with open(log, "a") as f:
        f.write(trace.format("'new'") + "and on\n")
    assert doctor.error_in(log) == "KeyError: 'new'"
    found, = doctor.programs([Seen("hud", "running", 10, error="KeyError: 'new'")])
    assert found.id == "error" and found.command == "digitalis hud restart" and found.log == str(log), found


def test_one_that_dies_again_and_again() -> None:
    at = lambda ago: time.strftime("%FT%T%z", time.localtime(time.time() - ago))  # noqa: E731
    dg.STARTS.parent.mkdir(parents=True, exist_ok=True)
    lines = [json.dumps({"at": at(ago), "name": "hud", "start": 1}) for ago in (90000, 3000, 2000, 5)]
    dg.STARTS.write_text("\n".join([*lines, "cut sh", '{"at": "yesterday", "name": "hud"}']) + "\n")
    assert doctor.lately() == {"hud": 3}
    found, = doctor.programs([Seen("hud", "running", 10)])
    assert found.id == "restarts" and "3 times in the last hour" in found.what and "KeyError: 'old'" in found.what, found
    found, = doctor.programs([Seen("hud", "missing")])
    assert found.id == "missing" and found.command == "digitalis hud start" and "KeyError: 'new'" in found.what, found
    dg.STARTS.unlink()
    (dg.RUN / "hud.log").unlink()


def test_every_command_is_one() -> None:
    """Whatever is wrong with whichever program, what is offered can be typed: a form of digitalis, or a signal."""
    sys.path.insert(0, str(REPO / "tools/docs"))
    import forms
    for s in doctor.SERVICES:
        if s.name in ("mako", "peek", "keys", "lock"):          # never missing
            continue
        said = [f.command for state in ("missing", "frozen", "unreachable") for f in doctor.programs([Seen(s.name, state, 0 if state == "missing" else 4321)])]
        for command in said:
            assert re.fullmatch(r"kill (-9 )?4321", command) or forms.takes(command.removeprefix("digitalis ")), (s.name, command)
        assert said[0] not in ("digitalis bar", "digitalis drift", "digitalis idle watch"), said       # these keep the terminal
    old = doctor.programs([Seen(name, "running", 4321, True) for name in ("hud", "kbd", "lock", "waybar")])
    assert [f.about for f in old] == [("kbd",), ("hud", "waybar")], old


def test_settings_that_are_half_wrong() -> None:
    dg.STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    for text, words in (("{}", None), ('{"wall": "city", "mode": "sodium", "mine": 3}', None), ('{"fx": "tube", "gaps": 1}', "fx and gaps"),
                        ('{"mode": "sodum"}', "for mode that"), ("", "Line 1, column 1"), ("\xff", "isn't valid JSON"), ("[]", "holds no settings")):
        dg.STATE_FILE.write_text(text, encoding="latin-1")
        found = doctor.settings()
        assert [words in f.what for f in found] == [True] * bool(words), (text, found)
    dg.STATE_FILE.write_text('{"wall": "city"}')
    dg.STATE_FILE.chmod(0)
    if os.getuid():
        found, = doctor.settings()
        assert "can't be read (Permission denied)" in found.what and found.command == "chmod u+rw ~/.config/digitalis/state.json", found
    dg.STATE_FILE.chmod(0o600)
    dg.STATE_FILE.unlink()
    dg.STATE_FILE.symlink_to(dg.STATE_FILE)
    found, = doctor.settings()
    assert found.command.startswith("mv "), found                   # no permission repairs that
    dg.STATE_FILE.unlink()
    dg.THEMES_FILE.write_text("{")
    found, = doctor.settings()
    assert found.about == ("themes.json",) and found.command.startswith("nano +1,2 ~/"), found
    dg.THEMES_FILE.unlink()


def test_the_links_are_those_of_the_installer() -> None:
    """templates/manifest.toml says where each link leads, install/link.sh makes it."""
    text = (REPO / "install/link.sh").read_text()
    made = {src: dst for src, dst in re.findall(r'\blink (\S+) "\$(\S+)"', text) if "$" not in src}
    for name in re.search(r"^for f in (.*); do\n  link \"config/hypr/\$f\"", text, re.M)[1].split():
        made[f"config/hypr/{name}"] = f"C/hypr/{name}"
    made = {src: dst.replace("HOME/", "~/").replace("C/", "~/.config/").replace("runner", "~/.local/bin/prime-run") for src, dst in made.items()}
    listed = {f["to"]: f["path"] for f in dg.read_toml(REPO / "templates/manifest.toml")["file"] if f["place"] == "linked"}
    assert made == listed, set(made.items()) ^ set(listed.items())


def test_the_core_packages() -> None:
    asked = []

    def dpkg(*cmd, **_k):
        asked.extend(cmd[3:])
        there = "".join(f"installed {p}\n" for p in cmd[3:] if p not in ("mako-notifier", "wl-clipboard"))
        return subprocess.CompletedProcess(cmd, 1, there)
    real, dg.sh = dg.sh, dpkg
    try:
        found, = doctor.packages()
    finally:
        dg.sh = real
    assert "hyprland" in asked and "gamemode" not in asked and len(asked) > 60, asked
    assert found.command == "sudo apt install mako-notifier wl-clipboard", found


def test_what_hyprland_rejects() -> None:
    first = "Config error in file /home/x/.config/hypr/local.conf at line 7: config option <general:gaps_inn> does not exist."
    ours = f"Config error in file {dg.CURRENT}/hypr-colors.conf at line 2: no"
    real = doctor.hypr_json
    try:
        for said, words, command in (([""], "", ""), (["no errors"], "", ""), (None, "doesn't answer", "hyprctl version"),
                                     ([first, f"Config error in file /x/hyprland.conf at line 281: {first}"], "objects to a line", "nano +7 "),
                                     ([first, ours], "objects to 2 lines", "nano +7 "), ([ours], "a line", "digitalis theme reload")):
            dg.hypr_json = lambda *_a, said=said: said
            found = doctor.hyprland()
            assert [words in f.what and f.command.startswith(command) for f in found] == [True] * bool(words), (said, found)
        own = dg.CONF / "hypr/local.conf"
        own.parent.mkdir(parents=True, exist_ok=True)
        own.write_text("windowrulev2 = float,class:^(foo)$\ngesture = 3, up, dispatcher, exec, foot\n")
        for line, why, says in ((1, "invalid field", "windowrule = float on, match:class ^(foo)$"), (2, "Gesture will be overshadowed by a previous gesture", "gesture = 3, up, unset")):
            dg.hypr_json = lambda *_a, line=line, why=why: [f"Config error in file {own} at line {line}: {why}"]
            assert says in doctor.hyprland()[0].what, doctor.hyprland()
        own.unlink()
    finally:
        dg.hypr_json = real


def test_a_switch_leaves_the_bars_settings_alone() -> None:
    """Written again for another mode, they would make a bar that runs look older than its settings."""
    out = dg.expand("~/.config/waybar/config.jsonc")
    made = set()
    for mode in ("orange", "purple"):
        dg.render_all(mode, quiet=True, only={"waybar-config.jsonc"})
        made.add(out.read_text())
    assert len(made) == 1
    out.unlink()


def test_a_checkout_is_told_by_its_link() -> None:
    assert doctor.checkout() == REPO
    link, other = dg.HOME / ".local/bin/digitalis", root / "other"
    (other / "bin").mkdir(parents=True)
    (other / "bin/dg").touch()
    link.parent.mkdir(parents=True, exist_ok=True)
    link.symlink_to(other / "bin/dg")
    assert doctor.checkout() == other
    link.unlink()


def test_code_that_changed() -> None:
    """A process against the files of the checkout that it was started from."""
    script = root / "tree/widgets/hud/hud.py"
    for folder in SERVICE["hud"].loads:
        (root / "tree" / folder).mkdir(parents=True)
    script.write_text("import time; print(1, flush=True); time.sleep(60)")
    os.utime(script, (time.time() - 5,) * 2)
    p = subprocess.Popen([sys.executable, str(script)], stdout=subprocess.PIPE)
    p.stdout.readline()
    try:
        tree = doctor.tree_of(SERVICE["hud"], p.pid)
        letter, since = doctor.stat_of(p.pid)
        assert tree == root / "tree" and letter in "RS" and abs(time.time() - since) < 5, (tree, letter, since)
        assert doctor.newest(tree / "widgets/hud") < since
        (tree / "widgets/common/new.css").touch()
        assert doctor.newest(tree / "widgets/common") >= since
    finally:
        p.kill()
        p.wait()
    assert doctor.stat_of(p.pid) == ("", 0.0)


def test_outside_a_session() -> None:
    """The files only, and it says so. The palette's own finding comes when it can't be read."""
    real = doctor.packages
    out = doctor.report([], [])
    assert out.splitlines() == ["Nothing is wrong with the files.", "This isn't a Digitalis session, so only the files were checked."]
    try:
        dg.packages = lambda: []
        found, seen = doctor.examine()
    finally:
        dg.packages = real
    assert not seen and [f.id for f in found] == ["links", "colours"], found
    assert found[0].command.endswith("install/link.sh") and found[1].command == "digitalis theme reload"


def test_a_key_that_is_bound_twice() -> None:
    from digitalis.local_conf import twice
    own = dg.CONF / "hypr/local.conf"
    own.parent.mkdir(parents=True, exist_ok=True)
    more = own.with_name("more.conf")
    more.write_text("bind = $mod, B, exec, firefox\n")
    for text, keys, says in (
            ("bindd = SUPER, T, terminal, exec, $term", ["Super+T"], "“next mode” from Digitalis and “terminal” from ~/.config/hypr/local.conf. To keep only yours, put this line above it: unbind = SUPER, T."),
            ("unbind = SUPER, T\nbind = SUPER, t, exec, x", [], ""), ("unbind = super, t\nbind = SUPER, t, exec, x", ["Super+T"], "spell the key in just that way"),
            ("bind = $mod SHIFT, N, exec, x", ["Super+Shift+N"], "unbind = SUPER SHIFT, N"), ("bind = SUPER, grave, exec, x", ["Super+`"], "unbind = SUPER, code:49"),
            ("bind = SUPER, F9, exec, x\nbindr = SUPER, Space, exec, x # SUPER, T\nbind = SUPER, mouse:272, exec, x", ["Super+Left drag"], ""), ("unbind = all\nbind = SUPER, T, exec, x", [], ""),
            ("submap = own\nbind = SUPER, T, exec, x\nsubmap = reset", [], ""), ("source = ./more.conf\n$b = B\nbind = SUPER, $b, exec, y", ["Super+B", "Super+B"], "web browser"),
            ("bind = SUPER, T, exec, x\nunbind = SUPER, T", [], ""), ("bind = , mouse:272, exec, x", [], "")):
        own.write_text(text + "\n")
        found = twice()
        assert [f.what.partition(" is bound twice")[0].lower() for f in found] == [k.lower() for k in keys] and (not found or says in found[0].what), (text, found)
    own.write_text("unbind = SUPER, 3\nunbind = SUPER, code:14\nunbind = SUPER, F9\nunbind = SUPER, slash\n")
    found, = twice()
    assert found.what == "unbind = SUPER, 3 in ~/.config/hypr/local.conf takes nothing off, so “go to a workspace” still runs. Write it as Digitalis does: unbind = SUPER, code:12", found
    own.write_text("unbind = SUPER, 3\nbind = SUPER, 3, exec, x\n")
    found, = twice()
    assert "Super+3 is bound twice" in found.what and "unbind = SUPER, code:12." in found.what, found
    own.write_text("\n\nbind = SUPER, T, exec, x\n")
    assert doctor.own_hyprland()[0].command == "nano +3 ~/.config/hypr/local.conf"
    own.unlink()
    assert twice() == []


def test_what_hyprland_does_not_say() -> None:
    """A misspelt keyword, modifier or key makes no red bar."""
    own = dg.CONF / "hypr/local.conf"
    own.parent.mkdir(parents=True, exist_ok=True)
    for text, says in (("bnidd = SUPER, Y, notes, exec, x", "Did you mean bindd?"), ("foo = 3", "no foo"), ("widnowrule = float on, match:class x", "windowrule?"),
                       ("bindd = SUPR CTRL, N, notes, exec, x", "SUPR is no modifier, so “notes” is on Ctrl+N"), ("bind = SUPR, F9, exec, x", "is on plain F9, and no app gets that key. Did you mean SUPER?"),
                       ("bind = SUPER, NoSuchKey, exec, x", "no key called NoSuchKey"), ("bindd = SUPER, Retrun, x, exec, x", "Did you mean Return?"),
                       ("bind = SUPER+SHIFT, F9, exec, x\nbind = SUPER_ALT, return, exec, x\nbind = CTRLALT, code:49, exec, x\nbindl = , XF86Tools, exec, x\nbinde = MOD4 CTRL, mouse_left, exec, x", ""),
                       ("$foo = 3\ngeneral:gaps_in = 4\ninput {\n  kb_layout = us\n  touchpad {\n    scroll = 1\n  }\n}\nexecr-once = x\nenvd = A,b\nhyprexpo-gesture = 3\n# foo = 3", ""),
                       ("bind = SUPER+Y, exec, foot", "Write SUPER, Y, and then"), ("bind = SUPER SHIFT+Return, exec, foot", "Write SUPER SHIFT, Return, and then"),
                       ("$mod = ALT", "$mod was read before your file"), ("$term = kitty", "DIGITALIS_TERMINAL=kitty"), ("$mod = SUPER\n$mine = 3", ""),
                       ("bindd = SUPER, F9, gaps, exec, $dg gaps", "digitalis gaps only says what is on, so the shortcut does nothing. Write digitalis gaps toggle."),
                       ("bind = SUPER, F9, exec, ~/.local/bin/digitalis fx  # the next one", "Write digitalis fx cycle."),
                       ("bind = SUPER, F9, exec, digitalis perf toggle\nbind = SUPER, F10, exec, ghostty -e digitalis gaps", ""),
                       ("$browser = firefox\nbind = SUPER, F9, exec, $browser", ""),
                       ("bind = $mod SHIFT, F9, exec, sh -c '{ x; }'\nbnid = SUPER, Y, exec, x", "line 2: Hyprland has no bnid")):
        own.write_text(text + "\n")
        found = doctor.own_hyprland()
        assert [says in f.what for f in found] == [True] * bool(says), (text, found)
    # Hyprland reads such a file until it crashes: the doctor names it, and the watch doesn't have it read.
    more = own.with_name("more.conf")
    for text in ("source = ~/.config/hypr/local.conf", "source = ./more.conf"):
        own.write_text(f"bind = SUPER, F9, exec, x\n{text}\n")
        more.write_text("source = local.*\n")
        found, = doctor.own_hyprland()
        assert found.id == "loop" and found.command.startswith("nano +"), found
    own.write_text("source = ./more.conf\nsource = ./more.conf\n")        # twice, but not in itself
    more.write_text("general:gaps_in = 4\n")
    assert doctor.own_hyprland() == []
    own.unlink()
    more.unlink()


def test_a_place_that_takes_no_settings() -> None:
    dg.CURRENT.mkdir(parents=True, exist_ok=True)
    assert doctor.unwritable() == []
    real = os.statvfs
    full = lambda f: os.statvfs_result([4096, 4096, 100, 5, 5, 10, 10, 10, 0, 255])  # noqa: E731
    try:
        os.statvfs = full
        found = doctor.unwritable()
        assert [f.id for f in found] == ["space"] * len({f.stat().st_dev for f in (dg.CONF, dg.RUN)}) and "no room left" in found[0].what, found
    finally:
        os.statvfs = real
    if os.getuid():
        dg.STATE_DIR.chmod(0o500)
        found, = doctor.unwritable()
        dg.STATE_DIR.chmod(0o700)
        assert found.command == "chmod u+rwx ~/.config/digitalis", found


def test_a_row_of_the_menus_with_a_mistake() -> None:
    dg.LOCAL_MENU.write_text('[{"label": "A", "do": [["spawn", "x"]]},\n {"label": "B"}]')
    found, = doctor.menu_rows()
    assert found.what == 'menu.local.json, line 2: B: do is a list of steps, and each step a list of words: [["spawn", "ghostty"]].', found
    assert found.command == "nano +2 ~/.config/digitalis/menu.local.json"
    dg.LOCAL_MENU.unlink()
    assert doctor.menu_rows() == []


def test_an_effect_of_ones_own_with_a_mistake() -> None:
    looks = dg.LOCAL_MENU.parent / "wall" / "looks"
    looks.mkdir(parents=True)
    assert doctor.effects() == []
    (looks / "snow.glsl").write_text("//! role scene\n//! param size float 1 2\n//! pass show screen\nvoid main() {}\n")
    found, = doctor.effects()
    assert found.what == "snow.glsl, line 2, can't be drawn on the wallpaper: param size: needs lo hi default.", found
    assert found.command == "nano +2 ~/.config/digitalis/wall/looks/snow.glsl", found
    (looks / "snow.glsl").unlink()


def test_edited_files_are_a_note() -> None:
    from digitalis.checkout import OWN_PLACES, Edit, own_place
    files = [Edit("config/hypr/binds.conf", own_place("config/hypr/binds.conf")), Edit("lib/digitalis/wall.py", own_place("lib/digitalis/wall.py"))]
    out = doctor.report([], [], files)
    assert out.startswith("Nothing is wrong") and "binds.conf   (your own lines go in ~/.config/hypr/local.conf)" in out and out.endswith("whether it does."), out
    mine = (REPO / "docs/reference/files.md").read_text().partition("## Your own files")[2].partition("\n## ")[0]
    for start, own in OWN_PLACES:
        assert own.split("*")[0] in mine and (any(REPO.glob(start + "*")) or (REPO / start).exists()), (start, own)


def test_a_source_line_without_a_path_is_passed_over() -> None:
    from pathlib import Path
    from common import binds
    for text in ("source =", "source = /", "source = ~/"):
        assert binds.lines_of(f"{text}\nbind = SUPER, F9, exec, true\n", Path("/nonexistent/local.conf"), {})[0].key == "F9", text


run(dict(globals()))
