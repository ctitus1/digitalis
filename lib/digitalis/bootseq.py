"""The start-up check in a terminal (`digitalis bootseq`)."""
from __future__ import annotations

import contextlib
import os
import shutil
import signal
import sys
import threading
import time

from .base import STATE_DIR, hw, write_atomic
from .proc import tell
from .hypr import hypr_json
from .state import load_state
from .palette import load_palette, mode_name
from .gpu import dgpu_state
from .render import _rgb
from .kbd import kbd_boot
from .bar_modules import wb_ollama
from .wall_core import wall_lib

from common import binds, labels      # base puts widgets/ on sys.path


FIRST_KEYS = ((("Super",), "opens things"), (("Super", "F1"), "lists every key"), (("Super", "T"), "changes the colour"))
SKIP = "any key skips this"


def first_starts() -> bool:
    """Return whether this is one of the first three starts, which show three useful keys. Count it.

    The count has a file of its own, because state.json is replaced and put back for other reasons.
    """
    try:
        n = int((STATE_DIR / "boots").read_text())
    except (OSError, ValueError):
        n = 0
    if n < 3:
        with contextlib.suppress(OSError):
            write_atomic(STATE_DIR / "boots", f"{n + 1}\n")
    return n < 3


def first_keys() -> str:
    """Return the line with the three keys, as they are bound now. One without a key is left out."""
    live = binds.now()
    return " · ".join(f"{key} {does}" for caps, does in FIRST_KEYS if (key := live.text(*caps)))


def ready_line(lines: list[tuple[str, str, str]]) -> str:
    """Return the sentence for the result of the checks. Only CHECK needs a look.

    A sleeping graphics card or an idle Ollama is as it should be.
    """
    if not lines:                                    # the checks failed as a whole
        return "Ready, but nothing could be checked."
    look = [label for tag, label, _ in lines if tag == "!!"]
    if not look:
        return "Ready."
    if len(look) == 1:
        return f"Ready, but look at the {look[0]}."
    return f"Ready, but look at {({2: 'two', 3: 'three'}).get(len(look), len(look))} things: {', '.join(look)}."


