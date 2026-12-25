#!/usr/bin/env bash
# DIGITALIS · window title bars (asks for sudo once).
#   hyprbars  every window gets a title bar: drag it to move, double-click to maximize,
#             buttons for close · maximize · float/tile · window options
# A plugin depends on Hyprland's exact ABI. This is Ubuntu's prebuilt package, which apt keeps in
# step with the installed Hyprland, so nothing is compiled here.
set -euo pipefail
[[ -n "${HYPRLAND_INSTANCE_SIGNATURE:-}" ]] || { echo "plugins.sh: This has to run inside Hyprland. Log in there and run it again." >&2; exit 1; }
p=hyprland-plugin-hyprbars
echo "This gives every window a title bar with buttons, from Ubuntu's package $p."
if [[ "$(dpkg-query -W -f='${db:Status-Status}' "$p" 2>/dev/null)" != installed ]]; then
  log="$(mktemp)"
  trap 'rm -f "$log"' EXIT
  sudo -v
  echo "  Installing it…"
  # shellcheck disable=SC2024 # (the log is the user's own)
  if ! sudo DEBIAN_FRONTEND=noninteractive apt-get -o DPkg::Lock::Timeout=300 install -y "$p" >"$log" 2>&1 </dev/null; then
    tail -n 8 "$log" >&2
    echo "plugins.sh: apt couldn't install it, and says why above. Nothing changed." >&2
    exit 1
  fi
  # the package added here, for install/uninstall.sh to name
  state="${XDG_STATE_HOME:-$HOME/.local/state}/digitalis/install.state"
  mkdir -p "$(dirname "$state")"
  grep -qxF "package $p" "$state" 2>/dev/null || echo "package $p" >>"$state"
fi
lib="$(grep -m1 'libhyprbars\.so$' < <(dpkg -L "$p"))"
conf="$HOME/.config/hypr/plugins.conf"
# Move an earlier plugins.conf aside. A link too, or this would write into the file it points to.
if [[ -L "$conf" ]] || { [[ -s "$conf" ]] && ! grep -q 'written by install/plugins.sh' "$conf"; }; then
  aside="$conf.pre-digitalis.$(date +%s)"
  mv "$conf" "$aside"
  echo "  Moved your ${conf/#$HOME/\~} aside, to $(basename "$aside")"
fi
cat >"$conf" <<CONF
# written by install/plugins.sh. Empty this file and run \`hyprctl reload\` to turn the title bars off.
plugin = $lib
source = ~/.config/digitalis/current/plugins.conf
CONF
"$(dirname "$0")/../bin/digitalis" render >/dev/null
hyprctl reload >/dev/null
for _ in {1..20}; do
  if grep -q hyprbars < <(hyprctl plugin list); then
    if grep . < <(hyprctl configerrors); then echo "plugins.sh: Hyprland doesn't accept those lines." >&2; exit 1; fi
    echo "Windows have title bars now."
    exit 0
  fi
  sleep 0.25
done
echo "plugins.sh: Hyprland didn't load $lib. After an update of Hyprland, log out and in, and run this again." >&2
exit 1
