"""9.8 release checklist, seeded per PO or subcontract package: checks 1 to 15 (B52b).

9.8: "Release checklist, seeded per package. Each check must pass, or be marked Not applicable
with a reason, before READY FOR AUTHORIZED RELEASE (gate G-15)." Each result is worked out
from the records every time it is read (nothing is cached), and a person's mark is kept on
the package's PoReleaseCheck row:

- Pass, Fail (with reasons) or Not verified (the record that would prove it is missing or not
  built yet) come from the records. Not applicable is either derived (check 6 on a PO, or on
  a bid with no CUI or FCI) or a person's mark with a reason.
- mark(): a person marks a check Not applicable with a reason, or Confirmed with a reason
  (and an evidence file where the check names one) when the check's records are not built
  yet (checks 1, 8, 9, 10, 12 to 15). A computed Fail is never overridden by a mark: fix the
  reasons first. Checks 2, 3 and 11 cannot be marked Not applicable.
- passed() / failed(): the gate G-15 view; failed() lists each check that neither passes nor
  is Not applicable, with its reasons ("Failed checks listed on the package", 4D.5).

Sources: check 2 awardrecord.problems(); check 3 core.timing.check3_setting() and each
supplier's vendor.sam_checked_date / sam_exclusion_status; check 4 qualification.current();
check 5 flowdowns.flowdowns(); check 6 SubCmmc records; check 7 submittals.release_blockers();
check 11 the award record's approval against the package's current value and tier;
check 13 losrelease.check13() (7.4f committed share against the cap, B71b);
check 15 the bid's FASCSA checks and the package's newest FASCSA search (estimating fascsa,
B73c): Not applicable when no FASCSA clause applies, Not verified while applicability or the
review interval is not verified, Fail with no search, an order found, or a search older than
the interval. record_fascsa_search() records a package's re-check; fascsa_due() lists the open
packages (not CLOSED or WITHDRAWN) whose check 15 fails, like the SAM.gov re-check.

TODO(design): 9.8 check 1 "Scope matches the award setup (7.12) and the scope assignment
(7.4f)" names no comparison: it fails while the award setup is not accepted, otherwise it is
Not verified until a person confirms the match.
TODO(design): 9.8 check 8: Appendix B / 4D.3 have no buyout variance threshold and there is
no variance-approval record: Not verified until a Pricing Approver confirms the review.

B75b (9.1, AT-P27): while a package is provisional (an approved at-risk request, award setup not
yet accepted: atrisk.provisional) checks 1 and 2 are Not applicable - at risk and cannot be
marked, check 11 passes on the request's approvals, and gate G-15 also lists the at-risk cap
(atrisk.blocking). Once the award setup is accepted, checks 1 and 2 run as for any package.

Check 12 (B75a) is worked out from consent.result(); gate G-15 also lists each Open Ethics
concern naming the package (ethicsconcern.blocking, 5.6, AT-P25).

Check 14 (B75c) is worked out from packageterms.check14 (9.8a): no package_terms record is Not
verified (a person may still mark it Not applicable), a Different or Unknown material row or a
payment-terms conflict without the Contracts Lead's approval is Fail (no mark hides it).

TODO(design): checks 9 (bonds and insurance received) and 10 (cost or pricing data, 7.5b) have
no records yet: Not verified until a person confirms with evidence (9) or marks Not applicable.
A person may still mark check 12 Not applicable while it is Not verified (as check 15).
Check 15 (B73c) passes only from its records; a person may still mark it Not applicable
while it is Not verified.
TODO(design): 9.4 "each package's items are screened in Purchasing": one search record per
package (not per item); who records it is not stated (any bid-team member, as other checks).
Check 13 (B71b) is worked out from the limitations-on-subcontracting record (losrelease.check13:
Pass when no clause applies); 9.8 does not say it may be marked, so no mark changes it.
TODO(design): 9.4 / 9.8 check 6 "a sub that will receive CUI or FCI" is not a package field:
it applies to a Subcontract package of a bid recorded as holding CUI or FCI (5.5 categories);
a person marks Not applicable when the sub will receive none. The CMMC level the contract
requires is not compared (no such record): a recorded status with evidence passes.
B104: 9.7 "qualification requirements by package type" is the company setting in
qualrequirements; a package with no needed qualification kinds is still Not verified for
check 4 (a person may mark it Not applicable).
TODO(design): 9.8 does not say which checks may be Not applicable: 2, 3 and 11 are refused
(the award record, the SAM.gov re-check and authority apply to every package; AT-P26).
TODO(design): 9.8 does not say whether a mark lapses when the records change: marks stay until
a person re-marks the check.
"""

