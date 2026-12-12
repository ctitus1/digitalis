#!/usr/bin/env bash
# DIGITALIS · link configs into place (no sudo). Safe to re-run.
# Anything already at a target that isn't ours is moved to <name>.pre-digitalis.
set -euo pipefail
REPO="$(cd "$(dirname "$0")/.." && pwd)"
C="$HOME/.config"

link() {  # link <repo-relative src> <absolute dest>
  local src="$REPO/$1" dst="$2"
  mkdir -p "$(dirname "$dst")"
  if [[ -L "$dst" && "$(readlink -f "$dst")" == "$(readlink -f "$src")" ]]; then return; fi
  # a link of ours that points elsewhere in the repo (an older layout) is re-pointed, not backed up
  if [[ -L "$dst" && "$(readlink -f "$dst")" == "$REPO"/* ]]; then
    ln -sfn "$src" "$dst"
    echo "  $dst -> $1"
    return
  fi
  if [[ -e "$dst" || -L "$dst" ]]; then
    mv "$dst" "$dst.pre-digitalis.$(date +%s)"
    echo "  backed up $dst"
  fi
  ln -s "$src" "$dst"
  echo "  $dst -> $1"
}

echo "» linking configs"
# hypridle.conf is not linked: `digitalis idle apply` writes it from the template at login
for f in hyprland.conf rules.conf binds.conf hyprlock.conf hyprlock-safe.conf digitalis.xkb scripts; do
  link "config/hypr/$f" "$C/hypr/$f"
done
# zsh: ~/.zshrc becomes ours only if there is none (or it is ours already); a .zshrc of your own
# stays, and sourcing ours from it gives the prompt and colours. Your own lines go in ~/.zshrc.local
if [[ ! -e "$HOME/.zshrc" || "$(readlink -f "$HOME/.zshrc")" == "$REPO"/* ]]; then
  link config/zsh/.zshrc "$HOME/.zshrc"
else
  echo "  ~/.zshrc is yours and stays: add  source $REPO/config/zsh/.zshrc  to it for the prompt and colours"
fi
if [[ "$(getent passwd "$USER" | cut -d: -f7)" != */zsh ]]; then
  echo "  the terminals run your login shell ($(getent passwd "$USER" | cut -d: -f7)); for zsh: chsh -s /usr/bin/zsh"
fi
link config/gamemode/gamemode.ini "$C/gamemode.ini"
link config/xdg-desktop-portal/hyprland-portals.conf "$C/xdg-desktop-portal/hyprland-portals.conf"
# bin/dg runs bin/digitalis from its bytecode cache: half the start-up time of the script itself
link bin/dg "$HOME/.local/bin/digitalis"
link bin/prime-run "$HOME/.local/bin/prime-run"

# per-machine, untracked. ~/.config/hypr/cards/{igpu,dgpu} (the GPUs, for AQ_DRM_DEVICES) are made by
# `digitalis render` below from what this machine has (widgets/common/hw.py), and again at every render
[[ -e "$C/hypr/local.conf" ]]   || printf '# personal overrides (untracked), sourced last\n' > "$C/hypr/local.conf"
[[ -e "$C/hypr/plugins.conf" ]] || printf '# written by install/plugins.sh\n' > "$C/hypr/plugins.conf"

echo "» rendering templates"
DIGITALIS_REPO="$REPO" "$REPO/bin/digitalis" render
# the mode's cursor: Bibata recoloured into ~/.icons/Digitalis-Cursor (kept as Bibata if that fails)
DIGITALIS_REPO="$REPO" "$REPO/bin/digitalis" cursor >/dev/null || true
cursor=Bibata-Modern-Classic
[[ -e "$HOME/.icons/Digitalis-Cursor/cursors/left_ptr" ]] && cursor=Digitalis-Cursor

echo "» desktop settings (also visible in GNOME)"
# the fonts as the palette names them (palette/spec.toml [fonts]): "ui|mono|size"
IFS='|' read -r ui mono size < <(python3 - "$REPO/palette/digitalis.toml" <<'PY' 2>/dev/null || echo 'Inter|JetBrainsMono Nerd Font|11'
import sys, tomllib
f = tomllib.load(open(sys.argv[1], "rb"))["fonts"]
print(f"{f['ui']}|{f['mono']}|{f['size']}")
PY
)
if command -v gsettings >/dev/null; then
  iface=org.gnome.desktop.interface
  gsettings set $iface color-scheme prefer-dark || true
  # Papirus-Dark unless a Digitalis icon theme (its folders in the accent) is already chosen;
  # `digitalis apply` below moves on from Papirus-Dark to the mode's
  [[ "$(gsettings get $iface icon-theme)" == "'Digitalis-Papirus-"* ]] || gsettings set $iface icon-theme Papirus-Dark || true
  gsettings set $iface cursor-theme "$cursor" || true
  gsettings set $iface font-name "$ui $size" || true
  gsettings set $iface monospace-font-name "$mono $size" || true
fi
# the mode's GTK theme and icon theme, and btop's theme (a mode switch and every login do this too)
DIGITALIS_REPO="$REPO" "$REPO/bin/digitalis" apply || true
# launcher entries (Screenshot, Settings, folders…), GNOME's default apps, Files bookmarks
"$REPO/install/desktop.sh"
echo "done."
