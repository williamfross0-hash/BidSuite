"""Lines up a revised sheet with the one it replaced and finds what is drawn differently
(design 8.9.5, 8.3c; T16d).

Runs only in the worker (app.takeoff.comparing.run). Both pages are drawn in grey at one
scale. line_up() finds where the earlier page lies on the new one: the same place, or moved,
turned or resized (OpenCV features), or as two pairs of points a person gave. differences()
then boxes the places where one page has ink and the other has none. No AI.

TODO(design): 8.9.5 gives no sizes. These are this block's choices: PIXELS, SLACK (how far a
line may stray and still be the same line), GAP (differences this close make one change),
SPECK (anything smaller is left out), ALIKE (the least share of ink on both for two pages to
count as lined up) and MOST.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from app.takeoff.symbolmatch import INK, Page, draw, scale_for

PIXELS = 12_000_000
SLACK, GAP, SPECK = 1.5, 18.0, 2.0  # PDF points
ALIKE, MOST = 0.35, 200
FEATURES, LEAST = 6000, 20  # points looked at on each page; the fewest that must agree
Matrix = tuple[float, float, float, float, float, float]  # as PDF: x' = a x + c y + e
SAME: Matrix = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)


class NotLinedUp(ValueError):
    """The two pages could not be lined up; the message says what to do."""


@dataclass(frozen=True)
class Difference:
    kind: str  # Added, Removed or Changed
    box: tuple[float, float, float, float]  # x0, y0, x1, y1 in the new page's PDF points


def drawn(old: tuple[Path, int], new: tuple[Path, int]) -> tuple[Page, Page]:
    scale = min(scale_for(*old, PIXELS), scale_for(*new, PIXELS))
    return draw(*old, scale), draw(*new, scale)


def _disc(points: float, scale: float) -> Any:
    size = 2 * max(1, round(points * scale)) + 1
    return cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (size, size))


def _ink(page: Page) -> Any:
    return (page.grey < INK).astype(np.uint8)


def _to_pixels(page: Page) -> Any:
    s = page.scale
    return np.array([[s, 0, -page.left * s], [0, -s, page.top * s], [0, 0, 1.0]])


def _pixels(old: Page, new: Page, matrix: Matrix) -> Any:
    """The matrix between PDF points as one between the two pictures' pixels."""
    a, b, c, d, e, f = matrix
    points = np.array([[a, c, e], [b, d, f], [0, 0, 1.0]])
    return _to_pixels(new) @ points @ np.linalg.inv(_to_pixels(old))


def _points(old: Page, new: Page, pixels: Any) -> Matrix:
    m = np.linalg.inv(_to_pixels(new)) @ pixels @ _to_pixels(old)
    return tuple(float(v) for v in (m[0, 0], m[1, 0], m[0, 1], m[1, 1], m[0, 2], m[1, 2]))  # type: ignore[return-value]


def _moved(ink: Any, pixels: Any, shape: tuple[int, int]) -> Any:
    size = (shape[1], shape[0])
    laid = cv2.warpAffine(ink * 255, pixels[:2].astype(np.float64), size, flags=cv2.INTER_LINEAR)
    return (laid > 100).astype(np.uint8)


def _alike(before: Any, after: Any, scale: float) -> float:
    """The share of both pages' ink that lies on ink of the other."""
    disc, total = _disc(SLACK, scale), int(before.sum()) + int(after.sum())
    if not total:
        return 1.0
    shared = int((before & cv2.dilate(after, disc)).sum())
    return (shared + int((after & cv2.dilate(before, disc)).sum())) / total


