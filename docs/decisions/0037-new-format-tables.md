# 0037 New format tables when a screen comes or goes

Every widget ends GTK's subscription to Hyprland's dmabuf formats as it starts, and frees its hidden windows once it has many files open.

_Decided 2026-12-26. Seen on GTK 4.22.4, Mesa 26.2 and Hyprland 0.53.3._

## Context

When a real screen comes or goes, Hyprland sends every program a new table of the formats that it takes for dmabufs, as a file. Two things went wrong with it:

- **Crashes.** On the next table, GTK should unmap the old one. `linux_dmabuf_format_table` in GTK 4.22 passes `munmap` another pointer, to a small object of its own.
  The kernel refuses that, unless the object lies at the start of a memory page. Then the page is gone with all that is on it, and the program crashes.
  By chance that is one table in 256 for each program. Within 20 hours, a TV over Wi-Fi ended seven widgets, a terminal and a desktop portal.
- **Open files.** Mesa's Vulkan reads what is meant for a window only when that window draws. A hidden window keeps each table as an open file.
  After 14 hours the capture toolbar held 297 and the password prompt 258. A process may have 1024.

`GDK_DISABLE=dmabuf` doesn't help: GTK asks for the tables all the same.

## Decision

Both are in `widgets/common/env.py`, and `ours()` calls them for each widget.

- `no_format_tables()` destroys the Wayland object that the tables come on. GTK keeps the formats that it got at the start, which stay right for the same graphics card.
  No API gives that object, so it is found in GTK's own memory by what stands around it. If it isn't found, nothing is changed.
- `free_hidden_windows()` looks one second after a change of the screens. If the process has 150 files open or more, it unrealizes the windows that aren't shown, and the files go with them.

## Consequences

- Other GTK 4 programs, such as Ghostty and Files, can still crash. Only a new GTK helps those.
- The first opening after that is probably slower. On a busy computer, the launcher took 0.03 s longer and the overview 0.09 s (medians of nine). So it isn't done after each change, which adds about 4 files, but after some 25.
- Headless screens bring no new tables. `tests/session/_relay.py` stands between Hyprland and the widgets and sends them, for `tests/session/test_new_tables.py`.
  With six small GTK programs and 1,200 tables, all six crashed without the first step and none with it.

## Remove when

- `no_format_tables()`: Ubuntu has GTK 4.23.3 or newer, which unmaps the right pointer (GTK's merge request 10166). It does nothing there.
- `free_hidden_windows()`: Mesa closes the tables of a window that doesn't draw. To find out, return at once from it and run that test.
