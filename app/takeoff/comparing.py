"""Comparing what is drawn on a revised sheet with the sheet it replaced (design 8.9.5, 8.3c;
T16d).

ask() records a comparison; the worker runs it (linecompare: OpenCV, no AI) once the page is
saved. aids.mark_revision() asks for one with every revision, scanned sheets too. run() lines
the sheets up and adds one Proposed row of source Lines to the sheet change list for each
place drawn differently (changes.py); a place the text comparison already lists is not listed
again. The rows are proposals the Estimator decides (8.9.0 rule 6), and no takeoff line
changes. A person can line the sheets up by two points and compare again: the Lines rows not
decided yet are then dismissed in that person's name, and the new ones take their place.
"""

import math
from collections.abc import Sequence
from decimal import Decimal
from functools import partial
from typing import Any, cast

from django.db import transaction
from django.tasks import task

from app.core.access import person_id
from app.core.audit import audit_context
from app.core.models import User
from app.estimating.steps import ESTIMATOR, _may_act
from app.takeoff import changes
from app.takeoff.models import Sheet, SheetChange, SheetComparison
from app.takeoff.register import _stored_path

QUEUE = "default"
LINES = "Lines"
SAID = {
    "Added": ("", "Drawn on this sheet only"),
    "Removed": ("Drawn on the earlier sheet only", ""),
    "Changed": ("Drawn another way on the earlier sheet", "Drawn differently here"),
}


class CompareRefused(ValueError):
    """The comparison cannot go ahead; the message says why."""


def earlier(sheet: Sheet) -> Sheet:
    old = Sheet.objects.filter(replaced_by=sheet).order_by("-pk").first()
    if old is None:
        raise CompareRefused(f"{sheet} is not the revision of another sheet")
    return old


def _pairs(raw: object) -> list[list[list[str]]]:
    """[[old point, new point], [old point, new point]] in PDF points, as text."""
    try:
        pairs = [[[float(v) for v in point] for point in pair] for pair in cast(Any, raw)]
    except TypeError, ValueError:
        raise CompareRefused("click two places on both sheets") from None
    flat = [p for pair in pairs for p in pair]
    if len(pairs) != 2 or any(len(pair) != 2 for pair in pairs) or any(len(p) != 2 for p in flat):
        raise CompareRefused("click two places on both sheets")
    if not all(math.isfinite(v) and abs(v) < 100_000 for p in flat for v in p):
        raise CompareRefused("click two places on both sheets")
    if any(math.dist(pairs[0][i], pairs[1][i]) < 10 for i in (0, 1)):
        raise CompareRefused("choose two places further apart")
    return [[[f"{v:.3f}" for v in point] for point in pair] for pair in pairs]


@transaction.atomic
def ask(sheet: Sheet, *, by: User, pairs: object = None) -> SheetComparison:
    """Compare a revised sheet with the one it replaced, once this is saved."""
    old = earlier(sheet)
    with audit_context(person=str(by.pk), reason=f"Lines compared on {sheet}"):
        row = SheetComparison.objects.create(
            bid_id=sheet.bid_id, old_sheet=old, new_sheet=sheet, created_by=by,
            pairs=None if pairs is None else _pairs(pairs),
        )  # fmt: skip
    transaction.on_commit(partial(compare_lines.enqueue, row.pk))
    return row


def ask_again(sheet: Sheet, *, by: User, pairs: object = None) -> SheetComparison:
    """As ask(), by a person: only the bid's Estimator, who decides the rows (8.3c)."""
    if not _may_act(sheet.bid, person_id(by), ESTIMATOR):
        raise CompareRefused("Only the Estimator on this bid can compare the sheets again")
    return ask(sheet, by=by, pairs=pairs)


@task(queue_name=QUEUE)
def compare_lines(comparison_id: int) -> int:
    """Runs in the worker (design 4.1)."""
    return run(SheetComparison.objects.get(pk=comparison_id))


