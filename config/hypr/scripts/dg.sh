#!/bin/sh
# DIGITALIS · `digitalis`, without starting Python for the words a resident widget only has to hear:
#   overview [toggle|open|close] · shot [ui|region|screen|window|record|stop] · quick PANEL|close|hush KEY · hud
#   snap l|r|u|d · equalize (both in widgets/zones)
#   close (Super+Q): asks Hyprland to close the window, then digitalis does the rest
#   special dropdown|scratch (Super+`, Super+S) and take dropdown|scratch (Super+Alt with them): only
#   here, bin/digitalis has no such words
# nc sends a word to the widget's socket in 1 ms. Python takes 26 ms to start, which is most of the
# wait between Super+Tab and the overview. Everything else goes to digitalis, and so do these words if
# the widget doesn't answer: digitalis then starts it. Keep them in step with lib/digitalis/residents.py.
#
# Without XDG_RUNTIME_DIR, use the same private folder as bin/digitalis, never a guessable /tmp name.
if [ -d "${XDG_RUNTIME_DIR:-}" ]; then run="$XDG_RUNTIME_DIR/digitalis"; else run="${XDG_CACHE_HOME:-$HOME/.cache}/digitalis/run"; fi
say() { printf %s "$2" | nc -U -N -w 1 "$run/$1.sock" 2>/dev/null; }
# The kernel takes a word for a widget that hangs, and nc succeeds. So ask for a sign of life after it.
# Without one, digitalis looks closer: heard() in lib/digitalis/residents.py. It must not send the word
# again, as a widget that is only busy still gets it.
heard() { [ -n "$(printf ping | nc -U -N -w 1 "$run/$1.sock" 2>/dev/null)" ] && exit 0; export DIGITALIS_TOLD=1; }
case "$*" in
    overview | "overview toggle")  say overview toggle && heard overview ;;
    "overview open")               say overview open && heard overview ;;
    "overview close")              say overview close; exit 0 ;;       # not running: nothing to close
    shot | "shot ui")              say snap "toggle shot" && heard snap ;;
    "shot region" | "shot area")   say snap "toggle shot area" && heard snap ;;
    "shot screen" | "shot full")   say snap screen && heard snap ;;
    "shot window")                 say snap window && heard snap ;;
    "shot record" | "shot rec")    say snap "toggle rec" && heard snap ;;
    "shot stop")                   say snap stop; exit 0 ;;
    "snap l" | "snap r" | "snap u" | "snap d" | equalize)
                                   say zones "$*" && heard zones ;;
    "quick close")                 say quick close; exit 0 ;;
    "quick hush" | "quick hush "?*) [ $# -le 3 ] && { say quick "hush $3"; exit 0; } ;;
    "quick audio" | "quick display" | "quick network" | "quick bluetooth" | "quick power" | \
    "quick calendar" | "quick lighting" | "quick screens" | "quick system" | "quick ai" | "quick media" | "quick local")
                                   say quick "toggle $2" && heard quick ;;
    close)                         # Super+Q: the window is asked to close at once (hyprctl: 2 ms, where
                                   # Python takes 26). digitalis then follows it and quits a program
                                   # that stays in the tray (lib/digitalis/closing.py).
        # As JSON, where a line break in a title is written \n: in the plain answer, the lines of a
        # title look like Hyprland's own, and an app in a sandbox could have a command run here.
        w=$(hyprctl -j activewindow 2>/dev/null)
        of() { printf '%s\n' "$w" | sed -n "s/^[[:space:]]*\"$1\": $2,\{0,1\}\$/\1/p"; }
        a=$(of address '"0x\([0-9a-f]\{1,\}\)"')
        [ -n "$a" ] || exit 0
        p=$(of pid '\([0-9]\{1,\}\)')
        c=$(of class '"\(.*\)"')
        case $c in
            steam)                 # Steam empties a window it is asked to close and keeps it up for
                                   # 0.2 to 2 s, as a hollow frame. So it is hidden with the request
                                   # (CLOSE_HIDE in lib/digitalis/closing.py). If it is still there
                                   # later, it is shown again.
                back=$(of id '\(-\{0,1\}[0-9]\{1,\}\)')      # its workspace
                case $back in -*) back=$(of name '"\(.*\)"') ;; esac
                hyprctl --batch "dispatch closewindow address:0x$a ; dispatch movetoworkspacesilent special:digitalis-closing,address:0x$a" >/dev/null 2>&1
                exec "$HOME/.local/bin/digitalis" close --after "0x$a" "${p:-0}" "$c" "$back" ;;
        esac
        hyprctl dispatch closewindow "address:0x$a" >/dev/null 2>&1
        exec "$HOME/.local/bin/digitalis" close --after "0x$a" "${p:-0}" "$c" ;;
    "special scratch" | "special dropdown" | "special dropdown "?*)
                                   # Show the scratchpad or the drop-down, or put it away.
        name=$2
        shift 2                    # what is left: the drop-down's terminal (binds.conf: $dropdown)
        # Read what the focused screen shows over its workspace ("()" for nothing) and the window to
        # tag. That window gets the tag digitalis-under, which dims it (rules.conf), in the same
        # batch that opens the special workspace. If modal.py tags it a moment later, its border is
        # already fading to the unfocused grey, and Hyprland's second change jumps 70 to 80% of the
        # way in one frame.
        #
        # Never tagged: a window on a special workspace, and a pinned one, which stays in front.
        f=$(hyprctl --batch "monitors ; activewindow" 2>/dev/null | awk '
            /^Monitor /                { spc = ""; id = "" }
            /^\tspecial workspace: /   { id = $3; spc = $4 }
            /^\tfocused: yes/          { front = spc; fid = id }
            /^Window [0-9a-f]+ -> /    { win = $2; ws = ""; pin = "" }
            win != "" && ws == ""  && /^\tworkspace: / { ws = $2 }
            win != "" && pin == "" && /^\tpinned: /    { pin = $2 }
            END { print (front == "" ? "()" : front), (fid == "0" && win != "" && ws + 0 > 0 && pin == "0" ? win : "-") }')
        front=${f% *} a=${f#* }
        cmds="dispatch togglespecialworkspace $name"
        if [ "$front" != "(special:$name)" ]; then
            [ "${a:--}" = - ] || cmds="dispatch tagwindow +digitalis-under address:0x$a ; $cmds"
            # Start the terminal only for a drop-down that exists and is empty, such as one that
            # shows on another screen. If the toggle makes the drop-down, Hyprland starts its own
            # (on-created-empty in hyprland.conf). If any window is already there, that window is
            # what appears.
            if [ "$name" = dropdown ] && [ $# -gt 0 ] && hyprctl workspaces 2>/dev/null | awk '
                    /^workspace ID -?[0-9]+ \(special:dropdown\)/ { here = 1; next }
                    /^workspace ID /                              { here = 0 }
                    here && /^\twindows: /                        { made = 1; n = $2 }
                    END { exit !(made && n == 0) }'; then
                cmds="$cmds ; dispatch exec [workspace special:dropdown] $*"
            fi
        fi
        hyprctl --batch "$cmds" >/dev/null
        # An empty scratchpad looks like a dimmed screen and nothing else, so the indicator names
        # it. The checks of its PID file and FIFO are those of hwkeys.sh. Without it, nothing is
        # said.
        if [ "$name" = scratch ] && [ -p "$run/osd.fifo" ]; then
            say='scratch away'
            [ "$front" = "(special:scratch)" ] || say=$(hyprctl workspaces 2>/dev/null | awk '
                /^workspace ID -?[0-9]+ \(special:scratch\)/ { here = 1; next }
                /^workspace ID /                             { here = 0 }
                here && /^\twindows: /                       { n = $2 }
                END { if (n + 0 == 0) print "scratch" }')
            pid=''
            read -r pid 2>/dev/null < "$run/osd.pid"
            case "$say/$pid" in
                /* | */ | */*[!0-9]*) ;;
                *) tr '\0' ' ' 2>/dev/null < "/proc/$pid/cmdline" | grep -q '/osd\.py ' &&
                       echo "$say" | dd of="$run/osd.fifo" oflag=nonblock conv=nocreat,notrunc status=none 2>/dev/null ;;
            esac
        fi
        exit 0 ;;                  # (a word for this script alone: bin/digitalis has no `special`)
    "take scratch" | "take dropdown")
                                   # Put the window there. From there, bring it back to the workspace
                                   # behind, which Hyprland then shows, with the window in focus.
        # A title can have lines that look like Hyprland's own, so nothing about the screens is read
        # after it.
        t=$(hyprctl --batch "monitors ; activewindow" 2>/dev/null | awk -v there="(special:$2)" '
            win == "" && /^Monitor /             { id = $NF; sub(/\):$/, "", id) }
            win == "" && /^\tactive workspace: / { n = $3; sub(/^[^(]*\(/, ""); sub(/\)$/, ""); behind[id] = n > 0 ? n : "name:" $0 }
            win == "" && /^Window [0-9a-f]+ -> / { win = $2 }
            win != "" && ws == ""  && /^\tworkspace: / { ws = $3 }
            win != "" && mon == "" && /^\tmonitor: /   { mon = $2 }
            END { if (win != "") print (ws == there ? behind[mon] : "") ",address:0x" win }')
        case $t in
            '') exit 0 ;;          # no window
            ,*) case $2 in scratch) how=movetoworkspacesilent ;; *) how=movetoworkspace ;; esac
                t="special:$2$t" ;;
            *)  how=movetoworkspace ;;
        esac
        hyprctl dispatch $how "$t" >/dev/null 2>&1
        exit 0 ;;
    hud)                           # the console toggles on SIGUSR1; the PID file may be stale, so ask /proc
        pid=''
        read -r pid 2>/dev/null < "$run/hud.pid"
        case "$pid" in
            '' | *[!0-9]*) ;;
            *) tr '\0' ' ' 2>/dev/null < "/proc/$pid/cmdline" | grep -q '/hud\.py ' && kill -USR1 "$pid" 2>/dev/null && heard hud ;;
        esac ;;
esac
exec "$HOME/.local/bin/digitalis" "$@"
