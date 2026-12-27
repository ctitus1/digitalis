"""The manager's menus: ADD TO PLAYLIST, an item's length, and a right click on a tile or a row."""
from __future__ import annotations

from gi.repository import Gdk, Gio, GLib, Graphene, Gtk

from manage.base import TAB_KIND, box, btn, drop_popover

MENU_H = 339                                     # px of rows that a menu shows before it scrolls


class Menus:
    """The menus, mixed into manager.Manager."""

    def menu(self, at: Gtk.Widget, rows: list[tuple], back: Gtk.Widget | None, spot: tuple[float, float] | None = None,
             above: bool = False, typed: str = "") -> Gtk.Popover:
        """Open a menu of `rows`, each (words, action) and True after them for the one there is now.

        It opens at the widget `at`, or at the place `spot` in it. `back` gets the keyboard
        afterwards. `typed` is the letter that opened it: another letter is a word for the search.
        """
        pop = Gtk.Popover(has_arrow=False, halign=Gtk.Align.START,
                          position=Gtk.PositionType.TOP if above else Gtk.PositionType.BOTTOM)
        pop.set_parent(at)
        pop.add_css_class("wm-pop")
        if spot is not None:
            r = Gdk.Rectangle()
            r.x, r.y, r.width, r.height = round(spot[0]), round(spot[1]), 1, 1
            pop.set_pointing_to(r)
        gone = at.connect("destroy", lambda *_: drop_popover(pop))      # it was made again with the menu open

        def closed(p) -> None:                      # disconnect, or `at` keeps every menu it had
            if at.handler_is_connected(gone):
                at.disconnect(gone)
            p.remove_controller(keys)               # its handler holds the menu
            GLib.idle_add(lambda: (drop_popover(p), False)[1])
            self.keys_back(at)
        col, now, each = box(True, 0), None, []
        for words, action, *on in rows:
            b = btn(words, "wm-pop-row", lambda action=action: (pop.popdown(), action()))
            b.get_child().set_xalign(0.0)
            if any(on):
                b.add_css_class("on")
                now = b
            col.append(b)
            each.append(b)
        sc = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, propagate_natural_height=True,
                                propagate_natural_width=True, max_content_height=MENU_H)
        sc.set_child(col)
        pop.set_child(sc)
        keys = Gtk.EventControllerKey(propagation_phase=Gtk.PropagationPhase.CAPTURE)

        def key(_c, kv: int, _kc: int, state) -> bool:
            i = next((i for i, b in enumerate(each) if b.has_focus()), None)
            to = {Gdk.KEY_Home: 0, Gdk.KEY_End: -1, Gdk.KEY_Down: 0 if i is None else (i + 1) % len(each),
                  Gdk.KEY_Up: -1 if i is None else i - 1}.get(kv)
            if to is not None:
                each[to].grab_focus()
                return True
            ch = Gdk.keyval_to_unicode(kv)
            if not typed or not ch or not chr(ch).isalnum() or state & (Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.ALT_MASK):
                return False
            self.menu_from = None
            pop.popdown()
            self.type_into_filter(typed + chr(ch))
            return True
        keys.connect("key-pressed", key)
        pop.add_controller(keys)
        pop.connect("closed", closed)
        self.menu_from = back
        pop.popup()
        if now is not None:
            now.grab_focus()                        # the arrows start from the one there is
        return pop

    def reel_menu_open(self, typed: str = "") -> None:
        """Open the menu of ADD TO PLAYLIST: the playlists, and a new one."""
        f = self.win.get_focus()
        self.reel_menu_pop = self.menu(self.reel_menu, self.reel_rows(), f if f is not self.reel_menu else None, above=True, typed=typed)

    # ── a right click, the Menu key ─────────────────────────────────────────
    def right_clicks(self, w: Gtk.FlowBox | Gtk.ListBox) -> None:
        """Open the menu of the tile or row under a right click. It takes the keyboard, but isn't picked."""
        def pressed(g, _n: int, x: float, y: float) -> None:
            child = w.get_child_at_pos(x, y) if isinstance(w, Gtk.FlowBox) else w.get_row_at_y(y)
            if child is not None:
                g.set_state(Gtk.EventSequenceState.CLAIMED)
                child.grab_focus()
                ok, p = w.compute_point(child.get_child(), Graphene.Point().init(x, y))
                self.menu_for(child, (p.x, p.y) if ok else None)
        c = Gtk.GestureClick(button=Gdk.BUTTON_SECONDARY)
        c.connect("pressed", pressed)
        w.add_controller(c)

    def menu_for(self, child: Gtk.Widget | None, spot: tuple[float, float] | None = None) -> bool:
        """Open the menu of a tile, a playlist or an item of one. Return False if it has none."""
        if child is self.reel_list:
            child = self.reel_list.get_selected_row()
        if isinstance(child, Gtk.FlowBoxChild):
            rows = self.tile_rows(child.get_child().key)
        elif isinstance(child, Gtk.ListBoxRow) and child.get_parent() is self.reel_list:
            self.reel_list.select_row(child)
            rows = [("Play", self.play_reel)] if (self.reel() or {}).get("items") and not self.reel_plays() else []
            rows += [("Rename", self.rename_start), ("Delete", self.remove)]
        elif isinstance(child, Gtk.ListBoxRow) and child.get_parent() is self.items:
            self.items.select_row(child)
            i, last = child.idx, len((self.reel() or {}).get("items", ())) - 1
            rows = [(word, lambda to=to: self.move_item(i, to)) for word, to in (("Move to the top", 0), ("Move to the end", last)) if to != i]
            rows.append(("Remove from the playlist", lambda: self.remove_item(i)))
        else:
            return False
        if rows:
            at = child.get_child()
            self.menu(at, rows, child, spot or (24.0, at.get_height() / 2))
        return True

    def tile_rows(self, key: str) -> list[tuple]:
        """Return the menu rows for a tile, picked or not."""
        if key == "+add":
            return []
        kind = TAB_KIND[self.tab]
        e = self.entry(kind, key)
        state, src = e.get("state", "ready"), e.get("src")
        rows = []
        if self.playable(kind, key):
            if not self.tiles[self.tab][key].on.get_visible():      # the check of the one that is on
                rows.append(("Use as wallpaper", lambda: self.pick(key, now=True)))
            rows.append(("Add to playlist…", lambda: self.tile_to_reel(kind, key)))
        elif state == "error":
            rows.append(("Import it again", lambda: self.retry(key)))
        elif state == "missing":
            rows.append(("Locate the file…", lambda: self.locate(key)))
        if kind != "scene" and not e.get("builtin"):
            rows.append(("Rename", lambda: self.rename_start(key)))
            if src and state != "missing":
                rows.append(("Show in Files", lambda: self.show_in_files(src)))
            rows.append(("Remove from the library", lambda: self.remove(key)))
        return rows

    def tile_to_reel(self, kind: str, key: str) -> None:
        """Open the playlists in place of the tile's menu, for the item that a click on it would give."""
        item = self.edit if self.edit_for == (self.tab, key) and self.edit is not None else self.item_for(kind, key)
        child = self.tiles[self.tab][key].get_parent()

        def then() -> bool:                         # once the first menu has given the keyboard back
            if child.get_root() is not None:
                self.menu(child.get_child(), self.reel_rows(item), child, (24.0, child.get_height() / 2))
            return False
        GLib.timeout_add(60, then)

    def show_in_files(self, src: str) -> None:
        def done(launcher, res) -> None:
            try:
                launcher.open_containing_folder_finish(res)
            except GLib.Error as e:
                self.note(f"The folder didn't open: {e.message}", bad=True)
        Gtk.FileLauncher(file=Gio.File.new_for_path(src)).open_containing_folder(self.win, None, done)
