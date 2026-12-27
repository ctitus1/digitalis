#!/usr/bin/env bash
# DIGITALIS · window title bars (asks for sudo once). install/plugins.sh --undo takes them off again.
#   hyprbars  every window gets a title bar: drag it to move, double-click to maximize,
#             buttons for close · maximize · float/tile · window options
# A plugin depends on Hyprland's exact ABI. This is Ubuntu's prebuilt package, which apt keeps in
# step with the installed Hyprland, so nothing is compiled here.
set -euo pipefail
case "${1:-}" in
  ""|--undo) ;;
  *) echo "usage: install/plugins.sh [--undo]
  Gives every window a title bar with buttons. --undo takes them off." >&2
     [[ "$1" == -h || "$1" == --help ]] && exit 0; exit 2 ;;
esac
p=hyprland-plugin-hyprbars
conf="$HOME/.config/hypr/plugins.conf"
here="$(cd "$(dirname "$0")/.." && pwd)"
[[ -x "$HOME/.local/bin/digitalis" ]] || { echo "plugins.sh: Digitalis isn't installed here yet. Run install/install.sh first." >&2; exit 1; }
# From GNOME or over ssh there is no Hyprland to tell. It reads the file at the next login.
ours='^plugin = .*\/libhypr\(bars\|expo\)\.so$\|^source = ~\/\.config\/digitalis\/current\/plugins\.conf$'     # (0.1 wrote hyprexpo. What else is in it is yours)
live() { [[ -n "${HYPRLAND_INSTANCE_SIGNATURE:-}" ]]; }
if [[ "${1:-}" == --undo ]]; then
  if [[ -L "$conf" ]] || ! grep -qs '^plugin = .*libhyprbars' "$conf" || ! grep -q 'written by install/plugins.sh' "$conf"; then
    echo "There are no title bars of Digitalis's to take off."; exit 0
  fi
  sed -i -e "/$ours/d" "$conf"
  # (apps get the close button of their own header bars back; from GNOME, that's for the next login)
  if live; then "$here/bin/digitalis" apply >/dev/null || true; hyprctl reload >/dev/null; echo "The title bars are off."; else echo "The title bars are off from the next login on."; fi
  echo "  The package $p stays. sudo apt remove $p takes it out."
  exit 0
fi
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
# Move an earlier plugins.conf aside. A link too, or this would write into the file it points to.
if [[ -L "$conf" ]] || { [[ -s "$conf" ]] && ! grep -q 'written by install/plugins.sh' "$conf"; }; then
  aside="$conf.pre-digitalis.$(date +%s)"
  mv "$conf" "$aside"
  echo "  Moved your ${conf/#$HOME/\~} aside, to $(basename "$aside")"
fi
yours="$(grep -v "$ours\|^# written by install/plugins.sh" "$conf" 2>/dev/null || true)"
cat >"$conf" <<CONF
# written by install/plugins.sh. install/plugins.sh --undo turns the title bars off.
plugin = $lib
source = ~/.config/digitalis/current/plugins.conf${yours:+
$yours}
CONF
"$here/bin/digitalis" render >/dev/null
live || { echo "Windows have title bars from the next login to Hyprland on."; exit 0; }
"$here/bin/digitalis" apply >/dev/null || true          # (apps' own close buttons go)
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
