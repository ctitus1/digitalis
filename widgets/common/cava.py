"""The speakers' sound as a spectrum: each widget that shows it runs a cava of its own.

cava writes a line of text for each frame, with the bars' heights from 0 to 100, such as "12;40;7;".
Why it listens passively, and is replaced after a silence: docs/decisions/0013-hearing-the-music.md
"""
from __future__ import annotations

import os
import subprocess

from .env import child_env, runtime_dir


def start(name: str, bars: int, more: str, sleep: int = 2, err=subprocess.DEVNULL) -> subprocess.Popen:
    """Start a cava at 60 frames a second, whose pipe never blocks the reader. Raise OSError if it can't.

    Args:
        name: Whose it is, for its configuration in the runtime folder.
        more: The configuration's other lines. They follow [output], so its settings come first.
        sleep: Seconds of silence after which it sleeps.
    """
    run = runtime_dir()
    run.mkdir(mode=0o700, parents=True, exist_ok=True)
    cfg = run / f"{name}-cava.conf"
    cfg.write_text(f"[general]\nframerate=60\nbars={bars}\nsleep_timer={sleep}\n[input]\nmethod=pulse\n"
                   f"[output]\nmethod=raw\nraw_target=/dev/stdout\ndata_format=ascii\nascii_max_range=100\n{more}")
    # setpriv: it ends with this process. One that hangs in its audio thread ignores SIGTERM.
    # node.passive: its capture alone doesn't keep the sound card awake.
    proc = subprocess.Popen(["setpriv", "--pdeathsig", "KILL", "cava", "-p", str(cfg)], stdin=subprocess.DEVNULL,
                            stdout=subprocess.PIPE, stderr=err, env=child_env({"PULSE_PROP": "node.passive=true"}))
    os.set_blocking(proc.stdout.fileno(), False)
    return proc


def stop(proc: subprocess.Popen) -> None:
    """Kill a cava and reap it, in 1 s at most. subprocess reaps one that takes longer."""
    proc.kill()                                          # nothing to flush, and it can ignore SIGTERM
    try:
        proc.wait(timeout=1)
    except subprocess.TimeoutExpired:
        pass
    proc.stdout.close()
