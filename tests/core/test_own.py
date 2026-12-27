"""The user's own templates, notifications and bar: what they change, and that a mistake in them stops nothing."""
from __future__ import annotations

import contextlib
import io
import json
import os
import signal
import sys
import time

from _sandbox import digitalis, run, sandbox

root = sandbox()
if os.path.exists("/usr/bin/mako"):
    (root / "bin" / "mako").symlink_to("/usr/bin/mako")
dg = digitalis()
OUT = dg.CURRENT / "app.toml"


def put(files: dict[str, str]) -> None:
    """Make the user's templates folder hold just these."""
    import shutil
    shutil.rmtree(dg.OWN, ignore_errors=True)
    for name, text in files.items():
        (dg.OWN / name).parent.mkdir(parents=True, exist_ok=True)
        (dg.OWN / name).write_text(text)


def render(mode: str = "green") -> str:
    """Render a mode, and return what was said against the user's files."""
    sys.modules["digitalis.own"]._said.clear()
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()) as err:
        dg.render_all(mode, apply=False)
    return err.getvalue()


ENTRY = '[[t]]\nsrc = "app.toml"\nout = "@current/app.toml"\n'


def test_one_of_ones_own() -> None:
    put({"manifest.toml": ENTRY, "app.toml": "bg = {{bg}} {{mode}}"})
    assert render("green") == "" and "green" in OUT.read_text() and "{{" not in OUT.read_text()
    render("orange")
    assert OUT.read_text().endswith("orange")


def test_a_mistake_leaves_out_that_one() -> None:
    """Each is named with its file and line. The other entry and the desktop go on."""
    good = '[[t]]\nsrc = "app.toml"\nout = "@current/good.toml"\n'
    for more, said in (
            ('src = "none"\nout = "@current/x"', "there's no template 'none'"),
            ('src = "app.toml"\nout = "/etc/x"', "home folder"),
            ('src = "app.toml"\nout = "@current/../state.json"', "home folder"),
            ('src = "app.toml"\nout = "~/.config/digitalis/state.json"', "Digitalis's own"),
            ('src = "app.toml"\nout = "@current/palette.json"', "Digitalis's own"),
            ('src = "app.toml"\nout = "~/a\\u0000"', "can't have the character"),
            ('src = 2026-01-01\nout = "@current/x"', "src has to name"),
            ('src = "../x"\nout = "@current/x"', "folder templates"),
            ('src = "app.toml"\nout = "@current/x"\nrelod = "watches"', "Did you mean reload?"),
            ('src = "app.toml"\nout = "@current/x"\napp = "x"\nreload = "SIGKILL"', "reload can be"),
            ('src = "app.toml"\nout = "@current/x"\nreload = "SIGUSR1"', "needs app"),
            ('src = "app.toml"\nout = "@current/x"\nreload = []', "list of strings"),
            ('src = "app.toml"\nout = "@current/x"\nwith = { a = "{{nope}}" }', "nope"),
            ('src = "app.toml"\nout = "~/.config/x/config"', "the word DIGITALIS")):
        put({"manifest.toml": f"{good}[[t]]\n{more}\n", "app.toml": "{{bg}}"})
        (dg.CURRENT / "good.toml").unlink(missing_ok=True)
        out = render()
        assert said in out and str(dg.OWN_MANIFEST) in out and (dg.CURRENT / "good.toml").exists(), (more, out)
        if "said" not in ("nope",) and "left out:" in out:
            assert "line 4" in out, out
        assert not (dg.HOME / ".config/x/config").exists() and not (dg.CURRENT / "x").exists()
    put({"manifest.toml": good + "[[t]\n", "app.toml": ""})
    assert "line 4" in render()
    put({"manifest.toml": good, "app.toml": "{{nope}}"})
    put({"manifest.toml": good, "app.toml": "# DIGITALIS\n\na = {{primry}}"})
    out = render()                                                   # the template's own place, and not the manifest's
    assert "unknown token 'primry'. Did you mean primary?" in out and "templates/app.toml, line 3" in out, out
    assert "+3 " in dg.additions()[0].command and "app.toml" in dg.additions()[0].command
    put({"manifest.toml": "[t]\nsrc = 1\n"})
    assert "[[t]]" in render()


def test_a_mistake_is_said_once() -> None:
    put({"manifest.toml": good_and_bad(), "app.toml": "{{bg}}"})
    assert "none" in render()
    with contextlib.redirect_stderr(io.StringIO()) as err:
        dg.render_all("green", apply=False, quiet=True)
    assert not err.getvalue()


