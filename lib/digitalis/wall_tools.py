"""`digitalis wall setup` and `wall bench`: faster video, and what the wallpaper costs."""
from __future__ import annotations

import contextlib
import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

from .base import RUN, Fail, hw, number, usage
from .proc import have, running_pid
from .state import load_state
from .gpu import dgpu_state
from .wall_core import wall_decoder, wall_lib, wall_reel_item, wall_sock

from common import labels      # base has put widgets/ on sys.path

# GStreamer's VA plugin alone, as Ubuntu splits it. Never plugins-bad: its nvcodec wakes
# the discrete GPU.
VA_PACKAGE = "gstreamer1.0-plugins-extra"


BENCH_MAX = 120                                # s: the wallpaper's own limit (widgets/wall/control.py)


def va_plugin() -> Path | None:
    """Return the path of GStreamer's VA plugin, or None if it isn't installed."""
    for d in ("/usr/lib/x86_64-linux-gnu/gstreamer-1.0", "/usr/lib/aarch64-linux-gnu/gstreamer-1.0",
              "/usr/lib64/gstreamer-1.0", "/usr/lib/gstreamer-1.0"):
        p = Path(d) / "libgstva.so"
        if p.exists():
            return p
    return None


def dgpu_watch(cmd: list[str], env: dict, timeout: float = 60) -> tuple[int, list[str]]:
    """Run a command and watch the discrete GPU's runtime_status, 20 times a second.

    Return the exit code (127 if it can't start) and the states seen, in order, without repeats.
    Blocks until a second after the command's end. The command is killed after `timeout` seconds.
    """
    node = hw().pci_node(hw().discrete_gpu())
    status = node / "power" / "runtime_status" if node else None
    seen: list[str] = []

    def sample():
        try:
            s = status.read_text().strip() if status else ""
        except OSError:
            s = ""
        if s and (not seen or seen[-1] != s):
            seen.append(s)
    sample()
    try:
        p = subprocess.Popen(cmd, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL)
    except OSError:
        return 127, seen
    end = time.monotonic() + timeout
    while p.poll() is None and time.monotonic() < end:
        sample()
        time.sleep(0.05)
    if p.poll() is None:
        p.kill()
    rc = p.wait()
    for _ in range(20):                    # a second more, because a wake shows late
        sample()
        time.sleep(0.05)
    return rc, seen


