"""KEYBOARD LIGHTING: the layers on the keys, their brightness and speed."""
from __future__ import annotations

import json

from gi.repository import GLib, Pango

from common import labels
from common.labels import KBD_ABOUT, SEP

from .core import DG, HOME, REPO, last_line, Latest, out, Reader, run
from .ui import G, box, lbl, note, section, Seg, Slider, spoken
from .values import NONE, Choice, say
from .base import Panel

KBD_BEDS = (("flow", "FLOW"), ("solid", "SOLID"), ("breathe", "BREATHE"),
            ("rainbow", "RAINBOW"), ("heat", "CPU LOAD"), ("none", "NONE"))
KBD_TOPS = (("wave", "WAVE"), ("music", "MUSIC"), ("keys", "KEYS"))
KBD_ORDER = ("flow", "solid", "breathe", "rainbow", "heat", "wave", "music", "keys")
KBD_ANIMATED = ("flow", "breathe", "rainbow", "wave", "music", "keys")


def kbd_about(layers: list[str]) -> str:
    """Return the line that describes the lit layers, or "" if their names are enough."""
    beds = [n for n in layers if n in dict(KBD_BEDS)]
    tops = [n for n in layers if n in dict(KBD_TOPS)]
    if not layers:
        return "The keys are dark until you pick a layer."
    if tops == ["music"] and not beds:
        return KBD_ABOUT["music"] + " In silence the keys go dark."
    if len(layers) > 2:
        return "Click a lit layer to take it off."
    return " ".join(filter(None, (KBD_ABOUT[n] for n in beds + tops)))