def good_and_bad() -> str:
    return ENTRY + '[[t]]\nsrc = "none"\nout = "@current/x"\n'


def test_in_place_of_a_built_in_one() -> None:
    kitty = dg.HOME / ".config/kitty/kitty.conf"
    put({"kitty.conf": "# DIGITALIS mine {{primary}}\n"})
    assert not render() and kitty.read_text().startswith("# DIGITALIS mine #") and dg.replaced() == ["kitty.conf"]
    put({"kitty.conf": "{{nope}}"})                                 # broken: the built-in one is back
    assert "nope" in render() and "generated" in kitty.read_text()
    put({"manifest.toml": '[[t]]\nsrc = "k"\nout = "~/.config/kitty/kitty.conf"\n', "k": "# DIGITALIS by entry"})
    assert not render() and kitty.read_text() == "# DIGITALIS by entry" and dg.replaced() == ["~/.config/kitty/kitty.conf"]
    assert ("kitty", signal.SIGUSR1) not in dg.signals_of(dg.entries()[0])
    colour = "general {\n  col.active_border = {{error|hypr}}\n}\n"
    put({"hyprland-colors.conf": colour})                          # the keywords of a switch come from the same one
    ctx = dg.build_context(dg.load_palette(), "green")
    assert f"keyword general:col.active_border rgb({ctx['error'].lstrip('#')})" in dg.hypr_colour_keywords(ctx)
    put({})


def test_what_a_running_app_is_told() -> None:
    """The lists that were once kept by hand come out of the manifest."""
    found, _ = dg.entries()
    assert {s for e in found if dg.watched(e) for s in e.srcs} == {
        "waybar-colors.css", "waybar-style.css", "claude-theme.json", "qt6ct-colors.conf", "qt6ct.conf", "rhythmbox.css"}
    assert {s: e.app for e in found if dg.follows_live(e) for s in e.srcs} == {
        "ghostty": "ghostty", "ghostty-pace.css": "ghostty", "ghostty-trail.glsl": "ghostty", "kitty.conf": "kitty",
        "nvim-digitalis.lua": "nvim", "mako": "mako", "btop.theme": "btop", "cava": "cava", "claude-theme.json": "claude"}
    assert set(dg.themed_apps()) >= {"waybar", "kitty", "ghostty", "nvim", "cava", "btop", "terminator", "mako", "claude"}
    put({"manifest.toml": ENTRY + 'app = "a-name-of-20-letters"\nreload = "SIGHUP"\n[[t]]\nsrc = "app.toml"\nout = "@current/w"\napp = "w"\nreload = "watches"\n',
         "app.toml": "{{bg}}"})
    found, faults = dg.entries()
    assert not faults and ("a-name-of-20-le", signal.SIGHUP) in dg.signals_of(found) and "w" in dg.themed_apps()
    assert [e.out for e in found if e.own and dg.follows_live(e)] == ["@current/app.toml", "@current/w"]
    held: list = []
    dg.render_all("green", quiet=True, apply=False, held=held)
    assert dg.CURRENT / "w" in [out for out, _ in held] and OUT not in [out for out, _ in held]
    sent = []
    real, dg.signal_pids = dg.signal_pids, lambda pids, sig: sent.append((pids, sig))
    try:
        dg.reload_apps({a: [7] if a.startswith("a-name") else [] for a in dg.themed_apps()}, False)
    finally:
        dg.signal_pids = real
    assert ([7], signal.SIGHUP) in sent
    put({})


def test_a_try_in_another_home_only_writes() -> None:
    """A switch, a render and a step of the slider: the desktop beside them hears of none."""
    put({"manifest.toml": '[[t]]\nsrc = "x"\nout = "@current/x"\napp = "x"\nreload = ["touch", "x"]\n', "x": "{{primary}}"})
    heard = []
    names = ("elsewhere", "signal_pids", "interface_set", "tell", "run_commands", "hypr_ipc", "in_hyprland", "sh", "spawn")
    real = {n: getattr(dg, n) for n in names}
    for n in names:
        setattr(dg, n, lambda *a, n=n, **_k: heard.append((n, a)))
    dg.elsewhere = dg.in_hyprland = lambda: True
    try:
        with contextlib.redirect_stderr(io.StringIO()) as err:
            dg.cmd_theme(["green"])
            was = (dg.CURRENT / "x").read_text()
            dg.cmd_theme(["blue"])
            dg.cmd_render([])
            dg.cmd_theme(["preview", "200"])
        assert (dg.CURRENT / "x").read_text() != was and "only the files" in err.getvalue(), err.getvalue()
        loud = [h for h in heard if h[0] not in ("sh", "spawn") or {"makoctl", "pkill", "hyprctl", "dconf", "set"} & set(h[1])]
        assert not loud, loud
        assert (dg.HOME / ".icons").is_dir() or not dg.cursor_tool().available()
        themes = dg.HOME / ".local/share/themes"
        assert (themes / "Digitalis-blue").is_dir() or not (themes / "Digitalis-panels").is_dir(), [*themes.iterdir()]
    finally:
        for n, f in real.items():
            setattr(dg, n, f)
        put({})


