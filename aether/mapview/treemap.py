"""Squarified treemap layout (Bruls, Huizing and van Wijk): boxes as close to square as possible."""
from __future__ import annotations

from collections.abc import Sequence

Rect = tuple[float, float, float, float]   # x, y, width, height


def squarify(weights: Sequence[float], rect: Rect) -> list[Rect]:
    """One rectangle per weight, in order, filling ``rect``. Weights must be positive and are
    best given largest first."""
    x, y, w, h = rect
    total = float(sum(weights))
    if not weights or total <= 0 or w <= 0 or h <= 0:
        return [(x, y, 0.0, 0.0) for _ in weights]
    areas = [v * w * h / total for v in weights]
    out: list[Rect] = []
    start = 0
    while start < len(areas):
        short = min(w, h)
        end = start + 1
        while end < len(areas) and _worst(areas[start:end + 1], short) <= _worst(areas[start:end], short):
            end += 1
        row = areas[start:end]
        thick = sum(row) / short if short else 0.0
        offset = 0.0
        for area in row:
            length = area / thick if thick else 0.0
            if w >= h:             # a column on the left
                out.append((x, y + offset, thick, length))
            else:                  # a row along the top
                out.append((x + offset, y, length, thick))
            offset += length
        if w >= h:
            x, w = x + thick, max(w - thick, 0.0)
        else:
            y, h = y + thick, max(h - thick, 0.0)
        start = end
    return out


def _worst(row: list[float], side: float) -> float:
    total = sum(row)
    if total <= 0 or side <= 0 or min(row) <= 0:
        return float("inf")
    return max(side * side * max(row) / total ** 2, total ** 2 / (side * side * min(row)))
