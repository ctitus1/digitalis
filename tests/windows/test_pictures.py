"""The overview's window pictures (widgets/overview/capture.py).

They run on a Hyprland of their own (nest.py). A picture that stays on the GPU equals the one read
back through shared memory. A buffer that Hyprland refuses costs only speed. No picture outlives its
batch. Takes about 4 s. Skipped where it can't run.
"""
import gc
import mmap
import os
import shutil
import struct
import sys
import weakref
from pathlib import Path

from nest import Nest, Unavailable

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "widgets" / "overview"))
import capture  # noqa: E402

FORMATS = (0x34325241, 0x34325258, 0x34324241, 0x34324258)


def pixels(p) -> bytes:
    """A picture's colours, row by row, without the byte that is no colour."""
    data = p.data if isinstance(p, capture.Picture) else mmap.mmap(p.fd, p.stride * p.height, prot=mmap.PROT_READ)
    at = 0 if isinstance(p, capture.Picture) else p.offset
    px = bytearray(b"".join(data[at + y * p.stride:at + y * p.stride + p.width * 4] for y in range(p.height)))
    px[3::4] = bytes(p.width * p.height)
    if not isinstance(p, capture.Picture):
        os.close(p.fd)
    return bytes(px)


def drawn_by_gtk(p) -> bytes:
    """A GPU picture's colours as pixels() gives them, but drawn on the GPU, as the overview shows it.

    For a GPU whose buffers are blank to the processor. The first call opens the nest's display.
    """
    import gi
    gi.require_version("Gdk", "4.0")
    gi.require_version("Gsk", "4.0")
    gi.require_version("Gtk", "4.0")
    gi.require_version("Graphene", "1.0")
    from gi.repository import Gdk, Graphene, Gsk, Gtk
    display = Gdk.Display.get_default() or Gdk.Display.open(os.environ["WAYLAND_DISPLAY"])
    b = Gdk.DmabufTextureBuilder(display=display, width=p.width, height=p.height, fourcc=p.fourcc, modifier=0, premultiplied=True, n_planes=1)
    b.set_fd(0, p.fd)
    b.set_stride(0, p.stride)
    b.set_offset(0, p.offset)
    picture, all_of_it = Gtk.Snapshot(), Graphene.Rect().init(0, 0, p.width, p.height)
    picture.append_color(Gdk.RGBA(0, 0, 0, 1), all_of_it)
    picture.append_texture(b.build(None, None), all_of_it)
    renderer = Gsk.GLRenderer()
    renderer.realize_for_display(display)
    try:
        down = Gdk.TextureDownloader.new(renderer.render_texture(picture.to_node(), all_of_it))
        down.set_format(Gdk.MemoryFormat.B8G8R8A8_PREMULTIPLIED if p.fourcc in (0x34325241, 0x34325258) else Gdk.MemoryFormat.R8G8B8A8_PREMULTIPLIED)
        data, stride = down.download_bytes()
        return pixels(capture.Picture(p.fourcc, p.width, p.height, stride, data.get_data(), p.flipped))
    finally:
        renderer.unrealize()
        os.close(p.fd)


def take(cap, addrs: list, **kw) -> dict:
    """{address: (the kind of picture, its size, its pixels)}"""
    got = {}
    cap.grab_many(addrs, lambda a, p: got.update({a: p}), **kw)
    read = drawn_by_gtk if cap.gpu and not cap.gpu.readable else pixels
    return {a: p and (type(p).__name__, (p.width, p.height), (read if isinstance(p, capture.GpuPicture) else pixels)(p)) for a, p in got.items()}


