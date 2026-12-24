"""Which GPU does what: what Hyprland opens, what apps and widgets see, and whether it sleeps."""
from __future__ import annotations

import os
import re
from pathlib import Path

from .base import CONF, CURRENT, hw, usage, write_atomic
from .proc import notify
from .state import DEFAULT_STATE, fragment_lock, load_state, state_change


def gpu_links() -> dict[str, Path]:
    """Make the links to the graphics cards in ~/.config/hypr/cards/, and return those that exist.

    igpu is the card that drives the built-in screen, or the one the firmware started on. dgpu is a
    second one. Card numbers change between starts, and AQ_DRM_DEVICES can't hold a by-path name,
    because that has colons. A link without a card is removed.
    """
    cards = CONF / "hypr" / "cards"
    out = {}
    for name, gpu in (("igpu", hw().display_gpu()), ("dgpu", hw().discrete_gpu())):
        link, target = cards / name, hw().by_path(gpu)
        try:
            if target is None:
                link.unlink(missing_ok=True)
                continue
            if not (link.is_symlink() and os.readlink(link) == str(target)):
                cards.mkdir(parents=True, exist_ok=True)
                tmp = cards / f".{name}.{os.getpid()}"
                tmp.unlink(missing_ok=True)
                tmp.symlink_to(target)
                tmp.replace(link)
            out[name] = link
        except OSError:
            pass
    return out


def write_gpu_conf(which: str) -> None:
    """Write current/gpu.conf: the cards that Hyprland opens at login, and what follows from that.

    which: "both" also opens the second card, so that a screen on its ports works. The card still
    sleeps while no screen is on it. "igpu" leaves those ports dark until the next login. The first
    card in the list draws the desktop.

    On a hybrid NVIDIA laptop it keeps GTK 4 apps off Vulkan and hardware cursors on:
    docs/decisions/0025-sleeping-graphics-card.md
    """
    links = gpu_links()
    text = "# DIGITALIS generated: which GPUs Hyprland opens (read once at login; `digitalis gpus`)\n"
    if "igpu" in links and "dgpu" in links:
        devs = [links["igpu"]] + ([links["dgpu"]] if which == "both" else [])
        disp, dis = hw().display_gpu(), hw().discrete_gpu()
        text += (f"# both = also drive the screens wired to the {hw().gpu_name(dis['pci']) or 'second GPU'} (it sleeps while none is on it);"
                 f" igpu = {hw().gpu_name(disp['pci']) or disp['pci']} only, those ports dark\n"
                 f"env = AQ_DRM_DEVICES,{':'.join(str(d) for d in devs)}\n")
    else:
        text += "# one GPU: Hyprland opens it by itself\n"
    if hw().hybrid_nvidia():
        text += ("# GTK 4 apps draw with GL: its Vulkan renderer loads NVIDIA's driver too, which wakes the card\n"
                 "env = GDK_DISABLE,vulkan\n")
        if which == "both" and "dgpu" in links:
            text += ("# the panel keeps its hardware cursor. Hyprland's auto (2) draws every screen's cursor itself as soon\n"
                     "# as an NVIDIA card is one of several it opens, the panel's on the other GPU too; then nothing ever\n"
                     "# replaced the pointer the login screen had left on the panel's cursor plane (aquamarine sets that\n"
                     "# plane only for a hardware cursor of Hyprland's), and it stayed on screen as a ghost. With an NVIDIA\n"
                     "# card Hyprland fills each screen's cursor from the CPU (cursor:use_cpu_buffer, auto), its NVIDIA path,\n"
                     "# and a screen that takes no hardware cursor still gets a drawn one\n"
                     "cursor:no_hardware_cursors = 0\n")
    write_atomic(CURRENT / "gpu.conf", text)
    write_app_egl()


# A folder with Mesa's EGL vendor file alone. It exists only on a hybrid NVIDIA laptop.
APP_EGL = CURRENT / "egl"
MESA_EGL = Path("/usr/share/glvnd/egl_vendor.d/50_mesa.json")


def write_app_egl() -> None:
    """Make or remove APP_EGL. Without it, app_gpu_env hides no driver."""
    link = APP_EGL / MESA_EGL.name
    if hw().hybrid_nvidia() and MESA_EGL.exists():
        APP_EGL.mkdir(parents=True, exist_ok=True)
        if not link.is_symlink():
            link.symlink_to(MESA_EGL)
    else:
        link.unlink(missing_ok=True)
        if APP_EGL.is_dir():
            APP_EGL.rmdir()


