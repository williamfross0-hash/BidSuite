"""The T12 release checklist (block B25a; design 7.4c T12, 5.3, 5.6, 7.4h, 9.4).

7.4c: "Objective checks before the Authorized Official releases the bid." The 21 Product 3
Word T12 checks are seeded on the bid's Initial version (seed(), called by
snapshots.take_snapshots) and each is registered as a release check with the evaluation
service (B18b), so the bid stays on HOLD until every check passes (5.3: "READY only when
the release checklist passes"). A row is written only by record_check(); the person and
the day are recorded as Checked By and Date.

7.4c: "Checks 7 and 8 apply to Federal and Defense bids. Check 9 applies to Federal and
Defense bids and to any bid whose solicitation requires CMMC status or a NIST SP 800-171
assessment. On other bids each of checks 7 to 9 is seeded with result N/A and a written
reason that the Contracts Lead confirms (Appendix B Q22). They are never silently passed."

Build choices (B25a plan, standing approval 2026-11-30), each TODO(design):
- 7.4c gives no Check ID values: the checks are "01" to "21" (sorted in order).
- 7.4c and the Word T12 give no Evidence Required text: seeded blank (Unknown).
- 7.4c "Result (Pass/Fail/N/A)" says nothing about evidence for Pass: Pass needs an
  Evidence Reference file of the bid. Who records a result is not stated: a bid-team
  member; an N/A on checks 7 to 9 only by the Contracts Lead (Q22).
- 7.4c does not say a check runs by itself: every result is recorded by a person. The
  automatic parts of check 9 (9.4: assessment missing or older than allowed), check 17
  (5.6: an Authorized Official approval record, B25b) and check 18 (7.4h) are not built.
- 7.4c "Reopened By (Change ID)" and 7.3 reopening of affected T12 rows are not built; a
  new bid version (G-11) gets no seeded rows until copy-forward exists, and its checks fail.
"""

from __future__ import annotations

from django.db import transaction
from django.utils import timezone

from app.core.access import DbRoleTable
from app.core.audit import audit_context
from app.core.contracts import Designation
from app.core.models import BidFile, User
from app.estimating import evaluation
from app.estimating.acceptance import Outcome, TestResult
from app.estimating.contracts import BidType
from app.estimating.grids import GridInputError, team_people
from app.estimating.models import T12_RESULTS, Bid, BidVersion, ReleaseCheck

# 7.4c "Seed rows (Product 3 Word T12, 21 checks)", word for word.
CHECKS: tuple[str, ...] = (
    "Every SF 30 amendment or addendum acknowledged.",
    "Official posting rechecked within the last day before release.",
    "No material Not verified rows in the compliance matrix.",
    "Second review done by someone other than the preparer.",
    "Final price approved by the Pricing Approver.",
    "Bid guarantee (SF 24 penal sum or other form) at least the amount the solicitation's "
    "bid-guarantee rule requires for the final offer.",
    "Legal name, UEI and SAM.gov registration current and matching.",
    "Representations and certifications current in SAM.gov.",
    "Required CMMC level, NIST SP 800-171 assessment and flowdowns confirmed for the solicitation.",
    "Form editions match those the solicitation requires.",
    "Format, page limits and copies checked.",
    "Delivery method, deadline and time zone confirmed.",
    "Signed by the Authorized Official.",
    "Every qualification, past-performance and capability claim has cited evidence.",
    "Exclusions, qualifications and substitutions only where the solicitation permits them.",
    "Every plug approved, its exposure carried in the risk log, and none hidden as a quote.",
    "Price arrived at independently (Authorized Official record).",
    "Required state and local certifications signed; participation goals met or good-faith "
    "efforts documented.",
    "Offeror eligible for the set-aside and NAICS size standard, with the representation and "
    "any certification current.",
    "Subcontracting plan included where the solicitation requires one.",
    "FASCSA representation completed and SAM.gov searched for FASCSA orders where the "
    "solicitation includes the provision.",
)
CHECK_IDS: tuple[str, ...] = tuple(f"{n:02d}" for n in range(1, len(CHECKS) + 1))
FEDERAL_ONLY = frozenset({"07", "08", "09"})  # 7.4c: N/A on other bids, Contracts Lead confirms
FEDERAL_TYPES = frozenset({BidType.FEDERAL.value, BidType.DEFENSE.value})


def _seed_reason(bid: Bid, check_id: str) -> str:
    applies = "Checks 7 and 8 apply" if check_id != "09" else "Check 9 applies"
    extra = (
        ""
        if check_id != "09"
        else ", or where the solicitation requires CMMC status or a NIST SP 800-171 assessment"
    )
    return (
        f"Seeded N/A: {applies} to Federal and Defense bids{extra} (7.4c); this bid's type is "
        f"{BidType(bid.bid_type).label()}. The Contracts Lead confirms this reason "
        "(Appendix B Q22)."
    )


