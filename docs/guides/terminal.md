# Set up the terminal, shell and editor

Change the mode and everything already printed in the terminal changes with it: old prompts, listings, the greeting. Neovim, btop and Claude Code
follow too.

## Open a terminal

`Super+Enter` opens Ghostty, `Super+Shift+Enter` kitty, and Terminator is in the launcher. `` Super+` `` drops a terminal over any workspace, and what
runs in it goes on when you put it away.

### Have kitty in its place

Put this line in `~/.config/environment.d/terminal.conf`, a new file, then log out and in:

```ini
DIGITALIS_TERMINAL=kitty
```

`Super+Enter`, the drop-down, btop and what the menus open are kitty then. Only Ghostty and kitty take the options that Digitalis passes. For another
terminal, [change the shortcut](shortcuts-and-input.md#change-a-shortcut).

### Which Ghostty version

The installer takes whichever version Ubuntu has (`ghostty --version`). At a scale such as 1.25, 1.4 or later is better: 1.3 draws at double size and
shrinks the result, which is extra work for the GPU. There's a separate package for Ubuntu 26.04 at
[mkasberg/ghostty-ubuntu](https://github.com/mkasberg/ghostty-ubuntu).

## Set up zsh and the prompt

Terminals run your login shell. To make that zsh, run this, then log out and in:

```sh
chsh -s /usr/bin/zsh
```

If you had a `~/.zshrc` already, the installer left it alone. Add `source ~/digitalis/config/zsh/.zshrc` at its end to get the prompt and the colours.

Tab completes `digitalis`: its commands, their words, and your videos, models and playlists by ID.

A new terminal greets you with the computer's data and the mode's colours, unless it's smaller than 90 × 20 characters. A shell inside a shell doesn't
greet again. In a narrow split the prompt drops the time and the version numbers, and shows two folders and the first 24 characters of a branch, so
that it stays on one line.

[Your own settings](../reference/files.md#your-own-files) for Ghostty, kitty and zsh are read last, and a change of mode doesn't touch them.

## Editors

`EDITOR` and `VISUAL` are Neovim in the zsh setup that comes with Digitalis. Neovim loads the colour scheme `digitalis`, unless your configuration has
picked another. To be sure it never does, set `vim.g.digitalis_colorscheme = false`.

In Claude Code, run `/theme` and pick **Digitalis**. The spinner, the permission prompts and the suggestions then take the accent.

## Split it, search it

Ghostty and kitty have Terminator's keys for tabs and splits, and Ghostty has a menu on the right button. The ones to know first: `Ctrl+Shift+T` for a
tab, `Ctrl+Shift+O` and `Ctrl+Shift+E` for a split, `Alt` with an arrow to go to a pane, `Ctrl+Shift+F` to search what was printed.
[All of them](../reference/keys.md#in-a-terminal)

## What follows a mode switch

- **Ghostty and kitty**: everything, what is already printed included. A program that writes its colours as fixed 24-bit values keeps them.
- **Terminator**: what comes next. Earlier prompts and greetings stay as they were.
- **Neovim**, if it's on `digitalis`.
- **btop**, if it's on its default theme or the one Digitalis writes. The battery in its corner keeps the colours it has already drawn until you start
  it again.
- **cava** and **MangoHud** get the mode's colours as well.
- **Any other terminal** keeps its own colours until you [give it a template](theme-an-app.md), which has Alacritty as its example. What the prompt has
  printed there keeps its accent, unless you also [name the terminal](theme-an-app.md#have-the-prompt-follow-in-another-terminal).

The terminals are 60% opaque over a blur. The drop-down and btop are nearly solid, because they open over other windows. Opacity, and the padding in
Ghostty and kitty, are under `[term]` in `palette/spec.toml`.

## Cursor smear

In Ghostty, a cursor that jumps far leaves a trail in the accent, gone after 160 ms. It runs only while you're plugged in, and not in performance
mode or on graphics without a driver, because the effect has the window in front redraw even at rest. `templates/ghostty-pace.css` limits how often. kitty has a trail of its own, in
the same colour.

<details>
<summary>Why it's like this</summary>

**Colours by number.** Ghostty and kitty store what they print as numbers of a palette. Change the palette and old lines change too. The numbers have
to agree between the two terminals' templates and `templates/manifest.toml`: 17 to 21 and 23 belong to the greeting. Words can't change that way, so
the greeting names the mode only in other terminals.

**A helper for Ghostty.** Under Hyprland before 0.55, Ghostty 1.4 can believe it's still hidden after a change of workspace, and stay frozen.
`digitalis thaw` wakes it. It needs XWayland, and ends by itself on 0.55.

</details>

[All pages](../README.md)