import uuid
from dataclasses import dataclass
from datetime import date
from enum import StrEnum

from django.db import transaction
from django.utils import timezone

from app.core import thresholds
from app.core.access import DbRoleTable
from app.core.audit import audit_context
from app.core.contracts import Designation
from app.core.models import User
from app.core.timing import check3_setting
from app.estimating import fascsa
from app.estimating.models import FASCSA_FOUND, AwardSetup, Bid, BidCategory, FascsaSearch
from app.estimating.transitions import file_of
from app.purchasing import (
    atrisk,
    awardrecord,
    changeimpact,
    consent,
    ethicsconcern,
    losrelease,
    packageterms,
    qualification,
)
from app.purchasing.contracts import FlowdownApplies, PackageKind
from app.purchasing.flowdowns import _open, flowdowns
from app.purchasing.models import (
    AwardRecord,
    CheckMark,
    PoPackage,
    PoReleaseCheck,
    PurchasingItem,
    SubCmmc,
    Vendor,
)
from app.purchasing.submittals import release_blockers
from app.purchasing.vendors import SAM_EXCLUDED
from app.rules.categories import InformationCategory
from app.rules.status import PoStatus

SOURCE = "Release checklist"  # change_log source (6.1)
CMMC_PREFIX = "CMM-"

TITLES: dict[int, str] = {
    1: "Scope matches the award setup and the scope assignment",
    2: "Award record approved",
    3: "SAM.gov exclusion re-checked within the re-check window",
    4: "Vendor qualification current",
    5: "Flowdowns listed, with recipient acceptance evidence",
    6: "CMMC status and assessment evidence for a sub receiving CUI or FCI",
    7: "Submittal release conditions met",
    8: "Buyout variance reviewed; flagged variances approved by the Pricing Approver",
    9: "Bonds and insurance received, where required",
    10: "Cost or pricing data received and analysed, where required",
    11: "Approver within authority",
    12: "Consent to subcontract or advance notification obtained, where required",
    13: "Limitations-on-subcontracting share within the cap",
    14: "Package terms reviewed",
    15: "FASCSA search made within the interval, where it applies",
}
CONFIRMABLE = frozenset({1, 8, 9, 10})  # records not built yet
COMPUTED_ONLY = frozenset({13})  # B71b: no person's mark (TODO(design), see losrelease)
EVIDENCE_NEEDED = frozenset({9})  # "received"
CONFIRMER = {8: Designation.PRICING_APPROVER.value}
ALWAYS_APPLIES = frozenset({2, 3, 11})
NOT_BUILT = "no record for this check yet: a person confirms it or marks it Not applicable"


class Result(StrEnum):
    PASS = "Pass"  # noqa: S105 (a check result, not a password)
    FAIL = "Fail"
    NOT_VERIFIED = "Not verified"
    NOT_APPLICABLE = "Not applicable"


class ReleaseCheckRefused(ValueError):
    """A mark or a CMMC record was refused; the message says why."""


@dataclass(frozen=True)
class CheckRow:
    """One check as shown on the package: the result, its reasons, and the mark if any."""

    check_no: int
    title: str
    result: Result
    reasons: tuple[str, ...]
    mark: str
    marked_by: str
    mark_reason: str

    @property
    def ok(self) -> bool:
        return self.result in (Result.PASS, Result.NOT_APPLICABLE)


