# Change a setting: sound, Wi-Fi, Bluetooth, power

Rest the pointer on a reading in the bar and its panel drops, with the controls. There's no settings window to look for.

Your window keeps the keyboard while you do that. Click the reading instead if you want to use the panel from the keyboard, and press `Esc` to leave.
[How panels behave](../reference/panels.md#use-a-panel) · [What each reading means](../reference/panels.md#read-the-bar)

## Turn one app down, or change the output

Rest on **VOL**. **SOUND** has the output and the microphone, which devices they use, and under **APPS** up to 6 apps that are making a sound,
each with its own slider. The icon beside a slider mutes it. Anything past those 6 is in the *Advanced mixer* at the foot.

Without the panel, scroll over **VOL** to change the volume and right-click it to mute.

## Join a network

Rest on **NET**, pick a network, type its password if it wants one, and press `Enter`. If it doesn't connect, its row says why and, if the password
could be the reason, asks for it again. A second click on the network you're on disconnects it.

A network that wants an identity or a certificate, as at a university, is set up in the *Connection editor* at the foot.

## Pair headphones

Rest on **BT** and scan. Pick the device under **NEARBY** and follow the question: type a code, or confirm that both sides show the same one. The panel
stays open while a question is pending, because closing it says no. A paired device is trusted and connected at once.

From then on one click connects it and two disconnect it. The rest is in the *Bluetooth manager* at the foot.

## Quiet the notifications

Rest on the clock, or run `digitalis dnd`. *Do not disturb* hides notifications, an app's critical ones too, and a
crossed-out bell stands beside the time while it's on. Only
Digitalis's own critical ones get through, such as a battery at 5% and the question about
[apps that are still open](../reference/lock.md#log-out-restart-or-shut-down).

`Super+N` clears the ones you see, and `Super+Shift+N` brings back the last one. Left-click does what a notification offers, right-click dismisses it.
`Super+Ctrl+N` [lists them](../reference/panels.md#notifications), the ones you missed too.

## Move the notifications, or keep them longer

Write what you want into `~/.config/mako/local`, then run `digitalis theme reload`:

```ini
anchor=bottom-right
default-timeout=10000
```

- `anchor` is a corner or a side: `top-left`, `top-center`, `bottom-right`, `center` and so on. The gap to the edge follows.
- `default-timeout` is in milliseconds, and `0` keeps them until you dismiss them. It counts for Digitalis's own as well. Critical ones always stay,
  and an app may ask for a time of its own. Add `ignore-timeout=1`, and yours counts for those too.
- Everything else in `man 5 mako` works too, with sections such as `[app-name=Signal]` below the rest. A colour can be a [token](../reference/colours.md#tokens),
  as in `border-color={{primary}}`.

Write `option=value`, without spaces and without a comment behind it. With a mistake in it, the whole file is left out, and `digitalis theme reload`
names the line.

## Give the clock seconds

`~/.config/digitalis/bar.local.json` changes the bar. Save it, then run `digitalis bar restart`:

```json
{
  "clock": {"time": "%H:%M:%S"}
}
```

`time` and `date` are written as for the command `date`: `%I:%M %p` is 05:46 PM, and `"date": ""` leaves the date out. The bar makes room by itself.

`after` or `before` puts a part beside another one:

```json
{
  "battery": {"before": "bluetooth"}
}
```

The parts also take the options of their [Waybar module](https://github.com/Alexays/Waybar/wiki), under their name in
[`waybar-config.jsonc`](../../templates/waybar-config.jsonc). `false` hides one:

```json
{
  "bluetooth": false,
  "pulseaudio": {"scroll-step": 2}
}
```

`only` hides everything but the parts it names, also what an update adds later. `*` stands for the rest of a name. This is a quiet bar, with the
workspaces, the song, the battery and the clock:

```json
{
  "only": ["custom/ws*", "custom/media", "battery", "clock"]
}
```

| Part | On the bar |
|---|---|
| `custom/logo` | **DIGITALIS**, for the menu |
| `custom/ws*` | The workspaces |
| `custom/media-prev`, `custom/media-play`, `custom/media-next` | The three buttons before the song |
| `custom/media` | The song |
| `custom/rec`, `custom/mic`, `custom/perf` | The recording dot, **MIC** while a program listens, and **PERF** in performance mode |
| `custom/claude`, `custom/ollama` | **CLAUDE**, **LLM** |
| `custom/system` | **CPU** to **GPU** |
| `bluetooth`, `custom/net` | **BT**, **NET** |
| `pulseaudio`, `custom/brt`, `custom/kbd`, `custom/screens`, `battery` | **VOL**, **BRT**, **KBD**, the screen icon, **BAT** |
| `custom/layout` | The keyboard layout, such as `DE`, if you have more than one |
| `tray`, `group/more` | The icons of apps, and **+2** for those that don't fit |
| `clock`, `custom/dnd` | The date and time, and the crossed-out bell while *Do not disturb* is on |
| `custom/mode`, `custom/power` | The mode, the power button |

[Readings of your own](extend.md#a-reading-on-the-bar) stay without being named. The panel of a hidden part still opens with `digitalis quick`, for example
`digitalis quick network`. Only the tray has no other place.

The file may have `//` comments. If it can't be read, the bar comes as if it weren't there, and `digitalis doctor` names the line.

To add something to the bar, see [readings of your own](extend.md#a-reading-on-the-bar).

## Use a bar of your own

`digitalis bar off` takes the bar away and keeps it away, and `digitalis bar on` brings it back. The panels still open with `digitalis quick`.

Start yours in [`local.conf`](shortcuts-and-input.md#start-a-command-when-you-log-in), for example `exec-once = waybar -c ~/.config/my-bar.json`. A Waybar
that is given files of its own is never ended or changed by Digitalis, whether its bar is on or off.

Notifications have no such switch. They need mako, which *Do not disturb*, `Super+N` and the list of earlier ones ask, so another notification service
can't take its place.

## Open and eject a USB stick

A card says when a stick, a card, a disk or a phone is plugged in. Click it, and Files opens. An encrypted one asks for its password first. Until you
open it, nothing is mounted, and you can pull it out at any time.

To take it out, rest on **CPU**: **DRIVES** has each one, with **EJECT** beside it. Wait for the card that says it can be taken out, because what you
copied may still be on its way. If a program still uses it, the card names the program. Files ejects it, too.

## Start a program when you log in

If the program has a setting for it, that works here as well. Or press `Super+Shift+T`, type `login` and open **Programs at login**: `Enter` switches a
program on or off, and *Add a program…* takes any app you have. The list is the same one as in GNOME, so a change counts in both.

`digitalis autostart` prints it, with what Ubuntu starts, and says why something doesn't: Digitalis has its own network and Bluetooth panels,
notifications and password prompt, so a second one stays out. A snap that starts by itself isn't in the list: switch that off in the program's own settings.

For a command that isn't an app, or a window on a certain workspace, [write a line](shortcuts-and-input.md#start-a-command-when-you-log-in).

## The rest

| To change | Rest on | Or read |
|---|---|---|
| Brightness, window gaps, performance mode | **BRT** | [**DISPLAY**](../reference/panels.md#display) |
| Mode, wallpaper, screen effect | The mode. It's the same panel | [Change the colour](colour.md) |
| Power profile | **BAT** | [Make the battery last](battery.md) |
| When it locks and sleeps | **BAT** | [Lock and sleep](lock-and-sleep.md#choose-when-it-locks-and-sleeps) |
| Keyboard lighting | **KBD** | [Keyboard lighting](keyboard-lights.md) |
| Keyboard layout, touchpad, shortcuts | | [In a file of your own](shortcuts-and-input.md) |
| World clocks, alarms and timers | The clock | They open GNOME Clocks |
| Accounts, printers, users | | `settings` in the launcher opens GNOME Settings |

If a reading has left a narrow bar, a command opens its panel just as well: `digitalis quick network`.
[All of them](../reference/commands.md#panels-and-menus).

[All pages](../README.md)
