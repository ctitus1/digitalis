#!/usr/bin/env bash
# DIGITALIS · keyboard lighting access (asks for your password once).
# Lets your logged-in user write HID feature reports to the MSI MysticLight
# controller (USB 0db0:1605) so `digitalis kbd` works without root.
#
#   install/keyboard.sh          set it up
#   install/keyboard.sh --undo   take the rule away again (install/uninstall.sh runs this)
#
# The root part re-runs this script with --as-root: through sudo in a terminal, or
# through pkexec (a graphical password prompt from the polkit agent) when there is
# no terminal to ask in, e.g. from a launcher or Claude Code's `!`.
set -euo pipefail
self=$(readlink -f "$0")
rule=/etc/udev/rules.d/70-digitalis-mysticlight.rules

case "${1:-}" in
    ""|--as-root|--undo|--undo-as-root) ;;
    *) echo "usage: install/keyboard.sh [--undo]" >&2; exit 2 ;;
esac

if [ "${1:-}" = "--as-root" ] || [ "${1:-}" = "--undo-as-root" ]; then
    [ "$(id -u)" -eq 0 ] || { echo "keyboard.sh: $1 needs root" >&2; exit 1; }
    if [ "$1" = "--undo-as-root" ]; then
        rm -f "$rule"
    else
        echo 'SUBSYSTEM=="hidraw", ATTRS{idVendor}=="0db0", ATTRS{idProduct}=="1605", TAG+="uaccess"' > "$rule"
    fi
    udevadm control --reload
    # --attr-match only sees the hidraw node's own attributes (it has no idVendor), so re-run
    # the rules for every hidraw node instead; this changes nothing on devices the rule skips.
    udevadm trigger --action=change --subsystem-match=hidraw
    udevadm settle
    exit 0
fi

as_root=--as-root
if [ "${1:-}" = "--undo" ]; then
    [ -e "$rule" ] || { echo "keyboard: no rule to remove"; exit 0; }
    as_root=--undo-as-root
fi
if sudo -n true 2>/dev/null; then
    sudo "$self" "$as_root"                      # sudo already unlocked: no prompt
elif [ -t 0 ] && command -v sudo >/dev/null; then
    sudo "$self" "$as_root"                      # a terminal: sudo asks here
elif command -v pkexec >/dev/null; then
    echo "Asking for your password in a dialog (polkit)…"
    pkexec "$self" "$as_root"
else
    echo "keyboard.sh: no terminal for sudo and no pkexec; run it in a terminal" >&2
    exit 1
fi
if [ "$as_root" = --undo-as-root ]; then
    echo "keyboard: $rule removed (the board keeps its last colours until it is power-cycled)"
    exit 0
fi
sleep 1
python3 "$(dirname "$self")/../widgets/kbd/kbd.py" probe
