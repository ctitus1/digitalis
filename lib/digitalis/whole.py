"""The package as one module, for the menus and the tests, which load bin/digitalis by its path.

Every name of every module here is a name of that module. Setting one, such as a test's stand-in for
`notify`, sets it in every module that uses it.
"""
from __future__ import annotations

import importlib
import os
import sys
import threading
import traceback
from pathlib import Path
from types import ModuleType

HERE = Path(__file__).resolve().parent
COMMON = HERE.parents[1] / "widgets" / "common"
# The tables of widgets/common that this package takes its constants from, each after those it
# imports. They are loaded again with the package: a module that names a new constant can't be
# imported beside the old table.
TABLES = ("labels", "settings", "panels", "protocol", "cards")
_lock = threading.RLock()
_seen: tuple | None = None            # the files' times at the last import
_names: list[str] = []                # the modules imported then


def _stamp() -> tuple:
    return (tuple(sorted((e.name, e.stat().st_mtime_ns) for e in os.scandir(HERE) if e.name.endswith(".py"))),
            tuple((COMMON / f"{t}.py").stat().st_mtime_ns for t in TABLES if (COMMON / f"{t}.py").exists()))


def modules() -> list[ModuleType]:
    """Return every module of the package, imported again if a file has changed since.

    The menus run for days, and an update can come meanwhile. If the new files don't import, the old
    modules stay.
    """
    global _seen, _names
    with _lock:
        now = _stamp()
        if now != _seen:
            names = [f"digitalis.{n[:-3]}" for n, _t in now[0] if n not in ("__init__.py", "whole.py")]
            tables = [t for t in (f"common.{t}" for t in TABLES) if t in sys.modules] if _seen else []
            old = {n: sys.modules.pop(n) for n in list(sys.modules)
                   if n in tables or n.startswith("digitalis.") and n != __name__} if _seen else {}
            try:
                for n in (*tables, *names):
                    importlib.import_module(n)
                # An update takes a file away for a moment, and maybe nothing here imports that one:
                # the commands are named as text. So import what they name too.
                for ref in sys.modules["digitalis.cli"].COMMANDS.values():
                    importlib.import_module(f"digitalis.{ref.partition(':')[0]}")
                _names = names
            except Exception:  # noqa: BLE001 (whatever is wrong with an edited file)
                if not old:
                    raise
                traceback.print_exc()
                for n in names:
                    sys.modules.pop(n, None)
                sys.modules.update(old)
                # `from common import labels` reads the attribute, not sys.modules.
                for n, m in old.items():
                    parent, _dot, name = n.rpartition(".")
                    setattr(sys.modules[parent], name, m)
            _seen = now
        return [sys.modules[n] for n in _names if n in sys.modules]


def find(name: str):
    if not name.startswith("__"):
        for m in modules():
            if name in vars(m):
                return vars(m)[name]
    raise AttributeError(f"digitalis has no {name!r}")


class Whole(ModuleType):
    """The type of bin/digitalis once it is loaded as a module."""

    def __getattr__(self, name: str):
        return find(name)

    def __setattr__(self, name: str, value) -> None:
        users = [] if name.startswith("__") else [m for m in modules() if name in vars(m)]
        for m in users:
            setattr(m, name, value)
        if not users:
            super().__setattr__(name, value)
