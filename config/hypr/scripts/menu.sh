#!/bin/sh
# DIGITALIS · one word to the resident menus (widgets/menu):
#   launcher | run | windows | emoji | keys | win | titlebar | menu | power | clip | close
# The menus read a FIFO, and a shell can write to one without starting a program. `digitalis` takes
# 40 ms to start for the same word, so it is only for when the menus aren't running: it starts them.
#
# Without XDG_RUNTIME_DIR, use the same private folder as bin/digitalis, never a guessable /tmp name.
if [ -d "${XDG_RUNTIME_DIR:-}" ]; then run="$XDG_RUNTIME_DIR/digitalis"; else run="${XDG_CACHE_HOME:-$HOME/.cache}/digitalis/run"; fi
# The PID file can outlive its process, and the number can belong to another. The menus name their
# process, so /proc tells whether it is still them. `read` fails on a last line without a newline,
# but sets the variable, so only the values are tested.
pid='' comm=''
read -r pid 2>/dev/null < "$run/menu.pid"
[ -n "$pid" ] && read -r comm 2>/dev/null < "/proc/$pid/comm"
if [ "$comm" = digitalis-menu ] && [ -p "$run/menu.fifo" ]; then
    # Open it read-write, which never blocks: a FIFO whose reader is just leaving can't hang the
    # key.
    echo "$1" 1<>"$run/menu.fifo"
    # Menus that hang don't read it. As heard() in dg.sh.
    [ -n "$(echo '{"op": "ping"}' | nc -U -N -w 1 "$run/menu.sock" 2>/dev/null)" ] && exit 0
    export DIGITALIS_TOLD=1
fi
case "$1" in
    launcher | apps) exec "$HOME/.local/bin/digitalis" launcher ;;
    run | windows)   exec "$HOME/.local/bin/digitalis" launcher "$1" ;;
    titlebar)        exec "$HOME/.local/bin/digitalis" win ;;
    emoji | keys | win | menu | power | clip) exec "$HOME/.local/bin/digitalis" "$1" ;;
esac