def test_a_command() -> None:
    """It runs without a shell, for a time, and a failure is reported and kept for the doctor until it works."""
    log = root / "ran"
    py = sys.executable
    write = f"import os, sys; open({str(log)!r}, 'w').write(repr(sys.argv[1:])); sys.exit('{dg.WITHIN}' not in os.environ)"
    entry = f"{ENTRY}reload = {json.dumps([py, '-c', write, '$HOME; `id`', '~/x'])}\n"
    put({"manifest.toml": entry, "app.toml": ""})
    cmds = dg.commands_of(dg.entries()[0], {})
    assert len(cmds) == 1 and dg.run_command(cmds[0]) == ""
    assert log.read_text() == repr(["$HOME; `id`", f"{dg.HOME}/x"])
    os.environ[dg.WITHIN] = "1"                                   # one that runs `digitalis theme` doesn't start itself again
    try:
        assert not dg.commands_of(dg.entries()[0], {})
    finally:
        del os.environ[dg.WITHIN]
    put({"manifest.toml": entry + 'app = "nobody"\n', "app.toml": ""})
    assert not dg.commands_of(dg.entries()[0], {"nobody": []}) and dg.commands_of(dg.entries()[0], {"nobody": [1]})
    put({"manifest.toml": ENTRY + "reload = ['printf', '\\u0000']\n", "app.toml": ""})            # six characters, not a null
    assert dg.commands_of(dg.entries()[0], {}) == [("printf", "\\u0000")]
    assert "couldn't be started" in dg.run_command((str(root / "nothing"),))
    bad = (py, "-c", "import sys; sys.exit('no such socket')")
    with contextlib.redirect_stderr(io.StringIO()) as err:
        for t in dg.run_commands([bad]):
            t.join()
    assert "no such socket" in err.getvalue() and list(dg.failures().values()) == ["no such socket"]
    own = sys.modules["digitalis.own"]
    usual, own.COMMAND_S = own.COMMAND_S, 0.3
    child = root / "child"
    try:                                                          # what it has started goes with it
        said = dg.run_command((py, "-c", f"import subprocess, sys, time; p = subprocess.Popen(['/usr/bin/sleep', '60']); open({str(child)!r}, 'w').write(str(p.pid)); time.sleep(60)"))
    finally:
        own.COMMAND_S = usual
    assert "longer than" in said
    if child.exists():
        pid, end = int(child.read_text()), time.monotonic() + 2
        while not dg.gone(pid) and time.monotonic() < end:
            time.sleep(0.01)
        assert dg.gone(pid)
    put({})


def mako() -> dict[str, dict[str, str]]:
    """Return the rendered config of mako by its sections. A later line wins."""
    got: dict[str, dict[str, str]] = {"": {}}
    at = ""
    for line in (dg.HOME / ".config/mako/config").read_text().splitlines():
        if line.startswith("["):
            got[at := line] = {**got.get(line, {})}
        elif "=" in line and not line.startswith("#"):
            key, value = line.split("=", 1)
            got[at][key] = value
    return got


