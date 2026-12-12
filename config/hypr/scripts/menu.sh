#!/bin/sh
# DIGITALIS · one word to the resident menus (widgets/menu):
#   launcher | run | windows | emoji | keys | win | menu | power | clip | close
# A key's whole job is this script, so it starts nothing when it can help it: the menus read a FIFO,
# and a shell writes to one by itself. Starting `digitalis` for the same word takes 40 ms (Python),
# which is most of what it takes a menu to appear; that is only the way in while the menus aren't
# running (it starts them).
# (no XDG_RUNTIME_DIR: the private folder bin/digitalis uses then, never a guessable /tmp name)
if [ -d "${XDG_RUNTIME_DIR:-}" ]; then run="$XDG_RUNTIME_DIR/digitalis"; else run="${XDG_CACHE_HOME:-$HOME/.cache}/digitalis/run"; fi
# the pid file may outlive its process and the number be someone else's by now: the menus name
# their process, so /proc says whether it is still them
# (`read` fails on a last line without a newline, having read it all the same: the values are what count)
pid='' comm=''
read -r pid 2>/dev/null < "$run/menu.pid"
[ -n "$pid" ] && read -r comm 2>/dev/null < "/proc/$pid/comm"
if [ "$comm" = digitalis-menu ] && [ -p "$run/menu.fifo" ]; then
    # opened read-write: that never blocks, so a FIFO whose reader is on its way out (the menus
    # restarting) can't hang the key
    echo "$1" 1<>"$run/menu.fifo"
    exit 0
fi
case "$1" in
    launcher | apps) exec "$HOME/.local/bin/digitalis" launcher ;;
    run | windows)   exec "$HOME/.local/bin/digitalis" launcher "$1" ;;
    emoji | keys | win | menu | power | clip) exec "$HOME/.local/bin/digitalis" "$1" ;;
esac
