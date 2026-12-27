#!/usr/bin/python3
"""The Screens window: where each screen lies, and what it shows, at which size and turn.

`digitalis display open` starts it, and so does a click on the bar's screen icon. Nothing changes
until APPLY. Then the new setup has KEEP_S seconds to be kept, or `digitalis display apply` takes it
back by itself, also if this window is closed or killed.

It looks like the wallpaper manager and has its stylesheet (templates/wall-manager.css). The map and
the segments are the bar panels' (widgets/quick/panels).

Design: docs/decisions/0035-each-screen.md
"""
from __future__ import annotations

import faulthandler
import json
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parents[1] / "quick"), str(Path(__file__).resolve().parents[1])]
import panels  # noqa: E402, F401 (GTK's version and the paths)
from panels.core import CURRENT, DG, last_line, out, Reader  # noqa: E402
from panels.screenmap import ScreenMap, shows  # noqa: E402
from panels.ui import box, clear, lbl, Seg  # noqa: E402

from gi.repository import Gdk, Gio, GLib, Gtk  # noqa: E402

from common import arrange, env, hypr, resident, sheets  # noqa: E402

APP_ID = "digitalis.screens"
CSS = CURRENT / "wall-manager.css"
WIN_W, WIN_H = 880, 654                 # config/hypr/rules.conf floats the window at this size
MAP_H = 270
SHORT = 560                             # px: in a window less high, the settings are beside the map
KEEP_S = 15                             # to say that the new setup shows a picture
LABEL_W = 116                           # the settings' names
TURNS = (("0", "0°"), ("1", "90°"), ("2", "180°"), ("3", "270°"))
NEW = {"as": "extend", "res": "", "scale": "1", "at": "", "turn": 0}


def percent(scale: str) -> str:
    return f"{float(scale) * 100:.0f}%"


def rates(modes: list[str], res: str) -> list[str]:
    """Return the refresh rates that a screen has at a resolution such as 1920x1080, the fastest first."""
    return sorted({m.partition("@")[2] for m in modes if m.partition("@")[0] == res and "@" in m}, key=float, reverse=True)


def sizes(modes: list[str]) -> list[str]:
    """Return a screen's resolutions, the largest first."""
    return sorted({m.partition("@")[0] for m in modes}, key=lambda m: (-arrange.mode(m)[0] * arrange.mode(m)[1], m))


class Choice(Gtk.MenuButton):
    """A button that opens a list to pick one from, for more than fit in a row of segments."""

    def __init__(self, on_pick, name: str):
        super().__init__(halign=Gtk.Align.START)
        self.on_pick, self.sig = on_pick, None
        self.add_css_class("screens-choice")
        self.rows = box(True)
        scroll = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, propagate_natural_height=True, max_content_height=300)
        scroll.set_child(self.rows)
        self.pop = Gtk.Popover(has_arrow=False, position=Gtk.PositionType.BOTTOM, halign=Gtk.Align.START)
        self.pop.add_css_class("wm-pop")
        self.pop.set_child(scroll)
        self.set_popover(self.pop)
        self.set_cursor_from_name("pointer")
        self.called, self.text = name, lbl()
        self.set_child(self.text)                        # with a label, GTK adds an arrow of its own

    def show(self, options: list[tuple[str, str]], on: str) -> None:
        if (options, on) == self.sig:
            return
        self.sig = (options, on)
        clear(self.rows)
        for key, text in options:
            b = Gtk.Button()
            b.set_child(lbl(text))
            b.add_css_class("wm-pop-row")
            if key == on:
                b.add_css_class("on")
            b.connect("clicked", lambda _b, k=key: (self.pop.popdown(), self.on_pick(k)))
            self.rows.append(b)
        text = dict(options).get(on, on or "—")
        self.text.set_text(f"{text}  ▾" if len(options) > 1 else text)
        self.set_sensitive(len(options) > 1)
        resident.name_it(self, f"{self.called}: {text}")


