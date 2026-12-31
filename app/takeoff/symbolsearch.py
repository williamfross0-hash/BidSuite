"""Symbol search (design 8.9.5; T16c): box one symbol and find the others like it.

ask() records one search for each chosen sheet and hands it to the worker, which runs
symbolmatch (OpenCV, no AI) and saves each match, Pending. The viewer lays the matches on the
sheet as marks of a count that is not saved: the person takes marks off, adds what was missed
and saves the count as usual. keep_answer() then records, for each match, whether it was
counted (Accepted) or left out, by whom and when. Until then nothing is a quantity (8.9.0
rule 6), and a match is never changed or deleted.

TODO(design): 8.9.5 does not say how a match is accepted; saving the count that shows it is
the acceptance. A mark within half the symbol's smaller side of a match is that match.
"""

import math
from collections.abc import Sequence
from decimal import Decimal, InvalidOperation
from functools import partial
from typing import Any, cast

from django.db import transaction
from django.tasks import task
from django.utils import timezone

from app.core.audit import audit_context
from app.core.models import User
from app.takeoff.models import Measurement, Sheet, SymbolMatch, SymbolSearch
from app.takeoff.register import _stored_path

QUEUE = "default"
CENT, THOUSANDTH = Decimal("0.01"), Decimal("0.001")


class SymbolSearchRefused(ValueError):
    """The search cannot go ahead; the message says why."""


def _box(raw: object) -> list[str]:
    """[x0, y0, x1, y1] as text, lower left first, from two opposite corners."""
    try:
        a, b = cast(Any, raw)
        (ax, ay), (bx, by) = a, b
        values = [Decimal(str(v)) for v in (ax, ay, bx, by)]
    except TypeError, ValueError, InvalidOperation:
        raise SymbolSearchRefused("draw a box around one symbol") from None
    if not all(v.is_finite() and abs(v) < 100_000 for v in values):
        raise SymbolSearchRefused("draw a box around one symbol")
    xs, ys = sorted((values[0], values[2])), sorted((values[1], values[3]))
    if xs[1] - xs[0] < 2 or ys[1] - ys[0] < 2:
        raise SymbolSearchRefused("the box is too small: draw it around one symbol")
    return [f"{v.quantize(THOUSANDTH):f}" for v in (xs[0], ys[0], xs[1], ys[1])]


@transaction.atomic
def ask(
    source: Sheet, *, box: object, turned: bool, sheets: Sequence[object], by: User
) -> list[SymbolSearch]:
    """One search for each chosen sheet of the bid; the worker runs them once this is saved."""
    corners = _box(box)
    ids = {int(str(s)) for s in sheets if str(s).isdecimal()} or {source.pk}
    chosen = list(Sheet.objects.filter(bid_id=source.bid_id, pk__in=ids).order_by("pk"))
    if len(chosen) != len(ids):
        raise SymbolSearchRefused("choose sheets of this bid")
    gone = [str(s) for s in chosen if s.replaced_by_id is not None]
    if gone:
        raise SymbolSearchRefused(f"replaced by a revision: {', '.join(gone)}")
    with audit_context(person=str(by.pk), reason=f"Symbol search from {source}"):
        rows = [
            SymbolSearch.objects.create(
                bid_id=source.bid_id, sheet=s, source=source, box=corners, turned=turned,
                created_by=by,
            )
            for s in chosen
        ]  # fmt: skip
    for row in rows:
        transaction.on_commit(partial(find_symbols.enqueue, row.pk))
    return rows


@task(queue_name=QUEUE)
def find_symbols(search_id: int) -> int:
    """Runs in the worker (design 4.1): fills one search with its matches."""
    return run(SymbolSearch.objects.get(pk=search_id))


