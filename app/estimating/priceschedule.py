"""The priced bid schedule (block B141; bsbugs BS-038; design 7.7, 7.9, 5.1).

A PDF for the buyer made from the bid form (T10) of the bid's latest version: each bid line
with its quantity, unit, unit price and amount, to the cent, base lines first, then options
and alternates, with a total of each kind. It carries no cost, markup or internal quantity
(an internal quantity is shown only where the buyer gave none and it is the basis, 7.7).

A line without a known amount refuses the schedule: it would not be complete. While the
price is not approved (step 7), or an amount is Not verified, every page says DRAFT.

TODO(design): 7.9 names no such output and gives no layout (owner decision 2026-12-27 to add
it); a customer's own schedule form is still filled through the form mapper (4C).
"""

from typing import Any

from django.template.loader import render_to_string

from app.core.licences import registration_in_effect
from app.core.pdflock import html_to_pdf
from app.core.templatetags.ui import dollars
from app.estimating import outputs, reconcile
from app.estimating.contracts import BidRole
from app.estimating.models import (
    T10_LINE_TYPES,
    ApprovalAction,
    Bid,
    BidformLine,
    JvDetail,
    StepApproval,
)
from app.rules.tracked import Tracked, total

KIND = "price-schedule"
TOTAL_WORDS = {"Base": "Total of the base lines", "Option": "Total of the options",
               "Alternate": "Total of the alternates"}  # fmt: skip


def offeror(bid: Bid) -> str:
    """The legal name on the schedule: the JV's, or the unit's registration (7.10)."""
    if bid.role == BidRole.JV.value:
        jv = JvDetail.objects.filter(bid=bid).first()
        return jv.jv_legal_name if jv else ""
    return registration_in_effect(bid.business_unit_id).legal_name or ""


def letterhead(bid: Bid) -> list[str]:
    """The address, telephone and e-mail under the company name on a letter (B156); a joint
    venture's own are not held."""
    if bid.role == BidRole.JV.value:
        return []
    found = registration_in_effect(bid.business_unit_id)
    reach = [x for x in (found.contact("phone"), found.contact("email")) if x]
    return [*found.address_lines, *([" · ".join(reach)] if reach else [])]


def _money(value: Tracked) -> str:
    return "Unknown" if value.value is None else dollars(value.value)


def _row(line: BidformLine) -> dict[str, str]:
    lump = line.unit_rate_basis == reconcile.LUMP
    name = "internal_qty" if line.unit_rate_basis == reconcile.INTERNAL else "owner_qty"
    qty = reconcile.tracked(line, name)
    return {
        "line": line.bid_line,
        "item": line.bid_item,
        "description": line.description,
        "qty": "" if qty.value is None else f"{qty.value.normalize():,f}",
        "unit": line.unit,
        "unit_price": "Lump sum" if lump else _money(reconcile.tracked(line, "unit_price")),
        "amount": _money(reconcile.tracked(line, "extended").to_cents()),
    }


def drafts(bid: Bid, lines: list[BidformLine]) -> list[str]:
    """Why the schedule is still a draft ([] = final)."""
    why = []
    approved = StepApproval.objects.filter(
        bid=bid, step_id=7, action=ApprovalAction.PRICE_APPROVAL, cleared_at__isnull=True
    )
    if not approved.exists():
        why.append("the price is not approved (step 7)")
    unsure = [r.bid_line for r in lines if not reconcile.tracked(r, "extended").usable]
    if unsure:
        why.append(f"not verified: line {', '.join(unsure)}")
    return why


def priced_groups(bid: Bid) -> tuple[list[BidformLine], list[dict[str, Any]]]:
    """The bid's lines, and the same lines by kind with their totals. Refused while a line has
    no price. Also used by the proposal letter (B153)."""
    lines = reconcile.lines(bid)
    if not lines:
        raise outputs.OutputRefused("The bid form (T10) has no lines yet.")
    missing = [r.bid_line for r in lines if reconcile.tracked(r, "extended").value is None]
    if missing:
        raise outputs.OutputRefused(
            f"The price of bid line {', '.join(missing)} is Unknown: finish it on the bid form "
            "(T10) first."
        )
    groups: list[dict[str, Any]] = []
    for kind in T10_LINE_TYPES:
        rows = [r for r in lines if r.line_type == kind]
        if rows:
            amounts = [reconcile.tracked(r, "extended").to_cents() for r in rows]
            groups.append({"kind": kind, "rows": [_row(r) for r in rows],
                           "words": TOTAL_WORDS[kind],
                           "total": _money(total(amounts).as_tracked())})  # fmt: skip
    return lines, groups


def schedule_html(ctx: outputs.Context) -> str:
    lines, groups = priced_groups(ctx.bid)
    name = offeror(ctx.bid)
    context = {"ctx": ctx, "groups": groups, "offeror": name, "why": drafts(ctx.bid, lines)}
    return render_to_string("estimating/price_schedule_pdf.html", context)


def schedule(ctx: outputs.Context) -> bytes:
    return html_to_pdf(schedule_html(ctx))


def load() -> None:
    """Called by apps.py: the output on the Outputs page."""
    outputs.WORDS[KIND] = "Priced bid schedule"
    outputs.FILE_STEM[KIND] = ("Priced_Bid_Schedule", "pdf")
    outputs.BUILDERS[KIND] = schedule
