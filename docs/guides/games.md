# Run games on the fast graphics card

If you have an NVIDIA card beside an integrated GPU, games from Steam run on the NVIDIA card without your doing. This is how that works, how to stop it
for one game, and how to do it for anything that isn't from Steam.

## See what it does to Steam

**Digitalis edits Steam's launch options.** It puts `prime-run` in front of `%command%` for each installed game, on every account, and keeps what you
had written there. A game you install later gets it too. Left to themselves, native OpenGL games would take the integrated card.

Steam writes its settings as it quits, so the change waits until Steam is closed. Beside each file it leaves
[a copy from before](../reference/files.md#files-shared-with-other-apps). The Steam window itself isn't touched by any of this.

See what it would change, at any time, without changing it:

```sh
digitalis games gpu --dry-run
```

## Keep a game off the NVIDIA card

Quit Steam and run this with the game's name, a part of it, or its ID. `digitalis games` lists them all, with the GPU each will use.

```sh
digitalis games gpu off "Night drive"
```

That takes `prime-run` out on every account, even if you wrote it there yourself, and remembers it. `digitalis games gpu on` with the name puts it back.
Taking it out in Steam's own window works as well: Digitalis notices and leaves that game alone from then on, though your other accounts keep it.

Proton may still pick the NVIDIA card by itself.

## Run another game or app on it

Put `prime-run` in front of its command:

```sh
prime-run blender
```

The launcher's entries for Steam, Lutris, Heroic and Bottles see both cards already, and CUDA programs find theirs without help. If the NVIDIA driver
isn't loaded, `prime-run` says so and the program starts on the default card.

## Give the game everything

`Super+Shift+G` is performance mode. It switches off blur, shadows, animations, the dimming of windows you aren't in, the screen effect and Ghostty's
cursor trail. The wallpaper becomes a dimmed still, the active border one flat colour, and a lit keyboard keeps still. **PERF** shows on the bar until
you switch it off. It doesn't touch the [power profile](battery.md#pick-a-power-profile), and it's never on after a login.

A game can do it for you. With GameMode installed, put `gamemoderun %command%` in its launch options, or `gamemoderun` before the `prime-run` that's
there. When the game ends, so does performance mode, unless you had switched it on yourself.

A screen effect that you pick meanwhile is saved, and comes on afterwards.

## Look something up while you play

`Super+Z` brings the bar and its panels over the game, and puts them away. The game stays where it is. In a game with MangoHud on, `Right Shift+F12`
shows or hides its readings.

[All pages](../README.md)
