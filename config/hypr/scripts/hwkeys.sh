#!/usr/bin/env bash
# The keys that have an on-screen indicator: volume, microphone, brightness, caps lock, display.
#   hwkeys.sh raise|lower|mute|mic-mute | brightness up|down | caps | display | layout | zoom in|out |
#   keyboard-light up|down|toggle
#
# The key does its job here and writes one line to the indicator's FIFO (widgets/osd), in 2 ms. A
# volume press takes two wpctl calls of about 10 ms: read the level, set the new one. The line goes
# out between them, so the card draws while the second runs. The level also changes if no indicator
# runs, and one is then started for the next press.
#
# Without XDG_RUNTIME_DIR, use the same private folder as bin/digitalis, never a guessable /tmp name.
if [ -d "${XDG_RUNTIME_DIR:-}" ]; then run="$XDG_RUNTIME_DIR/digitalis"; else run="${XDG_CACHE_HOME:-$HOME/.cache}/digitalis/run"; fi
dg="$HOME/.local/bin/digitalis"
sink=@DEFAULT_AUDIO_SINK@ source=@DEFAULT_AUDIO_SOURCE@

# osd LINE: send a line to the indicator, or fail at once.
#
# The indicator writes its PID file once it reads the FIFO. dd opens the FIFO without blocking,
# which bash can't: no reader, or a full pipe, is then an error. A plain write would block the key
# before the volume is set. Opened read-write, the script is its own reader, and a line that nobody
# reads counts as taken: the brightness and display keys then do nothing.
osd() {
  local pid argv
  { read -r pid < "$run/osd.pid"; } 2>/dev/null       # (no newline in the file: read "fails" with pid set)
  [[ $pid =~ ^[0-9]+$ && -p $run/osd.fifo ]] || return 1
  { mapfile -d '' argv < "/proc/$pid/cmdline"; } 2>/dev/null || return 1
  [[ " ${argv[*]} " == *"/osd.py "* ]] || return 1
  dd of="$run/osd.fifo" oflag=nonblock conv=nocreat,notrunc status=none <<< "$*" 2>/dev/null
}
# Start an indicator that has crashed or never ran, without holding up the key. `digitalis osd stop`
# leaves osd.off, which means: don't.
revive() { [[ -e $run/osd.off ]] || { "$dg" osd >/dev/null 2>&1 & disown; }; }

