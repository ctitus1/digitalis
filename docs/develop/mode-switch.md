# Colours and a mode switch

How a colour gets from the palette into an app's configuration, and how a switch changes every surface in the same moment.

## From a colour to a file

| Step | Where | What happens |
|---|---|---|
| 1 | `palette/spec.toml` | A mode is a hue with its chroma. Every mode shares one curve of lightness, so all of them have the same contrast |
| 2 | `palette/build.py` | Turns that into tokens such as `fg` and `primary`, in OKLCH, and brings them into sRGB by lowering the chroma alone |
| 3 | `[contrast]` in `spec.toml` | Lists each pair of text and ground that is drawn. The build scores all of them, for every mode and every hue, and writes nothing if one fails |
| 4 | `palette/digitalis.toml` | The result, which is committed. Change `spec.toml` and build again, never this file |
| 5 | `lib/digitalis/palette.py` | Builds the same tokens for a hue of your own and for IRIDIUM, as they are needed |
| 6 | `templates/` and `manifest.toml` | Each file with `{{token}}` in it, and where it goes |
| 7 | `own.py`, `own_parts.py` | Add the person's own entries, templates, notification settings and bar settings, and leave out what is wrong |
| 8 | `render.py` | Fills all of them in memory, then writes the ones that changed |

The [table of tokens](../reference/colours.md#tokens) says what each is for, and the [style sheet](../style/index.html) shows them.

- In a template, `{{fg}}` is the colour as `#rrggbb`. A filter gives another form: `{{fg|rgb}}`, `{{bg|rgba(0.6)}}`, `{{primary|mix(bg, 0.3)}}`.
  `FILTERS` in `render.py` has them all.
- In a home that isn't the account's, or with another `XDG_RUNTIME_DIR`, a switch only writes the files: `elsewhere()` in `proc.py`. Programs are found
  by name, and those would be the real desktop's. The sealed session has processes of its own, so everything runs there.
- `app` and `reload` in the manifest say how a running app learns of a change. What is written last, what gets a signal and what follows a moving hue
  all come from there. A person's own command runs beside the switch, which doesn't wait for it.
- The widgets read `current/palette.json` or a style sheet from `current/`. Never write a colour into a widget.
- If you put a token on a ground it hasn't been on, add the pair to `[contrast]`. A later change of the scales then can't make it unreadable.
- `python3 palette/build.py` also writes `palette/report.md`, with every pair and its score. `tools/check` builds again and fails if the result differs.
- The cursor, the icons and the GTK theme come from other people's files. `cursor.py`, `icons.py` and `gtktheme.py` in `palette/` move their colours onto the mode.

## A mode switch

`Super+T` runs `digitalis theme toggle`.
In `theme.py`, each caller adds its choice to `theme.queue` and then waits for `theme_lock`.
The first one to get the lock takes every waiting choice in order, so several quick presses share one render.

<!-- facts: diagram name="switch" -->
```mermaid
flowchart LR
  accTitle: digitalis theme writes the files of every app, then signals each program that is running
  n0["<b>digitalis theme</b><br>theme.py"]
  n1["<b>apply_mode</b><br>switch.py"]
  n2["<b>Files</b><br>51 from templates"]
  n3["<b>Signals</b><br>once all is written"]
  n4["<b>current/</b><br>19 files"]
  n5["<b>Apps, in ~/.config</b><br>ghostty, kitty, mako, starship, btop, cava, MangoHud, gtk-3, gtk-4, qt6ct, fastfetch, nvim, waybar, terminator, fontconfig"]
  n6["<b>Elsewhere</b><br>7 files"]
  n7["<b>SIGUSR2</b><br>ghostty, btop, cava"]
  n8["<b>SIGUSR1</b><br>kitty, nvim"]
  n9["<b>SIGRTMIN+9</b><br>waybar"]
  n10["<b>SIGRTMIN+10</b><br>waybar"]
  n11["<b>SIGUSR2 to the widgets</b><br>wall, kbd, quick, hud, snap, overview, menu, zones, auth, keys"]
  n0 --> n1
  n1 --> n2
  n1 --> n3
  n2 --> n4
  n2 --> n5
  n2 --> n6
  n3 --> n7
  n3 --> n8
  n3 --> n9
  n3 --> n10
  n3 --> n11
```
<!-- /facts -->

`switch.apply_mode` does the switch while it holds `theme_lock`.

1. `render_all` renders every template in memory before writing any template output.
   A broken built-in template stops the switch before any app has changed. One of the person's own is left out and reported.
2. It writes the files that no program watches, prepares the GTK theme, and saves the mode.
3. The terminals get their signals first, because they take longest to repaint.
   GNOME's settings change together, and the files that Waybar, Claude Code, Qt and Rhythmbox watch are written.
4. Waybar needs about 50 ms for its new style sheet. After that time the widgets get their signal and `palette.json`, and Hyprland its border colours and the cursor.
   The border goes out under `fragment_lock`, so that a game that turns performance mode on meanwhile keeps its plain one.
5. If Hyprland has to read its files again, `reload config-only` comes last, once the colours have settled.
   It does for the buttons of the title bars, which a keyword would add a second time, and for a changed environment or keyboard.

### Continuous colour changes

The hue slider writes to `digitalis theme live`, one hue a line, and `live.py` always takes the newest and drops the ones it has passed. What restyles in
milliseconds follows each of them, the terminals up to ten times a second. When you let go, the slider sends `settle HUE`. That saves the hue and does the
whole switch, unless you've picked another mode by then.

IRIDIUM works the same way in `iridium.py`, with nobody to let go. A GTK app reads its whole theme again for each change, so GTK and Qt move in steps of
15°, and every file is written now and then. While a fullscreen window is in view, all that waits.
[How often each thing follows](../reference/colours.md#what-follows-a-moving-colour)

### Lock screen pictures

Locking can't wait for a picture to be drawn, so after each switch `digitalis lockart build` draws them in the background, with `boot/lock.py`.
One build runs at a time, under `lockart.lock`. A set gets its name once it's complete, and `hyprlock-art.conf` is pointed at it only if the mode is still
the same.

The sets are in `~/.config/digitalis/current/lock/`. Those of the built-in modes that stand still are kept, and beside them the last 3 for hues of your own and
the last 3 for IRIDIUM, which has one every 30°.

Run `digitalis lockart` to find the directory for the current mode.
To preview a built set without locking or calling PAM, run `python3 widgets/lock/lock.py --preview --art DIR`.
The preview rejects every password.

[All pages](../README.md)
