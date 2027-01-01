"""Finds a boxed symbol on a sheet by its picture (design 8.9.5, 4.1 "Image matching"; T16c).

Runs only in the worker (app.takeoff.symbolsearch.run). The page is drawn in grey, the box is
trimmed to its ink, and OpenCV's normalised template matching gives how alike each place is.
No AI, and nothing leaves the server. Places are PDF points, as the viewer's.

TODO(design): 8.9.5 gives no resolution or limits. PIXELS is the page's size when drawn;
FLOOR is the least alike place kept (the person sets how alike, above it, in the viewer);
MOST the places kept from one sheet.
"""

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import pypdfium2 as pdfium  # type: ignore[import-untyped]

PER_POINT, PIXELS = 3.0, 30_000_000  # finest scale; the whole page at most this many pixels
SMALLEST = 6  # pixels: anything smaller has no shape to look for
FLOOR, MOST = 0.6, 2000
INK = 200  # greys darker than this are ink
ACROSS = 0.3  # two places that share more of the smaller one than this are one place
SAME = 0.95  # a turned copy this alike is the same picture; it is not searched again
TURNS = {0: 0, 90: 1, 180: 2, 270: 3}  # degrees, and quarter turns of the picture


class SymbolRefused(ValueError):
    """The search cannot go ahead; the message says why."""


@dataclass(frozen=True)
class Place:
    x: float  # the centre, in PDF points
    y: float
    width: float
    height: float
    turn: int
    alike: float


@dataclass(frozen=True)
class Page:
    grey: Any  # rows from the top
    left: float
    top: float
    scale: float


def scale_for(path: Path, page: int, pixels: int = PIXELS) -> float:
    pdf = pdfium.PdfDocument(path)
    try:
        width, height = pdf[page - 1].get_size()
        return min(PER_POINT, float((pixels / (width * height)) ** 0.5))
    finally:
        pdf.close()


def draw(path: Path, page: int, scale: float) -> Page:
    """The page in grey, unturned, so that places are in the PDF's own points."""
    pdf = pdfium.PdfDocument(path)
    try:
        sheet = pdf[page - 1]
        sheet.set_rotation(0)
        left, _bottom, _right, top = sheet.get_cropbox()
        grey = sheet.render(scale=scale, grayscale=True).to_numpy().copy()
        return Page(grey.reshape(grey.shape[0], grey.shape[1]), left, top, scale)
    finally:
        pdf.close()


def cut(page: Page, box: tuple[float, float, float, float]) -> Any:
    """The boxed symbol (x0, y0, x1, y1 in PDF points), trimmed to its ink with a thin edge."""
    x0, x1 = (round((v - page.left) * page.scale) for v in (box[0], box[2]))
    y0, y1 = (round((page.top - v) * page.scale) for v in (box[3], box[1]))
    part = page.grey[max(0, y0) : max(0, y1), max(0, x0) : max(0, x1)]
    ink = part < INK
    if not ink.any():
        raise SymbolRefused("the box is empty: draw it around one symbol")
    rows, cols = np.flatnonzero(ink.any(axis=1)), np.flatnonzero(ink.any(axis=0))
    part = part[max(0, rows[0] - 1) : rows[-1] + 2, max(0, cols[0] - 1) : cols[-1] + 2]
    if min(part.shape) < SMALLEST:
        raise SymbolRefused("the box holds only a line or a dot: draw it around one symbol")
    if ink.all():
        raise SymbolRefused("the box holds one solid colour: draw it around one symbol")
    return part