def seed(version: BidVersion, *, by: User) -> None:
    """The 21 T12 rows of a version (inside the caller's transaction)."""
    bid = version.bid
    for check_id, text in zip(CHECK_IDS, CHECKS, strict=True):
        na = check_id in FEDERAL_ONLY and bid.bid_type not in FEDERAL_TYPES
        ReleaseCheck.objects.create(
            bid=bid,
            version=version,
            check_id=check_id,
            check_text=text,
            result="N/A" if na else "",
            na_reason=_seed_reason(bid, check_id) if na else "",
            created_by=by,
        )


def latest_version(bid: Bid) -> BidVersion | None:
    return bid.versions.order_by("-seq").first()


def rows(bid: Bid) -> list[ReleaseCheck]:
    """The latest version's T12 rows, in check order."""
    version = latest_version(bid)
    if version is None:
        return []
    return list(ReleaseCheck.objects.filter(bid=bid, version=version).order_by("check_id"))


def record_check(
    bid: Bid,
    check_id: str,
    *,
    result: str,
    by: User,
    evidence: BidFile | None = None,
    na_reason: str = "",
    evidence_required: str | None = None,
) -> ReleaseCheck:
    """Record a T12 result on the latest version. Raises GridInputError (one message per
    refused column) when a rule refuses it."""
    version = latest_version(bid)
    row = (
        None
        if version is None
        else ReleaseCheck.objects.filter(bid=bid, version=version, check_id=check_id).first()
    )
    if row is None:
        raise GridInputError({"check_id": f"no release check {check_id} on the latest version"})
    errors = _refusals(bid, check_id, result, by, evidence, na_reason.strip())
    if errors:
        raise GridInputError(errors)
    with transaction.atomic(), audit_context(person=str(by.pk), source="user"):
        row.result = result
        row.na_reason = na_reason.strip() if result == "N/A" else ""
        row.evidence = evidence
        if evidence_required is not None:
            row.evidence_required = evidence_required
        row.checked_by = by if result else None
        row.check_date = timezone.localdate() if result else None
        row.updated_by = by
        row.save()
    return row


def _refusals(
    bid: Bid, check_id: str, result: str, by: User, evidence: BidFile | None, na_reason: str
) -> dict[str, str]:
    if result not in ("", *T12_RESULTS):
        return {"result": "Pass, Fail, N/A or blank"}
    if by not in team_people(bid):
        return {"": "only the bid team records release checks"}
    if evidence is not None and evidence.bid_ref != str(bid.bid_id):
        return {"evidence": "not a file of this bid"}
    if result == "Pass" and evidence is None:
        return {"evidence": "a Pass needs its Evidence Reference file"}
    if result == "N/A":
        if not na_reason:
            return {"na_reason": "N/A needs a reason (7.4c)"}
        if check_id in FEDERAL_ONLY:
            if bid.bid_type in FEDERAL_TYPES:
                return {"result": "checks 7 to 9 apply to Federal and Defense bids (7.4c)"}
            if not DbRoleTable().holds(str(by.pk), Designation.CONTRACTS_LEAD):
                return {"result": "only the Contracts Lead confirms N/A on checks 7 to 9 (Q22)"}
    return {}


def _check(check_id: str) -> evaluation.Check:
    def run(bid: Bid) -> TestResult:
        version = latest_version(bid)
        row = (
            None
            if version is None
            else ReleaseCheck.objects.filter(bid=bid, version=version, check_id=check_id)
            .values("result", "checked_by_id")
            .first()
        )
        if row is None:
            return TestResult(Outcome.FAILED, ("no T12 row on the latest bid version",))
        result, checked_by = row["result"], row["checked_by_id"]
        if result == "Pass":
            return TestResult.passed()
        if result == "Fail":
            return TestResult(Outcome.FAILED, ("recorded as Fail",))
        if result == "N/A":
            if check_id in FEDERAL_ONLY and bid.bid_type in FEDERAL_TYPES:
                return TestResult(
                    Outcome.FAILED, ("N/A is not allowed on a Federal or Defense bid (7.4c)",)
                )
            if checked_by is None:
                return TestResult(
                    Outcome.NOT_VERIFIED,
                    ("seeded N/A: the Contracts Lead confirms the reason (Appendix B Q22)",),
                )
            return TestResult.passed()
        return TestResult(Outcome.NOT_VERIFIED, ("not checked yet",))

    return run


def load() -> None:
    """Called by apps.py: register the 21 checks (holds=True: anything but Passed is a
    HOLD reason, 5.3). TODO(design): 7.4c names no owner per check: "Unknown"."""
    for check_id, text in zip(CHECK_IDS, CHECKS, strict=True):
        evaluation.register(
            evaluation.Kind.RELEASE, check_id, _check(check_id), name=text, holds=True
        )
