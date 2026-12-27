#!/usr/bin/env python3
"""quick.local.py: a panel and a MEDIA section of the user's own.

It runs with every name that the panels are built from. The user's file isn't in the repo, so a name
that goes missing here breaks it.
"""
import json
import os
import sys

from _rig import panels, run, spin, world

root = world(bus=True)
(root / "conf" / "digitalis").mkdir()
(root / "conf" / "digitalis" / "quick.local.py").write_text('''
HOLD = 3
class MediaLocal(Part):
    player, player_name = "sh -c true", "Mine"
    def build(self):
        self.row, _tag = item(G["music"], "A list", "open", False, lambda: None)
        self.box.append(section("LISTS"))
        self.box.append(self.row)
        self.heard = []
    def opened(self): self.heard.append("opened")
    def closed(self): self.heard.append("closed")
class Local(Panel):
    title, word, width, interval = "Mine", "MINE", 410, 3000
    def build(self):
        self.lv = meter()
        for w in (section("ONE", Toggle(lambda on: None)), self.lv, act(G["dev"], "GO", lambda: None)):
            self.body.append(w)
        self.reader = Reader(lambda: json.dumps([HOLD, shutil.which("sh")]), self.show)
    def refresh(self): self.reader()
    def show(self, d): self.sub(d + SEP + time.strftime("%Y"))
''')
app, registry = panels("app"), panels("registry")
BUILT: list = []                 # the one Quick that a process can have

# every name a panel could use when they were all in one file (quick.py up to 2026-12-21)
NAMES = """
_art_worker _builder _env _wall_lib act AGENT_PATH AGENT_XML AHEAD_MS AI AIM_DY AIM_MS AIM_REACH
AIM_SLOPE annotations ANSI Arm ART ART_ASKED ART_JOBS ART_THREAD ART_WAKE Audio AUDIO_FILES BAR_ORDER bg Bluetooth
box BROWSERS BUILTIN_MODES busy_pct button Cached cairo Calendar CLAUDE_CACHE clear CLOSES CONF COVERS ctypes CURRENT default_iface DG DGPU dgpu Display DRAG_MARK DROP_WAIT_MS DWELL_MS EXIT_MS
G Gdk gi Gio GLib GLibUnix GRACE_MS Gtk Held hex_rgb HOLD_S HOME Hover HOVER_WORDS human_rate hw hypr IGPU item json
KBD_ABOUT kbd_about KBD_ANIMATED KBD_BEDS KBD_ORDER KBD_TOPS keep Keyed kv labels last_line Latest launch LayerShell
lbl legacy_event Lighting load_art load_local_panel load_themes LOCAL_PANEL logical Media MEDIA_PARTS MediaCard MediaCards
mediawin meter modal mode_markup MPRIS Mpris MPRIS_PATH MUSIC_SITES name_it Network nm_split NMCLI no_tooltips note
ollama_get ollama_url opencode_path os out OVERVIEW_MARK PALETTE palette_builder palette_mode Panel PANEL_MS PANELS
Pango parse_vol Part Path pixels Player PLAYER_IF Power press re read Reader recursor REPO report RUN run section
Seg SEP set_item setting_word shown_window shutil signal Slider SOCK socket spacer Spark spoken STATE state
STATE_FILE stream_vol subprocess sys System THEMES threading time TITLE Toggle unix_signal_add until VENDORS
VIDEO_APPS vol_glyph WALL_EMPTY wall_library WALL_LOOKS WallChips WallPicker weakref WIDTH
""".split()


def test_every_name_is_there_and_means_one_thing() -> None:
    have = registry.names()
    assert not [n for n in NAMES if n not in have], [n for n in NAMES if n not in have]
    # a name bound to one thing in one module and to another elsewhere would reach the file at
    # random
    assert have["BAR_ORDER"] + ("mine",) and "mine" not in registry.BAR_ORDER
    del have["BAR_ORDER"]                             # a copy
    mods = [m for n, m in sys.modules.items() if n.startswith("panels.")]
    for n in (n for n in have if not n.startswith("__")):
        bound = {id(vars(m)[n]): m.__name__ for m in mods if n in vars(m)}
        assert len(bound) <= 1, (n, bound)