type Computed = tuple[Result, list[str]]


def _verdict(reasons: list[str]) -> Computed:
    return (Result.FAIL, reasons) if reasons else (Result.PASS, [])


def _check1(bid: Bid, package_id: str) -> Computed:
    if atrisk.provisional(bid.bid_id, package_id):
        return Result.NOT_APPLICABLE, [atrisk.NA_AT_RISK]
    setup = AwardSetup.objects.filter(bid=bid).first()
    if setup is None or setup.accepted_by_id is None:
        return Result.FAIL, ["the award setup (7.12) is not accepted"]
    return Result.NOT_VERIFIED, ["a person confirms the scope against the award setup"]


def _check3(bid: Bid, package_id: str, today: date) -> Computed:
    window = check3_setting(today)
    if isinstance(window, str):
        return Result.FAIL, [window]
    used = qualification.suppliers(bid.bid_id, package_id)
    if not used:
        return Result.FAIL, ["no Selected supplier"]
    reasons = []
    for name, vendor_id in used:
        vendor = Vendor.objects.filter(bid=bid, vendor_id=vendor_id).first() if vendor_id else None
        if vendor is None:
            reasons.append(f"{name}: not on the Vendors list, no SAM.gov check recorded")
        elif vendor.sam_exclusion_status == SAM_EXCLUDED:
            reasons.append(f"{name}: excluded in SAM.gov")
        elif vendor.sam_checked_date is None:
            reasons.append(f"{name}: SAM.gov exclusion not checked")
        elif (today - vendor.sam_checked_date).days > window:
            reasons.append(
                f"{name}: SAM.gov checked {vendor.sam_checked_date.isoformat()}, "
                f"older than the {window}-day re-check window"
            )
    return _verdict(reasons)


def _check4(bid: Bid, package_id: str, today: date) -> Computed:
    if not qualification.package_state(bid.bid_id, package_id, today):
        return Result.NOT_VERIFIED, ["no qualification needs recorded for the package"]
    ok, reasons = qualification.current(bid.bid_id, package_id, today)
    return (Result.PASS, []) if ok else (Result.FAIL, reasons)


def _check5(bid: Bid, package_id: str) -> Computed:
    due = changeimpact.due_text(bid.bid_id, package_id)  # 7.13: a change altered a clause
    if due:
        return Result.FAIL, due
    rows = flowdowns(bid.bid_id, package_id)
    if not rows:
        return Result.NOT_VERIFIED, ["no flowdowns listed for the package"]
    reasons = []
    for r in rows:
        if r.applies == FlowdownApplies.NOT_VERIFIED.value:
            reasons.append(f"{r.flowdown_id} {r.clause_number}: applicability Not verified")
        elif r.applies == FlowdownApplies.YES.value and not r.acceptance_evidence:
            reasons.append(f"{r.flowdown_id} {r.clause_number}: no recipient acceptance evidence")
    return _verdict(reasons)


def _check6(bid: Bid, package: PoPackage) -> Computed:
    if package.kind != PackageKind.SUBCONTRACT.value:
        return Result.NOT_APPLICABLE, ["a PO, not a subcontract (9.4)"]
    held = set(BidCategory.objects.filter(bid=bid).values_list("category", flat=True))
    if not held & {InformationCategory.CUI.value, InformationCategory.FCI.value}:
        return Result.NOT_APPLICABLE, ["the bid holds no CUI or FCI"]
    used = qualification.suppliers(bid.bid_id, package.package_id)
    if not used:
        return Result.FAIL, ["no Selected subcontractor"]
    reasons = []
    for name, vendor_id in used:
        record = (
            SubCmmc.objects.filter(bid=bid, vendor_id=vendor_id).order_by("-created_at").first()
            if vendor_id
            else None
        )
        if record is None:
            reasons.append(f"{name}: no recorded CMMC status and assessment evidence")
    return _verdict(reasons)


