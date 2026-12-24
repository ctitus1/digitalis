"""The keyboard's lighting (`digitalis kbd`): its layers and its daemon, widgets/kbd/kbd.py."""
from __future__ import annotations

import contextlib
import json
import os
import signal
import sys
from pathlib import Path

from .base import REPO, RUN, number, usage, write_atomic
from .proc import all_of, running_pid, sh, signal_pids, signal_proc, start_daemon, tell
from .services import SERVICE
from .state import KBD_ALIASES, KBD_EFFECTS, kbd_layers, load_state, state_change

from common.protocol import BAR_KBD


def kbd_probe() -> dict:
    r = sh(sys.executable, str(REPO / "widgets" / "kbd" / "kbd.py"), "probe", capture=True)
    try:
        d = json.loads(r.stdout)
    except (ValueError, AttributeError):
        d = None
    return d if isinstance(d, dict) else {"device": None, "writable": False}


def cmd_kbd(args: list[str]) -> None:
    """Handle `digitalis kbd`: set the lighting, and start the daemon if needed.

    `stop` ends the daemon, and the keyboard keeps its last frame. MSI's own lighting comes back
    only with a power cycle.
    """
    want = KBD_ALIASES.get(args[0], args[0]) if args else "status"
    kbd = [sys.executable, str(REPO / "widgets" / "kbd" / "kbd.py")]
    if want in ("test", "bench", "probe"):
        os.execv(sys.executable, kbd + [want] + args[1:])
    layers_are = f"The layers are {', '.join(KBD_EFFECTS)}."
    # Someone who types `kbd flow music` means flow+music.
    if len(args) > 1 and want not in ("toggle", "brightness", "speed"):
        usage("kbd", layers_are)
    st = load_state()
    pid = running_pid("kbd")
    if want == "status":
        print(json.dumps({"effect": "+".join(kbd_layers(st["kbd"])) or "off" if st.get("kbd_on") else "stopped",
                          "layers": kbd_layers(st["kbd"]) if st.get("kbd_on") else [],
                          "running": bool(pid), "brightness": st.get("kbd_brightness", 100),
                          "speed": st.get("kbd_speed", 50), **kbd_probe()}))
        return
    if want in ("brightness", "speed"):
        if number(args, 1) is None or len(args) != 2:
            usage(f"kbd {want}")
        with state_change() as st:
            st[f"kbd_{want}"] = max(0, min(100, round(number(args, 1))))
        tell("kbd", signal.SIGUSR2)
        return
    if want == "stop":
        with state_change() as st:
            st["kbd_on"] = False
        signal_pids(all_of("kbd"), signal.SIGTERM)
        signal_proc("waybar", signal.SIGRTMIN + BAR_KBD)
        return
    with state_change() as st:
        if want == "toggle":
            layer = kbd_layers(args[1]) if len(args) == 2 else []
            if len(layer) != 1:
                usage("kbd toggle", layers_are)
            cur = kbd_layers(st["kbd"]) if st.get("kbd_on") else []
            layers = [n for n in cur if n != layer[0]] if layer[0] in cur else cur + layer
        elif want == "off":
            layers = []
        else:
            layers = kbd_layers(args[0])
            if not layers or any(KBD_ALIASES.get(n, n) not in KBD_EFFECTS for n in args[0].lower().split("+") if n):
                usage("kbd", layers_are)
        layers = [n for n in KBD_EFFECTS if n in layers]
        st["kbd"], st["kbd_on"] = "+".join(layers) or "off", True
        want = st["kbd"]
    signal_proc("waybar", signal.SIGRTMIN + BAR_KBD)
    if tell("kbd", signal.SIGUSR2):
        return
    probe = kbd_probe()
    there = probe.get("device") or kbd_present()
    if not probe.get("writable"):
        # Not set up yet, a step to do once. The choice is saved and starts once it is.
        print("digitalis: " + (f"Saved, but lighting this keyboard needs permission first.\n  \"{REPO / 'install' / 'keyboard.sh'}\" sets that up, once."
                               if there else "Saved, but there's no keyboard here that Digitalis can light.\n"
                               "  It knows MSI's 26-zone boards (USB 0db0:1605)."), file=sys.stderr)
        return
    kbd_run(want)


def kbd_run(layers: str) -> None:
    """Start the lighting's daemon with these layers, unless it runs."""
    start_daemon("kbd", sys.executable, str(REPO / SERVICE["kbd"].script), layers, log=RUN / "kbd.log")


def kbd_start() -> None:
    """Start the daemon with the saved layers, if the keyboard is there and may be written to."""
    if kbd_present() and kbd_probe().get("writable"):
        kbd_run(load_state(sure=True)["kbd"])
        signal_proc("waybar", signal.SIGRTMIN + BAR_KBD)     # the bar may have asked before it was up


# Vendor and product of the MSI MysticLight controller that widgets/kbd drives.
KBD_USB = ("0db0", "1605")


def kbd_present() -> bool:
    """Return whether the lighting's controller is on this machine. Reads sysfs, opens no device."""
    for d in Path("/sys/bus/usb/devices").glob("*"):
        try:
            if ((d / "idVendor").read_text().strip(), (d / "idProduct").read_text().strip()) == KBD_USB:
                return True
        except OSError:
            continue
    return False


# ───────────────────────────────────────────────────────────── start-up check
KBD_BOOT = RUN / "kbd-boot"


def kbd_boot(state: str) -> None:
    """Show the start-up check on the keyboard, through a file that its daemon reads (BootOverlay).

    `state` is the fraction filled so far, or "done" once the check's window closes, finished or
    skipped. The daemon ignores a file that is too old.
    """
    with contextlib.suppress(OSError):
        write_atomic(KBD_BOOT, state)
