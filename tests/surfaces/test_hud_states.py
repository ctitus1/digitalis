"""The console's cards keep their height, whatever they show (widgets/hud/hud.py).

Ollama is idle, loaded or silent, there is music or none, and the discrete GPU is asleep or awake.
The whole console runs off screen with made-up readings.
"""
from __future__ import annotations

import subprocess
import sys
import time

import _rig
from _rig import check

tmp = _rig.sandbox()
(tmp / "clock").write_text("300")
if not _rig.display():
    sys.exit(0)
subprocess.run([str(_rig.REPO / "bin/digitalis"), "render"], check=True, stdout=subprocess.DEVNULL)      # the sheets: sizes come from them
sys.path.insert(0, str(_rig.REPO / "widgets" / "hud"))
sys.argv.append("--window")
import hud  # noqa: E402
from gi.repository import Gdk, Gtk  # noqa: E402

G = 1 << 30
QWEN, GEMMA = {"name": "hf.co/unsloth/Qwen3.6-35B-GGUF:Q4_K_M", "size_vram": 21 * G}, {"name": "gemma4:31b", "size_vram": 2 * G}
SONG = "\x1f".join(("Playing", "spotify", "Song", "Band", "LP", "", "1000000", "2000000"))
asked = []
hud.DGPU_INFO, hud.NVIDIA, hud.HAS_OLLAMA, hud.IGPU_FREQ = {"vendor": "nvidia"}, True, True, tmp / "clock"
hud.hw.runtime_status = lambda _g: "suspended"
hud.hw.batteries = lambda: []                        # no battery's row, which would hold the others' height up
hud.terminal = lambda *a, **_k: asked.append(a) or True
hud.Spectrum.INSTALLED = False
hud.Poller._loop = lambda _s: None                   # nothing is read: the readings are these
h = hud.Hud()
h.register()
h.activate()
check("the console came up", _rig.spin(5, lambda: h.win.get_mapped() and h.frame.get_height() > 0))


def shown(w) -> list[str]:
    """Every label in it that can be seen."""
    if not w.get_child_visible() or not w.get_visible():
        return []
    if isinstance(w, Gtk.Label):
        return [w.get_text()]
    got, c = [], w.get_first_child()
    while c is not None:
        got += shown(c)
        c = c.get_next_sibling()
    return got


def look(models, media, gpu) -> tuple[list[int], list[str]]:
    """How tall the three cards want to be with these readings, and what they say."""
    h.poll.vals.update(models=models, installed=5, media=media, gpu=gpu)
    h.poll.at.update(dict.fromkeys(("models", "installed", "media", "gpu"), time.monotonic()))
    h.held.clear()
    h.tick_dgpu(gpu[0])
    h.tick_ollama()
    h.tick_media()
    return [c.measure(Gtk.Orientation.VERTICAL, -1)[1] for c in cards], [t for c in cards for t in shown(c)]


def card(w) -> Gtk.Widget:
    while not w.has_css_class("panel"):
        w = w.get_parent()
    return w


cards = [h.gpu_panel, card(h.llm_big), card(h.m_title)]
full, words = look([QWEN, GEMMA], SONG, ("active", ["Hyprland"], "52°C · 38 W · 17%"))
check(f"all of it has rows {words}", {"Used by", "Integrated GPU", "Loaded", "On disk", "Song"} <= {*words} and "Nothing playing" not in words)
for name, state in {"asleep, idle and silent": ([], "", ("suspended", [], "")), "one model": ([QWEN], SONG, ("active", [], "")),
                    "no answer": (None, "", ("unknown", [], ""))}.items():
    now, words = look(*state)
    check(f"{name}: the same height {now} {full}", now == full)
    check(f"{name}: no dash for what isn't there {words}", not {"—", "none"} & {*words})

WIDE, HIGH = Gtk.Orientation.HORIZONTAL, Gtk.Orientation.VERTICAL
for w, height, columns, whole in ((2048, 1280, 3, True), (1366, 768, 4, True), (1280, 720, 4, True), (683, 384, 2, False)):
    h.fit(w, height)
    need = h.rev.measure(WIDE, -1)[0], h.rev.measure(HIGH, -1)[1]
    check(f"{w}x{height}: {h.columns} columns, inside the screen {need}", h.columns == columns and need[0] <= w and need[1] <= height)
    inside = h.grid.measure(HIGH, need[0])[1] <= h.scroll.get_max_content_height()
    check(f"{w}x{height}: {'nothing' if whole else 'the rest'} to scroll", inside == whole)
h.fit(2048, 1280)

h.on_gpu()
check("a sleeping card isn't woken by a click, and says why", not asked and "nvidia-smi would wake it." in shown(h.gpu_panel))
look([], "", ("suspended", [], ""))
check("then its rows are back", "Integrated GPU" in shown(h.gpu_panel))
h.win.set_focus(None)
stops = set()
for _ in range(60):
    _rig.keys((Gdk.KEY_Tab, 0))
    _rig.spin(0.02)
    stops.add(h.win.get_focus())
check("Tab finds no button of a player that isn't there", len(stops) > 10 and not stops & {*h.m_btns})
h.quit()
sys.exit(_rig.done())