def test_ground() -> None:
    """A terminal's background is found if it left part of its window black, and only then."""
    w, h, pad, stride, bg = 60, 50, 64, 60 * 4 + 16, 0x11223344

    def of(drawn: tuple, colour: int = bg, fmt: int = capture.XRGB8888, flipped: bool = False) -> str | None:
        rows = [struct.pack(f"<{stride // 4}I", *(colour if x < drawn[0] and y < drawn[1] else 0xFF000000 for x in range(stride // 4)))
                for y in range(h)]
        fd = os.memfd_create("ground")
        os.write(fd, b"\1" * pad + b"".join(rows[::-1] if flipped else rows))
        try:
            return capture.ground(fd, fmt, w, h, stride, pad, flipped)
        finally:
            os.close(fd)
    assert of((w, h)) is None, "all drawn"
    assert of((30, h)) == of((w, 20)) == of((30, 20), flipped=True) == "#223344"
    assert of((30, h), fmt=capture.XBGR8888) == "#443322"
    assert of((30, h), 0xFF000000) is None, "a black terminal"
    assert of((30, h), 0xFFF0F0F0) is None, "its dark text would go"


def terminal(n: Nest, cap) -> None:
    """Ghostty gets wider on a hidden workspace, where 1.4 doesn't draw. Ubuntu's 1.3 does: then there is nothing to tell."""
    n.dispatch("workspace 5")
    n.run("ghostty", "--gtk-single-instance=false", "--config-default-files=false", "--background=#406080", "--background-opacity=0.5",
          "--window-decoration=none", "--window-padding-x=8", "--window-padding-y=8", "-e", "sleep", "60")

    def there() -> list:
        return [c for c in n.ask("clients") or [] if c["workspace"]["id"] == 5]
    assert n.wait(there, 20), n.tail()
    addr = there()[0]["address"]
    n.start("tests/windows/win.py")
    assert n.wait(lambda: len(there()) == 2, 20), n.tail()
    got = {}

    def ground(**kw) -> str | None:
        cap.grab_many([addr], lambda _a, p: got.update(p=p), terminals=[addr], **kw)
        if isinstance(got["p"], capture.GpuPicture):
            os.close(got["p"].fd)
        return got["p"].ground

    def drawn() -> bool:
        p = take(cap, [addr], plain=[addr])[addr]
        return p is not None and len(set(p[2][::997])) > 1 and ground() is None
    assert n.wait(drawn, 20), "the terminal never drew itself"
    # what ground() has to read comes where the processor can read it
    assert cap.gpu is None or cap.gpu.readable or isinstance(got["p"], capture.Picture), got["p"]
    was = take(cap, [addr], plain=[addr])[addr][1]
    n.dispatch(f"movetoworkspacesilent 6,address:{addr}")

    def redrawn() -> bool:                                    # at the new size, to its last pixel
        _kind, size, px = take(cap, [addr], plain=[addr])[addr]
        return size[0] > was[0] and px[8:11] == px[-12:-9] != bytes(3)
    if n.wait(redrawn, 1):
        assert ground() is None
        return
    assert ground(), "nothing tells that half of the window isn't drawn"
    _kind, (w, h), px = take(cap, [addr], plain=[addr])[addr]
    line = px[2 * w * 4:3 * w * 4]
    assert ground() == ground(plain=[addr]) == "#" + line[8:11][::-1].hex() and not any(line[-80:]), (w, h, line[8:11], line[-80:])


def fds() -> int:
    return len(os.listdir("/proc/self/fd"))


def main() -> None:
    with Nest("animations:enabled = false\n") as n:
        n.screen("A", "1280x800@60,0x0,1.25")
        for i in range(2):
            n.start("tests/windows/win.py")
            assert n.wait(lambda i=i: len(n.ask("clients") or []) > i, 20), n.tail()
        for k in ("WAYLAND_DISPLAY", "XDG_RUNTIME_DIR"):
            os.environ[k] = n.env[k]
        addrs = [c["address"] for c in n.ask("clients")]
        cap = capture.Capture(FORMATS)

        def same() -> bool:                                   # once both have drawn themselves and rest
            was = take(cap, addrs, plain=addrs)
            return was == take(cap, addrs, plain=addrs) and all(len(set(p[2])) > 2 for p in was.values())
        assert n.wait(same, 20), "the windows never came to rest"
        read = take(cap, addrs, plain=addrs)
        assert {p[0] for p in read.values()} == {"Picture"}

        if cap.gpu is not None:                               # none: a driver that has no linear buffers
            kept = take(cap, addrs)
            assert {p[0] for p in kept.values()} == {"GpuPicture"}, kept.keys()
            assert all(kept[a][1:] == read[a][1:] for a in addrs), "another picture than through shared memory"
            open_, ids = fds(), cap.next
            for _ in range(5):
                take(cap, addrs)
            assert fds() == open_ and cap.next <= ids + 4, (open_, fds(), ids, cap.next)

            # what it can't take: the picture comes all the same, and it isn't asked again
            real = cap.gpu.buffer
            # Plain memory, not a stride that is too short: a virtual machine's GPU ignores the stride.
            cap.gpu.buffer = lambda _fourcc, w, h: (os.memfd_create("no-dmabuf"), w * 4, 0)
            assert take(cap, addrs) == read and not cap.gpu_formats
            assert fds() == open_
            cap.gpu_formats = frozenset(FORMATS)

            def none(*_a):
                raise OSError("no room")
            cap.gpu.buffer = none
            assert take(cap, addrs) == read
            cap.gpu.buffer = real

        # a window that has closed gets no picture and costs the others none
        got = take(cap, ["0xdead", *addrs])
        assert got["0xdead"] is None and all(got[a][1:] == read[a][1:] for a in addrs)

        # nothing in the batch holds on to a picture (16 MB for a full screen) until Python looks
        # for cycles
        class Held:
            pass
        gc.disable()
        held = Held()
        gone = weakref.ref(held)
        cap.grab_many(addrs, lambda _a, p, _h=held: os.close(p.fd) if isinstance(p, capture.GpuPicture) else None)
        del held
        assert gone() is None, "a finished batch still holds its caller"
        gc.enable()
        if shutil.which("ghostty"):
            terminal(n, cap)
        cap.close()


if __name__ == "__main__":
    test_ground()
    try:
        main()
    except Unavailable as e:
        print(f"skipped: {e}")
        sys.exit(0)
    print("ok")