class Lighting(Panel):
    name = "lighting"
    ahead = True

    def build(self) -> None:
        self.rows = []
        # What the last failed command said, under its control.
        self.errs = {k: note(bad=True) for k in ("beds", "tops", "brightness", "speed")}
        groups = []
        for key, title, opts in (("beds", "BACKGROUND", KBD_BEDS), ("tops", "ON TOP", KBD_TOPS)):
            g = box(True)                           # the strips' own margins separate them
            for i in range(0, len(opts), 3):
                s = Seg(list(opts[i:i + 3]), lambda k, w=key: self.toggle(k, w), name=spoken(title))
                self.rows.append(s)
                g.append(s)
            groups += [section(title), g, self.errs[key]]
        self.setup = note()                        # why nothing here works
        self.setup.add_css_class("lead")
        self.setup.set_wrap_mode(Pango.WrapMode.WORD_CHAR)       # for a long path
        self.about = lbl("", "quick-status", 0.0)
        self.about.set_wrap(True)
        self.about.set_max_width_chars(46)
        self.bright = Slider(G["bulb"], lambda v: self.setting("brightness", v), name="Keyboard brightness")
        self.speed = Slider(G["speed"], lambda v: self.setting("speed", v), name="Keyboard lighting speed")
        self.setv = {k: Latest(lambda v, k=k: self.kbd(k, str(v)), lambda e, k=k: self.slid(k, e)) for k in ("brightness", "speed")}
        # All rows set one value, the layers. So they share a Choice: one command at a time.
        self.pressed = "beds"
        self.layers_to = Choice(self.kbd, self.changed, *self.rows)
        # The embedded controller handles Fn+F8, and Linux can't see its level. This brightness is a
        # share of it. The hint is in words, because "×" looks like a close button.
        self.controls = box(True, 2)
        for w in (*groups, self.about, section("BRIGHTNESS", lbl("Fn+F8 sets the maximum", "quick-reel")),
                  self.bright, self.errs["brightness"], section("SPEED"), self.speed, self.errs["speed"]):
            self.controls.append(w)
        self.body.append(self.setup)
        self.body.append(self.controls)
        self.layers: list[str] = []
        self.running = False
        self.blank()
        self.reader = Reader(lambda: json.loads(out(DG, "kbd", "status", timeout=6) or "{}"),
                             self.reading("read", self.show))

    def blank(self) -> None:
        """Light nothing and turn the controls off, because the keyboard's state is unknown."""
        self.controls.set_sensitive(False)
        for s in self.rows:
            s.set_many(())
        for s in (self.bright, self.speed):
            s.touched = 0.0
            s.display(0, NONE)
        self.about.set_visible(False)
        self.layers, self.running = [], False

    def mark(self, layers: list[str], running: bool = True, live: bool = False) -> None:
        """Show these layers. Stopped, nothing is lit, and only an effect can be chosen.

        `live` is for a status reading. It leaves the rows alone while a command runs.
        """
        self.layers, self.running = list(layers), running
        beds = [n for n in layers if n in dict(KBD_BEDS)]
        for s in self.rows:
            (s.display_many if live else s.set_many)(set(layers) | ({"none"} if not beds else set()) if running else ())
        self.about.set_visible(True)
        self.about.set_text(kbd_about(layers) if running else "Not running. The keys are holding the last frame.")
        self.speed.set_sensitive(running and any(n in KBD_ANIMATED for n in layers))
        self.bright.set_sensitive(running and bool(layers))
        words = [w.lower() for n in layers for k, w in (*KBD_BEDS, *KBD_TOPS) if k == n]     # as the buttons have them
        self.sub("not running" if not running else "off" if not words else
                 SEP.join(words) if len(words) <= 3 else f"{len(words)} layers")

    def toggle(self, key: str, where: str) -> None:
        cur = self.layers if self.running else []
        if key == "none":                                  # no background: keep the layers on top
            new = [n for n in cur if n in dict(KBD_TOPS)]
        else:
            new = [n for n in cur if n != key] if key in cur else cur + [key]
        new = [n for n in KBD_ORDER if n in new]
        self.mark(new)
        self.pressed = where
        self.reader.stale()
        self.layers_to("+".join(new) or "off")

    def changed(self, res) -> None:
        for k in ("beds", "tops"):
            self.trouble(k, res if isinstance(res, Exception) and k == self.pressed else None)
        self.reader.stale()
        self.refresh()

    def slid(self, key: str, e: Exception | None) -> None:
        self.trouble(key, e)
        if e is not None:                          # show the real value once the slider takes a reading
            GLib.timeout_add(1300, lambda: (self.refresh(), False)[1])

    def setting(self, key: str, v: int) -> None:
        self.setv[key](v)

    @staticmethod
    def kbd(*args: str) -> None:
        """Run `digitalis kbd`. Raise its message if it fails. Blocks, so not for the UI thread."""
        ok, said = run(DG, "kbd", *args)
        if not ok:
            raise RuntimeError(last_line(said) or "No answer from the keyboard")

    def trouble(self, key: str, e: Exception | None) -> None:
        """Show why a command failed, under its control, or hide the note without an error."""
        say(self.errs[key], f"The lighting didn't change: {e}" if e is not None else "")

    def opened(self) -> None:
        for k in self.errs:                        # from the last time the panel was open
            self.trouble(k, None)
        self.expect("read")
        self.refresh()

    def refresh(self) -> None:
        self.reader()

    def show(self, d) -> None:
        if isinstance(d, Exception) or not isinstance(d, dict) or "device" not in d:
            if not self.layers_to.busy:
                self.setup.set_visible(False)
                self.controls.set_visible(True)
                self.blank()
            self.fail(d if isinstance(d, Exception) else ValueError("The keyboard's status couldn't be read"))
            return
        script = str(REPO / "install" / "keyboard.sh")
        if script.startswith(f"{HOME}/"):
            script = "~" + script[len(str(HOME)):]
        why = ("" if d.get("device") and d.get("writable") else
               f"The keyboard is there, but lighting it needs permission.\nRun `{script}` once." if d.get("device") else
               "No keyboard here that Digitalis can light.\nIt knows MSI's 26-zone boards.")
        say(self.setup, why)
        self.controls.set_sensitive(not why)
        # Without such a keyboard, show only the sentence.
        self.controls.set_visible(bool(d.get("device")))
        if why:                                    # the saved setting isn't what the keys show
            self.blank()
            self.sub("not set up" if d.get("device") else "no supported keyboard")
            return
        if not self.layers_to.busy:                # else this reading may be older than the command
            on = d.get("layers")
            on = [n for n in KBD_ORDER if n in on] if isinstance(on, list) else []
            self.mark(on, d.get("effect") != "stopped", live=True)
        for slider, key, usual in ((self.bright, "brightness", 100), (self.speed, "speed", 50)):
            v = labels.finite(d.get(key, usual))
            slider.display(v or 0, None if v is not None else NONE)
