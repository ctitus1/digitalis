---
name: customize-digitalis
description: Change how somebody's Digitalis desktop looks or behaves for them alone, in their own files, so that updates go on working. Use for wishes such as another shortcut, a colour theme or mode of their own, notifications in another corner, seconds in the clock, a row in a menu, a program that should follow the colours, window rules, touchpad, keyboard layout or terminal settings. Not for changing Digitalis for everybody.
---

# Customize Digitalis

Nearly every personal wish has a place in the person's own files. A tracked file edited in `~/digitalis` blocks their next update, so that is the
last resort, not the first.

## 1. Find the place

| Wish | Where | Page with examples |
|---|---|---|
| Shortcut, window rule, touchpad, keyboard layout, screens | `~/.config/hypr/local.conf` | `docs/guides/shortcuts-and-input.md`, `docs/guides/second-screen.md` |
| Colour theme | `digitalis theme save NAME HUE --ground HUE --strength 0-100` | `docs/guides/colour.md` |
| Notifications: corner, time, look | `~/.config/mako/local` | `docs/guides/settings.md` |
| Clock, parts of the bar and their order, a reading of their own | `~/.config/digitalis/bar.local.json` | `docs/guides/settings.md`, `docs/guides/extend.md` |
| A program follows the colours, or another look for a built-in one | `~/.config/digitalis/templates/` | `docs/guides/theme-an-app.md` |
| A row in the Digitalis or Power menu, a panel | `menu.local.json`, `quick.local.py` | `docs/guides/extend.md` |
| Wallpaper effect or layer | `~/.config/digitalis/wall/looks/` | the skill `make-a-wallpaper` |
| Terminal, shell | `~/.config/ghostty/local`, `~/.zshrc.local` | `docs/guides/terminal.md` |

`docs/reference/files.md` has the whole list, with when each takes effect. Read the example on the page before you write: the formats are small and exact.
Many wishes are a setting or a command already: `digitalis help`, `docs/reference/settings.md`.

- A reading on the bar pushes others off a narrow one: compare `tools/dev shot bar --own --widths 1920,1536,1366` with the same without `--own`.
- `default-timeout` doesn't bind an app that asks for a time of its own. If "stay for 10 seconds" means all of them, add `ignore-timeout=1`.
- "Only these on the bar" is `only` in `bar.local.json`. The names of the parts are in `docs/guides/settings.md`.
- For a terminal, start from the guide's Alacritty template. `DIGITALIS_SLOT_TERMS` lets its printed prompts follow too.

Hues are OKLCH degrees: 25 red, 55 orange, 90 yellow, 140 green, 180 teal, 250 blue, 300 violet, 350 pink.

## 2. Look at what is there

- `python3 tools/docs json keys super+t` says what a built-in shortcut does. Copy its `unbind` line above your own, or the key does both. Tell the
  person what the key did, and the `command` or the other keys (`also`) that still do it.
- Read the person's file before you add to it. Keep their lines and add yours at the end, with a comment.

## 3. Try it

```sh
tools/dev try --keys super+t,super+shift+n     # their files in a sealed session: what each key did, what can't be read
tools/dev shot keys --own --keys notes         # the rows of the cheat sheet with that word
tools/dev shot notify --own --time 15          # where notifications come, and when each one goes
tools/dev shot bar --own                       # any other picture with their files. Open it
```

`try` ends with 1 if something is wrong and says which line. Run it in their home, so that it finds their files.

## 4. Switch it on

The last column of the table in `docs/reference/files.md` says how, such as `digitalis theme reload`. If the desktop is running, that changes it at once.
If not, the files are written and it shows at the next login. Then `digitalis doctor`: it names mistakes in these files.

## 5. Tell them

Which file has it, what it replaced, how to take it out, and what you couldn't try (hardware, a program that isn't installed).

## If there's no place for it

A wish that needs the code: say so first, then use the skill `change-digitalis`. Commit it: `digitalis update` merges commits of their own.