def cmd_bootseq(_: list[str]) -> None:
    """Handle `digitalis bootseq`: draw a title, the system checks and a progress bar."""
    import select
    import termios
    import tty
    st = load_state()
    pal = load_palette()["mode"][st["mode"]]
    FILL, ON, FG, DIM, MUT, ACC, BRD, WARN = (_rgb(pal[k]) for k in (
        "primary_fill", "on_primary", "fg", "fg_dim", "muted", "primary_text", "border", "warn"))
    fg = lambda rgb: f"\x1b[38;2;{rgb[0]};{rgb[1]};{rgb[2]}m"
    bg = lambda rgb: f"\x1b[48;2;{rgb[0]};{rgb[1]};{rgb[2]}m"
    R0 = "\x1b[0m"
    out = sys.stdout
    cols, rows = shutil.get_terminal_size((160, 48))
    width = min(78, cols - 4)
    left = max(1, (cols - width) // 2)
    fd = sys.stdin.fileno() if sys.stdin.isatty() else None
    old = termios.tcgetattr(fd) if fd is not None else None
    if fd is not None:
        tty.setcbreak(fd)

    last = 1                                         # lowest row written: the shell's prompt goes below

    def at(y: int, text: str) -> None:
        nonlocal last
        last = max(last, y)
        out.write(f"\x1b[{y};{left}H{text}{R0}")

    def skipped(delay: float) -> bool:
        out.flush()
        if fd is None:
            time.sleep(delay)
            return False
        r, _, _ = select.select([fd], [], [], delay)
        if r:
            os.read(fd, 64)
            return True
        return False

    def bar(frac: float, n: int = 32) -> str:
        k = round(frac * n)
        return fg(ACC) + "▰" * k + fg(BRD) + "▱" * (n - k)

    keys = first_keys() if first_starts() else ""
    keys = keys if len(keys) <= width else ""
    kbd_done = False

    def kbd_bar(frac: float | None) -> None:
        nonlocal kbd_done
        if not kbd_done:
            kbd_boot("done" if frac is None else f"{frac:.3f}")
            kbd_done = frac is None

    # Run the checks while the title is typed. They take 0.1 to 0.6 s, and the terminal would be
    # blank meanwhile. Leave room for the most lines they give (8), unless they are ready at once.
    report: dict = {}
    checks = threading.Thread(target=lambda: report.setdefault("lines", boot_report()), daemon=True)
    checks.start()
    checks.join(0.03)
    try:
        out.write("\x1b[?25l\x1b[2J")
        kbd_bar(0.0)                                 # the keys go dark, to fill with the bar
        tell("kbd", signal.SIGUSR2)                  # wake it now, not at its next idle second
        most = len(report.get("lines", ())) or 8
        top = max(1, rows // 2 - (most + 9) // 2)

        if top + most + 11 > rows:                   # a low window: they would land on the last line
            keys = ""

        def foot(n: int) -> None:
            """Write how to skip this, and the first keys, below n checks."""
            if fd is not None:
                at(top + n + 9, fg(MUT) + SKIP.rjust(width))
            if keys:
                at(top + n + 11, fg(DIM) + keys)
        foot(most)
        # The header: a slanted tab, the mode on the right and a thin line under both.
        title = " ◢  D I G I T A L I S  "
        name, clock = mode_name(pal), f" · {time.strftime('%H:%M')}"     # named as on the bar's tab
        for i in range(1, len(title) + 1):
            at(top, f"{bg(FILL)}{fg(ON)}\x1b[1m{title[:i]}{R0}{fg(FILL)}")
            if skipped(0.012):
                return
        at(top, f"{bg(FILL)}{fg(ON)}\x1b[1m{title}{R0}{fg(FILL)}"
                f"\x1b[{top};{left + width - len(name + clock)}H{fg(ACC)}{name}{fg(MUT)}{clock}")
        checks.join()
        lines = report.get("lines") or []
        if len(lines) != most:                       # fewer lines than there was room for
            for y in (most + 9, most + 11):
                at(top + y, " " * width)
            foot(len(lines))
        at(top + 1, fg(BRD) + "─" * width)
        at(top + 3, fg(MUT) + "S Y S T E M   C H E C K")
        y = top + 5
        spin = "◜◝◞◟"
        for n, (tag, label, val) in enumerate(lines):
            status, scol = {"OK": ("OK", ACC), "ZZ": ("IDLE", MUT), "!!": ("CHECK", WARN)}.get(tag, (tag, DIM))
            for f in range(5):
                at(y, f"{fg(DIM)}{label:<22}{fg(MUT)}{spin[f % 4]}")
                at(top + len(lines) + 7, f"{bar((n + f / 5) / len(lines))}  {fg(MUT)}{int(100 * (n + f / 5) / len(lines)):>3}%")
                kbd_bar((n + f / 5) / len(lines))
                if skipped(0.022):
                    return
            room = width - 22 - 7                    # between the label and the status
            if len(val) > room:
                val = val[:max(0, room - 1)].rstrip() + "…"
            if label == "mode" and val.startswith(mode_name(pal)):      # the mode's name in its accent
                val = f"{fg(ACC)}{mode_name(pal)}{fg(FG)}{val[len(mode_name(pal)):]}"
            at(y, f"{fg(DIM)}{label:<22}{fg(FG)}{val}\x1b[{y};{left + width - 6}H{fg(scol)}{status:>6}")
            y += 1
        at(top + len(lines) + 7, f"{bar(1.0)}  {fg(ACC)}100%")
        kbd_bar(1.0)                                 # full while "Ready" shows
        at(top + len(lines) + 9, f"{fg(FG)}{ready_line(lines).ljust(width)}")
        skipped(6 if keys else 1.4)                  # the first starts: time to read the keys
    finally:
        kbd_bar(None)                                # the keyboard changes to its own lights
        out.write(f"\x1b[0m\x1b[{min(last, rows)};1H\n\x1b[?25h")
        out.flush()
        if fd is not None and old is not None:
            termios.tcsetattr(fd, termios.TCSADRAIN, old)


def boot_report() -> list[tuple[str, str, str]]:
    rep = []
    rep.append(("OK", "kernel", os.uname().release))
    try:
        mon = hypr_json("monitors")[0]
        rep.append(("OK", "screen", f"{mon['width']} × {mon['height']} · {mon['refreshRate']:.0f} Hz · {mon['name']}"))
    except Exception:  # noqa: BLE001
        rep.append(("!!", "screen", "no reading"))
    disp, dis = hw().display_gpu(), hw().discrete_gpu()
    if disp:
        rep.append(("OK", "GPU", hw().gpu_name(disp["pci"]) or disp["driver"] or "—"))
    if dis:
        s = dgpu_state()
        rep.append(({"suspended": "ASLEEP", "active": "AWAKE", "suspending": "…", "resuming": "…"}.get(s, "—"),
                    "discrete GPU", hw().gpu_name(dis["pci"]) or dis["driver"] or "—"))
    o = wb_ollama()
    if o["class"] != "none":                         # none: not installed
        rep.append(("—" if o["class"] == "down" else "OK", "Ollama",
                    {"down": "isn't answering", "idle": "idle"}.get(o["class"], f"loaded · {o.get('model') or '—'}")))
    try:
        import psutil
        rep.append(("OK", "memory", f"{psutil.virtual_memory().total / 2**30:.0f} GiB"))
        if b := hw().battery():
            rep.append(("OK" if b[0] > 20 or b[1] in ("Charging", "Full") else "!!", "battery", f"{b[0]}% · {labels.battery_word(b[1])}"))
    except Exception:
        pass
    st = load_state()
    try:                                             # for the name of a video or a model
        lib = wall_lib().load()
    except Exception:  # noqa: BLE001
        lib = None
    rep.append(("OK", "mode", f"{mode_name(load_palette()['mode'][st['mode']])} · wallpaper "
                              f"{labels.wall_name(st, lib) if st.get('wall_on', True) else 'off'}"))
    return rep
