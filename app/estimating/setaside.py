"""Set-aside eligibility and the subcontracting plan at bid time (block B70a; design 4D.4 A,
4D.5 G-17, 7.4c T12 checks 19 and 20, Appendix A; AT-SB1, AT-SB2).

4D.4 A: "A set-aside bid cannot reach READY FOR AUTHORIZED SUBMISSION until the company's
status for that NAICS and any certification the set-aside needs are recorded and current
(gate G-17, release check 19). When a plan is required it becomes a T11 deliverable (release
check 20) and, at award, its goals are copied into the subcontracting-plan report (9.4)."

4D.5 G-17 holds "READY FOR AUTHORIZED SUBMISSION while the bid has a set-aside type other
than None and the company's size status for the bid's NAICS code, or a certification the
set-aside needs, is Unknown, Not verified or expired"; result "Not verified, naming the
representation or certificate to check".

- gate(): gate G-17, read from the live company settings (B15c4b size status, B15c5a
  certifications), so recording a current status and certification clears it (AT-SB1).
- check19(): the automatic part of T12 check 19 (release.register_automatic) = the G-17
  problems. Automatic parts run after a Pass or an N/A row, so an N/A hides nothing.
- check20(): the automatic part of T12 check 20: with subcontracting_plan_required Yes the
  latest version's T11 must list the plan; Not verified stays Not verified.
- The plan's goals reach the 9.4 report "SP1 Subcontracting plan" through B53a
  subplan.set_goal (plan_goal; no second goal table).

Build choices (B70a plan, standing approval 2026-12-13), each TODO(design):
- 4D.4 A / 4D.5 G-17 "a certification the set-aside needs": no mapping is in the design.
  Built: 8(a), HUBZone, SDVOSB, WOSB and EDWOSB need the 4D.3 certification of the same
  name; Total and Partial small business need none; Other needs one the design does not
  name, so it stays Not verified. Whether an EDWOSB certification also covers a WOSB
  set-aside is Not verified (not built).
- "Recorded and current" for a size status: 4D.3 gives it no expiry (B15c4b Q7). Built:
  status Small, an as-of date, and the size standard's regulatory_check verified as
  applying (applies = Yes). "Other than small" fails a set-aside other than Other.
- Set-aside type Unknown is "other than None": G-17 is Not verified until it is set.
- A certification is current when its expiry is neither Unknown nor before today or the
  bid's due date (the B15c4a licence rule).
- 7.4c T11 has no deliverable-type column: the plan is a T11 row of the latest version
  whose Item names "subcontracting plan" (any case).
"""

from __future__ import annotations

from datetime import date

from django.utils import timezone

from app.core.certifications import CertState, certification_state
from app.core.models import Applies, CertificationType, SizeStatus
from app.core.sizestatus import size_status
from app.estimating import evaluation, release
from app.estimating.acceptance import Outcome, TestResult
from app.estimating.contracts import SetAside, SubcontractingPlan
from app.estimating.models import Bid, BidRouting, PackageItem

GATE_ID = "G-17"
SET_ASIDE_CHECK, PLAN_CHECK = "19", "20"
OWNER = "Contracts Lead"  # D3 step 1: "size eligibility record (Contracts Lead, gate G-17)"
PLAN_WORDS = "subcontracting plan"
# TODO(design): 4D.4 A names no set-aside → certification mapping (see module docstring).
NEEDS: dict[SetAside, CertificationType] = {
    SetAside.EIGHT_A: CertificationType.EIGHT_A,
    SetAside.HUBZONE: CertificationType.HUBZONE,
    SetAside.SDVOSB: CertificationType.SDVOSB,
    SetAside.WOSB: CertificationType.WOSB,
    SetAside.EDWOSB: CertificationType.EDWOSB,
}


def _routing(bid: Bid) -> tuple[SetAside, SubcontractingPlan, str]:
    """Read each time (one query): a cached bid.routing would go stale (11.6 evaluation)."""
    found = (
        BidRouting.objects.filter(bid=bid)
        .values_list("set_aside_type", "subcontracting_plan_required", "naics_code")
        .first()
    )
    if found is None:
        return SetAside.UNKNOWN, SubcontractingPlan.NOT_VERIFIED, ""
    return SetAside(found[0]), SubcontractingPlan(found[1]), found[2].strip()


def _due(bid: Bid) -> date:
    return timezone.localtime(bid.due_utc).date()


