# long, covers: templates/ lib/digitalis/render.py lib/digitalis/looks.py
"""A login, a mode switch and a few keys leave only files that templates/manifest.toml names."""
import fnmatch
import os
import subprocess
import sys
from pathlib import Path

from _rig import DG, REPO, Session, check, done, enter, until

enter(__file__)
s = Session({"wall_on": True})
check(f"the desktop is up (missing: {s.up(0)})", not s.up(0))
for key in ("super+ ", "super+Tab", "super+d", "super+a"):
    s.open(key)
    s.keys.press("Escape")
    s.modal(False)
subprocess.run([DG, "theme", "argon"], capture_output=True, timeout=30)
tab = Path.home() / ".config/digitalis/current/bar-mode.json"
check("the mode is ARGON", until(lambda: "ARGON" in tab.read_text(), 5))

sys.path.insert(0, str(REPO / "tools/docs"))
import facts  # noqa: E402  (in the box, so it can't reach the real desktop)

named = [os.path.expandvars(os.path.expanduser(f.path)) for f in facts.files()]
named += [str(Path.home() / ".config/hypr/local.conf")]              # yours
folders = [Path.home() / p for p in (".config/digitalis", ".config/hypr", ".local/share/digitalis", ".local/state/digitalis", ".cache/digitalis")]
found = [str(f) for d in (*folders, s.dg) for f in d.rglob("*") if f.is_symlink() or not f.is_dir()]
unknown = sorted(f for f in found if not any(fnmatch.fnmatch(f, n) for n in named))
check(f"each of the {len(found)} files written is in templates/manifest.toml. Give these a [[file]]: {unknown}", len(found) > 40 and not unknown)
done()
