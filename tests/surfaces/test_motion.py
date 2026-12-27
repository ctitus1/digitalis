"""Less motion and larger text (widgets/common/motion.py, sheets.py): what a widget makes of the settings."""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

import _rig
from _rig import check

tmp = _rig.sandbox()
if not _rig.display():
    sys.exit(0)
import gi  # noqa: E402

gi.require_version("Gtk", "4.0")
from gi.repository import GLib, Gtk  # noqa: E402

from common import motion, resident, sheets  # noqa: E402

Gtk.init()
st, conf = Gtk.Settings.get_default(), Path(os.environ["XDG_CONFIG_HOME"]) / "digitalis"
(conf / "current").mkdir(parents=True)


def until(true, seconds: float = 5.0) -> bool:
    end = time.monotonic() + seconds
    while not true() and time.monotonic() < end:
        GLib.MainContext.default().iteration(False) or time.sleep(0.005)
    return true()


def perf(on: bool) -> None:
    """As `digitalis perf` does: the setting, then the fragment in one step."""
    (conf / "state.json").write_text(json.dumps({"perf": on}))
    new = conf / "current" / "perf.new"
    new.write_text(f"# {on}\n")
    new.replace(conf / "current" / "perf.conf")


told: list = []
st.connect("notify::gtk-enable-animations", lambda *_: told.append(1))
motion.follow()
resident.still(False)
check("nobody is told of a change that is none", not told)
check("things move without any setting", not motion.still() and motion.length(0.2) == 0.2)
perf(True)
check("performance mode stops them", until(motion.still) and motion.length(0.2) == 0)
perf(False)
check("and they move again after it", until(lambda: not motion.still()))

sheet, css = tmp / "a.css", Gtk.CssProvider()
sheet.write_text("label { font-size: 12px; min-height: 26px; --tab-size: 11.5px; }")
check("a sheet loads", sheets.load(css, sheet) and "12px" in css.to_string())
st.set_property("gtk-xft-dpi", round(1.5 * sheets.DPI))
check("larger text reaches a loaded sheet, and only its text", until(lambda: "18px" in css.to_string()) and "26px" in css.to_string())
check("also a size with a name", "17.25px" in sheets.scaled(sheet.read_text()))
check("a missing sheet leaves the last one", not sheets.load(css, tmp / "none.css") and "18px" in css.to_string())
st.set_property("gtk-xft-dpi", sheets.DPI)
check("the usual size again", sheets.load(css, sheet) and "12px" in css.to_string())
check("a missing sheet leaves the last one at the usual size too", not sheets.load(css, tmp / "none.css") and "12px" in css.to_string())
sys.exit(_rig.done())