def run(row: SymbolSearch) -> int:
    from app.takeoff import symbolmatch  # noqa: PLC0415 (OpenCV loads only in the worker)

    if row.status != "Waiting":
        return row.matches.count()
    places: list[symbolmatch.Place] = []
    more, status, note = False, "Done", ""
    try:
        path = _stored_path(row.source.bid_file)
        scale = symbolmatch.scale_for(path, row.source.page)
        symbol = symbolmatch.cut(
            symbolmatch.draw(path, row.source.page, scale),
            tuple(float(v) for v in row.box),  # type: ignore[arg-type]
        )
        page = symbolmatch.draw(_stored_path(row.sheet.bid_file), row.sheet.page, scale)
        places, more = symbolmatch.find(page, symbol, turned=row.turned)
        if more:
            note = f"Only the {symbolmatch.MOST} most alike are listed."
    except symbolmatch.SymbolRefused as e:
        status, note = "Failed", str(e)
    except Exception as e:  # noqa: BLE001 (the person sees it; the file may be damaged)
        status, note = "Failed", f"the sheet could not be read ({type(e).__name__})"
    with (
        transaction.atomic(),
        audit_context(person=str(row.created_by_id), reason=f"Symbol search on {row.sheet}"),
    ):
        for number, p in enumerate(places, 1):
            SymbolMatch.objects.create(
                search=row, row_no=number, x=_text(p.x), y=_text(p.y), width=_text(p.width),
                height=_text(p.height), turn=p.turn, created_by_id=row.created_by_id,
                alike=Decimal(str(p.alike)).quantize(THOUSANDTH),
            )  # fmt: skip
        row.status, row.note = status, note
        row.updated_by_id = row.created_by_id
        row.save()
    return len(places)


def _text(value: float) -> str:
    return f"{Decimal(str(value)).quantize(CENT):f}"


def as_json(row: SymbolSearch, *, matches: bool = True) -> dict[str, Any]:
    out: dict[str, Any] = {
        "id": row.pk, "status": row.status, "note": row.note, "sheet": row.sheet_id,
        "label": str(row.sheet), "source": str(row.source), "matches": [],
        "found": row.matches.count(),
    }  # fmt: skip
    if matches and row.status == "Done":
        out["matches"] = [
            {"x": m.x, "y": m.y, "width": m.width, "height": m.height, "alike": str(m.alike)}
            for m in row.matches.order_by("row_no")
        ]
    return out


def open_on(sheet: Sheet) -> list[dict[str, Any]]:
    """The searches of this sheet that no count was saved from, newest first (one per box)."""
    rows = SymbolSearch.objects.filter(sheet=sheet, measurement__isnull=True)
    seen: set[tuple[int, str]] = set()
    out = []
    for row in rows.exclude(status="Failed").select_related("sheet", "source").order_by("-pk"):
        same = (row.source_id, ",".join(row.box))
        if same not in seen:
            seen.add(same)
            out.append(as_json(row, matches=False))
    return out


def search_of(sheet: Sheet, raw: object) -> SymbolSearch:
    text = str(raw)
    row = SymbolSearch.objects.filter(sheet=sheet, pk=int(text) if text.isdecimal() else -1)
    found = row.select_related("sheet", "source").first()
    if found is None:
        raise SymbolSearchRefused("not a symbol search of this sheet")
    return found


@transaction.atomic
def keep_answer(row: SymbolSearch, saved: Measurement, *, by: User) -> SymbolSearch:
    """A count was saved from the search: record which matches it counts."""
    row = SymbolSearch.objects.select_for_update().get(pk=row.pk)
    if row.measurement_id is not None:
        raise SymbolSearchRefused("a count was already saved from this symbol search")
    if row.status != "Done" or saved.tool != "Count" or saved.sheet_id != row.sheet_id:
        raise SymbolSearchRefused("this symbol search has no matches to count")
    marks = [(float(x), float(y)) for x, y in saved.geometry["marks"]]
    now = timezone.now()
    with audit_context(person=str(by.pk), reason=f"Symbol search counted as {saved.item_id}"):
        for m in row.matches.all():
            reach = min(float(m.width), float(m.height)) / 2
            near = any(math.hypot(x - float(m.x), y - float(m.y)) <= reach for x, y in marks)
            m.decision = "Accepted" if near else "Left out"
            m.decided_by, m.decided_at, m.updated_by = by, now, by
            m.save()
        row.measurement, row.updated_by = saved, by
        row.save()
    return row