def _check7(bid: Bid, package_id: str) -> Computed:
    ids = PurchasingItem.objects.filter(bid=bid, package_id=package_id).values_list(
        "item_id", flat=True
    )
    return _verdict([f"{i}: {why}" for i in sorted(ids) for why in release_blockers(bid.bid_id, i)])


def _check11(bid: Bid, package_id: str) -> Computed:
    if atrisk.provisional(bid.bid_id, package_id):  # 9.1: the approvals are the authority
        return Result.PASS, []
    record = AwardRecord.objects.filter(bid=bid, package_id=package_id).first()
    if record is None or record.approved_by_id is None:
        return Result.FAIL, ["award record not approved"]
    value = awardrecord.package_value(bid.bid_id, package_id)
    if value.value is None:
        return Result.FAIL, [f"package value Unknown ({value.reason})"]
    tier = thresholds.tier_for(bid.business_unit_id, value.value)
    if tier is None:
        return Result.FAIL, [f"no approval tier covers {value.value:.2f}"]
    needed = tier.approver_designation
    if needed != record.approver_designation and not DbRoleTable().holds(
        str(record.approved_by_id), needed
    ):
        return Result.FAIL, [
            f"package value {value.value:.2f} is now in tier {tier.tier_no} ({needed}); "
            f"approved at {record.approved_value:.2f} by a {record.approver_designation}"
        ]
    return Result.PASS, []


def _check15(bid: Bid, package_id: str, today: date) -> Computed:
    answer, why = fascsa.applies(bid)
    if answer == "No":
        return Result.NOT_APPLICABLE, ["no FASCSA provision or clause applies (9.4)"]
    if answer != "Yes":
        return Result.NOT_VERIFIED, why
    days, reason = fascsa.interval_days(bid)
    if days is None:
        return Result.NOT_VERIFIED, [reason]
    search = fascsa.latest_search(bid, package_id)
    if search is None:
        return Result.FAIL, ["no FASCSA search recorded for the package"]
    if search.result == FASCSA_FOUND:
        return Result.FAIL, [f"{search.search_id} found FASCSA order {search.order_ref}"]
    if (today - search.searched_on).days > days:
        return Result.FAIL, [
            f"FASCSA search {search.searched_on.isoformat()}, older than the {days}-day "
            "interval the clause states"
        ]
    return Result.PASS, []


def _compute(bid: Bid, package: PoPackage, no: int, today: date) -> Computed:
    pid = package.package_id
    match no:
        case 1:
            return _check1(bid, pid)
        case 2:
            if atrisk.provisional(bid.bid_id, pid):
                return Result.NOT_APPLICABLE, [atrisk.NA_AT_RISK]
            return _verdict(awardrecord.problems(bid.bid_id, pid))
        case 3:
            return _check3(bid, pid, today)
        case 4:
            return _check4(bid, pid, today)
        case 5:
            return _check5(bid, pid)
        case 6:
            return _check6(bid, package)
        case 7:
            return _check7(bid, pid)
        case 11:
            return _check11(bid, pid)
        case 12:
            answer, reasons = consent.result(bid.bid_id, pid)  # B75a
            return Result(answer), reasons
        case 13:
            outcome, why = losrelease.check13(bid, package)
            return Result(outcome), why
        case 14:
            answer, reasons = packageterms.check14(bid.bid_id, pid)  # B75c, 9.8a
            return Result(answer), reasons
        case 15:
            return _check15(bid, pid, today)
    return Result.NOT_VERIFIED, [NOT_BUILT]


def _package(bid: Bid, package_id: str) -> PoPackage:
    package = PoPackage.objects.filter(bid=bid, package_id=package_id).first()
    if package is None:
        raise ReleaseCheckRefused(f"{package_id} is not a package of this bid")
    return package


