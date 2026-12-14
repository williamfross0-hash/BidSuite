"""Subcontracting plan tracking (design 9.4; block B53a; AT-P19).

9.4: "When a plan applies, its goals by category are entered from the plan. A report
compares them with committed subcontract dollars by vendor size and socioeconomic status
(Vendors table), and any shortfall shows on the purchasing control block."

- set_goal(): a bid-team member enters one goal per category from the plan (plan_goal).
- committed(): the committed subcontract dollars, one line per item of each RELEASED or
  CLOSED Subcontract package: its Selected quote's Complete delivered cost (Unknown while
  any part is), the supplier and the supplier's Vendors size and socioeconomic status.
- compare(): each goal against the committed dollars of the vendors in its category:
  Met, Shortfall or Unknown (never Met on an Unknown figure, 5.1).
- control_text(): the line on the Purchasing control block (workbook.py).
- The report "SP1 Subcontracting plan" is a bid report (reports.register_bid): Excel and
  PDF, logged, with the bid's marking banner top and bottom of every page.

Build choices (B53a plan, standing approval 2026-12-13), each TODO(design):
- 9.4 does not say when a plan applies: a bid with at least one goal has one.
- 9.4 names no category list or goal form: the category is the plan's own wording and the
  goal is read as a percent of committed subcontract dollars or as dollars (GoalBasis).
- "committed" is not defined: packages of kind Subcontract that are RELEASED or CLOSED.
- The Vendors size and socioeconomic status is free text (9.2a): a vendor counts toward a
  category when one of its entries (split at ";", "," or a new line) equals the category,
  ignoring case. A shortfall while any committed supplier has no status recorded is Unknown.
- 9.4 "eSRS reporting" is not built (no record or form is defined).
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass
from decimal import Decimal
from typing import TYPE_CHECKING

from django.db import transaction

from app.core.audit import audit_context
from app.estimating.reports import BidReport, ReportTable, money_text, register_bid, total_text
from app.purchasing.contracts import PackageKind
from app.purchasing.flowdowns import _open
from app.purchasing.models import GoalBasis, PlanGoal, PoPackage, PurchasingItem, Quote, Vendor
from app.purchasing.quoteprices import quote_cost
from app.rules.contracts import Marker
from app.rules.status import PoStatus
from app.rules.tracked import Tracked, total

if TYPE_CHECKING:
    from collections.abc import Mapping

    from app.core.models import User
    from app.estimating.models import Bid

SOURCE = "Subcontracting plan"  # change_log source (6.1)
COMMITTED = (PoStatus.RELEASED.value, PoStatus.CLOSED.value)
MET, SHORTFALL, UNKNOWN = "Met", "Shortfall", "Unknown"
HUNDRED = Tracked(Decimal(100), Marker.NONE, source_ref="percent")
_SPLIT = re.compile(r"[;,\n]")


class PlanRefused(ValueError):
    """set_goal() refused, with the reason."""


@dataclass(frozen=True)
class CommitLine:
    package_id: str
    item_id: str
    supplier: str
    status: str  # the vendor's size and socioeconomic status, "" when not recorded
    amount: Tracked
    vendor_id: str = ""


@dataclass(frozen=True)
class GoalRow:
    category: str
    basis: str
    goal: Tracked
    committed: Tracked  # dollars committed to vendors in the category
    achieved: Tracked  # in the goal's basis
    result: str
    reason: str


def set_goal(
    bid_id: uuid.UUID, category: str, goal: Tracked, *, basis: GoalBasis, plan_ref: str, by: str
) -> PlanGoal:
    """Enter or change one category's goal from the plan (9.4)."""
    bid, user = _open(bid_id, by)
    category, plan_ref = category.strip(), plan_ref.strip()
    if not category or not plan_ref:
        raise PlanRefused("a goal needs its category and the plan it was entered from")
    if goal.marker is Marker.NOT_APPLICABLE:
        raise PlanRefused("a goal cannot be Not applicable: leave the category out")
    with transaction.atomic(), audit_context(person=by, source=SOURCE):
        row = PlanGoal.objects.filter(bid=bid, category=category).first()
        if row is None:
            row = PlanGoal(bid=bid, category=category, created_by=user)
        else:
            row.updated_by = user
        row.basis, row.plan_ref = basis.value, plan_ref
        setattr(row, "goal", goal)  # noqa: B010
        row.save()
        return row


def goals(bid_id: uuid.UUID) -> list[PlanGoal]:
    return list(PlanGoal.objects.filter(bid_id=bid_id).order_by("category"))


def committed(bid_id: uuid.UUID) -> list[CommitLine]:
    """One line per item of each committed Subcontract package (9.4)."""
    packages = PoPackage.objects.filter(
        bid_id=bid_id, kind=PackageKind.SUBCONTRACT.value, status__in=COMMITTED
    ).values_list("package_id", flat=True)
    return package_lines(bid_id, list(packages))


