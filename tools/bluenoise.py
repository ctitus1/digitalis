#!/usr/bin/env python3
"""DIGITALIS · the wallpaper looks' blue-noise texture: a 64 x 64 threshold map whose ranks are spread
as evenly as possible (Ulichney's void-and-cluster), so a dither or a scatter made from it has no
clumps and no pattern. Written to widgets/wall/looks/lib/bluenoise64.png (committed, 4 KB);
run again only to remake it. numpy is used here, never in the wall itself.

    python3 tools/bluenoise.py [OUT.png] [--size 64] [--seed 7]
"""
from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np
from PIL import Image

OUT = Path(__file__).resolve().parents[1] / "widgets" / "wall" / "looks" / "lib" / "bluenoise64.png"


def kernel(n: int, sigma: float = 1.5) -> np.ndarray:
    """Return a Gaussian on the torus, because the texture repeats, centred at (0, 0)."""
    d = np.minimum(np.arange(n), n - np.arange(n)).astype(np.float64)
    g = np.exp(-(d[:, None] ** 2 + d[None, :] ** 2) / (2 * sigma * sigma))
    return g


def energy(pts: np.ndarray, gk: np.ndarray) -> np.ndarray:
    """Return each pixel's sum of the Gaussian over the set pixels (FFT, circular convolution)."""
    return np.real(np.fft.ifft2(np.fft.fft2(pts) * np.fft.fft2(gk)))


def void_and_cluster(n: int = 64, seed: int = 7, start: float = 0.1) -> np.ndarray:
    rng = np.random.default_rng(seed)
    gk = kernel(n)
    fk = np.fft.fft2(gk)
    pts = np.zeros((n, n))
    pts.flat[rng.choice(n * n, int(n * n * start), replace=False)] = 1.0

    def conv(a):
        return np.real(np.fft.ifft2(np.fft.fft2(a) * fk))

    # 1. the initial pattern relaxed: move the tightest cluster's point into the largest void
    while True:
        e = conv(pts)
        cluster = np.argmax(np.where(pts > 0, e, -np.inf))
        pts.flat[cluster] = 0.0
        e = conv(pts)
        void = np.argmin(np.where(pts == 0, e, np.inf))
        if void == cluster:
            pts.flat[cluster] = 1.0
            break
        pts.flat[void] = 1.0
    ones = int(pts.sum())
    rank = np.zeros(n * n, dtype=np.int64)
    # 2. ranks below the start: take the tightest cluster away, one at a time
    p = pts.copy()
    e = conv(p)
    for r in range(ones - 1, -1, -1):
        c = np.argmax(np.where(p.flat > 0, e.flat, -np.inf))
        p.flat[c] = 0.0
        e -= np.roll(np.roll(gk, c // n, 0), c % n, 1)
        rank[c] = r
    # 3. ranks above it: fill the largest void, one at a time
    p = pts.copy()
    e = conv(p)
    for r in range(ones, n * n):
        v = np.argmin(np.where(p.flat == 0, e.flat, np.inf))
        p.flat[v] = 1.0
        e += np.roll(np.roll(gk, v // n, 0), v % n, 1)
        rank[v] = r
    return rank.reshape(n, n)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("out", nargs="?", default=str(OUT))
    ap.add_argument("--size", type=int, default=64)
    ap.add_argument("--seed", type=int, default=7)
    a = ap.parse_args()
    rank = void_and_cluster(a.size, a.seed)
    img = (rank * 256 // (a.size * a.size)).astype(np.uint8)
    Image.fromarray(img, "L").save(a.out, optimize=True)
    print(a.out, img.shape, "levels", len(np.unique(img)))


if __name__ == "__main__":
    main()
