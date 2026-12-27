"""Pictures of the bar's panels, for looking at them by eye (no test). usage:

    BOX_KEEP=DIR python3 tests/session/quick_shots.py MODE SCREEN [SCENE…]    (BOX_BRANCH=main: the panels as they are there)
MODE is a mode's id (orange, blue), SCREEN one of SCREENS, SCENE one of SCENES. DIR/say then holds a
PNG of each and heights.jsonl, a line for each with the card's size in logical pixels.
"""
import json
import shutil
import subprocess
import sys
import time

from _bar import POWER, SAY, supply
from _rig import PANEL, REPO, Path, Session, done, enter, running, until

PROGRAM = "widgets/quick/quick.py"
enter(__file__, 280, writable=(PROGRAM,), binds={POWER: "power"})
from PIL import Image, ImageChops  # noqa: E402

SCREENS = {"1366x768@1": (1366, 768, 1), "3840x2160@2": (3840, 2160, 2), "2560x1600@1.25": (2560, 1600, 1.25)}
QUIET = {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
HOUR = 3600


def iso(s: float) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime(time.time() + s))


def net(name: str, signal: int, secure: bool = True, used: bool = False) -> dict:
    return {"ssid": name, "signal": signal, "secure": secure, "used": used, "enterprise": False, "hex": name.encode().hex().upper()}


CLIPS = {k: {"name": n, "state": "ready", "used": i} for i, (k, n) in enumerate((("a", "Night drive"), ("b", "Harbour 1080p60"), ("c", "Dancer")))}
READS = {
    "drives": [],
    "network": {"on": True, "dev": "wlan0", "eth": "", "ip": "192.168.1.20", "saved": {net("Studio", 1)["hex"]: "x"},
                "nets": [net("Workshop", 84, used=True), net("Studio", 61), net("Guests", 40, secure=False), net("A network with quite a long name", 22)]},
    "bluetooth": {"adapter": True, "powered": True, "hci": None, "near": [{"mac": "33:33:33:33:33:33", "name": "Keyboard K2"}],
                  "devs": [{"mac": "11:11:11:11:11:11", "name": "Headphones", "connected": True, "battery": 71, "icon": "audio-headset"},
                           {"mac": "22:22:22:22:22:22", "name": "Travel mouse", "connected": False, "battery": None, "icon": "input-mouse"}]},
    "audio": {"out": [40.0, False], "in": [62.0, False], "sinks": [[1, "Speakers", "\U000f04c3", True], [2, "HDMI", "\U000f0379", False]],
              "sources": [[3, "Built-in microphone", "\U000f036c", True]], "apps": [[9, "Firefox", [80.0, False]]], "more": 0},
    "claude": {"at": time.time() - 200, "ok": True, "limits": [{"name": "WEEK", "pct": 67.0, "reset": iso(70 * HOUR)},
                                                               {"name": "5 HOURS", "pct": 82.0, "reset": iso(2.2 * HOUR), "active": True}]},
    "ollama": {"up": True, "loaded": [], "count": 5},
    "keyboard": {"device": "/dev/hidraw0", "writable": True, "layers": ["flow", "music"], "effect": "flow", "brightness": 80, "speed": 50},
    "profile": "balanced",
    "library": {"clips": {}, "models": {}, "reels": {}},
}


def say(**reads) -> None:
    now = {**READS, **reads}
    tmp = SAY / "quick.json.tmp"
    tmp.write_text(json.dumps(now))
    tmp.replace(SAY / "quick.json")


def battery(status: str, percent: int = 68, amps: float = 1.0) -> None:
    supply("ADP1", type="Mains", online=int(status != "Discharging"), uevent="")
    supply("BAT1", type="Battery", present=1, status=status, capacity=percent, charge_now=percent * 50000, charge_full=5000000,
           charge_full_design=5000000, current_now=int(amps * 1e6), voltage_now=15400000, uevent="")


def fresh() -> None:
    """The panels started anew: what the machine has (a battery) is looked at once."""
    was = running("quick.py")
    for pid in was:
        subprocess.run(["kill", str(pid)], check=False)
    until(lambda: not set(was) & set(running("quick.py")))
    s.dg_run("quick", "start")
    until(lambda: s.ready("quick"), 10)
    time.sleep(1.5)                                  # it builds the panels while nothing is asked of it


def state(**kv) -> None:
    f = Path.home() / ".config/digitalis/state.json"
    f.write_text(json.dumps({**json.loads(f.read_text()), **kv}))


def grab(to: Path) -> Image.Image:
    subprocess.run(["grim", "-o", PANEL, str(to)], check=False)
    return Image.open(to).convert("RGB")


