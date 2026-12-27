"""Pictures of windows for the overview, through Hyprland's protocol for window sharing.

With hyprland_toplevel_export_v1, Hyprland draws a window into a buffer that the client hands over.
The window can be covered or on another workspace; it then looks as it last drew itself.

If the caller can show one, the buffer is GPU memory (Gpu). Otherwise Hyprland reads the window back
into shared memory and draws nothing meanwhile, so those windows go one at a time.
Why: docs/decisions/0029-window-pictures.md

    cap = Capture(formats)                 # one connection; use it from one thread
    cap.grab_many(addresses, on_picture)   # on_picture(address, Picture | GpuPicture | None)
"""
from __future__ import annotations

import ctypes
import mmap
import os
import select
import struct
import sys
import time
from typing import NamedTuple

from common.wayland import Client

# wl_shm formats, named for little-endian words: ARGB8888 is B, G, R, A in memory.
ARGB8888, XRGB8888 = 0, 1
ABGR8888, XBGR8888 = 0x34324241, 0x34324258
BARE = 16                 # black px in a line from which on it counts as not drawn
DIM = 0x60                # the brightest ground(): a brighter one hides dark text


class Picture(NamedTuple):
    fmt: int
    width: int
    height: int
    stride: int
    data: object             # bytes, or what grab_many's wrap returned
    flipped: bool            # rows run from the bottom up (y_invert)
    ground: str | None = None    # see ground()


class GpuPicture(NamedTuple):
    fourcc: int
    width: int
    height: int
    stride: int
    offset: int
    # A linear dmabuf with the finished picture. Whoever receives it closes it.
    fd: int
    flipped: bool
    ground: str | None = None


def ground(fd: int, fmt: int, w: int, h: int, stride: int, offset: int, flipped: bool) -> str | None:
    """Return a terminal's background as #rrggbb if it hasn't drawn its whole window, or None.

    What it hasn't drawn is black in the picture. The row and the column just inside the top left
    corner tell: a terminal has its padding there.
    """
    if w < 8 or h < 8:
        return None
    with mmap.mmap(fd, offset + stride * h, prot=mmap.PROT_READ) as m:
        top = offset + (h - 3 if flipped else 2) * stride
        row = struct.unpack(f"<{w}I", m[top:top + 4 * w])
        column = [struct.unpack_from("<I", m, offset + y * stride + 8)[0] for y in range(h)]
    corner = row[2] & 0xFFFFFF
    if not 0 < max(corner.to_bytes(3)) <= DIM or not any(sum(not v & 0xFFFFFF for v in line) >= BARE for line in (row, column)):
        return None
    if fmt in (ABGR8888, XBGR8888):
        corner = int.from_bytes(corner.to_bytes(3, "little"))
    return f"#{corner:06x}"


class Gpu:
    """Makes linear buffers on the GPU that Hyprland draws with, through Mesa's libgbm.

    Every Mesa driver can draw into a linear buffer, and every other one can read it.
    """
    RENDERING, LINEAR = 1 << 2, 1 << 4                               # GBM_BO_USE_*

    def __init__(self, device: int) -> None:
        """Open the DRM device (dev_t) that Hyprland's dmabuf feedback names.

        Raise OSError if it gives no buffers.
        """
        major, minor = os.major(device), os.minor(device)
        dev = os.path.realpath(f"/sys/dev/char/{major}:{minor}/device")
        driver = os.path.basename(os.path.realpath(f"{dev}/driver"))
        # A virtual machine's GPU draws in the host's memory. The buffer can be shown, but mapped here it's blank.
        self.readable = driver != "virtio-pci"
        if driver.startswith("nvidia"):
            raise OSError("NVIDIA's driver can't draw into a linear buffer")
        try:
            node = next(n for n in sorted(os.listdir(f"{dev}/drm")) if n.startswith("renderD"))
        except StopIteration:
            raise OSError(f"no render node for {major}:{minor}") from None
        g = self.lib = ctypes.CDLL("libgbm.so.1")
        ptr, u32 = ctypes.c_void_p, ctypes.c_uint32
        g.gbm_create_device.restype = g.gbm_bo_create.restype = ptr
        g.gbm_create_device.argtypes = [ctypes.c_int]
        g.gbm_bo_create.argtypes = [ptr, u32, u32, u32, u32]
        g.gbm_bo_get_stride.restype = g.gbm_bo_get_offset.restype = u32
        g.gbm_bo_get_offset.argtypes = [ptr, ctypes.c_int]
        for f in (g.gbm_bo_get_fd, g.gbm_bo_get_stride, g.gbm_bo_destroy, g.gbm_device_destroy):
            f.argtypes = [ptr]
        g.gbm_bo_destroy.restype = g.gbm_device_destroy.restype = None
        self.fd = os.open(f"/dev/dri/{node}", os.O_RDWR | os.O_CLOEXEC)
        self.dev = g.gbm_create_device(self.fd)
        if not self.dev:
            os.close(self.fd)
            raise OSError(f"no buffers from {node}")

    def buffer(self, fourcc: int, w: int, h: int) -> tuple[int, int, int]:
        """Make a buffer and return (fd, stride, offset). It lives until the fd is closed."""
        bo = self.lib.gbm_bo_create(self.dev, w, h, fourcc, self.RENDERING | self.LINEAR)
        if not bo:
            raise OSError(f"no buffer of {w} x {h}")
        try:
            fd = self.lib.gbm_bo_get_fd(bo)
            if fd < 0:
                raise OSError("a buffer that can't be shared")
            return fd, self.lib.gbm_bo_get_stride(bo), self.lib.gbm_bo_get_offset(bo, 0)
        finally:
            self.lib.gbm_bo_destroy(bo)

    def close(self) -> None:
        self.lib.gbm_device_destroy(self.dev)
        os.close(self.fd)


