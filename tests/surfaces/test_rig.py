"""The tests' helpers (tests/surfaces/_rig.py) end with the test that started them.

This also holds if it is killed.
"""
from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path

import _rig
from _rig import check

p = subprocess.Popen([sys.executable, "-c", "import sys, time; sys.path.insert(0, sys.argv[1]); import _rig; "
                      "p = _rig.child('sleep', '20'); print(p.pid, flush=True); time.sleep(20)", str(Path(__file__).parent)],
                     stdout=subprocess.PIPE, text=True)
helper = Path("/proc") / p.stdout.readline().strip()


def ended():
    """Gone, or a zombie nobody has collected yet (in a container whose first process doesn't)."""
    try:
        return (helper / "stat").read_text().rpartition(")")[2].split()[0] in "ZX"
    except OSError:
        return True


end = time.monotonic() + 3
while (helper / "comm").read_text() != "sleep\n" and time.monotonic() < end:
    time.sleep(0.01)
p.kill()
p.wait()
end = time.monotonic() + 3
while not ended() and time.monotonic() < end:
    time.sleep(0.01)
check("a helper ends with a test that is killed", ended())
q = _rig.child("sleep", "20", parent=p.pid)          # as if it was killed before the helper asked for the signal
try:
    q.wait(3)
except subprocess.TimeoutExpired:
    pass
check("and never starts for one that is gone already", q.poll() is not None)
sys.exit(_rig.done())
