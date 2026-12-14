"""At-risk purchases before the award setup is accepted (block B75b; design 9.1, 4D.5 G-14; AT-P27).

9.1 "Two kinds of early purchase": buying before the award setup (7.12) is accepted is "a
separate at-risk purchase request: items, an amount cap, the reason, the cancellation and
restocking exposure, and a T9 risk row, approved by the Authorized Official (and the Pricing
Approver when the cap is above the company tier). An approved request creates a provisional
package that is the only exception to gate G-14. It passes the 9.8 checklist with checks 1
and 2 marked "Not applicable - at risk". When the award setup is accepted the package converts
to a normal one and check 1 is run; if the award does not come, it is closed with the
cancellation cost recorded."

- request(): a bid-team member records the request while the award setup is not accepted;
  the T9 risk row (estimating Risk, Unknown low/likely/carried, high = the two exposures) is
  opened with it. Exposures and the cap must be known; Unknown is never taken as zero.
- approve(): one approval per designation (Authorized Official; also the Pricing Approver
  when the cap is above the company tier), each with an evidence file. The last one creates
  the provisional package (kind from the request), opens the Purchasing workbook if needed
  and maps only the request's items into it (initialbuild._map): the exception to G-14.
- provisional(): the request while its package is provisional: Approved and the award setup
  not yet accepted. Release checks 1 and 2 are Not applicable - at risk and check 11 passes on
  the approvals (releasechecks); blocking() adds the cap to gate G-15: the package value must
  be known and not above the cap. Once the setup is accepted the package is normal at once
  (checks 1 and 2 run), whether or not convert() has been recorded.
- convert(): records that the package became a normal one (after the award setup is accepted).
- close(): the award did not come (bid NOT AWARDED or WITHDRAWN): the Authorized Official
  records the cancellation cost (known) and a reason; the package is CLOSED (if RELEASED) or
  WITHDRAWN (with an Authorized Official approval record) on the 5.3 machine.

TODO(design): 9.1 "above the company tier" names no tier: read as the cap above the upper
bound of the unit's tier 1 (4D.3), or no tier set (Unknown, so required). It is the Pricing
Approver (role table), as a second record, not a second person.
TODO(design): 9.1 names no bid status for the request: SUBMITTED or AWARDED (award not
yet accepted). Who requests and who converts or closes is not stated: a bid-team member
requests and converts; the Authorized Official closes (WITHDRAWN needs that approval, 5.3).
TODO(design): 9.1 gives the T9 row no values: low, likely and carried stay Unknown (a person
prices them); high is the two exposures; treatment and Material are left for a person.
TODO(design): 9.8 check 11 needs an award record, which a provisional package lacks (check 2 is
Not applicable): it is read as passing on the request's approvals; the cap is held by gate G-15.
"""

import re
import uuid

from django.db import transaction
from django.utils import timezone

from app.core.access import DbRoleTable
from app.core.audit import audit_context
from app.core.contracts import Designation
from app.core.models import Item, ItemStatus, User
from app.core.thresholds import bounds, tiers_in_effect
from app.estimating.award import state as award_state
from app.estimating.capture import latest_version
from app.estimating.models import Bid, EstimateLine, Risk
from app.estimating.transitions import file_of, is_authorized_official
from app.purchasing import awardrecord
from app.purchasing.contracts import PackageKind, PurchasingMode
from app.purchasing.initialbuild import _bid, _map, _person
from app.purchasing.models import (
    AtRiskApproval,
    AtRiskItem,
    AtRiskRequest,
    AtRiskStatus,
    PoPackage,
    PurchasingItem,
    PurchasingWorkbook,
)
from app.rules.approvals import ApprovalRecord
from app.rules.contracts import Marker
from app.rules.status import (
    BidStatus,
    Machine,
    PoStatus,
    TransitionEvidence,
    require_transition,
)
from app.rules.tracked import Tracked, total
from app.takeoff.models import DetailLine

SOURCE = "At-risk purchase"  # change_log source (6.1)
PREFIX = "ARP-"
_NUMBER = re.compile(rf"^{PREFIX}(\d+)$")
OPEN_AT = (BidStatus.SUBMITTED.value, BidStatus.AWARDED.value)
CLOSED_AT = (BidStatus.NOT_AWARDED.value, BidStatus.WITHDRAWN.value)
NA_AT_RISK = "Not applicable - at risk (9.1)"


class AtRiskRefused(ValueError):
    """A request, approval, conversion or closing was refused; the message says why."""