def test_notifications() -> None:
    local, ours = dg.MAKO_LOCAL, "[desktop-entry=digitalis]"
    render()
    assert mako()[""]["outer-margin"] == "40,0,0,0" and mako()[ours]["default-timeout"] == "2400" and mako()[ours]["ignore-timeout"] == "0"
    local.write_text("# mine\nanchor=bottom-left\ndefault-timeout=10000\n\n[app-name=Mail]\nborder-color={{warn}}\n")
    assert render() == ""
    got = mako()
    assert got[""]["anchor"] == "bottom-left" and got[""]["outer-margin"] == "0,0,10,0" and got[""]["default-timeout"] == "10000"
    # Digitalis's cards too, but a critical one still stays
    assert got[ours]["default-timeout"] == "10000" and got[ours]["ignore-timeout"] == "1"
    assert got["[desktop-entry=digitalis urgency=critical]"]["default-timeout"] == "0" == got["[desktop-entry=digitalis urgency=critical]"]["ignore-timeout"]
    assert list(got)[-1] == "[app-name=Mail]" and got["[app-name=Mail]"]["border-color"].startswith("#")
    for text, edge in (("anchor=bottom-center\nmargin=4,5,6\n", "0,0,6,0"), ("anchor=center\n", "0"), ("anchor=top-left\n", "40,0,0,0")):
        local.write_text(text)
        assert render() == "" and mako()[""]["outer-margin"] == edge
    if dg.have("mako"):
        for text, line in (("anchor=top-left\nanchor=nowhere\n", 2), ("a = b\n", 1), ("\n\n[nonsense=1]\n", 3)):
            local.write_text(text)
            said = render()
            assert f"{local}, line {line}" in said and mako()[""]["anchor"] == "top-right", said
    local.write_text("anchor={{nope}}\n")
    assert "nope" in render() and mako()[""]["anchor"] == "top-right"
    local.unlink()


def bar() -> dict:
    return dg.read_jsonc((dg.HOME / ".config/waybar/config.jsonc").read_text())


def marked() -> bool:
    return bar()["clock"]["format"].startswith(dg.CLOCK_MARK)


def test_the_bar() -> None:
    render()
    plain = (dg.HOME / ".config/waybar/config.jsonc").read_text()
    usual = bar()
    assert dg.bar_extra("Inter 13px") == 0.0
    dg.BAR_LOCAL.write_text('{\n  // seconds\n  "clock": {"time": "%H:%M:%S"},\n  "bluetooth": false,\n  "tray#more": false,\n  "battery": {"interval": 5},\n}\n')
    assert render() == ""
    got = bar()
    assert got["clock"]["interval"] == 1 and got["clock"]["format"] == dg.CLOCK_MARK + usual["clock"]["format"].replace("%H:%M", "%H:%M:%S")
    assert "%B" in got["clock"]["format-alt"] and "%S" in got["clock"]["format-alt"]
    assert "bluetooth" not in got["modules-right"] and got["battery"] == {**usual["battery"], "interval": 5} and got["group/more"]["modules"] == ["custom/more"]
    assert 10 < dg.bar_extra("Inter 13px") < 40
    dg.BAR_LOCAL.write_text('{"clock": {"date": "", "time": "%H:%M"}}')
    assert render() == "" and "{0:}" not in bar()["clock"]["format"] and bar()["clock"]["interval"] == 60
    assert dg.bar_extra("Inter 13px") < -30
    for text, said in (("{\n1", "line 2"), ('{"clok": {}}', "Did you mean clock?"), ('{\n\n"clock": {"time": "{0:%H}"}}', "line 3"), ('{"clock": {"time": "%Q"}}', "'%Q'"),
                       ('{"clock": 3}', "false to hide"), ("[]", "object"),
                       ('{"clock": {"\\ud83c": 1}}', "half of a character")):
        dg.BAR_LOCAL.write_text(text)
        assert said in (out := render()) and str(dg.BAR_LOCAL) in out and not marked(), (text, out)
    # ended twice with it: gone until the file changes
    dg.BAR_LOCAL.write_text('{"clock": {"time": "%H"}}')
    assert dg.hold_bar() and not dg.hold_bar()
    render()
    assert (dg.HOME / ".config/waybar/config.jsonc").read_text() == plain
    os.utime(dg.BAR_LOCAL, (time.time() + 5, time.time() + 5))
    render()
    assert marked()
    dg.BAR_LOCAL.unlink()
    assert not dg.hold_bar()
    put({"waybar-config.jsonc": "// DIGITALIS\n{ nonsense"})        # Waybar would end on it
    assert "waybar-config.jsonc" in render() and (dg.HOME / ".config/waybar/config.jsonc").read_text() == plain
    put({})


