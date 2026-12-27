"""Pictures of the widgets in the sealed session, with made-up readings.

`tools/dev shot` runs this.

    BOX_KEEP=DIR python3 tests/session/shot.py '{"what": ["quick:network"], "state": {"mode": "sodium"}, "screen": "1920x1080@1"}'

DIR/say then holds NAME.png for each, and what there is to say of them in notes. Nothing of this machine's gets in: not its name, its networks,
its devices or its music. The load, the memory and the processor's model are the exception, as the
kernel reports them.
"""
import http.server
import io
import json
import os
import re
import subprocess
import sys
import threading
import time
import tomllib
from pathlib import Path

import _rig
from _bar import READS, Bar, enter_bar
from _rig import SAY, until
from PIL import Image, ImageChops

NETWORKS = (("*", "Harbour", 82, "WPA2"), ("", "Lighthouse 5G", 64, "WPA3"), ("", "Ferry guest", 41, ""), ("", "Workshop", 28, "WPA2"))
DEVICES = {"02:00:00:00:00:01": ("Headphones", "audio-headphones", True, 74), "02:00:00:00:00:02": ("Trackball", "input-mouse", False, 0)}
SONG = "Paper Harbour - Slow Lantern"
COPIED = ("https://ubuntu.com/download", "Return the book on Friday", "git log --oneline -20")
MODELS = [{"name": name, "size": gib << 30, "size_vram": gib << 30, "expires_at": "2099-01-01T00:00:00Z", "details": {}}
          for name, gib in (("qwen3:8b", 6), ("gemma3:12b", 9), ("nomic-embed-text:latest", 1))]
WINDOWS = ("org.gnome.TextEditor", "org.gnome.Calculator", "org.gnome.Nautilus")
NEED_WINDOWS = ("overview", "win")               # these show the windows that are open
LIMITS = (("WEEK", READS["week"], 3 * 86400), ("5 HOURS", 18.0, 2 * 3600))
STILL = 5                                       # equal pictures in a row that count as settled
APART = 0.1                                     # seconds between them
NOTICES = {"normal": ("Paper Harbour is ready", "The recording is in Videos.", "Capture"),
           "critical": ("Battery at 5%", "Save your work and plug in now.", "Battery")}
DIFFERENT = 14                                  # of 255: more than the dimming behind a card


def nmcli() -> str:
    """Return a stand-in for nmcli that knows NETWORKS.

    The address is from the range kept for documentation.
    """
    rows = "\n".join(f"{used}:{name}:{signal}:{lock}:{name.encode().hex()}" for used, name, signal, lock in NETWORKS)
    return f"""#!/bin/sh
case "$*" in
    *"WIFI,"*) echo enabled:enabled:full ;;
    *DEVICE,TYPE,STATE*) echo wlan0:wifi:connected ;;
    *IP4.ADDRESS*) echo 192.0.2.17/24 ;;
    *GENERAL.CONNECTION*) echo {NETWORKS[0][1]} ;;
    *IN-USE*) cat <<'END'
{rows}
END
esac
"""


def bluetoothctl() -> str:
    """Return a stand-in for bluetoothctl that knows DEVICES."""
    names = "\n".join(f"Device {mac} {name}" for mac, (name, *_) in DEVICES.items())
    infos = "\n".join(f"""    "info {mac}") printf 'Icon: {icon}\\nConnected: {"yes" if on else "no"}\\n{f"Battery Percentage: 0x00 ({level})" if on else ""}\\n' ;;"""
                      for mac, (_name, icon, on, level) in DEVICES.items())
    return f"""#!/bin/sh
case "$*" in
    show) printf 'Controller 02:00:00:00:00:00 box\\nPowered: yes\\n' ;;
{infos}
    devices*) cat <<'END'
{names}
END
esac
"""


STUBS = {"nmcli": nmcli(), "bluetoothctl": bluetoothctl(), "ollama": "#!/bin/sh\n", "claude": "#!/bin/sh\nexit 1\n",
         "powerprofilesctl": "#!/bin/sh\necho balanced\n"}


class Ollama(http.server.BaseHTTPRequestHandler):
    """An Ollama with the first of MODELS loaded."""

    def do_GET(self) -> None:
        body = json.dumps({"models": MODELS if self.path.endswith("tags") else MODELS[:1]}).encode()
        self.send_response(200)
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_args) -> None: ...


