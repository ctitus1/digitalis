# long, covers: lib/digitalis/doctor.py lib/digitalis/services.py lib/digitalis/residents.py tools/dev
"""`digitalis doctor` on a desktop that is well, then with eleven faults made one after another. Each time it names that
one alone, and its command repairs it. In between, `tools/dev reload` loads the changed file."""
import fcntl
import json
import os
import re
import signal
import subprocess
import sys
import tomllib

from _rig import RESIDENTS, SAY, Path, Session, check, done, enter, fails, running, said, script, stand_in, until

WATCH, HUD = "lib/digitalis/watch.py", "widgets/hud/hud.py"
enter(__file__, 170, writable=(WATCH, HUD))
HOME, SHOWN = Path.home(), SAY / "doctor"
tree, conf = HOME / "digitalis", HOME / ".config"

# What a box lacks: the other links, dpkg's word on the packages, and the sound server.
for f in tomllib.loads((tree / "templates/manifest.toml").read_text())["file"]:
    path = Path(f["path"]).expanduser()
    if f["place"] == "linked" and not path.is_symlink():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.symlink_to(tree / f["to"])
script(SAY / "bin/dpkg-query", '#!/bin/sh\nshift 2\nfor p; do grep -qx "$p" /run/box/gone 2>/dev/null || echo "installed $p"; done\n')
script(SAY / "bin/sudo", '#!/bin/sh\necho "$*" >> /run/box/sudo\nrm /run/box/gone\n')
# The box's own copies of some files would be edits of the checkout, which the doctor mentions (tests/core/test_doctor.py).
script(SAY / "bin/git", "#!/bin/sh\nexit 1\n")
# Someone who opens the file at that line and puts it right.
script(SAY / "bin/nano", '#!/bin/sh\necho "$1" >> /run/box/nano\nfor f; do :; done\ncp "/run/box/right/$(basename "$f")" "$f"\n')
(SAY / "right").mkdir()
# One that died isn't started again while the test looks.
text, n = re.subn(r"(?m)^RESIDENT_SETTLED = [\d.]+", "RESIDENT_SETTLED = 1000.0", (tree / WATCH).read_text())
assert n == 1
(tree / WATCH).write_text(text)
os.utime(tree / HUD)
sound = [stand_in(name) for name in ("pipewire", "pipewire-pulse", "wireplumber")]
s = Session({"wall_on": True})
check(f"the desktop is up (missing: {s.up(0)})", not s.up(0))


def findings() -> list[dict]:
    r = s.dg_run("doctor", "--json")
    try:
        return json.loads(r.stdout)["findings"]
    except ValueError:
        return [{"id": "no JSON", "what": r.stderr, "command": "", "about": []}]


def well(what: str, seconds: float = 8) -> None:
    left: list[dict] = []

    def none_left() -> bool:
        left[:] = findings()
        return not left
    check(what, until(none_left, seconds)) or print(left)


def fault(name: str, id_: str, about: str, seconds: float = 6) -> str:
    """Return the command of the one finding there should be, once there is one."""
    found = until(findings, seconds) or [{"id": "", "what": "nothing found", "command": "", "about": []}]
    ok = [f["id"] for f in found] == [id_] and about in found[0]["about"]
    check(f"{name}: {found[0]['what'] if ok else found}", ok)
    r = s.dg_run("doctor")
    with open(SHOWN, "a") as f:
        f.write(f"── {name}: digitalis doctor\n{r.stdout}\n")
    told = r.returncode == 1 and r.stdout.startswith("One thing is wrong.") and found[0]["command"] in r.stdout
    check("  and as text, with exit status 1" + ("" if told else f": {r.returncode}, {r.stdout}"), told)
    return found[0]["command"]


def repair(command: str) -> str:
    r = subprocess.run(command, shell=True, capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL,
                       env=s.env() | {"PATH": f"{HOME}/.local/bin:{os.environ['PATH']}"})
    check(f"  {command}{'' if not r.returncode else f': {r.returncode} {r.stdout} {r.stderr}'}", r.returncode == 0)
    return r.stdout


def pid(name: str) -> int:
    return running(*RESIDENTS[name])[0]


well("it is well")
r = s.dg_run("doctor")
SHOWN.write_text(f"── well: digitalis doctor\n{r.stdout}\n")
check(f"which it says in one line: {r.stdout.strip()}", r.returncode == 0 and len(r.stdout.splitlines()) == 1)

