#!/usr/bin/env bash
# DIGITALIS · keyboard lighting access (asks for your password once).
# Lets the logged-in user write HID feature reports to the MSI MysticLight controller (USB 0db0:1605),
# so that `digitalis kbd` works without root.
#
#   install/keyboard.sh          set it up
#   install/keyboard.sh --undo   remove the rule (install/uninstall.sh runs this)
#
# The root part runs this script again with --as-root: through sudo in a terminal, or else through
# pkexec, whose password window comes from the polkit agent.
set -euo pipefail
self=$(readlink -f "$0")
rule=/etc/udev/rules.d/70-digitalis-mysticlight.rules

case "${1:-}" in
    ""|--as-root|--undo|--undo-as-root) ;;
    *) echo "usage: install/keyboard.sh [--undo]" >&2; exit 2 ;;
esac

if [ "${1:-}" = "--as-root" ] || [ "${1:-}" = "--undo-as-root" ]; then
    [ "$(id -u)" -eq 0 ] || { echo "keyboard.sh: $1 is the part that runs as root.
  Run install/keyboard.sh or install/keyboard.sh --undo, which asks for your password." >&2; exit 1; }
    if [ "$1" = "--undo-as-root" ]; then
        rm -f "$rule"
    else
        echo 'SUBSYSTEM=="hidraw", ATTRS{idVendor}=="0db0", ATTRS{idProduct}=="1605", TAG+="uaccess"' > "$rule"
    fi
    udevadm control --reload
    # --attr-match sees only the hidraw node's own attributes, and idVendor isn't one. So run the
    # rules again for every hidraw node. Devices that the rule doesn't match stay as they are.
    udevadm trigger --action=change --subsystem-match=hidraw
    udevadm settle
    exit 0
fi

as_root=--as-root
if [ -z "${1:-}" ]; then
    found=
    for d in /sys/bus/usb/devices/*; do
        [ "$(cat "$d/idVendor" 2>/dev/null):$(cat "$d/idProduct" 2>/dev/null)" = 0db0:1605 ] && found=1
    done
    [ -n "$found" ] || { echo "keyboard.sh: There's no keyboard here that Digitalis can light. It knows MSI's MysticLight boards, USB 0db0:1605." >&2; exit 1; }
fi
if [ "${1:-}" = "--undo" ]; then
    [ -e "$rule" ] || { echo "  There's no keyboard rule to remove"; exit 0; }
    as_root=--undo-as-root
fi
if sudo -n true 2>/dev/null; then
    sudo "$self" "$as_root"                      # sudo already unlocked: no prompt
elif [ -t 0 ] && command -v sudo >/dev/null; then
    sudo "$self" "$as_root"                      # a terminal: sudo asks here
elif command -v pkexec >/dev/null; then
    echo "Asking for your password in a window…"
    pkexec "$self" "$as_root"
else
    echo "keyboard.sh: This needs your password, and there's no terminal and no pkexec to ask with. Run it in a terminal." >&2
    exit 1
fi
if [ "$as_root" = --undo-as-root ]; then
    echo "  Removed $rule
  The keys may go on showing their last colours."
    exit 0
fi
sleep 1
/usr/bin/python3 "$(dirname "$self")/../widgets/kbd/kbd.py" probe