def feed(bar: Bar) -> None:
    """Give the widgets something to show."""
    bar.sound()
    bar.player(SONG)
    threading.Thread(target=http.server.HTTPServer(("127.0.0.1", 11434), Ollama).serve_forever, daemon=True).start()
    from common import claudeuse
    now = time.time()
    claudeuse.store([{"name": name, "pct": pct, "reset": claudeuse.iso(now + s)} for name, pct, s in LIMITS], "usage", now)


def grim(area: tuple | None = None):
    """Return the screen, or an area of it, as an image."""
    raw = subprocess.run(["grim", "-t", "ppm", "-"], capture_output=True, check=True).stdout
    return Image.open(io.BytesIO(raw)).convert("RGB").crop(area)


def changed(before, after):
    """Return the box round everything that differs, or None."""
    r, g, b = ImageChops.difference(before, after).split()
    return ImageChops.lighter(ImageChops.lighter(r, g), b).point(lambda v: 255 * (v > DIFFERENT)).getbbox()


def settled(area: tuple, most: float = 3):
    """Return an area of the screen once it stands still.

    A clock or a wallpaper never does: it is taken after so many seconds.
    """
    last, still = grim(area), 0

    def same() -> bool:
        nonlocal last, still
        now = grim(area)
        still = 0 if changed(last, now) else still + 1
        last = now
        return still >= STILL
    until(same, most, APART)
    return last


def note(line: str) -> None:
    with open(SAY / "notes", "a") as f:
        f.write(line + "\n")


def plain(text: str) -> str:
    """Return a label of the bar without its invisible marks, each as a space."""
    return text.replace("\u200b", " ").replace("\u2064", " ").replace("\u2063", " ")


def own_readings(bar: Bar) -> str:
    """Return what became of the readings that the person added, wherever they stand, or ""."""
    from common.panels import OWN_MARK
    shown = [w[0] for *_, t in bar.texts() if t.startswith(OWN_MARK) and (w := plain(t).split())]
    named = [str(module.get("label") or name) for name, module in _rig.own_bar().items()]
    away = [n for n in named if n.split()[0] not in shown]
    if not shown and not away:
        return ""
    why = "gave way" if "own" in bar.fit().get("out", ()) else "shows nothing"
    return ". Yours: " + ", ".join([*shown, *(f"{n} {why}" for n in away)])


def readings(bar: Bar) -> list[str]:
    """Return the first word of each reading on the bar's right side, and of each system figure."""
    frame = bar.frame()
    texts = " ".join(t for *_, t in frame[3]) if frame else ""
    return [w for w in plain(texts).split() if re.fullmatch(r"[A-Z]{2,}(-[A-Z0-9]+)*", w)]


def shoot_bar(bar: Bar, name: str, size: tuple[int, int], scale: float, hover: str = "") -> bool:
    """Save a picture of the settled bar, or of the bar with what opens as the pointer rests on `hover`."""
    width, strip = size[0], int(32 * scale)
    fits = bar.fitted(width / scale)
    gone = [s.word if s.word.isascii() and s.word else s.key for k in bar.fit().get("out", ()) if k != "own" for s in tabs().READINGS if s.key == k]
    note(f"{width / scale:.0f} px: {' '.join(readings(bar))}" + (f". Gone: {', '.join(gone)}" if gone else ". Nothing has given way") + own_readings(bar)
         + ("" if fits else f". IT NEVER SETTLED: {bar.unrest}"))
    if not hover:
        settled((0, 0, width, strip)).save(SAY / f"{name}.png")
        return fits
    at = next(((x + w * (plain(t).upper().index(hover.upper()) + 1) / len(t)) for x, w, t in bar.texts()
               if hover.upper() in plain(t).upper().split()), None)
    if at is None:
        note(f"{hover} isn't on this bar.")
        return False
    before = grim()
    mouse = _rig.Pointer()                              # the panels hear a mouse, and not movecursor
    mouse.move(int(at), 14)
    opened = until(lambda: "digitalis-quick" in bar.cards(), 4)
    note(f"{hover} opens {'a panel' if opened else 'nothing'}.")
    after = settled((0, 0, *size))
    box = changed(before.crop((0, strip, *size)), after.crop((0, strip, *size)))
    after.crop((0, 0, width, min(size[1], strip + box[3] + strip) if box else strip)).save(SAY / f"{name}.png")
    mouse.move(int(size[0] / scale / 2), int(size[1] / scale - 5))
    until(lambda: "digitalis-quick" not in bar.cards(), 3)
    return bool(opened)


