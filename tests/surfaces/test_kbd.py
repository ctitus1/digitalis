"""The keyboard lighting (widgets/kbd/kbd.py) without a keyboard.

Its colours are compared with the plain formulas that they are written out from, and its effect time
runs through a change of speed. The device is never searched for or opened, and cava never starts.
"""
from __future__ import annotations

import json
import math
import os
import random
import signal
import sys
import threading

import _rig
from _rig import check

tmp = _rig.sandbox()
sys.path.insert(0, str(_rig.REPO / "widgets" / "kbd"))
import kbd  # noqa: E402


def refuse(*_a, **_k):
    raise AssertionError("a test reached for the keyboard, or a program")


kbd.fcntl = kbd.find_device = kbd.glob = None
kbd.subprocess = type("subprocess", (), {"Popen": refuse, "run": refuse})
kbd.log = lambda _m: None
kbd.sound.follow = lambda _started: None
state = tmp / "config" / "digitalis" / "state.json"
state.parent.mkdir()


def speed(n):
    state.write_text(json.dumps({"kbd_speed": n}))


rnd = random.Random(1)


def colour():
    return tuple(rnd.choice((0.0, 0.0, 255.0, rnd.uniform(0, 255))) for _ in range(3))


def screened(a, b):
    total = [x + y for x, y in zip(a, b, strict=True)]
    peak = max(a) + max(b) - max(a) * max(b) / 255
    return tuple(v * peak / max(total) for v in total) if max(total) > 0 else (0.0, 0.0, 0.0)


pairs = [(colour(), colour()) for _ in range(4000)]
check("light on light", all(kbd.screen(a, b) == screened(a, b) for a, b in pairs))


def rippled(fx, t):
    out = []
    for z, keys in enumerate(kbd.ZONE_KEYS):
        lit = [max(max(math.exp(-d * d) * math.exp(-age * 3.5),
                       math.exp(-((d - age * 8.0) / 1.1) ** 2) * max(0.0, 1 - age / 1.3) * 0.85)
                   for d, age in ((kbd.PATCH_DIST[p][z][j], t - born) for p, born, _ in fx.ripples)) for j in range(len(keys))]
        v = 0.65 * max(lit) + 0.35 * sum(lit) / len(lit)
        out.append(tuple(c * (round(min(1.0, v) * 12) / 12) for c in fx.accent))
    return out


speed(50)
fx = kbd.Effects("keys")
same = True
for i in range(200):
    fx.ripples = [[rnd.randrange(len(kbd.PATCHES)), 5.0 - rnd.uniform(0, 1.39), 0.0] for _ in range(1 + i % 6)]
    want = rippled(fx, 5.0)
    same = same and all(abs(x - y) < 1e-9 for a, b in zip(fx.layer("keys", 5.0, 0.03), want, strict=True) for x, y in zip(a, b, strict=True))
check("a key's ripple", same)
fx.ripples = []
check("no ripple, no light", fx.layer("keys", 5.0, 0.03) == [(0.0, 0.0, 0.0)] * kbd.ZONES)


# the speed slider moved ten minutes in, a key's ripple still out: effect time goes on from where it
# is. It was reckoned anew from the start, and a ripple born minutes in its future ended the
# lighting.
#
# The clock moves only here, or the time that writing the settings takes would be a jump.
clock = [100.0]
real_clock = kbd.time.monotonic
kbd.time = type("time", (), {**vars(kbd.time), "monotonic": staticmethod(lambda: clock[0])})
for to in (0, 25, 50, 100):
    speed(50)
    fx = kbd.Effects("flow+keys")
    fx.colors(600.0)
    clock[0] += 0.01
    fx.press("p3")
    before = fx.colors(600.01, 0.01)
    speed(to)
    clock[0] += 0.001
    fx.reload()
    try:
        after = fx.colors(600.011, 0.001)
    except OverflowError:
        after = None
    check(f"speed 50 to {to} neither stops the lighting nor makes it jump",
          after is not None and max(abs(x - y) for a, b in zip(before, after, strict=True) for x, y in zip(a, b, strict=True)) < 45)
    check(f"and it runs at the new speed ({to})", after is not None and (
        a := fx.t, fx.colors(602.011), abs(fx.t - a - 2 * fx.speed) < 1e-6)[-1])


# a key pressed with the board at rest (the last frame up to a second old), and the slider moved
# right after
speed(100)
fx = kbd.Effects("keys")
fx.colors(50.0)
clock[0] += 0.9
fx.press("p3")
clock[0] += 0.02
speed(0)
fx.reload()
clock[0] += 0.02
fx.colors(50.94)
age = fx.t - fx.ripples[0][1]
check(f"its ripple is as old as it is ({age:.3f})", abs(age - (0.02 * 4 + 0.02 * 0.25)) < 1e-6)


# ── Hyprland: the binds in one request that ends, the screens, and an answer that doesn't come
asked, answers = [], []


def request(command, _timeout=1.0):
    asked.append(command)
    said = answers.pop(0) if answers else "ok"
    if isinstance(said, Exception):
        raise said
    return said


kbd.hypr.request = request
os.environ["HYPRLAND_INSTANCE_SIGNATURE"] = "test"
binds = kbd.KeyBinds()
binds.set(True)
binds.set(True)
check("the binds go in one request, once", len(asked) == 1 and asked[0].startswith("[[BATCH]]keyword bindnitpu , code:")
      and asked[0].count(";") == len(kbd.BIND_PART) - 1)
binds.set(True, force=True)
check("added again only after they are taken off", len(asked) == 3 and "unbind" in asked[1] and "unbind" not in asked[2])

