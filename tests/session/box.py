"""What `tools/dev box` and `tools/dev try` do in the sealed session. `tools/dev --help` says how to use them.

    python3 tests/session/box.py '{"run": ["sh", "-c", "hyprctl clients"], "out": "/tmp/out"}'
    python3 tests/session/box.py '{"keys": ["super+t"], "own": true, "out": "/tmp/out"}'
"""
import contextlib
import json
import os
import re
import select
import shutil
import signal
import subprocess
import sys
from collections import Counter
from pathlib import Path

from _rig import MARK, OUT, PANEL, REPO, SAY, Keyboard, Session, enter, layout_codes, own_bar, save_modes, until

FIRST = 8.0                                 # s for a key to do something: an app starts slowly
STILL = 0.5                                 # s without another change, and it's done
APPS = 1.5                                  # the same after an app: a second window can follow
READS = 3.0                                 # s for a reading of the person's own to print something
MODS = {"shift": 1, "ctrl": 4, "alt": 8, "super": 64}                    # of Hyprland's modmask


def chord(combo: str) -> tuple[int, str]:
    """Return the modmask and the key of "super+shift+/", spelt as Keyboard.canon does."""
    *mods, key = Keyboard.split(combo)
    return sum(MODS.get(m, 0) for m in mods), Keyboard.canon(key)


def told(bind: dict) -> str:
    """Return what a bind does, in a line."""
    does = f"{bind['dispatcher']} {bind['arg']}".strip().removeprefix("exec ")
    return f"{bind['description']} ({does})" if bind.get("description") else does


def written(bind: dict) -> str:
    """Return a bind's keys as local.conf has them, for `unbind`."""
    mods = " ".join(name.upper() for name, bit in reversed(MODS.items()) if bind["modmask"] & bit)
    return f"{mods}, {bind['key'] or 'code:' + str(bind['keycode'])}"


def pressed(binds: list[dict], combo: str, submap: str) -> list[dict]:
    """Return the binds that a chord sets off."""
    mask, key = chord(combo)
    return [b for b in binds if b["modmask"] == mask and not b["mouse"]
            and (Keyboard.canon(b["key"]) == key if b["key"] else b["keycode"] and b["keycode"] - 8 == Keyboard.all_codes().get(key))
            and (b["submap"] == submap.removeprefix("default") or str(b.get("submap_universal")).lower() == "true")]


def twice(binds: list[dict]) -> list[str]:
    """Return a line for each chord of the person's that sets off something else as well.

    Digitalis has two binds on some chords on purpose, and adds two to a lock key of the person's (_lock_binds in modal.py).
    """
    by: dict[tuple, list[dict]] = {}
    args = [b["arg"] for b in binds] + [MARK, "digitalis:press"]
    first = args.index(MARK) + 1
    own = binds[first:args.index("digitalis:press", first)]      # guard.conf begins with that one
    for b in binds:
        if not b["mouse"] and not b.get("catch_all") and b["arg"] != "locking" and "/lockkeys.sh" not in b["arg"]:
            by.setdefault((b["submap"], b["modmask"], b["key"].lower(), b["keycode"], b["release"], b["longPress"]), []).append(b)
    return [f"{written(same[0])} is bound {len(same)} times: {'; '.join(map(told, same))}\n"
            f"  unbind = {written(same[0])}, above yours in local.conf, leaves only yours." for same in by.values() if len(same) > 1 and any(b in own for b in same)]


def look(s: Session, snap: bool = False) -> dict:
    """Return what a key can change. snap: the capture toolbar too, which comes and goes by itself as it starts."""
    clients = {c["address"]: c for c in s.json("clients") if c["mapped"]}
    try:
        state = json.loads((Path.home() / ".config/digitalis/state.json").read_text())
    except (OSError, ValueError):
        state = {}
    return {"windows": {a: (c["class"], c["title"]) for a, c in clients.items()}, "layers": Counter(x for x in s.cards() if snap or x != "digitalis-snap"),
            "layout": {a: (c["workspace"]["name"], c["floating"], c["fullscreen"], c["at"], c["size"]) for a, c in clients.items()},
            "workspace": [(m["activeWorkspace"]["name"], m["specialWorkspace"]["name"]) for m in s.json("monitors")],
            "focus": s.json("activewindow").get("address", ""), "state": state, "locked": s.locked(),
            "notices": subprocess.run(["makoctl", "list"], capture_output=True, text=True).stdout.count("Notification ")}


