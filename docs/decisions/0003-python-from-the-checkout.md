# 0003 Python from the checkout

Digitalis runs straight from its folder, with Ubuntu's Python and Ubuntu's Python packages. There is no build, no wheel and no `pip`.

_Decided 2026-12-10, the start-up measured 2026-12-21. Seen on Python 3.14 in Ubuntu 26.04._

## Context

The widgets need PyGObject and the GTK, layer-shell and session-lock libraries it was built against, which Ubuntu packages together.
Ubuntu's Python refuses `pip` outside a virtual environment. One of those would either borrow Ubuntu's PyGObject or compile its own on the computer, and gain nothing.

Most `digitalis` commands answer a key or a part of the bar, so what counts is how long Python takes to start.

- Python compiles the script it is given at each start, and caches only what it imports. When `bin/digitalis` held all the code (8,100 lines), a start by its path took 87 ms.
- As a package behind a script of a few lines it takes 24 ms, the median of 40.
- Each import costs: `typing` 1.5 ms, `shutil` 2 ms, `socket` 1 ms.

## Decision

- `~/.local/bin/digitalis` links to `bin/dg` in the checkout, which runs `bin/digitalis` from its bytecode cache. The code is the package `lib/digitalis`.
- `cli.COMMANDS` names each handler as text. Only the module of the command that runs is imported.
- What only some commands need is imported inside the function that needs it.
- Dependencies are lines in `install/packages.txt`, and `apt` installs them.
- For a word that a running widget only has to hear, `config/hypr/scripts/dg.sh` doesn't start Python at all.

## Consequences

- A saved file is in use at the next command. Programs that stay need a restart, which `tools/dev reload` gives them.
- An update can replace files under a running program. `whole.py` keeps the old modules if the new ones don't import.
- Moving or deleting the checkout breaks the desktop, because `~/.config` and `~/.local/bin` link into it.
- An import at the top of `base`, `proc`, `services` or `cli` slows every key. Measure with `python3 -X importtime bin/digitalis status`.