def test_own_panel_and_section() -> None:
    registry.load_local_panel()
    assert registry.BAR_ORDER[:3] == ["media", "local", "ai"] and registry.TITLE["local"] == "MINE"
    q = app.Quick(None)
    q.register(None)
    q.activate()
    q.command(["toggle", "local"])
    assert spin(lambda: q.shown and q.rev.get_reveal_child())
    p = q.panels["local"]
    assert q.width >= 410 and spin(lambda: p.last_sub.startswith("[3, ")), p.last_sub
    q.on_key(None, app.Gdk.KEY_Left, 0, app.Gdk.ModifierType(0))       # MEDIA is the one before it
    assert q.current == "media"
    media = q.panels["media"]
    (part,), card = media.parts, media.cards.cards[""]
    assert card.title.get_text() == "Nothing playing" and card.sub.get_text() == "Open Mine" and part.heard == ["opened"]
    q.close()
    assert part.heard == ["opened", "closed"]
    BUILT.append(q)


def test_a_mistake_in_it_costs_only_itself() -> None:
    """Whatever the file does, the panels start, and its own panel and the doctor's note say why."""
    file, real = registry.LOCAL_PANEL, registry.LOAD_S
    registry.LOAD_S = 1
    said, sys.stderr = sys.stderr, open(os.devnull, "w")
    try:
        for text, why, line in (("import sys\nsys.exit(1)\n", "SystemExit: 1", 2), ("\n\n1 / 0\n", "ZeroDivisionError", 3), ("while True: pass\n", "wasn't done", 1),
                                ("class Local(Panel:\n", "SyntaxError", 1), ("Local = 5\n", "isn't a Panel", 0), ("class Local(Panel):\n    width = 'wide'\n", "ValueError", 0)):
            file.write_text(text)
            registry.BAR_ORDER.remove("local")
            registry.load_local_panel()
            note = json.loads(registry.OWN_NOTE.read_text())
            assert why in note["why"] and note["line"] == line, (text, note)
            assert registry.PANELS["local"] is registry.Faulty and why in registry.Faulty.said, text
        file.write_text("import os\n# os._exit(0)\nclass Local(Panel): pass\n")
        for tries, there in ((1, False), (2, True), (2, True)):
            registry.own_note(tries=tries)                      # so many starts ended in it
            registry.BAR_ORDER.remove("local")
            registry.PANELS.pop("local")
            registry.load_local_panel()
            assert (registry.PANELS["local"] is registry.Faulty) == there and registry.OWN_NOTE.exists() == there, tries
        assert registry.tries_before() == 2                     # and the next start leaves it out too
        file.write_text("class Local(Panel):\n    def build(self): self.nothing()\n")
        registry.BAR_ORDER.remove("local")
        registry.load_local_panel()
        (q,) = BUILT
        q.stack.remove(q.panels.pop("local").box)
        q.build_panel("local")
        assert isinstance(q.panels["local"], registry.Faulty)
        assert "line 2" in registry.Faulty.said and json.loads(registry.OWN_NOTE.read_text())["line"] == 2
    finally:
        sys.stderr, registry.LOAD_S = said, real


def test_failed_command_in_a_line() -> None:
    from panels.core import last_line
    assert last_line("digitalis: Couldn't read it.\n  Check /a/file.\n") == "Couldn't read it"
    assert last_line("digitalis: Invalid size. Use 1920x1080.\n  Log · /a\n") == "Invalid size. Use 1920x1080."
    assert last_line("one\nError: two.\n") == "Two" and last_line("  only this\n") == "Only this" and last_line("") == ""


if __name__ == "__main__":
    run(globals())
