"""The manager's effects pane: every effect drawn on the picked clip or model."""
from __future__ import annotations

from pathlib import Path

from gi.repository import Gdk, GLib, Gtk

import library as L
from common import labels
from manage.base import (
    FX_GAP, FX_HEAD, FX_MIN, FX_PAD, GLYPH, GROUPS, GROUP_OF, TAB_KIND, box, btn, clear, fx_columns, lbl, mode_key, spacer)
from manage.views import FxTile, WidthWatch, counted, empty_note, faded, say_empty


class Effects:
    """The effects pane, mixed into manager.Manager."""

    def build_fx(self) -> Gtk.Widget:
        """Build the pane: a head with the filter, the effects by group, and a hint while empty."""
        col = box(True, 0, "wm-fx")
        col.set_hexpand(True)
        self.fx_count = lbl("", "wm-count")
        head = counted(labels.EFFECT.upper(), self.fx_count, "wm-fx-head")
        self.fx_space = spacer()
        head.append(self.fx_space)
        self.fx_glyph = lbl(GLYPH["search"], "wm-search-glyph")
        head.append(self.fx_glyph)
        self.fx_filter = Gtk.Text(placeholder_text="Search effects")
        self.fx_filter.add_css_class("wm-filter")
        self.fx_filter.set_width_chars(14)              # 9 in a narrow window (_fit_due)
        self.fx_filter.set_valign(Gtk.Align.CENTER)
        self.fx_filter.connect("changed", lambda *_: self.fill_fx())
        self.fx_filter.connect("activate", lambda *_: self.focus_fx(first=True))
        self.fx_filter.update_property([Gtk.AccessibleProperty.LABEL], ["Search effects"])
        head.append(self.fx_filter)
        col.append(head)
        self.fx_head = head
        # Says how many pictures couldn't be drawn, with RETRY.
        self.fx_note = box(spacing=10, cls="wm-fx-fail")
        self.fx_note_word = lbl("", "wm-fx-note", 0.0, ellipsize=True)
        self.fx_note.append(self.fx_note_word)
        again = btn("RETRY", "wm-btn", self.retry_fx, "Draw the missing previews again")
        again.set_valign(Gtk.Align.CENTER)
        self.fx_note.append(again)
        self.fx_note.set_visible(False)
        col.append(self.fx_note)
        self.fx_scroll = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True)
        self.fx_list = box(True, 0, "wm-fx-list")
        # The columns follow the pane's width; the pane itself asks only for one column's.
        self.fx_scroll.set_child(WidthWatch(self.fx_list, self.fx_width, min_w=FX_MIN + FX_PAD))
        self.fx_pane = faded(self.fx_scroll, self.ground)
        col.append(self.fx_pane)
        self.fx_hint = empty_note("", "")
        col.append(self.fx_hint)
        self.fxcol = col
        return col

    # ── the effects pane ────────────────────────────────────────────────────
    def show_fx(self, kind: str, key: str | None, sel: str | None = None) -> None:
        """Show the effects for the picked clip or model, and ask for their pictures once.

        key=None shows the hint: nothing is picked, or `sel` is picked and can't play yet.
        """
        self.fx_pane.set_visible(key is not None)
        self.fx_hint.set_visible(key is None)
        for w in (self.fx_glyph, self.fx_filter):
            w.set_visible(key is not None)
        if key is None:
            word = dict(labels.KINDS)[kind].lower()
            st = self.entry(kind, sel).get("state") if sel else None
            say_empty(self.fx_hint, {"importing": f"Importing the {word}", "error": "The import failed",
                                     "missing": "The file is missing"}.get(st, f"No {word} picked"),
                      "Its effects are drawn here once it's in." if st == "importing" else
                      "If it only moved, point to it with LOCATE…" if st == "missing" else
                      "The reason is on the right." if st else "Pick one and every effect is drawn on it here.")
            self.fx_sig = None
            self.fx_failed = set()
            self.count_fx()
            self.stop_fx()
            return
        looks = L.looks(kind)
        sig = (kind, key, self.made(kind, key), tuple((lid, getattr(m, "mtime", 0)) for lid, m in looks.items()), mode_key())
        if sig != self.fx_sig:
            self.fx_sig = sig
            self.fx_tiles = {lid: FxTile(lid, m, self.click_look) for lid, m in looks.items()}
            self.fx_left = {lid for lid, m in looks.items() if not getattr(m, "error", "")}
            self.fx_failed = set()
            self.fill_fx()
            self.fx_renders.ask(kind, key, looks, self.fx_picture, self.made(kind, key))
            GLib.idle_add(self.reveal_fx)
        self.light_fx()

    def stop_fx(self) -> None:
        """Stop drawing pictures. Without fx_sig, the missing ones are asked for again next time."""
        self.fx_renders.stop()
        if self.fx_left or self.fx_failed:
            self.fx_left, self.fx_failed, self.fx_sig = set(), set(), None

    def fx_picture(self, lid: str, path) -> None:
        self.fx_left.discard(lid)
        tile = self.fx_tiles.get(lid)

        def failed() -> None:                       # the effect itself may well play and can still be picked
            tile.fail()
            if self.fx_tiles.get(lid) is tile:
                self.fx_failed.add(lid)
                self.count_fx()
        if tile is not None and path is None:
            failed()
        elif tile is not None:
            def broken() -> None:                   # cut short by a full disk or a crash: ask for it again
                Path(path).unlink(missing_ok=True)
                failed()
                if self.fx_tiles.get(lid) is tile:
                    self.fx_sig = None
            # Lifted, because a dark picture shows next to nothing in a small tile.
            self.pics.get(str(path), 1, tile.pic.set_strip, wanted=lambda: self.fx_tiles.get(lid) is tile,
                          failed=broken, lift=True)
        self.count_fx()

    def retry_fx(self) -> None:
        """RETRY: ask again for the missing pictures. The others are on the disk."""
        self.fx_sig = None
        self.fx_failed = set()
        if self.edit_for and self.edit_for[1]:
            kind, key = TAB_KIND[self.edit_for[0]], self.edit_for[1]
            self.show_fx(kind, key if self.playable(kind, key) else None, key)
        self.focus_fx()

    def fill_fx(self) -> None:
        """Lay out the tiles that the filter keeps, by group, each group under its name.

        A small group goes beside the last one if it fits. A large one starts a row of its own.
        """
        q = self.fx_filter.get_text().strip().lower()
        cols = self.fx_cols
        for tile in self.fx_tiles.values():
            if (p := tile.get_parent()) is not None:
                p.remove(tile)
        clear(self.fx_list)
        kind = TAB_KIND.get(self.tab)
        looks = L.looks(kind) if kind in ("feed", "mesh") else {}
        groups: dict[str, list[str]] = {}
        for lid, tile in self.fx_tiles.items():
            if q and not all(w in tile.words for w in q.split()):
                continue
            g = str(getattr(looks.get(lid), "group", "") or GROUP_OF.get(lid, "")).lower() or "more"
            groups.setdefault(g, []).append(lid)
        order = [g for g in GROUPS if g in groups] + sorted(g for g in groups if g not in GROUPS and g != "more") \
            + (["more"] if "more" in groups else [])
        grid = Gtk.Grid(column_homogeneous=True, column_spacing=FX_GAP, row_spacing=0)
        grid.add_css_class("wm-fx-grid")
        for c in range(cols):                    # the columns stay even if the groups don't fill them
            grid.attach(Gtk.Box(hexpand=True), c, 0, 1, 1)
        self.fx_cells = {}
        # A band is a line of group names and the tiles under it. `top` is its row in the grid,
        # `deep` its rows of tiles, `col` its next free column. `row` counts the rows of tiles
        # before it, less one.
        top, col, deep, row = 1, 0, 0, -1
        for g in order:
            ids = groups[g]
            n = len(ids)
            if col and (n > cols or col + n > cols):
                top, col, row = top + 1 + deep, 0, row + deep
            if not col:
                deep = 0
            head = lbl(g.upper(), "wm-sec group", 0.0, ellipsize=True)
            grid.attach(head, col, top, min(n, cols), 1)
            for i, lid in enumerate(ids):
                grid.attach(self.fx_tiles[lid], col + i % cols, top + 1 + i // cols, 1, 1)
                self.fx_cells[(row + 1 + i // cols, col + i % cols)] = lid
            deep = max(deep, -(-n // cols))
            col += n
            if col >= cols:
                top, col, row = top + 1 + deep, 0, row + deep
        if self.fx_cells:
            self.fx_list.append(grid)
        else:
            self.fx_list.append(empty_note("No effect by that name", "Esc clears the search.") if q else
                                empty_note("No effects found", "They belong in widgets/wall/looks."))
        self.count_fx()
        self.light_fx()

    def count_fx(self) -> None:
        """Write how many effects are listed, or drawn so far, and how many pictures failed.

        In a narrow pane the head has room only for the search.
        """
        shown, total = len(self.fx_cells), len(self.fx_tiles)
        wide = not (self.fx_tight and self.fx_pane.get_visible())
        for w in (self.fx_head.get_first_child(), self.fx_space):
            w.set_visible(wide)
        self.fx_count.set_visible(wide and self.fx_pane.get_visible())
        if self.fx_left:
            self.fx_count.set_text(f"previews {total - len(self.fx_left)}/{total}")
        else:
            self.fx_count.set_text(f"{shown} of {total}" if shown != total else str(total))
        n = len(self.fx_failed)
        self.fx_note.set_visible(bool(n) and not self.fx_left)
        self.fx_note_word.set_text(f"{'No' if n >= total else n} preview{'s' * (n != 1 or n >= total)} "
                                   + ("could be drawn" if n >= total else "couldn't be drawn"))

    def light_fx(self) -> None:
        cur = (self.edit or {}).get("look")
        for lid, tile in self.fx_tiles.items():
            (tile.add_css_class if lid == cur else tile.remove_css_class)("on")

    def fx_width(self, w: int) -> None:
        """Fit the columns and the head to a new width, after this frame's allocation."""
        if (tight := w < FX_HEAD) != self.fx_tight:
            self.fx_tight = tight
            GLib.idle_add(lambda: (self.win is not None and self.count_fx(), False)[1])
        cols = fx_columns(w - FX_PAD)
        if cols != self.fx_cols:
            self.fx_cols = cols
            if not self.fx_refit:
                self.fx_refit = GLib.idle_add(self._refit_fx)

    def _refit_fx(self) -> bool:
        self.fx_refit = 0
        if self.win is None or not self.fx_tiles:
            return False
        f = self.win.get_focus()
        lid = f.lid if isinstance(f, FxTile) else None
        self.fill_fx()
        if lid in self.fx_tiles:                    # keep the keyboard on its effect
            self.fx_tiles[lid].grab_focus()
        GLib.idle_add(self.reveal_fx)
        return False

    def reveal_fx(self) -> bool:
        """Scroll the playing effect into view. Without one, scroll to the top."""
        tile = self.fx_tiles.get((self.edit or {}).get("look"))
        adj = self.fx_scroll.get_vadjustment()
        if tile is None or tile.get_root() is None:
            adj.set_value(0)
            return False
        ok, b = tile.compute_bounds(self.fx_list)
        if ok:
            top, bottom = b.get_y() - 36, b.get_y() + b.get_height() + 12
            if top < adj.get_value() or bottom > adj.get_value() + adj.get_page_size():
                adj.set_value(max(0.0, min(top, adj.get_upper() - adj.get_page_size())))
        return False

    def pick_look(self, lid: str) -> None:
        """Pick an effect: preview it and show its settings."""
        if self.edit is None or self.edit.get("kind") not in ("feed", "mesh") or self.edit.get("look") == lid:
            return
        self.edit["look"] = lid
        self.fit_layers(self.edit)
        self.light_fx()
        self.build_settings()
        self.touched()

    def click_look(self, lid: str) -> None:
        """Pick an effect after a click or Enter, and save it now, as for a clicked tile."""
        self.pick_look(lid)
        self.commit_now()

    def focus_fx(self, first: bool = False) -> bool:
        flat = [self.fx_cells[k] for k in sorted(self.fx_cells)]
        if not flat or not self.fxcol.get_visible() or not self.fx_pane.get_visible():
            return False
        cur = (self.edit or {}).get("look")
        lid = flat[0] if first or cur not in flat else cur
        self.fx_tiles[lid].grab_focus()
        if first and lid != cur:
            self.pick_look(lid)
        return True

    def move_fx(self, kv: int) -> bool:
        """Move by row and column, across the groups, and pick the effect landed on."""
        f = self.win.get_focus()
        cells = sorted(self.fx_cells)
        at = next((k for k in cells if isinstance(f, FxTile) and self.fx_cells[k] == f.lid), None)
        if at is None:
            return False
        i = cells.index(at)
        r, c = at
        to = at
        if kv == Gdk.KEY_Left:
            to = cells[max(0, i - 1)]
        elif kv == Gdk.KEY_Right:
            to = cells[min(len(cells) - 1, i + 1)]
        elif kv in (Gdk.KEY_Up, Gdk.KEY_Down):
            near = [k for k in cells if k[0] == r + (-1 if kv == Gdk.KEY_Up else 1)]
            if near:
                to = min(near, key=lambda k: abs(k[1] - c))
        elif kv == Gdk.KEY_Home:
            to = cells[0]
        elif kv == Gdk.KEY_End:
            to = cells[-1]
        lid = self.fx_cells[to]
        self.fx_tiles[lid].grab_focus()
        self.pick_look(lid)
        if to[0] == 0:                              # the first row: show its group's name too
            GLib.idle_add(lambda: (self.fx_scroll.get_vadjustment().set_value(0), False)[1], priority=GLib.PRIORITY_LOW)
        return True
