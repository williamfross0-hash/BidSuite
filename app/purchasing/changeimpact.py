"""A contract change flows to packages (block B74b; design 7.13, 9.9, 9.1, 9.8; AT-CC2).

7.13: "A PO or subcontract revision (9.9) names the contract_change it comes from, or states
that it is company-initiated. A revision caused by a change cannot reach READY FOR
AUTHORIZED RELEASE until the change is Executed or the Authorized Official approves the
release at risk with an amount cap (9.1). When a change alters a clause, the Flowdowns
sheet is re-reviewed for every affected package."

- blockers(): why a change order's revision may not be re-released (changeorders.rerelease
  refuses while any is left): its change is not Executed and no at-risk approval covers it, or
  its value change is Unknown or above the approved cap.
- approve_at_risk(): the bid's Authorized Official approves the release at risk, with an
  amount cap (known, above zero), a reason and an evidence file; one per change order, only
  while the change is not Executed. Nothing else grants it.
- reviews_due() / review_flowdowns(): once an accepted "Clause" effect says the change alters
  a clause (changeeffects), each package named by an accepted "Package" effect needs its
  Flowdowns sheet re-reviewed by the Contracts Lead. Release check 5 fails for the package
  until it is (releasechecks._check5), so gate G-15 refuses.

TODO(design): 7.13 / 9.1 do not say what the cap limits: read as the revision's value change
(Unknown, or above the cap, blocks). 9.1 asks the Pricing Approver as well when the cap is
above the company tier: not built here (7.13 names the Authorized Official only).
TODO(design): 7.13 does not say who re-reviews the Flowdowns sheet: the Contracts Lead. It
does not say whether a Withdrawn or Closed change still blocks (it does: only Executed or an
at-risk approval clears it).
"""

import uuid

from django.db import transaction

from app.core.audit import audit_context
from app.core.contracts import Designation
from app.estimating import changeeffects, steps
from app.estimating.models import ContractChange, ContractChangeEffect
from app.estimating.transitions import is_authorized_official
from app.purchasing.closeout import _file
from app.purchasing.flowdowns import _open
from app.purchasing.models import (
    ChangeAtRisk,
    ChangeOrder,
    ChangeOrderRelease,
    ChangeOrderSource,
    FlowdownReview,
)
from app.rules.contracts import Marker
from app.rules.tracked import Tracked

SOURCE = "Contract change"  # change_log source (6.1)
EXECUTED = "Executed"


class ImpactRefused(ValueError):
    """An at-risk approval or flowdown review was refused; the message says why."""


def blockers(order: ChangeOrder) -> list[str]:
    """Reasons a change order's revision cannot be re-released yet; empty = may go."""
    source = ChangeOrderSource.objects.filter(
        bid_id=order.bid_id, change_order_id=order.change_order_id
    ).first()
    change = source.contract_change if source else None
    if change is None or change.status == EXECUTED:  # no row = made before B74b: company's own
        return []
    risk = ChangeAtRisk.objects.filter(bid_id=order.bid_id, change_order_id=order.change_order_id)
    approval = risk.first()
    if approval is None:
        return [
            f"{order.change_order_id} comes from {change.change_no}, which is {change.status}, "
            "not Executed, and no at-risk release is approved (7.13)"
        ]
    cap: Tracked = getattr(approval, "amount_cap")  # noqa: B009
    value: Tracked = getattr(order, "value_change")  # noqa: B009
    if value.value is None or cap.value is None:
        return [f"{order.change_order_id}: value change is Unknown, so the amount cap cannot hold"]
    if value.value > cap.value:
        return [
            f"{order.change_order_id}: value change {value.value:.2f} is above the at-risk cap "
            f"{cap.value:.2f}"
        ]
    return []