def shoot(name: str, panel: str, press: tuple = (), full: bool = False) -> None:
    s.dg_run("quick", "close")
    time.sleep(0.5)
    off = grab(Path("/tmp/off.png"))
    s.dg_run("quick", panel)
    until(lambda: any("quick" in x for x in s.layers()), 5)
    time.sleep(0.9)
    for k in press:
        s.keys.press(k)
        time.sleep(0.25)
    on = grab(Path("/tmp/on.png"))
    bar = round(32 * scale)
    a, b = (im.crop((0, bar, *im.size)) for im in (off, on))
    if not press and (a.tobytes() == b.tobytes()):          # it was still being built
        return shoot(name, panel, press, full)
    where = ImageChops.difference(a, b).convert("L").point(lambda v: 255 if v > 24 else 0).getbbox()
    out = SAY / f"{name}-{mode}-{screen}.png"
    if where is None or full:
        on.save(out)
        return
    x0, y0, x1, y1 = where
    b.crop((max(0, x0 - 12), max(0, y0 - 6), x1 + 12, y1 + 12)).save(out)
    with open(SAY / "heights.jsonl", "a") as f:
        f.write(json.dumps({"scene": name, "mode": mode, "screen": screen, "w": round((x1 - x0) / scale), "h": round((y1 - y0) / scale)}) + "\n")


def no_battery() -> None:
    shutil.rmtree(SAY / "power" / "BAT1", ignore_errors=True)
    fresh()
    shoot("power-none", "power")
    battery("Discharging")
    fresh()


def video() -> None:
    say(library={**READS["library"], "clips": CLIPS})
    state(wall="feed", wall_feed={"clip": "a", "look": "glyph"}, wall_on=True)
    shoot("display-video", "display")
    say()
    state(wall="lidar", wall_on=False)       # or the scene's motion is in the next picture


def many() -> None:
    """More of everything than fits, with names of every kind."""
    long = ("Trip to the coast in the last warm week of the year, second cut (final) 2160p60", "🌊 שלום Привет 東京", "x", "&<b>")
    lib = {t: {f"{t}{i}": {"name": long[i] if i < 4 else f"Number {i}", "state": "ready", "used": i} for i in range(300)} for t in ("clips", "models")}
    reels = {f"r{i}": {"name": long[i % 4], "items": [{"kind": "scene", "scene": "lidar"}] * 40} for i in range(30)}
    say(library={**lib, "reels": reels})
    themes = Path.home() / ".config/digitalis/themes.json"
    was = themes.read_text() if themes.exists() else None
    themes.write_text(json.dumps({"saved": {f"colour-{i}-long"[:14]: {"hue": i * 27} for i in range(13)}}))
    state(wall="feed", wall_feed={"clip": "clips1", "look": "glyph"}, wall_on=True, mode="colour-3-long")
    shoot("display-many", "display")
    state(wall="reel", wall_reel={"name": "r29"})
    shoot("display-reel", "display")
    themes.unlink() if was is None else themes.write_text(was)
    say(library={"clips": {}, "models": {}, "reels": {}})
    state(wall="feed", wall_feed={}, mode=mode)
    shoot("display-empty", "display")
    say()
    state(wall="lidar", wall_on=False)


def screens() -> None:
    shoot("screens", "screens")
    s.plug("HDMI-A-9")
    shoot("screens-two", "screens")
    s.unplug("HDMI-A-9")


def playing() -> None:
    p = subprocess.Popen([sys.executable, str(REPO / "tests/session/_stand.py"), "Nobody - A song nobody wrote"], **QUIET)
    time.sleep(1)
    shoot("media-playing", "media")
    p.kill()
    p.wait()