asked.clear()
answers[:] = [TimeoutError()]
binds.set(True, force=True)
binds.set(True)
check("Hyprland reloads and doesn't answer: not asked again at every frame", len(asked) == 1)
clock[0] += 6
binds.set(True)
binds.set(True)
check("but in a while, the whole of it", len(asked) == 3 and "unbind" in asked[1] and "unbind" not in asked[2])

look = kbd.Session()
off, on = ('[{"dpmsStatus": %s}]' % v for v in ("false", "true"))
seen = []
for i, said in enumerate((off, on, TimeoutError(), "", FileNotFoundError(), off, ConnectionRefusedError(), FileNotFoundError(), ConnectionRefusedError())):
    answers[:] = [said]
    look.look(10.0 + 2 * i)
    seen.append((look.dark, look.gone))
check(f"dark with the screens off, gone only when refused three times running {seen}",
      seen == [(True, False), (False, False), (False, False), (False, False), (False, False), (True, False), (True, False), (True, False), (True, True)])

# The whole loop, with a Hyprland that takes 3 s to answer. The frame's place in the effect and its
# time are of one moment, because the next key press is placed by them.
speed(50)
state.write_text(json.dumps({"kbd_speed": 50, "kbd": "keys"}))
off_by, made = [], []
real_fx = kbd.Effects


def slow(self, on, force=False):
    clock[0] += 3.0


def frame(_self, cols, _last, _w):
    off_by.append(round(made[0].t_at - began - made[0].t_real, 6))
    os.kill(os.getpid(), signal.SIGTERM)
    return cols


kbd.KeyBinds.set = slow
kbd.Effects = lambda effect: made.append(real_fx(effect)) or made[0]
kbd.listen_hypr = lambda *_a: None
del os.environ["HYPRLAND_INSTANCE_SIGNATURE"]
began = clock[0]
kbd.run_daemon(type("Board", (), {"resync": False, "frame": frame})(), "keys")
check(f"a slow answer from Hyprland doesn't set a frame's two times apart {off_by}", off_by == [0.0])

# layers changed while the daemon was starting (saved, but nothing listened yet): it starts with
# those, not with the ones it was given, and with perf mode as it is
state.write_text(json.dumps({"kbd": "solid", "perf": True}))
made.clear()
kbd.KeyBinds.set = lambda _self, on, force=False: None
seen_first = []


def first(_self, cols, _last, _w):
    seen_first.append((list(made[0].want), made[0].frozen))
    os.kill(os.getpid(), signal.SIGTERM)
    return cols


kbd.run_daemon(type("Board", (), {"resync": False, "frame": first})(), "flow")
check(f"layers changed while it started are the ones shown {seen_first}", seen_first == [(["solid"], True)])
kbd.Effects = real_fx
speed(50)

# ── cava: how long the next one is waited for, and whose clock the frames go by
clock[0] = 1000.0
born = []


class Cava:
    """A cava whose words the test writes."""

    def __init__(self, *_a, **_k):
        out, self.say = os.pipe()
        self.stdout = os.fdopen(out, "rb", buffering=0)
        born.append(self)

    kill = wait = lambda self, timeout=None: None


kbd.subprocess = type("subprocess", (), {"Popen": Cava, "PIPE": None, "DEVNULL": None})
quiet, loud = b"0;" * kbd.BARS, b"7;" * kbd.BARS


def gives_up(fx, said=b""):
    """The cava there is says this and exits: the wait before the next one starts."""
    os.write(born[-1].say, said)
    os.close(born[-1].say)
    fx._read_audio()
    n, at = len(born), clock[0]
    while len(born) == n:
        clock[0] += 0.5
        fx._read_audio()
    return clock[0] - at


fx = kbd.Effects("music")
fx._read_audio()
waits = [gives_up(fx) for _ in range(8)]
check(f"with nothing to hear a cava is started again later each time {waits}", waits == [3, 6, 12, 24, 48, 96, 120, 120])
check("one that heard silence only is no better", gives_up(fx, quiet + b"\n") == 120)
check("after one that heard something, soon", gives_up(fx, loud + b"\n") == 3)
gives_up(fx)
os.close(born[-1].say)
fx._read_audio()
n = len(born)
check("a program that starts to play is heard while one is waited for, and only then",
      (fx.heard(), fx._read_audio(), fx.heard())[::2] == (True, False) and len(born) == n + 1)
os.close(born[-1].say)
fx._read_audio()
fx.want = []
clock[0] += 1
fx.step_mix(clock[0])
fx.want = ["music"]
fx._read_audio()
check("the music layer switched off and on again: a cava at once", len(born) == n + 2)

fx.audio_buf, (never, _keep) = b"", os.pipe()
os.set_blocking(born[-1].stdout.fileno(), False)
fx.mix = {"music": 1.0}
kbd.FPS["music"] = 4                                 # slow enough to tell apart on a busy machine
os.write(born[-1].say, loud + b"\n")
fx._read_audio()                                     # music plays from here on
kbd.time = type("time", (), {**vars(kbd.time), "monotonic": staticmethod(real_clock)})
fx.audio_seen = fx.audio_moved = began = real_clock()
threading.Timer(0.004, lambda: os.write(born[-1].say, loud[:9])).start()
threading.Timer(0.008, lambda: os.write(born[-1].say, loud[9:] + b"\n")).start()
fx.rest(never, began)
took = real_clock() - began
check(f"a frame of cava's is drawn when the whole of it is there ({took * 1000:.1f} ms)",
      fx.audio_buf == loud + b"\n" and 0.008 <= took < 0.25)
fx._read_audio()
fx.audio_seen = fx.audio_moved = began = real_clock()
fx.rest(never, began)
took = real_clock() - began
check(f"and one that doesn't come isn't waited for long ({took * 1000:.1f} ms)", 0.25 < took < 1.0)
sys.exit(_rig.done())