def seed(bid: Bid, package_id: str, user: User) -> None:
    """The package's 15 checklist rows (9.8 "seeded per package"); existing rows are kept."""
    have = set(
        PoReleaseCheck.objects.filter(bid=bid, package_id=package_id).values_list(
            "check_no", flat=True
        )
    )
    for n in sorted(set(TITLES) - have):  # one by one: each row is change-logged (B12)
        PoReleaseCheck.objects.create(bid=bid, package_id=package_id, check_no=n, created_by=user)


def checklist(bid_id: uuid.UUID, package_id: str, today: date | None = None) -> list[CheckRow]:
    """Checks 1 to 15 of the package, each worked out now, with the person's mark."""
    bid = Bid.objects.get(bid_id=bid_id)
    package = _package(bid, package_id)
    day = timezone.localdate() if today is None else today
    marks = {r.check_no: r for r in PoReleaseCheck.objects.filter(bid=bid, package_id=package_id)}
    rows = []
    for no, title in TITLES.items():
        result, reasons = _compute(bid, package, no, day)
        row = marks.get(no)
        mark = row.mark if row else ""
        if (
            result is not Result.FAIL
            and result is not Result.PASS
            and mark
            and no not in COMPUTED_ONLY
        ):
            result = Result.PASS if mark == CheckMark.CONFIRMED.value else Result.NOT_APPLICABLE
            reasons = [f"{mark}: {row.reason}"] if row else reasons
        rows.append(CheckRow(no, title, result, tuple(reasons), mark,
                             str(row.marked_by_id or "") if row else "",
                             row.reason if row else ""))  # fmt: skip
    return rows


def failed(bid_id: uuid.UUID, package_id: str, today: date | None = None) -> list[str]:
    """Gate G-15: each check that neither passes nor is Not applicable, with its reasons."""
    out = []
    for r in checklist(bid_id, package_id, today):
        if not r.ok:
            why = f" ({'; '.join(r.reasons)})" if r.reasons else ""
            out.append(f"Check {r.check_no} {r.title}: {r.result}{why}")
    out.extend(ethicsconcern.blocking(bid_id, package_id))  # 5.6 (B75a, AT-P25)
    out.extend(atrisk.blocking(bid_id, package_id))  # 9.1 (B75b, AT-P27)
    return out


def passed(bid_id: uuid.UUID, package_id: str, today: date | None = None) -> bool:
    return not failed(bid_id, package_id, today)


def mark(
    bid_id: uuid.UUID,
    package_id: str,
    check_no: int,
    how: CheckMark,
    *,
    by: str,
    reason: str,
    evidence_file_id: str | None = None,
    today: date | None = None,
) -> PoReleaseCheck:
    """A person marks one check Not applicable or Confirmed, with a reason (9.8)."""
    bid, user = _open(bid_id, by)
    package = _package(bid, package_id)
    how = CheckMark(how)
    if check_no not in TITLES:
        raise ReleaseCheckRefused("release checks are numbered 1 to 15")
    if not reason.strip():
        raise ReleaseCheckRefused("give the reason for the mark")
    if check_no in COMPUTED_ONLY:
        raise ReleaseCheckRefused(
            f"check {check_no} is worked out from the limitations-on-subcontracting record (7.4f)"
        )
    if check_no in (1, 2) and atrisk.provisional(bid_id, package_id):
        raise ReleaseCheckRefused(f"check {check_no} is Not applicable - at risk (9.1): not marked")
    if how is CheckMark.NOT_APPLICABLE and check_no in ALWAYS_APPLIES:
        raise ReleaseCheckRefused(f"check {check_no} applies to every package")
    if how is CheckMark.CONFIRMED and check_no not in CONFIRMABLE:
        raise ReleaseCheckRefused(f"check {check_no} passes only from its records")
    needed = CONFIRMER.get(check_no) if how is CheckMark.CONFIRMED else None
    if needed and not DbRoleTable().holds(str(user.pk), needed):
        raise ReleaseCheckRefused(f"check {check_no} is confirmed by a {needed}")
    evidence = file_of(bid, evidence_file_id) if evidence_file_id else None
    if evidence_file_id and evidence is None:
        raise ReleaseCheckRefused("the evidence must be a current file of this bid")
    if how is CheckMark.CONFIRMED and check_no in EVIDENCE_NEEDED and evidence is None:
        raise ReleaseCheckRefused(f"check {check_no} is confirmed with its evidence file")
    day = timezone.localdate() if today is None else today
    result, reasons = _compute(bid, package, check_no, day)
    if result is Result.FAIL:
        raise ReleaseCheckRefused(f"check {check_no} fails: {'; '.join(reasons)}")
    with transaction.atomic(), audit_context(person=by, source=SOURCE, reason=reason.strip()):
        seed(bid, package_id, user)
        row = PoReleaseCheck.objects.select_for_update().get(
            bid=bid, package_id=package_id, check_no=check_no
        )
        row.mark, row.reason, row.evidence = how.value, reason.strip(), evidence
        row.marked_by, row.marked_at, row.updated_by = user, timezone.now(), user
        row.save()
        return row


