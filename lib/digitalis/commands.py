"""What `digitalis` can do: one record for each form of a command, in the order the help lists them.

The help, the usage errors and `digitalis help --json` are printed from this table, and
docs/reference/commands.md is filled from it. The handlers are in cli.COMMANDS. A key press never
loads this module.
"""
from __future__ import annotations

import re
from textwrap import TextWrapper, dedent
from typing import NamedTuple

from common.labels import MODES     # base puts widgets/ on sys.path
from common.panels import BAR_PANELS

CHANGES = {
    "nothing": "It only reads and prints.",
    "screen": "Something opens, closes, moves or lights up. Nothing is saved.",
    "state": "Settings or files change, and stay changed.",
    "session": "It starts, stops or restarts a program.",
    "power": "It locks, sleeps, logs out or shuts down.",
}
# On their own these say what is on. Up to 0.3.1 they switched it, so somebody's older shortcut or
# menu row can have one bare.
SWITCH = {"fx": "fx cycle", "gaps": "gaps toggle", "perf": "perf toggle", "zones": "zones toggle"}


class Use(NamedTuple):
    """One form of a command."""
    command: str            # "theme"
    args: str               # "save NAME [HUE]"
    group: str              # "Look"
    changes: str            # the most that running it alters, one of CHANGES
    summary: str            # one sentence
    detail: str = ""        # more: paragraphs, and lists in columns
    example: str = ""       # a line without its `digitalis`


def use(*fields: str, detail: str = "", example: str = "") -> Use:
    """Return a record, its detail without the indent it has below."""
    *fields, detail = fields if len(fields) > 5 else (*fields, detail)
    return Use(*fields, dedent(detail).strip("\n"), example)


INTRO = """Digitalis, every command
digitalis help has the common ones. digitalis help WORD explains one."""

OUTRO = """Reading this list
What stands in [brackets] can be left out. Of words separated by |, use one.
What stands before … can be given more than once.

Exit status
  0  It worked
  1  It didn't
  2  The command or its arguments make no sense
130  Stopped with Ctrl+C"""

# what `digitalis help` shows, each with its result
EXAMPLES = (
    ("theme next", "the next mode"),
    ("wall rain", "code rain for a wallpaper"),
    ("wall add FILE", "a video or 3D model for the library"),
    ("fx crt", "curved glass and scanlines"),
    ("kbd music", "the keys move with the music"),
    ("display extend", "one desktop across both screens"),
    ("shot", "a screenshot or a recording"),
    ("idle", "when it locks and sleeps by itself"),
    ("doctor", "what is wrong, and the command that repairs it"),
    ("update", "the newest version, installed"),
)

# Every mode by its name and its ID, in columns of three, and the names from before: they stand in a
# text with this indent.
MODE_COLUMNS = "\n        ".join("    ".join(f"{m.name} {m.id}".ljust(13) for m in MODES[i:i + 3]).rstrip() for i in range(0, len(MODES), 3))
OLDER_NAMES = ", ".join(f"{' and '.join(m.aliases[1:])} for {m.id}" for m in MODES if m.aliases[1:])

