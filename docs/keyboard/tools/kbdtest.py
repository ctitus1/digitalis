"""Volatile keyboard tests with the daemon's own two commands (select zones, set colour).
Nothing is saved to the keyboard. Usage:
  kbdtest.py show "0:ff0000 1:ffc800 ..." [--dur N]   blank all zones, then light these
  kbdtest.py all RRGGBB [--dur N]                      every zone one colour"""
import importlib.util, sys, time
spec = importlib.util.spec_from_file_location("kbd", str(__import__("pathlib").Path(__file__).resolve().parents[3] / "widgets" / "kbd" / "kbd.py"))
kbd = importlib.util.module_from_spec(spec); spec.loader.exec_module(kbd)
args = sys.argv[1:]
dur = 400
if "--dur" in args:
    i = args.index("--dur"); dur = int(args[i + 1]); del args[i:i + 2]
kb = kbd.Keyboard(kbd.find_device())
def steady(rgb):
    r, g, b = rgb
    kb._feature(bytes([0x02, 0x02, 0x01, dur & 0xFF, dur >> 8, 0x00, 0x00, 0x0A, 0x01, 0x00,
                       0x00, r, g, b, 0x64, r, g, b]))
def off():
    kb._feature(bytes([0x02, 0x02, 0x00, 0x64, 0x00, 0x00, 0x00, 0x0A, 0x01]))
def hexrgb(h): return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
t = time.monotonic()
if args[0] == "all":
    kb._feature(bytes([0x02, 0x01]) + b"\xff" * 32); steady(hexrgb(args[1]))
elif args[0] == "pick":                                     # pick "Z[,Z..]" ON OTHERS
    zs, on, other = [int(z) for z in args[1].split(",")], hexrgb(args[2]), hexrgb(args[3])
    kb._feature(bytes([0x02, 0x01]) + b"\xff" * 32); steady(other)
    kb.select(zs); steady(on)
elif args[0] == "show":
    kb._feature(bytes([0x02, 0x01]) + b"\xff" * 32); off()      # every bit, really off (mode 0), so nothing old stays lit
    for item in args[1].split():
        z, c = item.split(":")
        kb.select([int(z)]); steady(hexrgb(c))
print(f"{kb.sent} transfers in {(time.monotonic() - t) * 1000:.1f} ms")
kb.close()
