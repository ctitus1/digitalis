# Change a setting: sound, Wi-Fi, Bluetooth, power

Rest the pointer on a reading in the bar and its panel drops, with the controls. There's no settings window to look for.

Your window keeps the keyboard while you do that. Click the reading instead if you want to use the panel from the keyboard, and press `Esc` to leave.
[How panels behave](../reference/panels.md#use-a-panel) · [What each reading means](../reference/panels.md#read-the-bar)

## Turn one app down, or change the output

Rest on **VOL**. **SOUND** has the output and the microphone, which devices they use, and under **APPLICATIONS** up to 6 apps that are making a sound,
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

Rest on the clock. *Do not disturb* hides notifications, the critical ones too. Only the question about
[apps that are still open](../reference/lock.md#log-out-restart-or-shut-down) gets through.

`Super+N` clears the ones you see, and `Super+Shift+N` brings back the last one. Left-click does what a notification offers, right-click dismisses it.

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
| `custom/rec`, `custom/perf` | The recording dot, and **PERF** in performance mode |
| `custom/claude`, `custom/ollama` | **CLAUDE**, **LLM** |
| `custom/system` | **CPU** to **GPU** |
| `bluetooth`, `custom/net` | **BT**, **NET** |
| `pulseaudio`, `custom/brt`, `custom/kbd`, `battery` | **VOL**, **BRT**, **KBD**, **BAT** |
| `tray`, `group/more` | The icons of apps, and **+2** for those that don't fit |
| `clock`, `custom/mode`, `custom/power` | The date and time, the mode, the power button |

[Readings of your own](extend.md#a-reading-on-the-bar) stay without being named. The panel of a hidden part still opens with `digitalis quick`, for example
`digitalis quick network`. Only the tray has no other place.

The file may have `//` comments. If it can't be read, the bar comes as if it weren't there, and `digitalis doctor` names the line.

To add something to the bar, see [readings of your own](extend.md#a-reading-on-the-bar).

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
