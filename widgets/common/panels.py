"""The panels of the bar: their names, titles and widths, and which reading opens each one.

The panels themselves are in widgets/quick/panels. Keys load this: no import but namedtuple.
"""
from collections import namedtuple

# name: after `digitalis quick`. title: in its header. width: px.
# readouts: (word, name) of what opens it. The word is the first one in the text of the bar's
# module, which hover.py goes by, or "" for one that it knows by its form. The name is for people.
PanelInfo = namedtuple("PanelInfo", "name title width readouts about")

# A clock in the user's own format starts with this invisible character, by which hover.py knows it
# (bar_config in lib/digitalis/own_parts.py).
CLOCK_MARK = "\u2063"
# The same for a reading of the user's own (custom/local, and those of bar.local.json).
OWN_MARK = "\u2064"

# In their order on the bar, which the arrow keys follow. There are three widths (lists, standard,
# wide), so that sliding along the bar seldom resizes the card. The calendar is as wide as its grid,
# the two with a player have room for the title of a song, and DISPLAY for five scenes.
SCREENS_MARK = "\U000f0379"             # the bar's screen icon, which has no word
DND_MARK = "\U000f009b"                 # the crossed-out bell while Do not disturb is on

BAR_PANELS = (
    PanelInfo("media", "MEDIA", 476, (("PLAYING", "PLAYING"), ("PAUSED", "PAUSED"), ("NOT", "NOT PLAYING")),
              "Everything that plays or is paused, each with its buttons."),
    PanelInfo("ai", "AI", 400, (("CLAUDE", "CLAUDE"), ("LLM", "LLM")), "How much of your Claude plan is used, and the models in Ollama."),
    PanelInfo("system", "SYSTEM", 400, (("CPU", "CPU"), ("MEM", "MEM"), ("TEMP", "TEMP"), ("GPU", "GPU")),
              "Processor, memory, disk, GPUs and network, with the last minute drawn."),
    PanelInfo("bluetooth", "BLUETOOTH", 380, (("BT", "BT"),), "Your devices, and the ones nearby to pair."),
    PanelInfo("network", "NETWORK", 380, (("NET", "NET"),), "The connection, and the Wi-Fi networks in reach."),
    PanelInfo("audio", "SOUND", 476, (("VOL", "VOL"), ("MIC", "MIC")), "Volume, microphone, devices, and a slider for each app."),
    PanelInfo("display", "DISPLAY", 598, (("BRT", "BRT"), ("PERF", "PERF"), ("", "the mode")),
              "Brightness, mode, wallpaper, screen effect, window gaps and performance mode."),
    PanelInfo("screens", "SCREENS", 440, ((SCREENS_MARK, "the screen icon"),),
              "Every screen, how they are arranged, and what each one shows."),
    PanelInfo("lighting", "KEYBOARD LIGHTING", 440, (("KBD", "KBD"),), "The layers on the keys, their brightness and speed."),
    PanelInfo("power", "POWER", 440, (("BAT", "BAT"), ("⏻", "the power button")), "The battery, the power profile, lock and sleep times, and leaving the session."),
    PanelInfo("calendar", "TIME", 352, (("", "the clock"), (DND_MARK, "the crossed-out bell")), "A calendar, the time zone and Do not disturb."),
)
PANEL_NAMES = tuple(p.name for p in BAR_PANELS)
HOVER_WORDS = {word: p.name for p in BAR_PANELS for word, _name in p.readouts if word}