def _size_problems(naics: str, set_aside: SetAside) -> tuple[list[str], list[str]]:
    """(failed, not verified) for the company's size status for the bid's NAICS code."""
    if not naics:
        return [], ["the bid's NAICS code is Unknown: set it in the routing (4D.4 A)"]
    status = size_status(naics)
    check = f"the SAM.gov size representation for NAICS {naics}"
    if status.status == SizeStatus.UNKNOWN:
        return [], [f"company size status for NAICS {naics} is Unknown: check {check}"]
    if status.status == SizeStatus.OTHER_THAN_SMALL:
        if set_aside is SetAside.OTHER:
            return [], [f"company is Other than small for NAICS {naics}: the Other set-aside's "
                        "size rule is not in the design (Not verified)"]  # fmt: skip
        return [f"company is Other than small for NAICS {naics}: not eligible for the "
                f"{set_aside} set-aside"], []  # fmt: skip
    unverified = []
    if status.as_of.value is None:
        unverified.append(f"size status as-of date for NAICS {naics} is Unknown: check {check}")
    standard = status.size_standard
    if standard is None:
        unverified.append(f"size standard for NAICS {naics} is Unknown")
    elif standard.applies != Applies.YES:
        unverified.append(
            f"size standard for NAICS {naics} ({standard.citation}) is {standard.applies}"
        )
    return [], unverified


def _certificate_problems(bid: Bid, set_aside: SetAside) -> tuple[list[str], list[str]]:
    if set_aside is SetAside.OTHER:
        return [], ["the certification an Other set-aside needs is not named (Not verified)"]
    needed = NEEDS.get(set_aside)
    if needed is None:
        return [], []
    today, due = timezone.localdate(), _due(bid)
    rows = certification_state(on=today).of_type(needed)
    if not rows:
        return [], [f"no {needed} certification recorded: check the {needed} certificate"]
    states = [(c, {c.state(today), c.state(due)}) for c in rows]
    if any(s == {CertState.NOT_EXPIRED} for _c, s in states):
        return [], []
    if any(CertState.UNKNOWN in s for _c, s in states):
        return [], [f"{needed} certification expiry is Unknown: check the {needed} certificate"]
    return [f"{needed} certification expired by today or the bid's due date {due}"], []


def problems(bid: Bid) -> tuple[list[str], list[str]]:
    """(failed, not verified) reasons for gate G-17 / release check 19; both empty = eligible
    or no set-aside."""
    set_aside, _plan, naics = _routing(bid)
    if set_aside is SetAside.NONE:
        return [], []
    if set_aside is SetAside.UNKNOWN:
        return [], ["set-aside type is Unknown: the Contracts Lead sets it (4D.4 A)"]
    size_failed, size_unverified = _size_problems(naics, set_aside)
    cert_failed, cert_unverified = _certificate_problems(bid, set_aside)
    return size_failed + cert_failed, size_unverified + cert_unverified


def fact_missing(bid: Bid) -> bool:
    """The bid itself lacks a fact G-17 needs (set-aside type or NAICS code), as opposed to a
    company record; the Contracts Lead sets it on the Bid facts page (B129)."""
    set_aside, _plan, naics = _routing(bid)
    return set_aside is SetAside.UNKNOWN or (set_aside is not SetAside.NONE and not naics)


def _result(failed: list[str], unverified: list[str]) -> TestResult:
    if failed:
        return TestResult(Outcome.FAILED, tuple(failed + unverified))
    if unverified:
        return TestResult(Outcome.NOT_VERIFIED, tuple(unverified))
    return TestResult.passed()


def gate(bid: Bid) -> TestResult:
    """Gate G-17 (4D.5): holds READY while a set-aside bid's eligibility is not shown."""
    return _result(*problems(bid))


def check19(bid: Bid) -> TestResult:
    """Automatic part of T12 check 19 (AT-SB1). It runs after a Pass or N/A row too, so an
    N/A never hides a set-aside bid's missing eligibility."""
    return gate(bid)


def plan_rows(bid: Bid) -> list[str]:
    """The latest version's T11 rows that list the subcontracting plan (their IDs)."""
    return [
        pkg_item_id
        for pkg_item_id, item in PackageItem.objects.filter(
            bid=bid, version=release.latest_version(bid)
        )
        .order_by("pkg_item_id")
        .values_list("pkg_item_id", "item")
        if PLAN_WORDS in item.casefold()
    ]


def check20(bid: Bid) -> TestResult:
    """Automatic part of T12 check 20 (AT-SB2)."""
    _set_aside, plan, _naics = _routing(bid)
    if plan is SubcontractingPlan.NOT_VERIFIED:
        return TestResult.not_verified(
            "subcontracting_plan_required is Not verified: the Contracts Lead sets it (4D.4 A)"
        )
    if plan is SubcontractingPlan.NO:
        return TestResult.passed()
    if not plan_rows(bid):
        return TestResult(
            Outcome.FAILED,
            ("a subcontracting plan is required and the package index (T11) does not list it",),
        )
    return TestResult.passed()


def load() -> None:
    """Called by apps.py: gate G-17 and the automatic parts of T12 checks 19 and 20."""
    evaluation.register(
        evaluation.Kind.GATE,
        GATE_ID,
        gate,
        name=dict(evaluation.GATES)[GATE_ID],
        holds=True,
        owner=OWNER,
    )
    release.register_automatic(SET_ASIDE_CHECK, check19)
    release.register_automatic(PLAN_CHECK, check20)
