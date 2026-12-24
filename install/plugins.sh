#!/usr/bin/env bash
# DIGITALIS · window title bars (asks for sudo once).
#   hyprbars  every window gets a title bar: drag it to move, double-click to maximize,
#             buttons for close · maximize · float/tile · window options
#   hyprexpo  a live grid of every workspace. Installed and loaded, but without a key:
#             `hyprctl dispatch hyprexpo:expo toggle` (Super+Tab opens widgets/overview)
# Plugins depend on Hyprland's exact ABI. These are Ubuntu's prebuilt packages, which apt keeps in
# step with the installed Hyprland, so nothing is compiled here.
set -euo pipefail
[[ -n "${HYPRLAND_INSTANCE_SIGNATURE:-}" ]] || { echo "plugins.sh: This has to run inside Hyprland. Log in there and run it again." >&2; exit 1; }
pkgs=(hyprland-plugin-hyprbars hyprland-plugin-hyprexpo)
new=()
for p in "${pkgs[@]}"; do [[ "$(dpkg-query -W -f='${db:Status-Status}' "$p" 2>/dev/null)" == installed ]] || new+=("$p"); done
sudo apt-get install -y "${pkgs[@]}"
# the packages added here, for install/uninstall.sh to name
state="${XDG_STATE_HOME:-$HOME/.local/state}/digitalis/install.state"
mkdir -p "$(dirname "$state")"
for p in "${new[@]}"; do grep -qxF "package $p" "$state" 2>/dev/null || echo "package $p" >> "$state"; done
dir=$(dirname "$(grep -m1 'libhyprbars\.so$' < <(dpkg -L hyprland-plugin-hyprbars))")
conf="$HOME/.config/hypr/plugins.conf"
# Move an earlier plugins.conf aside. A link too, or this would write into the file it points to.
if [[ -L "$conf" ]] || { [[ -e "$conf" ]] && ! grep -q 'written by install/plugins.sh' "$conf"; }; then
  aside="$conf.pre-digitalis.$(date +%s)"
  mv "$conf" "$aside"
  echo "  Moved your ${conf/#$HOME/\~} aside, to $(basename "$aside")"
fi
cat > "$conf" <<CONF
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
echo "Windows have title bars now.
The workspace grid of hyprexpo came along. It has no key: hyprctl dispatch hyprexpo:expo toggle"
