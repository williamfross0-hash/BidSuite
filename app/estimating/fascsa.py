"""FASCSA screen and T12 release check 21 (block B73c; design 9.4, 7.4c T12 check 21,
Appendix A check 21; AT-P22 with Purchasing's 9.8 check 15).

9.4: "When the solicitation or contract includes the FASCSA provision or clause, the offeror
representation is a T1 row (release check 21) and each package's items are screened in
Purchasing. As checked on 2026-11-26, FAR 52.204-29 and 52.204-30 require a search of SAM.gov
for "FASCSA order" and, during performance, a review at least once every three months; both
are seeded as regulatory_checks. Each search is recorded with date, who searched and the
result, and open packages are re-checked at the interval the clause states, in the same way
as the SAM.gov exclusion re-check. 9.8 check 15 requires a search within that interval."

- seed_checks(): the two Clause checks (52.204-29, 52.204-30) and the review interval as a
  DayCount check on the latest version, Not verified until the bid team verifies them
  (B58a regulatory.verify). Existing citations are kept.
- applies(): "Yes" when a verified FASCSA clause check applies, "No" when every one is
  verified and none applies, otherwise "Unknown" (none recorded) or "Not verified".
- interval_days(): the verified review interval in days, or None with the reason.
- representation_rows(): T1 rows naming FASCSA or 52.204-29; "completed" = Applicable
  (a reviewer and review date are then required by the T1 CHECK).
- record_search() / save_search(): the search record (fascsa_search; never edited).
- check21(): the automatic part of T12 check 21 (release.register_automatic).

Build choices (B73c plan, standing approval 2026-12-14), each TODO(design):
- 9.4 "both are seeded as regulatory_checks" names no seeding point: seed_checks() is called
  by the bid team (or a later intake block); the interval is a DayCount check whose verified
  value is a number of days (9.4 says "three months"; the days are the checker's reading).
- "Where the solicitation includes the provision": read from the verified Clause checks. With
  none recorded, a Federal or Defense bid is Not verified; any other bid type passes (FAR
  provisions; not stated for State and local or Commercial work).
- 7.4c T1 has no clause-type column: the representation row is found by text, as B71a does.
- 9.4 does not say how old the pre-release search may be: any search with no order found
  passes check 21; the interval applies to Purchasing's open packages (check 15).
- An order found fails check 21 and check 15; what the bid does next (exclude the source,
  request a waiver) is not stated.
"""

from __future__ import annotations

from datetime import date

from django.db import transaction
from django.utils import timezone

from app.core.audit import audit_context
from app.core.models import User
from app.estimating import regulatory, release
from app.estimating.acceptance import Outcome, TestResult
from app.estimating.grids import GridInputError, team_people
from app.estimating.models import (
    FASCSA_FOUND,
    FASCSA_RESULTS,
    Bid,
    ComplianceReq,
    FascsaSearch,
    RegulatoryCheck,
)
from app.estimating.transitions import file_of
from app.rules.contracts import Marker

CHECK_ID = "21"
PROVISION, CLAUSE = "52.204-29", "52.204-30"
INTERVAL = "52.204-30 review interval (days)"
CLAUSES = (PROVISION, CLAUSE)
SEEDS = (("Clause", PROVISION), ("Clause", CLAUSE), ("DayCount", INTERVAL))
WORDS = ("fascsa", PROVISION)
PREFIX = "FS-"
SOURCE = "FASCSA search"  # change_log source (6.1)
NOT_RECORDED = (
    "FASCSA provision applicability not recorded: seed and verify the 52.204-29 and "
    "52.204-30 regulatory checks (9.4)"
)


def _checks(bid: Bid) -> list[RegulatoryCheck]:
    version = release.latest_version(bid)
    return list(
        RegulatoryCheck.objects.filter(
            bid=bid, version=version, citation__in=(*CLAUSES, INTERVAL)
        ).order_by("citation", "created_at")
    )


def seed_checks(bid: Bid, *, by: User) -> list[RegulatoryCheck]:
    """Add the FASCSA regulatory checks the latest version does not hold yet (9.4)."""
    have = {c.citation for c in _checks(bid)}
    return [
        regulatory.add_check(bid, subject, citation, by=by)
        for subject, citation in SEEDS
        if citation not in have
    ]


def applies(bid: Bid) -> tuple[str, list[str]]:
    """("Yes" | "No" | "Unknown" | "Not verified", reasons) from the FASCSA clause checks."""
    current = regulatory.current_ids(bid)
    rows = [c for c in _checks(bid) if c.citation in CLAUSES]
    if not rows:
        return "Unknown", [NOT_RECORDED]
    unverified: list[str] = []
    for c in rows:
        marker, why = regulatory.state(c, current)
        if marker is not Marker.NONE:
            unverified.append(f"{c.citation}: Not verified ({why})")
        elif c.applies == "Yes":
            return "Yes", []
    return ("Not verified", unverified) if unverified else ("No", [])