def watch_cards(titles: list[str], sent: dict[str, float], went: dict[str, float], seconds: float) -> None:
    """Write down when each notification goes, for so many seconds."""
    there, end = set(), time.monotonic() + seconds
    while time.monotonic() < end and len(went) < len(titles):
        said, now = subprocess.run(["makoctl", "list"], capture_output=True, text=True).stdout, time.monotonic()
        for title in titles:
            if f": {title}\n" in said + "\n":
                there.add(title)
            elif title in there and title not in went:
                went[title] = now - sent[title]
        time.sleep(0.05)


def shoot_notice(bar: Bar, name: str, size: tuple[int, int], urgency: str, stay: float = 0) -> bool:
    """Save a picture of the whole screen with a card of Digitalis's and one of another program.

    stay: Wait so many seconds for them to go, and say how long each was there.
    """
    from digitalis.proc import notify
    title, body, subject = NOTICES[urgency]
    other, went = "Another program", {}
    sent = dict.fromkeys((title, other), time.monotonic())
    watch = threading.Thread(target=watch_cards, args=([title, other], sent, went, stay), daemon=True)
    watch.start()
    subprocess.run(["notify-send", "-a", "Mail", "-u", urgency, other, "Two lines of its own,\nto compare."], check=False)
    sent[title] = time.monotonic()
    notify(title, body, urgency=urgency, subject=subject)
    up = until(lambda: subprocess.run(["makoctl", "list"], capture_output=True, text=True).stdout.count("Notification ") == 2
               and "notifications" in bar.layers(), 5)
    settled((0, int(40 * bar.scale), *size), 1) if up else None      # Digitalis's own card goes after 2.4 s
    grim().save(SAY / f"{name}.png")
    watch.join()
    for who, whose in ((title, "of Digitalis"), (other, "of another program")) if stay else ():
        note(f"the card {whose}: " + (f"gone after {went[who]:.1f} s" if who in went else f"still there after {stay:g} s"))
    subprocess.run(["makoctl", "dismiss", "--all"], check=False)
    until(lambda: "notifications" not in bar.layers(), 2)
    return bool(up)


def tabs():
    from common import tabs
    return tabs


def shoot(bar: Bar, what: str, size: tuple[int, int], scale: float, name: str = "", keys: tuple = (), hover: str = "",
          stay: float = 0) -> bool:
    """Save a picture of one widget as NAME.png, cut to what it drew. Return whether it drew anything.

    keys: pressed or typed once it is there, for a card one level down.
    """
    width, height = size
    strip = int(32 * scale)
    name, bar.scale = name or what.replace(":", "-"), scale
    if what == "bar":
        return shoot_bar(bar, name, size, scale, hover)
    if what.partition(":")[0] == "notify":
        return shoot_notice(bar, name, size, what.partition(":")[2] or "normal", stay)
    for app in WINDOWS if what in NEED_WINDOWS else ():
        bar.window(app)
    for text in COPIED if what == "clip" else ():
        subprocess.run(["wl-copy", text], check=True)
        until(lambda text=text: text in subprocess.run(["cliphist", "list"], capture_output=True, text=True).stdout, 3)
    # The bar changes all the time and isn't part of another widget.
    under = (0, strip, width, height)
    before = settled(under)
    with open(SAY / "digitalis.err", "w+") as err:   # not dg_run: some commands wait for the menu's answer
        ran = subprocess.Popen([_rig.DG, *what.split(":")], env=bar.env(), stdout=subprocess.DEVNULL, stderr=err)
        until(lambda: ran.poll() or changed(before, grim(under)), 12, APART)
        err.seek(0)
        print(err.read(), end="")
    if keys:
        until(bar.cards, 3)
        until(lambda: False, 0.15)                   # as in Session.open
        bar.enter_keys(keys)
    elif what == "keys":
        note("keys: a long sheet ends at the edge of the screen. --keys WORD shows the rows with that word.")
    after = settled(under)
    if box := changed(before, after):
        edge = int(12 * scale)
        after.crop((max(0, box[0] - edge), max(0, box[1] - edge), min(after.width, box[2] + edge),
                    min(after.height, box[3] + edge))).save(SAY / f"{name}.png")
    clear(bar)
    return box is not None