def record_cmmc(
    bid_id: uuid.UUID, vendor_id: str, status: str, *, by: str, evidence_file_id: str
) -> SubCmmc:
    """Record a sub's CMMC status with its assessment evidence (9.4, check 6)."""
    bid, user = _open(bid_id, by)
    if not Vendor.objects.filter(bid=bid, vendor_id=vendor_id).exists():
        raise ReleaseCheckRefused(f"{vendor_id} is not a vendor of this bid")
    if not status.strip():
        raise ReleaseCheckRefused("record the CMMC status")
    evidence = file_of(bid, evidence_file_id)
    if evidence is None:
        raise ReleaseCheckRefused("the assessment evidence must be a current file of this bid")
    with transaction.atomic(), audit_context(person=by, source=SOURCE):
        ids = SubCmmc.objects.filter(bid=bid).values_list("cmmc_id", flat=True)
        numbers = [int(i[len(CMMC_PREFIX) :]) for i in ids if i[len(CMMC_PREFIX) :].isdecimal()]
        return SubCmmc.objects.create(
            bid=bid, cmmc_id=f"{CMMC_PREFIX}{max(numbers, default=0) + 1:04d}",
            vendor_id=vendor_id, status=status.strip(), evidence=evidence, created_by=user,
        )  # fmt: skip


def record_fascsa_search(
    bid_id: uuid.UUID,
    package_id: str,
    *,
    by: str,
    searched_on: date,
    result: str,
    order_ref: str = "",
    evidence_file_id: str | None = None,
    note: str = "",
) -> FascsaSearch:
    """Record a package's SAM.gov "FASCSA order" search (9.4 re-check, check 15)."""
    bid, user = _open(bid_id, by)
    _package(bid, package_id)
    return fascsa.save_search(
        bid, user, searched_on=searched_on, result=result, order_ref=order_ref,
        evidence_file_id=evidence_file_id, note=note, package_id=package_id,
    )  # fmt: skip


def fascsa_due(bid_id: uuid.UUID, today: date | None = None) -> list[tuple[str, list[str]]]:
    """Open packages (not CLOSED or WITHDRAWN) whose FASCSA re-check fails check 15 (9.4)."""
    bid = Bid.objects.get(bid_id=bid_id)
    day = timezone.localdate() if today is None else today
    closed = (PoStatus.CLOSED.value, PoStatus.WITHDRAWN.value)
    out = []
    for package in (
        PoPackage.objects.filter(bid=bid).exclude(status__in=closed).order_by("package_id")
    ):
        result, reasons = _check15(bid, package.package_id, day)
        if result is Result.FAIL:
            out.append((package.package_id, reasons))
    return out
