# long, covers: widgets/bar/ templates/waybar-config.jsonc templates/waybar-style.css lib/digitalis/bar.py lib/digitalis/bar_modules.py widgets/common/tabs.py
"""The bar on its own Waybar: the room beside every hairline is the same, whatever is visible.

A figure that changes moves nothing. The battery shows what the charger does, as a picture and in
words. Do not disturb has a mark.
"""
import subprocess

from _bar import CONFIG, Bar, enter_bar
from _rig import Path, check, done, running, until

enter_bar(__file__, 90, CONFIG)
f = Path.home() / "digitalis" / CONFIG
f.write_text(f.read_text().replace('"interval": 20,\n    "states"', '"interval": 1,\n    "states"'))    # no power event reaches the box
b = Bar(llm="Qwen3", dgpu="off")
from common.panels import DND_MARK  # noqa: E402 - Bar puts widgets/ on the path
b.screen(2560, 1600, 1)
b.sound()


def words() -> dict[str, tuple[int, int, str]]:
    """The readouts on show by their label: (x, width, text)."""
    return {t.split()[0]: (x, w, t.replace("\u200b", "")) for x, w, t in b.texts() if t.split()}


def shows(text: str) -> bool:
    return bool(until(lambda: text in " ".join(t for *_, t in words().values()), 6))


def places() -> dict[str, tuple[int, int]]:
    return {k: v[:2] for k, v in words().items()}


def beside_the_rules() -> list[tuple[int, int]]:
    """For every hairline of the right side, the px without ink to its left and to its right."""
    raw = subprocess.run(["grim", "-t", "ppm", "-g", "0,0 2560x28", "-"], capture_output=True, check=True).stdout
    _magic, size, _depth, px = raw.split(b"\n", 3)
    w, h = map(int, size.split())
    ground = px[3 * 900:3 * 901]                     # bare bar, left of the readouts
    off = [[max(abs(px[3 * (y * w + x) + i] - ground[i]) for i in range(3)) for y in range(2, h - 2)] for x in range(1000, w)]
    rules = [i for i, col in enumerate(off) if min(col) > 12 and max(col) - min(col) < 6]

    def clear(i: int, step: int) -> int:
        n = 0
        while 0 <= (i := i + step) < len(off) and max(off[i]) <= 40:
            n += 1
        return n
    return [(clear(i, -1), clear(i, 1)) for i in rules][:12]


check("the readouts are there", until(lambda: {"CLAUDE", "LLM", "CPU", "BT", "NET", "KBD", "BAT"} <= set(words()), 8))
b.settled()
# The last hairline is the mode tab's. Its slanted cut takes a little more room.
even = lambda got: len(got) >= 4 and all(10 <= n <= 16 for left, right in got[1:-1] for n in (left, right)) and 10 <= got[-1][0] <= 16 and 18 <= got[-1][1] <= 22
check(f"every hairline has the same room on both sides: {beside_the_rules()}", even(beside_the_rules()))
was = places()
b.say(cpu=7, mem=9, temp=6, igpu=4, net=["4K", "7K"])
check("other figures, the same places", shows("CPU 7%") and shows("↓4K") and places() == was)
b.say(cpu=100)
shows("CPU 100%")
wide = places()
b.say(cpu=12)
check("a third figure takes its room, and keeps it for a while", shows("CPU 12%") and wide != was and places() == wide)
b.say(week=None, llm="", kbd=False)
until(lambda: not {"CLAUDE", "KBD"} & set(words()), 6)
b.settled()
check(f"nor with fewer of them: {[*words()][6:]} {beside_the_rules()}", even(beside_the_rules()))

alone = words()["BAT"]
check(f"on battery: {alone[2]}", alone[2] == "BAT 68% on battery")
for kernel, percent, said in (("Charging", 68, "charging"), ("Not charging", 80, "plugged in"), ("Full", 99, "plugged in, full")):
    b.power(kernel, percent)
    there, room = shows(f"BAT {percent}% {said}"), words()["BAT"][1] - alone[1]
    check(f"{kernel}: {words()['BAT'][2]}, {room} px for its mark", there and 9 <= room <= 13)
b.power("Discharging", 68)
check("unplugged: the mark goes", shows("BAT 68% on battery") and words()["BAT"][1] == alone[1])
bell = lambda: any(t.startswith(DND_MARK) for *_, t in b.texts())
mako = lambda *how: subprocess.run(["makoctl", "mode", *how], check=False, capture_output=True, text=True).stdout.split()
mako("-a", "dnd")
check("Do not disturb shows beside the time", until(bell, 3))
for pid in running("mako"):
    subprocess.run(["kill", str(pid)], check=False)
check("and says what a new mako does", until(lambda: running("mako") and bell() == ("dnd" in mako()), 8, 0.3))
mako("-r", "dnd")
check("and goes with it", until(lambda: not bell(), 5))
check(f"no trouble in the logs ({b.troubles()})", not b.troubles())
done()