def approve_at_risk(
    bid_id: uuid.UUID,
    change_order_id: str,
    amount_cap: Tracked,
    *,
    by: str,
    reason: str,
    evidence_file_id: str,
) -> ChangeAtRisk:
    """The Authorized Official approves releasing the revision at risk, up to a cap."""
    bid, user = _open(bid_id, by)
    order = ChangeOrder.objects.filter(bid=bid, change_order_id=change_order_id).first()
    if order is None:
        raise ImpactRefused(f"{change_order_id} is not a change order of this bid")
    source = ChangeOrderSource.objects.filter(bid=bid, change_order_id=change_order_id).first()
    change = source.contract_change if source else None
    if change is None:
        raise ImpactRefused(f"{change_order_id} is company-initiated: no change to release at risk")
    if change.status == EXECUTED:
        raise ImpactRefused(f"{change.change_no} is Executed: no at-risk approval is needed")
    if ChangeOrderRelease.objects.filter(bid=bid, change_order_id=change_order_id).exists():
        raise ImpactRefused(f"{change_order_id} is already re-released")
    if not is_authorized_official(bid, user):
        raise ImpactRefused("only the bid's Authorized Official approves a release at risk (9.1)")
    if amount_cap.marker is not Marker.NONE or amount_cap.value is None or amount_cap.value <= 0:
        raise ImpactRefused("the at-risk amount cap must be a known amount above zero")
    if not reason.strip():
        raise ImpactRefused("an at-risk release needs its reason")
    try:
        evidence = _file(bid, evidence_file_id)
    except ValueError as refused:
        raise ImpactRefused(str(refused)) from refused
    if ChangeAtRisk.objects.filter(bid=bid, change_order_id=change_order_id).exists():
        raise ImpactRefused(f"{change_order_id} already has an at-risk approval")
    with transaction.atomic(), audit_context(person=by, source=SOURCE, reason=reason):
        row = ChangeAtRisk(
            bid=bid,
            change_order_id=change_order_id,
            reason=reason.strip(),
            designation=Designation.AUTHORIZED_OFFICIAL.value,
            evidence=evidence,
            created_by=user,
        )
        setattr(row, "amount_cap", amount_cap)  # noqa: B010
        row.save()
        return row


def reviews_due(bid_id: uuid.UUID, package_id: str) -> list[ContractChange]:
    """Changes that altered a clause and named this package as affected, whose Flowdowns
    sheet for the package has not been re-reviewed yet (7.13)."""
    effects = ContractChangeEffect.objects.filter(change__bid_id=bid_id)
    named = effects.filter(kind=changeeffects.PACKAGE, ref=package_id).values_list(
        "change_id", flat=True
    )
    altered = effects.filter(kind=changeeffects.CLAUSE).values_list("change_id", flat=True)
    done = FlowdownReview.objects.filter(bid_id=bid_id, package_id=package_id).values_list(
        "change_id", flat=True
    )
    rows = ContractChange.objects.filter(change_id__in=list(named), bid_id=bid_id)
    rows = rows.filter(change_id__in=list(altered)).exclude(change_id__in=list(done))
    return list(rows.order_by("change_no"))


def review_flowdowns(
    bid_id: uuid.UUID, change_no: str, package_id: str, *, by: str, note: str = ""
) -> FlowdownReview:
    """The Contracts Lead records that the package's Flowdowns sheet was re-reviewed."""
    bid, user = _open(bid_id, by)
    if not steps._may_act(bid, by, "Contracts Lead"):
        raise ImpactRefused("only the bid's Contracts Lead re-reviews the flowdowns (7.13)")
    due = [c for c in reviews_due(bid_id, package_id) if c.change_no == change_no]
    if not due:
        raise ImpactRefused(
            f"no flowdown re-review is due for {package_id} after {change_no}: it needs an "
            "accepted Clause effect and an accepted Package effect, and not yet reviewed"
        )
    with transaction.atomic(), audit_context(person=by, source=SOURCE):
        return FlowdownReview.objects.create(
            bid=bid, change=due[0], package_id=package_id, note=note.strip(), created_by=user
        )


def due_text(bid_id: uuid.UUID, package_id: str) -> list[str]:
    """The Check 5 reasons: one line per change whose flowdown re-review is still due."""
    return [
        f"{c.change_no} altered a clause: the package's Flowdowns sheet is not re-reviewed (7.13)"
        for c in reviews_due(bid_id, package_id)
    ]