USES = (
    # Look
    use("theme", "[MODE|toggle|next|prev|reload]", "Look", "state",
        "Switch to a mode, by either of its names.", f"""
        {MODE_COLUMNS}

        custom is the hue you mix yourself, and a mode you saved goes by the name you gave it.

        toggle and next go one mode on, prev goes one back. On its own, or with reload, it applies
        the current mode again, for an app that missed the last change.

        Older names still work: {OLDER_NAMES}.
        """),
    use("theme", "list", "Look", "nothing",
        "Every mode with its hue.",
        "The asterisk is the one you're in."),
    use("theme", "hue HUE [--ground HUE] [--strength PERCENT]", "Look", "state",
        "Mix the custom colour, from 0 to 359 degrees, and switch to it.", """
        --ground gives the background a hue of its own. Without it, the greys lean to the accent.

        --strength says how much colour the background has: 0 is pure grey, 20 is usual, 40 is what
        --ground takes if you don't say, and 100 is the most that keeps text easy to read.
        """),
    use("theme", "save NAME [HUE] [--ground HUE] [--strength PERCENT]", "Look", "state",
        "Keep the custom colour, or HUE, as a mode of its own, and switch to it.", """
        --ground and --strength give it a background, as for theme hue. If you name no HUE and no
        background, it takes both from the custom colour.

        digitalis theme next goes through it too, as its key does. Saving under a name of yours again replaces it. Names are
        lower case and at most 14 characters. A longer one is cut, unless that would land it on
        another mode of yours.
        """),
    use("theme", "remove NAME", "Look", "state",
        "Delete a saved mode.",
        "If you're in it, its hue stays on as the custom colour."),
    use("fx", "[off|crt|phosphor|chroma|glitch|cycle]", "Look", "state",
        "The screen effect: crt, phosphor (Bloom), chroma (Chromatic) or glitch.", """
        On its own, it says which one is on, and cycle goes to the next. Performance mode keeps effects off, so a
        choice made there waits until it ends.
        """),
    use("night", "", "Look", "nothing",
        "How night light is set, and whether it is on now."),
    use("night", "on|off|toggle", "Look", "state",
        "Night light: warmer colours on every screen.", """
        Screenshots and the colour picker keep the true colours, and screen effects go with it. Between
        two times, toggle turns it round until the next of them.
        """),
    use("night", "auto [FROM TO]", "Look", "state",
        "Night light by itself between two times, fading in and out over a minute.",
        "They are 20:00 and 7:00 until you give others.", example="night auto 21:30 6:30"),
    use("night", "warmth KELVIN", "Look", "state",
        "How warm it is, from 2500, the warmest, to 6000."),
    use("night", "screen NAME on|off", "Look", "state",
        "Whether a screen has night light too. Leave a TV out for films.",
        "NAME is its port, such as HDMI-A-1, or its name."),
    use("text", "[PERCENT|larger|smaller|default]", "Look", "state",
        "How large text is, in Digitalis and in other programs, from 80 to 200%.", """
        On its own it says so. It's GNOME's setting. The bar and the title bars keep theirs. To make everything
        larger, use digitalis display scale.
        """, example="text 125"),
    use("pointer", "[PIXELS|larger|smaller|default]", "Look", "state",
        "How large the pointer is, from 16. 24 is the usual size. 96 is the largest, and 48 with a screen at 125 to 200%."),
    use("motion", "[on|off|toggle]", "Look", "state",
        "Whether things slide and fade. Off, the wallpaper stands still too.",
        "It's GNOME's setting, so other programs follow. Blur and shadows stay, unlike in performance mode."),

    # Wallpaper
    use("wall", "[on|off|toggle|cycle|restart]", "Wallpaper", "state",
        "On its own, or with toggle, switch the wallpaper on or off.", """
        cycle goes through the scenes, your own ones too, then your last video, model and playlist if you have them.
        restart starts it again.

        start means on and stop means off.
        """),
    use("wall", "list [CATEGORY] [--json]", "Wallpaper", "nothing",
        "What there is, all of it or one category.", """
        The asterisk is what's showing.

        scenes  videos  models  effects  layers  cameras  playlists

        The first word on each line is the ID that the commands take. An effect's settings are in
        digitalis wall list effects --json.

        One of your own that has a mistake in it is called broken, with the file, the line and what
        is wrong there.

        The older words work too: feeds or clips, meshes, looks, rigs and reels.
        """),
    use("wall", "manage [scenes|videos|models|playlists] [--add]", "Wallpaper", "screen",
        "The wallpaper manager (Super+Alt+W), on that tab.",
        "If it's open already, it comes to the front. --add opens the file chooser."),
    use("wall", "add FILE… [--name NAME] [--up y|z|-z|x] [--json]", "Wallpaper", "state",
        "Add videos or 3D models to the library.", """
        It doesn't show them yet. --name goes with one file only. --up says which axis points up in
        an OBJ, PLY, STL or glTF 2.0 model that comes in lying down. --json prints progress and
        results, one JSON object a line.
        """, example='wall add "Night drive.mp4" --name Night'),
    use("wall", "scan", "Wallpaper", "state",
        "Add whatever is new in the drop folders, videos and models, in ~/.local/share/digitalis/wall/media"),
    use("wall", "retry ID [FILE]", "Wallpaper", "state",
        "Import one again that failed.",
        "If the file has moved, say where it is now."),
    use("wall", "thumbs", "Wallpaper", "state",
        "Draw the model previews that are missing."),
    use("wall", "rename ID NAME", "Wallpaper", "state",
        "Give a video or model another name.",
        "Its ID stays."),
    use("wall", "remove ID", "Wallpaper", "state",
        "Take a video or model out of the library.", """
        There's no undo, and a copy that Digitalis made goes with it. Your original stays, and so
        does a file you put in a drop folder yourself. The built-in models can't be removed. rm is
        short for remove.

        If a video and a model share an ID, write video:ID or model:ID. The same goes for retry and
        rename.
        """),
    use("wall", "scene [SCENE]", "Wallpaper", "state",
        "Show a scene, by either of its names, or go back to the last one.", """
        Rain · Spectrum    rain|spectrum
        Rain · Equaliser   soundbar|equaliser|equalizer|eq
        LiDAR · City       lidar|city
        LiDAR · Highway    highway|hwy
        Sound · City       sound-city
        Sound · Highway    sound-highway
        LiDAR · Descent    descent|mountain
        Circuit · Signal   signal|circuit|board
        Field · Solar Wind field|solarwind

        A scene of your own goes by the ID in its file.
        """),
    use("wall", "SCENE [KEY=VALUE…] [layers LAYER[+LAYER…]|none] [LAYER.KEY=VALUE…]", "Wallpaper", "state",
        "Show a scene, with layers over it if you like.", """
        The scenes share their layers, so they stay on when you go to the next one.

        A scene of your own can have settings, which KEY=VALUE sets. The built-in ones have none.
        """, example="wall rain layers rings+hud rings.react=1"),
    use("wall", "video [ID|NAME|FILE] [effect EFFECT[+LAYER…]] [fit fill|panel] [overlay on|off] [layers LAYER[+LAYER…]|none] [KEY=VALUE…]", "Wallpaper", "state",
        "Play a video.", """
        A file that isn't in the library is added first. On its own, it plays the last one or, if
        that's gone, the most recent one still there.

        fill covers the screen, panel shows the whole picture. overlay is the layer called Detect
        boxes.

        feed and clip mean video.
        """),
    use("wall", "model [ID|NAME|FILE] [effect EFFECT[+LAYER…]] [camera still|orbit|drift|cinema] [floor grid|none] [layers LAYER[+LAYER…]|none] [KEY=VALUE…]", "Wallpaper", "state",
        "Show a 3D model, found or added the same way as a video.",
        "mesh and 3d mean model, and rig means camera.",
        example="wall model knot effect ink camera orbit"),
    use("wall", "effect EFFECT[+LAYER…] [KEY=VALUE…]", "Wallpaper", "state",
        "Draw the current video or model another way.", """
        cycle and shuffle keep changing the effect by themselves.

        KEY=VALUE sets something of the effect, LAYER.KEY=VALUE of a layer and camera.KEY=VALUE of a
        model's camera. react, for those that have it, is how much the music moves them, from 0 to
        1.

        A value that can't be read or is out of range changes nothing, and the message says what the
        setting takes.

        This works after video and model too. look and fx mean effect, rig.KEY means camera.KEY, and
        EFFECT.KEY=VALUE is fine as well.
        """, example="wall effect ink camera.speed=2"),
    use("wall", "layers LAYER[+LAYER…]|none [LAYER.KEY=VALUE…]", "Wallpaper", "state",
        "Put these layers over what is showing, in place of the ones there.",
        "none and off take them all away."),
    use("wall", "playlist [NAME|next|prev]", "Wallpaper", "state",
        "Play a playlist, by its name or ID.", """
        On its own, it plays the last one, or the first if that's gone. An empty one can't play.

        next and prev skip within the one that's playing.

        reel means playlist.
        """),
    use("wall", "playlist list [--json]", "Wallpaper", "nothing",
        "Your playlists."),
    use("wall", "playlist new NAME [ITEM…]", "Wallpaper", "state",
        "Make a playlist, empty or with these items.",
        example="wall playlist new Night rain@2m model:knot:ink"),
    use("wall", "playlist add NAME [ITEM…]", "Wallpaper", "state",
        "Add items to the end or, if you name none, what is showing now.", """
        A playlist that doesn't exist yet is made.

        An ITEM is a scene, video:ID[:EFFECT], model:ID[:EFFECT[:CAMERA]] or current. A name does in
        place of an ID. model:ID::CAMERA leaves the effect out, and layers follow the effect with a
        +, as in model:knot:ink+hud. digitalis wall bench takes the same items.

        A scene brings the layers that are on over the scenes. An effect, its layers and a camera
        that you name bring the settings you gave them last.

        An item stays for 60 seconds unless you say how long after an @. @90 and @90s are seconds
        and @2m is minutes, from 1 second to a day. @clip is once through a video, @2x is twice, and
        @rig is once round for a model's camera.

        A playlist can't hold another playlist.
        """),
    use("wall", "playlist set NAME KEY VALUE [KEY VALUE]…", "Wallpaper", "state",
        "Change how a playlist runs, one pair or several.", """
        name NEW                         What it's called.
        order loop|shuffle               In order, or shuffled.
        transition cut|fade|slant|glitch How one gives way to the next.
        kick on|off                      Change on the beat.

        With kick on and music playing, a change waits up to 2 seconds for a kick drum. on_kick
        means kick.
        """, example="wall playlist set Night order shuffle kick on"),
    use("wall", "playlist rm NAME", "Wallpaper", "state",
        "Delete a playlist.",
        "Its videos and models stay in the library. remove does the same."),
    use("wall", "status [--json]", "Wallpaper", "nothing",
        "What the wallpaper is and, while it runs, its frame rate, its video decoder and the playlist item on screen."),
    use("wall", "check [--json]", "Wallpaper", "nothing",
        "Compile your own effects, layers and scenes, and name the mistakes.", """
        It gives the file, the line and what is wrong there, and ends with 1 if something is. The
        GLSL can only be tried inside a session. Elsewhere it reads the headers, and says so.
        """),
    use("wall", "setup [--dry-run] [--yes] [--check]", "Wallpaper", "state",
        "Install gstreamer1.0-plugins-extra, so that videos are decoded on the graphics chip and stay there.", """
        It asks first, and then for your password. --dry-run shows what it would do, --yes skips its
        own question.

        It then checks once that this doesn't wake the discrete GPU, since other apps would do the
        same. --check does only that again.
        """),
    use("wall", "bench [ITEM…] [--secs SECONDS] [--json]", "Wallpaper", "screen",
        "What the wallpaper costs: frame rate, GPU time, CPU load and memory.", """
        On its own, it measures what is showing now, otherwise it shows and measures each ITEM in
        turn.

        light, medium or heavy is the GPU time of a frame at 1920 × 1080: under 1 ms, under 3 ms, or
        more. That's what an effect's file says after //! cost.

        It takes 20 seconds each. SECONDS can be 2–600, though measuring stops at 120.
        """, example="wall bench rain model:knot:ink --secs 10"),

    # Keyboard lighting
    use("kbd", "[status]", "Keyboard lighting", "nothing",
        "What the keyboard lighting is doing, as JSON."),
    use("kbd", "LAYER[+LAYER…]", "Keyboard lighting", "state",
        "Light the keys of an MSI MysticLight keyboard (USB 0db0:1605).", """
        flow, solid, breathe, rainbow and heat (CPU load) fill the board. wave, music and keys go
        over them, as in digitalis kbd flow+music. The older words work too: theme for solid, pulse
        for breathe, cpu for heat, audio for music, default and stock for flow.
        """),
    use("kbd", "toggle LAYER", "Keyboard lighting", "state",
        "Add a layer, or take it off if it's on."),
    use("kbd", "off", "Keyboard lighting", "state",
        "Darken the keys."),
    use("kbd", "stop", "Keyboard lighting", "state",
        "Stop driving the keyboard.",
        "The keys hold the last frame."),
    use("kbd", "brightness N", "Keyboard lighting", "state",
        "From 0 to 100% of the maximum that Fn+F8 sets."),
    use("kbd", "speed N", "Keyboard lighting", "state",
        "How fast the lights move, from 0 to 100.",
        "50 is normal."),
    use("kbd", "test [--dry-run]", "Keyboard lighting", "screen",
        "Light one zone for 2 seconds, then the whole board in the accent."),
    use("kbd", "bench [--dry-run]", "Keyboard lighting", "screen",
        "Count how many full updates the board takes in 3 seconds.",
        "With --dry-run, neither of the two sends anything to it."),
    use("kbd", "probe", "Keyboard lighting", "nothing",
        "Which device it is, and whether you may write to it, as JSON."),

    # Windows
    use("overview", "[toggle|open|close]", "Windows", "screen",
        "Every window on this workspace, side by side (Super+Tab)."),
    use("snap", "l|r|u|d", "Windows", "screen",
        "Put the window in the left, right, top or bottom half.",
        "The same direction again fills the screen."),
    use("equalize", "", "Windows", "screen",
        "Even out the tiles on this workspace (Super+=)."),
    use("zones", "[on|off|toggle]", "Windows", "state",
        "Drag zones: the places that light up while you drag a window, and the layout strip.",
        "On its own, it says whether they're on."),
    use("gaps", "[on|off|toggle]", "Windows", "state",
        "The space between windows.",
        "On its own, it says whether it's on."),
    use("close", "[ADDRESS]", "Windows", "session",
        "Ask the window in front, or the one at ADDRESS, to close.", """
        If that was the app's last one and it would stay behind in the tray, or play on unseen, it's
        asked to quit as well.
        """),
    use("win", "", "Windows", "screen",
        "Window options for the window in front (Super+M)."),
    use("keys", "", "Windows", "screen",
        "The cheat sheet: every shortcut (Super+/)."),
    use("docs", "[WORD…]", "Windows", "screen",
        "These pages in your browser or, with words, what they say about them.", """
        It works offline. The first time takes a second or two.
        """, example="docs second screen"),

    # Panels and menus
    use("quick", "[PANEL]", "Panels and menus", "screen",
        "Open or close one of the bar's panels.", """
        It's the sound panel unless you name another: audio, display, network, bluetooth, power,
        lighting for the keyboard, screens, system, ai, media, or calendar for the time.

        A panel that dropped because the pointer rests there stays open.
        """),
    use("quick", "local", "Panels and menus", "screen",
        "Your own panel, if quick.local.py defines one."),
    use("quick", "close", "Panels and menus", "screen",
        "Close the panel.",
        "It won't drop again until the pointer has moved away."),
    use("hud", "", "Panels and menus", "screen",
        "The system console (Super+D)."),
    use("peek", "", "Panels and menus", "screen",
        "The bar, over a fullscreen window (Super+Z)."),
    use("launcher", "[apps|run|windows]", "Panels and menus", "screen",
        "The launcher, on that tab.",
        "If it's open, it closes."),
    use("menu", "", "Panels and menus", "screen",
        "The Digitalis menu (Super+Shift+T)."),
    use("power", "", "Panels and menus", "screen",
        "The Power menu (Super+Esc)."),
    use("clip", "", "Panels and menus", "screen",
        "Clipboard history (Super+V)."),
    use("notifications", "[ID]", "Panels and menus", "screen",
        "Notifications: what each one offers, and the earlier ones (Super+Ctrl+N).",
        "Picking an earlier one copies its text. ID is the number that makoctl list gives one on the screen. It ends when you've picked or closed it."),
    use("notifications", "clear", "Panels and menus", "state",
        "Dismiss every notification (Super+N)."),
    use("dnd", "[on|off|toggle]", "System", "state",
        "Do not disturb: notifications stay out of sight.",
        "On its own, it switches it."),
    use("dnd", "get", "System", "nothing",
        "Whether Do not disturb is on.",
        "It's none if no notification service answers."),
    use("llm", "", "Panels and menus", "screen",
        "Your Ollama models: chat with one, or unload it."),
    use("emoji", "", "Panels and menus", "screen",
        "The emoji picker (Super+.)."),
    use("shot", "[ui|region|record]", "Panels and menus", "screen",
        "The capture toolbar (Print Screen), ready for a selection with region or for a recording with record.", """
        The same again closes it, and stops a recording that is running.

        area means region, rec means record.
        """),
    use("shot", "screen|window", "Panels and menus", "state",
        "Take a screenshot now, of the screen the pointer is on or of the window in front.",
        "full means screen."),
    use("shot", "stop", "Panels and menus", "state",
        "Stop recording."),
    use("btop", "", "Panels and menus", "screen",
        "The task manager.",
        "If its window is open elsewhere, it comes here."),
    use("agent", "[opencode|claude]", "Panels and menus", "screen",
        "OpenCode or Claude Code in a terminal.",
        "It's OpenCode unless you say. If its window is open elsewhere, it comes here."),
    use("media", "[focus [--dry-run]]", "Panels and menus", "screen",
        "Go to the window that is playing.", """
        If nothing is, it starts the player you named in quick.local.py. focus says the same.

        --dry-run prints where it would go.
        """),

    # System
    use("doctor", "[--json]", "System", "nothing",
        "What is wrong with the desktop, and the command that repairs it.", """
        It looks at the programs, your settings, shortcuts and menu rows, the installed links and
        packages, the colours, Hyprland and the sound server, and repairs nothing itself. It also
        names files of Digitalis itself that are edited, which is no fault but can stop an update.

        The exit status is 1 if something is wrong. --json is for scripts, with every program in it.
        """),
    use("update", "[--check]", "System", "state",
        "Get the newest version of Digitalis and install it.", """
        It says what is new and whether to log out, and restarts what still runs the old version.
        Your settings and own files stay. If you've edited files of Digitalis itself, your changes
        are merged with the new version, and a branch keeps them as they were. If the two don't go
        together, or there's no network, everything stays as it was.

        It runs the installer's part too: links, settings files and launcher entries. That asks for
        your password only if a package that Digitalis needs or a system file of its own is
        missing. It says which packages first, and without a terminal it stops there.

        --check says what would come, and whether it would go through, and changes nothing.
        """),
    use("update", "--set-aside", "System", "state",
        "Update without your own changes to the files of Digitalis itself.",
        """
        For when an update stops because of them. They move to a branch. At the end it says which of
        your own files each belongs in, and for a shortcut the lines to put there. The rest is as
        with digitalis update.
        """),
    use("status", "", "System", "nothing",
        "The settings and readings of the desktop, as JSON."),
    use("version", "", "System", "nothing",
        "Which version this is: its number, its commit and its folder.",
        "It says so if files of Digitalis itself are edited. --version does the same."),
    use("perf", "[on|off|toggle]", "System", "state",
        "Performance mode: no blur, shadows, motion or screen effect, and the wallpaper holds a dimmed still.",
        "On its own, it says whether it's on."),
    use("brightness", "[get]", "System", "nothing",
        "How bright the built-in screen is, in percent.",
        "It's none on a computer without a backlight."),
    use("brightness", "up|down", "System", "screen",
        "One step brighter or darker."),
    use("brightness", "set PCT", "System", "screen",
        "From 1 to 100%."),
    use("brightness", "dim [PCT]", "System", "screen",
        "Dim to 15%, or to PCT, until you touch a key or the pointer.",
        "A screen that is nearly that dark already dims to a third of what it is."),
    use("brightness", "restore", "System", "screen",
        "Bring back the brightness from before a dim."),
    use("display", "[status]", "System", "nothing",
        "How the screens are set up, and the ones that are there."),
    use("display", "panel|mirror|extend|external|next", "System", "state",
        "What the second screen shows (Super+P).", """
        next goes to the next one.

        panel     Laptop only          laptop and pc mean the same
        mirror    Duplicate            duplicate and same
        extend    Extend
        external  Second screen only   second, tv and other
        """),
    use("display", "modes", "System", "nothing",
        "The resolutions and refresh rates the second screen offers."),
    use("display", "res WIDTHxHEIGHT[@HZ]|preferred|highres|highrr|default", "System", "state",
        "The second screen's resolution.", """
        preferred is the one it asks for, highres the largest, highrr the fastest. default goes back
        to your own settings file, local.conf. A screen with settings of its own keeps them: for one,
        use digitalis display screen.
        """, example="display res 1920x1080@60"),
    use("display", "scale N|auto|default", "System", "state",
        "How large things are on the second screen, from 0.25 to 4.",
        "auto leaves it to Hyprland, default to local.conf."),
    use("display", "screen NAME WORD [VALUE]…", "System", "state",
        "One screen's own settings, as many as you like at once.", """
        NAME is its port, such as HDMI-A-1, or its name in `digitalis display json`.

        extend        a desktop of its own
        mirror OTHER  the picture of any other screen
        off           nothing
        res, scale    as above, for this screen
        at XxY        where its top left corner is on the desktop
        turn 90       turned by 0, 90, 180 or 270 degrees

        A screen keeps them on whichever port it's plugged in. Super+P goes back to one choice for all.
        """, example="display screen HDMI-A-1 res 3840x2160@60 scale 1.5 at 2048x0"),
    use("display", "open [NAME]", "System", "screen",
        "The Screens window: arrange them, and set each one up."),
    use("display", "json", "System", "nothing",
        "All screens with their modes and settings, for programs."),
    use("display", "apply [SECONDS]", "System", "state",
        "Set several screens at once, from a line of JSON on standard input, for programs.", """
        The line has {"KEY": SETTINGS}, both as `digitalis display json` has them. With SECONDS, it all
        goes back unless a line that says keep follows in time.
        """),
    use("gpus", "[igpu|both]", "System", "state",
        "Which GPUs the desktop opens at login.", """
        igpu is only the one that drives the built-in screen, and leaves the ports on the discrete
        GPU dark. both is the default. The discrete GPU still sleeps while no screen is on it.

        On its own, it prints the choice. A change waits for your next login.
        """),
    use("games", "[list]", "System", "nothing",
        "Your installed Steam games, and which GPU each one is set to use."),
    use("games", "gpu [--dry-run]", "System", "state",
        "Have Steam start its games on the discrete GPU, by putting prime-run in their launch options.", """
        It's for an NVIDIA card beside an integrated GPU, and Digitalis does it by itself for a new
        game once Steam is closed. Quit Steam first. --dry-run only lists the changes.
        """),
    use("games", "gpu on|off GAME… [--dry-run]", "System", "state",
        "Let a game have the discrete GPU, or keep it off.", """
        GAME is its ID or a part of its name that no other game has.

        Taking prime-run out in Steam keeps a game off as well.
        """, example='games gpu off "Night drive" --dry-run'),
    use("claude-usage", "[on|off|refresh]", "System", "state",
        "Your Claude plan's limits, as JSON.", """
        refresh asks Claude Code for a new reading first.

        on puts them in the bar and the AI panel. For that, Digitalis adds itself to Claude Code's
        status line. off takes it out again.
        """),
    use("cursor", "[status]", "System", "state",
        "Put on the pointer in the mode's colours, made first if need be.",
        "status says which one that is and whether it's made."),
    use("lock", "", "System", "power",
        "Lock the screen (Super+L).",
        "Over ssh, from cron or on a text console, it locks the desktop that runs, and ends with 1 if it couldn't."),
    use("sleep", "", "System", "power",
        "Lock the screen, then sleep.",
        "If the lock can't be confirmed, the computer stays awake and says so."),
    use("idle", "", "System", "nothing",
        "When the screen locks and the computer sleeps by itself."),
    use("idle", "lock 2m|5m|10m|30m|never", "System", "state",
        "Lock after this long without a key or the pointer.",
        "The screen dims a minute before, and goes off a minute after."),
    use("idle", "sleep 15m|30m|1h|2h|never", "System", "state",
        "Sleep after this long.",
        "It never comes before the screen is off."),
    use("idle", "ac awake|same", "System", "state",
        "When plugged in, stay awake, which is the default, or use the same times as on battery."),
    use("idle", "awake on|off", "System", "state",
        "Stay awake for now: no dimming, locking or sleep by itself, on battery too.",
        "It ends when you switch it off or log out. Locking the screen yourself still lets it sleep."),
    use("autostart", "", "System", "nothing",
        "The programs that start at login, and why one doesn't."),
    use("autostart", "on|off|toggle NAME", "System", "state",
        "Have a program start at login, or no longer.", """
        on takes any installed app. It's the same list as in GNOME, so it counts there too.

        What Digitalis does itself, such as a second applet for the network, stays out.
        """, example="autostart on Thunderbird"),
    use("bootseq", "", "System", "screen",
        "Play the start-up check again, in this terminal."),

    # Session maintenance
    use("session", "", "Session maintenance", "session",
        "What Hyprland runs at login: write the settings out and start everything that belongs to the desktop."),
    use("session", "end reboot --into NAME", "Session maintenance", "power",
        "Restart into another system, just this once.", """
        NAME is a part of its name in the list that efibootmgr prints, such as Windows, or its
        number there. It asks for a password. Without one, or if there's no such system, nothing
        closes, and a notification says why.
        """, example="session end reboot --into Windows"),
    use("session", "end logout|reboot|firmware|poweroff [-- COMMAND ARG…]", "Session maintenance", "power",
        "Log out, restart, restart to UEFI setup or shut down.", """
        Every window is asked to close first. Save your work: not every app reminds you.

        COMMAND runs before anything closes, for example to choose what starts next. If it fails, or
        a password it asks for doesn't come within 60 seconds, the session stays as it is.
        """),
    use("render", "[MODE]", "Session maintenance", "state",
        "Write the current mode's files again without telling any app.",
        "MODE can only be the mode you're in. digitalis theme MODE switches."),
    use("apply", "", "Session maintenance", "state",
        "Set the pointer, the GTK, icon and btop themes and the fonts to the current mode's."),
    use("theme", "preview HUE", "Session maintenance", "state",
        "Show and keep a custom hue without the slow parts, for scripts.",
        "It gives way to a switch that is under way."),
    use("theme", "live", "Session maintenance", "state",
        "What the slider talks to: one hue a line on standard input, then settle HUE for the full change.",
        "It ends with its input."),
    use("drift", "", "Session maintenance", "session",
        "IRIDIUM's motion: once round the spectrum every 2 minutes, while the screen is on and unlocked.",
        "That mode starts it by itself."),
    use("cursor", "--build BODY EDGE LO HI", "Session maintenance", "state",
        'Make a pointer from four quoted colours, such as "#ff8800".',
        "It's put on only if they are still the mode's when it's done."),
    use("lockart", "[build]", "Session maintenance", "state",
        "Whether the lock screen's pictures for this mode are drawn.",
        "build draws them if not. Neither locks the screen."),
    use("idle", "apply", "Session maintenance", "session",
        "Write the lock and sleep times out again and restart what keeps them."),
    use("idle", "watch", "Session maintenance", "session",
        "The session's watch: it starts again what has died, and follows the charger, the battery, the screens and your config files."),
    use("text", "follow", "Session maintenance", "state",
        "Give the notifications and Qt programs the text size of GNOME's setting. The panels run it when that changes."),
    use("motion", "follow", "Session maintenance", "state",
        "Have Hyprland do what GNOME's setting says. The panels run it when that changes."),
    use("perf", "game-start|game-end", "Session maintenance", "state",
        "Performance mode for the length of a game.",
        "It ends with the game only if the game began it."),
    use("close", "--after ADDRESS PID [CLASS [WORKSPACE]]", "Session maintenance", "session",
        "The second half of close, for a window that has been asked already: see whether its app stays behind."),
    use("close", "--tray NAME", "Session maintenance", "session",
        "Quit the app with that name on the session bus. It is the Quit that the bar adds to a tray icon's menu."),
    use("overview", "start|restart|stop", "Session maintenance", "session",
        "Start the overview out of sight, or stop it.",
        "After stop it stays away until you open it or log in again."),
    use("zones", "start|restart|stop", "Session maintenance", "session",
        "Start or stop the program behind drag zones, the edges of windows and the shortcuts that move them."),
    use("quick", "start|restart|stop", "Session maintenance", "session",
        "Start the bar's panels with none open, or stop them.",
        "After stop, resting the pointer on the bar opens nothing. A click starts them again."),
    use("quick", "hush KEY", "Session maintenance", "screen",
        "Tell the panels that a reading of the bar was clicked for something else, such as mode: its panel waits its usual time again."),
    use("hud", "start|restart|stop", "Session maintenance", "session",
        "Start the system console out of sight, or stop it.",
        "After stop it stays away until you open it or log in again."),
    use("shot", "start|restart|quit", "Session maintenance", "session",
        "Start the capture toolbar out of sight, or stop it.",
        "restart and quit finish a recording first. stop only ends the recording."),
    use("modal", "[start|restart|stop]", "Session maintenance", "session",
        "The watcher that gives the shortcuts back if a menu dies while it has the keyboard."),
    use("modal", "status|sync", "Session maintenance", "session",
        "Put the shortcuts in step, and say what has the keyboard."),
    use("modal", "release", "Session maintenance", "session",
        "Take the keyboard back from a menu that is stuck (Super+Ctrl+Esc).",
        "One that doesn't let go is stopped."),
    use("bar", "", "Session maintenance", "session",
        "Run the bar, and start it again when it stops."),
    use("bar", "on|off", "System", "state",
        "The bar at the top.",
        "off is for a bar of your own. A Waybar that you start with files of its own is left alone in any case."),
    use("bar", "restart", "Session maintenance", "session",
        "Start the bar afresh, and what keeps it running."),
    use("osd", "[start|restart|stop]", "Session maintenance", "session",
        "The card that shows volume, brightness and Caps Lock changing."),
    use("clip", "start|restart|stop", "Session maintenance", "session",
        "What puts your copies into the history, and keeps them when their program ends.",
        "After stop, nothing more is kept until the next login."),
    use("thaw", "[start|restart|stop]", "Session maintenance", "session",
        "A helper for terminals that stay frozen after a change of workspace, which Hyprland 0.55 has fixed.",
        "There it ends by itself."),
    use("menus", "[start|restart|stop]", "Session maintenance", "session",
        "The program behind the launcher, the cheat sheet and the menus."),
    use("auth", "[start|restart|stock|watch]", "Session maintenance", "session",
        "The administrator's password prompt.",
        "stock goes back to hyprpolkitagent, watch is what keeps ours running."),
    use("waybar", "MODULE", "Session maintenance", "nothing",
        "What the bar asks for its readings.", """
        Some go on printing.

        mode  gpu  ollama  perf  claude  kbd  screens  media  net  system
        transport  tray
        """),
)