def wall_setup(args: list[str]) -> None:
    """Handle `digitalis wall setup`: install GStreamer's VA plugin, and check it once.

    With the plugin, a decoded video stays on the GPU. pkexec asks for the password. The check is
    whether a new scan of the plugins leaves the discrete GPU asleep, because other GStreamer
    programs scan once after each boot. `--check` repeats only that, and offers no installation.
    """
    if any(a not in ("--dry-run", "--yes", "--check") for a in args):
        usage("wall setup")
    dry, yes = "--dry-run" in args, "--yes" in args
    L = wall_lib()
    done_file = L.CACHE / "setup.json"
    try:
        done = json.loads(done_file.read_text())
    except (OSError, ValueError):
        done = {}
    plugin = va_plugin()
    if plugin is None and "--check" in args and not yes:
        print(f"{VA_PACKAGE} isn't installed, so there's nothing to check.\n  digitalis wall setup offers to install it.")
        return
    if plugin is None:
        cmd = ["pkexec", "apt-get", "install", "-y", "--no-install-recommends", VA_PACKAGE]
        print(f"With {VA_PACKAGE}, the wallpaper's videos are decoded on the graphics chip and stay there.")
        if dry:
            print("Would run\n  " + " ".join(cmd) + "\nNothing changed: this was a dry run.")
            return
        if not have("apt-get"):
            raise Fail(f"There's no apt-get here to install it with.\n  What's needed is GStreamer's VA plugin. Ubuntu calls the package {VA_PACKAGE}.")
        if not have("pkexec"):
            raise Fail(f"pkexec isn't installed, and it's what asks for your password.\n  sudo apt install {VA_PACKAGE} does the same.")
        if not yes:
            if not sys.stdin.isatty():
                raise Fail("This installs a package, and there's nobody here to ask.\n  Run it in a terminal, or add --yes.")
            try:
                said = input("Install it now? You'll be asked for your password. [y/N] ")
            except EOFError:
                said = ""
                print()
            if said.strip().lower() not in ("y", "yes"):
                print("Nothing changed.")
                return
        r = subprocess.run(cmd, stdin=subprocess.DEVNULL)
        if r.returncode != 0:
            raise Fail(f"{VA_PACKAGE} wasn't installed.\n  What apt said is above, unless the password was refused.")
        plugin = va_plugin()
        if plugin is None:
            raise Fail(f"{VA_PACKAGE} is installed, but the plugin isn't where GStreamer keeps its own.\n  dpkg -L {VA_PACKAGE} lists what came with it. Look for libgstva.so.")
        done.pop("va_check", None)
    else:
        print(f"GStreamer's VA plugin is there: {plugin}")
    # Scan the VA plugin with a registry of its own, as any other GStreamer program does once after
    # a boot. The scan opens every render node, and NVIDIA's must not wake from it.
    if "--check" in args or not done.get("va_check"):
        if dry:
            print("Would check that looking for video plugins doesn't wake the discrete GPU.")
        elif not have("gst-inspect-1.0"):
            print("digitalis: Whether this wakes the discrete GPU wasn't checked: gst-inspect-1.0 isn't installed.\n  sudo apt install gstreamer1.0-tools, then digitalis wall setup --check", file=sys.stderr)
        elif not hw().discrete_gpu():
            done["va_check"] = {"ok": True, "at": round(time.time()), "note": "no discrete GPU"}
            print("There's no discrete GPU for it to wake.")
        elif dgpu_state() != "suspended":
            print("digitalis: The discrete GPU isn't asleep now, so there's no telling whether this wakes it.\n"
                  "  Once it's asleep: digitalis wall setup --check", file=sys.stderr)
        else:
            reg = RUN / f"gst-check-{os.getpid()}.bin"
            env = dict(os.environ, GST_REGISTRY_1_0=str(reg), GST_REGISTRY_UPDATE="yes")
            rc, seen = dgpu_watch(["gst-inspect-1.0", "va"], env)
            reg.unlink(missing_ok=True)
            woke = any(s != "suspended" for s in seen)
            if woke or (rc == 0 and seen):             # a failed scan proves nothing: try again next time
                done["va_check"] = {"ok": not woke, "at": round(time.time()), "seen": seen, "rc": rc}
            if woke:
                print(f"digitalis: The discrete GPU woke while GStreamer looked for its plugins ({' → '.join(seen)}).\n"
                      "  Any other app that plays video may wake it the same way, once after each start.\n"
                      f"  sudo apt remove {VA_PACKAGE} takes the plugin away again.", file=sys.stderr)
            elif rc or not seen:
                print("digitalis: The check didn't finish, so whether this wakes the discrete GPU isn't known.\n"
                      "  digitalis wall setup --check", file=sys.stderr)
            else:
                print("The discrete GPU slept through it.")
        if not dry:
            with contextlib.suppress(OSError):
                L._write_json(done_file, done)
    if dry:
        print("Nothing changed: this was a dry run.")
        return
    ans = wall_sock({"status": True}, timeout=1.0) if running_pid("wall") else None
    be = (ans or {}).get("backend")
    if not be:
        try:
            known = json.loads((RUN / "wall-media.json").read_text())
            be = (known.get("active") or {}).get("backend")
        except (OSError, ValueError, AttributeError):
            be = None
    print(f"The last video was decoded by: {wall_decoder(be)}" if be else
          "No video has played yet. Once one has, digitalis wall status names its decoder.")


