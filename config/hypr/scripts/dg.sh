#!/bin/sh
# DIGITALIS · `digitalis`, without starting Python for the words a resident widget only has to hear:
#   overview [toggle|open|close] · shot [ui|region|screen|window|record|stop] · quick PANEL|close|hush KEY · hud
# For those, digitalis itself only connects to the widget's socket and sends a word, or signals it
# (bin/digitalis: cmd_overview, cmd_shot, cmd_quick, cmd_hud). The shell does the same here through
# nc in 1 ms, where Python takes 26 to start: most of the wait between Super+Tab and the overview.
# Everything else goes to digitalis as it is, and so do these when the widget is not there (not
# running, a stale socket, no nc): digitalis then starts it. Keep the words in step with bin/digitalis.
# (no XDG_RUNTIME_DIR: the private folder bin/digitalis uses then, never a guessable /tmp name)
if [ -d "${XDG_RUNTIME_DIR:-}" ]; then run="$XDG_RUNTIME_DIR/digitalis"; else run="${XDG_CACHE_HOME:-$HOME/.cache}/digitalis/run"; fi
say() { printf %s "$2" | nc -U -N -w 1 "$run/$1.sock" 2>/dev/null; }
case "$*" in
    overview | "overview toggle")  say overview toggle && exit 0 ;;
    "overview open")               say overview open && exit 0 ;;
    "overview close")              say overview close; exit 0 ;;       # not running: nothing to close
    shot | "shot ui")              say snap "toggle shot" && exit 0 ;;
    "shot region" | "shot area")   say snap "toggle shot area" && exit 0 ;;
    "shot screen" | "shot full")   say snap screen && exit 0 ;;
    "shot window")                 say snap window && exit 0 ;;
    "shot record" | "shot rec")    say snap "toggle rec" && exit 0 ;;
    "shot stop")                   say snap stop; exit 0 ;;
    "quick close")                 say quick close; exit 0 ;;
    "quick hush" | "quick hush "?*) [ $# -le 3 ] && { say quick "hush $3"; exit 0; } ;;
    "quick audio" | "quick display" | "quick network" | "quick bluetooth" | "quick power" | \
    "quick calendar" | "quick lighting" | "quick system" | "quick ai" | "quick media" | "quick local")
                                   say quick "toggle $2" && exit 0 ;;
    hud)                           # the console toggles on SIGUSR1; the PID file may be stale, so ask /proc
        pid=''
        read -r pid 2>/dev/null < "$run/hud.pid"
        case "$pid" in
            '' | *[!0-9]*) ;;
            *) tr '\0' ' ' 2>/dev/null < "/proc/$pid/cmdline" | grep -q '/hud\.py ' && kill -USR1 "$pid" 2>/dev/null && exit 0 ;;
        esac ;;
esac
exec "$HOME/.local/bin/digitalis" "$@"
