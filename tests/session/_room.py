"""The room that a whole desktop needs beside what already runs (for _rig.py and tools/check)."""
import os
from pathlib import Path

# The kernel gives a user 128 inotify instances for all programs. A desktop with Digitalis and Ubuntu's services
# holds some 75 of them, and one in the box 51. Without a free one, Waybar has no battery.
INSTANCES = 52
MORE = "sudo sysctl fs.inotify.max_user_instances=1024"


def desktops() -> int:
    """Return how many desktops in the box have enough inotify instances now."""
    try:
        limit = int(Path("/proc/sys/fs/inotify/max_user_instances").read_text())
    except (OSError, ValueError):
        return 99
    used = 0
    for fds in Path("/proc").glob("[0-9]*/fd"):
        try:
            used += sum(os.readlink(f) == "anon_inode:inotify" for f in fds.iterdir())
        except OSError:                              # it has ended, or it is another user's
            continue
    return max(0, limit - used) // INSTANCES