def wall_proc_tree(pid: int) -> list[int]:
    """Return pid and all processes under it. The decoder is below bwrap, setpriv and nice."""
    kids: dict[int, list[int]] = {}
    for st in Path("/proc").glob("[0-9]*/stat"):
        try:
            ppid = int(st.read_bytes().rsplit(b")", 1)[1].split()[1])
            kids.setdefault(ppid, []).append(int(st.parent.name))
        except (OSError, ValueError, IndexError):
            continue
    out, todo = [], [pid]
    while todo:
        p = todo.pop()
        out.append(p)
        todo += kids.get(p, [])
    return out


def wall_usage(pids: list[int]) -> dict:
    """Return what these processes have used, from /proc: CPU, memory and the GPU's engines.

    "cpu" is in seconds, "rss" in MiB, and "eng" in ns of busy time for each engine. Processes can
    share a GPU client, so each drm-client-id counts once.
    """
    cpu, rss, eng, clients = 0.0, 0.0, {}, set()
    tick = os.sysconf("SC_CLK_TCK")
    for pid in pids:
        try:
            f = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
            cpu += (int(f[11]) + int(f[12])) / tick
            for line in Path(f"/proc/{pid}/status").read_text().splitlines():
                if line.startswith("VmRSS:"):
                    rss += int(line.split()[1]) / 1024
        except (OSError, ValueError, IndexError):
            continue
        for fi in Path(f"/proc/{pid}/fdinfo").glob("*"):
            try:
                txt = fi.read_text()
            except OSError:
                continue
            if "drm-client-id" not in txt:
                continue
            kv = dict(line.split(":", 1) for line in txt.splitlines() if ":" in line)
            cid = (kv.get("drm-pdev", "").strip(), kv.get("drm-client-id", "").strip())
            if cid in clients:
                continue
            clients.add(cid)
            for k, v in kv.items():
                if k.startswith("drm-engine-") and not k.startswith("drm-engine-capacity"):
                    with contextlib.suppress(ValueError):
                        eng[k[11:]] = eng.get(k[11:], 0) + int(v.split()[0])
    return {"cpu": cpu, "rss": rss, "eng": eng}


