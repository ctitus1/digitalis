# Bar and panels

What each reading on the bar means, what a click does, and what is in the panel behind it.

To get something done with them, start with [Change a setting](../guides/settings.md).

## Use a panel

Rest the pointer on a reading for a moment (650 ms) and its panel drops. Your window still has the keyboard, so you can turn a song down in the middle
of a sentence and keep typing. Click the reading instead and the panel takes the keyboard. `Super+A` does that for sound. [Its keys](keys.md#in-a-panel)

Slide along the bar and the panel follows. You can cut the corner on your way down to it: the readings you cross don't count.

A panel closes when you move away from it, with a few exceptions, all to protect something you're in the middle of. It waits while you type, while you
hold a mouse button, and while a Bluetooth code is pending, because closing it would refuse the device. One that you opened with a key waits too, with
an accent edge, until the pointer has been in it. A list that gets shorter under a pointer at rest closes nothing: only your own move does.

To close one that has the keyboard, click outside it or click its reading again. The keyboard then goes back to the workspace in view, or to the
drop-down terminal or scratchpad if one is open. Opening a menu, the cheat sheet, the system console or the overview closes it as well. No panel drops
while you drag a window, or while a password prompt or the capture toolbar covers the bar.

A panel that is taller than the screen scrolls between its header and its footer. The wheel moves a slider only in a panel that has nothing to scroll.

## Read the bar

From the left: the **DIGITALIS** tab, your workspaces, and whatever is playing. On the right are the readings, the clock, the mode and the power
button. A reading is a name and a value, such as `VOL 42%`.

Colour carries the exceptions. Dim means off or idle. Amber or red belongs to one reading, never to the whole bar: `VOL` above 100%, a hot processor,
a battery running low. The battery takes the accent while it charges.

A mark beside **BAT** tells you at a glance what the charger is doing. A bolt means charging. A plug means plugged in, but full or held at a charge
limit. No mark means you're on battery. The **POWER** panel, the system console and the lock screen use the same two marks.

Five things show only when they matter: a red dot with a timer while the screen is being recorded, **MIC** while a program listens to a microphone
(*live*, or *muted* and dim), **PERF** in
[performance mode](../guides/games.md#give-the-game-everything), a crossed-out bell beside the time during *Do not disturb*, and
the keyboard layout, such as `DE`, if you have [more than one](../guides/shortcuts-and-input.md#change-the-keyboard-layout).

Beside the clock is the tray, with the icons of apps that run in the background. An app that marks its icon as idle is left out. There is room for 4
icons, or for 3 and a count. A count such as `+2` holds the rest, and shows them when you rest on it.

On a narrow screen the readings you'd miss least leave first, starting with **KBD**, **BRT** and **LLM**. The clock, battery, volume, mode and power
button always stay. On a very narrow screen, **DIGITALIS** and the mode's name get short. Each screen's bar fits itself to its own width.

## Clicks and scrolling

A click opens the panel behind a reading, except where this table says otherwise. The tabs of the workspaces have
[their own section](#workspace-tabs).

| Where | Do this | To get |
|---|---|---|
| **DIGITALIS** | Click | The Digitalis menu |
| | Right-click | The system console |
| What is playing | Click | The player's window |
| | Right-click, middle-click | The next track, the previous track |
| | Scroll up, scroll down | 5 seconds forward, 5 seconds back |
| Red dot | Click | The end of the [recording](../guides/capture.md) |
| **PERF** | Click | Performance mode off |
| **CLAUDE** | Click | Claude Code in a terminal, or its window if it has one |
| **LLM** | Click | OpenCode, the same way |
| **CPU** to **GPU** | Click | btop, the same way |
| **VOL** | Right-click | Mute, or sound again |
| | Scroll | Volume, 5 points a step |
| **MIC** | Right-click | The microphone muted, or live again |
| **BRT** | Scroll | Brightness |
| Keyboard layout | Click | The next layout |
| An app's icon | Click, right-click | The app or its menu. If the app's menu has no **Quit**, Digitalis adds one |
| Clock | Right-click | The full date and the week number, or the short date again |
| Mode | Click, right-click | The next mode, the previous mode |
| | Middle-click | The Digitalis menu |
| Power button | Right-click | The Power menu |

While a panel has the keyboard, a click on another reading switches to that one's panel. Press `Esc` first if you want the action above.

## The bar over a fullscreen window

`Super+Z` brings the bar and its panels over a fullscreen window. The window doesn't move, and that holds in the drop-down and the scratchpad too.
Press it again to put the bar away. It also goes by itself when you close the window, leave fullscreen or switch to a workspace where the bar shows
anyway.

## Workspace tabs

An accent line under a tab means you're there. A grey line means the workspace is in view on another screen, or behind the drop-down or the
scratchpad. A warning colour means that a window wants you.

| Tab | When it's there | A click |
|---|---|---|
| `01`–`05` | Always, if there's room | Goes there |
| `06`–`10` | While it holds a window or is in view | Goes there |
| One shared tab after 10 | When you use higher numbers | Opens the overview |
| **SH**, **SC** | While the drop-down terminal or the scratchpad is open. **SC** also while a window is in there | Puts it away, or brings it back |

Scroll over the tabs to step through them, one a wheel notch or touchpad swipe. It goes round at the ends, and includes workspaces above 10. A click
on the workspace you're on puts away a drop-down or scratchpad that lies over it.

A tab shows up to 5 window icons. After that it groups the same ones with a count, up to 4 groups, and past those it shows 3 and `+N` for the other
windows. A terminal's icon has the sign that starts its title, which is how [Claude Code says that it's waiting](../guides/claude.md#see-who-is-waiting-for-you).

When space runs out, the title of the song shortens first and its buttons go last. Then the tabs group their icons sooner, and after that show only a
count, the ones you aren't on first. Empty tabs leave next, from the highest number down. On a very narrow screen the counts go too.

## The panels

Each one opens from its reading. If that has left the bar, its command opens it just as well.

<!-- facts: panels -->
| Panel | Opens from | What's in it | Command |
|---|---|---|---|
| **MEDIA** | **PLAYING**, **PAUSED**, **NOT PLAYING** | Everything that plays or is paused, each with its buttons. | `digitalis quick media` |
| **AI** | **CLAUDE**, **LLM** | How much of your Claude plan is used, and the models in Ollama. | `digitalis quick ai` |
| **SYSTEM** | **CPU**, **MEM**, **TEMP**, **GPU** | Processor, memory, disk, GPUs and network, with the last minute drawn. | `digitalis quick system` |
| **BLUETOOTH** | **BT** | Your devices, and the ones nearby to pair. | `digitalis quick bluetooth` |
| **NETWORK** | **NET** | The connection, and the Wi-Fi networks in reach. | `digitalis quick network` |
| **SOUND** | **VOL**, **MIC** | Volume, microphone, devices, and a slider for each app. | `digitalis quick audio` |
| **DISPLAY** | **BRT**, **PERF**, the mode | Brightness, mode, wallpaper, screen effect, window gaps and performance mode. | `digitalis quick display` |
| **SCREENS** | the screen icon | Every screen, how they are arranged, and what each one shows. | `digitalis quick screens` |
| **KEYBOARD LIGHTING** | **KBD** | The layers on the keys, their brightness and speed. | `digitalis quick lighting` |
| **POWER** | **BAT**, the power button | The battery, the power profile, lock and sleep times, and leaving the session. | `digitalis quick power` |
| **TIME** | the clock, the crossed-out bell | A calendar, the time zone and Do not disturb. | `digitalis quick calendar` |
<!-- /facts -->

The row at the foot of a panel leads to the full app, if you have one installed.

### Sound

**VOL** opens **SOUND**, where you [change the output or turn one app down](../guides/settings.md#turn-one-app-down-or-change-the-output). What is
[playing](#media) is here as well.

### Network

**NET** opens **NETWORK**, with the networks in reach. In `NET ↓340K ↑12K` the download comes first. `K` is KiB/s and `M` is MiB/s. `NET off` means
there's no route to anywhere, over IPv4 or IPv6. A Wi-Fi password goes to NetworkManager through standard input, never on a command line.
[Join a network](../guides/settings.md#join-a-network)

If the network has a sign-in page, as in a hotel, a row above the list opens it. Your saved VPNs are below the list: a click connects one and two
disconnect it. The *Connection editor* sets them up and keeps their passwords. The panel can't ask for one.

### Bluetooth

**BT** opens **BLUETOOTH**. The bar shows how many devices are connected, or `on` or `off`. `BT none` means the computer has no Bluetooth adapter. In
the panel, a connected device shows its battery if it reports one. [Pair headphones](../guides/settings.md#pair-headphones)

### Power

**BAT** and the power button open **POWER**. At the top is the charge, and beside it how long that will last or how long until it's full, and how much
power is going in or out. Two batteries count as one. A battery that is held at its limit reads *Not charging*.

Below that are the **POWER PROFILE**, which is the system's own and has nothing to do with performance mode, and **WHEN IDLE**, which says when the
screen [locks and the computer sleeps](../guides/lock-and-sleep.md#choose-when-it-locks-and-sleeps).

**LOCK** and **SLEEP** act at once. **LOG OUT**, **RESTART** and **SHUT DOWN** first ask **SURE?** and wait 5 seconds for a second click. A
double-click is a yes. On the keyboard, let go of `Enter` and wait a moment (400 ms) before you press it again. Closing the panel or clicking another
button is a no. Save your work before that: [what happens to open apps](lock.md#log-out-restart-or-shut-down).

On battery, **BAT** turns amber at <!--n:battery_low-->25<!--/n-->% and red at <!--n:battery_critical-->12<!--/n-->%.
[When it runs low](../guides/battery.md#when-it-runs-low)

### Display

**BRT**, the mode and **PERF** open **DISPLAY**: brightness, [mode](colours.md), [wallpaper](wallpapers.md),
[screen effect](../guides/colour.md#put-an-effect-over-the-screen), window gaps and performance mode.

**CUSTOM** shows the hue slider. Give a hue a name there and it joins the modes. The scenes are pictures in the mode's colour. For a video or a model
you also get its effects and cameras, and for a playlist two arrows to step through it. **ALL WALLPAPERS ›** opens the wallpaper manager.

If you click through the modes on the bar, the panel holds back until you stop. If it's open already, the lit mode moves along.

### Time

The clock opens **TIME**: a calendar, with buttons for month and year on `Tab`, the time zone, and seconds. [*Do not disturb*](../guides/settings.md#quiet-the-notifications) is here too, and says afterwards how many came meanwhile, with **SHOW** to bring them back. Below it, *World clocks, alarms and timers* opens GNOME Clocks.

<a id="lighting"></a>

### Keyboard lighting

**KBD** opens **KEYBOARD LIGHTING**, on a [keyboard Digitalis can light](../guides/keyboard-lights.md). Combine layers under **BACKGROUND** and
**ON TOP**, and set their **BRIGHTNESS** and **SPEED**. The mode, whose colours every layer but *Rainbow* takes, is in
[**DISPLAY**](#display).

### System

Rest anywhere from **CPU** to **GPU** and **SYSTEM** drops, with a minute of history that was collected while it was closed. It pauses while the
screen is locked or off. Clock speeds and the disk are read only while you look.

| Reading | Means |
|---|---|
| `CPU 4%` | How busy all cores are together |
| `MEM 32%` | How much memory is taken, by what the system says is still available |
| `TEMP 61°` | The processor, in °C |
| `IGPU 18%` | How much of the integrated GPU is used, if its driver is Intel's `i915` or `xe` |
| `DGPU off` | The second graphics card (the discrete GPU). It's `GPU` if there is no `IGPU` beside it |

The figure for the integrated GPU is the load of its busiest engine, so 100 % means that it has no more to give. It counts work, not the time that the
GPU was awake.

For the discrete GPU, `off` means asleep, which is good news for the battery. A figure is its load. `on` is awake without a load to read, usually
because nothing is using it. A dash means its state couldn't be read.

**DRIVES** is there while a stick, an outside disk or a phone is plugged in: a click opens it, and **EJECT** makes it safe to
[take out](../guides/settings.md#open-and-eject-a-usb-stick).

In the panel, *busiest* names the programs that work the integrated GPU hardest. While the discrete GPU is awake, *now* says what it's doing, and
*used by* lists the programs of yours that hold an NVIDIA card open, and every user's that compute on it, such as Ollama.
If the card stays awake, [start there](hardware.md#how-the-gpu-sleeps).

### AI

**CLAUDE** and **LLM** open **AI**: how much of your Claude plan is used, and the Ollama models in memory. **CLAUDE** is there once you've
[switched it on](../guides/claude.md), and **LLM** if you have `ollama`.

### Media

What is playing opens **MEDIA**, with a row for **MUSIC** and one for **VIDEO**: the [players you used last](../guides/music.md#pick-the-player), each
with its own buttons, so a paused song can be started under a video. A click on a title goes to the player's window and, if the browser can say which,
to its tab. Drag the line under a track to go to another place in it, if the player can.

A long title on the bar scrolls to and fro while it plays, and rests when a fullscreen window hides the bar.

## Notifications

They appear under the bar on the right, headed by what they're about: **BATTERY**, **CAPTURE**, **POWER**. Left-click does what the notification
offers, right-click dismisses it. `Super+N` clears them all and `Super+Shift+N` brings back the last one.

Some offer more than one thing, such as **Accept** and **Reject**. Middle-click lists them all. `Super+Ctrl+N` lists every notification on the
screen, to do the same from the keyboard, and up to 50 earlier ones. Pick an earlier one to copy its text.

**One left-click can cost you work.** If [apps are still open when you log out, restart or shut down](lock.md#log-out-restart-or-shut-down),
left-clicking the notification closes them by force. Right-click it, or leave it for a minute, and everything stays open.

## The volume card

The keys for volume, brightness, microphone, Caps Lock and the keyboard layout, and `digitalis dnd`, show a card with a meter of 20 segments, 5% each. It dims when muted, and the figure changes
colour above 100%. Volume up stops at 100%, but leaves a higher level alone if an app has set one. It also ends a mute. `Super+P` uses the same card for the
[second screen](../guides/second-screen.md).

<details>
<summary>Why it's like this</summary>

**30 pixels, always.** A reload of the style on a mode change and a tall symbol in a song's title could both make the bar grow and push every window
down. Digitalis filters the symbols and reloads around the rest. Icons for `widgets/common/tabs.py` have to be checked for height for the same reason.

**Readings that hold still.** Each has 8 px on both sides, and a hairline 4 px more. That is set in `templates/waybar-style.css`, never as a minimum
width on one reading. System and network keep room for 2 digits. A wider figure gets its room at once and gives it back after 30 seconds. **BAT**
never hides, so it ends its group and its mark stays in one place. The marks are characters of the icon font, and change when the kernel reports the
charger.

**Under the windows, not over them.** An overlay can swallow the end of a title bar drag. `Super+Z` lifts the same bar for a while. To stay visible
afterwards behind a translucent window, the bar has to be mapped again, which takes a small helper: `digitalis bar` compiles it from
`widgets/bar/waybar-remap.c` at login, into `~/.cache/digitalis/waybar-remap.so`. Without a C compiler the bar stays hidden until fullscreen ends.
Install `gcc` and `libc6-dev`, then log out and in.

**Each screen has its own.** A screen's bar reads its tabs, media buttons and brightness from `ws/SCREEN/` in the runtime folder. The file `fit` there
lists what had no room. Hyprland doesn't announce a new resolution or scale, so the sizes are checked every 10 seconds.

**The panels ask only the bar.** Where the readings are comes from what Waybar tells accessibility tools. No other app is asked, and each question has
a time limit, so a hanging app can't hold up a panel. A press on a slider leaves the keyboard with your window, or the drag would be cut short.

**The keys work without the card.** Volume goes through `wpctl` and brightness through logind, so neither needs root or the `video` group. If the card
doesn't answer, the keys call `digitalis brightness` themselves and start the card again, unless you stopped it with `digitalis osd stop`.

</details>

[All pages](../README.md)
