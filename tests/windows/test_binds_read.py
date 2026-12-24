"""What tools/docs reads from binds.conf is what Hyprland makes of it."""
import sys
from collections import Counter

from nest import REPO, Nest, Unavailable

sys.path.insert(0, str(REPO / "tools/docs"))
import facts  # noqa: E402
from common import binds as named  # noqa: E402  (facts has put widgets/ on the path)


def chord(bind: dict) -> str:
    s = named.stroke({m for bit, m in named.MODS if bind["modmask"] & bit}, bind["key"])
    return "+".join([*s.mods, named.name(s.key).text])


try:
    with Nest(plugins=False) as n:
        binds = [b for b in n.ask("binds") if b["has_description"] and not b["submap"]]
except Unavailable as e:
    print(f"  skipped: {e}")
    sys.exit(0)
theirs = Counter((chord(b), facts.capital(b["description"]), "" if b["mouse"] else b["dispatcher"]) for b in binds)
ours = Counter((k.chord, k.action, "" if "drag" in k.chord else k.dispatcher) for k in facts.keys())
for what, extra in (("only Hyprland has", theirs - ours), ("only tools/docs has", ours - theirs)):
    for bind in extra:
        print(f"FAIL {what} {bind}")
print(f"{sum(ours.values())} shortcuts, {'the same in both' if ours == theirs else 'not the same'}")
sys.exit(ours != theirs)
