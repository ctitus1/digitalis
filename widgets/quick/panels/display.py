"""DISPLAY: brightness, the mode and the custom colour, the wallpaper, screen effects and gaps."""
from __future__ import annotations

import re
import subprocess
import sys
import threading
import time

from gi.repository import Gdk, Gio, GLib, Gtk

from common import env as _env, hw, labels
from common.hw import read
from common.labels import BUILTIN_MODES, PANEL_MS, SEP
from common.settings import NIGHT_WARMTH, json_object, own_colour, saved_modes

from .core import DG, REPO, THEMES, bg, last_line, Latest, run, state
from .ui import (G, Arm, box, button, choice_row, Held, lbl, legacy_event, mode_markup, name_it, note, press, rule, section, Seg,
                 Slider, switch_row, Toggle)
from .base import Panel
from .wallpaper import WallPicker



_builder = None


def setting_word(cmd: str) -> str:
    """Return what a DISPLAY command sets, as the start of a sentence."""
    return {"theme": "The mode", "wall": "The wallpaper", "fx": "The screen effect", "gaps": "The window gaps",
            "perf": "Performance mode", "night": "Night light"}.get(cmd, cmd)


def warmth_kelvin(pct: int) -> int:
    """Return the colour temperature for a place on the slider: at 100 the warmest."""
    low, high = NIGHT_WARMTH
    return round(high - (high - low) * pct / 100)


def warmth_share(kelvin: int) -> int:
    low, high = NIGHT_WARMTH
    return round(100 * (high - kelvin) / (high - low))


def palette_builder():
    """Return palette/build.py, imported once. It makes a mode from one hue, as the CLI does."""
    global _builder
    if _builder is None:
        import importlib.util
        spec = importlib.util.spec_from_file_location("digitalis_palette", REPO / "palette" / "build.py")
        _builder = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(_builder)
    return _builder


def load_themes() -> dict:
    """Return the custom colour, and the saved modes that have a usable one: the user can edit the file."""
    th = json_object(THEMES)
    return {**(own_colour(th) or {"hue": 200}), "saved": saved_modes(THEMES)}


