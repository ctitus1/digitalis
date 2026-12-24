"""Pictures of the widgets in the sealed session, with made-up readings.

`tools/dev shot` runs this.

    BOX_KEEP=DIR python3 tests/session/shot.py '{"what": ["quick:network"], "state": {"mode": "sodium"}, "screen": "1920x1080@1"}'

DIR/say then holds NAME.png for each. Nothing of this machine's gets in: not its name, its networks,
its devices or its music. The load, the memory and the processor's model are the exception, as the
kernel reports them.
"""
import http.server
import io
import json
import os
import subprocess
import sys
import threading
import time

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
DIFFERENT = 14                                  # of 255: more than the dimming behind a card


def nmcli() -> str:
    """Return a stand-in for nmcli that knows NETWORKS.

    The address is from the range kept for documentation.
    """
    rows = "\n".join(f"{used}:{name}:{signal}:{lock}:{name.encode().hex()}" for used, name, signal, lock in NETWORKS)
    return f"""#!/bin/sh
case "$*" in
    *"WIFI g") echo enabled ;;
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


def settled(area: tuple):
    """Return an area of the screen once it stands still.

    A clock or a wallpaper never does: it is taken after 3 s.
    """
    last, still = grim(area), 0

    def same() -> bool:
        nonlocal last, still
        now = grim(area)
        still = 0 if changed(last, now) else still + 1
        last = now
        return still >= STILL
    until(same, 3, APART)
    return last


def shoot(bar: Bar, what: str, size: tuple[int, int], scale: float) -> bool:
    """Save a picture of one widget, cut to what it drew. Return whether it drew anything."""
    width, height = size
    strip = int(32 * scale)
    if what == "bar":
        settled((0, 0, width, strip)).save(SAY / "bar.png")
        return True
    for name in WINDOWS if what in NEED_WINDOWS else ():
        bar.window(name)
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
    after = settled(under)
    if box := changed(before, after):
        edge = int(12 * scale)
        after.crop((max(0, box[0] - edge), max(0, box[1] - edge), min(after.width, box[2] + edge),
                    min(after.height, box[3] + edge))).save(SAY / f"{what.replace(':', '-')}.png")
    clear(bar)
    return box is not None


def clear(bar: Bar) -> None:
    """Close what is open, for the next picture."""
    bar.keys.press("Escape")
    until(lambda: not bar.cards(), 3)
    for client in bar.json("clients"):
        bar.do(f"closewindow address:{client['address']}")
    until(lambda: not bar.json("clients"), 5)


def main() -> None:
    _rig.STUBS.update(STUBS)
    enter_bar(__file__, 240)
    os.environ["TZ"] = "UTC"                     # a time zone says where the machine is
    ask = json.loads(sys.argv[1])
    pixels, _, scale = ask["screen"].partition("@")
    size, scale = tuple(map(int, pixels.split("x"))), float(scale or 1)
    bar = Bar(ask["state"])
    bar.screen(*size, scale)
    feed(bar)
    for what in ask["what"]:
        _rig.check(what, shoot(bar, what, size, scale))
    print(*bar.troubles(), sep="\n")
    _rig.done()


if __name__ == "__main__":
    main()
