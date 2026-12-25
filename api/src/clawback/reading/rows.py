"""Puts the words of a tilted or bent page back into straight rows."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .words import Page, Point, Word


@dataclass(frozen=True, slots=True)
class Token:
    """A word without spaces. ``x0``, ``x1`` and ``y`` are where it would be on a flat page."""

    text: str
    score: float
    x0: float
    x1: float
    y: float
    height: float
    box: tuple[Point, Point, Point, Point]

    @property
    def x(self) -> float:
        return (self.x0 + self.x1) / 2


Row = list[Token]


def rows_of(page: Page) -> list[Row]:
    if not page.words:
        return []
    slope = _slopes(page.words)
    middle = page.width / 2
    tokens = [token for word in page.words for token in _split(word, slope, middle)]
    tokens.sort(key=lambda token: token.y)
    rows: list[Row] = []
    for token in tokens:
        if rows:
            row = rows[-1]
            center = sum(one.y for one in row) / len(row)
            height = float(np.median([one.height for one in row]))
            if abs(token.y - center) < 0.5 * min(height, token.height * 1.4):
                row.append(token)
                continue
        rows.append([token])
    return [sorted(row, key=lambda token: token.x0) for row in rows]


class _Slopes:
    """How much the text climbs at each point. It varies across a page photographed at an angle."""

    def __init__(self, factors: np.ndarray) -> None:
        self.factors = factors

    def __call__(self, x: float, y: float) -> float:
        a, b, c = self.factors
        return float(a + b * x + c * y)


def _slopes(words: tuple[Word, ...]) -> _Slopes:
    samples = []
    for word in words:
        (ax, ay), (bx, by), (cx, cy), (dx, dy) = word.box
        width, height = (bx - ax + cx - dx) / 2, (dy - ay + cy - by) / 2
        if width > 4 * max(height, 1):  # short words say little about direction
            slope = ((by - ay) / max(bx - ax, 1) + (cy - dy) / max(cx - dx, 1)) / 2
            samples.append((slope, (ax + bx + cx + dx) / 4, (ay + by + cy + dy) / 4, width))
    if not samples:
        return _Slopes(np.zeros(3))
    slopes, xs, ys, weights = np.array(samples).T
    if len(samples) < 6:
        return _Slopes(np.array([np.median(slopes), 0, 0]))
    design = np.stack([np.ones_like(xs), xs, ys], axis=1)
    factors = np.zeros(3)
    for _ in range(4):  # words that disagree with the rest count less each time
        root = np.sqrt(weights)[:, None]
        factors, *_ = np.linalg.lstsq(design * root, slopes * root[:, 0], rcond=None)
        off = np.abs(slopes - design @ factors)
        weights = np.array(samples)[:, 3] / (1 + (off / 0.004) ** 2)
    return _Slopes(factors)


def _split(word: Word, slope: _Slopes, middle: float) -> list[Token]:
    (ax, ay), (bx, by), (cx, cy), (dx, dy) = word.box
    height = max(((dy - ay) + (cy - by)) / 2, 1)
    length = len(word.text)
    tokens = []
    start = 0
    for text in word.text.split():
        start = word.text.index(text, start)
        left, right = start / length, (start + len(text)) / length
        start += len(text)

        def at(p: Point, q: Point, part: float) -> Point:
            return (p[0] + (q[0] - p[0]) * part, p[1] + (q[1] - p[1]) * part)

        box = (at((ax, ay), (bx, by), left), at((ax, ay), (bx, by), right),
               at((dx, dy), (cx, cy), right), at((dx, dy), (cx, cy), left))  # fmt: skip
        x = sum(p[0] for p in box) / 4
        y = sum(p[1] for p in box) / 4
        way = x - middle
        half = y - way / 2 * slope(x, y)
        flat = y - way * slope(middle + way / 2, half)
        tokens.append(
            Token(text, word.score, min(box[0][0], box[3][0]), max(box[1][0], box[2][0]), flat, height, box)
        )
    return tokens