def _found(old: Page, new: Page) -> Any | None:
    """Where the old picture lies on the new one, from points that look the same on both."""
    finder = cv2.ORB.create(nfeatures=FEATURES)
    (k1, d1), (k2, d2) = (finder.detectAndCompute(p.grey, None) for p in (old, new))
    if d1 is None or d2 is None:
        return None
    pairs = cv2.BFMatcher(cv2.NORM_HAMMING, crossCheck=True).match(d1, d2)
    if len(pairs) < LEAST:
        return None
    a = np.array([k1[m.queryIdx].pt for m in pairs], np.float32)
    b = np.array([k2[m.trainIdx].pt for m in pairs], np.float32)
    m, agree = cv2.estimateAffinePartial2D(a, b, method=cv2.RANSAC, ransacReprojThreshold=3.0,
                                           maxIters=5000, confidence=0.999)  # fmt: skip
    if m is None or int(agree.sum()) < LEAST:
        return None
    return np.vstack([m, [0, 0, 1.0]])


def two_points(pairs: Sequence[Sequence[Sequence[float]]]) -> Matrix:
    """Moved, turned and resized so that two points of the old page fall on two of the new."""
    (a, p), (b, q) = [[complex(*map(float, point)) for point in pair] for pair in pairs]
    if abs(b - a) < 10 or abs(q - p) < 10:
        raise NotLinedUp("choose two places further apart")
    turn = (q - p) / (b - a)
    move = p - turn * a
    return (turn.real, turn.imag, -turn.imag, turn.real, move.real, move.imag)


def line_up(old: Page, new: Page) -> tuple[Matrix, str]:
    before, after = _ink(old), _ink(new)
    best, how = SAME, "Same place"
    most = _alike(_moved(before, _pixels(old, new, SAME), after.shape), after, new.scale)
    if most < 0.98:
        pixels = _found(old, new)
        if pixels is not None:
            score = _alike(_moved(before, pixels, after.shape), after, new.scale)
            if score > most + 0.02:
                best, how, most = _points(old, new, pixels), "Moved to fit", score
    if most < ALIKE:
        raise NotLinedUp(
            "the two sheets could not be lined up. Open the sheet, tick earlier revision and "
            "press Line up by two points"
        )
    return best, how


def differences(old: Page, new: Page, matrix: Matrix) -> tuple[list[Difference], bool]:
    """The changes, from the top of the sheet; True when there were more than MOST."""
    s = new.scale
    after = _ink(new)
    before = _moved(_ink(old), _pixels(old, new, matrix), after.shape)
    # Only where both pages are: a page that was moved leaves an edge with nothing to compare.
    whole = np.ones(old.grey.shape, np.uint8)
    shared = _moved(whole, _pixels(old, new, matrix), after.shape)
    disc = _disc(SLACK, s)
    added = after & ~cv2.dilate(before, disc) & 1 & shared
    removed = before & ~cv2.dilate(after, disc) & 1
    ends = cv2.dilate(added | removed, _disc(GAP / 2, s))
    count, spots, stats, _centres = cv2.connectedComponentsWithStats(ends, connectivity=8)
    come = np.bincount(spots.ravel(), weights=added.ravel(), minlength=count)
    gone = np.bincount(spots.ravel(), weights=removed.ravel(), minlength=count)
    found: list[tuple[float, Difference]] = []
    for n in range(1, count):
        left, top, width, height = (int(v) for v in stats[n][:4])
        part = slice(top, top + height), slice(left, left + width)
        ink = ((added | removed)[part] == 1) & (spots[part] == n)
        rows, cols = np.flatnonzero(ink.any(axis=1)), np.flatnonzero(ink.any(axis=0))
        x0, x1 = left + int(cols[0]), left + int(cols[-1]) + 1
        y0, y1 = top + int(rows[0]), top + int(rows[-1]) + 1
        if max(x1 - x0, y1 - y0) < SPECK * s:
            continue
        both = min(come[n], gone[n]) > 0.1 * max(come[n], gone[n])
        kind = "Changed" if both else "Added" if come[n] > gone[n] else "Removed"
        box = (new.left + x0 / s, new.top - y1 / s, new.left + x1 / s, new.top - y0 / s)
        found.append(((x1 - x0) * (y1 - y0), Difference(kind, box)))
    found.sort(key=lambda f: -f[0])
    kept = sorted((d for _, d in found[:MOST]), key=lambda d: (-d.box[3], d.box[0]))
    return kept, len(found) > MOST
