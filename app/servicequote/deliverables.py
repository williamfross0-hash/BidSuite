"""Quality and contract data deliverables on a service quote's lines (design 9.6, 7.11 step 4,
7.4b T5-S columns W and X; block B33b).

A deliverable a customer requirement calls for (certificate of conformance, test report, FAI,
CDRL) is listed in T5-S column W "Documentation (CoC/Test Report/FAI)" of each line it
applies to, and is priced in column X "Documentation Cost" by the estimator (Unknown until
entered, never 0, 5.1). The T1 rows linked to the line (compliance_req_item) are the
customer requirements behind it (9.6 "linked to the Item ID and the customer requirement
row in T1").

TODO(design): 7.4b W is one text column for all a line's deliverables: they are kept as
"; "-separated Deliverable values (B33a TEXTS "CoC; FAI"); X prices them together (no
per-deliverable price column exists).
TODO(design): 9.6 FAI "links to the parts affected": the part is the line's Part or Assembly
(D); no separate part record exists.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from app.estimating.models import ComplianceReqItem
from app.rules.tracked import Tracked
from app.servicequote.contracts import (
    TEXT_COLUMNS,
    TRACKED_INPUTS,
    Deliverable,
    LineInputs,
    LineRefused,
)
from app.servicequote.lines import save_line, tracked
from app.servicequote.models import ServiceLine

if TYPE_CHECKING:
    from app.core.models import User
    from app.estimating.models import Bid

SEPARATOR = "; "


def listed(text: str) -> list[str]:
    """The deliverables named in a column W text, in order."""
    return [p.strip() for p in text.split(";") if p.strip()]


def add_deliverable(bid: Bid, item_id: str, deliverable: Deliverable, *, by: User) -> bool:
    """Add a deliverable to one line's column W, keeping every other value of the line.
    Returns False when the line already lists it. Raises LineRefused (no such line, not the
    bid team)."""
    line = ServiceLine.objects.filter(bid=bid, item_id=item_id).first()
    if line is None:
        raise LineRefused({"item_id": f"{item_id} is not a T5-S line of this quote"})
    names = listed(line.documentation)
    if deliverable.value in names:
        return False
    texts = {n: getattr(line, n) for n in TEXT_COLUMNS}
    texts["documentation"] = SEPARATOR.join([*names, deliverable.value])
    values = {n: tracked(line, n) for n in TRACKED_INPUTS}
    save_line(bid, item_id, LineInputs(texts, values), by=by)
    return True


@dataclass(frozen=True)
class LineDeliverables:
    """One line's deliverables (W), their price (X) and the T1 rows behind them."""

    item_id: str
    part: str
    deliverables: tuple[str, ...]
    documentation_cost: Tracked
    req_ids: tuple[str, ...]


def deliverables(bid: Bid) -> list[LineDeliverables]:
    """Every line that lists a deliverable, in Item ID order (9.6)."""
    out = []
    for line in ServiceLine.objects.filter(bid=bid).order_by("item_id"):
        names = listed(line.documentation)
        if not names:
            continue
        links = ComplianceReqItem.objects.filter(bid=bid, item_id=line.item_id)
        out.append(
            LineDeliverables(
                line.item_id,
                line.part,
                tuple(names),
                tracked(line, "documentation_cost"),
                tuple(sorted(link.req_id for link in links)),
            )
        )
    return out
