# long, covers: widgets/wall/pace.py widgets/wall/area.py widgets/wall/control.py lib/digitalis/doctor.py
"""Graphics without a driver, as in most virtual machines: the wallpaper leaves the processors to the windows, and says so."""
import json
import os

os.environ["BOX_SOFT"] = "1"
from _rig import SLOW, Session, check, done, enter, until  # noqa: E402

enter(__file__)
s = Session(state={"wall_on": True}, screen="1366x768@1")


def status() -> dict:
    return json.loads(s.dg_run("wall", "status", "--json").stdout or "{}")


check("the wallpaper knows who draws it", until(lambda: status().get("by_processor"), 2 * SLOW))
check("it moves, at half its usual rate at most", until(lambda: 0 < (status().get("fps") or 0) <= 31, SLOW))
check("wall status says why", "no driver" in s.dg_run("wall", "status").stdout)
report = s.dg_run("doctor", "--json", timeout=60).stdout
check("so does the doctor, and calls it no fault",
      json.loads(report)["no_graphics_driver"] and "graphics" not in json.dumps(json.loads(report)["findings"]))
check("the scene is the one that was chosen", status()["scene"] == "rain")
done()