class Display(Panel):
    name = "display"
    interval = 1500

    def build(self) -> None:
        self.dev = hw.backlight()                 # by the kernel's type, not the first by name
        self.bus = None
        self.bright = Slider(G["sun"], self.set_brightness, lo=1, name="Brightness")
        self.bright_err = note(bad=True)           # logind refused
        self.mode = Seg([(m, mode_markup(m)) for m in (*BUILTIN_MODES, "custom")],
                        lambda m: self.pick_mode(m, held=True), markup=True, name="Mode")
        self.picked: str | None = None             # the mode chosen last, while its command runs
        self.saved = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, max_children_per_line=3, min_children_per_line=3,
                                 column_spacing=6, row_spacing=6, homogeneous=True)
        self.saved.add_css_class("quick-saved")
        self.saved_sig = None
        self.custom = Gtk.Revealer(transition_type=Gtk.RevealerTransitionType.SLIDE_DOWN,
                                   transition_duration=PANEL_MS)
        self.custom.set_child(self.build_custom())
        self.wall = WallPicker(self)
        self.fx = Seg([(k, n.upper()) for k, n in labels.FX], lambda f: self.dg("fx", f, held=self.fx),
                      name="Screen effect")
        self.fx_note = note()                      # why the chosen effect isn't on the screen
        self.gaps = Toggle(lambda on: self.dg("gaps", "on" if on else "off", held=self.gaps))
        self.perf = Toggle(lambda on: self.dg("perf", "on" if on else "off", held=self.perf))
        self.perf.add_css_class("warn")            # the colour of PERF on the bar
        self.night = Seg([("off", "OFF"), ("on", "ON"), ("auto", "AT NIGHT")], lambda w: self.dg("night", w, held=self.night), name="Night light")
        self.warmth = Slider(G["moon"], lambda pct: self.dg("night", "warmth", str(warmth_kelvin(pct))), name="Warmth of the night light")
        self.night_note = note()                   # between which hours
        # What the last failed command said, under its control, until one works.
        self.errs = {k: note(bad=True) for k in ("theme", "wall", "fx", "night", "gaps", "perf")}
        self.bright.add_css_class("lead")
        rows = [self.bright, self.bright_err, section("MODE"), self.mode, self.saved,
                self.errs["theme"], self.custom, *self.wall.parts, self.errs["wall"],
                section("SCREEN EFFECT"), self.fx, self.fx_note, self.errs["fx"], rule(),
                choice_row("Night light", self.night, Gtk.SizeGroup()), self.night_note, self.warmth, self.errs["night"],
                switch_row("Window gaps", self.gaps), self.errs["gaps"],
                switch_row("Performance mode", self.perf, "No blur, shadows or motion"), self.errs["perf"]]
        if not self.dev:
            rows = rows[2:]
        for w in rows:
            self.body.append(w)
        self.set_b = Latest(self._apply_brightness, self._brightness_said)
        self.lines: dict[str, list[tuple]] = {}        # command -> its calls that run or wait. See dg
        self.live: subprocess.Popen | None = None      # `digitalis theme live`. See tell_live

    # custom hue ------------------------------------------------------------------
    def build_custom(self) -> Gtk.Box:
        pb = palette_builder()
        # The trough is the hue wheel, with the accent's lightness and chroma.
        stops = ", ".join(pb.oklch_to_hex(pb.CUSTOM_L, pb.CUSTOM_C, h) for h in range(0, 361, 20))
        css = Gtk.CssProvider()
        css.load_from_string(f"scale.hue trough {{ background-image: linear-gradient(to right, {stops}); }}")
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), css,
                                                  Gtk.STYLE_PROVIDER_PRIORITY_USER + 1)
        b = box(True, 4, "quick-custom")
        row = box(spacing=8, cls="quick-slider")
        self.hue_dot = lbl("", "quick-hue-dot", 0.5)
        self.hue = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 359, 1)
        self.hue.add_css_class("hue")
        name_it(self.hue, "Custom colour hue")
        self.hue.set_draw_value(False)
        self.hue.set_hexpand(True)
        self.hue.set_cursor_from_name("pointer")
        self.hue_val = lbl("", "quick-val", 1.0)
        self.hue_val.set_width_chars(5)
        self.hue_sync, self.hue_touched, self.hue_scale, self.hue_settle = False, 0.0, [], 0
        self.hue_down = False                      # a button is held on the slider
        self.hue_sent: int | None = None           # the last hue sent to `theme live`
        self.hue.connect("value-changed", self.hue_changed)
        # The slider's own gestures claim the button events, so read them in the capture phase.
        buttons = Gtk.EventControllerLegacy()
        buttons.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        buttons.connect("event", self.hue_button)
        self.hue.add_controller(buttons)
        # Start `digitalis theme live` once the pointer reaches the slider, not at each open. With
        # the keyboard, tell_live() starts it at the first step.
        near = Gtk.EventControllerMotion()
        near.connect("enter", lambda *_: self.tell_live(""))
        self.hue.add_controller(near)
        for w in (self.hue_dot, self.hue, self.hue_val):
            row.append(w)
        # All steps of the accent for this hue, as slanted segments.
        self.strip = Gtk.DrawingArea(content_height=12, hexpand=True)
        self.strip.add_css_class("quick-strip")
        self.strip.set_draw_func(self.draw_strip)
        srow = box(spacing=8, cls="quick-name")
        self.name_entry = Gtk.Entry(hexpand=True, placeholder_text="Name this colour", max_length=14)       # as theme.short_name
        self.name_entry.connect("activate", lambda *_: self.save())
        self.name_entry.connect("changed", self.named)
        srow.append(self.name_entry)
        self.save_button = button("SAVE", "quick-btn", self.save)
        srow.append(self.save_button)
        self.save_msg = note(bad=True)
        # Only for a colour with a background of its own, which `digitalis theme` gives it.
        self.ground: dict = {}                     # its ground and strength
        self.ground_row = box(spacing=8, cls="quick-ground")
        self.ground_said = lbl("", "quick-note under-row", 0.0)
        self.ground_said.set_hexpand(True)
        self.ground_row.append(self.ground_said)
        x = Gtk.Button(label="×")
        x.add_css_class("quick-chip-x")
        x.set_cursor_from_name("pointer")
        name_it(x, "Let the background follow the accent")
        x.connect("clicked", lambda _b: self.dg("theme", "hue", str(round(self.hue.get_value())), css=True))
        self.ground_row.append(x)
        for w in (row, self.strip, self.ground_row, srow, self.save_msg):
            b.append(w)
        return b

    def show_hue(self, h: int) -> None:
        """Show a hue on the dot, the value and the strip. The desktop follows later."""
        pb = palette_builder()
        tok = pb.custom_mode("custom", h)
        self.hue_scale = [tok[f"a{i}"] for i in range(1, 13)]
        # The accent as the bar's mode tab has it (primary_text), on the dot and on CUSTOM.
        self.hue_dot.set_markup(f'<span foreground="{tok["primary_text"]}">{tok.get("glyph") or "◢"}</span>')
        self.mode.relabel({"custom": labels.mode_markup(tok, "custom")})
        self.hue_val.set_text(f"{h}°")
        self.strip.queue_draw()

    def show_ground(self, ground: dict) -> None:
        self.ground = ground
        self.ground_row.set_visible(bool(ground))
        if ground:
            self.ground_said.set_text(f"Background {ground['ground']}°{SEP}{ground['strength']}%")

    def draw_strip(self, _area, cr, w: int, h: int) -> None:
        if not self.hue_scale:
            return
        n, gap, cut = len(self.hue_scale), 3.0, h * 0.36        # a slant of 20°
        seg = (w - cut - gap * (n - 1)) / n
        for i, hexv in enumerate(self.hue_scale):
            r, g, b = (int(hexv[k:k + 2], 16) / 255 for k in (1, 3, 5))
            x = i * (seg + gap)
            cr.set_source_rgb(r, g, b)
            cr.move_to(x + cut, 0)
            cr.line_to(x + cut + seg, 0)
            cr.line_to(x + seg, h)
            cr.line_to(x, h)
            cr.close_path()
            cr.fill()

    def hue_changed(self, s: Gtk.Scale) -> None:
        h = round(s.get_value())
        self.show_hue(h)
        if self.hue_sync:
            return
        self.hue_touched = time.monotonic()
        self.mode.set("custom")
        self.mark_saved(None)
        if h != self.hue_sent:
            self.app.steady(True)
            self.tell_live(str(h))             # the desktop follows the drag
            self.hue_sent = h
        # Everything else (GTK and icon themes, the cursor theme, Hyprland's reload) is set once, at
        # the end. The release of a drag settles it: see hue_button. Keys and the wheel have no
        # release, so wait 450 ms. During a drag, 10 s is only for a release that never comes. A
        # shorter wait would run out while the user holds still, and hold up the rest of the drag.
        self.settle_in(10000 if self.hue_down else 450)

    def hue_button(self, c, event) -> bool:
        event = legacy_event(c, event)
        if event is None:
            return False
        kind = event.get_event_type()
        if kind == Gdk.EventType.BUTTON_PRESS:
            self.hue_down = True
        elif kind in (Gdk.EventType.BUTTON_RELEASE, Gdk.EventType.TOUCH_END, Gdk.EventType.TOUCH_CANCEL):
            self.hue_down = False
            if self.hue_settle:                # it moved during this press
                self.settle_in(60)
        return False

    def settle_in(self, ms: int) -> None:
        if self.hue_settle:
            GLib.source_remove(self.hue_settle)
        self.hue_settle = GLib.timeout_add(ms, self._settle_hue)

    def tell_live(self, line: str) -> None:
        """Send a line to `digitalis theme live`: a hue, or "settle HUE". "" only starts it.

        One process serves the whole drag. It takes the newest hue, drops older ones, and settles
        after the last. So nothing queues up, and no preview comes after the final colours.
        """
        for _try in (0, 1):
            if self.live is None or self.live.poll() is not None:
                try:
                    # child_env: it restarts the bar and other widgets, which would inherit this
                    # widget's graphics variables.
                    self.live = subprocess.Popen([DG, "theme", "live"], stdin=subprocess.PIPE,
                                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                                 start_new_session=True, env=_env.child_env())
                except OSError:
                    self.live = None
                    return
            if not line:
                return
            try:
                self.live.stdin.write(line.encode() + b"\n")
                self.live.stdin.flush()
                return
            except (OSError, ValueError):
                self.live = None                # the process has ended: try once more with a new one

    def _settle_hue(self) -> bool:
        self.hue_settle = 0
        h = round(self.hue.get_value())
        self.hue_sent = None
        self.tell_live(f"settle {h}")
        self.app.steady(False)
        return False

    def opened(self) -> None:
        self.say("")                            # from the last time the panel was open
        for n in self.errs.values():
            n.set_visible(False)
        self.refresh()

    def closed(self) -> None:
        self.wall.closed()
        if self.hue_settle:                     # closed before the wait was over
            GLib.source_remove(self.hue_settle)
            self._settle_hue()
        self.hue_down = False
        if self.live is not None:               # at the end of stdin, it finishes and exits
            try:
                self.live.stdin.close()
            except OSError:
                pass
            live, self.live = self.live, None
            threading.Thread(target=live.wait, daemon=True).start()

    def save(self) -> None:
        name = self.name_entry.get_text().strip()
        if not name:                           # the field's hint says what is missing
            self.say("")
            self.name_entry.add_css_class("bad")
            self.name_entry.grab_focus()
            return
        h = round(self.hue.get_value())

        def done(res) -> None:
            ok, out = res if isinstance(res, tuple) else (False, str(res))
            if ok:
                self.name_entry.set_text("")
                self.say("")
                self.app.load_css()
            else:
                # With the lines below the message: they say which names there can be.
                self.say(" ".join(out.removeprefix("digitalis: ").split()) or "The mode wasn't saved.")
            self.refresh()
        ground = [word for k, v in self.ground.items() for word in (f"--{k}", str(v))]
        bg(lambda: run(DG, "theme", "save", name, str(h), *ground), done)

    def named(self, *_a) -> None:
        """Typing removes the message. The button says if it would replace a saved mode."""
        self.say("")
        self.show_save()

    def show_save(self) -> None:
        name = re.sub(r"[^a-z0-9-]+", "-", self.name_entry.get_text().strip().lower()).strip("-")      # as theme.short_name
        self.save_button.set_label("REPLACE" if name in load_themes()["saved"] else "SAVE")

    def say(self, text: str) -> None:
        self.save_msg.set_text(text)
        self.save_msg.set_visible(bool(text))
        self.name_entry.remove_css_class("bad")

    # saved custom modes ------------------------------------------------------------
    def chips(self, saved: dict, current: str) -> None:
        sig = (tuple((k, tuple(v.items())) for k, v in saved.items()), current)
        if sig == self.saved_sig:
            return
        self.saved_sig = sig
        self.saved.remove_all()
        self.chip_rows = {}
        pb = palette_builder()
        for name, v in saved.items():
            chip = box(cls="quick-chip")
            # A saved colour is a mode: its glyph and name in its accent, as on the bar.
            tok = pb.custom_mode(name, **v)
            accent = f'<span foreground="{tok["primary_text"]}">%s</span>'
            dot = lbl("", "dot", 0.5)
            dot.set_markup(accent % (tok.get("glyph") or "◢"))
            pick = box(spacing=6)
            pick.append(dot)
            tag = lbl("", "name", 0.0, ellipsize=True)
            tag.set_markup(accent % GLib.markup_escape_text(str(tok.get("label") or name).upper()))
            pick.append(tag)
            use = press(pick, lambda n=name: self.pick_mode(n), "quick-chip-pick")
            use.set_hexpand(True)
            chip.append(use)
            x = Gtk.Button(label="×")
            x.add_css_class("quick-chip-x")
            x.set_cursor_from_name("pointer")
            name_it(x, f"Delete {name}")
            chip.append(x)

            def armed(on: bool, chip=chip, x=x) -> None:      # Arm: a second press deletes it
                (chip.add_css_class if on else chip.remove_css_class)("armed")
                x.set_label("DELETE" if on else "×")
            arm = Arm(x, armed, lambda n=name: self.remove(n))
            x.connect("clicked", lambda _b, a=arm: a.press())
            self.chip_rows[name] = (chip, x)
            self.saved.append(chip)
            chip.get_parent().set_focusable(False)       # Tab goes to the chip's buttons, not to its cell
        self.mark_saved(current)
        self.saved.set_visible(bool(saved))

    def mark_saved(self, current: str | None) -> None:
        for name, (chip, _x) in getattr(self, "chip_rows", {}).items():
            (chip.add_css_class if name == current else chip.remove_css_class)("on")

    def remove(self, name: str) -> None:
        def done(res) -> None:
            self.said("theme", res, f"Couldn't delete {name}. It's still in your modes.")
            self.app.load_css()
            self.refresh()
        bg(lambda: run(DG, "theme", "remove", name), done)

    def pick_mode(self, m: str, held: bool = False) -> None:
        # Drop a settle that waits. It would come after this and bring CUSTOM back.
        if self.hue_settle:
            GLib.source_remove(self.hue_settle)
            self.hue_settle, self.hue_sent = 0, None
            self.app.steady(False)
        self.mode.set(m)                       # a saved one isn't among these: its chip is lit
        self.mark_saved(m)
        self.custom.set_reveal_child(m not in BUILTIN_MODES)
        self.picked = m
        if not held:                           # from a chip, which doesn't hold the segments
            self.mode.hold()
        self.dg("theme", m, css=True, held=self.mode)

    # -------------------------------------------------------------------------------
    def said(self, key: str, res, fallback: str) -> None:
        """Show under its control why a command failed, or clear the note after a success.

        The control goes back to the real value. Without a reason, the click would seem ignored.
        """
        ok, out = res if isinstance(res, tuple) else (False, str(res))
        text = "" if ok else (last_line(out) or fallback)
        self.errs[key].set_text(text)
        self.errs[key].set_visible(bool(text))

    def dg(self, *args: str, css: bool = False, held: Held | None = None) -> None:
        """Run a digitalis command on a thread. `held` keeps its choice until it has finished.

        The commands of one kind run in the order of the clicks. On a thread each, two quick ones
        could finish in the wrong order. A choice that still waits gives way to a newer one of the
        same control, and a step in a playlist doesn't. `theme` has a queue of its own.
        """
        line = self.lines.setdefault(args[0], [])
        alone = args[0] == "theme"
        if len(line) > 1 and not alone and args[-1] not in ("next", "prev") and line[-1][0][:-1] == args[:-1]:
            if (gone := line.pop()[2]) is not None:
                gone.settle()
        line.append((args, css, held))
        if len(line) == 1 or alone:
            self.start(*line[-1])

    def start(self, args: tuple, css: bool, held: Held | None) -> None:
        line = self.lines[args[0]]

        def done(res) -> None:
            line.remove((args, css, held))
            if line and args[0] != "theme":
                self.start(*line[0])
            self.said(args[0], res, f"{setting_word(args[0])} didn't change.")
            if held is not None:
                held.settle()
                if held is self.mode and not self.mode.held():
                    self.picked = None
            if css:
                self.app.load_css()
            self.refresh()
        bg(lambda: run(DG, *args), done)

    def _apply_brightness(self, pct: int) -> None:
        mx = int(read(self.dev / "max_brightness", "1"))
        if self.bus is None:
            self.bus = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
        # Never level 0. A backlight with only 7 to 15 steps (acpi_video) rounds 1 to 7 % down to
        # it, and on some panels 0 is off.
        level = max(1, round(mx * pct / 100))
        self.bus.call_sync("org.freedesktop.login1", "/org/freedesktop/login1/session/auto",
                           "org.freedesktop.login1.Session", "SetBrightness",
                           GLib.Variant("(ssu)", ("backlight", self.dev.name, level)),
                           None, Gio.DBusCallFlags.NONE, 2000, None)

    def _brightness_said(self, err: Exception | None) -> None:
        """Show under the slider that logind refused a brightness, until one is accepted."""
        text = ""
        if err is not None:
            text = "The brightness didn't change." + (" The system refused it." if isinstance(err, GLib.Error) and Gio.DBusError.is_remote_error(err) else "")
            if not self.bright_err.get_visible():          # once, not for each step of a drag
                print(f"quick: brightness: {err}", file=sys.stderr, flush=True)
        self.bright_err.set_text(text)
        self.bright_err.set_visible(bool(text))

    def set_brightness(self, pct: int) -> None:
        if self.dev:
            self.set_b(max(1, pct))

    def refresh(self) -> None:
        st = state()
        th = load_themes()
        mode = st["mode"]
        dragging = time.monotonic() - self.hue_touched < 1.5
        # A mode was just chosen, and state.json may not have it yet.
        if self.mode.held():
            mode = self.picked or mode
        self.mode.relabel({m: mode_markup(m, mode) for m in BUILTIN_MODES})     # its name and colour are from the palette
        if not dragging:
            self.mode.set(mode)
            self.custom.set_reveal_child(mode not in BUILTIN_MODES)
            self.hue_sync = True
            colour = th["saved"].get(mode, th)
            hue = colour["hue"]
            self.show_ground({k: colour[k] for k in ("ground", "strength") if k in colour})
            if round(self.hue.get_value()) != hue or not self.hue_scale:
                self.hue.set_value(hue)
                self.show_hue(hue)
            self.hue_sync = False
        self.chips(th["saved"], "custom" if dragging else mode)
        self.show_save()
        self.wall.show(st)
        self.fx.display(st["fx"])
        fx = labels.FX_NAMES[st["fx"]]
        self.fx_note.set_text(f"{fx} is waiting for performance mode to end.")
        self.fx_note.set_visible(st["perf"] and fx != "Off")
        self.night.display(st["night"])
        self.night_note.set_text("From " + st["night_hours"].replace("-", " to "))
        self.night_note.set_visible(st["night"] == "auto")
        self.warmth.set_visible(st["night"] != "off")
        self.warmth.display(warmth_share(st["night_warmth"]))
        self.gaps.display(st["gaps"])
        self.perf.display(st["perf"])
        name = mode_markup(mode, mode)                  # as on the bar: ◢ SODIUM
        if self.dev:
            try:
                b = int(read(self.dev / "brightness", "0")) * 100 / max(1, int(read(self.dev / "max_brightness", "1")))
            except ValueError:
                b = 0.0
            self.bright.display(b)
        self.sub(name, markup=True)
