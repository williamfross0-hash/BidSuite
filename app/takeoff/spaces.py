"""Spaces on a sheet (design 8.9.3; block T10): add, retire, and the space a shape lies in.

space_for() gives the space that holds the most of a measurement's points: the marks of a
count, the points of a run or the corners of an outline (openings are not counted). A point
on an outline counts as inside. When spaces hold equally many, the one lying inside all the
others is used (a room inside its floor); when none does, no space is named, because none
holds the most.

TODO(design): 8.9.3 gives no rule for that last tie; the Location is left blank.
TODO(design): 8.9.3 does not say where a parent may be drawn; it is a space of the same
sheet. A sheet that replaces another starts with no spaces.
"""

from collections.abc import Sequence
from typing import Any

from django.db import transaction
from django.utils import timezone

from app.core.audit import audit_context
from app.core.models import User
from app.takeoff import measure
from app.takeoff.contracts import Point
from app.takeoff.measure import GeometryRefused
from app.takeoff.models import Sheet, Space
from app.takeoff.offset import crosses_itself, holds

MOST_NAME, MOST_CORNERS = 60, 500
JOIN = ">"


class SpaceRefused(ValueError):
    """A space cannot be kept or retired; the message says why."""


def in_use(sheet: Sheet) -> list[Space]:
    """The sheet's spaces that are not retired, by full name."""
    rows = Space.objects.filter(sheet=sheet, retired_at__isnull=True).select_related("parent")
    return sorted(rows, key=lambda s: s.full_name.casefold())


def ring(space: Space) -> list[Point]:
    return measure.points(space.outline, 3, "a space")


def _most(held: Sequence[tuple[Space, list[Point], int]]) -> Space | None:
    most = max((n for _, _, n in held), default=0)
    tied = [(s, outline) for s, outline, n in held if n == most and n]
    for space, outline in tied:
        others = [o for s, o in tied if s is not space]
        if all(holds(o, p) for o in others for p in outline):
            return space
    return None


def _points(geometry: dict[str, Any]) -> list[Point]:
    pts = measure.points(
        geometry.get("marks") or geometry.get("points") or geometry.get("outline") or [],
        0, "a shape",
    )  # fmt: skip
    return pts[:-1] if len(pts) > 2 and pts[0] == pts[-1] else pts  # a closed run ends twice


def holding(spaces: Sequence[Space], pts: Sequence[Point]) -> Space | None:
    rings = [(s, ring(s)) for s in spaces]
    return _most([(s, r, sum(1 for p in pts if holds(r, p))) for s, r in rings])


def space_for(sheet: Sheet, geometry: dict[str, Any]) -> Space | None:
    """The space a measurement's geometry lies in, or None."""
    spaces = in_use(sheet)
    return holding(spaces, _points(geometry)) if spaces else None


def _find(sheet: Sheet, raw: object) -> Space:
    row = None
    if str(raw).isdecimal():
        row = Space.objects.filter(sheet=sheet, retired_at__isnull=True, pk=int(str(raw))).first()
    if row is None:
        raise SpaceRefused("no such space on this sheet")
    return row


@transaction.atomic
def add(sheet: Sheet, *, name: object, outline: object, parent: object, by: User) -> Space:
    text = " ".join(name.split()) if isinstance(name, str) else ""
    if not text:
        raise SpaceRefused("enter the space's name")
    if len(text) > MOST_NAME:
        raise SpaceRefused(f"keep the space's name to {MOST_NAME} characters")
    if JOIN in text:
        raise SpaceRefused(f'a space\'s name has no "{JOIN}": it joins a space to its parent')
    Sheet.objects.select_for_update().get(pk=sheet.pk)  # one change of a sheet's spaces at a time
    if sheet.replaced_by_id is not None:
        raise SpaceRefused(f"{sheet} was replaced by a revision: draw it on the current sheet")
    above = _find(sheet, parent) if parent not in (None, "") else None
    try:
        pts = measure.points(outline, 3, "a space")
    except GeometryRefused as e:
        raise SpaceRefused(str(e)) from None
    if len(pts) > MOST_CORNERS:
        raise SpaceRefused(f"a space has at most {MOST_CORNERS} corners")
    if len(set(pts)) < len(pts) or crosses_itself(pts) or not measure.area_points(pts):
        raise SpaceRefused("the outline crosses itself or has no size: draw it again")
    if any(s.parent_id == (above.pk if above else None) and s.name.casefold() == text.casefold()
           for s in in_use(sheet)):  # fmt: skip
        raise SpaceRefused(f"there is a space named {text} here already")
    with audit_context(person=str(by.pk), reason=f"Space drawn on {sheet}"):
        return Space.objects.create(
            bid_id=sheet.bid_id, sheet=sheet, name=text, parent=above, created_by=by,
            outline=[[str(p.x), str(p.y)] for p in pts],
        )  # fmt: skip


@transaction.atomic
def retire(sheet: Sheet, raw: object, *, by: User) -> Space:
    """Stop using a space. Lines keep the Location it gave them."""
    Sheet.objects.select_for_update().get(pk=sheet.pk)
    row = _find(sheet, raw)
    parts = [s.name for s in in_use(sheet) if s.parent_id == row.pk]
    if parts:
        raise SpaceRefused(f"{row.full_name} has spaces inside it; retire {', '.join(parts)} first")
    row.retired_by, row.retired_at, row.updated_by = by, timezone.now(), by
    with audit_context(person=str(by.pk), reason=f"Space retired on {sheet}"):
        row.save()
    return row


def for_viewer(sheet: Sheet) -> list[dict[str, Any]]:
    return [
        {"id": s.pk, "name": s.name, "full_name": s.full_name, "outline": s.outline}
        for s in in_use(sheet)
    ]
