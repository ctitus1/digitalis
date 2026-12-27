"""DISPLAY's WALLPAPER section: the kinds, their wallpapers, effect, camera and playlist."""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path
from typing import TYPE_CHECKING

import gi
from gi.repository import Gdk, GLib, Gtk, Pango

from common import labels
from common.labels import SEP

from .core import DG, REPO, RUN, bg, launch, state
from .ui import box, button, clear, Held, lbl, name_it, note, press, section, Seg, Still

if TYPE_CHECKING:
    from .display import Display

_wall_lib = None


def wall_library():
    """Return widgets/wall/library.py, imported when DISPLAY first opens."""
    global _wall_lib
    if _wall_lib is None:
        d = str(REPO / "widgets" / "wall")
        if d not in sys.path:
            sys.path.insert(0, d)
        import library
        _wall_lib = library
    return _wall_lib


# The effects offered first for each kind. The manager has all of them, behind MORE ›. The one that
# plays is always among those shown.
WALL_LOOKS = {"feed": ("grade", "glyph", "scan", "dither", "detect"), "mesh": ("scan", "holo", "ink", "dither", "glyph")}
# kind -> its table in the library, the text without any entry, and the text if none is ready.
WALL_EMPTY = {"feed": ("clips", "No videos yet", "No video is ready yet"),
              "mesh": ("models", "No models yet", "No model is ready yet"),
              "reel": ("reels", "No playlists yet", "")}
ACROSS = 5                                    # scenes in a row
STILL = (102, 64)                             # with its 1 px edge, a fifth of the panel's width, 16:10
CHIPS = 8                                     # videos, models or playlists, with + ADD: two rows
STILLS = REPO / "widgets" / "wall" / "stills"


def picture_of(sid: str) -> Path:
    """Return the file of a scene's picture. For one of the user's own, that is in the cache once it's drawn."""
    if (mine := labels.own_scene(sid)) is None:
        return STILLS / f"{sid}.webp"
    wall_library()                              # puts widgets/wall on the path
    import own
    return own.picture(mine)