def wall_bench(args: list[str]) -> None:
    """Handle `digitalis wall bench`: measure what each item costs, or what plays now.

    The wallpaper measures the GPU time of each pass itself and answers over its socket. The CPU,
    the memory and the GPU's engines come from wall_usage, for the wallpaper with its decoder.
    """
    secs, as_json = 20.0, False
    words = []
    it = iter(args)
    for a in it:
        if a == "--secs":
            v = number([next(it, "")])
            if v is None or not 2 <= v <= 600:
                usage("wall bench", "SECONDS is 2–600, though it stops at 120.")
            secs = v
        elif a == "--json":
            as_json = True
        elif a.startswith("--"):
            usage("wall bench")
        else:
            words.append(a)
    pid = running_pid("wall")
    if not pid:
        raise Fail(("The wallpaper isn't running." if load_state()["wall_on"] else "The wallpaper is off.") + "\n  digitalis wall on")
    L = wall_lib()
    lib = L.load()
    st = load_state()
    items = [wall_reel_item(w, lib, st) for w in words] or [None]
    rows = []
    # One connection for everything, because a preview ends with the connection that asked
    # for it.
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as c:
        c.settimeout(secs + 15)
        try:
            c.connect(str(RUN / "wall.sock"))
        except OSError:
            raise Fail(f"The wallpaper didn't answer.\n  digitalis wall restart\n  Log: {RUN / 'wall.log'}") from None
        rd = c.makefile("rb")

        def ask(req: dict) -> dict:
            """Send one request and return its answer. The socket answers each line in order."""
            c.sendall(json.dumps(req).encode() + b"\n")
            while True:
                try:
                    line = rd.readline()
                except TimeoutError:
                    raise Fail(f"The wallpaper stopped answering.\n  digitalis wall restart\n  Log: {RUN / 'wall.log'}") from None
                if not line:
                    raise Fail(f"The wallpaper closed the connection partway through.\n  digitalis wall restart\n  Log: {RUN / 'wall.log'}")
                with contextlib.suppress(ValueError):
                    ans = json.loads(line)
                    if isinstance(ans, dict):
                        return ans
        for item in items:
            name = labels.item_name(item, lib) if item else labels.wall_name(st, lib)
            if item:
                item.pop("dur", None)
                if why := ask({"preview": item}).get("error"):
                    rows.append({"item": name, "error": str(why)})
                    continue
                time.sleep(2.0)                       # until its decoder runs and its effects are compiled
            before = wall_usage(pids := wall_proc_tree(pid))
            t0 = time.monotonic()
            ans = ask({"bench": {"secs": secs}})
            dt = time.monotonic() - t0
            after = wall_usage(list(set(pids) | set(wall_proc_tree(pid))))
            # {"bench": {connector: {"label", "frames", "passes_ms", "gpu_ms", "draw_cpu_ms"}},
            #  "status": {...}}
            screens = ans.get("bench") if isinstance(ans.get("bench"), dict) else {}
            first = next(iter(screens.values()), {}) if screens else {}
            status = ans.get("status") if isinstance(ans.get("status"), dict) else {}
            eng = {k: (after["eng"].get(k, 0) - before["eng"].get(k, 0)) / (dt * 1e9) * 100 for k in after["eng"]}
            cost, at = labels.lookmeta().cost_of(first["gpu_ms"], first["size"]) if first.get("gpu_ms") and first.get("size") else ("", None)
            rows.append({"item": name, "passes": first.get("passes_ms", {}), "gpu_ms": first.get("gpu_ms"),
                         "cost": cost, "gpu_ms_1080p": round(at, 2) if at else None,
                         "draw_cpu_ms": first.get("draw_cpu_ms"), "frames": first.get("frames"),
                         "fps": round(first["frames"] / min(secs, BENCH_MAX), 1) if isinstance(first.get("frames"), (int, float)) else status.get("fps"),
                         "backend": status.get("backend", ""), "screens": list(screens),
                         "cpu_pct": round((after["cpu"] - before["cpu"]) / dt * 100, 1), "rss_mib": round(after["rss"]),
                         "engines_pct": {k: round(v, 1) for k, v in eng.items() if v > 0.05},
                         # For an item that can't play, something else was drawn and measured.
                         "error": ans.get("error") or status.get("error") or ""})
        if items != [None]:
            ask({"preview": None})
    if as_json:
        print(json.dumps(rows, indent=1))
        return
    for r in rows:
        if r["error"]:
            print(f"digitalis: {r['item']} couldn't be measured.\n  {r['error']}", file=sys.stderr)
            continue
        gpu = f"{r['gpu_ms']:.2f} ms" if isinstance(r["gpu_ms"], (int, float)) else "—"
        if r["cost"]:
            gpu += f", {r['cost']} ({r['gpu_ms_1080p']:.2f} ms at 1920 × 1080)"
        fps = f"{r['fps']:.0f} fps" if isinstance(r["fps"], (int, float)) else "—"
        eng = " · ".join(f"{k} {v}%" for k, v in r["engines_pct"].items())
        draw = f" · CPU drawing {r['draw_cpu_ms']:.2f} ms" if isinstance(r.get("draw_cpu_ms"), (int, float)) else ""
        print(f"{r['item']}\n  Per frame · GPU {gpu}{draw}\n  Frame rate · {fps}\n  CPU load {r['cpu_pct']}% · Memory {r['rss_mib']:,} MiB"
              + (f"\n  GPU engines · {eng}" if eng else "") + (f"\n  Video decoder · {wall_decoder(r['backend'])}" if r["backend"] else ""))
        passes = r["passes"]
        if isinstance(passes, dict) and passes:
            print("  " + " · ".join(f"{k} {v:.2f} ms" for k, v in passes.items() if isinstance(v, (int, float))))