class Window(Gtk.Application):
    def __init__(self) -> None:
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.HANDLES_COMMAND_LINE)
        self.win: Gtk.ApplicationWindow | None = None
        self.rows: list[dict] = []
        self.base: dict[str, dict] = {}                  # the settings as they are
        self.new: dict[str, dict] = {}                   # and as they will be
        self.picked = ""
        self.wish = ""                                   # the screen named on the command line
        self.trial: subprocess.Popen | None = None       # `digitalis display apply`, waiting for KEEP
        self.until = 0.0
        self.usual: list[int] | None = None              # the window's size on this screen, if nobody changes it
        self.css = Gtk.CssProvider()
        self.reader = Reader(lambda: (self.fit(), out(DG, "display", "json"))[1], self.read)

    # ── the window ────────────────────────────────────────────────────────────
    def do_command_line(self, cmd: Gio.ApplicationCommandLine) -> int:
        self.wish = (cmd.get_arguments()[1:] or [""])[0]
        if self.win is None:
            self.build()
        self.win.present()
        self.reader()
        GLib.timeout_add(400, lambda: (self.reader(), False)[1])      # Hyprland has the window by then: fit()
        return 0

    def build(self) -> None:
        env.ours()                                       # keep the GTK user stylesheet off this window
        self.load_css()
        self.win = win = Gtk.ApplicationWindow(application=self, title="Screens")
        win.add_css_class("wm-win")
        win.set_default_size(WIN_W, WIN_H)
        resident.write_pid("screens")                    # while it is there, LiveHue renders the stylesheet
        root = box(True, 0, "wm-root")
        head = box(spacing=0, cls="wm-head")
        head.append(lbl("SCREENS", "wm-tab"))
        self.status = lbl("", "wm-status", 1.0, ellipsize=True)
        self.status.set_valign(Gtk.Align.CENTER)
        head.append(self.status)
        x = self.button("\U000f0156", "wm-x close", win.close, "Close (Esc)")
        x.set_valign(Gtk.Align.CENTER)
        x.set_focus_on_click(False)
        head.append(x)
        grip = Gtk.WindowHandle()
        grip.set_child(head)
        self.map = ScreenMap(MAP_H, self.pick, self.moved)
        self.map.set_vexpand(True)
        self.pane = box(True, 8, "screens-pane")
        self.kind = Seg([("extend", "EXTEND"), ("mirror", "DUPLICATE"), ("off", "OFF")], self.set_kind, name="Use")
        self.source = Choice(lambda k: self.set(**{"as": f"mirror:{k}"}), "Duplicate of")
        self.res = Choice(self.set_res, "Resolution")
        self.rate = Choice(lambda hz: self.set(res=f"{self.v()['res'].partition('@')[0]}@{hz}"), "Refresh rate")
        self.scale_box, self.scale_sig, self.scale = box(), None, Seg([], lambda _s: None)
        self.turn = Seg(list(TURNS), lambda t: self.set(turn=int(t)), name="Rotation")
        self.kind.set_size_request(280, -1)
        self.turn.set_size_request(280, -1)
        self.turn.set_halign(Gtk.Align.START)
        self.lines = {k: self.line(t, w) for k, t, w in (
            ("kind", "Use", self.kind), ("source", "Duplicate of", self.source), ("res", "Resolution", self.res), ("rate", "Refresh rate", self.rate),
            ("scale", "Scale", self.scale_box), ("turn", "Rotation", self.turn))}
        self.title, self.port = lbl("", "screens-title"), lbl("", "wm-note", 0.0, ellipsize=True)
        name = box(spacing=12, cls="screens-which")
        name.append(self.title)
        name.append(self.port)
        self.pane.append(name)
        for w in self.lines.values():
            self.pane.append(w)
        self.foot = box(spacing=8, cls="wm-foot screens-foot")
        self.note = lbl("", "wm-note", 0.0, ellipsize=True)
        self.back_btn = self.button("RESET", "wm-btn quiet", self.go_back)
        self.go_btn = self.button("APPLY", "wm-btn primary", self.go)
        for w in (self.note, self.back_btn, self.go_btn):
            self.foot.append(w)
        # What doesn't fit scrolls, so that KEEP is always in view.
        self.scroll = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, propagate_natural_height=True, propagate_natural_width=True, hexpand=False)
        self.scroll.set_child(self.pane)
        self.body = box(True)
        self.body.append(self.map)
        self.body.append(self.scroll)
        for w in (grip, self.body, self.foot):
            root.append(w)
        win.set_child(root)
        win.connect("realize", lambda w: w.get_surface().connect("layout", lambda _s, _w, h: GLib.idle_add(self.lay_out, h)))
        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", self.key)
        win.add_controller(keys)
        win.connect("close-request", self.closing)
        for sig in (signal.SIGTERM, signal.SIGINT):
            resident.on_signal(sig, win.close)
        GLib.timeout_add(1000, self.each_second)
        threading.Thread(target=self.follow, daemon=True).start()

    def lay_out(self, h: int) -> bool:
        """Put the settings below the map, or beside it in a window that is `h` px high and short."""
        way = Gtk.Orientation.HORIZONTAL if h < SHORT else Gtk.Orientation.VERTICAL
        if way != self.body.get_orientation():
            self.body.set_orientation(way)
            (self.map.add_css_class if h < SHORT else self.map.remove_css_class)("beside")
            self.map.set_content_height(120 if h < SHORT else MAP_H)
            self.size_scale()
        return False

    def size_scale(self) -> None:
        """Give each scale the usual width, or a narrow one beside the map."""
        each = 70 if self.body.get_orientation() == Gtk.Orientation.VERTICAL else 54
        self.scale.set_size_request(max(140, each * len(self.scale.btns)), -1)

    def fit(self) -> None:
        """Keep the window whole on its screen when that gets another size (the reader's thread)."""
        for _ in range(4):                               # GTK says how small it can be a few frames late
            try:
                clients, monitors = hypr.answers("clients", "monitors", timeout=3)
            except (OSError, ValueError):
                return
            me = next((c for c in clients if c["class"] == APP_ID), None)
            m = next((m for m in monitors if me and m["id"] == me["monitor"]), None)
            if m is None or me["fullscreen"] or not me["floating"]:
                return
            w, h = arrange.logical(m)
            left, top, right, bottom = m["reserved"]
            x, y, w, h = m["x"] + left + 8, m["y"] + top + 8, w - left - right - 16, h - top - bottom - 16
            usual, was = [min(WIN_W, w), min(WIN_H, h)], self.usual
            self.usual = usual
            size = usual if me["size"] == was else [min(me["size"][0], w), min(me["size"][1], h)]
            inside = x <= me["at"][0] <= x + w - me["size"][0] and y <= me["at"][1] <= y + h - me["size"][1]
            if inside and size == me["size"]:
                return
            GLib.idle_add(self.lay_out, size[1])
            on = f"address:{me['address']}"
            hypr.batch(f"dispatch resizewindowpixel exact {size[0]} {size[1]},{on}",
                       f"dispatch movewindowpixel exact {x + (w - size[0]) // 2} {y + (h - size[1]) // 2},{on}")
            time.sleep(0.15)

    @staticmethod
    def button(text: str, cls: str, action, name: str = "") -> Gtk.Button:
        b = Gtk.Button(label=text, valign=Gtk.Align.CENTER)
        for c in cls.split():
            b.add_css_class(c)
        b.set_cursor_from_name("pointer")
        b.connect("clicked", lambda *_: action())
        if name:
            resident.name_it(b, name)
        return b

    @staticmethod
    def line(name: str, control: Gtk.Widget) -> Gtk.Box:
        row = box(spacing=12)
        word = lbl(name, "screens-name")
        word.set_size_request(LABEL_W, -1)
        row.append(word)
        row.append(control)
        return row

    def load_css(self) -> None:
        if not sheets.refresh(self.css, CSS):
            return
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), self.css, Gtk.STYLE_PROVIDER_PRIORITY_USER)
        if self.win:
            self.map.queue_draw()

    def each_second(self) -> bool:
        self.load_css()
        if self.trial:
            self.count()
        return True

    def follow(self) -> None:
        """Read the screens again when one comes, goes or is set (a thread)."""
        def saw(line: bytes) -> None:
            if line.startswith((b"monitoradded>>", b"monitorremoved>>", b"configreloaded>>")):
                GLib.timeout_add(150, lambda: (self.reader(), False)[1])
        hypr.follow(saw, lambda: GLib.idle_add(lambda: (self.reader(), False)[1]), "screens")

    # ── what there is ─────────────────────────────────────────────────────────
    def read(self, said: str) -> None:
        if isinstance(said, Exception) or not said.startswith("{"):
            self.say("Digitalis can't list the screens.", bad=True)
            return
        rows = json.loads(said)["screens"]
        base = {r["key"]: {**NEW, **r["now"]} for r in rows}
        for r in rows:                                   # what one that is off was
            v = base[r["key"]]
            if v["as"] == "off" and r["set"]:
                base[r["key"]] = v = {**v, **{k: r["set"][k] for k in ("res", "scale", "at", "turn") if r["set"][k]}}
            if not v["res"] or not arrange.mode(v["res"])[0]:
                v["res"] = (r["modes"] or ["1920x1080@60"])[0]
            v["scale"] = v["scale"] if v["scale"] not in ("", "auto") else "1"
        # Keep what was changed here, unless the screens themselves are others now.
        same = [r["key"] for r in rows] == [r["key"] for r in self.rows]
        edits = {k: v for k, v in self.new.items() if same and v != self.base.get(k)}
        self.rows, self.base = rows, base
        self.new = {k: dict(edits.get(k, v)) for k, v in base.items()}
        names = [r["key"] for r in rows]
        if self.wish:
            self.picked = next((r["key"] for r in rows if self.wish.lower() in (r["key"].lower(), r["port"].lower(), r["name"].lower())), self.picked)
            self.wish = ""
        if self.picked not in names:
            self.picked = next((r["key"] for r in rows if not r["internal"]), names[0] if names else "")
        self.draw()

    def row(self) -> dict:
        return next(r for r in self.rows if r["key"] == self.picked)

    def v(self) -> dict:
        return self.new[self.picked]

    def changed(self) -> bool:
        return any(v != self.base[k] for k, v in self.new.items())

    def pick(self, key: str) -> None:
        self.picked = key
        self.draw()

    # ── drawing ───────────────────────────────────────────────────────────────
    def draw(self) -> None:
        if not self.rows:
            return
        on = [r for r in self.rows if self.base[r["key"]]["as"] != "off"]
        self.status.set_text(f"{len(on)} screens on" if len(on) != 1 else "1 screen on")
        self.map.show(self.rows, self.new, self.picked)
        self.draw_pane()
        self.draw_foot()

    def draw_pane(self) -> None:
        r, v = self.row(), self.v()
        self.title.set_text(r["name"])
        self.port.set_text("" if r["port"] == r["name"] else r["port"])
        resident.name_it(self.map, f"Arrangement of the screens. Selected: {r['name']}")
        kind = v["as"].partition(":")[0]
        others = [o for o in self.rows if o["key"] != r["key"]]
        # The last one that is on can't go off, nor mirror one that is off.
        lit = [o for o in others if self.new[o["key"]]["as"] != "off"]
        for key, b in self.kind.btns.items():
            b.set_sensitive(key == "extend" or bool(lit))
        self.kind.set_many({kind})
        self.source.show([(o["key"], o["name"]) for o in others], v["as"].partition(":")[2])
        res, _, hz = v["res"].partition("@")
        modes = r["modes"] or [v["res"]]
        self.res.show([(m, m.replace("x", " × ")) for m in dict.fromkeys([*sizes(modes), res])], res)
        self.rate.show([(m, f"{float(m):.2f}".rstrip("0").rstrip(".") + " Hz") for m in dict.fromkeys([*rates(modes, res), *([hz] if hz else [])])], hz)
        fits = arrange.scales(v["res"])
        if not any(abs(float(s) - float(v["scale"])) < 0.005 for s in fits):
            fits = sorted([*fits, v["scale"]], key=float)
        if fits != self.scale_sig:
            self.scale_sig = fits
            clear(self.scale_box)
            self.scale = Seg([(s, percent(s)) for s in fits], lambda s: self.set(scale=s), name="Scale")
            self.size_scale()
            self.scale_box.append(self.scale)
        self.scale.set_many({s for s in fits if abs(float(s) - float(v["scale"])) < 0.005})
        self.turn.set_many({str(v["turn"] % 4)})
        for k, w in self.lines.items():
            w.set_visible(k == "kind" or (k == "source") == (kind == "mirror") and kind != "off" or kind == "mirror" and k in ("res", "rate"))
            w.set_sensitive(self.trial is None)
        self.map.set_sensitive(self.trial is None)

    def draw_foot(self) -> None:
        if self.trial:
            return
        dirty = self.changed()
        self.go_btn.set_label("APPLY")
        self.back_btn.set_label("RESET")
        self.go_btn.set_sensitive(dirty)
        self.back_btn.set_visible(dirty)
        if dirty or not self.note.has_css_class("bad"):
            several = sum(self.new[r["key"]]["as"] == "extend" for r in self.rows) > 1
            self.say("" if dirty or not several else "Drag a screen to where it stands, or use the arrow keys.")

    def say(self, text: str, bad: bool = False) -> None:
        self.note.set_text(text)
        (self.note.add_css_class if bad else self.note.remove_css_class)("bad")

    # ── changes ───────────────────────────────────────────────────────────────
    def set(self, **change) -> None:
        self.new[self.picked].update(change)
        # A new size moves the neighbours along.
        alone = {k: {**v, "as": "extend"} if v["as"].startswith("mirror:") and not shows(self.rows, v) else v for k, v in self.new.items()}
        self.moved(arrange.arrange(alone, next((r["key"] for r in self.rows if r["internal"]), "")))

    def set_kind(self, kind: str) -> None:
        if kind == "mirror":
            others = [r for r in self.rows if r["key"] != self.picked and self.new[r["key"]]["as"] != "off"]
            best = next((r for r in others if r["internal"]), others[0])
            kind = f"mirror:{best['key']}"
        self.set(**{"as": kind})

    def set_res(self, res: str) -> None:
        hz = rates(self.row()["modes"], res)
        now = self.v()["res"].partition("@")[2]
        res = f"{res}@{now if now in hz else hz[0]}" if hz else res
        fits = arrange.scales(res)
        scale = self.v()["scale"]
        self.set(res=res, scale=scale if any(abs(float(s) - float(scale)) < 0.005 for s in fits) else min(fits, key=lambda s: abs(float(s) - float(scale))))

    def moved(self, rects: dict[str, arrange.Rect]) -> None:
        for k, r in rects.items():
            self.new[k]["at"] = f"{r[0]}x{r[1]}"
        self.draw()

    def go(self) -> None:
        if self.trial:
            self.keep()
            return
        if not self.changed():
            return
        try:
            self.trial = t = subprocess.Popen([DG, "display", "apply", str(KEEP_S)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                              stderr=subprocess.STDOUT, text=True, env=env.child_env())
            t.stdin.write(json.dumps(self.new) + "\n")
            t.stdin.flush()
        except OSError as e:
            self.trial = None
            self.say(last_line(str(e)), bad=True)
            return
        self.until = time.monotonic() + KEEP_S
        self.go_btn.set_sensitive(False)
        self.say("Applying…")

        def listen() -> None:
            said = ""
            for ln in t.stdout:
                said = ln.strip() or said
                if said == "applied":
                    GLib.idle_add(lambda: (self.applied(), False)[1])
            t.wait()
            GLib.idle_add(lambda: (self.over(t, said), False)[1])
        threading.Thread(target=listen, daemon=True).start()
        self.draw_pane()

    def applied(self) -> None:
        self.until = time.monotonic() + KEEP_S
        self.go_btn.set_label("KEEP")
        self.go_btn.set_sensitive(True)
        self.back_btn.set_label("GO BACK")
        self.back_btn.set_visible(True)
        self.go_btn.grab_focus()
        self.win.present()
        self.count()
        self.reader()                                    # fits the window to its screen

    def count(self) -> None:
        if self.go_btn.get_label() == "KEEP":
            self.say(f"Keep this? It goes back in {max(0, round(self.until - time.monotonic()))} s.")

    def keep(self) -> None:
        try:
            self.trial.stdin.write("keep\n")
            self.trial.stdin.close()
        except (OSError, ValueError):                    # it has gone back already
            pass

    def go_back(self) -> None:
        if self.trial:
            try:
                self.trial.stdin.close()                 # the end of its input takes it back
            except OSError:
                pass
            return
        self.new = {k: dict(v) for k, v in self.base.items()}
        self.say("")
        self.draw()

    def over(self, t: subprocess.Popen, said: str) -> None:
        self.trial = None
        self.new = {k: dict(v) for k, v in self.base.items()}      # read() takes what there is now
        self.draw()
        if t.returncode:
            self.say(last_line(said), bad=True)
        else:
            self.say({"kept": "Kept.", "undone": "It's as it was."}.get(said, ""))
        self.reader.stale()
        self.reader()

    # ── keys and the end ──────────────────────────────────────────────────────
    def key(self, _c: Gtk.EventControllerKey, val: int, _code: int, mods: Gdk.ModifierType) -> bool:
        if val == Gdk.KEY_Escape:
            if self.trial:
                self.go_back()
            else:
                self.win.close()
            return True
        if val in (Gdk.KEY_Return, Gdk.KEY_KP_Enter) and mods & Gdk.ModifierType.CONTROL_MASK:
            self.go()
            return True
        return False

    def closing(self, *_a) -> bool:
        if self.trial:
            self.go_back()                               # nobody can say KEEP any more
        resident.drop_pid("screens")
        self.quit()
        return False


def main(argv: list[str] | None = None) -> int:
    faulthandler.enable()                                # a crash in GTK leaves its trace in screens.log
    GLib.set_prgname(APP_ID)
    GLib.set_application_name("Screens")
    return Window().run([sys.argv[0] or "screens", *(sys.argv[1:] if argv is None else argv)])


if __name__ == "__main__":
    sys.exit(main())