def test_readings_of_ones_own() -> None:
    dg.BAR_LOCAL.write_text(json.dumps({
        "custom/disk": {"after": "custom/system", "label": "DISK", "exec": "df -h --output=avail ~ | tail -n 1", "interval": 60},
        "custom/mail": {"exec": "~/bin/mail it's", "return-type": "json"},
        "custom/local": {"exec": "echo 1", "interval": 5, "after": "custom/disk"}, "battery": {"before": "bluetooth"}}))
    assert render() == ""
    got = bar()
    right, left = got["modules-right"], got["modules-left"]
    at = right.index("custom/system")
    assert right[at + 1:at + 5] == ["custom/disk", "custom/local-exec", "battery", "bluetooth"] and right.count("battery") == 1, right
    assert left[-2:] == ["custom/local", "custom/mail"], left              # and local.json is still read
    disk, mail = got["custom/disk"], got["custom/mail"]
    assert ">DISK</span> {}" in disk["format"] and disk["signal"] == dg.BAR_OWN and " once 'df -h" in disk["exec"] and disk["escape"], disk
    assert "{alt}" in mail["format"] and " stream " in mail["exec"] and "signal" not in mail and "after" not in disk, mail
    assert all(dg.is_own(got[n]) for n in ("custom/local", "custom/local-exec", "custom/disk", "custom/mail"))
    assert dg.bar_own_px() == 3 * dg.MODULE_PX and abs(dg.bar_extra("Inter 13px")) < 30
    style = (dg.HOME / ".config/waybar/style.css").read_text()
    assert "#custom-local.warn, #custom-disk.warn, #custom-mail.warn, #custom-local-exec.warn" in style and "#custom-disk:hover" in style
    for text, said in (('{"custom/x": {}}', "needs an exec"), ('{"disk": {}}', "custom/NAME"), ('{"custom/x": {"exec": 3}}', "exec of"),
                       ('{"battery": {"after": "custom/sistem"}}', "Did you mean custom/system?"), ('{"battery": {"after": "battery"}}', "another part"),
                       ('{"clock": {"after": "tray", "before": "tray"}}', "not both"), ('{"custom/x": {"exec": "a", "interval": 0}}', "above 0"),
                       ('{"custom/x": {"exec": "a", "interval": "5"}}', "above 0")):
        dg.BAR_LOCAL.write_text(text)
        assert said in (out := render()), (text, out)
    dg.BAR_LOCAL.write_text(json.dumps({"custom/a": {"exec": "nosuchprogram -x"}, "custom/b": {"exec": "~/bin/none"}, "custom/c": {"exec": "echo a | cat"},
                                        "custom/d": {"exec": "while :; do sleep 9; done"}, "custom/e": {"exec": "\"$HOME/x\" 1"}, "clock": {"time": "%H"}}))
    assert dg.not_there() == [("custom/a", "nosuchprogram"), ("custom/b", "~/bin/none")], dg.not_there()
    dg.BAR_LOCAL.write_text("[]")
    assert "in braces" in (out := render()) and dg.not_there() == [], out
    dg.BAR_LOCAL.unlink()
    dg.BAR_LOCAL.symlink_to("/nonexistent/bar.json")
    assert "/nonexistent/bar.json" in render()
    dg.BAR_LOCAL.unlink()
    render()
    assert "custom-disk" not in (dg.HOME / ".config/waybar/style.css").read_text() and dg.bar_own_px() == 0


def test_only_these_parts() -> None:
    dg.BAR_LOCAL.unlink(missing_ok=True)
    render()
    style = lambda: next(x for x in (dg.HOME / ".config/waybar/style.css").read_text().split("}") if "margin-left: 4px" in x)
    usual, lined = bar(), style()
    dg.BAR_LOCAL.write_text(json.dumps({"only": ["custom/ws*", "custom/media", "custom/net", "tray#more", "clock"], "clock": {"time": "%H"},
                                        "custom/disk": {"exec": "df"}, "custom/net": {"after": "clock"}}))
    assert render() == ""
    got = bar()
    assert got["modules-left"] == [n for n in usual["modules-left"] if n.startswith("custom/ws")] + ["custom/media", "custom/local", "custom/disk"], got
    assert got["modules-right"] == ["group/more", "clock", "custom/net"] and got["group/more"]["modules"] == ["tray#more"], got
    # a group whose first part is hidden still starts with the line
    assert "#custom-media," in style() and "#custom-media-prev" not in style() and "#custom-net," in style() and "#bluetooth" not in style()
    dg.BAR_LOCAL.write_text('{"custom/media-prev": false, "custom/claude": false}')
    assert render() == "" and "#custom-media-play," in style() and "#custom-ollama," in style() and "#bluetooth," in style()
    for text, said in (('{\n"only": ["clock",\n"batery"]}', "Did you mean battery?"), ('{\n\n"only": "clock"}', "a list of the parts"),
                       ('{\n\n"only": ["nothing*"]}', "isn't one"), ('{\n\n"only": null}', "a list")):
        dg.BAR_LOCAL.write_text(text)
        assert said in (out := render()) and "line 3" in out, (text, out)
        assert bar()["modules-right"] == (["clock"] if "batery" in text else usual["modules-right"])
    dg.BAR_LOCAL.unlink()
    assert render() == "" and style() == lined