# level NODE: set pct (0.70 -> 70) and muted (0|1) from `wpctl get-volume`
level() {
  local out
  out=$(wpctl get-volume "$1" 2>/dev/null) || return 1          # "Volume: 0.70 [MUTED]"
  [[ $out =~ ([0-9]+)\.([0-9][0-9]) ]] || return 1
  pct=$(( 10#${BASH_REMATCH[1]} * 100 + 10#${BASH_REMATCH[2]} ))
  [[ $out == *MUTED* ]] && muted=1 || muted=0
}
set_volume() { wpctl set-volume "$sink" "$(( $1 / 100 )).$(printf '%02d' $(( $1 % 100 )))"; }
show() { osd "$@" || revive; }

case "${1:-}" in
  raise|lower)
    if ! level "$sink"; then
      # No reading: no output, or wpctl prints something new. Move the level all the same.
      show vol none
      [[ $1 == raise ]] && exec wpctl set-volume -l 1.0 "$sink" 5%+
      exec wpctl set-volume "$sink" 5%-
    fi
    # The keys stop at 100%. If an app set more, raise leaves it: wpctl's own limit (-l 1.0) would
    # pull it down to 100.
    if [[ $1 == raise ]]; then new=$(( pct >= 100 ? pct : (pct + 5 > 100 ? 100 : pct + 5) ))
    else new=$(( pct > 5 ? pct - 5 : 0 )); fi
    # Louder ends the mute, as on other desktops.
    [[ $1 == raise ]] && now=0 || now=$muted
    show vol "$new" "$now"
    # if one of them fails, correct the card
    { [[ $new == "$pct" ]] || set_volume "$new"; } && { [[ $now == "$muted" ]] || wpctl set-mute "$sink" 0; } ||
      { level "$sink" && show vol "$pct" "$muted"; } ;;
  mute)
    if ! level "$sink"; then show vol none; exec wpctl set-mute "$sink" toggle; fi
    show vol "$pct" $(( 1 - muted ))
    wpctl set-mute "$sink" $(( 1 - muted )) || show vol "$pct" "$muted" ;;
  mic-mute)
    # Without a microphone, WirePlumber gives the loudspeakers for it, which the key would mute.
    if [[ $(wpctl inspect "$source" 2>/dev/null) == *'media.class = "Audio/Sink"'* ]]; then show mic none; exit; fi
    if ! level "$source"; then show mic none; exec wpctl set-mute "$source" toggle; fi
    show mic $(( 1 - muted ))
    wpctl set-mute "$source" $(( 1 - muted )) || show mic "$muted" ;;
  brightness)
    [[ ${2:-} == up || ${2:-} == down ]] || { echo "usage: $0 brightness up|down" >&2; exit 2; }
    # The indicator steps the backlight itself: it runs and has a connection to logind. Without it,
    # each repeat of a held key starts Python, which takes 40 ms.
    osd brt "$2" || { revive; exec "$dg" brightness "$2"; } ;;
  caps)
    show caps ;;
  display)
    # The card steps through the choices and applies the one it stops on with `digitalis display`. Wait for it if it's
    # on its way back, because a screen that comes or goes can end any program: without it, each press applies
    # the next choice, a notification names it, and the screen that you look at can go dark.
    osd disp && exit
    revive
    if [[ ! -e $run/osd.off ]]; then
      for ((i = 0; i < 50; i++)); do sleep 0.1; osd disp && exit; done
    fi
    exec "$dg" display next ;;
  layout)
    # The indicator goes to the next layout and names it.
    osd layout || { revive; exec hyprctl switchxkblayout all next; } ;;
  keyboard-light)
    # Where the firmware leaves these keys to the desktop. Many have 2 or 3 steps, some 255.
    for led in /sys/class/leds/*kbd_backlight; do [[ -r $led/max_brightness ]] && break; done
    { read -r max < "$led/max_brightness" && read -r now < "$led/brightness"; } 2>/dev/null || exit 0
    step=$(( max > 10 ? max / 10 : 1 ))
    case "${2:-}" in
      up) new=$(( now + step > max ? max : now + step )) ;;
      down) new=$(( now > step ? now - step : 0 )) ;;
      *) new=$(( now ? 0 : max )) ;;
    esac
    show light $(( new * 100 / max ))
    busctl call org.freedesktop.login1 /org/freedesktop/login1/session/auto org.freedesktop.login1.Session \
      SetBrightness ssu leds "${led##*/}" "$new" >/dev/null || show light $(( now * 100 / max )) ;;
  zoom)
    # from 1 to 8 times, in hundredths: bash has no fractions
    [[ $(hyprctl getoption cursor:zoom_factor) =~ ([0-9]+)\.([0-9][0-9]) ]] || exit 1
    now=$(( 10#${BASH_REMATCH[1]} * 100 + 10#${BASH_REMATCH[2]} ))
    if [[ ${2:-} == out ]]; then new=$(( now * 4 / 5 < 105 ? 100 : now * 4 / 5 )); else new=$(( now * 5 / 4 > 800 ? 800 : now * 5 / 4 )); fi
    exec hyprctl keyword cursor:zoom_factor "$(( new / 100 )).$(printf '%02d' $(( new % 100 )))" >/dev/null ;;
  *) echo "usage: $0 raise|lower|mute|mic-mute | brightness up|down | caps | display | layout | zoom in|out | keyboard-light up|down|toggle" >&2; exit 2 ;;
esac
