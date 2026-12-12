# Third-party material

Digitalis is licensed under the GNU General Public License, version 3 or (at your option) any later
version (`LICENSE`). It ships no third-party files. What it builds on is installed from Ubuntu's
archive or downloaded at install time, from pinned releases checked against their SHA-256
(`install/fonts.sh`), and some of it is recoloured on your machine, where it stays.

## Recoloured on your machine (generated, never shipped)

| Upstream | Licence | What Digitalis makes from it |
|---|---|---|
| [Bibata Modern Classic](https://github.com/ful1e5/Bibata_Cursor) cursors (Ubuntu: `bibata-cursor-theme`) | GPL-3.0 | The mode's cursor, recoloured by `palette/cursor.py` into `~/.icons/Digitalis-Cursor*` |
| [Papirus](https://github.com/PapirusDevelopmentTeam/papirus-icon-theme) icons (Ubuntu: `papirus-icon-theme`) | GPL-3.0 | `Digitalis-Papirus-*`: Papirus-Dark with its folder icons in the accent's nearest colour (`palette/icons.py`) |
| [Yaru](https://github.com/ubuntu/yaru) GTK theme (Ubuntu: `yaru-theme-gtk`) | GPL-3.0-or-later; its icons and sounds CC-BY-SA-4.0 | `Digitalis-<mode>`: Yaru-dark's stylesheet with its colours moved onto the mode's (`palette/gtktheme.py`) |

The generated themes are under their upstream's licence and name the theme they come from in their `index.theme`.

## Fonts (installed, never shipped)

| Font | Licence | From |
|---|---|---|
| [Inter](https://rsms.me/inter/) | SIL OFL 1.1 | Ubuntu: `fonts-inter` |
| [JetBrains Mono](https://www.jetbrains.com/lp/mono/) | SIL OFL 1.1 | Ubuntu: `fonts-jetbrains-mono` |
| [JetBrainsMono Nerd Font](https://github.com/ryanoasis/nerd-fonts) | SIL OFL 1.1 (font); MIT (Nerd Fonts' scripts); its glyph sets each their own | Nerd Fonts v3.5.1, `install/fonts.sh` |
| [Barlow Semi Condensed](https://github.com/jpt/barlow) | SIL OFL 1.1 | google/fonts, pinned commit, `install/fonts.sh` |

## Methods and references

- Contrast scores: APCA (APCA-W3 0.0.98G-4g constants) after Andrew Somers / Myndex Research,
  [github.com/Myndex/apca-w3](https://github.com/Myndex/apca-w3); WCAG 2 contrast ratio.
- Colour space: OKLCH, after Björn Ottosson's [Oklab](https://bottosson.github.io/posts/oklab/).
- Keyboard lighting (`widgets/kbd`): the MSI MysticLight protocol was inferred from sibling
  controllers documented by the [OpenRGB](https://gitlab.com/CalcProgrammer1/OpenRGB) project
  ([issue #4852](https://gitlab.com/CalcProgrammer1/OpenRGB/-/issues/4852)); no OpenRGB code is used.
- The look follows NVIDIA's developer tools and the Foxglove robotics app. Digitalis is not
  affiliated with NVIDIA, Foxglove, Canonical, MSI or Anthropic; their names are their trademarks.
