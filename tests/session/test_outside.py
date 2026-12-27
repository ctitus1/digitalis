# long, covers: lib/digitalis/cli.py lib/digitalis/relay.py lib/digitalis/local_conf.py lib/digitalis/watch.py bin/dg
"""Commands from ssh and cron reach the desktop, a key that fails says why, and what keeps the desktop going comes back.

Also the one line in local.conf that would crash Hyprland.
"""
import json
import os
import signal
import subprocess
from pathlib import Path

from _rig import DG, Session, check, done, enter, running, said, until

enter(__file__)
s = Session()
HOME = Path.home()
check(f"the desktop is up (missing: {s.up(0)})", not s.up(0))


def outside(*args: str, **env: str) -> subprocess.CompletedProcess:
    """Run a command with what cron gives it."""
    return subprocess.run([DG, *args], capture_output=True, text=True, timeout=40, stdin=subprocess.DEVNULL,
                          env={"HOME": str(HOME), "PATH": "/usr/bin:/bin", **env})


def border() -> str:
    return s.json("getoption general:col.active_border")["custom"]


was = border()
r = outside("theme", "neon")
check(f"cron: theme neon recolours the borders too ({r.returncode} {r.stdout.strip()} {r.stderr.strip()})", (r.returncode, r.stdout) == (0, "blue\n") and until(lambda: border() != was, 3))
r = outside("gaps", "off")
check("  gaps off closes them", r.stdout == "off\n" and until(lambda: s.json("getoption general:gaps_out")["custom"].startswith("0 "), 3))
r = outside("quick", "audio")
check("  quick audio opens the panel", r.returncode == 0 and until(lambda: "digitalis-quick" in s.cards(), 5))
outside("quick", "close")
r = outside("fx", "crtt")
check(f"  a mistake comes back with its words and status ({r.stderr.strip()})", r.returncode == 2 and "Did you mean crt?" in r.stderr and not r.stdout)
r = outside("status")
check("  status is the desktop's", json.loads(r.stdout)["mode"] == "blue" and not r.stderr)
r = outside("doctor", "--json")
check("  the doctor sees the programs", len([p for p in json.loads(r.stdout)["programs"] if p["pid"]]) > 10)
r = subprocess.run(["sh", "-c", f"echo '{{}}' | env -i HOME={HOME} PATH=/usr/bin:/bin {DG} display apply"], capture_output=True, text=True, timeout=40)
check(f"  one that reads its input gets it ({r.returncode} {r.stderr.strip()})", "Traceback" not in r.stderr and r.returncode in (0, 1, 2))
check("  no second runtime folder, and nothing left in the first", not (HOME / ".cache/digitalis/run").exists() and not list(s.dg.parent.glob("digitalis-*")))


def shells() -> list[int]:
    """The shells in which the desktop runs a command for somebody outside."""
    ps = subprocess.run(["ps", "-eo", "pid,args"], capture_output=True, text=True).stdout.splitlines()
    return [int(line.split()[0]) for line in ps if line.split()[1] == "sh" and line.endswith("/run") and "/digitalis-" in line]


for sig in (signal.SIGHUP, signal.SIGKILL):
    p = subprocess.Popen([DG, "theme", "live"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                         env={"HOME": str(HOME), "PATH": "/usr/bin:/bin"})
    until(shells, 5)
    if sig == signal.SIGHUP:                         # the connection is cut
        p.send_signal(sig)
    else:                                            # the command is killed in the desktop
        os.kill(shells()[0], sig)
    check(f"{sig.name}: neither end waits for the other", until(lambda p=p: p.poll() is not None and not shells(), 5) and not list(s.dg.parent.glob("digitalis-*")))
    p.kill()
r = outside("quick", "audio", XDG_RUNTIME_DIR="/tmp")
check(f"no desktop: it says so ({r.stderr.strip()})", r.returncode == 1 and "No Digitalis desktop" in r.stderr)


def by_key(command: str) -> str:
    """Run a command as a key does, and return the card that comes."""
    before = len(said("notify"))
    s.ask(f"dispatch exec {command}")
    until(lambda: len(said("notify")) > before, 5)
    return said("notify")[before:].strip()


card = by_key(f"{DG} theme nenon")
check(f"a key with a mistake: {card!r}", "There's no mode called 'nenon'" in card and "Did you mean neon?" in card)
conf = HOME / ".config/digitalis"
conf.chmod(0o500)
card = by_key(f"{DG} gaps on")
check(f"a key when nothing can be saved: {card!r}", "Couldn't save or open a file" in card and "Permission denied" in card and card.count("Couldn't") == 1)
found = json.loads(s.dg_run("doctor", "--json").stdout)["findings"]
check("  the doctor has the repair", any(f["command"] == "chmod u+rwx ~/.config/digitalis" for f in found))
conf.chmod(0o700)

local, before = HOME / ".config/hypr/local.conf", len(said("notify"))
text = local.read_text()
local.write_text(f"{text}\nsource = ~/.config/hypr/local.conf\n")
check("a local.conf that names itself: Hyprland doesn't read it, and a card says so", until(lambda: "would crash Hyprland" in said("notify")[before:], 5) and s.compositor.poll() is None)
local.write_text(f"{text}\ninput:repeat_delay = 333\n")
check("  the next save counts again", until(lambda: s.json("getoption input:repeat_delay")["int"] == 333, 5))

GUARDS = (("digitalis", "bar"), ("digitalis", "idle", "watch"))
for words in GUARDS:                                 # each would start the other again
    os.kill(running(*words)[0], signal.SIGSTOP)
for words in GUARDS:
    os.kill(running(*words)[0], signal.SIGKILL)
check("the watch and the bar's supervisor are gone", until(lambda: not any(running(*words) for words in GUARDS), 3))
s.ask(f"dispatch exec {DG} gaps on")
check("  the next key brings the watch back", until(lambda: len(running(*GUARDS[1])) == 1, 5))
done()