def package_lines(bid_id: uuid.UUID, package_ids: list[str]) -> list[CommitLine]:
    """One line per item of the named packages: Selected quote, supplier, vendor status.
    CommitLine.vendor_id is the Selected quote's Vendors row ("" when none is linked)."""
    status = {v.vendor_id: v.size_status.strip() for v in Vendor.objects.filter(bid_id=bid_id)}
    lines = []
    items = PurchasingItem.objects.filter(bid_id=bid_id, package_id__in=package_ids)
    for item in items.order_by("package_id", "item_id"):
        quote = None
        if item.selected_quote_id is not None:
            quote = Quote.objects.filter(bid_id=bid_id, quote_id=item.selected_quote_id).first()
        if quote is None:
            amount = Tracked.unknown(f"{item.item_id} has no Selected quote")
            lines.append(CommitLine(str(item.package_id), item.item_id, "", "", amount, ""))
            continue
        amount = quote_cost(bid_id, quote.quote_id).delivered
        found = status.get(quote.vendor_id or "", "")
        lines.append(
            CommitLine(str(item.package_id), item.item_id, quote.supplier_name, found, amount,
                       quote.vendor_id or "")
        )  # fmt: skip
    return lines


def in_category(status: str, category: str) -> bool:
    return category.casefold() in {s.strip().casefold() for s in _SPLIT.split(status)}


def _goal(row: PlanGoal) -> Tracked:
    value: Tracked = getattr(row, "goal")  # noqa: B009
    return value


def compare(bid_id: uuid.UUID) -> list[GoalRow]:
    """Each goal against the committed dollars by category (9.4, AT-P19)."""
    lines = committed(bid_id)
    everything = total(line.amount for line in lines)
    missing = sum(1 for line in lines if not line.status)
    rows = []
    for row in goals(bid_id):
        goal = _goal(row)
        mine = total(line.amount for line in lines if in_category(line.status, row.category))
        dollars = mine.as_tracked()
        if not lines:
            dollars = Tracked.known_zero("no committed subcontract")
        if row.basis == GoalBasis.PERCENT.value:
            if not lines or everything.as_tracked().marker is Marker.KNOWN_ZERO:
                achieved = Tracked.unknown("no committed subcontract dollars")
            else:
                achieved = (dollars / everything.as_tracked() * HUNDRED).rounded()
        else:
            achieved = dollars
        met = achieved.ge(goal)
        if met is None:
            result, reason = UNKNOWN, "the goal or the committed figure is Unknown"
        elif met:
            result, reason = MET, ""
        elif missing:
            result = UNKNOWN
            reason = f"{missing} committed line(s) have no vendor size status recorded"
        else:
            result, reason = SHORTFALL, ""
        rows.append(GoalRow(row.category, row.basis, goal, dollars, achieved, result, reason))
    return rows


def _figure(value: Tracked, basis: str) -> str:
    if basis == GoalBasis.PERCENT.value:
        return f"{money_text(value)} %" if value.value is not None else money_text(value)
    return money_text(value)


def control_text(bid_id: uuid.UUID) -> str:
    """The Purchasing control block line: shortfalls first, else the plan's state."""
    rows = compare(bid_id)
    if not rows:
        return "No plan goals recorded"
    short = [r for r in rows if r.result == SHORTFALL]
    unknown = [r for r in rows if r.result == UNKNOWN]
    parts = [
        f"Shortfall – {r.category}: goal {_figure(r.goal, r.basis)}, "
        f"committed {_figure(r.achieved, r.basis)}"
        for r in short
    ]
    parts += [f"Unknown – {r.category}: {r.reason}" for r in unknown]
    return "; ".join(parts) if parts else f"All {len(rows)} goal(s) met"


def report(user: User, bid: Bid, filters: Mapping[str, str]) -> ReportTable:
    """SP1: plan goals against committed subcontract dollars, then the committed lines."""
    lines = committed(bid.bid_id)
    rows = [
        (r.category, r.basis, _figure(r.goal, r.basis), money_text(r.committed),
         _figure(r.achieved, r.basis), r.result, r.reason)
        for r in compare(bid.bid_id)
    ]  # fmt: skip
    rows += [
        (f"Line {line.package_id} {line.item_id}", line.supplier,
         line.status or "Unknown – not recorded", money_text(line.amount), "", "", "")
        for line in lines
    ]  # fmt: skip
    notes = ("Committed = Subcontract packages RELEASED or CLOSED (Selected quotes' delivered "
             "cost).",)  # fmt: skip
    return ReportTable(
        key="SP1",
        title="Subcontracting plan: goals and committed subcontract dollars",
        filters_text=f"Bid {bid.bid_no}",
        headers=(
            "Category / line",
            "Basis / supplier",
            "Goal / vendor status",
            "Committed dollars",
            "Achieved",
            "Result",
            "Reason",
        ),  # fmt: skip
        rows=tuple(rows),
        totals=(
            ("Committed subcontract dollars", total_text(total(line.amount for line in lines))),
        ),  # fmt: skip
        notes=notes,
    )


register_bid(BidReport("SP1", "Subcontracting plan", report, ()))
