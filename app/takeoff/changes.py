"""Sheet change lists for revised sheets (design 8.3c, 8.3 Revisions; block B80b; AT-T29).

When a sheet revision is recorded (aids.mark_revision), compare() first compares the old and
new sheets' text layers word by word, without AI, and keeps one Proposed row per run of
added, removed or changed words, with its box in PDF points and the Item IDs whose geometry
lies within 1/2 inch on paper (36 points) of it. AI task TKO-06 (app.ai.sheetchangetask)
then adds source Image rows through add_image_row(). On a raster sheet there is no text
layer, so only TKO-06 runs and change_list() marks the list image only. The Estimator
accepts, edits or dismisses each row (decide); nothing in a decision touches the lines,
which stay flagged for re-measure as 8.3 requires, whatever the list says.

TODO(design): 8.3c gives no unit for a change: one row per run of consecutive added, removed
or replaced words (difflib on the word lists); a run's box is the union of its words' boxes.
Removed text has no place on the new sheet: its box is where it was on the old sheet (the
same page coordinates when the sheet is redrawn in place).
TODO(design): "geometry lies within 1/2 inch": the saved measurement geometry of each line on
the new sheet (count marks, length runs, area outlines and openings, and inside an outline);
a line with no measurement has no geometry and is never listed. "Image only" = either sheet
is raster. An edit may change kind, text before and after, location and Item IDs; the box
and the source stay as proposed.
"""

from __future__ import annotations

import difflib
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any

import pypdfium2 as pdfium  # type: ignore[import-untyped]
import pypdfium2.raw as pdfium_c  # type: ignore[import-untyped]
from django.db import transaction
from django.db.models import Max
from django.utils import timezone

from app.core.access import person_id
from app.core.models import User
from app.estimating.steps import ESTIMATOR, _may_act
from app.takeoff.contracts import SheetKind
from app.takeoff.models import CHANGE_KINDS, DetailLine, Sheet, SheetChange
from app.takeoff.register import _stored_path

NEAR = Decimal(36)  # 1/2 inch on paper in PDF points (8.3c)
TEXT, IMAGE = "Text", "Image"
DECIDED = ("Accepted", "Edited", "Dismissed")
EDITABLE = ("kind", "text_before", "text_after", "location", "item_ids")
Box = tuple[Decimal, Decimal, Decimal, Decimal]  # x0, y0, x1, y1
Pt = tuple[Decimal, Decimal]
# B80b: app.ai registers the decider for TKO-06 rows (it decides the AI review row too).
IMAGE_DECIDER: list[Callable[[SheetChange, User, str, Mapping[str, Any] | None], SheetChange]] = []


class ChangeRefused(ValueError):
    """The change list or a decision cannot go ahead; the message says why."""


@dataclass(frozen=True)
class Word:
    text: str
    box: Box


@dataclass(frozen=True)
class ChangeList:
    old: Sheet
    new: Sheet
    revision: str
    image_only: bool
    rows: tuple[SheetChange, ...]


def _d(value: float) -> Decimal:
    return Decimal(str(value)).quantize(Decimal("0.01"))


def words(path: Path, page: int) -> list[Word]:
    """The page's text layer as words (runs of non-space characters) with their boxes."""
    pdf = pdfium.PdfDocument(path)
    try:
        return page_words(pdf[page - 1])
    finally:
        pdf.close()


def page_words(page: Any) -> list[Word]:
    """words() on an open pypdfium2 page."""
    textpage = page.get_textpage()
    count = textpage.count_chars()
    text = textpage.get_text_range(0, count)
    if len(text) != count:  # BS-115: read each character by its own place instead
        codes = (pdfium_c.FPDFText_GetUnicode(textpage, i) for i in range(count))
        text = "".join(chr(c) if 0 < c < 0xD800 or c > 0xDFFF else "\ufffd" for c in codes)
    found: list[Word] = []
    start = None
    for i, char in enumerate([*text, " "]):
        if not char.isspace() and start is None:
            start = i
        elif char.isspace() and start is not None:
            boxes = [textpage.get_charbox(j) for j in range(start, i)]
            found.append(Word(text[start:i], (
                _d(min(b[0] for b in boxes)), _d(min(b[1] for b in boxes)),
                _d(max(b[2] for b in boxes)), _d(max(b[3] for b in boxes)))))  # fmt: skip
            start = None
    return found


def _union(boxes: Sequence[Box]) -> Box:
    return (min(b[0] for b in boxes), min(b[1] for b in boxes),
            max(b[2] for b in boxes), max(b[3] for b in boxes))  # fmt: skip


def _pt_d2(p: Pt, box: Box) -> Decimal:
    dx = max(box[0] - p[0], Decimal(0), p[0] - box[2])
    dy = max(box[1] - p[1], Decimal(0), p[1] - box[3])
    return dx * dx + dy * dy


