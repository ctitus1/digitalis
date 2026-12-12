#!/usr/bin/env bash
# DIGITALIS · user fonts (no sudo) -> ~/.local/share/fonts/digitalis
#   JetBrainsMono Nerd Font   terminals, code, icons
#   Symbols Nerd Font         icons that take their own width (the bar)
#   Barlow Semi Condensed     display: clocks, labels, small caps (a DIN-like grotesk)
# Inter (UI text) comes from apt: fonts-inter.
#
# Every download is pinned and checked: a Nerd Fonts release tag and a google/fonts commit, each file
# against the SHA-256 below (the Nerd Fonts ones are the release's own SHA-256.txt). The bar's icon
# sizes (widgets/bar/tabs.py) were measured against these exact files, and a later release with
# other metrics would misalign them. A font that is already installed (by this or anything else) is
# left alone. A failed download is reported and the rest carries on: the desktop falls back to other
# fonts until this is run again.
set -euo pipefail
NF_TAG=v3.5.1
NF_URL="https://github.com/ryanoasis/nerd-fonts/releases/download/$NF_TAG"
GF_COMMIT=a04e6ec99c9aed70c07bcefd8ef4de8b17673cdc
GF_URL="https://raw.githubusercontent.com/google/fonts/$GF_COMMIT/ofl/barlowsemicondensed"
declare -A SHA=(
  [JetBrainsMono.tar.xz]=04d5e8f903693f9dd13e16f867e994834e681eb3c72c0d337a770dcda09010cf
  [NerdFontsSymbolsOnly.tar.xz]=01172f37db8543edb102e5cb5c64101c9f4686630804d49b419aa07b23a69996
  [BarlowSemiCondensed-Light.ttf]=cc4a1ad3d68ec017a79b098228e76c722ed92e5e791978467c76437186f22a03
  [BarlowSemiCondensed-Regular.ttf]=e8c7242f612b13d026e18a94b63b0fd079e91a3faf009d1b6981dbb5f16d1153
  [BarlowSemiCondensed-Medium.ttf]=4998b693a190b76f2b11315844345a8546c1e2e6a320905507a9eed04edf8b48
  [BarlowSemiCondensed-SemiBold.ttf]=bd299f4bc5b44d30be8d42e9bad3a5df7d66af1cd55d0ed72a8b8916360a1424
  [BarlowSemiCondensed-Bold.ttf]=5bd6757e459a110da81b44532f0f43058e2dab2401688abca84f2fdbde193cbb
)
dest="${XDG_DATA_HOME:-$HOME/.local/share}/fonts/digitalis"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
mkdir -p "$dest"
failed=()

# fc-list's own query: 0 when a font of that family is installed. (`fc-list | grep -q` is always
# false under pipefail: grep stops at the first match and fc-list dies of SIGPIPE.)
have() { fc-list -q "$1"; }

fetch() {  # fetch URL FILE: download into $work and check it against SHA; 0 = good
  local name; name="$(basename "$2")"
  if ! curl -fsSL --retry 2 -o "$2" "$1"; then
    echo "  couldn't download $name (offline?)" >&2
    return 1
  fi
  if ! printf '%s  %s\n' "${SHA[$name]}" "$2" | sha256sum -c --quiet - >/dev/null 2>&1; then
    echo "  $name doesn't match its checksum: not installed" >&2
    return 1
  fi
}

if ! have "JetBrainsMono Nerd Font"; then
  echo "» JetBrainsMono Nerd Font ($NF_TAG)"
  mkdir -p "$work/jbm"
  if fetch "$NF_URL/JetBrainsMono.tar.xz" "$work/jbm/JetBrainsMono.tar.xz" &&
     tar -xJf "$work/jbm/JetBrainsMono.tar.xz" -C "$work/jbm" &&
     [[ -n "$(find "$work/jbm" -name 'JetBrainsMonoNerdFont-*.ttf' -print -quit)" ]]; then
    find "$work/jbm" -name 'JetBrainsMonoNerdFont-*.ttf' -exec cp {} "$dest/" \;
  else
    failed+=("JetBrainsMono Nerd Font")
  fi
fi

# icons that take their own width (the bar's workspace tabs): JetBrainsMono Nerd Font's are drawn
# up to 6 px wider than the space they take, so they spill into whatever follows
if ! have "Symbols Nerd Font"; then
  echo "» Symbols Nerd Font ($NF_TAG)"
  mkdir -p "$work/sym"
  if fetch "$NF_URL/NerdFontsSymbolsOnly.tar.xz" "$work/sym/NerdFontsSymbolsOnly.tar.xz" &&
     tar -xJf "$work/sym/NerdFontsSymbolsOnly.tar.xz" -C "$work/sym" &&
     [[ -n "$(find "$work/sym" -name SymbolsNerdFont-Regular.ttf -print -quit)" ]]; then
    find "$work/sym" -name SymbolsNerdFont-Regular.ttf -exec cp {} "$dest/" \;
  else
    failed+=("Symbols Nerd Font")
  fi
fi

if ! have "Barlow Semi Condensed"; then
  echo "» Barlow Semi Condensed"
  mkdir -p "$work/barlow"
  ok=1
  for w in Light Regular Medium SemiBold Bold; do
    fetch "$GF_URL/BarlowSemiCondensed-$w.ttf" "$work/barlow/BarlowSemiCondensed-$w.ttf" || { ok=0; break; }
  done
  # all five weights or none: the boot art and the bar ask for each of them by name
  if ((ok)); then cp "$work"/barlow/*.ttf "$dest/"; else failed+=("Barlow Semi Condensed"); fi
fi

fc-cache -f "$dest" >/dev/null
fc-list : family | tr "," "\n" | grep -xE "JetBrainsMono Nerd Font|Symbols Nerd Font|Barlow Semi Condensed" | sort -u || true
if ((${#failed[@]})); then
  list="$(printf '%s, ' "${failed[@]}")"
  echo "fonts: not installed: ${list%, }. Run install/fonts.sh again when online." >&2
  exit 1
fi
