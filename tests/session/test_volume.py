# long, covers: lib/digitalis/bar_modules.py widgets/common/tabs.py widgets/osd/ templates/waybar-config.jsonc config/hypr/scripts/hwkeys.sh
"""The bar's VOL is right whenever PipeWire starts, and after it was away. MIC shows only while a program listens.

A microphone that takes over from a muted one is muted too, and a card says so.

The box has a PipeWire of its own, with one output that leads nowhere.
"""
import json
import shutil
import subprocess
import sys
import time

from _rig import Path, Session, check, done, enter, running, skip, until

if missing := [x for x in ("pipewire", "pipewire-pulse", "wireplumber", "wpctl", "pw-cli") if shutil.which(x) is None]:
    skip(f"no {missing[0]}")
enter(__file__, 160)
sys.path.insert(0, str(Path.home() / "digitalis/widgets"))
from common.tabs import BarSpace  # noqa: E402

QUIET = {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
SINK = "{ factory.name=support.null-audio-sink node.name=nowhere media.class=Audio/Sink object.linger=true audio.position=[FL FR] }"
MIC = SINK.replace("nowhere", "somewhere").replace("Audio/Sink", "Audio/Source/Virtual")
space = BarSpace()


def run(*cmd: str) -> bool:
    """It ran and said yes.

    (Now and then one of PipeWire's tools waits for ever here: asked again.)
    """
    try:
        return subprocess.run(cmd, **QUIET, timeout=2).returncode == 0
    except subprocess.TimeoutExpired:
        return False


def sound() -> list[subprocess.Popen]:
    started = []
    for cmd, there in ((["pipewire"], ["pw-cli", "info", "0"]), (["wireplumber", "-p", "policy"], ["wpctl", "status"])):
        started.append(subprocess.Popen(cmd, **QUIET))
        until(lambda there=there: run(*there), 5)
    started.append(subprocess.Popen(["pipewire-pulse"], **QUIET))
    run("pw-cli", "create-node", "adapter", SINK)
    return started


def shows(want: str, what: str, value: str, seconds: float = 8.0) -> bool:
    """The output set to that, and the bar says so.

    (Set again while it doesn't: WirePlumber gives a new output its first volume when it likes.)
    """
    return until(lambda: run("wpctl", what, "@DEFAULT_AUDIO_SINK@", value) and until(lambda: vol() == want, 1.5, 0.1), seconds)


def reading(word: str) -> str | None:
    bars = space.bars()
    return next((t for _x, _w, t in (bars[0][3] if bars else ()) if t.startswith(word)), None)


def vol() -> str | None:
    return reading("VOL")


def node(name: str) -> str:
    """Return the ID of a node, or "" while there is none."""
    try:
        said = subprocess.run(["pw-dump", "--no-colors"], capture_output=True, text=True, timeout=2).stdout
        return next((str(o["id"]) for o in json.loads(said) if ((o.get("info") or {}).get("props") or {}).get("node.name") == name), "")
    except (subprocess.TimeoutExpired, ValueError):
        return ""


def listen(*how: str) -> subprocess.Popen:
    return subprocess.Popen(["pw-record", *how, "/dev/null"], **QUIET)


s = Session()
until(lambda: space.bars(), 5)
check(f"without PipeWire there is no volume to show: {vol()}", vol() is None)
bar, on = running("waybar"), sound()
check("PipeWire comes after the bar", shows("VOL 40%", "set-volume", "0.40"))
check("muted", shows("VOL muted", "set-mute", "1"))
check("and not", shows("VOL 40%", "set-mute", "0"))
check("past 100 %", shows("VOL 120%", "set-volume", "1.20"))
run("pw-cli", "create-node", "adapter", MIC)
somewhere = until(lambda: node("somewhere"), 8)
player = listen("-P", "{ stream.capture.sink = true }")
time.sleep(1.5)
check("what records the speakers is no listener", reading("MIC") is None)
player.kill()
player.wait()
mic = listen("--target", "somewhere")
check("a program listens to the microphone", until(lambda: reading("MIC") == "MIC live", 6))
check("which is muted", until(lambda: run("wpctl", "set-mute", somewhere, "1") and until(lambda: reading("MIC") == "MIC muted", 1.5), 8))
check("and not", until(lambda: run("wpctl", "set-mute", somewhere, "0") and until(lambda: reading("MIC") == "MIC live", 1.5), 8))
mic.kill()
mic.wait()
check("MIC goes with the program", until(lambda: reading("MIC") is None, 8))
for name in ("first", "headset"):
    run("pw-cli", "create-node", "adapter", MIC.replace("somewhere", name).replace("/Virtual", ""))
    until(lambda name=name: node(name), 8)


def level() -> str:
    try:
        return subprocess.run(["wpctl", "get-volume", "@DEFAULT_AUDIO_SOURCE@"], capture_output=True, text=True, timeout=2).stdout
    except subprocess.TimeoutExpired:
        return ""


def default(name: str) -> bool:
    """Make a microphone the default, and return whether it is muted a moment later."""
    run("wpctl", "set-default", node(name))
    said = lambda: subprocess.run(["pw-metadata", "0", "default.audio.source"], capture_output=True, text=True, timeout=2).stdout
    check(f"{name} is the default", until(lambda: f'"{name}"' in said(), 8))
    return bool(until(lambda: "MUTED" in level(), 2))


check("a live one after a live one stays live", not default("first") and not default("headset") and not default("first"))
until(lambda: "digitalis-osd" not in s.cards(), 5)
run("wpctl", "set-mute", node("first"), "1")
until(lambda: "MUTED" in level(), 5)
time.sleep(0.5)
check("a mute by itself shows no second card", "digitalis-osd" not in s.cards())
check("the headset takes over, and is muted too", default("headset"))
check("a card says it", until(lambda: "digitalis-osd" in s.cards(), 3))
run("wpctl", "set-mute", node("headset"), "0")
time.sleep(0.5)
check("unmuted by hand, it stays live", "MUTED" not in level())
for p in reversed(on):
    p.kill()
    p.wait()
on = sound()
check("PipeWire has gone and come back", shows("VOL 65%", "set-volume", "0.65"))
check("and the next change", shows("VOL 70%", "set-volume", "0.70"))
check("in the same bar", running("waybar") == bar)
run("pw-cli", "create-node", "adapter", MIC)
mic = listen("--target", "somewhere")
check("a microphone that somebody listens to, there too", until(lambda: reading("MIC") == "MIC live", 8))
mic.kill()
mic.wait()
for p in reversed(on):
    p.kill()
done()
