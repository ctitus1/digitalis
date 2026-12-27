"""The start-up check in a terminal (`digitalis bootseq`)."""
from __future__ import annotations

import contextlib
import os
import shutil
import signal
import sys
import threading
import time

from .base import STATE_DIR, WELCOME, hw, write_atomic
from .proc import notify, tell
from .hypr import hypr_json
from .state import load_state
from .palette import load_palette, mode_name
from .gpu import dgpu_state
from .render import _rgb
from .kbd import kbd_boot
from .bar_modules import wb_ollama
from .wall_core import wall_lib

from common import binds, labels      # base puts widgets/ on sys.path


FIRST_KEYS = ((("Super",), "opens an app"), (("Super", "F1"), "lists every key"), (("Super", "T"), "changes the colour"))
SKIP = "any key skips this"
KEYS_SHOWN = 3                                       # starts that show the first keys


def starts_before() -> int:
    """Return the count of starts without this one, up to KEYS_SHOWN. Then count this one.

    The count has a file of its own, because state.json is replaced and put back for other reasons.
    """
    try:
        n = int((STATE_DIR / "boots").read_text())
    except (OSError, ValueError):
        n = 0
    if n < KEYS_SHOWN:
        with contextlib.suppress(OSError):
            write_atomic(STATE_DIR / "boots", f"{n + 1}\n")
    return n