def _known(value: Tracked, what: str, *, above_zero: bool) -> Tracked:
    if value.marker not in (Marker.NONE, Marker.KNOWN_ZERO) or value.value is None:
        raise AtRiskRefused(f"{what} must be a known amount, not {value.marker or 'blank'}")
    if above_zero and value.value <= 0:
        raise AtRiskRefused(f"{what} must be above zero")
    return value


def _get(bid: Bid, request_id: str) -> AtRiskRequest:
    row = AtRiskRequest.objects.filter(bid=bid, request_id=request_id).first()
    if row is None:
        raise AtRiskRefused(f"{request_id} is not an at-risk request of this bid")
    return row


def _amount(row: AtRiskRequest, name: str) -> Tracked:
    value: Tracked = getattr(row, name)
    return value


def above_company_tier(bid: Bid, cap: Tracked) -> bool:
    """The cap is above the unit's tier 1 (or no tiers are set: Unknown, so yes)."""
    tiers = tiers_in_effect(bid.business_unit_id)
    if not tiers or cap.value is None:
        return True
    upper = bounds(tiers[0])[1]
    if upper.marker is Marker.NOT_APPLICABLE:  # tier 1 has no upper limit
        return False
    return upper.value is None or cap.value >= upper.value


def required(bid: Bid, cap: Tracked) -> tuple[str, ...]:
    """The designations whose approval the request needs, in order."""
    out = [Designation.AUTHORIZED_OFFICIAL.value]
    if above_company_tier(bid, cap):
        out.append(Designation.PRICING_APPROVER.value)
    return tuple(out)


def _next_id(bid: Bid) -> str:
    ids = AtRiskRequest.objects.filter(bid=bid).values_list("request_id", flat=True)
    numbers = [int(m.group(1)) for i in ids if (m := _NUMBER.match(i))]
    return f"{PREFIX}{max(numbers, default=0) + 1:04d}"


def _mappable(bid: Bid, item_ids: list[str]) -> list[str]:
    if not item_ids or len(set(item_ids)) != len(item_ids):
        raise AtRiskRefused("name each item once, and at least one")
    lines = set(DetailLine.objects.filter(bid=bid).values_list("item_id", flat=True))
    lines |= set(EstimateLine.objects.filter(bid=bid).values_list("item_id", flat=True))
    open_ids = AtRiskRequest.objects.filter(
        bid=bid, status__in=[AtRiskStatus.REQUESTED.value, AtRiskStatus.APPROVED.value]
    ).values_list("request_id", flat=True)
    taken = set(
        AtRiskItem.objects.filter(bid=bid, request_id__in=list(open_ids)).values_list(
            "item_id", flat=True
        )
    )
    taken |= set(PurchasingItem.objects.filter(bid=bid).values_list("item_id", flat=True))
    active = set(
        Item.objects.filter(bid=bid, status=ItemStatus.ACTIVE).values_list("item_id", flat=True)
    )
    for item_id in item_ids:
        if item_id not in active or item_id not in lines:
            raise AtRiskRefused(f"{item_id} is not an active item with a takeoff or estimate line")
        if item_id in taken:
            raise AtRiskRefused(f"{item_id} is already mapped or in another at-risk request")
    return sorted(item_ids)


def _open_risk(bid: Bid, request_id: str, row: AtRiskRequest, user: User) -> str:
    """The T9 risk row (9.1): the exposures as its high figure; a person prices the rest."""
    exposure = total([_amount(row, "cancellation_exposure"), _amount(row, "restocking_exposure")])
    risk_id = f"R-{request_id}"
    risk = Risk(
        bid=bid,
        version=latest_version(bid),
        risk_id=risk_id,
        description=f"At-risk purchase {request_id}: {row.reason}",
        category="At-risk purchase",
        basis=f"9.1 at-risk purchase request {request_id}: cancellation and restocking exposure",
        owner=user,
        created_by=user,
    )
    for name in ("low", "likely", "carried"):
        setattr(risk, name, Tracked.unknown("not priced yet (9.1 at-risk purchase)"))
    setattr(risk, "high", exposure.as_tracked())  # noqa: B010 (TrackedField property)
    risk.save()
    return risk_id