def interval_days(bid: Bid) -> tuple[int | None, str]:
    """The verified review interval in days, or (None, why)."""
    row = next((c for c in _checks(bid) if c.citation == INTERVAL), None)
    if row is None:
        return None, f"no {INTERVAL} regulatory check (9.4)"
    marker, why = regulatory.state(row)
    if marker is not Marker.NONE:
        return None, f"{INTERVAL}: Not verified ({why})"
    value = row.verified_value.strip()
    if not value.isdecimal() or int(value) < 1:
        return None, f"{INTERVAL}: verified value {value!r} is not a whole number of days"
    return int(value), ""


def representation_rows(bid: Bid) -> list[ComplianceReq]:
    """T1 rows that name FASCSA or 52.204-29 (the offeror representation)."""
    rows = ComplianceReq.objects.filter(bid=bid).order_by("req_id")
    return [
        r
        for r in rows
        if any(w in f"{r.obligation} {r.section_page_clause}".casefold() for w in WORDS)
    ]


def latest_search(bid: Bid, package_id: str = "") -> FascsaSearch | None:
    return (
        FascsaSearch.objects.filter(bid=bid, package_id=package_id)
        .order_by("-searched_on", "-created_at")
        .first()
    )


def save_search(
    bid: Bid,
    user: User,
    *,
    searched_on: date,
    result: str,
    order_ref: str = "",
    evidence_file_id: str | None = None,
    note: str = "",
    package_id: str = "",
) -> FascsaSearch:
    """Write one search record (callers check who may record it)."""
    errors: dict[str, str] = {}
    if result not in FASCSA_RESULTS:
        errors["result"] = " or ".join(FASCSA_RESULTS)
    if result == FASCSA_FOUND and not order_ref.strip():
        errors["order_ref"] = "name the FASCSA order found"
    if searched_on > timezone.localdate():
        errors["searched_on"] = "not after today"
    evidence = file_of(bid, evidence_file_id) if evidence_file_id else None
    if evidence_file_id and evidence is None:
        errors["evidence"] = "must be a current file of this bid"
    if errors:
        raise GridInputError(errors)
    with transaction.atomic(), audit_context(person=str(user.pk), source=SOURCE):
        ids = FascsaSearch.objects.select_for_update().filter(bid=bid)
        numbers = [int(i[len(PREFIX) :]) for i in ids.values_list("search_id", flat=True)]
        return FascsaSearch.objects.create(
            bid=bid,
            search_id=f"{PREFIX}{max(numbers, default=0) + 1:04d}",
            package_id=package_id,
            searched_on=searched_on,
            searched_by=user,
            result=result,
            order_ref=order_ref.strip(),
            evidence=evidence,
            note=note.strip(),
            created_by=user,
        )


def record_search(
    bid: Bid,
    *,
    by: User,
    searched_on: date,
    result: str,
    order_ref: str = "",
    evidence_file_id: str | None = None,
    note: str = "",
) -> FascsaSearch:
    """The bid team records the bid's SAM.gov FASCSA search before release (check 21)."""
    if by not in team_people(bid):
        raise GridInputError({"": "only the bid team records the FASCSA search"})
    return save_search(
        bid,
        by,
        searched_on=searched_on,
        result=result,
        order_ref=order_ref,
        evidence_file_id=evidence_file_id,
        note=note,
    )


def check21(bid: Bid) -> TestResult:
    """Automatic part of T12 check 21 (AT-P22)."""
    answer, why = applies(bid)
    if answer == "No":
        return TestResult.passed()
    if answer == "Unknown":
        if bid.bid_type in release.FEDERAL_TYPES:
            return TestResult(Outcome.NOT_VERIFIED, tuple(why))
        return TestResult.passed()
    if answer == "Not verified":
        return TestResult(Outcome.NOT_VERIFIED, tuple(why))
    failed: list[str] = []
    rows = representation_rows(bid)
    if not rows:
        failed.append("no T1 row for the FASCSA representation (52.204-29)")
    elif not any(r.applicability == "Applicable" for r in rows):
        ids = ", ".join(r.req_id for r in rows)
        failed.append(f"FASCSA representation not completed (T1 {ids} not reviewed Applicable)")
    search = latest_search(bid)
    if search is None:
        failed.append('no SAM.gov search for "FASCSA order" recorded')
    elif search.result == FASCSA_FOUND:
        failed.append(
            f"{search.search_id} on {search.searched_on.isoformat()} found FASCSA order "
            f"{search.order_ref}"
        )
    return TestResult(Outcome.FAILED, tuple(failed)) if failed else TestResult.passed()


def load() -> None:
    """Called by apps.py: the automatic part of T12 check 21."""
    release.register_automatic(CHECK_ID, check21)
