"""Loop: all green 2 s (sync), then zone 0..25 each red on blue for 1.2 s. Volatile, the daemon's own commands."""
import importlib.util, time, signal, sys
spec = importlib.util.spec_from_file_location("kbd", str(__import__("pathlib").Path(__file__).resolve().parents[3] / "widgets" / "kbd" / "kbd.py"))
kbd = importlib.util.module_from_spec(spec); spec.loader.exec_module(kbd)
kb = kbd.Keyboard(kbd.find_device())
def steady(rgb):
    r, g, b = rgb
    kb._feature(bytes([0x02, 0x02, 0x01, 0, 0, 0, 0, 0x0A, 0x01, 0, 0, r, g, b, 0x64, r, g, b]))
def all_(c):
    kb._feature(bytes([0x02, 0x01]) + b"\xff" * 32); steady(c)
signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
while True:
    t0 = time.monotonic()
    all_((0, 255, 0))
    time.sleep(2.0)
    for z in range(26):
        all_((0, 0, 255)); kb.select([z]); steady((255, 0, 0))
        time.sleep(max(0, t0 + 2.0 + 1.2 * (z + 1) - time.monotonic()))