def _seg_d2(p: Pt, a: Pt, b: Pt) -> Decimal:
    """Squared distance from p to the segment a-b."""
    vx, vy = b[0] - a[0], b[1] - a[1]
    length = vx * vx + vy * vy
    t = Decimal(0) if not length else ((p[0] - a[0]) * vx + (p[1] - a[1]) * vy) / length
    t = min(max(t, Decimal(0)), Decimal(1))
    dx, dy = a[0] + t * vx - p[0], a[1] + t * vy - p[1]
    return dx * dx + dy * dy


def _crosses(a: Pt, b: Pt, c: Pt, d: Pt) -> bool:
    def side(p: Pt, q: Pt, r: Pt) -> Decimal:
        return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])

    return side(a, b, c) * side(a, b, d) < 0 and side(c, d, a) * side(c, d, b) < 0


def _corners(box: Box) -> list[Pt]:
    return [(box[0], box[1]), (box[2], box[1]), (box[2], box[3]), (box[0], box[3])]


def _near_run(points: list[Pt], box: Box, closed: bool) -> bool:
    limit = NEAR * NEAR
    if any(_pt_d2(p, box) <= limit for p in points):
        return True
    pairs = list(zip(points, points[1:] + points[:1] if closed else points[1:], strict=False))
    corners = _corners(box)
    edges = list(zip(corners, corners[1:] + corners[:1], strict=True))
    for a, b in pairs:
        if any(_crosses(a, b, c, d) for c, d in edges):
            return True
        if any(_seg_d2(c, a, b) <= limit for c in corners):
            return True
    return closed and _inside(corners[0], points)


def _inside(p: Pt, polygon: list[Pt]) -> bool:
    inside = False
    for (ax, ay), (bx, by) in zip(polygon, polygon[1:] + polygon[:1], strict=True):
        if (ay > p[1]) != (by > p[1]) and p[0] < ax + (p[1] - ay) * (bx - ax) / (by - ay):
            inside = not inside
    return inside


def _runs(geometry: Mapping[str, Any]) -> Iterable[tuple[list[Pt], bool]]:
    def pts(raw: Iterable[Sequence[object]]) -> list[Pt]:
        return [(Decimal(str(x)), Decimal(str(y))) for x, y in raw]

    for mark in geometry.get("marks") or []:
        yield pts([mark]), False
    if geometry.get("points"):
        yield pts(geometry["points"]), False
    for ring in [geometry.get("outline") or [], *(geometry.get("deductions") or [])]:
        if isinstance(ring, dict):  # 8.9.2: an ellipse or circle deduction, by its box
            for kind, two in ring.items():
                (ax, ay), (bx, by) = pts(two)
                if kind == "circle":  # centre and a point on the edge
                    r = ((bx - ax) ** 2 + (by - ay) ** 2).sqrt()
                    ax, ay, bx, by = ax - r, ay - r, ax + r, ay + r
                yield [(ax, ay), (bx, ay), (bx, by), (ax, by)], True
        elif ring:
            yield pts(ring), True


def near(sheet: Sheet, box: Box) -> list[str]:
    """Item IDs of the sheet's lines whose measurement geometry lies within 36 pt of box."""
    lines = DetailLine.objects.filter(sheet=sheet, measurement__isnull=False)
    return sorted(
        line.item_id
        for line in lines.select_related("measurement").order_by("item_id")
        if line.measurement is not None
        and any(_near_run(r, box, c) for r, c in _runs(line.measurement.geometry))
    )


def _add(old: Sheet, new: Sheet, revision: str, values: Mapping[str, Any], by: User) -> SheetChange:
    last = SheetChange.objects.filter(new_sheet=new).aggregate(n=Max("row_no"))["n"] or 0
    box: Box = values["box"]
    return SheetChange.objects.create(
        bid_id=new.bid_id, old_sheet=old, new_sheet=new, revision=revision, row_no=last + 1,
        x0=f"{box[0]:f}", y0=f"{box[1]:f}", x1=f"{box[2]:f}", y1=f"{box[3]:f}",
        created_by=by, **{k: v for k, v in values.items() if k != "box"},
    )  # fmt: skip


def image_only(old: Sheet, new: Sheet) -> bool:
    """Either sheet is raster: no text layer to compare, so only TKO-06 runs (8.3c)."""
    return old.kind != SheetKind.VECTOR or new.kind != SheetKind.VECTOR


@transaction.atomic
def compare(old: Sheet, new: Sheet, revision: str, *, by: User) -> list[SheetChange]:
    """The word-by-word text comparison (no AI); nothing to compare on a raster sheet."""
    if image_only(old, new):
        return []
    before = words(_stored_path(old.bid_file), old.page)
    after = words(_stored_path(new.bid_file), new.page)
    matcher = difflib.SequenceMatcher(
        None, [w.text for w in before], [w.text for w in after], autojunk=False
    )
    rows = []
    for op, i1, i2, j1, j2 in matcher.get_opcodes():
        if op == "equal":
            continue
        gone, come = before[i1:i2], after[j1:j2]
        kind = {"insert": "Added", "delete": "Removed", "replace": "Changed"}[op]
        box = _union([w.box for w in (come or gone)])
        rows.append(_add(old, new, revision, {
            "source": TEXT, "kind": kind, "box": box, "item_ids": near(new, box),
            "text_before": " ".join(w.text for w in gone),
            "text_after": " ".join(w.text for w in come)}, by))  # fmt: skip
    return rows