class Capture(Client):
    def __init__(self, gpu_formats=(), timeout: float = 2.0) -> None:
        """Connect to the compositor.

        Args:
            gpu_formats: The DRM formats that the caller can show from a linear dmabuf. Without any,
                pictures come in shared memory.
        """
        super().__init__(timeout)
        self.dead: Exception | None = None  # broke mid-batch; grab_many raises it at the end
        if "hyprland_toplevel_export_manager_v1" not in self.globals or "wl_shm" not in self.globals:
            raise OSError("the compositor offers no toplevel export")
        self.shm = self.bind("wl_shm", 1)
        self.export = self.bind("hyprland_toplevel_export_manager_v1", 1)
        self.gpu: Gpu | None = None
        self.gpu_formats = frozenset(gpu_formats)
        if self.gpu_formats and self.globals.get("zwp_linux_dmabuf_v1", (0, 0))[1] >= 4:
            self.dmabuf = self.bind("zwp_linux_dmabuf_v1", 4)
            try:
                self.gpu = Gpu(self._main_device())
            except (OSError, AttributeError) as e:                   # AttributeError: libgbm lacks a function
                print(f"overview: pictures through shared memory: {e}", file=sys.stderr, flush=True)

    def _main_device(self) -> int:
        """Return the device (dev_t) that Hyprland draws with, as its dmabuf feedback names it."""
        got = []
        fb = self.new(lambda op, p: got.append(struct.unpack_from("<Q", p, 4)[0]) if op == 2 else None)
        self.send(self.dmabuf, 2, struct.pack("<I", fb))           # get_default_feedback
        self.roundtrip()
        self.send(fb, 0)
        if not got:
            raise OSError("Hyprland names no device")
        return got[0]

    def close(self) -> None:
        if self.gpu:
            self.gpu.close()
            self.gpu = None
        super().close()

    # capture ----------------------------------------------------------------
    def _quiet(self, obj: int, op: int) -> None:
        """Send a destroy request. If the connection is broken, keep the error in `dead`.

        The rest of the batch is then still finished, which closes the memory of each buffer.
        """
        if self.dead is None:
            try:
                self.send(obj, op)
            except OSError as e:
                self.dead = e

    def grab_many(self, addresses: list, on_picture, timeout: float = 3.0, wrap=None, plain=(), terminals=(), drawn=None) -> None:
        """Take pictures of several windows. A window without one after `timeout` seconds gets None.

        Raise OSError if the connection broke. Open a new one then.

        Args:
            on_picture: Called with (address, GpuPicture | Picture | None) for each, in any order.
            wrap: Makes Picture.data from (fd, size), whose fd is closed when it returns.
            plain, terminals: Addresses to take through shared memory, and those that get a `ground`.
            drawn: Called once, as Hyprland says that the first is drawn. The GPU can still be at it.
        """
        self.dead = None
        _Batch(self, on_picture, timeout, wrap, plain, terminals, drawn).run(addresses)
        if self.dead is not None:
            raise self.dead