# not in the list, which would begin with itself
HELP = use("help", "[all|COMMAND] [--json]", "", "nothing",
           "Ten commands to start with, all of them, or one.",
           "--json prints the records of all or of one, with what each form changes.")

WIDTH = 74                  # of a line of help that shows a form
PROSE = 67                  # of the text under it, which is set in by 6
USAGE_MAX = 10              # forms that a usage error shows. `wall` has 30


# ── reading the table
def args_of(use: Use) -> list[str]:
    """Return the arguments of a form, one by one. A group in brackets stays whole."""
    found, depth, start = [], 0, 0
    for i, ch in enumerate(use.args + " "):
        depth += (ch == "[") - (ch == "]")
        if ch == " " and not depth:
            found.append(use.args[start:i])
            start = i + 1
    return [a for a in found if a]


def forms(start: str) -> list[Use]:
    """Return the forms that begin with these words, such as "zones" or "wall playlist add"."""
    want = start.split()

    def begins(use: Use) -> bool:
        words = [use.command, *(a.strip("[]") if a.startswith("[") else a for a in args_of(use))]
        return len(words) >= len(want) and all(w == word or w in word.split("|") for w, word in zip(want, words))
    return [use for use in (*USES, HELP) if begins(use)]


def paragraphs(use: Use) -> list[str]:
    """Return the detail as paragraphs of one line each. One set in columns keeps its lines."""
    return [p if "  " in p else " ".join(p.split()) for p in use.detail.split("\n\n") if p]


