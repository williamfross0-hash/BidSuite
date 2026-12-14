"""Release inputs and gate G-7 (block B58b; design 4D.4 E, 4D.5 G-7, 4D.6 release_terms,
7.4c T12 checks 6, 8, 9, 10 and 12, 9.4).

4D.5 G-7 "Release inputs missing (security, validity, delivery, editions, reps/certs, CMMC)"
blocks READY FOR AUTHORIZED SUBMISSION; while missing: "Unknown / Not verified". AT-C7:
"Each T12 pre-loaded check fails when its input is missing": the automatic parts of checks
06, 08, 09 and 12 below (check 10's editions are B25b/B58a's `release.edition_problems`).

Build choices (B58b plan, standing approval 2026-12-02), each TODO(design):
- 4D.4 E "Required if the solicitation requires security": recorded as the extension
  security_required (Yes/No/Unknown); Unknown fails check 6. Penal sum vs. final offer is
  AT-F2's. bid_security_type and delivery_method are "enum" with no values listed: text.
- 4D.4 E bid_validity_days "Not verified until cited": a value with a source; T12 has no
  validity check, so G-7 alone holds it.
- 4D.4 E reps/certs "Checked on or after the release-minus-1-day date": the bid records no
  release date, so the day the check is evaluated stands for it (checked_date ≥ today − 1).
- "DFARS bids": bid type Defense, or the routing answer dfars_clauses.
- Check 9 applies to Federal and Defense bids, DFARS bids and any bid whose cmmc_required is
  a level (7.4c). A level is "Not verified until a regulatory_check exists" (4D.4 E): a
  verified CMMCLevel regulatory_check of the latest version whose verified value is that
  level. B73b (AT-CY1): check 9 (not G-7) also compares the bid unit's CMMC detail in
  effect on the day the check is read (cmmc.cmmc_status) with that level, lapses included.
- 9.4 sprs_assessment_date is stored only: no rule says how old an assessment may be or how
  "the solicitation requires a NIST SP 800-171 assessment" is recorded.
- Who records release inputs is not stated: the bid team, on the latest version.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django.db import transaction
from django.utils import timezone

from app.core import cmmc
from app.core.audit import audit_context
from app.core.models import User
from app.estimating import evaluation, regulatory, release
from app.estimating.acceptance import Outcome, TestResult
from app.estimating.contracts import BidType
from app.estimating.grids import GridInputError, team_people
from app.estimating.models import (
    YES_NO_UNKNOWN,
    Bid,
    BidRouting,
    BidVersion,
    ComplianceReq,
    RegulatoryCheck,
    ReleaseTerms,
)
from app.rules.contracts import Marker
from app.rules.tracked import Tracked

GATE_ID = "G-7"
SECURITY, REPS_CERTS, CMMC, DELIVERY = "06", "08", "09", "12"
TRACKED = (
    "penal_sum",
    "penal_pct",
    "bid_validity_days",
    "guarantee_pct",
    "guarantee_sum",
    "guarantee_cap",
)
TEXT = (
    "security_required",
    "bid_security_type",
    "surety",
    "delivery_method",
    "delivery_address",
    "deadline_tz",
    "reps_certs_current",
    "cmmc_required",
    "flowdowns_confirmed",
    "guarantee_req_id",
    "guarantee_rule",
)
DATES = ("reps_certs_checked_date", "sprs_assessment_date")
FIELDS = (*TRACKED, *TEXT, *DATES, "deadline")
NOT_RECORDED = "not recorded (4D.4 E)"
FEDERAL_TYPES = frozenset({BidType.FEDERAL.value, BidType.DEFENSE.value})
# Appendix A check 6: the bid-guarantee rule recorded with its T1 row (B73b, AT-F2).
GUARANTEE_RULES = ("Percentage", "Fixed sum", "Capped percentage")


def latest_version(bid: Bid) -> BidVersion | None:
    return BidVersion.objects.filter(bid=bid).order_by("-seq").first()


def terms(bid: Bid, version: BidVersion | None = None) -> ReleaseTerms | None:
    """The release inputs of the version (default: the latest), or None (all Unknown)."""
    version = version or latest_version(bid)
    return ReleaseTerms.objects.filter(bid=bid, version=version).first()


def _tracked(row: ReleaseTerms, name: str) -> Tracked:
    value: Tracked = getattr(row, name)
    return value


def _valid_zone(name: str) -> bool:
    try:
        ZoneInfo(name)
    except ZoneInfoNotFoundError, ValueError:
        return False
    return True


def _refusals(values: dict[str, object]) -> dict[str, str]:
    errors: dict[str, str] = {}
    for name in ("security_required", "reps_certs_current"):
        if name in values and values[name] not in YES_NO_UNKNOWN:
            errors[name] = "Yes, No or Unknown"
    required = values.get("cmmc_required", "")
    if required and required not in cmmc.REQUIRED_CHOICES:
        errors["cmmc_required"] = ", ".join(cmmc.REQUIRED_CHOICES)
    rule = values.get("guarantee_rule", "")
    if rule and rule not in GUARANTEE_RULES:
        errors["guarantee_rule"] = ", ".join(GUARANTEE_RULES)
    tz = values.get("deadline_tz", "")
    if tz and not (isinstance(tz, str) and _valid_zone(tz)):
        errors["deadline_tz"] = "not a time zone name (for example America/New_York)"
    deadline = values.get("deadline")
    if isinstance(deadline, datetime) and timezone.is_naive(deadline):
        errors["deadline"] = "a deadline needs its time zone"
    for name in DATES:
        day = values.get(name)
        if isinstance(day, date) and day > timezone.localdate():
            errors[name] = "a checked date cannot be in the future"
    for name in TRACKED:
        if name in values and not isinstance(values[name], Tracked):
            errors[name] = "a Tracked value"
    return errors


def record_terms(bid: Bid, *, by: User, **values: object) -> ReleaseTerms:
    """Create or update the latest version's release inputs (bid team only); a field left
    out keeps its value. Refusals raise GridInputError keyed by field."""
    unknown = set(values) - set(FIELDS)
    if unknown:
        raise GridInputError({name: "not a release input" for name in sorted(unknown)})
    version = latest_version(bid)
    if by not in team_people(bid):
        raise GridInputError({"": "only the bid team records release inputs"})
    if version is None:
        raise GridInputError({"": "the bid has no version"})
    errors = _refusals(values)
    row = terms(bid, version)
    tz = values.get("deadline_tz", row.deadline_tz if row else "")
    deadline = values.get("deadline", row.deadline if row else None)
    if deadline is not None and not tz:
        errors["deadline_tz"] = "Time zone mandatory (4D.4 E)"
    req_id = values.get("guarantee_req_id", "")
    if req_id and not ComplianceReq.objects.filter(bid=bid, req_id=req_id).exists():
        errors["guarantee_req_id"] = "not a T1 row of this bid"
    if errors:
        raise GridInputError(errors)
    with transaction.atomic(), audit_context(person=str(by.pk), source="user"):
        if row is None:
            row = ReleaseTerms(bid=bid, version=version, created_by=by)
            for name in TRACKED:
                setattr(row, name, Tracked.unknown(NOT_RECORDED))
        for name, value in values.items():
            setattr(row, name, value)
        row.updated_by = by
        row.save()
    return row


# --- missing inputs, one list per part (empty = the input is there) -----------------------


def security_missing(row: ReleaseTerms | None) -> list[str]:
    """T12 check 6 input: whether security is required and, if so, its type, surety and a
    known penal sum or percentage (4D.4 E)."""
    if row is None or row.security_required == "Unknown":
        return ["bid security: whether the solicitation requires security is Unknown"]
    if row.security_required == "No":
        return []
    missing = [
        label
        for label, value in (("security type", row.bid_security_type), ("surety", row.surety))
        if not value
    ]
    if not (_tracked(row, "penal_sum").usable or _tracked(row, "penal_pct").usable):
        missing.append("penal sum (amount or %)")
    return [f"bid security: {m} Unknown" for m in missing]


def validity_missing(row: ReleaseTerms | None) -> list[str]:
    """4D.4 E bid_validity_days: Required; Not verified until cited (G-7 only)."""
    days = None if row is None else _tracked(row, "bid_validity_days")
    if days is None or days.marker is Marker.UNKNOWN:
        return ["bid validity days Unknown"]
    if not days.usable or not days.source_ref:
        return ["bid validity days Not verified: no citation"]
    return []


def delivery_missing(row: ReleaseTerms | None) -> list[str]:
    """T12 check 12 input: method, address or portal, deadline and time zone (4D.4 E)."""
    if row is None:
        return ["delivery method, address, deadline and time zone Unknown"]
    missing = [
        label
        for label, value in (
            ("delivery method", row.delivery_method),
            ("delivery address or portal", row.delivery_address),
            ("delivery deadline", row.deadline),
            ("deadline time zone", row.deadline_tz),
        )
        if not value
    ]
    return [f"{m} Unknown" for m in missing]


def reps_certs_missing(bid: Bid, row: ReleaseTerms | None) -> list[str]:
    """T12 check 8 input on Federal and Defense bids (4D.4 E: checked on or after the
    release-minus-1-day date; the evaluation day stands for the release day)."""
    if bid.bid_type not in FEDERAL_TYPES:
        return []
    if row is None or row.reps_certs_current != "Yes":
        state = "Unknown" if row is None else row.reps_certs_current
        return [f"reps and certs current in SAM.gov: {state}"]
    day = row.reps_certs_checked_date
    if day is None:
        return ["reps and certs checked date Unknown"]
    if day < timezone.localdate() - timedelta(days=1):
        return [f"reps and certs checked {day.isoformat()}, before the release-minus-1-day date"]
    return []


def dfars_bid(bid: Bid) -> bool:
    if bid.bid_type == BidType.DEFENSE.value:
        return True
    return bool(BidRouting.objects.filter(bid=bid).values_list("dfars_clauses", flat=True).first())


def _level_checked(bid: Bid, level: str) -> bool:
    checks = RegulatoryCheck.objects.filter(
        bid=bid, version=latest_version(bid), subject_type="CMMCLevel", verified_value=level
    ).select_related("baseline")
    current = regulatory.current_ids(bid)
    return any(regulatory.state(c, current) == regulatory.VERIFIED for c in checks)


def cmmc_missing(bid: Bid, row: ReleaseTerms | None) -> list[str]:
    """T12 check 9 input: cmmc_required, its regulatory_check and the flowdowns (4D.4 E)."""
    required = "" if row is None else row.cmmc_required
    dfars = dfars_bid(bid)
    levels = {lv.value for lv in cmmc.LEVEL_ORDER}
    if not (bid.bid_type in FEDERAL_TYPES or dfars or required in levels):
        return []
    reasons: list[str] = []
    if not required:
        reasons.append("CMMC required level Unknown")
    elif required == cmmc.REQUIRED_NOT_VERIFIED:
        reasons.append("CMMC required level Not verified")
    elif required in levels and not _level_checked(bid, required):
        reasons.append(
            f"CMMC required level {required} Not verified: no verified CMMCLevel "
            "regulatory_check (4D.4 D)"
        )
    if dfars and (row is None or not row.flowdowns_confirmed):
        reasons.append("DFARS flowdowns confirmed Unknown")
    return reasons


def unit_cmmc_problems(bid: Bid, row: ReleaseTerms | None) -> list[str]:
    """T12 check 9, AT-CY1: the bid's business unit's CMMC detail in effect today (4D.3,
    B15c5b) against the solicitation's required level: a type below it, a lapsed status or
    affirmation, or any Unknown part fails (4D.4 E). Only when a level is required; "None",
    Unknown and Not verified are cmmc_missing's."""
    required = "" if row is None else row.cmmc_required
    if required not in {lv.value for lv in cmmc.LEVEL_ORDER}:
        return []
    unit = cmmc.cmmc_status(bid.business_unit_id)
    return [f"business unit {unit.unit} CMMC: {r}" for r in unit.check9_failures(required)]