def changes(was: dict, now: dict) -> list[str]:
    """Return the differences of two looks in words."""
    out = []
    name = lambda one: one[0] + (f' "{one[1]}"' if one[1] and one[1] != one[0] else "")
    out += [f"opened {name(w)}" for a, w in now["windows"].items() if a not in was["windows"]]
    out += [f"closed {name(w)}" for a, w in was["windows"].items() if a not in now["windows"]]
    out += [f"showed {x}" for x in now["layers"] - was["layers"]] + [f"hid {x}" for x in was["layers"] - now["layers"] if x != "digitalis-osd"]
    out += [f"{k}: {was['state'].get(k)!r} -> {v!r}" for k, v in now["state"].items() if was["state"].get(k) != v]
    if now["workspace"] != was["workspace"]:
        out.append("went to workspace " + ", ".join(special or active for active, special in now["workspace"]))
    if now["notices"] > was["notices"]:
        out.append("showed a notification")
    if now["locked"] != was["locked"]:
        out.append("locked the screen" if now["locked"] else "unlocked the screen")
    both = now["windows"].keys() & was["windows"].keys()
    moved = [name(now["windows"][a]) for a in both if now["layout"][a] != was["layout"][a]]
    if not out:
        out += [f"moved or resized {x}" for x in moved]
        if not moved and now["focus"] != was["focus"]:
            out.append("focused " + (name(now["windows"][now["focus"]]) if now["focus"] in now["windows"] else "nothing"))
    return out


def reach(s: Session, binds: list[dict], word: str) -> str:
    """Have the keyboard press the key where the person's layout has it. Return why it can't be, or ""."""
    layout, variant = (s.json(f"getoption input:kb_{x}")["str"].replace("[[EMPTY]]", "").split(",")[0].strip() for x in ("layout", "variant"))
    named = [b for b in binds if b["key"]]
    if not named or len(named) < len(binds) or layout in ("", "us") and not variant:
        return ""
    key = Keyboard.split(word)[-1]
    codes = layout_codes(layout, variant)
    if codes and Keyboard.canon(key) not in codes:
        return f"nothing: the layout {layout} can't type that key without Shift or AltGr. It would be " + "; ".join(map(told, binds))
    s.keys.codes[key] = codes.get(Keyboard.canon(key), s.keys.codes[key])
    return ""


def silent(s: Session) -> list[str]:
    """Return a line for each reading of the person's own whose command fails or prints nothing."""
    out = []
    for name, module in own_bar().items():
        if not isinstance(command := module.get("exec"), str):
            continue
        p = subprocess.Popen(["sh", "-c", command], env=s.env(), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True)
        ready, _, _ = select.select([p.stdout], [], [], READS)
        line = p.stdout.readline().strip() if ready else ""
        with contextlib.suppress(ProcessLookupError):
            os.killpg(p.pid, signal.SIGKILL)
        if not line:
            error = " ".join(p.stderr.read().split())[:200]
            out.append(f"your reading {module.get('label') or name} shows nothing: " + (error or "its command printed nothing" + ("" if ready else f" in {READS:g} s")))
    return out


def press(s: Session, word: str) -> str:
    """Press one key, or type a word that is none. Return what came of it."""
    try:
        binds = pressed(s.json("binds"), word, s.submap())
    except KeyError:
        s.enter_keys([word])
        return "typed"
    snap = any(w in b["arg"] for b in binds for w in ("shot", "snap"))
    was = now = look(s, snap)
    held = s.submap()
    lost = [w for b in binds if b["dispatcher"] == "exec" and (w := program(b["arg"])) and not shutil.which(os.path.expanduser(w))]
    if why := reach(s, binds, word):
        return why
    s.enter_keys([word])
    s.keys.codes = Keyboard.all_codes()
    seconds = STILL if lost or not binds else FIRST
    until(lambda: look(s, snap) != was, seconds, 0.05)
    seen = look(s, snap)
    still = APPS if any(b["dispatcher"] == "exec" and not re.search(r"digitalis|/hypr/scripts/", b["arg"]) for b in binds) else STILL
    while seen != now:                                                   # until it stands still
        now = seen
        until(lambda now=now: look(s, snap) != now, still, 0.05)
        seen = look(s, snap)
    if got := changes(was, now):
        return "; ".join(got)
    if not binds:
        if "digitalis-menu" in s.cards():
            return "went to the menu"
        if held in ("default", "") and not was["windows"]:
            return "no shortcut, and no window to take it"
        return "no shortcut. What had the keyboard got it"
    return f"nothing changed in {seconds:g} s: " + "; ".join(map(told, binds)) + (f". There's no program {lost[0]} here" if lost else "")


def program(line: str) -> str:
    """Return the program that a command line starts, or "" if a shell has to say."""
    words = [w for w in line.split("] ")[-1].split() if "=" not in w]
    return words[0] if words and not set(words[0]) & set("$(`\"'") else ""


