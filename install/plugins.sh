#!/usr/bin/env bash
# DIGITALIS · window title bars (asks for sudo once).
#   hyprbars  every window gets a title bar: drag it to move, double-click to maximize,
#             buttons for close · maximize · float/tile · window options
#   hyprexpo  a live grid of every workspace. Installed and loaded, but no key opens it (Super+Tab is
#             the Digitalis overview, widgets/overview): `hyprctl dispatch hyprexpo:expo toggle`
# Uses Ubuntu's prebuilt plugins: apt keeps them matched to the installed Hyprland
# (they depend on its exact ABI), so nothing is compiled and upgrades stay in step.
set -euo pipefail
[[ -n "${HYPRLAND_INSTANCE_SIGNATURE:-}" ]] || { echo "run this from inside Hyprland"; exit 1; }
pkgs=(hyprland-plugin-hyprbars hyprland-plugin-hyprexpo)
new=()
for p in "${pkgs[@]}"; do [[ "$(dpkg-query -W -f='${db:Status-Status}' "$p" 2>/dev/null)" == installed ]] || new+=("$p"); done
sudo apt-get install -y "${pkgs[@]}"
# the packages this added, for install/uninstall.sh to name
state="${XDG_STATE_HOME:-$HOME/.local/state}/digitalis/install.state"
mkdir -p "$(dirname "$state")"
for p in "${new[@]}"; do grep -qxF "package $p" "$state" 2>/dev/null || echo "package $p" >> "$state"; done
dir=$(dirname "$(dpkg -L hyprland-plugin-hyprbars | grep -m1 'libhyprbars\.so$')")
cat > "$HOME/.config/hypr/plugins.conf" <<CONF
# written by install/plugins.sh. Empty this file and run \`hyprctl reload\` to turn the plugins off.
plugin = $dir/libhyprbars.so
plugin = $dir/libhyprexpo.so
source = ~/.config/digitalis/current/plugins.conf
CONF
"$(dirname "$0")/../bin/digitalis" render >/dev/null
hyprctl reload >/dev/null
sleep 1
hyprctl plugin list
hyprctl configerrors
echo "title bars are on (hyprexpo is loaded, unbound: hyprctl dispatch hyprexpo:expo toggle)"