def problems(bid: Bid) -> list[str]:
    """G-7 reasons on the latest version (empty = none)."""
    row = terms(bid)
    return [
        *security_missing(row),
        *validity_missing(row),
        *delivery_missing(row),
        *release.edition_problems(bid),
        *reps_certs_missing(bid, row),
        *cmmc_missing(bid, row),
    ]


def gate(bid: Bid) -> TestResult:
    """G-7: Not verified (Unknown / Not verified inputs) while any reason stands."""
    reasons = problems(bid)
    return TestResult(Outcome.NOT_VERIFIED, tuple(reasons)) if reasons else TestResult.passed()


def _part(missing: Callable[[Bid, ReleaseTerms | None], list[str]]) -> release.Automatic:
    def run(bid: Bid) -> TestResult:
        reasons = missing(bid, terms(bid))
        return TestResult(Outcome.FAILED, tuple(reasons)) if reasons else TestResult.passed()

    return run


AUTOMATIC: dict[str, release.Automatic] = {
    SECURITY: _part(lambda _bid, row: security_missing(row)),
    REPS_CERTS: _part(reps_certs_missing),
    CMMC: _part(lambda bid, row: [*cmmc_missing(bid, row), *unit_cmmc_problems(bid, row)]),
    DELIVERY: _part(lambda _bid, row: delivery_missing(row)),
}


def load() -> None:
    """Called by apps.py: gate G-7 (holds) and the automatic parts of checks 6, 8, 9, 12."""
    evaluation.register(
        evaluation.Kind.GATE, GATE_ID, gate, name=dict(evaluation.GATES)[GATE_ID], holds=True
    )
    for check_id, fn in AUTOMATIC.items():
        release.register_automatic(check_id, fn)