def unread(s: Session) -> list[str]:
    """Return what Hyprland can't read, each once. It repeats an error for every file on the way to it."""
    lines = [ln.rpartition("Config error in file ")[2] for ln in s.ask("configerrors").splitlines() if ln.strip()]
    return [ln.replace(f"{Path.home()}/", "~/", 1).replace(" at line ", ", line ", 1) for ln in dict.fromkeys(lines)]


def unsaid() -> list[str]:
    """Return what is wrong in local.conf that Hyprland doesn't say, such as a misspelt keyword."""
    from digitalis.local_conf import mistakes, place
    return [f"{place(m.file, m.line)}: {m.what}" for m in mistakes()]


def rendered() -> list[str]:
    """Return a line for each file that a template of the person's own was rendered to."""
    from digitalis.own import OWN, entries, expand
    home = f"{Path.home()}/"
    return [f"template {' + '.join(e.srcs)} -> {str(expand(e.out)).replace(home, '~/', 1)}{'' if expand(e.out).is_file() else ', which was NOT written'}"
            for e in entries()[0] if e.own or any((OWN / src).is_file() for src in e.srcs)]


def replaced() -> list[str]:
    """Return a line for each built-in shortcut that local.conf takes away: what it did, and what the keys do now."""
    from common import binds
    folder, known = Path.home() / "digitalis/config/hypr", {}
    binds.lines(folder / "hyprland.conf", known, 0)                      # for its variables
    built = [b for b in binds.lines(folder / "binds.conf", known) if b.flags is not None]
    mine = binds.lines(Path.home() / ".config/hypr/local.conf", known)
    gone = [b for u in mine if u.flags is None for b in built if (b.mask, b.key) == (u.mask, u.key)]
    now = {b.chord: b.does for b in mine if b.flags is not None}
    return [f"{b.written} was: {b.does}. Now: {now.get(b.chord, 'nothing')}" for b in dict.fromkeys(gone)]


def lit(s: Session) -> str:
    """Return what the open menu shows, and the row that Enter takes, or ""."""
    try:
        card = s.card() if "digitalis-menu" in s.cards() else {}
    except OSError:
        return ""
    if not card.get("open"):
        return ""
    asks = f"asks \"{' '.join(card['lead'].split())}\", " if card["lead"] else ""
    return f"{asks}{card['rows']} row{'' if card['rows'] == 1 else 's'}, " + (f"\"{card['selected']}\" is lit" if card["selected"] else "none is lit")


def attempt(s: Session, keys: list[str], errors: list[str]) -> int:
    """Say what is wrong with the configuration, press the keys and take a picture."""
    mine = [f"~/{Path(f).relative_to(Path.home())}" for f in (SAY / "own").read_text().splitlines()]
    print(f"own files: {', '.join(mine) or 'none'}")
    for line in (*rendered(), *replaced(), *(SAY / "apps").read_text().splitlines()):
        print(line)
    left_out = [ln.removeprefix("digitalis: ") for ln in (SAY / "render").read_text().splitlines()]
    wrong = left_out + errors + unsaid() + silent(s) + twice(s.json("binds"))
    print(*wrong, sep="\n", end="\n" if wrong else "")
    for word in keys:
        print("; ".join(filter(None, (f"{word}: {press(s, word)}", lit(s)))), flush=True)
    until(lambda: False, 0.3)                                            # the last animation
    subprocess.run(["grim", "-o", PANEL, str(OUT / "try.png")], check=False)
    if troubles := s.troubles():
        print(*troubles, sep="\n")
    return 1 if wrong or troubles else 0


def main() -> None:
    ask = json.loads(sys.argv[1])
    enter(__file__, ask.get("seconds", 90), own=ask.get("own", False), shown={Path(f): Path(there) for f, there in ask.get("shown", {}).items()},
          out=Path(ask["out"]), lang=ask.get("lang", ""))
    save_modes({} if ask.get("own") else ask.get("saved"))
    s = Session(ask.get("state"), screen=ask.get("screen", "1920x1080@1"), x11=ask.get("x11", False))
    errors = unread(s)
    sys.path[:0] = [str(REPO / "widgets"), str(REPO / "lib")]
    if "keys" in ask:
        until(lambda: not s.cards(), 2)              # the capture toolbar's, as it starts
        code = attempt(s, ask["keys"], errors)
    else:
        env = s.env() | {"BOX_SESSION": str(s.compositor.pid), **({"BOX_OWN": "1"} if ask.get("own") else {}), "OUT": str(OUT), "PATH": f"{os.environ['PATH']}:{Path.home()}/.local/bin"}
        code = subprocess.run(ask["run"], env=env, cwd=ask.get("cwd")).returncode
        if troubles := s.troubles():
            print(*troubles, sep="\n", file=sys.stderr)
    sys.stdout.flush()
    os._exit(code)


if __name__ == "__main__":
    main()