def records(command: str = "") -> list[dict]:
    """Return the forms of one command, or all, as dictionaries for JSON."""
    return [{"form": f"digitalis {use.command} {use.args}".strip(), **use._asdict(), "detail": paragraphs(use)}
            for use in (*USES, HELP) if command in ("", use.command)]


# ── printing it. `cols` is the width of the window, 0 for a file or a pipe
def wrap(text: str, width: int, first: str = "", rest: str = "") -> list[str]:
    """Wrap one line. A list of choices can also break after a |."""
    folds = TextWrapper(width, initial_indent=first, subsequent_indent=rest, break_on_hyphens=False)
    folds.wordsep_simple_re = re.compile(r"(\s+|(?<=\w\|))")
    return folds.wrap(text) or [""]


def narrow(lines: list[str], cols: int, rest: str = "") -> list[str]:
    """Return the lines with those wrapped that are too long for the window."""
    return [part for line in lines for part in ([line] if not cols or len(line) <= cols else
                                                wrap(line.strip(), cols, line[:len(line) - len(line.lstrip())], rest))]


def form(use: Use, first: str, rest: str, width: int = WIDTH) -> list[str]:
    """Return `digitalis theme save NAME [HUE]` on as many lines as it needs.

    It is broken between its arguments.
    """
    lines = [f"{first}digitalis {use.command}"]
    for arg in args_of(use):
        if len(lines[-1]) + 1 + len(arg) > width:
            lines.append(rest + arg)
        else:
            lines[-1] += " " + arg
    return lines


