"""Small geometry helpers (copied from V2 world.py so V3 stays an isolated package)."""
from __future__ import annotations

import math
from dataclasses import dataclass


def norm(x: float, y: float) -> tuple[float, float]:
    length = math.hypot(x, y)
    if length < 1e-9:
        return 0.0, 0.0
    return x / length, y / length


def clamp(v: float, lo: float, hi: float) -> float:
    return lo if v < lo else hi if v > hi else v


def angle_diff(a: float, b: float) -> float:
    return abs((a - b + math.pi) % (2 * math.pi) - math.pi)


@dataclass
class Rect:
    x: float
    y: float
    w: float
    h: float

    @property
    def right(self) -> float:
        return self.x + self.w

    @property
    def bottom(self) -> float:
        return self.y + self.h

    def contains(self, px: float, py: float) -> bool:
        return self.x <= px <= self.right and self.y <= py <= self.bottom


def circle_rect_overlap(cx, cy, r, rect: Rect) -> bool:
    qx = clamp(cx, rect.x, rect.right)
    qy = clamp(cy, rect.y, rect.bottom)
    return (cx - qx) ** 2 + (cy - qy) ** 2 < r * r


def push_circle_out(cx, cy, r, rect: Rect) -> tuple[float, float]:
    qx = clamp(cx, rect.x, rect.right)
    qy = clamp(cy, rect.y, rect.bottom)
    dx, dy = cx - qx, cy - qy
    d2 = dx * dx + dy * dy
    if d2 >= r * r:
        return cx, cy
    if d2 > 1e-12:
        d = math.sqrt(d2)
        return qx + dx / d * r, qy + dy / d * r
    pens = [(cx - rect.x, -1, 0), (rect.right - cx, 1, 0),
            (cy - rect.y, 0, -1), (rect.bottom - cy, 0, 1)]
    pen, sx, sy = min(pens)
    return cx + sx * (pen + r), cy + sy * (pen + r)


def circles_overlap(ax, ay, ar, bx, by, br) -> bool:
    return (ax - bx) ** 2 + (ay - by) ** 2 < (ar + br) ** 2


def segment_hits_rect(x0, y0, x1, y1, rect: Rect, pad: float = 0.5) -> bool:
    d = math.hypot(x1 - x0, y1 - y0)
    steps = max(1, int(d / 3))
    for k in range(1, steps):
        t = k / steps
        if circle_rect_overlap(x0 + (x1 - x0) * t, y0 + (y1 - y0) * t, pad, rect):
            return True
    return False