def without_tag(
    page: Page, box: tuple[float, float, float, float], words: list[tuple[float, ...]]
) -> tuple[float, float, float, float]:
    """The box without the lettering that stands beside the symbol (BS-116): a tag in the box
    would be looked for as part of the picture. Lettering inside the symbol stays."""
    left, top = round((box[0] - page.left) * page.scale), round((page.top - box[3]) * page.scale)
    right, low = round((box[2] - page.left) * page.scale), round((page.top - box[1]) * page.scale)
    left, top = max(0, left), max(0, top)
    ink = page.grey[top : max(0, low), left : max(0, right)] < INK
    for x0, y0, x1, y1 in words:
        rows = slice(max(0, int((page.top - y1) * page.scale) - 1 - top),
                     max(0, int((page.top - y0) * page.scale) + 2 - top))  # fmt: skip
        cols = slice(max(0, int((x0 - page.left) * page.scale) - 1 - left),
                     max(0, int((x1 - page.left) * page.scale) + 2 - left))  # fmt: skip
        ink[rows, cols] = False
    if not ink.any():
        return box  # the symbol is lettering itself
    rows_, cols_ = np.flatnonzero(ink.any(axis=1)), np.flatnonzero(ink.any(axis=0))
    s = page.scale
    return (
        page.left + (left + cols_[0]) / s, page.top - (top + rows_[-1] + 1) / s,
        page.left + (left + cols_[-1] + 1) / s, page.top - (top + rows_[0]) / s,
    )  # fmt: skip


def _pictures(symbol: Any, turned: bool) -> list[tuple[int, Any]]:
    out: list[tuple[int, Any]] = [(0, symbol)]
    for degrees, quarters in list(TURNS.items())[1 : 4 if turned else 1]:
        copy = np.ascontiguousarray(np.rot90(symbol, quarters))
        same = any(
            p.shape == copy.shape and cv2.matchTemplate(copy, p, cv2.TM_CCOEFF_NORMED)[0, 0] > SAME
            for _, p in out
        )
        if not same:
            out.append((degrees, copy))
    return out


def find(page: Page, symbol: Any, *, turned: bool) -> tuple[list[Place], bool]:
    """Every place alike enough, best first and never two on one spot; True when there were
    more than MOST."""
    found: list[tuple[float, int, int, int, int, int]] = []
    height, width = page.grey.shape
    for turn, picture in _pictures(symbol, turned):
        h, w = picture.shape
        if h > height or w > width:
            continue
        alike = cv2.matchTemplate(page.grey, picture, cv2.TM_CCOEFF_NORMED)
        alike[~np.isfinite(alike)] = 0
        reach = np.ones((max(3, h // 2 | 1), max(3, w // 2 | 1)), np.uint8)
        best = (alike >= FLOOR) & (alike >= cv2.dilate(alike, reach))
        for y, x in zip(*np.nonzero(best), strict=True):
            found.append((min(1.0, float(alike[y, x])), int(y), int(x), h, w, turn))
    found.sort(reverse=True)
    kept: list[tuple[float, int, int, int, int, int]] = []
    centres = np.empty((0, 3))
    boxes = np.empty((0, 4))
    for row in found:
        _score, y, x, h, w, _turn = row
        cx, cy = x + w / 2, y + h / 2
        if len(kept):
            gap = np.hypot(centres[:, 0] - cx, centres[:, 1] - cy)
            if bool((gap < np.minimum(centres[:, 2], min(h, w)) / 2).any()):
                continue
            # A turned copy of a long symbol lies across it: the same place, too (BS-116).
            wide = np.minimum(boxes[:, 2], x + w) - np.maximum(boxes[:, 0], x)
            tall = np.minimum(boxes[:, 3], y + h) - np.maximum(boxes[:, 1], y)
            areas = (boxes[:, 2] - boxes[:, 0]) * (boxes[:, 3] - boxes[:, 1])
            shared = np.clip(wide, 0, None) * np.clip(tall, 0, None)
            if bool((shared > ACROSS * np.minimum(areas, w * h)).any()):
                continue
        if len(kept) == MOST:
            return [_place(page, r) for r in kept], True
        kept.append(row)
        centres = np.vstack([centres, [cx, cy, min(h, w)]])
        boxes = np.vstack([boxes, [x, y, x + w, y + h]])
    return [_place(page, r) for r in kept], False


def _place(page: Page, row: tuple[float, int, int, int, int, int]) -> Place:
    score, y, x, h, w, turn = row
    s = page.scale
    return Place(page.left + (x + w / 2) / s, page.top - (y + h / 2) / s, w / s, h / s, turn, score)