class _Job:
    """One window of a batch: its frame, and the buffer that it is drawn into."""
    def __init__(self, addr, again: bool) -> None:
        self.addr, self.again = addr, again    # again: the GPU buffer failed, so use shared memory
        self.shm: tuple | None = None          # what Hyprland asks for: (format, w, h, stride)
        self.dma: tuple | None = None          # the same for a dmabuf: (fourcc, w, h)
        self.gpu: tuple | None = None          # the GPU buffer: (fourcc, w, h, stride, offset)
        self.flags, self.fd = 0, -1
        self.frame = self.buf = self.pool = self.params = 0        # object ids
        self.over = False


class _Batch:
    """The windows of one grab_many() call.

    Nothing refers back to the batch once it is over. Its pictures then go as soon as the caller
    drops them, not when the garbage collector next looks for cycles.
    """

    def __init__(self, cap: Capture, on_picture, timeout: float, wrap, plain, terminals, drawn=None) -> None:
        self.cap, self.on_picture, self.wrap, self.plain = cap, on_picture, wrap, plain
        self.terminals, self.drawn = terminals, drawn
        self.end = time.monotonic() + timeout
        self.jobs: list[_Job] = []
        self.queue: list[_Job] = []            # waiting for shared memory
        self.busy: _Job | None = None          # being drawn into shared memory

    def left(self) -> float:
        return self.end - time.monotonic()

    def run(self, addresses: list) -> None:
        cap = self.cap
        try:
            for a in addresses:
                self.start(a)
            while any(not j.over for j in self.jobs):
                # A window that never answers costs its picture, not the connection.
                if not cap.dispatch(self.left()):
                    break
        finally:
            self.queue.clear()
            for j in list(self.jobs):
                self.finish(j, False)

    def start(self, addr, again: bool = False) -> None:
        cap, j = self.cap, _Job(addr, again)
        j.frame = cap.new(lambda op, p: self.on_frame(j, op, p))
        self.jobs.append(j)
        handle = (int(addr, 16) if isinstance(addr, str) else addr) & 0xFFFFFFFF
        cap.send(cap.export, 0, struct.pack("<IiI", j.frame, 0, handle))

    def on_frame(self, j: _Job, op: int, p: bytes) -> None:
        if op == 0 and j.shm is None:                                 # buffer
            j.shm = struct.unpack_from("<IIII", p)
        elif op == 5:                                                 # linux_dmabuf
            j.dma = struct.unpack_from("<III", p)
        elif op == 6 and not self.on_gpu(j):                          # buffer_done: give it a buffer
            # A window that is just mapping can be 0 x 0, and one squeezed below nothing has a
            # negative size, read here as unsigned. A pool of that size is a protocol error, which
            # would end the connection and with it every picture of the batch.
            if not j.shm or j.shm[0] not in (ARGB8888, XRGB8888, ABGR8888, XBGR8888) or not 0 < j.shm[1] < 1 << 15 or not 0 < j.shm[2] < 1 << 15:
                self.finish(j, False)
            else:
                self.queue.append(j)
                self.next_shm()
        elif op == 2:                                                 # flags
            j.flags = struct.unpack_from("<I", p)[0]
        elif op == 3:                                                 # ready
            if self.drawn is not None:
                self.drawn()
                self.drawn = None
            self.finish(j, True)
        elif op == 4 and j.gpu and not j.over and self.cap.dead is None:      # failed
            # The window closed, or the GPU buffer was no good. Shared memory will tell which.
            j.over = True
            self.drop(j)
            self.start(j.addr, again=True)
        elif op == 4:
            self.finish(j, False)

    # on the GPU -------------------------------------------------------------
    def on_gpu(self, j: _Job) -> bool:
        """Offer the window a buffer on the GPU. Return False if it can't have one."""
        cap = self.cap
        fourcc, w, h = j.dma or (0, 0, 0)
        if cap.gpu is not None and not cap.gpu.readable and j.addr in self.terminals:      # ground() has to read it
            return False
        if cap.gpu is None or fourcc not in cap.gpu_formats or j.again or j.addr in self.plain or not 0 < w < 1 << 15 or not 0 < h < 1 << 15:
            return False
        try:
            j.fd, stride, offset = cap.gpu.buffer(fourcc, w, h)
        except OSError:
            return False
        j.gpu = (fourcc, w, h, stride, offset)
        # Not create_immed: with that, a buffer that Hyprland can't take ends the connection.
        j.params = cap.new(lambda op, p: self.on_params(j, op, p))
        cap.send(cap.dmabuf, 1, struct.pack("<I", j.params))         # create_params
        cap.send(j.params, 1, struct.pack("<IIIII", 0, offset, stride, 0, 0), (j.fd,))
        cap.send(j.params, 2, struct.pack("<iiII", w, h, fourcc, 0))
        return True

    def on_params(self, j: _Job, op: int, p: bytes) -> None:
        if j.over:                                                    # too late: destroy the buffer
            if op == 0:
                self.cap._quiet(struct.unpack_from("<I", p)[0], 0)
        elif op == 0:                                                 # created(wl_buffer)
            j.buf = struct.unpack_from("<I", p)[0]
            self.copy(j)
        else:                                                         # failed: no more GPU buffers
            self.no_gpu("Hyprland takes no GPU buffer")
            os.close(j.fd)
            j.fd, j.gpu = -1, None
            self.queue.append(j)
            self.next_shm()

    def no_gpu(self, why: str) -> None:
        if self.cap.gpu_formats:
            print(f"overview: {why}: shared memory from now on", file=sys.stderr, flush=True)
        self.cap.gpu_formats = frozenset()

    # in shared memory ---------------------------------------------------------
    def next_shm(self) -> None:
        cap = self.cap
        while self.queue and self.busy is None and cap.dead is None:
            j = self.queue.pop(0)
            if j.over:
                continue
            fmt, w, h, stride = j.shm
            j.fd = os.memfd_create("digitalis-overview", os.MFD_CLOEXEC)
            os.ftruncate(j.fd, stride * h)
            j.pool = cap.new()
            cap.send(cap.shm, 0, struct.pack("<Ii", j.pool, stride * h), (j.fd,))
            j.buf = cap.new()
            cap.send(j.pool, 0, struct.pack("<IiiiiI", j.buf, 0, w, h, stride, fmt))
            self.busy = j
            self.copy(j)

    # either way ---------------------------------------------------------------
    def copy(self, j: _Job) -> None:
        self.cap.send(j.frame, 0, struct.pack("<Ii", j.buf, 1))

    def picture(self, j: _Job):
        """Return what Hyprland drew into the buffer, or None if it isn't finished in time.

        On the GPU, drawing can go on after `ready`. The fd turns readable once it is over.
        """
        flipped = bool(j.flags & 1)
        if j.gpu:
            fourcc, w, h, stride, offset = j.gpu
            p = select.poll()
            p.register(j.fd, select.POLLIN)
            if not p.poll(max(0.0, self.left()) * 1000):
                return None
            under = self.ground(j, fourcc, w, h, stride, offset, flipped)
            fd, j.fd = j.fd, -1                                       # the caller's from here on
            return GpuPicture(fourcc, w, h, stride, offset, fd, flipped, under)
        fmt, w, h, stride = j.shm
        data = None
        if self.wrap is not None:
            try:
                data = self.wrap(j.fd, stride * h)
            except Exception:                                         # read it out instead
                data = None
        if data is None:
            data = os.pread(j.fd, stride * h, 0)
        return Picture(fmt, w, h, stride, data, flipped, self.ground(j, fmt, w, h, stride, 0, flipped))

    def ground(self, j: _Job, *shape) -> str | None:
        if j.addr not in self.terminals:
            return None
        try:
            return ground(j.fd, *shape)
        except (OSError, ValueError):                                 # a driver that maps no buffers
            return None

    def finish(self, j: _Job, ok: bool) -> None:
        if j.over:
            return
        j.over = True
        pic = None
        try:
            if ok and j.fd >= 0:
                pic = self.picture(j)
        except OSError:
            pic = None
        finally:
            self.drop(j)
        if pic is not None and j.again:                               # shared memory worked, the GPU buffer didn't
            self.no_gpu("Hyprland couldn't draw into a GPU buffer")
        self.on_picture(j.addr, pic)
        self.next_shm()

    def drop(self, j: _Job) -> None:
        """Release everything that the window had."""
        cap = self.cap
        if j.fd >= 0:
            os.close(j.fd)
            j.fd = -1
        cap.handlers.pop(j.frame, None)
        if j.buf:
            cap.handlers.pop(j.params, None)                          # without a buffer, `created` can still come: on_params()
        for obj, op in ((j.buf, 0), (j.pool, 1), (j.params, 0), (j.frame, 1)):
            if obj:
                cap._quiet(obj, op)
        if self.busy is j:
            self.busy = None
