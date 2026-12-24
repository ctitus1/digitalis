"""A boxed session to put to sleep again and again (test_sleep*.py).

`digitalis lock` gives a lock screen less time in it, and widgets/common/sleeping.py counts the
stand-in logind's sleeps as time the kernel was suspended.
"""
from __future__ import annotations

import re
import subprocess
import time
from pathlib import Path

from _rig import SAY, Session, check, running, said, until

WRITABLE = ("widgets/lock/lock.py", "lib/digitalis/lock.py", "widgets/common/sleeping.py")
LOCK_PY, LIB, SLEEPING = (Path.home() / "digitalis" / f for f in WRITABLE)
CLOCK = "return time.clock_gettime(time.CLOCK_BOOTTIME)"
OURS, MAIN = LOCK_PY.read_text(), "def main() -> int:\n"
SHORTER = {"LOCK_UP_S": 3.0, "LOCK_TRY_S": 3.0, "LOCK_BEAT_S": 2.0, "SLEEP_LOCK_S": 9.0}


def ours(first: str = "pass", plain: str = "pass") -> None:
    """Return Digitalis's lock screen with something else that it does as it starts.

    `first` is for the first one, `plain` for the second.
    """
    LOCK_PY.write_text(OURS.replace(MAIN, f'{MAIN}    if "--plain" in sys.argv:\n        {plain}\n    else:\n        {first}\n'))


class Sleeper(Session):
    def __init__(self, **k) -> None:
        text = SLEEPING.read_text()
        assert text.count(CLOCK) == 1, "a sleep is told in another way now: make the box's sleeps count there"
        SLEEPING.write_text(text.replace(CLOCK, f"{CLOCK} + int(open('{SAY}/slept').read() if __import__('os').path.exists('{SAY}/slept') else 0)"))
        text = LIB.read_text()
        for name, to in SHORTER.items():
            text = re.sub(rf"(?m)^{name} = [\d.]+", f"{name} = {to}", text)
        LIB.write_text(text)
        super().__init__(**k)
        self.count = 0
        until(lambda: "Inhibit sleep digitalis" in said("logind") and "Inhibit sleep hypridle" in said("logind"), 10)

    def slept(self, what: str, seconds: float = 20.0, new_screen: bool = False) -> None:
        """One more sleep than before, with the session locked at that moment, which then opens."""
        until(lambda: said("logind").count("asleep") > self.count, seconds)
        got = re.findall("asleep (.*)", said("logind"))[self.count:]
        check(f"{what}: asleep, locked ({got})", got == ["locked"])
        self.count += len(got)
        until(self.settled, 3)
        check("   it opens", self.lock_up(5) and self.unlock(new_screen=new_screen))
        until(lambda: not running("digitalis", "lock") and not running("digitalis", "sleep"), 25)

    def settled(self) -> bool:
        """The lock screen there is stays: one that failed is replaced a moment later."""
        now = self.lock_screens()
        time.sleep(0.6)
        return bool(now) and self.lock_screens() == now

    def lid(self) -> None:
        """Ask for a sleep that doesn't come from Digitalis."""
        subprocess.run(["systemctl", "suspend"])

    def hold_up(self, seconds: float) -> None:
        """Another program that asks sleep to wait."""
        subprocess.Popen(["systemd-inhibit", "--what=sleep", "--mode=delay", "--who=box", "--why=busy", "sleep", str(seconds)])
        until(lambda: "Inhibit sleep box" in said("logind").splitlines()[-1])
        time.sleep(0.05)