def request(
    bid_id: uuid.UUID,
    *,
    by: str,
    item_ids: list[str],
    amount_cap: Tracked,
    reason: str,
    cancellation_exposure: Tracked,
    restocking_exposure: Tracked,
    kind: PackageKind = PackageKind.PO,
    title: str = "",
) -> AtRiskRequest:
    """Record an at-risk purchase request (9.1) and open its T9 risk row."""
    bid = _bid(bid_id)
    user = _person(bid, by)
    if bid.status not in OPEN_AT:
        raise AtRiskRefused(
            f"an at-risk request is made on a submitted or awarded bid, not {bid.status}"
        )
    if award_state(bid).accepted:
        raise AtRiskRefused("the award setup is accepted: Purchasing starts normally (G-14)")
    if not reason.strip():
        raise AtRiskRefused("an at-risk request needs its reason")
    cap = _known(amount_cap, "the amount cap", above_zero=True)
    cancel = _known(cancellation_exposure, "the cancellation exposure", above_zero=False)
    restock = _known(restocking_exposure, "the restocking exposure", above_zero=False)
    ids = _mappable(bid, list(item_ids))
    with transaction.atomic(), audit_context(person=by, source=SOURCE, reason=reason.strip()):
        request_id = _next_id(bid)
        row = AtRiskRequest(
            bid=bid, request_id=request_id, package_kind=PackageKind(kind).value,
            title=title.strip(), reason=reason.strip(), risk_id="", created_by=user,
        )  # fmt: skip
        setattr(row, "amount_cap", cap)  # noqa: B010
        setattr(row, "cancellation_exposure", cancel)  # noqa: B010
        setattr(row, "restocking_exposure", restock)  # noqa: B010
        setattr(row, "cancellation_cost", Tracked.unknown("the award has not failed"))  # noqa: B010
        row.risk_id = _open_risk(bid, request_id, row, user)
        row.save()
        for item_id in ids:
            AtRiskItem.objects.create(
                bid=bid, request_id=request_id, item_id=item_id, created_by=user
            )
        return row


def approvals(bid_id: uuid.UUID, request_id: str) -> list[str]:
    """The designations that have approved the request."""
    rows = AtRiskApproval.objects.filter(bid_id=bid_id, request_id=request_id)
    return sorted(rows.values_list("designation", flat=True))


def approve(
    bid_id: uuid.UUID,
    request_id: str,
    designation: Designation,
    *,
    by: str,
    evidence_file_id: str,
) -> AtRiskRequest:
    """One designation's approval; the last needed one creates the provisional package."""
    bid = _bid(bid_id)
    user = _person(bid, by)
    row = _get(bid, request_id)
    designation = Designation(designation)
    needed = required(bid, _amount(row, "amount_cap"))
    if row.status != AtRiskStatus.REQUESTED.value:
        raise AtRiskRefused(f"{request_id} is {row.status}: it is not open for approval")
    if award_state(bid).accepted:
        raise AtRiskRefused("the award setup is accepted: Purchasing starts normally (G-14)")
    if designation.value not in needed:
        raise AtRiskRefused(f"{request_id} needs the {' and '.join(needed)}, not {designation}")
    holds = (
        is_authorized_official(bid, user)
        if designation is Designation.AUTHORIZED_OFFICIAL
        else DbRoleTable().holds(str(user.pk), designation.value)
    )
    if not holds:
        raise AtRiskRefused(f"only the bid's {designation.value} gives this approval (9.1)")
    evidence = file_of(bid, evidence_file_id) if evidence_file_id else None
    if evidence is None:
        raise AtRiskRefused(
            "the approval needs an evidence file that is a current file of this bid"
        )
    if designation.value in approvals(bid.bid_id, request_id):
        raise AtRiskRefused(f"{request_id} already has the {designation.value} approval")
    with transaction.atomic(), audit_context(person=by, source=SOURCE):
        AtRiskApproval.objects.create(
            bid=bid, request_id=request_id, designation=designation.value,
            evidence=evidence, created_by=user,
        )  # fmt: skip
        if set(needed) <= set(approvals(bid.bid_id, request_id)):
            _provision(bid, row, user)
        return _get(bid, request_id)


def _provision(bid: Bid, row: AtRiskRequest, requester_of_record: User) -> None:
    """The exception to G-14: the provisional package, with only the request's items mapped."""
    package_id = f"PKG-{row.request_id}"
    PoPackage.objects.create(
        bid=bid, package_id=package_id, kind=row.package_kind, title=row.title,
        created_by=row.created_by,
    )  # fmt: skip
    PurchasingWorkbook.objects.get_or_create(
        bid=bid,
        defaults={
            "bid_type": bid.bid_type,
            "created_by": row.created_by,
            "mode": PurchasingMode.INITIAL_BUILD.value,
        },
    )
    ids = set(
        AtRiskItem.objects.filter(bid=bid, request_id=row.request_id).values_list(
            "item_id", flat=True
        )
    )
    _map(bid, row.created_by, only=ids)
    for item in PurchasingItem.objects.filter(bid=bid, item_id__in=ids):
        item.package_id = package_id
        item.save()
    row.package_id = package_id
    row.status = AtRiskStatus.APPROVED.value
    row.updated_by = requester_of_record
    row.save()


