"""Programs and slow work beside the main loop, which must never wait for either.

Every program starts with env.child_env(). Without it, a terminal would pass on the widget's own
graphics variables, such as the Intel-only Vulkan driver.
"""
from __future__ import annotations

import subprocess
import threading

from gi.repository import GLib

from .env import child_env


def out(*cmd: str, timeout: float = 8, stdin: str | None = None, env: dict | None = None) -> str:
    """Return what a program prints, or "" if it can't run or takes too long. Blocks, so call it on a thread."""
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, input=stdin, env=child_env(env)).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def launch(*cmd: str) -> bool:
    """Start a program and return whether it started. A thread waits for its exit.

    Without the thread, it would stay a zombie, because nothing else here waits for it.
    """
    try:
        p = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             start_new_session=True, env=child_env())
    except OSError:
        return False
    threading.Thread(target=p.wait, daemon=True).start()
    return True


class Latest:
    """Applies the newest value on a thread and drops the ones in between.

    A slider's drag sends dozens of changes, which would queue up behind the pointer. `failed` gets
    each result on the UI thread: the exception, or None if the value was applied.
    """

    def __init__(self, apply, failed=None):
        self.apply, self.val, self.busy, self.failed = apply, None, False, failed
        self.lock = threading.Lock()

    def __call__(self, v) -> None:
        with self.lock:
            self.val = v
            if self.busy:
                return
            self.busy = True
        threading.Thread(target=self._drain, daemon=True).start()

    def _drain(self) -> None:
        while True:
            with self.lock:
                v, self.val = self.val, None
                if v is None:
                    self.busy = False
                    return
            err = None
            try:
                self.apply(v)
            except Exception as e:  # noqa: BLE001 - said under the control when someone listens
                err = e
            if self.failed:
                GLib.idle_add(lambda e=err: (self.failed(e), False)[1])
