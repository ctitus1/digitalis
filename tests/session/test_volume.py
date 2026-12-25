# long, covers: lib/digitalis/bar_modules.py widgets/osd/ templates/waybar-config.jsonc config/hypr/scripts/hwkeys.sh
"""The bar's VOL is right whenever PipeWire starts, and after it was away.

The box has a PipeWire of its own, with one output that leads nowhere.
"""
import shutil
import subprocess
import sys

from _rig import Path, Session, check, done, enter, running, skip, until

if missing := [x for x in ("pipewire", "pipewire-pulse", "wireplumber", "wpctl", "pw-cli") if shutil.which(x) is None]:
    skip(f"no {missing[0]}")
enter(__file__, 90)
sys.path.insert(0, str(Path.home() / "digitalis/widgets"))
from common.tabs import BarSpace  # noqa: E402

QUIET = {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
SINK = "{ factory.name=support.null-audio-sink node.name=nowhere media.class=Audio/Sink object.linger=true audio.position=[FL FR] }"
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


def vol() -> str | None:
    bars = space.bars()
    return next((t for _x, _w, t in (bars[0][3] if bars else ()) if t.startswith("VOL")), None)


s = Session()
until(lambda: space.bars(), 5)
check(f"without PipeWire there is no volume to show: {vol()}", vol() is None)
bar, on = running("waybar"), sound()
check("PipeWire comes after the bar", shows("VOL 40%", "set-volume", "0.40"))
check("muted", shows("VOL muted", "set-mute", "1"))
check("and not", shows("VOL 40%", "set-mute", "0"))
check("past 100 %", shows("VOL 120%", "set-volume", "1.20"))
for p in reversed(on):
    p.kill()
    p.wait()
on = sound()
check("PipeWire has gone and come back", shows("VOL 65%", "set-volume", "0.65"))
check("and the next change", shows("VOL 70%", "set-volume", "0.70"))
check("in the same bar", running("waybar") == bar)
for p in reversed(on):
    p.kill()
done()
