# Recipes

How to add a command, a shortcut, a reading on the bar, a panel, a switch, a menu row, a wallpaper effect, a scene, a template, a setting and a service. Each one is
a small working change, and [a test makes it](#how-the-recipes-stay-true).

Most of them show how long the computer has been on, so you can compare them. None needs another. In a `diff` block, lines with `+` are new,
lines with `-` go, and `@@` is a gap in the file.

<!-- adds: uptime tide Super+Alt+U -->

Finish every one the same way:

```sh
python3 tools/docs write        # the tables that are filled from the code
tools/check docs             # and the area you changed, such as quick
```

If you change a line that a recipe here shows, that check fails and names both. Then put the new line into the recipe.

## Add a command

`digitalis uptime` prints a line. A command is a function, a row in the table that finds it, and its help.

In `lib/digitalis/status.py`:

```diff
 import os
+import time
 from pathlib import Path
@@
 from .gpu import dgpu_state

+from common import labels                 # (base has put widgets/ on sys.path)
+
@@
     print(json.dumps(st, indent=2))
+
+
+def cmd_uptime(_: list[str]) -> None:
+    print(labels.span(time.clock_gettime(time.CLOCK_BOOTTIME)))
```

In `lib/digitalis/cli.py`:

```diff
     "bootseq": "bootseq:cmd_bootseq", "status": "status:cmd_status", "session": "session:cmd_session",
+    "uptime": "status:cmd_uptime",
@@
-NO_ARGS = ("menu", "power", "llm", "emoji", "keys", "win", "bootseq", "status", "peek", "btop", "lock", "sleep", "drift", "version")
+NO_ARGS = ("menu", "power", "llm", "emoji", "keys", "win", "bootseq", "status", "peek", "btop", "lock", "sleep", "drift", "version", "uptime")
```

In `lib/digitalis/commands.py`:

```diff
         "The settings and readings of the desktop, as JSON."),
+    use("uptime", "", "System", "nothing",
+        "How long the computer has been on."),
```

- `use()` takes the command, its arguments, the group in the help, what it changes, one line, and more if there is more to say.
  The help, completion and [All commands](../reference/commands.md) come from it.
- A command that takes arguments isn't in `NO_ARGS`. It calls `usage("uptime")` for ones it doesn't know.
- Raise `Fail` with a sentence that says what to do. `cli.py` prints it and exits with 1. After a key, it shows it as a notification.
- `lib/digitalis` loads a module when its command is typed. A new module also needs a place in `docs/docs.toml`, which says what may import what.

See it: `bin/digitalis uptime`. Test it: `tools/check core`.

## Add a shortcut

`Super+Alt+U` says how long the computer has been on.

In `config/hypr/binds.conf`:

```diff
 bindd = CTRL SHIFT, Escape, task manager (btop), exec, $dg btop
+bindd = $mod ALT, U, how long the computer has been on, exec, notify-send -a Uptime "$(uptime -p)"
```

- The words after the key are a row of the cheat sheet, under the section comment above them. A comma in them would end the field.
  Rows with the same words become one row with several keys.
- `$dg` is the script that reaches a running widget without starting Python. Use it for every command of Digitalis.
- With `binddu` it also works while a menu or another layer has the keyboard. Leave the `u` out for whatever acts on a window.
- [All shortcuts](../reference/keys.md) and the check read this file. For a shortcut of your own, use [`local.conf`](../reference/files.md#your-own-files).

See it: Hyprland reads the file again when it's saved, but only from the running checkout. `tools/dev shot keys` shows the cheat sheet of this one.
Test it: `python3 tests/windows/test_binds_read.py` has Hyprland read it.

## Add a reading

**UP** and a time on the bar's right side. The bar runs a command that prints JSON.

In `lib/digitalis/bar_modules.py`:

```diff
+def wb_uptime() -> dict:
+    if "uptime" in bar_fit()[1]:
+        return {"text": "", "class": "none"}          # no room: Waybar leaves the module out
+    return {"text": f"{wb_label('UP')} {labels.span(time.clock_gettime(time.CLOCK_BOOTTIME))}", "class": ""}
+
+
 def wb_mode() -> dict:
@@
-WB_ONCE = {"gpu": wb_gpu, "mode": wb_mode, "perf": wb_perf, "claude": wb_claude, "kbd": wb_kbd, "screens": wb_screens}
+WB_ONCE = {"gpu": wb_gpu, "mode": wb_mode, "perf": wb_perf, "claude": wb_claude, "kbd": wb_kbd, "screens": wb_screens, "uptime": wb_uptime}
```

In `templates/waybar-config.jsonc`:

```diff
-                     "pulseaudio", "custom/brt", "custom/kbd", "custom/screens", "battery",
+                     "pulseaudio", "custom/brt", "custom/kbd", "custom/screens", "custom/uptime", "battery",
@@
+  "custom/uptime": {
+    "exec": "~/.local/bin/digitalis waybar uptime",
+    "return-type": "json",
+    "interval": 60,
+    "signal": 12,
+    "tooltip": false,
+    "on-click": "$DIGITALIS_ONCE ~/.config/hypr/scripts/dg.sh quick system"
+  },
+
   // the keyboard lighting, with its own panel (effect, brightness, speed)
```

In `templates/waybar-style.css`:

```diff
-#bluetooth, #pulseaudio, #custom-brt, #battery, #custom-kbd, #custom-screens, #custom-local, #clock, #custom-dnd, #custom-mic, #custom-layout, #custom-perf {
+#bluetooth, #pulseaudio, #custom-brt, #battery, #custom-kbd, #custom-screens, #custom-uptime, #custom-local, #clock, #custom-dnd, #custom-mic, #custom-layout, #custom-perf {
@@
-#bluetooth, #pulseaudio, #custom-brt, #battery, #custom-kbd, #custom-screens, #custom-local, #clock, #custom-dnd, #custom-mic, #custom-layout, #custom-perf, #custom-more,
+#bluetooth, #pulseaudio, #custom-brt, #battery, #custom-kbd, #custom-screens, #custom-uptime, #custom-local, #clock, #custom-dnd, #custom-mic, #custom-layout, #custom-perf, #custom-more,
@@
-#custom-brt:hover, #battery:hover, #custom-kbd:hover, #custom-screens:hover, #custom-local:hover, #clock:hover, #custom-dnd:hover, #custom-mic:hover, #custom-layout:hover { background-color: @overlay; }
+#custom-brt:hover, #battery:hover, #custom-kbd:hover, #custom-screens:hover, #custom-uptime:hover, #custom-local:hover, #clock:hover, #custom-dnd:hover, #custom-mic:hover, #custom-layout:hover { background-color: @overlay; }
```

In `widgets/common/protocol.py`:

```diff
-BAR_CLAUDE, BAR_OWN, BAR_KBD, BAR_PERF, BAR_MODE, BAR_REC, BAR_SCREENS = 1, 2, 7, 8, 9, 10, 11
+BAR_CLAUDE, BAR_OWN, BAR_KBD, BAR_PERF, BAR_MODE, BAR_REC, BAR_SCREENS, BAR_UPTIME = 1, 2, 7, 8, 9, 10, 11, 12
@@
     Sig(BAR_REC, ("waybar",), "Read the recording's time again"),
+    Sig(BAR_UPTIME, ("waybar",), "Read **UP** again"),
```

In `widgets/common/tabs.py`:

```diff
-from common.protocol import BAR_CLAUDE, BAR_KBD, BAR_MODE, BAR_OWN, BAR_SCREENS
+from common.protocol import BAR_CLAUDE, BAR_KBD, BAR_MODE, BAR_OWN, BAR_SCREENS, BAR_UPTIME
@@
     Step("llm", "LLM Qwen3", 85),
+    Step("uptime", "UP 88d 88h", 85, BAR_UPTIME),
```

In `widgets/common/panels.py`:

```diff
-    PanelInfo("system", "SYSTEM", 400, (("CPU", "CPU"), ("MEM", "MEM"), ("TEMP", "TEMP"), ("GPU", "GPU")),
+    PanelInfo("system", "SYSTEM", 400, (("CPU", "CPU"), ("MEM", "MEM"), ("TEMP", "TEMP"), ("GPU", "GPU"), ("UP", "UP")),
```

In `lib/digitalis/commands.py`:

```diff
-        mode  gpu  ollama  perf  claude  kbd  screens  media  net  system
+        mode  gpu  ollama  perf  claude  kbd  screens  uptime  media  net  system
```

- `READINGS` in `tabs.py` is the order in which readings give way on a narrow bar, the least useful first. A row has the reading at its
  widest and the pixels that takes: `tools/dev width "UP 88d 88h"` measures it.
- Each reading makes others go sooner. `tools/dev shot bar --widths 1920,1680,1536,1366` says what is left at each width. Compare it with and without
  yours, and tell whoever asked for it what went.
- The pairs in a panel's row are the readings that drop it when the pointer rests on them: the first word on the bar, and its name for people.
- `"interval"` runs the command again, and so does the signal. The bar sends it when the reading has to go or can come back. A command that changes
  what the reading says sends it too, as `cmd_kbd` does with `BAR_KBD`.
- If it can be switched off, or some machines have nothing to show, add it to `absent_readouts()` in `lib/digitalis/bar.py`. A narrow bar
  would otherwise hide it to win room that it doesn't take.
- A level from `labels.level()` as the class needs its colour in `waybar-style.css`, beside `#custom-claude.warn` and `#custom-claude.crit`.
- For more than one reading a second, write a stream (`WB_STREAMS`). It prints a line when the text has changed.

A figure for the system module, beside CPU and TEMP, is less: a row in `SYSTEM` and its value in `SystemFigures.read()`, both in `bar_modules.py`, a
`Step` with `of="system"` in `READINGS`, and a made-up figure in `READS` of `tests/session/_reads.py`. `python3 tests/quick/test_bar_room.py` names the
one that you forgot.

For your own bar alone you need none of this: [the bar reads a file of yours](../guides/extend.md#a-reading-on-the-bar).

See it: `bin/digitalis waybar uptime`, then `tools/dev shot bar`. If a setting shows it, add `--set SETTING=true`.
Test it: `tools/check quick` finds a place that was forgotten.

## Add a panel

A card named **UPTIME** that opens with `digitalis quick uptime`.

Save as `widgets/quick/panels/uptime.py`:

```python
"""UPTIME: how long the computer has been on."""
from __future__ import annotations

import time

from common import labels

from .core import out, Reader
from .ui import kv, section
from .base import Panel


class Uptime(Panel):
    name = "uptime"
    interval = 60_000

    def build(self) -> None:
        self.body.append(section("KERNEL"))
        row, self.release = kv("Release")
        self.body.append(row)
        self.reader = Reader(lambda: out("uname", "-r"), self.reading("read", self.show))

    def refresh(self) -> None:
        self.sub(labels.span(time.clock_gettime(time.CLOCK_BOOTTIME)))
        self.reader()

    def show(self, release: str) -> None:
        self.release.set_label(release.strip())
```

In `widgets/common/panels.py`:

```diff
     PanelInfo("lighting", "KEYBOARD LIGHTING", 440, (("KBD", "KBD"),), "The layers on the keys, their brightness and speed."),
+    PanelInfo("uptime", "UPTIME", 400, (), "How long the computer has been on, and its kernel."),
```

In `widgets/quick/panels/registry.py`:

```diff
 from .screens import Screens
+from .uptime import Uptime
@@
-PANELS = {p.name: p for p in (Audio, Display, Network, Bluetooth, Power, Calendar, Media, System, AI, Lighting, Screens)}
+PANELS = {p.name: p for p in (Audio, Display, Network, Bluetooth, Power, Calendar, Media, System, AI, Lighting, Screens, Uptime)}
```

In `config/hypr/scripts/dg.sh`:

```diff
-    "quick calendar" | "quick lighting" | "quick screens" | "quick system" | "quick ai" | "quick media" | "quick local")
+    "quick calendar" | "quick lighting" | "quick screens" | "quick uptime" | "quick system" | "quick ai" | "quick media" | "quick local")
```

In `lib/digitalis/commands.py`:

```diff
-        lighting for the keyboard, screens, system, ai, media, or calendar for the time.
+        lighting for the keyboard, screens, uptime, system, ai, media, or calendar for the time.
```

- The row in `panels.py` has the name, the title, the width in pixels, the readings that drop it, and what it's for. Its place is that on the bar.
- `build()` runs once, `refresh()` as the panel opens and every `interval` ms while it's open. `sub()` is the line beside the title.
- Nothing may block. `Reader` runs a program on a thread and calls you back on the main loop. `bg()` does that for something you press.
- `ui.py` has the parts: `Toggle`, `Slider`, `Seg`, `kv`, `item`, `meter`, `note`. Take those before you draw your own.
- For a reading on the bar that drops it, put its word in the row's empty brackets, as [above](#add-a-reading).

A panel for yourself goes in `~/.config/digitalis/quick.local.py`. [Extend it](../guides/extend.md#a-panel-behind-it) says how.

See it: `tools/dev shot quick:uptime`. Test it: build it with `world()` and `panels()` from `tests/quick/_rig.py`, as `tests/quick/test_panels.py` does.

## Add a switch to a panel

**Drag zones**, on or off, in the DISPLAY panel. The setting and its command are there already. For new ones, [add a setting](#add-a-setting) first.

In `widgets/quick/panels/display.py`:

```diff
     return {"theme": "The mode", "wall": "The wallpaper", "fx": "The screen effect", "gaps": "The window gaps",
-            "perf": "Performance mode", "night": "Night light"}.get(cmd, cmd)
+            "zones": "Drag zones", "perf": "Performance mode", "night": "Night light"}.get(cmd, cmd)
@@
         self.gaps = Toggle(lambda on: self.dg("gaps", "on" if on else "off", held=self.gaps))
+        self.zones = Toggle(lambda on: self.dg("zones", "on" if on else "off", held=self.zones))
@@
-        self.errs = {k: note(bad=True) for k in ("theme", "wall", "fx", "night", "gaps", "perf")}
+        self.errs = {k: note(bad=True) for k in ("theme", "wall", "fx", "night", "gaps", "zones", "perf")}
@@
                 switch_row("Window gaps", self.gaps), self.errs["gaps"],
+                switch_row("Drag zones", self.zones), self.errs["zones"],
@@
         self.gaps.display(st["gaps"])
+        self.zones.display(st["zones"])
```

- A panel never writes a setting. It runs the command, and `state()` reads what is saved.
- `dg()` keeps the switch where you put it until the command has ended. If it fails, the note under the row says why, and the switch goes back.
- `display()` moves the switch without running its command. `refresh()` calls it, so the switch also follows a change made elsewhere.
- Another panel does the same with `bg(lambda: run(DG, …), done)`, and `done` calls the switch's `settle()`. `set_wifi` in `network.py` is an example.

See it: `tools/dev shot quick:display --set zones=false`. Test it: `tools/check quick`.

## Add a menu row

A row that runs a command, found by typing in the Digitalis menu (`Super+Shift+T`).

In `lib/digitalis/menus.py`:

```diff
                about="For an app that missed the last colour change."),
+        dg_row("System panel", ["quick", "system"], words="load temperature processes", section="System", under="System",
+               about="The console's readings, on the bar's panel."),
         *own_part("menu"),
```

- `under` keeps the row out of sight until you type. The menu shows nine rows on purpose. A tenth, without `under`, also goes in
  `test_nine_rows_and_what_is_on` in `tests/core/test_menus.py` and on the page about [menus](../reference/menus.md#digitalis-menu).
- After the label comes the command, then the shortcut if there is one: `"Super", "D"`.
- `words` are other words that find the row when you type. `hint` is what it's set to now, at the right. `about` is the line at the menu's foot, a sentence of
  at most 56 characters.
- For a row of your own, write [`menu.local.json`](../guides/extend.md#a-row-in-the-digitalis-menu) instead.

See it: `tools/dev shot menu`. Test it: `tools/check core`.

## Add a wallpaper effect

One file, and it's in the manager, the menus and `digitalis wall list effects`.

Save as `widgets/wall/looks/image/duotone.glsl`:

```glsl
//! look duotone
//! name "Duotone"
//! about "Two tones, from the background to the accent."
//! sources feed mesh
//! param contrast float 0.5 2.0 1.2 "Contrast"

//! pass show screen
void main() {
    float light = pow(src(panelUV(vUV)).a, uP_contrast);
    outColor = vec4(finish(mix(uBg, uAcc, light)), 1.0);
}
```

- `image/` is for videos, and for models too if `sources` says `mesh`. `mesh/` draws a model's surface, and `layer/` goes over any of them.
- The `//!` lines are explained in [Write a wallpaper effect](../guides/write-an-effect.md), and in full in `widgets/wall/lookmeta.py`.
- Take colours from the palette (`uBg`, `uFg`, `uAcc`). A test measures that every effect keeps to one accent.
- [What it may cost](wallpaper-engine.md) is said there. Say `//! cost heavy` if it's a lot.

See it: `tools/dev shot effect:duotone` draws it on a model and on a video.
Test it: `python3 widgets/wall/wall.py --compile-looks`, then `tools/check wall`.

## Add a scene

A sea of letters that rises with the bass. A scene is compiled with the wallpaper and stays there. If an effect or a layer can do
it, write that.

The glyph scenes are drawn in two steps. `cellAt()` runs once for each letter and says which one it is, how bright, whether it's a head, and how far
its tint leans to the head's colour. The second step draws the letters, and this scene shares it with Rain.
Rows from `uFarRow` on are Rain's far, smaller letters. Here they lie above the screen, where the sea is empty.

In `widgets/wall/shaders.py`:

```diff
+# ---------------------------------------------------------------- tide (the bass lifts it)
+TIDE_CELLS = """
+vec4 cellAt(vec2 id) {
+    vec2 at = (id + 0.5) * uCell / uRes;
+    float crest = 0.42 + 0.10 * sin(at.x * 7.0 + uTime * 0.5) + 0.14 * uBass * uMusic;
+    float depth = crest - at.y;
+    float under = step(0.0, depth);
+    return vec4(glyphIndex(id, uTime), under * (0.12 + 0.8 * exp(-depth * 7.0)), under * step(depth, uCell.y / uRes.y), 0.3);
+}
+"""
+
 # A scene of letters: what works out its cells, and what draws them.
-GLYPH_SCENES = {"rain": (RAIN_CELLS, RAIN_SHOW), "soundbar": (SOUNDBAR_CELLS, SOUNDBAR_SHOW)}
+GLYPH_SCENES = {"rain": (RAIN_CELLS, RAIN_SHOW), "soundbar": (SOUNDBAR_CELLS, SOUNDBAR_SHOW), "tide": (TIDE_CELLS, RAIN_SHOW)}
```

In `widgets/common/labels.py`:

```diff
-          ("field", "Field", "Solar Wind"))
+          ("field", "Field", "Solar Wind"), ("tide", "Rain", "Tide"))
@@
     "field": "The solar wind parts round a planet's magnetic field.",
+    "tide": "A sea of letters that rises with the bass.",
```

In `lib/digitalis/commands.py`:

```diff
         Field · Solar Wind field|solarwind
+        Rain · Tide        tide
```

In `tools/scene-stills.py`:

```diff
-          "descent": (5000.0, 0.8), "signal": (24.5, 0.8), "field": (9.0, 0.8)}
+          "descent": (5000.0, 0.8), "signal": (24.5, 0.8), "field": (9.0, 0.8), "tide": (12.0, 1.7)}
```

In `tests/wall/test_names.py`:

```diff
-         "field": "Field · Solar Wind"}
+         "field": "Field · Solar Wind", "tide": "Rain · Tide"}
```

- `SCENES` in `labels.py` is the order everywhere. A scene there has its ID, its family and its name. `WALL_ALIASES` takes other words for it.
- A scene that isn't made of letters has a module of its own, such as `field.py`: a class that builds its programs, with `draw()` and `close()`.
  `Scenes` in `scenes.py` makes one for each screen. What it remembers from frame to frame is in `WallApp.worlds`.
- `uTime` starts again once in a while, behind a fade, so a scene must look right from any moment.
- The music is in `uBands`, `uBass` and `uMusic`, which is 0 in silence.

See it: `tools/dev shot scene:tide --time 12`, in two modes. The manager's picture comes from
`tools/dev box -o widgets/wall/stills 'python3 tools/scene-stills.py $OUT'`. Test it: `tools/check wall`.

## Add a template

Zathura, a reader for PDFs, in the mode's colours.

Save as `templates/zathurarc`:

```sh
# DIGITALIS generated, mode {{mode}}. Edit templates/zathurarc
set default-bg "{{bg}}"
set default-fg "{{fg}}"
set highlight-active-color "{{primary}}"
```

In `templates/manifest.toml`:

```diff
+[[t]]
+src = "zathurarc"
+out = "@current/zathurarc"
+about = "Colours of Zathura, for its include line"
 [[t]]
 src = "waybar-colors.css"
```

- The word DIGITALIS has to be in the first 400 characters. A file without it counts as someone's own, and gets a backup before it's overwritten.
- `@current` is `~/.config/digitalis/current`. Prefer a file there that the app includes, over writing its whole configuration.
- [Modes and colours](../reference/colours.md#tokens) lists the tokens. A filter gives another form of a colour, as in `{{bg|rgba(0.6)}}`.
- An app that is running needs telling. Say how with `app` and `reload`, [as in an entry of a person's own](../guides/theme-an-app.md#what-an-entry-says).
  The mode switch, the hue slider and IRIDIUM go by these. [Colours and a mode switch](mode-switch.md#a-mode-switch) has the order.
- For one person alone, the same template and entry go in `~/.config/digitalis/templates/`, and nothing in the repository changes.

Test it: `tools/check core` renders every template in every mode. See it: once it's merged, `digitalis render` writes the files and tells no app.

## Add a setting

`uptime`, on or off, kept in `state.json`, and the command that changes it.

In `widgets/common/settings.py`:

```diff
     Setting("claude_usage", False, (), "Claude usage on the bar", "claude-usage"),
+    Setting("uptime", True, (), "The time since the start, on the bar", "uptime"),
```

In `lib/digitalis/status.py`:

```diff
-from .state import load_state
+from .base import usage
+from .state import load_state, state_change
@@
     print(json.dumps(st, indent=2))
+
+
+def cmd_uptime(args: list[str]) -> None:
+    if args not in (["on"], ["off"]):
+        usage("uptime")
+    with state_change() as st:
+        st["uptime"] = args == ["on"]
+    print(args[0])
```

In `lib/digitalis/cli.py`:

```diff
     "bootseq": "bootseq:cmd_bootseq", "status": "status:cmd_status", "session": "session:cmd_session",
+    "uptime": "status:cmd_uptime",
```

In `lib/digitalis/commands.py`:

```diff
         "The settings and readings of the desktop, as JSON."),
+    use("uptime", "on|off", "System", "state",
+        "Whether the bar says how long the computer has been on."),
```

- The row has the key, the default, what it can be, what it's for, and the command that sets it. [All settings](../reference/settings.md) shows it.
- The default gives the type. A value of another type in the file is read as the default.
- For a word out of a few, name them in the brackets. For a number, that's the least and the most.
- Write only through `state_change()`, and do nothing slow inside it. It holds the lock that keeps two writers from losing each other's change.
- Read it with `load_state()["uptime"]` in a command, and with `read(STATE)["uptime"]` from `common/settings.py` in a widget. A resident that has to notice needs [a word or a signal](messages.md).

See it: `bin/digitalis status`. Test it: `tools/check core`.

## Add a service

A program that stays: it says each day that the computer hasn't been restarted, and says so when it's asked.

Save as `widgets/uptime/uptime.py`:

```python
#!/usr/bin/env python3
"""Say how long the computer has been on: once a day, and when asked over uptime.sock."""
from __future__ import annotations

import signal
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from common import env, labels, resident, words  # noqa: E402
from common.keep import keep  # noqa: E402
from gi.repository import GLib  # noqa: E402

SOCK = env.runtime_dir() / "uptime.sock"
DAY = 86400


def up() -> float:
    return time.clock_gettime(time.CLOCK_BOOTTIME)


def say() -> None:
    subprocess.Popen(["notify-send", "-a", "Uptime", f"On for {labels.span(up())}"], env=env.child_env())


def command(said: list[str]) -> None:
    if said[0] == "say":
        say()


def next_day() -> None:
    GLib.timeout_add_seconds(int(DAY - up() % DAY) + 1, keep(day))


def day() -> bool:
    say()
    next_day()
    return False


def main() -> None:
    loop = GLib.MainLoop()
    resident.on_signal(signal.SIGTERM, loop.quit)
    resident.write_pid("uptime")
    words.serve(SOCK, command)
    next_day()
    try:
        loop.run()
    finally:
        resident.drop_pid("uptime", SOCK)


if __name__ == "__main__":
    main()
```

In `widgets/common/protocol.py`:

```diff
     "hud.sock": (PING,),
+    "uptime.sock": (
+        Word("say", "", "Say how long the computer has been on"),
+        PING,
+    ),
```

In `lib/digitalis/services.py`:

```diff
     # Slow to look for, so after the others: the keyboard's controller, and the password prompt's stand-in
+    Service("uptime", "widgets/uptime/uptime.py", command="uptime start", at="session", watched=True, socket="uptime.sock",
+            loads=("widgets/uptime/", COMMON), called="the uptime reminder", about="Says each day how long the computer has been on"),
```

In `lib/digitalis/residents.py`:

```diff
+def cmd_uptime(args: list[str]) -> None:
+    """Handle `digitalis uptime`: start, restart or stop the reminder, or have it speak now."""
+    want = args[0] if args else "start"
+    if len(args) > 1 or want not in (*VERBS, "say"):
+        usage("uptime")
+    if want == "say":
+        send_word("uptime", "say")
+    else:
+        service("uptime", want)
+
+
 def cmd_thaw(args: list[str]) -> None:
```

In `lib/digitalis/cli.py`:

```diff
     "bootseq": "bootseq:cmd_bootseq", "status": "status:cmd_status", "session": "session:cmd_session",
+    "uptime": "residents:cmd_uptime",
```

In `lib/digitalis/commands.py`:

```diff
     use("osd", "[start|restart|stop]", "Session maintenance", "session",
         "The card that shows volume, brightness and Caps Lock changing."),
+    use("uptime", "[start|restart|stop]", "Session maintenance", "session",
+        "The reminder that the computer hasn't been restarted."),
+    use("uptime", "say", "Session maintenance", "screen",
+        "Have it say now how long the computer has been on."),
```

In `tests/core/test_protocol.py`:

```diff
         "hud.sock": set(),
+        "uptime.sock": compared(REPO / "widgets/uptime/uptime.py", "command", "said[0]"),
```

- With this record, the session starts it, `service()` restarts and stops it, the watch starts it again, and `digitalis doctor` asks it for a `ping`.
  `stop` leaves a mark, so the watch lets it be.
- `loads` are the folders whose code it runs. That's how `tools/dev reload` knows that it needs a restart.
- `test_protocol.py` compares the words of the table with those that `command()` knows and those that are sent.
- `write_pid` comes after `on_signal`, because a signal can come as soon as the PID is known, and before `words.serve`. `drop_pid` at the end takes
  both files.
- `words.serve` refuses a word that `protocol.py` doesn't list, and answers `ping` by itself.
- Wrap a repeating callback in `keep()`. GLib drops one for good after its first exception.

If it draws something, four more rules hold:

1. Call `env.preload_layer_shell()` before anything imports `gi`, because gtk4-layer-shell has to be loaded before Wayland's library. Then take
   its bindings from `env.layer_shell()`, which logs why if there are none.
2. Nothing blocks on the main loop. Read on a thread, and give the programs you start `env.child_env()`.
3. If it takes the keyboard, do it through [`common/modal.py`](keyboard-focus.md).
4. Take `widget()` for its record in `services.py`. It then gets a widget's environment, and `SIGUSR2` after a mode switch. Add it to the `USR2` row of
   `SIGNALS` in `protocol.py`, and read the style sheet again in `resident.on_signal(signal.SIGUSR2, self.restyle, stay=True)`.

If it can be switched off, keep that in [a setting](#add-a-setting) and name it as `setting` in the record.

See it: `tools/dev run widgets/uptime/uptime.py`. Test it: `tools/check core`, and with the others in a sealed session, `tests/session/test_residents.py`.

## How the recipes stay true

`tests/docs/test_recipes.py` makes each change in a copy of the repository, on its own. It fills the pages, runs the checks, and looks at the result: the
command prints, the panel opens, the shader draws, the service answers.

So a block here has to be complete, and the text before it has to name its file: ``In `FILE`:`` for a `diff`, ``Save as `FILE`:`` for a new one. The lines
without `+` must be in the file exactly once. When the code moves on, the test names the recipe and the line that isn't there any more.

A page names the words that its recipes add, in a comment like `<!-- adds: uptime Super+Alt+U -->`. The check would otherwise call them mistakes.

[All pages](../README.md)
