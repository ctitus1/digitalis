"""The programs at login: which start, under what name systemd has them, and the switch."""
from __future__ import annotations

import os
import subprocess
from pathlib import Path

from _sandbox import digitalis, run, sandbox

root = sandbox()
os.environ["XDG_CONFIG_DIRS"] = str(root / "etc")
os.environ["XDG_CURRENT_DESKTOP"] = "Hyprland"
dg = digitalis()
GENERATOR = Path("/usr/lib/systemd/user-generators/systemd-xdg-autostart-generator")
OWN, ETC = root / "home/.config/autostart", root / "etc/autostart"
for name in ("app", "env", "sh", "nm-applet", "dunst"):
    (root / "bin" / name).write_text("#!/bin/sh\n")
    (root / "bin" / name).chmod(0o755)


def put(folder: Path, name: str, **keys: str) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    f = folder / f"{name}.desktop"
    f.write_text("[Desktop Entry]\nType=Application\n" + "".join(f"{k.replace('_', '-')}={v}\n" for k, v in {"Name": name, "Exec": "app", **keys}.items())
                 + "\n[Desktop Action New]\nName=New\nExec=app --new\n")
    return f


def start() -> dict[str, bool]:
    return {e.id: not e.why and not e.off for e in dg.login_programs()}


def test_what_starts() -> None:
    put(OWN, "plain")
    put(OWN, "off-in-gnome", X_GNOME_Autostart_enabled="false")
    put(OWN, "hidden", Hidden="true")
    put(OWN, "gnome-only", OnlyShowIn="GNOME;Unity;")
    put(OWN, "here-too", OnlyShowIn="GNOME;Hyprland;")
    put(OWN, "not-here", NotShowIn="Hyprland;")
    put(OWN, "gone", TryExec="nowhere")
    put(OWN, "gone2", Exec="nowhere --now")
    put(OWN, "by-hand", Exec="env A=b sh /home/x/thing")
    put(OWN, "again", Exec="dunst")
    put(OWN, "ünï.cödé app_1")
    put(ETC, "nm-applet", Exec="nm-applet")
    put(ETC, "part", NoDisplay="true")
    put(ETC, "masked")
    put(OWN, "masked", Hidden="true")
    (OWN / "torn.desktop").write_bytes(b"\xff\xfe[Desktop")
    assert {k for k, v in start().items() if v} == {"plain", "here-too", "by-hand", "ünï.cödé app_1", "part"}, start()
    conf = root / "home/.config/hypr/local.conf"
    conf.parent.mkdir(exist_ok=True)
    conf.write_text("exec-once = [workspace 2 silent] /usr/bin/app --tray\n")
    assert not start()["plain"], "local.conf starts it already"
    conf.unlink()


def test_systemd_has_them_under_these_names() -> None:
    """Its generator makes a service of each that starts, by the name that `digitalis session` asks for."""
    if not GENERATOR.exists():
        return
    out = [root / "gen" / d for d in ("normal", "early", "late")]
    for d in out:
        d.mkdir(parents=True)
    subprocess.run([GENERATOR, *out], check=True, capture_output=True)
    made = {f.name for f in out[2].iterdir()}
    for e in dg.login_programs():
        assert e.why or e.off or e.service in made, (e.service, made)


def test_the_switch() -> None:
    f = put(OWN, "plain")
    before = f.read_text()
    dg.cmd_autostart(["off", "plain"])
    assert not start()["plain"] and "[Desktop Action New]" in f.read_text()
    dg.cmd_autostart(["on", "plain"])
    assert start()["plain"] and f.read_text() == before
    # one of the system's: a copy switches it off, and goes when it's on again
    dg.cmd_autostart(["off", "part"])
    assert (OWN / "part.desktop").exists() and not start()["part"] and not next(e for e in dg.login_programs() if e.id == "part").listed
    dg.cmd_autostart(["toggle", "part"])
    assert not (OWN / "part.desktop").exists() and start()["part"]
    # a link to the app's own file: that one stays as it is
    theirs = put(root / "opt", "linked")
    (OWN / "linked.desktop").symlink_to(theirs)
    was = theirs.read_text()
    dg.cmd_autostart(["off", "linked"])
    assert theirs.read_text() == was and not start()["linked"]
    # an installed app
    put(root / "home/.local/share/applications", "org.example.Mail", Name="Mail")
    dg.cmd_autostart(["on", "mail"])
    assert start()["org.example.Mail"]
    # two of one name, as a package and as a Flatpak: the menu's switch names the file
    put(OWN, "chat", Name="Chat")
    put(OWN, "org.example.Chat", Name="chat")
    dg.cmd_autostart(["toggle", "chat"])
    assert not start()["chat"] and start()["org.example.Chat"]


def test_what_the_services_get() -> None:
    os.environ["ODD"], os.environ["LINES2"] = 'a "b" 100% \\x', "a\nb"
    text = dg.drop_in()
    assert 'Environment="ODD=a \\"b\\" 100%% \\\\x"\n' in text and "LINES2" not in text and '"PWD=' not in text, text


def test_a_new_one_is_said_once() -> None:
    dg.notes.clear()
    some = [e for e in dg.login_programs() if e.id in ("plain", "here-too")]
    dg.tell_new(some[:1])
    dg.tell_new(some[:1])
    dg.tell_new(some)
    dg.tell_new(some)
    assert dg.notes == ["These start at login", "New at login"], dg.notes


run(globals())
