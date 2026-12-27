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
  automatic parts of check 9 (9.4: assessment missing or older than allowed) and check 18
  (7.4h) are not built.

B25b (plan, standing approval 2026-11-30):
- Check 10 "Form editions match those the solicitation requires" is linked to T11 (7.4c
  Form Edition Used: "must equal required or carry an explanation (T12 check 10)"): it
  passes only when its T12 row passes and every T11 form row of the latest version has a
  verified required edition (4D.4 D FormEdition regulatory_check) and uses it, or carries
  an explanation. A Pass is refused while a T11 row fails; N/A is refused while T11 has a
  form row.
- Check 17 (5.6): "the Authorized Official records that the price was arrived at
  independently ... The record is an approval record." record_independent_price() creates
  it (bid_approval) and records row 17 as Pass with its file; a plain Pass or N/A on 17 is
  refused, and the check passes only with the record on the latest version.
  TODO(design): 5.6 "Where the solicitation includes its own certificate, the check points
  to that T1 row instead": the record is still required and may name that T1 Req ID.
- 7.4c "Reopened By (Change ID)" and 7.3 reopening of affected T12 rows are not built; a
  new bid version (G-11) gets no seeded rows until copy-forward exists, and its checks fail.
"""

from __future__ import annotations

from collections.abc import Callable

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
from app.estimating.models import (
    T12_RESULTS,
    Bid,
    BidAction,
    BidApproval,
    BidVersion,
    ComplianceReq,
    PackageItem,
    RegulatoryCheck,
    ReleaseCheck,
)
from app.estimating.transitions import file_of, is_authorized_official
from app.rules.contracts import Marker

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
FORM_EDITIONS = "10"  # linked to the T11 form editions (B25b)
INDEPENDENT_PRICE = "17"  # the Authorized Official record (5.6, B25b)
# 7.3a.4 (B61a), qualifications-only versions: check 5 seeded N/A (a build rule, passes);
# check 6 seeded N/A that a bid-team member confirms; checks 15–21 marked by the
# Contracts Lead (Appendix B PD-17). A confirmed N/A on these skips their automatic parts.
FINAL_PRICE, BID_GUARANTEE = "05", "06"
NO_PRICE_REASON = "no price in this phase"
NO_SECURITY_REASON = (
    "N/A unless the phase requires bid security (7.3a.4); confirm this reason, or record "
    "the check when the solicitation requires bid security for this phase"
)
CONTRACTS_LEAD_MARKED = frozenset(f"{n}" for n in range(15, 22))
QUALIFICATIONS_NA = frozenset({FINAL_PRICE, BID_GUARANTEE}) | CONTRACTS_LEAD_MARKED


def _qualifications(version: BidVersion | None) -> bool:
    return version is not None and version.procurement_phase in evaluation.G3_PHASES


# Automatic parts of checks, registered by the block that builds them (check 15: B54b
# scopeterms). fn(bid) → a TestResult; anything but Passed refuses a Pass and fails the check.
Automatic = Callable[[Bid], TestResult]
AUTOMATIC: dict[str, Automatic] = {}


def register_automatic(check_id: str, fn: Automatic | None) -> None:
    """Register (or with None remove) the automatic part of a T12 check."""
    if fn is None:
        AUTOMATIC.pop(check_id, None)
    else:
        AUTOMATIC[check_id] = fn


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
    qualifications = {FINAL_PRICE: NO_PRICE_REASON, BID_GUARANTEE: NO_SECURITY_REASON}
    for check_id, text in zip(CHECK_IDS, CHECKS, strict=True):
        na = check_id in FEDERAL_ONLY and bid.bid_type not in FEDERAL_TYPES
        reason = _seed_reason(bid, check_id) if na else ""
        if _qualifications(version) and check_id in qualifications:
            na, reason = True, qualifications[check_id]
        ReleaseCheck.objects.create(
            bid=bid,
            version=version,
            check_id=check_id,
            check_text=text,
            result="N/A" if na else "",
            na_reason=reason,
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
    if _qualifications(latest_version(bid)) and check_id in QUALIFICATIONS_NA:
        found = _qualifications_refusal(bid, check_id, result, by, na_reason)
        if found is not None:
            return found
    if result == "Pass" and evidence is None:
        return {"evidence": "a Pass needs its Evidence Reference file"}
    if result == "Pass" and check_id in AUTOMATIC:
        auto = AUTOMATIC[check_id](bid)
        if auto.outcome is not Outcome.PASSED:
            return {"result": "; ".join(auto.reasons)}
    if check_id == INDEPENDENT_PRICE and result in ("Pass", "N/A"):
        return {"result": "check 17 passes only by the Authorized Official's record (5.6)"}
    if check_id == FORM_EDITIONS and result in ("Pass", "N/A"):
        problems = edition_problems(bid)
        if (
            result == "N/A"
            and PackageItem.objects.filter(bid=bid, version=latest_version(bid))
            .exclude(form_number="", form_edition_required="")
            .exists()
        ):
            return {"result": "the package index (T11) has form rows: check 10 applies"}
        if problems:
            return {"result": "; ".join(problems)}
    if result == "N/A":
        if not na_reason:
            return {"na_reason": "N/A needs a reason (7.4c)"}
        if check_id in FEDERAL_ONLY:
            if bid.bid_type in FEDERAL_TYPES:
                return {"result": "checks 7 to 9 apply to Federal and Defense bids (7.4c)"}
            if not DbRoleTable().holds(str(by.pk), Designation.CONTRACTS_LEAD):
                return {"result": "only the Contracts Lead confirms N/A on checks 7 to 9 (Q22)"}
    return {}


def _qualifications_refusal(
    bid: Bid, check_id: str, result: str, by: User, na_reason: str
) -> dict[str, str] | None:
    """7.3a.4 on a qualifications-only version: check 5 stays N/A; an N/A on checks 15–21
    is the Contracts Lead's mark. None: the usual rules decide."""
    if check_id == FINAL_PRICE:
        return {"result": f"check 5 is N/A on a qualifications-only version: {NO_PRICE_REASON}"}
    if result != "N/A":
        return None
    if not na_reason:
        return {"na_reason": "N/A needs a reason (7.4c)"}
    if check_id in CONTRACTS_LEAD_MARKED and not DbRoleTable().holds(
        str(by.pk), Designation.CONTRACTS_LEAD
    ):
        return {"result": "only the Contracts Lead marks checks 15 to 21 N/A (7.3a.4)"}
    return {}


