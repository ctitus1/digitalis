#!/bin/sh
# DIGITALIS · the keyboard is given back 2 s after Super+L (binds.conf, the `locking` submap), should the lock not have
# come up by then. `digitalis lock` does so earlier, when the lock screen is there or fails, but it can
# die. This script needs nothing from it.
sleep 2
[ "$(hyprctl submap)" = locking ] || exit 0
exec hyprctl --batch "dispatch submap reset ; dispatch event digitalis:modal-sync"
