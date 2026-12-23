"""Line page changes for every Takeoff Detail line (design 8.2, 8.3a, 8.7; B109b).

Ported from the standalone BidSuite Takeoff app (8.8), where the line page changes any line.
Before B109b the line page saved only lines entered by hand (8.7a), so a measured, uploaded
or accepted-AI line could be changed only through the workbook round trip (8.7).

edit_columns(line, ...) saves the 8.2 columns a person sets on any line that was not entered
by hand: the description and text columns, Confidence, Waste % and Units per Purchase Unit.
The quantity, method, unit, sheet and package stay where the line was made (the measurement,
the upload or the accepted proposal), so the line keeps the source its quantity came from.

mark_superseded(line, reason, ...) marks one line superseded from the line page, with a
reason; the line is never deleted (8.7) and is left out of QA, totals, the Takeoff page and
estimate quantities like a line superseded at workbook upload (B109a). Its item is marked
superseded with it (supersede_item, B121).

TODO(design): 8.7 names Mark superseded only at workbook upload; the standalone app (8.8)
also offers it on the line page, ported here. A line with current component lines (8.6) is
refused, so a supersede never leaves components without their parent.
TODO(design): a superseded line cannot be brought back from the page (8.7 names no undo).
"""

from typing import Any

from django.db import transaction

from app.core import items
from app.core.audit import audit_context
from app.core.models import User
from app.rules.tracked import Tracked
from app.takeoff.detail import LineRefused, change_line, current_lines
from app.takeoff.manual import SOURCE as MANUAL
from app.takeoff.manual import entry_of
from app.takeoff.models import DetailLine, SupersededLine

SOURCE = "Takeoff line page"  # change-log source (5.1 audit)
COLUMNS = (
    "cost_code", "system", "size", "material_spec", "schedule_class", "detail", "location",
    "purchase_unit", "linked_rfi_id", "notes",
)  # fmt: skip


def supersede_item(line: DetailLine) -> bool:
    """B121 (6.2 "deletes are replaced by status = Superseded", BS-027): the item of a line
    just marked superseded follows it (an item has one takeoff line), so scope coverage (G-12)
    stops asking for it. Not while the item has an estimate (T5) line: its price would stay in
    the bid on a line nobody could change. True when the item was superseded."""
    from app.estimating.models import EstimateLine  # noqa: PLC0415 (estimating loads later)

    if EstimateLine.objects.filter(bid=line.bid, item_id=line.item_id).exists():
        return False
    items.supersede(line.item)
    return True


def refuse_superseded(line: DetailLine) -> None:
    if SupersededLine.objects.filter(line=line).exists():
        raise LineRefused(f"{line.item_id} is superseded and cannot be changed")


@transaction.atomic
def edit_columns(
    line: DetailLine,
    *,
    by: User,
    description: str,
    texts: dict[str, str],
    confidence: str,
    waste: Tracked | None = None,
    units_per_purchase: Tracked | None = None,
) -> DetailLine:
    """Save the 8.2 columns of a line not entered by hand (manual lines use save_manual)."""
    entry = entry_of(line)
    if entry is not None and entry.way == MANUAL:
        raise LineRefused(f"{line.item_id} was entered by hand; use the manual line form")
    refuse_superseded(line)
    unknown = set(texts) - set(COLUMNS)
    if unknown:
        raise LineRefused(f"cannot change here: {', '.join(sorted(unknown))}")
    if not description.strip():
        raise LineRefused("description is required")
    values: dict[str, Any] = {n: str(texts.get(n, "")).strip() for n in COLUMNS}
    values["description"] = description.strip()
    values["confidence"] = confidence
    if waste is not None:
        values["waste"] = waste
    if units_per_purchase is not None:
        values["units_per_purchase"] = units_per_purchase
    with audit_context(person=str(by.pk), source=SOURCE, reason=""):
        return change_line(line, by=by, values=values)


@transaction.atomic
def mark_superseded(line: DetailLine, *, reason: str, by: User) -> SupersededLine:
    """Mark one line superseded with a reason; it stays on the bid (8.7 never deletes)."""
    reason = reason.strip()
    if not reason:
        raise LineRefused("give the reason the line is superseded")
    refuse_superseded(line)
    children = current_lines(line.bid).filter(parent_item_id=line.item_id)
    if children.exists():
        ids = ", ".join(children.order_by("item_id").values_list("item_id", flat=True))
        raise LineRefused(f"{line.item_id} has component lines ({ids}); supersede them first")
    with audit_context(person=str(by.pk), source=SOURCE, reason=reason):
        row = SupersededLine.objects.create(line=line, reason=reason, created_by=by)
        supersede_item(line)
        return row