def add_image_row(
    old: Sheet, new: Sheet, *, kind: str, text_before: str, text_after: str, location: str,
    box: Box, item_ids: Sequence[str], ai_call_log_id: int, ai_proposal_id: str, by: User,
) -> SheetChange:  # fmt: skip
    """A TKO-06 row (source Image), Proposed. Item IDs = the ones it names that are lines on
    the new sheet, plus every line whose geometry lies within 36 pt of its box."""
    on_sheet = set(DetailLine.objects.filter(sheet=new).values_list("item_id", flat=True))
    ids = sorted({i for i in item_ids if i in on_sheet} | set(near(new, box)))
    return _add(old, new, new.revision, {
        "source": IMAGE, "kind": kind, "text_before": text_before, "text_after": text_after,
        "location": location, "box": box, "item_ids": ids, "ai_call_log_id": ai_call_log_id,
        "ai_proposal_id": ai_proposal_id}, by)  # fmt: skip


def add_lines_row(
    old: Sheet, new: Sheet, *, kind: str, text_before: str, text_after: str, box: Box, by: User
) -> SheetChange:
    """A place drawn differently (source Lines, Proposed; comparing.py, T16d; no AI)."""
    return _add(old, new, new.revision, {
        "source": "Lines", "kind": kind, "text_before": text_before, "text_after": text_after,
        "box": box, "item_ids": near(new, box)}, by)  # fmt: skip


def change_list(sheet: Sheet) -> ChangeList:
    """The change list of a revised sheet (the new sheet of a recorded revision)."""
    old = Sheet.objects.filter(replaced_by=sheet).order_by("-pk").first()
    if old is None:
        raise ChangeRefused(f"{sheet} is not the revision of another sheet")
    rows = SheetChange.objects.filter(new_sheet=sheet, old_sheet=old).order_by("row_no")
    return ChangeList(old, sheet, sheet.revision, image_only(old, sheet), tuple(rows))


def edited_values(change: SheetChange, values: Mapping[str, Any]) -> dict[str, Any]:
    """The Estimator's edit, checked: kind, texts, location, Item IDs of lines on the sheet."""
    edited = {n: values.get(n, getattr(change, n)) for n in EDITABLE}
    if set(values) - set(EDITABLE):
        raise ChangeRefused(f"only these can be edited: {', '.join(EDITABLE)}")
    for name in ("kind", "text_before", "text_after", "location"):
        edited[name] = str(edited[name] or "").strip()
    if edited["kind"] not in CHANGE_KINDS:
        raise ChangeRefused(f"kind must be one of: {', '.join(CHANGE_KINDS)}")
    if edited["kind"] != "Added" and not edited["text_before"]:
        raise ChangeRefused("give the text before the change")
    if edited["kind"] != "Removed" and not edited["text_after"]:
        raise ChangeRefused("give the text after the change")
    ids = edited["item_ids"]
    on_sheet = set(
        DetailLine.objects.filter(sheet=change.new_sheet).values_list("item_id", flat=True)
    )
    if not isinstance(ids, list) or any(i not in on_sheet for i in ids):
        raise ChangeRefused("Item IDs must be lines on the revised sheet")
    edited["item_ids"] = sorted(set(ids))
    return edited


@transaction.atomic
def record(
    change: SheetChange, status: str, *, by: User, edited: Mapping[str, Any] | None
) -> SheetChange:
    """Write one decision (once); the proposal's own columns never change."""
    change = SheetChange.objects.select_for_update().get(pk=change.pk)
    if change.status != "Proposed":
        raise ChangeRefused(f"change {change.row_no} is already {change.status}")
    change.status = status
    change.edited = dict(edited) if status == "Edited" and edited is not None else None
    change.decided_by, change.decided_at = by, timezone.now()
    change.updated_by = by
    change.save()
    return change


def decide(
    change: SheetChange, status: str, *, by: User, values: Mapping[str, Any] | None = None
) -> SheetChange:
    """The Estimator accepts, edits (values) or dismisses one row (8.3c). An Image row is
    decided with its AI review row (the app.ai decider). Lines stay flagged for re-measure."""
    if status not in DECIDED:
        raise ChangeRefused(f"choose one of: {', '.join(DECIDED)}")
    if status == "Edited" and values is None:
        raise ChangeRefused("enter the row's values to save an edit")
    if not _may_act(change.bid, person_id(by), ESTIMATOR):
        raise ChangeRefused("Only the Estimator on this bid can decide sheet changes")
    if change.source == IMAGE:
        if not IMAGE_DECIDER:
            raise ChangeRefused("AI review is not available to decide this row")
        return IMAGE_DECIDER[0](change, by, status, values)
    edited = edited_values(change, values or {}) if status == "Edited" else None
    return record(change, status, by=by, edited=edited)