def welcome() -> None:
    """Show a card with where to begin. It stays until it's clicked or something opens (DisplayWatch.greeted).

    The very first start ends in an empty desktop, and who looked away has missed the line with the keys.
    """
    live = binds.now()
    lines = [f"{key}{does}" for caps, does in ((("Super",), ", the Windows key, opens apps by name"), (("Super", "F1"), " lists every key"))
             if (key := live.text(*caps))]
    number = notify("Where to begin", "\n".join([*lines, "DIGITALIS, at the left of the bar, is the menu", "Click this card to close it"]),
                    tag="digitalis-welcome", subject="Welcome", stays=True)
    if number:
        with contextlib.suppress(OSError):
            write_atomic(WELCOME, number)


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

    def look(mode: str) -> tuple:
        """Return a mode's name, as on the bar's tab, and its colours."""
        pal = load_palette()["mode"][mode]
        return mode_name(pal), *(_rgb(pal[k]) for k in ("primary_fill", "on_primary", "fg", "fg_dim", "muted", "primary_text", "border", "warn"))
    mode = load_state()["mode"]
    name, FILL, ON, FG, DIM, MUT, ACC, BRD, WARN = look(mode)
    fg = lambda rgb: f"\x1b[38;2;{rgb[0]};{rgb[1]};{rgb[2]}m"
    bg = lambda rgb: f"\x1b[48;2;{rgb[0]};{rgb[1]};{rgb[2]}m"
    R0 = "\x1b[0m"
    out = sys.stdout
    fd = sys.stdin.fileno() if sys.stdin.isatty() else None
    old = termios.tcgetattr(fd) if fd is not None else None
    if fd is not None:
        tty.setcbreak(fd)
    before = starts_before()
    keys = first_keys() if before < KEYS_SHOWN else ""
    title = " ◢  D I G I T A L I S  "
    clock = f" · {time.strftime('%H:%M')}"
    spin = "◜◝◞◟"
    # Run the checks while the title is typed. They take 0.1 to 0.6 s, and the terminal would be
    # blank meanwhile. Leave room for the most lines they give (8), unless they are ready at once.
    report: dict = {}
    checks = threading.Thread(target=lambda: report.setdefault("lines", boot_report()), daemon=True)
    checks.start()
    checks.join(0.03)
    lines: list | None = None                        # the checks, once the title is there
    most = len(report.get("lines", ())) or 8
    size, last = (0, 0), 1                           # last: the lowest row, with the prompt below

    def draw(typed: int = len(title), step: float = 0.0, ready: bool = False) -> None:
        """Draw everything as it is now: so much of the title, and so many of the checks.

        A terminal often gets its size just after it starts, and a window beside it changes it. So
        each picture is a whole one, for the size that there is.
        """
        nonlocal size, last
        new = shutil.get_terminal_size((160, 48))
        if new != size:
            out.write("\x1b[0m\x1b[2J")
            size, last = new, 1
        cols, rows = size
        width = max(8, min(78, cols - 4))
        left = max(1, (cols - width) // 2)
        n = most if lines is None else len(lines)
        top = max(1, rows // 2 - (n + 9) // 2)

        def at(y: int, text: str = "", right: str = "", wide: int = 0) -> None:
            """Write a row, and at its right edge a text of `wide` cells. A row below the window is left out."""
            nonlocal last
            if y > rows:
                return
            last = max(last, y)
            out.write(f"\x1b[{y};{left}H{text}{R0}" + (f"\x1b[{y};{left + width - wide}H{right}{R0}" if right else ""))

        at(top, f"{bg(FILL)}{fg(ON)}\x1b[1m{title[:typed]}{R0}{fg(FILL)}\ue0bc",
           f"{fg(ACC)}{name}{fg(MUT)}{clock}" if lines is not None and width > len(title + name + clock) + 1 else "", len(name + clock))
        if lines is not None:
            at(top + 1, fg(BRD) + "─" * width)
            at(top + 3, fg(MUT) + "S Y S T E M   C H E C K")
            for i, (tag, label, val) in enumerate(lines[:int(step) + 1]):
                if i == int(step):                   # being checked
                    at(top + 5 + i, f"{fg(DIM)}{label:<22}{fg(MUT)}{spin[int((step - i) * 5) % 4]}")
                    break
                status, scol = {"OK": ("OK", ACC), "ZZ": ("IDLE", MUT), "!!": ("CHECK", WARN)}.get(tag, (tag, DIM))
                room = max(0, width - 22 - 7)        # between the label and the status
                if len(val) > room:
                    val = val[:max(0, room - 1)].rstrip() + "…"
                if label == "mode" and val.startswith(name):                # the mode's name in its accent
                    val = f"{fg(ACC)}{name}{fg(FG)}{val[len(name):]}"
                at(top + 5 + i, f"{fg(DIM)}{label:<22}{fg(FG)}{val}", f"{fg(scol)}{status:>6}", 6)
            done = step / max(1, n)
            k = round(done * 32)
            at(top + n + 7, f"{fg(ACC)}{'▰' * k}{fg(BRD)}{'▱' * (32 - k)}  {fg(ACC if ready else MUT)}{int(100 * done):>3}%")
        if ready:
            at(top + n + 9, f"{fg(FG)}{ready_line(lines or []).ljust(width)}")
        elif fd is not None:
            at(top + n + 9, fg(MUT) + SKIP.rjust(width))
        if keys and len(keys) <= width and top + n + 11 <= rows:            # in a low window they would land on the last line
            at(top + n + 11, fg(DIM) + keys)
        out.flush()

    def skipped(delay: float) -> bool:
        if fd is None:
            time.sleep(delay)
            return False
        if select.select([fd], [], [], delay)[0]:
            os.read(fd, 64)
            return True
        return False

    try:
        out.write("\x1b[?25l")
        kbd_boot("0.000")                            # the keys go dark, to fill with the bar
        tell("kbd", signal.SIGUSR2)                  # wake it now, not at its next idle second
        for i in range(1, len(title) + 1):
            draw(typed=i)
            if skipped(0.012):
                return
        checks.join()
        lines = report.get("lines") or []
        if len(lines) != most:                       # fewer than there was room for: everything moves
            size = (0, 0)
        for i in range(5 * len(lines)):
            draw(step=i / 5)
            kbd_boot(f"{i / 5 / len(lines):.3f}")
            if skipped(0.022):
                return
        kbd_boot("1.000")                            # full while "Ready" shows
        end = time.monotonic() + (6 if keys else 1.4)       # the first starts: time to read the keys
        while time.monotonic() < end:
            if (st := load_state())["mode"] != mode:                    # changed meanwhile, as one of the keys shown does
                mode, lines, size = st["mode"], [*lines[:-1], mode_line(st)] if lines else [], (0, 0)
                name, FILL, ON, FG, DIM, MUT, ACC, BRD, WARN = look(mode)
            draw(step=len(lines), ready=True)
            if skipped(0.1):
                return
    finally:
        kbd_boot("done")                             # the keyboard changes to its own lights
        out.write(f"\x1b[0m\x1b[{min(last, max(1, size[1]))};1H\n\x1b[?25h")
        out.flush()
        if fd is not None and old is not None:
            termios.tcsetattr(fd, termios.TCSADRAIN, old)
        if not before:
            welcome()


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
    rep.append(mode_line(load_state()))
    return rep


def mode_line(st: dict) -> tuple[str, str, str]:
    try:                                             # for the name of a video or a model
        lib = wall_lib().load()
    except Exception:  # noqa: BLE001
        lib = None
    return ("OK", "mode", f"{mode_name(load_palette()['mode'][st['mode']])} · wallpaper "
                          f"{labels.wall_name(st, lib) if st.get('wall_on', True) else 'off'}")