def _listed(rows: Sequence[SheetChange], box: changes.Box) -> bool:
    """The text comparison already lists this place, in a box not much larger than it."""
    x0, y0, x1, y1 = box
    size = max((x1 - x0) * (y1 - y0), Decimal(1))
    for r in rows:
        a0, b0, a1, b1 = (Decimal(v) for v in (r.x0, r.y0, r.x1, r.y1))
        inside = a0 - 4 <= x0 and b0 - 4 <= y0 and a1 + 4 >= x1 and b1 + 4 >= y1
        if inside and (a1 - a0) * (b1 - b0) <= 6 * size:
            return True
    return False


def run(row: SheetComparison) -> int:
    from app.takeoff import linecompare  # noqa: PLC0415 (OpenCV loads only in the worker)

    if row.status != "Waiting":
        return 0
    found: list[linecompare.Difference] = []
    matrix, how, status, note, more = None, "", "Done", "", False
    try:
        old, new = row.old_sheet, row.new_sheet
        before, after = linecompare.drawn(
            (_stored_path(old.bid_file), old.page), (_stored_path(new.bid_file), new.page)
        )
        if row.pairs is None:
            matrix, how = linecompare.line_up(before, after)
        else:
            matrix, how = linecompare.two_points(row.pairs), "Two points"
        found, more = linecompare.differences(before, after, matrix)
        if more:
            note = f"Only the {linecompare.MOST} largest changes are listed."
    except linecompare.NotLinedUp as e:
        status, note = "Failed", str(e)
    except Exception as e:  # noqa: BLE001 (the person sees it; the file may be damaged)
        status, note = "Failed", f"the sheets could not be compared ({type(e).__name__})"
    by = row.created_by
    with (
        transaction.atomic(),
        audit_context(person=str(by.pk), reason=f"Lines compared on {row.new_sheet}"),
    ):
        added = 0
        if status == "Done":
            assert matrix is not None  # noqa: S101 (Done always has one)
            row.matrix, row.how = [f"{v:.8f}" for v in matrix], how
            mine = SheetChange.objects.filter(new_sheet=row.new_sheet, old_sheet=row.old_sheet)
            for undecided in mine.filter(source=LINES, status="Proposed"):
                changes.record(undecided, "Dismissed", by=by, edited=None)
            text = list(mine.filter(source=changes.TEXT).exclude(kind="Removed"))
            for d in found:
                x0, y0, x1, y1 = (Decimal(str(round(v, 2))) for v in d.box)
                if _listed(text, (x0, y0, x1, y1)):
                    continue
                was, now = SAID[d.kind]
                changes.add_lines_row(
                    row.old_sheet, row.new_sheet, kind=d.kind, box=(x0, y0, x1, y1),
                    text_before=was, text_after=now, by=by,
                )  # fmt: skip
                added += 1
        row.status, row.note, row.updated_by = status, note, by
        row.save()
    return added


def latest(sheet: Sheet) -> SheetComparison | None:
    return SheetComparison.objects.filter(new_sheet=sheet).order_by("-pk").first()


def for_viewer(sheet: Sheet) -> dict[str, Any]:
    """The newest comparison, the matrix in use, and the changes with a box on this sheet."""
    last = latest(sheet)
    done = SheetComparison.objects.filter(new_sheet=sheet, status="Done").order_by("-pk").first()
    rows = SheetChange.objects.filter(new_sheet=sheet).exclude(status="Dismissed")
    return {
        "status": last.status if last else "",
        "note": last.note if last else "",
        "how": done.how if done else "",
        "matrix": [float(v) for v in done.matrix] if done and done.matrix else None,
        "changes": [
            {"id": r.pk, "row": r.row_no, "kind": r.kind, "status": r.status, "source": r.source,
             "box": [float(v) for v in (r.x0, r.y0, r.x1, r.y1)]}
            for r in rows.order_by("row_no")
            if r.source == LINES or r.kind != "Removed"
        ],
    }  # fmt: skip
