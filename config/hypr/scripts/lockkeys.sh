#!/bin/sh
# DIGITALIS · the keyboard is given back 2 s after a lock was asked for (the submap `locking` in guard.conf), should
# the lock not have come up by then. `digitalis lock` does so earlier, when the lock screen is there or fails, but it
# can die. This script needs nothing from it. lock.sh starts it, or `digitalis lock` if no key asked.
# On a busy GPU Hyprland can stand still for seconds, and no lock screen can come up. That time doesn't count, or a
# password typed ahead would go to the window behind.
n=0 tries=0
while [ $n -lt 8 ] && [ $tries -lt 40 ]; do
    tries=$((tries + 1))
    sleep 0.25
    now=$(hyprctl submap) || continue
    [ "$now" = locking ] || exit 0
    n=$((n + 1))
done
exec hyprctl --batch "dispatch submap reset ; dispatch event digitalis:modal-sync"