def app_gpu_env() -> dict[str, str]:
    """Return the variables that hide NVIDIA's drivers from the session's apps.

    With them, an app doesn't wake the card as it starts. Empty unless this is a hybrid NVIDIA
    laptop. Hiding EGL alone has no effect. EGL is limited by folder and not by file, because a snap
    adds its own folder to the list. Never set these with `env =` in gpu.conf: Hyprland itself needs
    NVIDIA's EGL for a screen on that card.
    docs/decisions/0025-sleeping-graphics-card.md
    """
    if not (APP_EGL / MESA_EGL.name).exists():
        return {}
    return {"__EGL_VENDOR_LIBRARY_DIRS": str(APP_EGL), "VK_LOADER_DRIVERS_DISABLE": "*nvidia*"}


def cmd_gpus(args: list[str]) -> None:
    st = load_state()
    if not args:
        print(st.get("gpus", DEFAULT_STATE["gpus"]))
        return
    if len(args) > 1 or args[0] not in ("igpu", "both"):
        usage("gpus")
    with state_change() as st:
        st["gpus"] = args[0]
    with fragment_lock():
        write_gpu_conf(load_state(sure=True)["gpus"])
    if not hw().discrete_gpu():
        print("Saved, but there's no second GPU here for it to change.")
        return
    names = [hw().gpu_name(g["pci"]) or g["vendor"] for g in (hw().display_gpu(), hw().discrete_gpu())]
    title, body = (("From your next login: one GPU", f"{names[0]} only.\nScreens on the {names[1]}'s own ports stay dark.")
                   if args[0] == "igpu" else ("From your next login: both GPUs", " and ".join(names)))
    notify(title, body, tag="digitalis-gpus", subject="Graphics")
    print(args[0], "(log out and back in to apply)")


# ───────────────────────────────────────────────────────────── wallpaper + console
# the kernel's driver -> the Vulkan drivers of Mesa for the same card
MESA_VK_ICD = {"i915": ("intel_icd", "intel_hasvk_icd"), "xe": ("intel_icd",), "amdgpu": ("radeon_icd",),
               "radeon": ("radeon_icd",), "nouveau": ("nouveau_icd",)}


def widget_env() -> dict:
    """Return the variables that a widget starts with, for its own drawing only.

    On a hybrid NVIDIA laptop they limit it to Mesa's drivers. Loading NVIDIA's keeps the second
    card awake, or delays the first frame until it is. WIDGET_ONLY in widgets/common/env.py keeps
    them from what a widget starts.
    docs/decisions/0025-sleeping-graphics-card.md
    """
    env = {"PYOPENGL_PLATFORM": "egl", "GDK_BACKEND": "wayland"}
    if not hw().hybrid_nvidia():
        return env
    icd_dir = Path("/usr/share/vulkan/icd.d")
    icds = [icd_dir / f"{n}.json" for n in MESA_VK_ICD.get(hw().display_gpu()["driver"], ())]
    icds = [str(f) for f in icds if f.exists()]
    if icds:
        env["VK_DRIVER_FILES"] = env["VK_ICD_FILENAMES"] = ":".join(icds)
    else:
        env["VK_LOADER_DRIVERS_DISABLE"] = "*nvidia*"
    egl = Path("/usr/share/glvnd/egl_vendor.d/50_mesa.json")
    if egl.exists():
        env["__EGL_VENDOR_LIBRARY_FILENAMES"] = str(egl)
    # The session keeps GTK 4 apps off Vulkan. A widget may use it, because it sees only Mesa's
    # driver. Set the session's value aside: child_env in widgets/common/env.py gives it to what
    # the widget starts.
    if "GDK_DISABLE" in os.environ:
        env["DIGITALIS_GDK_DISABLE"] = os.environ["GDK_DISABLE"]
        env["GDK_DISABLE"] = ",".join(f for f in re.split(r"[\s,:;]+", os.environ["GDK_DISABLE"]) if f and f != "vulkan")
    return env


# ───────────────────────────────────────────────────────────── waybar modules
def dgpu_state() -> str:
    """Return the second GPU's power state, such as "suspended", without waking it.

    Return "none" on a computer without one, and "unknown" if the state can't be read.
    """
    g = hw().discrete_gpu()
    return (hw().runtime_status(g) or "unknown") if g else "none"


_DGPU_READER = None


def dgpu_reader():
    """Return this process's reader of the second GPU, or None on a computer without one.

    widgets/common/dgpu.py asks nvidia-smi only while the card is awake, and seldom enough to let it
    sleep. One reader is kept, because it remembers its last answer.
    """
    global _DGPU_READER
    if _DGPU_READER is None:
        node = hw().pci_node(hw().discrete_gpu())
        if node is None:
            return None
        from common import dgpu
        _DGPU_READER = dgpu.Reader(node)
    return _DGPU_READER
