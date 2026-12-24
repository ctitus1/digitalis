#!/bin/sh
# DIGITALIS · what a click or a scroll on a workspace tab does (templates/waybar-config.jsonc). In
# the shell, not in digitalis: Python takes ~26 ms to start, and a touchpad scrolls in bursts.
#
#   ws.sh go N        a tab's click: workspace N. On the one you are on it does nothing (asked for
#                     the workspace it is on, Hyprland goes back to the one before:
#                     workspace_back_and_forth), unless the drop-down or the scratchpad is open over
#                     it: that closes, and N is in front again (its tab is drawn as on show, not as
#                     where you are, while the other is open: widgets/common/tabs.py)
#   ws.sh step 1|-1   scrolling over the tabs: the next or the one before of the tabs the bar shows,
#                     round from the last to the first. Hyprland's `workspace e+1` stepped over the
#                     empty 01 … 05 the bar keeps on show, which don't exist until you go there. A
#                     step a mouse wheel's notch, however fast they come; one step a touchpad swipe
#                     (a swipe sends dozens, and ran through every workspace there was), and two for
#                     two however soon the second comes. The bar's shim says which it was
#                     (DIGITALIS_SCROLL) and which swipe (DIGITALIS_SCROLL_GESTURE: one id from the
#                     first scroll to the stop as the fingers lift, or to a 0.5 s pause when that stop
#                     went elsewhere, widgets/bar/waybar-remap.c): the
#                     first command of a swipe steps, the rest of it are let be. Without the shim a
#                     scroll that comes within QUIET of the one before is taken for the same swipe
if [ -d "${XDG_RUNTIME_DIR:-}" ]; then run="$XDG_RUNTIME_DIR/digitalis"; else run="${XDG_CACHE_HOME:-$HOME/.cache}/digitalis/run"; fi

# the focused monitor, its workspace, and the special workspace open over it (nothing if none)
focused() {
    hyprctl monitors | awk '
        /^Monitor /              { out = $2; act = ""; spc = "" }
        /^\tactive workspace: /  { act = $3 }
        /^\tspecial workspace: / { spc = $4; gsub(/[()]/, "", spc); sub(/^special:/, "", spc) }
        /^\tfocused: yes/        { print out, act, spc; exit }'
}

case "${1:-}" in
    go)
        n=${2:?}
        # shellcheck disable=SC2046 # three words: the monitor, the workspace, the special one
        set -- $(focused)
        if [ "${2:-}" != "$n" ]; then
            hyprctl dispatch workspace "$n" >/dev/null
        elif [ -n "${3:-}" ]; then
            hyprctl dispatch togglespecialworkspace "$3" >/dev/null
        fi
        ;;
    step)
        d=${2:?}
        # one at a time: two quick steps both read the workspace they started on, and went to the
        # same one
        mkdir -p "$run"
        # ms since boot, from /proc/uptime (to the hundredth): steady, and no process to start.
        # `date +%s%3N` was the clock: uutils' date (Ubuntu's) gives %3N as the first three digits
        # of the nanoseconds with the leading zeros dropped, so its time ran back and forth by up
        # to 0.9 s and the swipe's steps came through or were lost at random. Read before the lock:
        # when the call came, not when its turn did
        read -r up _ < /proc/uptime
        now=$(( ${up%.*} * 1000 + (1${up#*.} - 100) * 10 ))
        exec 9>"$run/ws-step.lock"
        flock -w 1 9 || exit 0
        gesture=${DIGITALIS_SCROLL_GESTURE:-}
        if [ "${DIGITALIS_SCROLL:-}" = wheel ]; then
            :                                       # a notch: always a step
        elif [ -n "$gesture" ]; then
            # <waybar's pid>.<count>, ten digits each. The waiting calls of two swipes take the lock
            # in no set order, so a swipe's id is only new if its count is past the last one's
            last=
            [ -f "$run/ws-step.gesture" ] && read -r last < "$run/ws-step.gesture"
            case "$gesture.$last" in
                *[!0-9.]*) ;;
                [0-9]*.[0-9]*.[0-9]*.[0-9]*)
                    [ "${gesture%%.*}" != "${last%%.*}" ] || [ $((1${gesture#*.})) -gt $((1${last#*.})) ] || exit 0 ;;
            esac
            echo "$gesture" > "$run/ws-step.gesture"
        else
            QUIET=150                               # ms
            last=
            [ -f "$run/ws-step.last" ] && read -r last < "$run/ws-step.last"
            case "$last" in '' | *[!0-9]*) last=0 ;; esac
            if [ "$last" -gt "$now" ]; then
                [ $((last - now)) -ge 5000 ] || exit 0  # one that came after this ran first: the same swipe
                last=0                              # from before a reboot, or from the old clock
            fi
            echo "$now" > "$run/ws-step.last"
            [ $((now - last)) -ge "$QUIET" ] || exit 0
        fi
        # shellcheck disable=SC2046
        set -- $(focused)
        bar="$run/ws/${1:-none}"                  # that screen's bar: each has room for its own
        cur=${2:-}
        [ -n "$cur" ] || exit 0
        # the numbered tabs on show (an empty line hides a tab), and every workspace there is
        next=$( {
            for f in "$bar"/[0-9]*; do
                [ -f "$f" ] || continue
                line=
                read -r line < "$f" || true
                [ -n "$line" ] && [ "$line" != '{"text": ""}' ] && echo "${f##*/}"
            done
            hyprctl workspaces | awk '/^workspace ID [0-9]+ /{ print $3 }'
            echo "$cur"
        } | sort -n -u | awk -v cur="$cur" -v d="$d" '
            { id[NR] = $1; if ($1 == cur) at = NR }
            END { if (!at) exit; i = at + d; if (i < 1) i = NR; if (i > NR) i = 1; print id[i] }')
        # said to have come from a scroll (an event, as a click's press is in binds.conf): after the
        # window widgets/thaw opens to wake a GTK 4 terminal, it hands the bar the pointer back
        [ -n "$next" ] && [ "$next" != "$cur" ] && hyprctl --batch "dispatch event digitalis:scroll ; dispatch workspace $next" >/dev/null
        ;;
    *)
        echo "usage: ws.sh go N | step 1|-1" >&2
        exit 2
        ;;
esac
exit 0