def provisional(bid_id: uuid.UUID, package_id: str) -> AtRiskRequest | None:
    """The request while the package is provisional: Approved, award setup not yet accepted."""
    row = AtRiskRequest.objects.filter(
        bid_id=bid_id, package_id=package_id, status=AtRiskStatus.APPROVED.value
    ).first()
    if row is None or award_state(row.bid).accepted:
        return None
    return row


def blocking(bid_id: uuid.UUID, package_id: str) -> list[str]:
    """Gate G-15 lines for a provisional package: it releases only within its cap (9.1)."""
    row = provisional(bid_id, package_id)
    if row is None:
        return []
    cap = _amount(row, "amount_cap")
    value = awardrecord.package_value(bid_id, package_id)
    if value.value is None or cap.value is None:
        return [
            f"At-risk cap: package value is Unknown, so the {row.request_id} cap cannot hold (9.1)"
        ]
    if value.value > cap.value:
        return [
            f"At-risk cap: package value {value.value:.2f} is above the {row.request_id} cap "
            f"{cap.value:.2f} (9.1)"
        ]
    return []


def convert(bid_id: uuid.UUID, request_id: str, *, by: str) -> AtRiskRequest:
    """The award setup is accepted: record that the package is a normal one (check 1 now runs)."""
    bid = _bid(bid_id)
    user = _person(bid, by)
    row = _get(bid, request_id)
    if row.status != AtRiskStatus.APPROVED.value:
        raise AtRiskRefused(f"{request_id} is {row.status}: only an approved request converts")
    if not award_state(bid).accepted:
        raise AtRiskRefused("the award setup (7.12) is not accepted yet")
    with transaction.atomic(), audit_context(person=by, source=SOURCE):
        row.status, row.updated_by = AtRiskStatus.CONVERTED.value, user
        row.save()
        return row


def close(
    bid_id: uuid.UUID,
    request_id: str,
    *,
    by: str,
    cancellation_cost: Tracked,
    reason: str,
    evidence_file_id: str,
) -> AtRiskRequest:
    """The award did not come: record the cancellation cost and close the package (9.1)."""
    bid = _bid(bid_id)
    user = _person(bid, by)
    row = _get(bid, request_id)
    if row.status != AtRiskStatus.APPROVED.value or row.package_id is None:
        raise AtRiskRefused(f"{request_id} is {row.status}: only an approved request closes")
    if bid.status not in CLOSED_AT:
        raise AtRiskRefused(f"the bid is {bid.status}: close only when the award does not come")
    if not is_authorized_official(bid, user):
        raise AtRiskRefused("only the bid's Authorized Official closes an at-risk request (9.1)")
    cost = _known(cancellation_cost, "the cancellation cost", above_zero=False)
    if not reason.strip():
        raise AtRiskRefused("give the reason the award did not come")
    evidence = file_of(bid, evidence_file_id) if evidence_file_id else None
    if evidence is None:
        raise AtRiskRefused("the evidence must be a current file of this bid")
    with transaction.atomic(), audit_context(person=by, source=SOURCE, reason=reason.strip()):
        package = PoPackage.objects.select_for_update().get(bid=bid, package_id=row.package_id)
        target = (
            PoStatus.CLOSED if package.status == PoStatus.RELEASED.value else PoStatus.WITHDRAWN
        )
        approval = ApprovalRecord(
            action="Close at-risk package", person=str(user.pk), official_name=user.get_username(),
            designation=Designation.AUTHORIZED_OFFICIAL.value, on=timezone.localdate(),
            evidence_file=str(evidence.file_id),
        )  # fmt: skip
        require_transition(
            Machine.PO, PoStatus(package.status), target,
            TransitionEvidence(withdrawal_approval=approval), DbRoleTable(),
        )  # fmt: skip
        package.status, package.updated_by = target.value, user
        package.save()
        setattr(row, "cancellation_cost", cost)  # noqa: B010
        row.status, row.closed_reason, row.updated_by = (
            AtRiskStatus.CLOSED.value,
            reason.strip(),
            user,
        )
        row.save()
        return row
