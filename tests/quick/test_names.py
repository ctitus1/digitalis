#!/usr/bin/env python3
"""AUDIO's devices and streams by name, whatever the name contains.

Also what a screen reader says for a button that shows only a glyph.
"""
import json
import os

from _rig import App, panels, run, spin, world

world()
os.environ["GTK_A11Y"] = "test"                        # kept in the process, where Gtk.test_accessible_* looks
audio, ui = panels("audio"), panels("ui")
from gi.repository import Gtk  # noqa: E402


def node(i: int, cls: str, **props) -> dict:
    names = {k.replace("_", "."): v for k, v in props.items()}
    return {"id": i, "type": "PipeWire:Interface:Node", "info": {"props": {"media.class": cls, **names}}}


def read(*nodes: dict, sink=None, source=None) -> dict:
    """What AUDIO reads from a pw-dump with these in it."""
    dump = [{"id": 90, "type": "PipeWire:Interface:Device", "info": {"props": {"device.description": 808}}},
            {"id": 91, "type": "PipeWire:Interface:Metadata", "props": {"metadata.name": "default"}, "metadata": [
                {"key": "default.audio.sink", "value": {"name": sink}}, {"key": "default.audio.source", "value": {"name": source}}]}, *nodes]
    real, audio.out = audio.out, lambda *cmd, **_k: json.dumps(dump) if cmd == ("pw-dump",) else "Volume: 0.50"
    try:
        return audio.Audio.read()
    finally:
        audio.out = real


def test_names_that_read_as_numbers() -> None:
    """pw-dump writes the names 1979 and true as a number and a truth value.

    One such track must not break the panel.
    """
    d = read(node(1, "Audio/Sink", node_name=1979, node_description=1979), node(2, "Audio/Sink", node_name="b", node_description=True, node_nick=None),
             node(3, "Audio/Sink", node_name="c", node_description="808 Analog Stereo", device_id=90),
             node(4, "Stream/Output/Audio", application_name="Firefox", media_name="A song"),
             node(5, "Stream/Output/Audio", application_name="Firefox", media_name=1979),
             node(6, "Stream/Output/Audio", application_name=2048, media_name=1.5), sink=1979)
    assert [(s[1], s[3]) for s in d["sinks"]] == [("1979", True), ("808", False), ("true", False)], d["sinks"]
    assert [a[1] for a in d["apps"]] == [f"Firefox{audio.SEP}A song", f"Firefox{audio.SEP}1979", "2048"], d["apps"]
    p = audio.Audio(App())
    p.show(d)
    assert not p.sub_bad and p.last_sub == "1979"


def test_a_programs_own_microphone() -> None:
    """Listed and chosen like any other, though wpctl takes only a device."""
    d = read(node(1, "Audio/Source", node_name="mic", node_description="Microphone"),
             node(2, "Audio/Source/Virtual", node_name="clean", node_description="Noise removed"), source="mic")
    p, ran = audio.Audio(App()), []
    p.act = lambda *cmd: ran.append(cmd)
    p.show(d)
    assert [s[1] for s in d["sources"]] == ["Microphone", "Noise removed"] and p.mic.get_visible()
    for n in (1, 2):
        p.set_default(n)
    assert ran == [("pw-metadata", "0", "default.configured.audio.source", '{"name": "clean"}', "Spa:String:JSON")], ran
    p.show(read(node(1, "Audio/Source", node_name="mic"), node(2, "Audio/Source/Virtual", node_name="clean"), source="clean"))
    p.set_default(1)
    assert ran[1:] == [("wpctl", "set-default", "1")]
    p.show(read(node(2, "Audio/Source/Virtual", node_name="clean"), source="clean"))
    assert p.mic.get_visible()


def test_a_moved_slider_ends_the_mute() -> None:
    p, ran, real = audio.Audio(App()), [], audio.out
    audio.out = lambda *cmd, **_k: (ran.append(cmd), "")[1]
    sent = lambda: [c[1:] for c in ran if c[0] == "wpctl" and c[1].startswith("set")]  # noqa: E731
    mic = "@DEFAULT_AUDIO_SOURCE@"
    try:
        p.show({"out": (40.0, False), "in": (40.0, True), "sinks": [(1, "A", "", True)], "sources": [(2, "B", "", True)], "apps": []})
        p.mic.scale.set_value(0)
        assert spin(lambda: len(sent()) == 1) and sent()[0][-1] == "0.00"
        p.mic.scale.set_value(30)                          # the volume first, or the old one sounds for a moment
        assert spin(lambda: len(sent()) == 3) and sent()[1:] == [("set-volume", "-l", "1.0", mic, "0.30"), ("set-mute", mic, "0")], sent()
    finally:
        audio.out = real


def test_a_glyph_is_not_a_name() -> None:
    """A button made with a label is called by it, which a name of its own didn't change."""
    s = ui.Slider(ui.G["vol"], lambda _v: None, lambda: None, name="Output volume")
    tie = Gtk.AccessibleRelation.LABELLED_BY
    assert Gtk.test_accessible_has_relation(Gtk.Button(label="x"), tie)      # GTK still does that
    for glyph in ("vol", "vol_off"):
        s.icon.set_label(ui.G[glyph])
        assert Gtk.test_accessible_has_property(s.icon, Gtk.AccessibleProperty.LABEL) and not Gtk.test_accessible_has_relation(s.icon, tie)


if __name__ == "__main__":
    run(globals())
