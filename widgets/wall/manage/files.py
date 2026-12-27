"""Files into and out of the manager's library: adding, importing, locating, removing, renaming."""
from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path

from gi.repository import Gdk, Gio, GLib, Gtk

import library as L
from common import labels
from common import env as _env
from manage.base import DG, DROP_ACTIONS, TAB_KIND, TRASH_MS, bg, clear, drop_action, media_kind, reason, run_dg
from manage.keys import hypr_focus


class Files:
    """Adding, locating, removing and renaming, mixed into manager.Manager."""

    # ── adding, removing, renaming ─────────────────────────────────────────
    def add_files(self) -> None:
        if self.win is None:
            return
        dlg = Gtk.FileDialog(title="Add videos and models", modal=True)
        filters = Gio.ListStore.new(Gtk.FileFilter)
        both = Gtk.FileFilter(name="Videos and models")
        vids = Gtk.FileFilter(name="Videos (MP4, MKV, WebM, MOV, GIF)")
        mods = Gtk.FileFilter(name="Models (OBJ, PLY, STL, glTF, GLB)")
        for f in (both, vids):
            f.add_mime_type("video/*")
            f.add_mime_type("image/gif")
        for f in (both, mods):
            for ext in L.MODEL_EXT:
                f.add_suffix(ext.lstrip("."))
        for f in (both, vids, mods):
            filters.append(f)
        dlg.set_filters(filters)
        dlg.set_default_filter(mods if self.tab == "meshes" else vids if self.tab == "feeds" else both)
        start = Path.home() / "Videos"
        if self.tab != "meshes" and start.is_dir():
            dlg.set_initial_folder(Gio.File.new_for_path(str(start)))

        def done(d, res) -> None:
            hypr_focus(take=True)
            try:
                files = d.open_multiple_finish(res)
            except GLib.Error:                  # cancelled
                return
            self.files_dropped([files.get_item(i) for i in range(files.get_n_items())])
        dlg.open_multiple(self.win, None, done)

    def drag_enter(self, target, _x, _y):
        self.drop_word.set_text("DROP TO ADD")
        self.drop_frame.set_visible(True)
        drop = target.get_current_drop()
        return drop_action(drop.get_actions() if drop is not None else DROP_ACTIONS)

    def drag_value(self, target, _p) -> None:
        v = target.get_value()
        if isinstance(v, Gdk.FileList):
            n = len(v.get_files())
            self.drop_word.set_text(f"DROP TO ADD {n:,} FILE{'S' * (n != 1)}")

    def drag_drop(self, _target, value, _x, _y) -> bool:
        self.drop_frame.set_visible(False)
        return self.files_dropped(value)

    def files_dropped(self, value) -> bool:
        """Import the local files in a Gdk.FileList or a list. Return False if there are none.

        One file alone is picked too, because the user wants to see it.
        """
        files = value.get_files() if isinstance(value, Gdk.FileList) else list(value or ())
        paths = [f.get_path() for f in files if f.get_path()]
        far = [f.get_basename() or "a remote file" for f in files if not f.get_path()]
        if not paths:
            self.note("Those files aren't on this computer. Save them here first.", bad=True)
            return False
        self.import_files(paths, skipped=[f"{n}: not on this computer" for n in far], pick=len(files) == 1)
        return True

    def import_files(self, paths: list[str], show: bool = True, skipped: list[str] = (),
                     pick: bool = False) -> bool:
        """Run `digitalis wall add --json` in the background. Return whether it started.

        It has its own session, so an import survives this window. The tiles show the progress from
        the library's index. `show` opens the tab where the files land; not for a scan at opening.
        `skipped` has "name: reason" for files already left out, for the foot's line and its
        tooltip. `pick` picks the file's tile: see pick_added().
        """
        ok = [p for p in paths if media_kind(p)]
        others = [Path(p).name for p in paths if p not in ok]
        skipped = [*skipped, *(f"{n}: not a video or a model" for n in others)]
        if not ok:
            self.note(f"Not a video or a model: {', '.join(others[:3])}", bad=True, tip="\n".join(skipped))
            return False
        try:
            proc = subprocess.Popen([DG, "wall", "add", "--json", *ok], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                    stdin=subprocess.DEVNULL, text=True, start_new_session=True, env=_env.child_env())
        except OSError as e:
            self.note(f"The import didn't start: {reason(e)}", bad=True)
            return False
        # A scan also gives clips whose converted copies are gone (L.new_files).
        verb = "Convert" if {*ok} <= {e.get("src") for e in self.lib["clips"].values()} else "Add"
        self.note(f"{verb}ing {len(ok):,} file{'s' * (len(ok) != 1)}…" + (f" {len(skipped):,} skipped" if skipped else ""),
                  tip="\n".join(skipped))
        kinds = {media_kind(p) for p in ok}
        tab = "feeds" if "clip" in kinds else "meshes"
        if self.win is not None and show:
            self.show_tab(tab)

        def watch():
            errs, added, ended, to_pick = [], [], 0, pick
            for line in proc.stdout:
                try:
                    d = json.loads(line)
                except ValueError:
                    continue
                ended += d.get("stage") in ("error", "done")
                if to_pick and d.get("id"):             # as it enters the library, or at the end if it was there
                    to_pick = False
                    GLib.idle_add(self.pick_added, tab, d["id"])
                if d.get("error") == L.REMOVED:
                    continue
                if d.get("stage") == "error":
                    errs.append(f"{Path(d.get('file', '')).name}: {d.get('error', '')}")
                elif d.get("stage") == "done":
                    added.append(d.get("name") or d.get("id"))
            if proc.wait() != 0 and ended < len(ok):       # killed, or a bug: its lines can't say so
                errs.append(f"The import ended early: {len(ok) - ended:,} of {len(ok):,} may not be in the library.")
            return added, errs

        def done(res) -> None:
            if not isinstance(res, tuple) or self.win is None:
                return
            added, errs = res
            if errs and len(ok) + len(skipped) == 1:
                self.note(errs[0], bad=True, tip=errs[0])
            elif errs or skipped:                   # one line for all; the reasons are in its tooltip and pane
                n = len(added)
                said = ", ".join(x for x in (f"{verb}ed {n:,} file{'s' * (n != 1)}" if n else "",
                                              f"{len(errs):,} failed" if errs else "",
                                              f"{len(skipped):,} skipped" if skipped else "") if x)
                self.note(said, bad=bool(errs), tip="\n".join([*errs, *skipped]))
            elif added:
                self.note(f"{verb}ed {', '.join(added[:3])}" + (f" and {len(added) - 3:,} more" if len(added) > 3 else ""))
            self.reload(first=True)
        bg(watch, done)
        return True

    def pick_added(self, tab: str, key: str) -> bool:
        """Pick a file that was added alone, as a click does, unless another tab shows by now.

        While it is imported its pane has the progress. sync_selection() puts it on the wallpaper
        when it is ready.
        """
        if self.win is None or self.tab != tab:
            return False
        self.reload(first=True)                     # its tile
        tile = self.tiles[tab].get(key)
        if tile is None:
            return False
        if not self.in_text():
            tile.get_parent().grab_focus()
        self.pick(key, now=True)
        self.awaited = None if self.playable(TAB_KIND[tab], key) else key
        return False

    @staticmethod
    def new_in_drop_folders() -> list[str]:
        return [str(p) for p in L.new_files()]

    def scan_folders(self) -> None:
        bg(self.new_in_drop_folders,
           lambda files: self.note(f"The drop folders couldn't be read: {reason(files)}", bad=True) if not isinstance(files, list)
           else self.import_files(files) if files else self.note("Nothing new in the drop folders"))

    def retry(self, key: str) -> None:
        self.note("Importing it again…")
        self.import_again(self.ref(key))

    def import_again(self, *args: str) -> None:
        """Run `digitalis wall retry ID [FILE]` in the background.

        Without a timeout, because each step of an import has its own limit in the library.
        """
        def done(res) -> None:
            ok, said = res if isinstance(res, tuple) else (False, str(res))
            self.note("Imported" if ok else said, bad=not ok)
            self.reload(first=True)
        bg(lambda: run_dg("wall", "retry", *args, timeout=None), done)

    def locate(self, key: str) -> None:
        """Ask for the file of a clip or model that moved, and import it for the same entry."""
        dlg = Gtk.FileDialog(title="Locate the missing file", modal=True)
        word = self.ref(key)                        # now: another tab may show when a file is chosen

        def done(d, res) -> None:
            hypr_focus(take=True)
            try:
                f = d.open_finish(res)
            except GLib.Error:
                return
            if f and f.get_path():
                self.located(word, f.get_path())
        dlg.open(self.win, None, done)

    def located(self, word: str, path: str) -> None:
        self.note("Importing it from there…")
        self.import_again(word, path)

    def remove(self, key: str | None = None) -> None:
        """Take a clip, a model or a playlist out of view; it can be brought back for TRASH_MS.

        It is the picked one, or the tile `key`.

        There is no question, because UNDO in the foot and Ctrl+Z bring it back. If it was on the
        wallpaper, the last scene comes on.
        """
        if self.committing:
            return
        if self.tab == "reels":
            r = self.reel()
            if r is None:
                return
            table, sid, name = "reels", self.reel_sel, r["name"]
            playing = labels.state_item(self.st) == {"kind": "reel", "name": sid}
        else:
            sid = key or self.selected_key()
            if not sid or self.tab == "scenes":
                return
            kind = TAB_KIND[self.tab]
            e = self.entry(kind, sid)
            if e.get("builtin"):
                self.note(f"{e.get('name', sid)} is built in and can't be removed.", bad=True)
                return
            table, name = ("clips" if kind == "feed" else "models"), str(e.get("name") or sid)
            cur = labels.state_item(self.st)
            playing = cur.get("kind") == kind and cur.get("clip" if kind == "feed" else "model") == sid
        self.empty_trash()                          # only one can be brought back: delete an earlier one now
        picked = table == "reels" or sid == self.selected_key()
        if picked:
            self.drop_timers()
        elif self.commit_due:                       # another tile's: that one stays
            self.commit_now()
        f = self.win.get_focus()
        # The tile that the keys are on, or that the menu was opened on.
        at = next((i for i, c in enumerate(self.shown_tiles()) if c is f or c.get_child().key == key), None)
        self.trash = {"table": table, "id": sid, "ref": L.ref(self.lib, table, sid), "name": name,
                      "at": time.monotonic(), "timer": GLib.timeout_add(TRASH_MS, self._trash_due)}
        if table == "reels":
            self.reel_sel = None
        elif picked:
            self.mark(None)
            self.edit, self.edit_for = None, None
            self.unpicked = (self.tab, cur.get("clip" if kind == "feed" else "model")) if cur.get("kind") == kind else None
        was = self.applied() if playing and self.st["wall_on"] else None
        self.reload(first=True)
        if self.tab == "reels":
            self.inspect_reel()
            # Not on to the next playlist: Delete again would remove it.
            if f is not None and (f.get_root() is None or f is self.reel_list):
                self.tab_btns["reels"][0].grab_focus()
        elif at is not None and (kids := self.shown_tiles()):
            # On to the tile in its place, which isn't picked, so Delete does nothing.
            kids[min(at, len(kids) - 1)].grab_focus()
        self.offer_undo(f"Deleted the playlist {name}" if table == "reels" else f"Removed from the library: {name}")
        if picked:
            self.unpreview()
        if was is not None and not self.committing:     # it was on the wallpaper: the last scene, as in the CLI
            self.run_item({"kind": "scene", "scene": self.st["wall_scene"]}, was)

    def _trash_due(self) -> bool:
        if self.trash is not None:
            self.trash["timer"] = 0
        self.empty_trash()
        return False

    def empty_trash(self, wait: bool = False) -> None:
        """Delete what was removed (`digitalis wall remove` or `wall reel rm`, by its ref).

        wait=True while the window closes: the command is left to finish without it.
        """
        t, self.trash = self.trash, None
        if t is None:
            return
        if t.get("timer"):
            GLib.source_remove(t["timer"])
        args = ["wall", *(["reel", "rm"] if t["table"] == "reels" else ["remove"]), t["ref"]]
        if wait:
            try:
                subprocess.Popen([DG, *args], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                 start_new_session=True, env=_env.child_env())
            except OSError as e:
                print(f"manager: remove: {e}", file=sys.stderr)
            return
        bg(lambda: run_dg(*args), lambda res: (self.note(res[1], bad=True) if isinstance(res, tuple) and not res[0] else None,
                                                 self.reload(first=True) if self.win is not None else None))

    def offer_undo(self, text: str) -> None:
        """Write a note in the foot with UNDO beside it, for TRASH_MS."""
        self.note(text)
        self.note_until = self.undo_until = time.monotonic() + TRASH_MS / 1000
        self.show_keys()

    def untrash(self) -> bool:
        """Bring back what was removed last. Return whether there was anything.

        An entry or a playlist is still on the disk. An item taken out of a playlist goes back to
        its place, in the playlist as it is now.
        """
        if self.trash is not None and (self.reel_back is None or self.trash["at"] > self.reel_back_at):
            t, self.trash = self.trash, None
            if t.get("timer"):
                GLib.source_remove(t["timer"])
            if t["table"] == "reels":
                self.reel_sel = t["id"]
            self.undo_until, self.unpicked = 0.0, None
            self.reload(first=True)
            if self.tab == "reels":
                self.inspect_reel()
            self.note(f"{t['name']} is back")
            self.show_keys()
            return True
        if self.reel_back is not None:
            (rid, token, i, item), self.reel_back = self.reel_back, None
            self.undo_until = 0.0
            try:
                if L.edit_reel(rid, lambda r: r["items"].insert(i, item), token) is None:
                    raise ValueError("that playlist is gone")
            except (OSError, ValueError) as e:
                self.note(f"It couldn't be put back: {reason(e)}", bad=True)
                self.reload(first=True)
                return True
            self.reload(first=True)
            self.note("It's back in the playlist")
            self.show_keys()
            return True
        return False

    def rename_start(self, tile: str | None = None) -> None:
        """Put a field for a new name in the title's place, for what the pane shows or for a tile."""
        if tile is not None and self.edit_for != (self.tab, tile):
            if self.commit_due:
                self.commit_now()
            self.mark(tile)                         # its pane shows, but it doesn't become the wallpaper
            self.inspect(tile)
        if not self.edit_for or self.title_row_box is None or self.rename_back is not None:
            return
        tab, key = self.edit_for
        if tab == "scenes" or key is None:
            return
        # Name it by its token now: another may have its id when the new name is typed.
        if tab == "reels":
            old, word = (self.reel() or {}).get("name", ""), (self.reel() or {}).get("token", "")
        else:
            e = self.entry(TAB_KIND[tab], key)
            if e.get("builtin"):
                return
            old, word = e.get("name", key), self.ref(key)
        row = self.title_row_box
        clear(row)
        ent = Gtk.Entry(text=old, hexpand=True, max_length=L.NAME_MAX)
        ent.add_css_class("wm-entry")
        ent.add_css_class("wm-title-entry")
        ended, away = [], []                        # the name is dealt with; the keyboard went elsewhere

        def back() -> None:                         # the title again: Esc, or nothing changed
            ended.append(1)
            self.rename_back = None
            if tab == "reels":
                self.inspect_reel()
                if not away:
                    GLib.idle_add(self.focus_grid)
                return
            self.build_settings()
            if away:
                if tile is not None and not self.commit_due and not self.committing:
                    self.sync_selection()
            elif tile is None:
                GLib.idle_add(self.focus_grid)
            elif (named := self.tiles[tab].get(key)) is not None:       # the keys stay on it, the pick goes back
                named.get_parent().grab_focus()
                self.sync_selection()

        def commit(_ent=None, wait: bool = False) -> None:
            """Save the name. `wait` is for the window's end, after which no thread goes on."""
            if ended:
                return
            new, here = L.clean_name(ent.get_text()), self.rename_back is back      # or another title shows by now
            if not here:
                away.append(1)
            if not new or new == old:
                if here and not wait:
                    back()
                return
            ended.append(1)
            if here:
                self.rename_back = None
            if tab == "reels":
                self.save_reel(lambda r: r.update(name=new), token=word, rid=key)
                if self.tab == "reels":
                    self.inspect_reel()
            elif wait:
                self.win.set_visible(False)
                run_dg("wall", "rename", word, new, timeout=10)
            else:
                bg(lambda: run_dg("wall", "rename", word, new), lambda res: (
                    self.note(f"It's now called {res[1] or new}" if res[0] else res[1] or "The name didn't change.", bad=not res[0]), self.reload(first=True),
                    back() if self.edit_for == (tab, key) else None))       # not if another tile or tab is shown now

        def left() -> bool:
            """Save the name when the keyboard went to another pane, or the field went with its tab.

            Not for a control in this one, which commit() would make again under the pointer.
            """
            f = self.win.get_focus() if self.win is not None and self.win.is_active() else None
            if ent.get_root() is None or f is not None and not f.is_ancestor(self.side):
                away.append(1)
                commit()
            return False
        ent.connect("activate", commit)
        focus = Gtk.EventControllerFocus()
        focus.connect("leave", lambda *_: GLib.idle_add(left))
        ent.add_controller(focus)
        self.rename_back, self.rename_save = back, commit
        row.append(ent)
        ent.grab_focus()
