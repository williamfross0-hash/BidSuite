"""Limitations on subcontracting after award (block B71b; design 7.4f, 9.8 check 13, G-18;
AT-LOS2).

7.4f: "After award, the Purchasing control block shows the committed share against the cap
and 9.8 check 13 re-tests it at each release." 9.8 check 13: "The limitations-on-subcontracting
share stays within the cap after this release (7.4f, gate G-18)."

- committed_share(): the share committed to subcontractors that are not similarly situated:
  the Selected quotes (delivered cost, subplan.package_lines) of the bid's RELEASED or CLOSED
  Subcontract packages, plus the package being released, over the 7.12 contract sum.
- check13(): the 9.8 check 13 result (releasechecks.py): Pass when no LOS clause applies,
  Fail when the share would go over the cap, Not verified while the cap, a supplier's status,
  an amount or the contract sum is Unknown or Not verified (5.1).
- control_text(): the "Limitations on subcontracting" line of the Purchasing control block.

Build choices (B71b plan, standing approval 2026-12-14), each TODO(design):
- 7.4f "from the Vendors table": BidSuite keeps the status in the bid-time los_performer table
  (B71a). A supplier's status is the los_performer row whose name equals one of its Vendors
  row's names (legal and trading names, vendors.names); a supplier with no Vendors row is matched
  by the quote's supplier name. No row, or rows that disagree, = Unknown. A new status is
  recorded with los.record_status under the Vendors legal name. No new table.
- "committed" = RELEASED or CLOSED Subcontract packages (as 9.4 in subplan.py). A PO package
  adds nothing, even for the Supplies and Services categories, where B71a counts Supplier
  performers at bid time: 7.4f / 9.8 do not say whether POs count after award.
- Teaming-agreement workshare (7.14), counted at bid time, is not added after award: a teaming
  partner's work is committed through its own Subcontract package.
- Base ("the awarded price") = the 7.12 contract sum (Base lines of the awarded version's T10,
  sov.schedule); for the two construction categories less the T5 material cost, as at bid
  time (B71a). No T10 Base line = Unknown.
- 9.8 does not say whether check 13 may be marked: it is worked out only (no person's mark).
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from app.estimating import los
from app.estimating.los import _percent
from app.estimating.models import (
    Bid,
    ComplianceReq,
    EstimateLine,
    LosCategory,
    LosPerformer,
    LosRecord,
    SimilarlySituated,
)
from app.estimating.reports import ReportRefused
from app.estimating.sov import schedule
from app.purchasing.contracts import PackageKind
from app.purchasing.models import PoPackage, Vendor
from app.purchasing.subplan import COMMITTED, CommitLine, package_lines
from app.purchasing.vendors import names
from app.rules.contracts import Marker
from app.rules.tracked import Tracked, total


@dataclass(frozen=True)
class CommittedShare:
    """The committed share after award and its parts (fractions, like los.LosShare)."""

    applies: bool  # False: no LOS record, or its T1 row is Inapplicable
    category: str
    paid: Tracked  # committed to suppliers that are not similarly situated
    base: Tracked  # the contract sum (less materials for construction)
    share: Tracked  # paid ÷ base
    cap: Tracked
    unknown: tuple[str, ...]  # why the share is Unknown or Not verified
    not_applicable: str = ""

    @property
    def over(self) -> bool:
        return (
            self.share.value is not None
            and self.cap.value is not None
            and self.share.value > self.cap.value
        )


def _packages(bid: Bid, package_id: str | None) -> list[str]:
    ids = list(
        PoPackage.objects.filter(
            bid=bid, kind=PackageKind.SUBCONTRACT.value, status__in=COMMITTED
        ).values_list("package_id", flat=True)
    )
    if package_id and package_id not in ids:
        this = PoPackage.objects.filter(bid=bid, package_id=package_id).first()
        if this is not None and this.kind == PackageKind.SUBCONTRACT.value:
            ids.append(package_id)
    return sorted(ids)


def _status(line: CommitLine, vendors: dict[str, Vendor], statuses: dict[str, set[str]]) -> str:
    vendor = vendors.get(line.vendor_id)
    keys = names(vendor) if vendor is not None else {line.supplier.strip().casefold()}
    found = set().union(*(statuses.get(k, set()) for k in keys))
    return found.pop() if len(found) == 1 else SimilarlySituated.UNKNOWN.value


def _base(bid: Bid, category: LosCategory, why: list[str]) -> Tracked:
    try:
        contract = schedule(bid).contract_sum
    except ReportRefused:
        why.append("the bid has no award setup: the contract sum (7.12) is Unknown")
        return Tracked.unknown("no award setup")
    if contract.component_count == 0:
        why.append("the awarded version's T10 has no Base line: the contract sum is Unknown")
        return Tracked.unknown("no Base lines")
    base = contract.as_tracked()
    if category in los.CONSTRUCTION:
        materials = total(getattr(r, "mat_cost") for r in EstimateLine.objects.filter(bid=bid))  # noqa: B009
        base = base - materials.as_tracked()
    if base.value is None:
        why.append("the contract sum (less materials for construction) is Unknown")
    elif base.marker is Marker.NOT_VERIFIED:
        why.append("the contract sum is Not verified")
    return base


def committed_share(bid_id: uuid.UUID, package_id: str | None = None) -> CommittedShare:
    """The committed share, with package_id counted as if released (9.8 "after this release")."""
    bid = Bid.objects.get(bid_id=bid_id)
    record = LosRecord.objects.filter(bid=bid).select_related("cap_check").first()
    none = Tracked.unknown("no LOS record")
    if record is None:
        return CommittedShare(False, "", none, none, none, none, (), "no LOS record")
    cap = los.cap_of(record.cap_check)
    req = ComplianceReq.objects.filter(bid=bid, req_id=record.req_id).first()
    if req is not None and req.applicability == "Inapplicable":
        return CommittedShare(False, record.los_category, none, none, none, cap, (),
                              f"T1 row {record.req_id} is Inapplicable")  # fmt: skip
    category = LosCategory(record.los_category)
    statuses: dict[str, set[str]] = {}
    for name, status in LosPerformer.objects.filter(bid=bid).values_list(
        "performer", "similarly_situated"
    ):
        statuses.setdefault(name.strip().casefold(), set()).add(status)
    vendors = {v.vendor_id: v for v in Vendor.objects.filter(bid=bid)}
    why: list[str] = []
    amounts = []
    for line in package_lines(bid.bid_id, _packages(bid, package_id)):
        where = f"{line.package_id} {line.item_id}"
        if not line.supplier:
            why.append(f"{where} has no Selected quote: its supplier is Unknown")
            amounts.append(line.amount)
            continue
        status = _status(line, vendors, statuses)
        if status == SimilarlySituated.YES.value:
            continue
        if status != SimilarlySituated.NO.value:
            why.append(f"{line.supplier} ({where}): similarly situated status is Unknown")
            amounts.append(Tracked.unknown("similarly situated status Unknown"))
            continue
        if line.amount.marker is Marker.NOT_VERIFIED:
            why.append(f"{line.supplier} ({where}): amount is Not verified")
        elif line.amount.value is None and line.amount.marker is not Marker.NOT_APPLICABLE:
            why.append(f"{line.supplier} ({where}): amount is Unknown")
        amounts.append(line.amount)
    paid = total(amounts).as_tracked()
    if paid.marker is Marker.NOT_APPLICABLE:
        paid = Tracked.known_zero("nothing committed to suppliers that are not similarly situated")
    base = _base(bid, category, why)
    portion = paid / base if base.marker is not Marker.NOT_APPLICABLE else Tracked.unknown("base")
    return CommittedShare(True, category.value, paid, base, portion, cap, tuple(why))


def problems(bid: Bid, s: CommittedShare) -> tuple[list[str], list[str]]:
    """(failed, not verified) reasons, as los.problems() at bid time."""
    if not s.applies:
        rows = los.clause_rows(bid)
        if s.not_applicable == "no LOS record" and rows:
            ids = ", ".join(r.req_id for r in rows)
            return [], [f"T1 row {ids} names a limitations-on-subcontracting clause: record the "
                        "LOS category and cap (7.4f)"]  # fmt: skip
        return [], []
    unverified = list(s.unknown)
    if s.cap.value is None:
        unverified.append(f"cap is Unknown for {s.category}: enter it from the clause")
    elif s.cap.marker is Marker.NOT_VERIFIED:
        unverified.append(f"cap {_percent(s.cap)} for {s.category} is Not verified: check it on "
                          "the bid")  # fmt: skip
    if s.share.value is None:
        unverified.append("committed share is Unknown")
    if s.over:
        return [f"committed share {_percent(s.share)} would be over the cap {_percent(s.cap)}"], (
            unverified
        )
    return [], unverified


def check13(bid: Bid, package: PoPackage) -> tuple[str, list[str]]:
    """9.8 check 13 as ("Pass" | "Fail" | "Not verified", reasons) for releasechecks.py."""
    failed, unverified = problems(bid, committed_share(bid.bid_id, package.package_id))
    if failed:
        return "Fail", failed + unverified
    if unverified:
        return "Not verified", unverified
    return "Pass", []


def control_text(bid_id: uuid.UUID) -> str:
    """The Purchasing control block line: the committed share against the cap (7.4f)."""
    s = committed_share(bid_id)
    if not s.applies:
        bid = Bid.objects.get(bid_id=bid_id)
        failed, unverified = problems(bid, s)
        if unverified:
            return "Unknown – " + "; ".join(failed + unverified)
        if s.not_applicable == "no LOS record":
            return "No limitations-on-subcontracting clause"
        return f"Not applicable – {s.not_applicable}"
    text = f"{s.category}: committed share {_percent(s.share)} against the cap {_percent(s.cap)}"
    if s.over:
        text = f"Over the cap – {text}"
    if s.unknown:
        text += f" ({'; '.join(s.unknown)})"
    return text