def test_the_doctor_on_what_cant_be_read() -> None:
    dg.BAR_LOCAL.write_text('{\n"bluetooth": false\n"clock": {}}')
    (f,) = dg.additions()
    assert all(w in f.what for w in ("All of your", "line before", "digitalis bar restart")) and "+3 " in f.command, f
    dg.BAR_LOCAL.unlink()
    for text, said, line in (("x = 1\nclass Local(Panel:\n", "left out", 2), ("\nreturn 1\n", "outside function", 2), ('class Local(Panel):\n    word = "CPU"\n', "system", 2)):
        dg.LOCAL_PANEL.write_text(text)
        (f,) = dg.own_panel()
        assert said in f.what and "quick restart" in f.what and f"+{line} " in f.command and f in dg.examine()[0], f
    dg.LOCAL_PANEL.write_text('class Local(Panel):\n    word = "HOME"\n')
    assert dg.own_panel() == []
    note = dg.RUN / "own-panel.json"
    note.parent.mkdir(parents=True, exist_ok=True)
    for when, faults in ((dg.LOCAL_PANEL.stat().st_mtime_ns, 1), (1, 0)):          # of this file, and of an earlier one
        note.write_text(json.dumps({"file": when, "why": "NameError: name 'x' is not defined", "line": 7}))
        said = dg.own_panel()
        assert len(said) == faults and all("NameError" in f.what and "+7 " in f.command for f in said), said
    note.unlink()
    dg.LOCAL_PANEL.unlink()


def test_the_doctor_says_so() -> None:
    put({"manifest.toml": good_and_bad(), "app.toml": "", "btop.theme": "# DIGITALIS"})
    found = dg.additions()
    assert [f.id for f in found] == ["own"] and "+4 " in found[0].command and "none" in found[0].what, found
    assert "btop.theme" in dg.report([], [])
    put({})
    assert dg.additions() == []


def test_an_app_that_never_names_its_file() -> None:
    put({"manifest.toml": '[[t]]\nsrc = "x"\nout = "@current/x.toml"\napp = "someapp"\n', "x": ""})
    assert dg.unnamed() == []                                        # no folder of its own: nothing to go by
    conf = dg.CONF / "someapp/conf.d/main"
    conf.parent.mkdir(parents=True)
    conf.write_text("import other")
    assert len(dg.unnamed()) == 1 and "someapp may not read it" in dg.report([], [])
    conf.write_text('import "~/.config/digitalis/current/x.toml"')
    assert dg.unnamed() == []
    put({})


def test_the_guides_example() -> None:
    import re
    import tomllib
    template, entry = re.findall(r"```toml\n(.*?)```", (dg.REPO / "docs/guides/theme-an-app.md").read_text(), re.S)[:2]
    put({"manifest.toml": entry, "alacritty.toml": template})
    assert render() == ""
    got = tomllib.loads((dg.CURRENT / "alacritty.toml").read_text())["colors"]
    ghostty = dict(re.findall(r"^palette = (\d+)=(\S+)", (dg.HOME / ".config/ghostty/config").read_text(), re.M))
    mine = {str(c["index"]): c["color"] for c in got["indexed_colors"]}
    mine |= {str(i): c for i, c in enumerate([*got["normal"].values(), *got["bright"].values()])}
    assert mine == ghostty, {k for k in ghostty if mine.get(k) != ghostty[k]}      # the slots that the prompt uses
    put({})


def test_one_time_for_every_card() -> None:
    """How long one stays is in common/cards.py alone."""
    import re
    from common import cards
    assert not re.search(r"-timeout=[1-9]", (dg.TEMPLATES / "mako").read_text())
    repo = dg.REPO
    for f in [*(repo / "widgets").rglob("*.py"), *(repo / "lib").rglob("*.py")]:
        assert not re.search(r"""notify-send"[^)]*"-t", "\d""", f.read_text()), f
    assert cards.reading_time("a") == cards.OURS and cards.reading_time("a" * 999) == cards.LONGEST


if __name__ == "__main__":
    run(globals())
