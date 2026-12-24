# Third-party material

Digitalis uses the [GNU General Public License, version 3 or later](LICENSE).
The installer obtains the fonts and themes separately.
The repository includes [control points for the Teapot wallpaper](widgets/wall/meshbake.py#L1320) from Martin Newell's 1975 model, in the form used by GLUT.

<a id="recoloured-on-your-machine-generated-never-shipped"></a>
## Themes generated locally

The original licences apply to the material in each generated theme.
The cursor, icon and per-mode GTK themes credit their sources in `index.theme`.

| Source | Ubuntu package | Licence | Local theme |
|---|---|---|---|
| [Bibata Modern Classic](https://github.com/ful1e5/Bibata_Cursor) | `bibata-cursor-theme` | GPL-3.0 | `Digitalis-Cursor` links to the recoloured cursors under `~/.icons/` |
| [Papirus](https://github.com/PapirusDevelopmentTeam/papirus-icon-theme) | `papirus-icon-theme` | GPL-3.0 | `Digitalis-Papirus-<colour>` copies the closest matching folder and place icons and inherits the rest from Papirus-Dark |
| [Yaru-dark](https://github.com/ubuntu/yaru) | `yaru-theme-gtk` | GPL-3.0-or-later | `Digitalis-<mode>` and `Digitalis-panels` use adapted GTK 3 and GTK 4 stylesheets linked to Yaru's image resources |

The optional login screen also uses a Bibata cursor theme, `Digitalis-Cursor-Login`.
Yaru's icons and sounds have a separate licence, CC-BY-SA-4.0.

<a id="fonts-installed-never-shipped"></a>
## Installed fonts

| Font | Installed from | Font licence |
|---|---|---|
| [Inter](https://rsms.me/inter/) | Ubuntu `fonts-inter` | SIL OFL 1.1 |
| [JetBrains Mono](https://www.jetbrains.com/lp/mono/) | Ubuntu `fonts-jetbrains-mono` | SIL OFL 1.1 |
| [Noto CJK](https://github.com/notofonts/noto-cjk) | Ubuntu `fonts-noto-cjk` | SIL OFL 1.1 |
| [JetBrainsMono Nerd Font](https://github.com/ryanoasis/nerd-fonts/releases/tag/v3.5.1) | Nerd Fonts v3.5.1, `JetBrainsMono.tar.xz` | SIL OFL 1.1 for JetBrains Mono, separate glyph licences |
| [Symbols Nerd Font](https://github.com/ryanoasis/nerd-fonts/releases/tag/v3.5.1) | Nerd Fonts v3.5.1, `NerdFontsSymbolsOnly.tar.xz` | Separate licences for each glyph set |
| [Barlow Semi Condensed](https://github.com/jpt/barlow) | [Google Fonts at the pinned revision](https://github.com/google/fonts/tree/a04e6ec99c9aed70c07bcefd8ef4de8b17673cdc/ofl/barlowsemicondensed) | SIL OFL 1.1 |

The table lists the licences in the fonts themselves where available.
Ubuntu also lists Apache-2.0 in its package notices for Inter and JetBrains Mono.

The [font installer](install/fonts.sh) skips families already present and checks each download against its pinned SHA-256 checksum.
[Nerd Fonts](https://github.com/ryanoasis/nerd-fonts/tree/v3.5.1) licenses its scripts under MIT.

## Methods and references

- Digitalis builds its OKLCH colour scales from Björn Ottosson's [Oklab](https://bottosson.github.io/posts/oklab/).
- The [blue-noise texture generator](tools/bluenoise.py) uses Robert Ulichney's void-and-cluster method.
- The [contrast report](palette/report.md) scores text using [APCA-W3](https://github.com/Myndex/apca-w3) 0.0.98G-4g by Andrew Somers of Myndex Research.
  It scores edges by OKLCH lightness difference and lists WCAG 2 contrast ratios for comparison.
- The [MSI MysticLight protocol](docs/keyboard/README.md) draws on related controllers documented by [OpenRGB](https://gitlab.com/CalcProgrammer1/OpenRGB).
  [Issue #4852](https://gitlab.com/CalcProgrammer1/OpenRGB/-/issues/4852) concerns this controller.
  Digitalis uses no OpenRGB code.

NVIDIA's developer tools and the Foxglove robotics app inspired the appearance of Digitalis.
Digitalis has no affiliation with NVIDIA, Foxglove, Canonical, MSI or Anthropic.
Their trademarks belong to their respective owners.
