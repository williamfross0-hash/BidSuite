"""The rows of the 7.5b cost-element workbook for a bid (B150, BS-073)."""

from decimal import Decimal

from app.estimating import costproposal as cp
from app.estimating import rawdata
from app.estimating.models import Bid, CostElement, CostIndirectRate
from app.exports import costworkbook
from app.rules.tracked import Tracked


def _cell(value: Tracked) -> Decimal | str:
    return "Unknown" if value.value is None else value.value


def file_name(bid: Bid) -> str:
    safe = "".join(c if c.isalnum() or c in "-_" else "_" for c in bid.bid_no)
    return f"Cost_elements_{safe}.xlsx"


def export(bid: Bid, username: str) -> bytes:
    header = cp.proposal(bid)
    rows: list[list[Decimal | str]] = []
    for e in CostElement.objects.filter(proposal=header).order_by("created_at"):
        amount: Tracked = getattr(e, "amount")  # noqa: B009 (TrackedField property)
        rows.append([e.element, e.description, _cell(amount), e.allowability, e.basis])
    for r in CostIndirectRate.objects.filter(proposal=header).order_by("created_at"):
        rate: Tracked = getattr(r, "rate")  # noqa: B009
        base: Tracked = getattr(r, "base")  # noqa: B009
        amount = (rate * base).rounded()
        rows.append(["Indirect costs", r.name, _cell(amount), "", "", _cell(rate), _cell(base)])
    result = cp.proposed_price(bid)
    if result.excluded is not None:
        rows.append(["Excluded as Unallowable", "", _cell(result.excluded)])
    rows.append(["Proposed price", "", _cell(result.price)])
    title = f"{bid.bid_no} {bid.name}"
    return costworkbook.write(title, rawdata.banner(bid), rows)