SCENES = {
    "display": lambda: (state(wall="lidar", wall_on=True), shoot("display", "display"), state(wall_on=False)),
    "display-off": lambda: (state(wall="lidar", wall_on=False), shoot("display-off", "display")),
    "display-perf": lambda: (state(perf=True, fx="phosphor", wall_on=True), shoot("display-perf", "display"), state(perf=False, fx="off", wall_on=False)),
    "display-custom": lambda: (state(mode="custom"), shoot("display-custom", "display"), state(mode=mode)),
    "display-video": video,
    "display-many": many,
    "display-keys": lambda: (state(wall="lidar", wall_on=True), shoot("display-keys", "display", ("Tab",) * 17), state(wall_on=False)),
    "power": lambda: (battery("Discharging"), shoot("power", "power")),
    "power-low": lambda: (battery("Discharging", 9, 2.4), shoot("power-low", "power")),
    "power-charging": lambda: (battery("Charging", 68, 4.1), shoot("power-charging", "power")),
    "power-held": lambda: (battery("Not charging", 80, 0), shoot("power-held", "power")),
    "power-full": lambda: (battery("Full", 100, 0), shoot("power-full", "power")),
    "power-same": lambda: (battery("Discharging"), state(idle={"ac": "same", "lock": "never", "sleep": "1h"}), shoot("power-same", "power"), state(idle={})),
    "power-none": no_battery,
    "network": lambda: shoot("network", "network"),
    "network-none": lambda: (say(network={**READS["network"], "nets": [], "ip": ""}), shoot("network-none", "network"), say()),
    "network-hotel": lambda: (say(network={**READS["network"], "reach": "portal", "vpns": {"a": ["Office", True], "b": ["Home", False]}}),
                              shoot("network-hotel", "network"), say()),
    "bluetooth": lambda: shoot("bluetooth", "bluetooth"),
    "bluetooth-none": lambda: (say(bluetooth={**READS["bluetooth"], "devs": [], "near": []}), shoot("bluetooth-none", "bluetooth"), say()),
    "audio": lambda: shoot("audio", "audio"),
    "ai": lambda: shoot("ai", "ai"),
    "ai-loaded": lambda: (say(ollama={"up": True, "count": 5, "loaded": [{"name": "qwen3:35b", "size_vram": 21 << 30}]}), shoot("ai-loaded", "ai"), say()),
    "ai-ended": lambda: (say(claude={"at": time.time() - 4.2 * HOUR, "limits": [{"name": "WEEK", "pct": 67.0, "reset": iso(70 * HOUR)}, {
        "name": "5 HOURS", "pct": 82.0, "reset": iso(-HOUR)}]}, ollama={"up": False}), shoot("ai-ended", "ai"), say()),
    "ai-off": lambda: (say(claude={"ok": False, "off": True, "error": "off"}), shoot("ai-off", "ai"), say()),
    "ai-none": lambda: (say(claude={"ok": False, "error": "no reading yet"}), shoot("ai-none", "ai"), say()),
    "ai-many": lambda: (say(claude={"at": time.time() - 90, "limits": [
        {"name": n, "pct": p, "reset": iso(h * HOUR), "active": p == 100.0} for n, p, h in
        (("WEEK", 99.96, 70), ("5 HOURS", 100.0, 0.02), ("OPUS", 0.0, 70), ("A MODEL WITH A LONG NAME", 91.0, 700))]},
        ollama={"up": True, "count": 40, "loaded": [{"name": n, "size_vram": v} for n, v in
                (("hf.co/somebody/A-Very-Long-Model-Name-35B-Instruct-GGUF:Q4_K_M", 21 << 30), ("gemma4:31b", 0), ("small", 300 << 20))]}),
        shoot("ai-many", "ai"), say()),
    "lighting": lambda: shoot("lighting", "lighting"),
    "lighting-off": lambda: (say(keyboard={**READS["keyboard"], "layers": []}), shoot("lighting-off", "lighting"), say()),
    "lighting-locked": lambda: (say(keyboard={**READS["keyboard"], "writable": False}), shoot("lighting-locked", "lighting"), say()),
    "lighting-absent": lambda: (say(keyboard={"device": None, "layers": []}), shoot("lighting-absent", "lighting"), say()),
    "media": lambda: shoot("media", "media"),
    "media-playing": playing,
    "calendar": lambda: shoot("calendar", "calendar"),
    "system": lambda: shoot("system", "system"),
    "system-drives": lambda: (say(drives=[["Thesis", True], ["A very long name that somebody gave to a USB stick", True], ["31 GB Volume", False]]),
                              fresh(), shoot("system-drives", "system"), say(), fresh()),
    "screens": screens,
}

mode, screen = sys.argv[1:3]
(REPO / PROGRAM).write_text(f"import runpy\nrunpy.run_path({str(Path(__file__).with_name('_quick_stand.py'))!r}, run_name='__main__')\n")
w, h, scale = SCREENS[screen]
battery("Discharging")
say()
(Path.home() / ".claude").mkdir(exist_ok=True)
s = Session({"mode": mode, "wall_on": False, "kbd_on": True})
s.ask(f"keyword monitor {PANEL},{w}x{h}@60,0x0,{scale}")
# The panels remember a screen's size for up to 6 s, and hang off the edge of a smaller one.
time.sleep(7)
for scene in sys.argv[3:] or [*SCENES]:
    SCENES[scene]()
    print("shot", scene, time.strftime("%X"), flush=True)
print((s.dg / "quick.log").read_text()[-1500:])
done()