def help_lines(use: Use, cols: int = 0) -> list[str]:
    """Return a form with what it does under it."""
    indent = " " * 6
    first, *more = paragraphs(use) or [""]
    text = [f"{use.summary} {first}".strip(), *more] if "  " not in first else [use.summary, first, *more]
    out = narrow(form(use, "  ", indent), cols, indent)
    for p in text:
        if "  " in p:
            out += narrow([indent + line for line in p.split("\n")], cols, indent)
        else:
            out += wrap(p, min(PROSE + len(indent), cols or WIDTH), indent, indent)
    return out + narrow([f"{indent}Example    digitalis {use.example}"] if use.example else [], cols, indent)


def help_of(command: str, cols: int = 0) -> str:
    """Return the help of one command: each of its forms, wherever the table has it."""
    return "\n".join(line for use in (*USES, HELP) if use.command == command for line in help_lines(use, cols))


# What people look for -> a word that the text of a command has.
ALSO = {"wifi": "network", "wi-fi": "network", "internet": "network", "vpn": "network", "sound": "audio", "volume": "audio", "mute": "audio",
        "speaker": "audio", "microphone": "audio", "music": "media", "song": "media", "calendar": "clock", "shutdown": "power", "poweroff": "power",
        "reboot": "power", "restart": "power", "logout": "power", "monitor": "screen", "temperature": "console", "caffeine": "awake",
        "screensaver": "locks", "gpu": "gpus", "tiling": "tiles", "search": "launcher", "apps": "launcher"}
