# long, covers: widgets/common/still.py widgets/quick/panels/hover.py widgets/zones/zones.py widgets/common/dark.py widgets/lock/
"""While nobody touches anything, the drag zones and the panels ask nothing. The next input finds them awake.
The lock screen draws nothing on a screen that is off.

It counts how often a thread was woken, which a busy computer doesn't change.
"""
import re
import time
from pathlib import Path

from _rig import RESIDENTS, SLOW, TV, Pointer, Session, check, done, enter, running, until

ZONES = "widgets/zones/zones.py"
enter(__file__, writable=(ZONES,))
file = Path.home() / "digitalis" / ZONES             # it rests after 10 s
text, n = re.subn(r"(?m)^REST_MS, REST = 200, 10\.0", "REST_MS, REST = 200, 1.0", file.read_text())
assert n == 1
file.write_text(text)
s = Session(screen="1920x1080@1")
mouse = Pointer()
mouse.move(900, 600)


def woken(name: str, thread: str = "") -> int:
    """Return how often a thread went to sleep by itself so far. Without a name it is the main one."""
    pid = running(*RESIDENTS[name])[0]
    for task in Path(f"/proc/{pid}/task").iterdir():
        if thread in (task / "comm").read_text() if thread else int(task.name) == pid:
            return int(re.search(r"^voluntary_ctxt_switches:\s*(\d+)", (task / "status").read_text(), re.M)[1])
    raise LookupError(f"{name} has no thread {thread}")


def rests(name: str, thread: str = "") -> bool:
    """Return whether it is woken twice at most in 1.5 s. Asking on would be 7 times or more."""
    was = woken(name, thread)
    time.sleep(1.5)
    return woken(name, thread) - was <= 2


HOVER = "(loop)"
for round_ in ("", ", again"):
    check(f"the drag zones rest{round_}", until(lambda: rests("zones"), 25))
    check(f"what follows the pointer on the bar rests{round_}", until(lambda: rests("quick", HOVER), 25))
    was = woken("zones"), woken("quick", HOVER)
    mouse.move(910, 610)
    check(f"both are awake once the pointer moves{round_}",
          until(lambda was=was: woken("zones") - was[0] > 4 and woken("quick", HOVER) - was[1] > 4, SLOW))
check("they rest once more", until(lambda: rests("zones") and rests("quick", HOVER), 25))
mouse.move(1919 - 12, 8)                             # the power button, last on the bar
check("a rest on the bar opens its panel", until(lambda: "digitalis-quick" in s.layers(), SLOW))

check("the lock screen's pictures are drawn", s.dg_run("lockart", "build", timeout=60).returncode == 0)
s.plug(TV)
check("locks", s.lock())
RESIDENTS["lock"] = ("lock.py",)


def rains() -> bool:
    return not rests("lock")


check("it rains on the lock screen", until(rains, 5))
for screen in ("eDP-1", TV):
    s.do(f"dpms off {screen}")
    check(f"{screen} off: the other one still has it", s.screens()[screen]["dpmsStatus"] is False and rains())
    s.do("dpms on")
s.do("dpms off")
check("both off: nothing is drawn", until(lambda: rests("lock"), 16))      # the caret blinks for 10 s first
s.do("dpms on")
check("on again: it rains", until(rains, 2))
s.do("dpms off")
s.unplug(TV)
s.plug(TV)
check("a screen that comes while the other is off has it", until(rains, 5))
check("nothing went wrong", not s.troubles())
done()
