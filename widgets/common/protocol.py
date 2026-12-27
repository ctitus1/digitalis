"""What can be sent to a widget: the words of the sockets and FIFOs, JSON requests and signals.

common/words.py refuses a word that isn't here, and the documentation's tables are filled from here.
Sockets and FIFOs are in $XDG_RUNTIME_DIR/digitalis/. Keys load this: no import but namedtuple.
"""
from collections import namedtuple

Word = namedtuple("Word", "word args about")
Request = namedtuple("Request", "example about")
Sig = namedtuple("Sig", "signal to about")          # signal: "USR2", or N for SIGRTMIN+N

PING = Word("ping", "", "Answer `{\"ok\": true}` once the main loop has a moment")

MESSAGES = {
    "menu.fifo": (
        Word("launcher", "", "Open the launcher, or close it if it's open"),
        Word("apps", "", "The same as `launcher`"),
        Word("run", "", "Open the launcher at its commands"),
        Word("windows", "", "Open the launcher at the open windows"),
        Word("emoji", "", "Open or close the emoji picker"),
        Word("keys", "", "Open or close the cheat sheet"),
        Word("win", "", "Open or close the options of the focused window"),
        Word("titlebar", "", "The same, at the pointer, which is on the title bar's button"),
        Word("menu", "", "Open or close the Digitalis menu"),
        Word("power", "", "Open or close the power menu"),
        Word("clip", "", "Open or close the clipboard history"),
        Word("close", "", "Close whichever menu is open"),
    ),
    "overview.sock": (
        Word("toggle", "", "Open or close the overview"),
        Word("open", "", "Open it"),
        Word("close", "", "Close it"),
        PING,
    ),
    "quick.sock": (
        Word("toggle", "PANEL", "Open a panel until it's closed. Told again, close it"),
        Word("peek", "PANEL", "Open a panel as resting the pointer on the bar does"),
        Word("hush", "KEY", "Wait for the pointer to rest again before this module's panel opens"),
        Word("close", "", "Close the panel, and keep it closed until the pointer leaves its module"),
        PING,
    ),
    "snap.sock": (
        Word("toggle", "[shot|rec] [area|screen|window]", "Open or close the capture toolbar, or stop a recording"),
        Word("open", "[shot|rec] [area|screen|window]", "Open the toolbar and leave it open, or stop a recording"),
        Word("screen", "", "Capture the screen under the pointer"),
        Word("window", "", "Capture the focused window"),
        Word("stop", "", "Stop a recording"),
        Word("quit", "", "Finish a recording and exit"),
        PING,
    ),
    "zones.sock": (
        Word("snap", "l|r|u|d", "Put the focused window on that half. Told again, maximise it"),
        Word("equalize", "", "Even out the tiles"),
        Word("zones", "", "Read again whether drag zones are on"),
        PING,
    ),
    "hud.sock": (PING,),
    "osd.fifo": (
        Word("vol", "PCT MUTED|none", "Show the volume. MUTED is 0 or 1. `none`: there is no output"),
        Word("mic", "MUTED|none", "Show whether the microphone is muted. `none`: there is none"),
        Word("light", "PCT", "Show the level of the keyboard's light"),
        Word("brt", "up|down|show", "Step the brightness and show it, or only show it"),
        Word("caps", "", "Show Caps Lock, read from Hyprland a moment later"),
        Word("layout", "", "Go to the next keyboard layout and show its name"),
        Word("dnd", "0|1", "Show whether Do not disturb is on"),
        Word("disp", "[show]", "Show the screen arrangements, or step to the next one"),
        Word("scratch", "[away]", "Say that the scratchpad is empty, or stop saying it"),
        Word("quit", "", "Exit"),
    ),
}

# one JSON object on a line each way
REQUESTS = {
    "menu.sock": (
        Request('{"op": "show", "name": "demo", "tag": "PICK ONE", "rows": [{"label": "First"}, {"label": "Second"}]}',
                "Show these rows. The answer comes with the pick: `{\"pick\": 0}`, or `{\"pick\": null}` if the menu was closed"),
        Request('{"op": "open", "what": "launcher"}', "Take a word of `menu.fifo`"),
        Request('{"op": "close"}', "Close the menu"),
        Request('{"op": "state"}', "Tell what is open, searched for and selected"),
        Request('{"op": "ping"}', "Answer `{\"ok\": true}`"),
    ),
    "wall.sock": (
        Request('{"preview": {"kind": "scene", "scene": "lidar"}}', "Show a wallpaper without saving it"),
        Request('{"preview": null}', "End the preview"),
        Request('{"reel": "next"}', "Play the next item of the playlist"),
        Request('{"reel": "prev"}', "Play the previous one"),
        Request('{"status": true}', "Tell what is playing, and how fast it's drawn"),
        Request('{"bench": {"secs": 20, "offscreen": false}}', "Time each screen's frames, then answer"),
    ),
}

# "signal" of a module in templates/waybar-config.jsonc: run its command again
BAR_CLAUDE, BAR_OWN, BAR_KBD, BAR_PERF, BAR_MODE, BAR_REC, BAR_SCREENS = 1, 2, 7, 8, 9, 10, 11

SIGNALS = (
    Sig("USR2", ("hud", "quick", "zones", "auth", "overview", "menu", "keys", "snap", "osd"), "Read the colours again"),
    Sig("USR2", ("wall", "kbd"), "Read the colours and the settings again"),
    Sig("USR2", ("ghostty", "btop", "cava"), "Read the configuration again. btop does from 1.3 on"),
    Sig("USR1", ("kitty", "nvim"), "Read the configuration again"),
    Sig("USR1", ("hud",), "Open or close the system console"),
    Sig("USR1", ("quick",), "Have the pointer drawn in the new cursor theme"),
    Sig("USR1", ("wall",), "Hold the wallpaper still"),
    Sig("USR1", ("kbd", "idle"), "Read the settings again"),
    Sig("USR1", ("peek",), "Bring the bar over a fullscreen window, or put it back"),
    Sig("USR1", ("waybar",), "Change between the bar's two layers. Only `peek` sends it"),
    Sig(BAR_CLAUDE, ("waybar",), "Read **CLAUDE** again"),
    Sig(BAR_OWN, ("waybar",), "Run the user's own readings again"),
    Sig(BAR_KBD, ("waybar",), "Read **KBD** again"),
    Sig(BAR_SCREENS, ("waybar",), "Count the screens again"),
    Sig(BAR_PERF, ("waybar",), "Read **PERF** again"),
    Sig(BAR_MODE, ("waybar",), "Read the mode tab again"),
    Sig(BAR_REC, ("waybar",), "Read the recording's time again"),
)