FOUND_MAX = 8


def about(words: list[str], cols: int = 0) -> str:
    """Return the forms whose text has all of these words, a line of what each does under it, or ""."""
    want = [ALSO.get(w.lower(), w.lower()) for w in words]
    if min(map(len, want)) < 3:
        return ""

    def hits(use: Use) -> bool:
        text = f"{use.command} {use.args} {use.summary} {use.detail}".lower()
        return all(re.search(rf"\b{re.escape(w)}", text) for w in want)
    found = [use for use in USES if use.group != "Session maintenance" and hits(use)]
    found.sort(key=lambda use: want[0] not in f"{use.command} {use.args} {use.summary}".lower())
    if not found:
        return ""
    titles = {p.name: p.title for p in BAR_PANELS if p.name != "power"}         # that word is a command too
    if panel := next((w for w in want if w in titles), ""):
        found = [use._replace(args=panel, summary=f"Open or close the panel {titles[panel]}.") if (use.command, use.args) == ("quick", "[PANEL]") else use for use in found]
        found.sort(key=lambda use: use.args != panel)
    lines = [line for use in found[:FOUND_MAX] for line in [*narrow(form(use, "  ", " " * 6), cols, " " * 6), *wrap(use.summary, min(PROSE + 6, cols or WIDTH), " " * 6, " " * 6)]]
    return "\n".join([f"About {' '.join(words)}:", "", *lines, *([f"  and {len(found) - FOUND_MAX} more"] if len(found) > FOUND_MAX else [])])


