#!/bin/sh
# Super+Shift+C: hyprpicker, which copies the colour and says which it was. A screen effect changes
# every colour that the picker sees, so it is off while the picker runs.
fx=$(hyprctl getoption decoration:screen_shader | sed -n 's/^str: \(\/.*\)$/\1/p')
if [ -n "$fx" ]; then
    trap 'hyprctl keyword decoration:screen_shader "$fx" >/dev/null' EXIT
    trap 'exit 1' HUP INT TERM
    hyprctl keyword decoration:screen_shader "" >/dev/null
    sleep 0.1                                  # until a frame without it is on the screen
fi
hyprpicker -a -n -f hex