def draw(jobs: list[dict]) -> None:
    """Draw wallpaper effects, layers and scenes with wall.py, which needs a display but opens no window.

    An item's path MODEL or VIDEO is made here: the teapot, and a slow move over the picture of a scene.
    """
    wall, made = Path.home() / "digitalis/widgets/wall", {"MODEL": "/tmp/teapot.dgmesh", "VIDEO": "/tmp/clip.mp4"}
    used = {job["item"].get("path") for job in jobs}
    if "MODEL" in used:
        subprocess.run([sys.executable, "-I", str(wall / "meshbake.py"), "--builtin", "teapot", made["MODEL"]], check=True, capture_output=True)
    if "VIDEO" in used:
        subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-loop", "1", "-t", "4", "-r", "30", "-i", str(wall / "stills/lidar.webp"),
                        "-vf", "scale=1280:800,crop=1152:720:32*t:0", "-threads", "4", "-c:v", "libx264", "-pix_fmt", "yuv420p", made["VIDEO"]], check=True)
    for job in jobs:
        job["out"] = str(SAY / f"{job['name']}.png")
        if path := made.get(job["item"].get("path", "")):
            job["item"]["path"] = path
    Path("/tmp/jobs.json").write_text(json.dumps(jobs))
    done = subprocess.run([sys.executable, str(wall / "wall.py"), "--render-batch", "/tmp/jobs.json", "--no-audio", "--no-tag"], capture_output=True, text=True)
    said = [json.loads(line) for line in done.stdout.splitlines() if line.startswith("{")]
    errors = [r["error"] for r in said if r.get("error")]
    _rig.check("the wallpapers are drawn", not done.returncode and not errors) or print(*(errors or [done.stdout]), done.stderr, sep="\n")


def clear(bar: Bar) -> None:
    """Close what is open, for the next picture."""
    bar.keys.press("Escape")
    until(lambda: not bar.cards(), 3)
    for client in bar.json("clients"):
        bar.do(f"closewindow address:{client['address']}")
    until(lambda: not bar.json("clients"), 5)


def main() -> None:
    _rig.STUBS.update(STUBS)
    ask = json.loads(sys.argv[1])
    enter_bar(__file__, 240, own=ask.get("own", False))
    os.environ["TZ"] = "UTC"                     # a time zone says where the machine is
    pixels, _, scale = ask["screen"].partition("@")
    size, scale = tuple(map(int, pixels.split("x"))), float(scale or 1)
    _rig.save_modes({} if ask.get("own") else ask.get("saved"))
    if not ask["what"]:
        if ask.get("saved"):                     # no `digitalis` runs here to make the palette
            sys.path.insert(0, str(_rig.REPO / "palette"))
            import build
            current = Path.home() / ".config/digitalis/current"
            current.mkdir(parents=True, exist_ok=True)
            (current / "palette.json").write_text(json.dumps({"mode": next(iter(ask["saved"])), "modes": tomllib.loads((_rig.REPO / "palette/digitalis.toml").read_text())["mode"] | {m: build.custom_mode(m, **c) for m, c in ask["saved"].items()}, "fonts": build.SPEC["fonts"]}))
        _rig.Session(bare=True)
        draw(ask["jobs"])
        _rig.done()
    bar = Bar(ask["state"])
    sys.path.insert(0, str(_rig.REPO / "lib"))
    bar.screen(*size, scale)
    feed(bar)
    names = ask.get("names") or {}
    for what in ask["what"]:
        name = names.get(what) or what.replace(":", "-")
        for width in what == "bar" and ask.get("widths") or [size[0]]:
            if ask.get("widths"):
                bar.screen(width, size[1], scale)
            _rig.check(what, shoot(bar, what, (width, size[1]), scale, f"{name}-{width}" if ask.get("widths") and what == "bar" else name,
                                   ask.get("keys", ()), ask.get("hover", ""), ask.get("stay", 0)))
    if ask.get("jobs"):
        draw(ask["jobs"])
    print(*bar.troubles(), sep="\n")
    _rig.done()


if __name__ == "__main__":
    main()
