"""Markups on a sheet (B166): Note, Arrow, Cloud, Highlight and Dimension; and a kept
Check (8.9.2, T6).

A markup is a drawing aid for people: it is never a quantity, makes no takeoff line and no
Item ID, and no check reads it. add() stores its points in PDF points (as measurements are,
8.1 step 6) so it is drawn again on its sheet; remove() marks it removed (never deleted).
A Dimension's distance is shown by the viewer from the sheet's scale check and is a display
aid only: quantities come from measurements alone.

TODO(design): Section 8 names no markups; added at the owner's direction (2026-12-28).
"""

from typing import Any

from django.utils import timezone

from app.core.models import User
from app.takeoff import checks, measure
from app.takeoff.contracts import ScaleResult
from app.takeoff.measure import GeometryRefused
from app.takeoff.measuring import used_check
from app.takeoff.models import CHECK_KIND, MARKUP_KINDS, Sheet, SheetMarkup
from app.takeoff.register import ScaledToolLocked

MOST_TEXT = 500
POINTS = {"Note": 1, "Arrow": 2, "Cloud": 2, "Highlight": 2, "Dimension": 2}


class MarkupRefused(ValueError):
    """A markup cannot be saved or removed; the message says why."""


def _keep_check(sheet: Sheet, geometry: object, text: str, by: User) -> SheetMarkup:
    """8.9.2 "Keep as a note": a Check markup with the value, worked out here, in its text."""
    if not isinstance(geometry, dict):
        raise MarkupRefused("geometry is an object")
    which = str(geometry.get("check") or "")
    name = str(geometry.get("scale_view") or "").strip()[:60]
    try:
        pts = measure.points(geometry.get("points"), 2, "a check")
        scale, metric = None, False
        if which != "Angle":
            try:
                found = used_check(sheet, {**geometry, "scale_view": name})
            except ScaledToolLocked as e:
                raise MarkupRefused(str(e)) from e
            if found.result == ScaleResult.PASS:
                scale, metric = found.stated_scale, found.metric
            name = found.view
        said = checks.value_text(which, pts, scale, metric)
    except GeometryRefused as e:
        raise MarkupRefused(str(e)) from e
    note = text.strip()
    if len(note) > MOST_TEXT:
        raise MarkupRefused(f"keep the text to {MOST_TEXT} characters")
    view = {"scale_view": name} if name and which != "Angle" else {}
    return SheetMarkup.objects.create(
        bid_id=sheet.bid_id, sheet=sheet, kind=CHECK_KIND, created_by=by,
        text=f"{said} – {note}" if note else said,
        geometry={"points": [[str(p.x), str(p.y)] for p in pts], "check": which, **view},
    )  # fmt: skip


def add(sheet: Sheet, *, kind: str, geometry: object, text: str, by: User) -> SheetMarkup:
    if kind not in (*MARKUP_KINDS, CHECK_KIND):
        raise MarkupRefused(f"{kind!r} is not a markup: choose {', '.join(MARKUP_KINDS)}")
    if sheet.replaced_by_id is not None:
        raise MarkupRefused(f"{sheet} was replaced by a revision: mark up the current sheet")
    if kind == CHECK_KIND:
        return _keep_check(sheet, geometry, text, by)
    if not isinstance(geometry, dict):
        raise MarkupRefused("geometry is an object")
    try:
        pts = measure.points(geometry.get("points"), POINTS[kind], f"a {kind.lower()}")
    except GeometryRefused as e:
        raise MarkupRefused(str(e)) from e
    if len(pts) != POINTS[kind]:
        raise MarkupRefused(f"a {kind.lower()} has {POINTS[kind]} point(s)")
    if kind != "Note" and pts[0] == pts[1]:
        raise MarkupRefused(f"the two points of a {kind.lower()} are the same")
    text = text.strip()
    if kind == "Note" and not text:
        raise MarkupRefused("type the note first")
    if len(text) > MOST_TEXT:
        raise MarkupRefused(f"keep the text to {MOST_TEXT} characters")
    name = str(geometry.get("scale_view") or "").strip()[:60]
    view = {"scale_view": name} if kind == "Dimension" and name else {}  # B167: a detail's scale
    return SheetMarkup.objects.create(
        bid_id=sheet.bid_id, sheet=sheet, kind=kind, text=text, created_by=by,
        geometry={"points": [[str(p.x), str(p.y)] for p in pts], **view},
    )  # fmt: skip


def remove(sheet: Sheet, markup_id: object, by: User) -> SheetMarkup:
    row = None
    if str(markup_id).isdecimal():
        row = SheetMarkup.objects.filter(sheet=sheet, pk=int(str(markup_id))).first()
    if row is None:
        raise MarkupRefused("no such markup on this sheet")
    if row.removed_at is not None:
        raise MarkupRefused("this markup was already removed")
    row.removed_by, row.removed_at, row.updated_by = by, timezone.now(), by
    row.save()
    return row


def shown(sheet: Sheet) -> list[SheetMarkup]:
    """The sheet's markups that were not removed, oldest first."""
    return list(
        sheet.markups.filter(removed_at__isnull=True)
        .select_related("created_by")
        .order_by("created_at", "pk")
    )


def as_json(row: SheetMarkup) -> dict[str, Any]:
    return {
        "id": row.pk,
        "kind": row.kind,
        "text": row.text,
        "geometry": row.geometry,
        "by": row.created_by.get_username(),
        "on": row.created_at.date().isoformat(),
    }