def help_all(cols: int = 0) -> str:
    """Return every command under the heading of its group."""
    out, group = narrow(INTRO.split("\n"), cols), ""
    for use in USES:
        if use.group != group:
            group = use.group
            out += ["", group]
        out += help_lines(use, cols)
    return "\n".join([*out, "", *narrow(OUTRO.split("\n"), cols), ""])


def help_common(cols: int = 0) -> str:
    """Return the examples that `digitalis help` starts with."""
    wide = max(len(line) for line, _what in EXAMPLES)
    rows = [f"  digitalis {line:<{wide}}    {what}" for line, what in EXAMPLES]
    if cols and max(map(len, rows)) > cols:
        rows = [part for line, what in EXAMPLES for part in [f"  digitalis {line}", *narrow([" " * 6 + what], cols, " " * 6)]]
    return "\n".join([*narrow(["Digitalis, ten commands to start with"], cols), "", *rows, "",
                      *narrow(["digitalis help all lists the rest, digitalis help WORD explains one."], cols)])


def usage_text(start: str, note: str = "") -> str:
    """Return the forms that begin with these words, for whoever got one wrong, and a note.

    A form that is alone needs no note: what it does stands there, and what can be written if that
    is in columns.
    """
    uses = forms(start)
    if len(uses) == 1 and not note:
        note = "\n".join([uses[0].summary, *(p for p in paragraphs(uses[0]) if "  " in p)])
    if len(uses) > USAGE_MAX:
        uses, note = uses[:1], note or f"digitalis help {start} has the rest."
    lines = [line for i, use in enumerate(uses) for line in form(use, " " * 7 if i else "usage: ", " " * 11, 80)]
    return "\n".join([*lines, *narrow([f"  {line}" for line in note.split("\n") if line], 80, "  ")])
