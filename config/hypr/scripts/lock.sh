#!/bin/sh
# DIGITALIS · lock the screen, for any key: `bindd = SUPER, F12, lock, exec, $lock` in local.conf is enough.
# Until the lock screen has the keyboard, about half a second, the submap `locking` (guard.conf) takes what is
# typed. Otherwise the first letters of a password go to the window behind.
#
#   lock.sh         from a key of your own: enters the submap, which takes some 10 ms
#   lock.sh bound   from the built-in keys (binds.conf), whose own `submap` line has entered it with the key press
#
# Nothing here comes before the lock or can hold it up: Hyprland may stand still for seconds.
hypr=${0%/*}
{ [ "${1:-}" = bound ] || hyprctl dispatch submap locking; exec "$hypr/lockkeys.sh"; } >/dev/null 2>&1 &
DIGITALIS_KEYS=held exec "$HOME/.local/bin/digitalis" lock