def verified_editions(bid: Bid, version: BidVersion, required: dict[str, str]) -> set[str]:
    """The package item IDs (of required: ID → required edition text) whose required
    edition a FormEdition regulatory_check of this version verifies (4D.4 D: official
    source, section and url "Required to clear Not verified"; applies Yes; checked by and
    date; verified_value = the edition), checked against the version's current regulation
    baseline (B58a, regulatory.state: "a check with no baseline stays Not verified")."""
    from app.estimating import regulatory

    current = regulatory.current_ids(bid)
    found = RegulatoryCheck.objects.filter(
        bid=bid,
        version=version,
        subject_type="FormEdition",
        applies="Yes",
        package_item_id__in=list(required),
    ).select_related("baseline")
    return {
        c.package_item_id
        for c in found
        if c.verified_value
        and c.verified_value == required[c.package_item_id]
        and regulatory.state(c, current) == regulatory.VERIFIED
    }


def editions_recorded(bid: Bid) -> bool:
    """Whether the package index (T11) of the latest version has a form row at all (BS-018)."""
    return (
        PackageItem.objects.filter(bid=bid, version=latest_version(bid))
        .exclude(form_number="", form_edition_required="")
        .exists()
    )


def edition_problems(bid: Bid) -> list[str]:
    """Why the latest version's T11 form rows fail check 10 (empty = none fail); two
    set queries."""
    version = latest_version(bid)
    if version is None:
        return []
    forms = list(
        PackageItem.objects.filter(bid=bid, version=version)
        .exclude(form_number="", form_edition_required="")
        .order_by("pkg_item_id")
        .values_list(
            "pkg_item_id", "form_edition_required", "form_edition_used", "edition_explanation"
        )
    )
    verified = verified_editions(bid, version, {f[0]: f[1] for f in forms})
    problems = []
    for pid, required, used, explanation in forms:
        if pid not in verified:
            problems.append(f"{pid}: Form Edition Required is {Marker.NOT_VERIFIED.value}")
        elif used != required and not explanation.strip():
            problems.append(f"{pid}: Form Edition Used differs and carries no explanation")
    return problems


