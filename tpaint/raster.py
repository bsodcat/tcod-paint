"""Shape rasterising. Everything returns (xs, ys) numpy index arrays clipped to the canvas.

tcod features used:
    tcod.los.bresenham     - lines
    tcod.path.dijkstra2d   - flood fill (a "distance" flood over the same-colour mask)
"""
from __future__ import annotations

import numpy as np
import tcod.los
import tcod.path


def clip(xs, ys, w: int, h: int):
    xs, ys = np.asarray(xs, int), np.asarray(ys, int)
    keep = (xs >= 0) & (xs < w) & (ys >= 0) & (ys < h)
    return xs[keep], ys[keep]


def line(x0: int, y0: int, x1: int, y1: int):
    pts = tcod.los.bresenham((x0, y0), (x1, y1))            # tcod: (N, 2) array of points
    return pts[:, 0], pts[:, 1]


def snap45(x0: int, y0: int, x1: int, y1: int) -> tuple[int, int]:
    """Shift-constrain a line to horizontal, vertical or 45 degrees."""
    dx, dy = x1 - x0, y1 - y0
    if abs(dx) > 2 * abs(dy):
        return x1, y0
    if abs(dy) > 2 * abs(dx):
        return x0, y1
    d = max(abs(dx), abs(dy))
    return x0 + d * (1 if dx >= 0 else -1), y0 + d * (1 if dy >= 0 else -1)


def square(x0: int, y0: int, x1: int, y1: int) -> tuple[int, int]:
    d = max(abs(x1 - x0), abs(y1 - y0))
    return x0 + d * (1 if x1 >= x0 else -1), y0 + d * (1 if y1 >= y0 else -1)


def norm(x0, y0, x1, y1):
    return min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)


def rect(x0: int, y0: int, x1: int, y1: int, filled: bool):
    x0, y0, x1, y1 = norm(x0, y0, x1, y1)
    gx, gy = np.mgrid[x0:x1 + 1, y0:y1 + 1]
    m = np.ones(gx.shape, bool) if filled else \
        (gx == x0) | (gx == x1) | (gy == y0) | (gy == y1)
    return gx[m], gy[m]


def ellipse(x0: int, y0: int, x1: int, y1: int, filled: bool):
    """Ellipse inside the box; outline = filled minus its 4-neighbour erosion (no gaps)."""
    x0, y0, x1, y1 = norm(x0, y0, x1, y1)
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    rx, ry = (x1 - x0) / 2 + 0.5, (y1 - y0) / 2 + 0.5
    gx, gy = np.mgrid[x0 - 1:x1 + 2, y0 - 1:y1 + 2]
    inside = ((gx - cx) / rx) ** 2 + ((gy - cy) / ry) ** 2 <= 1.0
    if not filled:
        core = inside.copy()
        core[1:-1, 1:-1] &= inside[:-2, 1:-1] & inside[2:, 1:-1] & inside[1:-1, :-2] & inside[1:-1, 2:]
        inside &= ~core
    return gx[inside], gy[inside]


def flood(same: np.ndarray, x: int, y: int):
    """Everything 4-connected to (x, y) within `same`. tcod: dijkstra2d floods a cost array;
    cost 0 cells are walls, so the reached set is exactly the fill region."""
    cost = same.astype(np.int32)
    dist = tcod.path.maxarray(same.shape, np.int32)
    dist[x, y] = 0
    tcod.path.dijkstra2d(dist, cost, 1, None, out=dist)
    return np.nonzero(dist != np.iinfo(np.int32).max)


def brush(x: int, y: int, size: int):
    """A square brush of side `size` centred on (x, y)."""
    r0 = -(size // 2)
    gx, gy = np.mgrid[x + r0:x + r0 + size, y + r0:y + r0 + size]
    return gx.ravel(), gy.ravel()


def mirror(xs, ys, w: int, h: int, mx: bool, my: bool):
    """Symmetry painting: add mirrored copies across the canvas centre lines."""
    xs, ys = np.asarray(xs), np.asarray(ys)
    out_x, out_y = [xs], [ys]
    if mx:
        out_x.append(w - 1 - xs)
        out_y.append(ys)
    if my:
        out_x.append(xs)
        out_y.append(h - 1 - ys)
    if mx and my:
        out_x.append(w - 1 - xs)
        out_y.append(h - 1 - ys)
    return np.concatenate(out_x), np.concatenate(out_y)
