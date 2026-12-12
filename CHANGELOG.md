# Changelog

All notable changes to Digitalis. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and versions follow [Semantic Versioning](https://semver.org/).

## [0.1.0] - 2026-12-12

First public release, for Ubuntu 26.04 LTS and its Hyprland 0.53.

### Added

- Modes: SODIUM, RADIUM, ARGON, NEON, LITHIUM, IRIDIUM and custom hues, each one accent on graphite,
  built in OKLCH with every text pair checked for contrast (`palette/`).
- Live wallpapers (LiDAR, Highway, Rain, Soundbar, Powder), played by the music.
- A bar with panels for every readout, a system console, an overview, menus and a launcher, a cheat
  sheet, a capture overlay for screenshots and recordings, an OSD, drag zones and edge resizing.
- Lock screen and polkit prompt in the desktop's style, with hyprlock as the fallback.
- Boot splash, GRUB and login screen themes (opt-in: `install/install.sh --with-boot`).
- Keyboard lighting for MSI MysticLight laptops (experimental).
- `install/install.sh` (with `--dry-run`) and `install/uninstall.sh`, which takes out what the
  install recorded.