def _official_record(bid: Bid) -> bool:
    """An independent-price record on the latest version by a person who still holds the
    bid's Authorized Official designation."""
    version = latest_version(bid)
    rows = BidApproval.objects.filter(
        bid=bid, version=version, action=BidAction.INDEPENDENT_PRICE
    ).select_related("person")
    return any(is_authorized_official(bid, row.person) for row in rows)


def record_independent_price(
    bid: Bid, evidence_file_id: str, *, by: User, req_id: str = ""
) -> BidApproval:
    """Release check 17 (5.6): the bid's Authorized Official records that the price was
    arrived at independently. Creates the approval record and records row 17 as Pass with
    its file. Raises GridInputError."""
    version = latest_version(bid)
    evidence = file_of(bid, evidence_file_id)
    errors: dict[str, str] = {}
    if version is None:
        errors[""] = "the bid has no version"
    if not is_authorized_official(bid, by):
        errors[""] = "only the bid's Authorized Official records check 17 (5.6)"
    if evidence is None:
        errors["evidence"] = "the record needs an evidence file of this bid (5.4)"
    if req_id and not ComplianceReq.objects.filter(bid=bid, req_id=req_id).exists():
        errors["req_id"] = f"no T1 row {req_id} on this bid"
    if errors or version is None or evidence is None:
        raise GridInputError(errors)
    with transaction.atomic(), audit_context(person=str(by.pk), source="user"):
        record = BidApproval.objects.create(
            bid=bid,
            version=version,
            action=BidAction.INDEPENDENT_PRICE,
            person=by,
            official_name=by.get_full_name() or by.username,
            designation=Designation.AUTHORIZED_OFFICIAL.value,
            on=timezone.localdate(),
            evidence=evidence,
            req_id=req_id,
            created_by=by,
        )
        row = ReleaseCheck.objects.get(bid=bid, version=version, check_id=INDEPENDENT_PRICE)
        row.result, row.na_reason, row.evidence = "Pass", "", evidence
        row.checked_by, row.check_date, row.updated_by = by, timezone.localdate(), by
        row.save()
    return record


def _check(check_id: str) -> evaluation.Check:
    def run(bid: Bid) -> TestResult:
        result = _row_result(bid, check_id)
        if result.outcome is not Outcome.PASSED:
            return result
        if check_id in QUALIFICATIONS_NA and _qualifications_na(bid, check_id):
            return result
        if check_id == FORM_EDITIONS:
            problems = edition_problems(bid)
            if problems:
                return TestResult(Outcome.FAILED, tuple(problems))
        if check_id in AUTOMATIC:
            auto = AUTOMATIC[check_id](bid)
            if auto.outcome is not Outcome.PASSED:
                return auto
        if check_id == INDEPENDENT_PRICE and not _official_record(bid):
            return TestResult(Outcome.FAILED, ("no Authorized Official record (5.6)",))
        return result

    return run


def _qualifications_na(bid: Bid, check_id: str) -> bool:
    version = latest_version(bid)
    return (
        _qualifications(version)
        and ReleaseCheck.objects.filter(
            bid=bid, version=version, check_id=check_id, result="N/A"
        ).exists()
    )


def _row_result(bid: Bid, check_id: str) -> TestResult:
    version = latest_version(bid)
    row = (
        None
        if version is None
        else ReleaseCheck.objects.filter(bid=bid, version=version, check_id=check_id)
        .values("result", "checked_by_id", "na_reason")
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
        if checked_by is None and check_id == FINAL_PRICE and _qualifications(version):
            return TestResult.passed()  # 7.3a.4: seeded N/A, "no price in this phase"
        if checked_by is None:
            return TestResult(
                Outcome.NOT_VERIFIED,
                ("seeded N/A: the Contracts Lead confirms the reason (Appendix B Q22)",),
            )
        return TestResult.passed()
    return TestResult(Outcome.NOT_VERIFIED, ("not checked yet",))


def load() -> None:
    """Called by apps.py: register the 21 checks (holds=True: anything but Passed is a
    HOLD reason, 5.3). TODO(design): 7.4c names no owner per check: "Unknown"."""
    for check_id, text in zip(CHECK_IDS, CHECKS, strict=True):
        evaluation.register(
            evaluation.Kind.RELEASE, check_id, _check(check_id), name=text, holds=True
        )
