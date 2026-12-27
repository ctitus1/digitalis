"""The files and folders of the home, for the launcher's search.

There is no index: from the third letter typed `find` lists the names once, which takes 0.1 s for
30,000, and they are forgotten when the launcher closes. What is hidden stays hidden.
"""
from __future__ import annotations

import subprocess
import threading
from pathlib import Path
from typing import Callable

from common import find
from common.env import child_env

REPO = Path(__file__).resolve().parents[2]
FROM = 3                     # letters typed before anything is read
DEEP = 7                     # folders down from the home
PATIENCE = 4.0               # s that `find` may take. What it listed until then is used
# Folders that programs fill and nobody looks in by name.
SKIP = (".*", "node_modules", "__pycache__", "venv", "site-packages", "lost+found")


class Files:
    def __init__(self) -> None:
        self.names: list[tuple[str, str]] | None = None      # (folded, as `find` printed it)
        self.run: subprocess.Popen | None = None

    def read(self, done: Callable) -> None:
        """List the names on a thread of its own, unless that was done. Then call done() there."""
        if self.names is not None or self.run is not None:
            return
        skip = [w for name in SKIP for w in ("-o", "-name", name)][1:]
        # The checkout is named after what people look for: update.py, bluetooth.py.
        own = "".join(f"\\{c}" if c in "\\*?[" else c for c in str(REPO))
        said = r"%P\t%y\t%T@\0"
        try:
            run = subprocess.Popen(["find", str(Path.home()), "-mindepth", "1", "-maxdepth", str(DEEP), "(", *skip, ")", "-prune", "-o",
                                    "-path", own, "-prune", "-printf", said, "-o", "-printf", said], env=child_env(), stdin=subprocess.DEVNULL,
                                   stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        except OSError:
            self.names = []
            return
        self.run = run

        def work() -> None:
            late = threading.Timer(PATIENCE, run.kill)
            late.start()
            out = run.communicate()[0].decode(errors="surrogateescape")
            late.cancel()
            if self.run is run:              # not forgotten meanwhile
                self.names = list(zip(find.fold(out).split("\0"), out.split("\0")))[:-1]
                self.run = None
                done()
        threading.Thread(target=work, daemon=True, name="files").start()

    def forget(self) -> None:
        run, self.run, self.names = self.run, None, None
        if run is not None:
            run.kill()

    def search(self, words: list[str], most: int = 6) -> list[tuple[str, bool]]:
        """Return the best (path below the home, whether it is a folder).

        One word has to be in the name, the others there or in its folders. More of them in the
        name come first, then a name that begins with the first word, then the one changed last.
        """
        found = []
        for low, raw in self.names or ():
            if not all(w in low for w in words):
                continue
            path = low.partition("\t")[0]
            name = path.rpartition("/")[2]
            inside = sum(w in name for w in words)
            if not inside or not all(w in path for w in words):
                continue
            stem = name.partition(".")[0]
            fit = 3 if " ".join(words) in (name, stem) else 2 if name.startswith(words[0]) else 1 if f" {words[0]}" in name else 0
            full, kind, at = raw.rsplit("\t", 2)
            found.append((inside, fit, float(at), full, kind == "d"))
        found.sort(reverse=True)
        return [(full, folder) for _, _, _, full, folder in found[:most]]