os.kill(pid("overview"), signal.SIGKILL)
repair(fault("a dead widget", "missing", "overview"))
well("  the overview is back")

# Two at once, as an older version could leave them: the first one's lock file is gone.
for f in ("modal.lock", "modal.pid"):
    (s.dg / f).unlink()
with open(s.dg / "modal.lock", "w") as lock:
    fcntl.flock(lock, fcntl.LOCK_EX)
    second = subprocess.Popen([sys.executable, tree / "widgets/common/modal.py", "watch"], env=s.env(), pass_fds=(lock.fileno(),), start_new_session=True)
check("  a second keyboard watcher is up", until(lambda: s.ready("modal"), 5))
repair(fault("two of one", "double", "modal"))
second.wait()
check("  both have ended, and one is new", len(running(*RESIDENTS["modal"])) == 1 and pid("modal") != second.pid)
well("  there is one again")

os.kill(pid("hud"), signal.SIGSTOP)
repair(fault("a frozen widget", "frozen", "hud"))
well("  the console answers again")

os.utime(tree / HUD)
was = {n: pid(n) for n in ("hud", "overview")}
out = repair(fault("old code", "old", "hud"))
check(f"  it says so ({out.strip()}), and nothing else was restarted", "hud" in out and pid("hud") != was["hud"] and pid("overview") == was["overview"])
well("  the console runs the new code")

# As an update from 0.3.1 finds it: `zones off` had ended the program, and the clipboard keeper is new.
s.dg_run("zones", "off")
s.dg_run("zones", "stop")
os.kill(pid("clip"), signal.SIGKILL)
out = repair(f"{tree}/tools/dev reload")
check(f"  zones and the clipboard keeper run ({out.strip()})", "Restarted clip, zones." in out and pid("zones") and pid("clip") and not (s.dg / "zones.off").exists())
well("  after an update everything runs that a login would start")
s.dg_run("zones", "on")

state = conf / "digitalis/state.json"
(SAY / "right/state.json").write_text(state.read_text())
state.write_text(state.read_text().replace(",", "", 1))
repair(fault("broken settings", "settings", "state.json"))
check(f"  opened where the comma is missing ({said('nano').strip()})", re.fullmatch(r"\+[23],\d+", said("nano").strip()))
well("  the settings are read")

(conf / "hypr/hyprlock.conf").unlink()
repair(fault("a missing link", "links", "~/.config/hypr/hyprlock.conf"))
well("  the link is there")

(SAY / "gone").write_text("wl-clipboard\n")
repair(fault("a missing package", "packages", "wl-clipboard"))
check(f"  asked for: sudo {said('sudo').strip()}", said("sudo") == "apt install wl-clipboard\n")
well("  the package is there")

(s.dg / "snap.off").touch()                          # stopped on purpose, but not in a way that let it tidy up
os.kill(pid("snap"), signal.SIGKILL)
repair(fault("a stale socket", "leftover", "snap.sock"))
well("  the socket is gone")
r = s.dg_run("doctor")
check(f"  and it says who is away: {r.stdout.splitlines()[-1]}", r.stdout.endswith("Stopped on purpose: the capture toolbar.\n"))
s.dg_run("shot", "start")

local = conf / "hypr/local.conf"
(SAY / "right/local.conf").write_text(local.read_text())
local.write_text(local.read_text() + "general {\n  gaps_inn = 4\n}\n")
wrong = next(n for n, line in enumerate(local.read_text().splitlines(), 1) if "gaps_inn" in line)
(SAY / "nano").unlink()
repair(fault("a line Hyprland rejects", "hyprland", "~/.config/hypr/local.conf"))
check("  one mistake is one", "objects to a line" in said("doctor"))
check(f"  opened at that line ({said('nano').strip()})", said("nano").strip() == f"+{wrong}")
well("  Hyprland has read it again")

(conf / "digitalis/current/palette.json").unlink()
repair(fault("no palette", "colours", "palette.json"))
well("  the colours are written")

for p in sound:
    p.kill()
    p.wait()
repair(fault("no sound server", "sound", "pipewire"))
check("  systemd was asked", "--user restart pipewire pipewire-pulse wireplumber" in said("systemctl"))
sound = [stand_in(name) for name in ("pipewire", "pipewire-pulse", "wireplumber")]
well("  the sound is back")

s.dg_run("theme", "iridium")
well("well in IRIDIUM too", 10)
if fails:
    print(said("doctor"))
done()