def still(sid: str) -> tuple[int, int, GLib.Bytes]:
    """Return a scene's picture at twice its size on screen: width, height, pixels.

    Its darkest third becomes 0 and its brightest part 255. A scene that is mostly dark, such as a
    rain, would show nothing at this size.
    """
    gi.require_version("GdkPixbuf", "2.0")
    from gi.repository import GdkPixbuf
    pb = GdkPixbuf.Pixbuf.new_from_file_at_scale(str(picture_of(sid)), 2 * STILL[0], 2 * STILL[1], False)
    if pb.get_has_alpha():
        raise ValueError("a picture with alpha")
    w, h, step, px = pb.get_width(), pb.get_height(), pb.get_rowstride(), pb.get_pixels()
    px = b"".join(px[y * step:y * step + 3 * w] for y in range(h))
    grey = sorted(px[::3])
    # At least 24: the glow behind the rains is below it, and shows only as bands at this size.
    low, high = max(24, grey[len(grey) // 3]), grey[-max(1, len(grey) // 200)]
    curve = bytes(round(255 * min(1.0, max(0.0, (v - low) / max(1, high - low))) ** 0.6) for v in range(256))
    return w, h, GLib.Bytes.new(px.translate(curve))


class Lit(Held):
    """Shows which wallpaper of a kind is on, and holds the user's choice as a Seg does.

    `chips` maps a key to a button, or to a box that begins with one.
    """
    chips: dict[str, Gtk.Widget]

    def light(self, key: str | None) -> None:
        for k, chip in self.chips.items():
            (chip.add_css_class if k == key else chip.remove_css_class)("on")
            b = chip if isinstance(chip, Gtk.Button) else chip.get_first_child()
            b.update_state([Gtk.AccessibleState.PRESSED], [int(Gtk.AccessibleTristate.TRUE if k == key else Gtk.AccessibleTristate.FALSE)])

    def display(self, key: str | None) -> None:
        if not self.held():
            self.light(key)


class SceneTiles(Gtk.Grid, Lit):
    """The scenes, each a picture in the accent with its name below, as in the menu and the manager."""

    def __init__(self, pick):
        super().__init__(column_spacing=6, row_spacing=8, column_homogeneous=True)
        self.add_css_class("quick-scenes")
        self.chips, self.asked, self.pick, self.own = {}, False, pick, None
        self.fill()

    def fill(self) -> None:
        """Lay out the tiles again if the user's own scenes have changed."""
        own = [(sid, m.name, m.mtime) for sid, m in labels.lookmeta().scenes().items() if not m.error] if labels.own_scene_ids() else []
        if own == self.own:
            return
        self.own, self.asked = own, False
        for b in self.chips.values():
            self.remove(b)
        pick, scenes = self.pick, [*labels.SCENES, *((sid, "", name) for sid, name, _t in own)]
        for i, (sid, family, variant) in enumerate(scenes):
            tile = box(True, 3)
            tile.append(Still(*STILL))
            name = f"{family}{SEP}{variant}" if family else variant
            word = lbl(name, "name", 0.5, ellipsize=True)
            word.set_max_width_chars(1)                  # one's own can have a long name: the grid gives the width
            tile.append(word)
            b = press(tile, lambda s=sid: pick(s), "quick-scene")
            name_it(b, name)
            self.chips[sid] = b
            self.attach(b, i % ACROSS, i // ACROSS, 1, 1)

    def load(self) -> None:
        """Read the pictures once, as DISPLAY first opens, on a thread. Takes about 60 ms."""
        self.fill()
        if self.asked:
            return
        self.asked = True
        own = self.own

        def there(got) -> None:
            for sid, (w, h, px) in got.items() if isinstance(got, dict) and own == self.own else ():
                self.chips[sid].get_child().get_first_child().picture(Gdk.MemoryTexture.new(w, h, Gdk.MemoryFormat.R8G8B8, px, w * 3))

        def all_of_them() -> dict:
            out = {}
            if own:
                wall_library()
                import own as mine
                mine.draw_pictures()
            for sid in list(self.chips):
                try:
                    out[sid] = still(sid)
                except (GLib.Error, ValueError) as e:
                    print(f"quick: the picture of {sid}: {e}", file=sys.stderr, flush=True)
            return out
        bg(all_of_them, there)


class WallChips(Gtk.FlowBox, Lit):
    """Videos, models and playlists as chips, four in a row."""

    def __init__(self):
        super().__init__(selection_mode=Gtk.SelectionMode.NONE, max_children_per_line=4, min_children_per_line=4,
                         column_spacing=6, row_spacing=6, homogeneous=True)
        self.add_css_class("quick-saved")
        self.sig = None
        self.chips = {}

    def fill(self, rows: list[tuple[str, str, object]]) -> None:
        """Show `rows` of (key, name, action). Rebuild only if a key or a name has changed."""
        sig = tuple(r[:2] for r in rows)
        if sig == self.sig:
            return
        self.sig = sig
        self.remove_all()
        self.chips = {}
        for key, name, action in rows:
            chip = box(cls="quick-chip")
            tag = lbl("", "name" if key.startswith("+") else "name own", 0.0, ellipsize=True)
            tag.set_max_width_chars(1)                   # the FlowBox gives each a quarter of the row
            tag.set_ellipsize(Pango.EllipsizeMode.MIDDLE)    # the end of a name tells versions apart
            tag.set_text(name)
            b = press(tag, action, "quick-chip-pick")
            b.set_hexpand(True)
            name_it(b, name)
            chip.append(b)
            self.chips[key] = chip
            self.append(chip)
            chip.get_parent().set_focusable(False)       # Tab goes to the chip's button, not to its cell


class WallPicker:
    """DISPLAY's WALLPAPER section: a row of kinds, and below it the wallpapers of one kind.

    The kind that plays is lit. A click on a kind plays its last wallpaper. If it has none that is
    ready, the wallpaper stays, and a line says so beside + ADD (see `browse`).
    """

    def __init__(self, panel: "Display"):
        self.p = panel
        self.kind = Seg([*((k, n.upper()) for k, n in labels.KINDS), ("off", "OFF")], self.pick_kind, name="Wallpaper")
        self.scenes = SceneTiles(lambda s: self.pick("scene", s, "wall", s))
        self.chips = WallChips()
        self.empty = note()
        # A link, because it leaves the panel and sets nothing.
        self.manage = press(lbl("ALL WALLPAPERS ›", "panel-hint"), lambda: self.open_manager(), "quick-link")
        name_it(self.manage, "All wallpapers")
        self.look_head = section(f"WALLPAPER {labels.EFFECT.upper()}")
        self.look_box = box(True)
        self.look: Seg | None = None
        self.look_sig = None
        self.rig_head = section(labels.CAMERA.upper())
        self.rig = Seg([(r, n.upper()) for r, n in labels.RIGS], lambda r: self.p.dg("wall", "mesh", "rig", r, held=self.rig),
                       name="Camera")
        self.reel_line = box(spacing=8, cls="quick-slider")
        self.reel_steps = prev, nxt = (button("‹", "quick-icon", lambda: self.p.dg("wall", "reel", "prev")),
                                       button("›", "quick-icon", lambda: self.p.dg("wall", "reel", "next")))
        name_it(prev, "Previous wallpaper in the playlist")
        name_it(nxt, "Next wallpaper in the playlist")
        self.reel_name = lbl("", "quick-reel", 0.0, ellipsize=True)
        self.reel_pos = lbl("", "quick-tag pos", 1.0)
        for w in (prev, self.reel_name, self.reel_pos, nxt):
            self.reel_line.append(w)
        self.browse: str | None = None       # a chosen kind that has nothing to show yet
        self.order: dict[str, list[str]] = {}        # kind -> its chips since the panel opened
        self.parts = [section("WALLPAPER", self.manage), self.kind, self.scenes, self.chips, self.empty, self.look_head,
                      self.look_box, self.rig_head, self.rig, self.reel_line]
        self.unread = False                  # the library couldn't be read
        self.lib_key, self.lib = None, {"clips": {}, "models": {}, "reels": {}}

    def closed(self) -> None:
        """Forget what was only for this open: the next one shows what plays, the latest first."""
        self.browse = None
        self.order.clear()

    def library(self) -> dict:
        """Return the library's index and playlists, read again only after a change."""
        L = wall_library()
        key = []
        for f in (L.INDEX, L.REELS):
            try:
                st = f.stat()
                key.append((st.st_mtime_ns, st.st_size))
            except OSError:
                key.append(None)
        key.append(int(time.time() // 30))          # notices a deleted clip within 30 s
        if key != self.lib_key:
            try:
                self.lib, self.lib_key = L.load(), key
                self.unread = False
            except Exception as e:                  # the scenes work without the library
                if not self.unread:
                    print(f"quick: wallpaper library: {e}", file=sys.stderr, flush=True)
                self.unread = True
        return self.lib

    def open_manager(self, *args: str) -> None:
        self.p.app.close()
        launch(DG, "wall", "manage", *args)

    def pick_kind(self, k: str) -> None:
        if k == "off":
            self.browse = None
            self.p.dg("wall", "off", held=self.kind)
            return
        if k == "scene":
            self.browse = None
            self.p.dg("wall", "scene", held=self.kind)
            return
        lib = self.library()
        L = wall_library()
        has = bool(lib.get("reels")) if k == "reel" else bool(L.recent(lib, "clips" if k == "feed" else "models", 1))
        if has:
            self.browse = None
            self.p.dg("wall", k, held=self.kind)
        else:                                       # nothing to show: keep the wallpaper
            self.browse = k
            self.kind.settle()
            self.show(state())

    def chip_rows(self, view: str, lib: dict, cur: dict) -> list:
        table, key, tab = {"feed": ("clips", "clip", "feeds"), "mesh": ("models", "model", "meshes"), "reel": ("reels", "name", "reels")}[view]
        have = lib.get(table, {})
        can = list(have) if view == "reel" else wall_library().recent(lib, table, len(have))
        # In the order of the open: a chip that has just been clicked mustn't run to the front.
        ids = [i for i in self.order.get(view, ()) if i in can]
        ids = [*ids, *(i for i in can if i not in ids)][:CHIPS - 1]
        now = cur.get(key) if cur.get("kind") == view else None
        if now in have and now not in ids:           # what plays is always shown
            ids = [now, *ids[:CHIPS - 2]]
        self.order[view] = ids
        rows = [(i, have[i].get("name") or i, lambda i=i: self.pick(view, i, "wall", view, i)) for i in ids]
        if view == "reel":
            return rows + [("+new", "+ NEW", lambda: self.open_manager(tab))]
        return rows + [("+add", "+ ADD", lambda: self.open_manager(tab, "--add"))]

    def pick(self, kind: str, key: str, *cmd: str) -> None:
        self.browse = None
        lit = self.scenes if kind == "scene" else self.chips
        lit.hold()
        lit.light(key)
        self.kind.set(kind)
        self.p.dg(*cmd, held=lit)

    def show(self, st: dict) -> None:
        """Show the state from state.json and the library. A held control keeps its choice."""
        lib = self.library()
        cur = labels.state_item(st)
        on = st["wall_on"]
        playing = cur["kind"] if on else "off"
        if self.browse == playing:
            self.browse = None
        # Off, the chips still show the kind that Super+W brings back, with none lit.
        view = self.browse or cur["kind"]
        self.kind.display(self.browse or playing)
        lit, scenes = (self.scenes, True) if view == "scene" else (self.chips, False)
        self.scenes.set_visible(scenes)
        self.chips.set_visible(not scenes)
        if scenes:
            self.scenes.load()
        else:
            self.chips.fill(self.chip_rows(view, lib, cur))
        key = {"scene": cur.get("scene"), "feed": cur.get("clip"), "mesh": cur.get("model"),
               "reel": cur.get("name")}.get(view) if view == cur["kind"] and on else None
        lit.display(key)
        empty = ""
        if not scenes:
            table, none, unready = WALL_EMPTY[view]
            if not lib.get(table):
                empty = none
            elif view != "reel" and not wall_library().recent(lib, table, 1):
                empty = unready
            if self.unread:
                empty = "The wallpaper library couldn't be read. The manager says why."
        busy = [e.get("name", k) for t in ("clips", "models") for k, e in lib.get(t, {}).items() if e.get("state") == "importing"]
        if busy and view in ("feed", "mesh"):
            empty = (empty + "\n" if empty else "") + (f"Importing {busy[0]}…" if len(busy) == 1 else f"Importing {len(busy)} files…")
        self.empty.set_text(empty)
        self.empty.set_visible(bool(empty))
        media = on and view == playing and view in ("feed", "mesh") and key in lib.get(WALL_EMPTY[view][0], {})
        self.show_looks(view if media else None, cur)
        self.rig_head.set_visible(media and view == "mesh")
        self.rig.set_visible(media and view == "mesh")
        if media and view == "mesh":
            self.rig.display(cur.get("rig") or "orbit")
        self.reel_line.set_visible(on and view == "reel" and playing == "reel")
        if on and playing == "reel":
            pos, name, many = self.reel_where(cur, lib)
            self.reel_pos.set_text(pos)
            self.reel_name.set_text(name)
            for b in self.reel_steps:              # with one wallpaper or none, there is no step
                b.set_sensitive(many)

    def show_looks(self, kind: str | None, cur: dict) -> None:
        self.look_head.set_visible(kind is not None)
        self.look_box.set_visible(kind is not None)
        if kind is None:
            return
        have = wall_library().looks(kind)
        order = [lk for lk in WALL_LOOKS[kind] if not have or lk in have]
        order += [lk for lk in have if lk not in order]
        shown = order[:5]
        now = cur.get("look") or ""
        if now in order and now not in shown:        # what plays is always shown
            shown[-1] = now
        names = {lk: m.name if (m := have.get(lk)) and not m.error else lk for lk in shown}
        opts = [(lk, names[lk] if lk not in have or have[lk].user or have[lk].error else names[lk].upper())
                for lk in shown] + [("…", "MORE ›")]
        sig = (kind, tuple(opts))
        if sig != self.look_sig:
            self.look_sig = sig
            clear(self.look_box)
            self.look = Seg(opts, self.pick_look, name="Wallpaper effect")
            for b in self.look.btns.values():        # a long name is cut and doesn't widen the panel
                b.get_child().set_ellipsize(Pango.EllipsizeMode.END)
            name_it(self.look.btns["…"], "More effects, in the wallpaper manager")
            self.look_box.append(self.look)
        self.look.display(now)

    def pick_look(self, lk: str) -> None:
        if lk == "…":
            self.look.settle()
            self.open_manager("feeds" if self.look_sig[0] == "feed" else "meshes")
            return
        self.p.dg("wall", "look", lk, held=self.look)

    @staticmethod
    def reel_where(cur: dict, lib: dict) -> tuple[str, str, bool]:
        """Return where the playlist is ("2/6"), what plays, and whether it has more than one entry.

        What plays reads "Video · Bad Apple · Glyph". The place is from RUN/wall-reel.json.
        """
        reel = lib.get("reels", {}).get(cur.get("name") or "") or {}
        items = reel.get("items") or []
        try:
            pos = json.loads((RUN / "wall-reel.json").read_text())
            i = int(pos.get("index", 0)) if pos.get("reel") == cur.get("name") else 0
        except (OSError, ValueError, TypeError, AttributeError):
            i = 0
        if not items:
            return "", "Empty", False
        i %= len(items)
        return f"{i + 1}/{len(items)}", labels.item_name(items[i], lib), len(items) > 1
