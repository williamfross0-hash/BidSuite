"""Regulation baseline, regulatory checks and gate G-6 (block B58a; design 4D.4 D, 4D.5 G-6,
5.4, 7.4c T12 check 3).

4D.4 D: "Each bid version records regulation_baseline ... Every regulatory_check records the
baseline it was checked against; a check with no baseline stays Not verified" (AT-C12).
4D.5 G-6 "Material regulatory_check not verified" blocks READY FOR AUTHORIZED SUBMISSION
(T12 check 3 "No material Not verified rows in the compliance matrix"); while missing:
"Not verified with the section to check" (AT-C6).

Build choices (B58a plan, standing approval 2026-12-02), each TODO(design):
- 4D.6 has no regulation_baseline table: rows are never edited; the newest row of a version
  is its current baseline, and a check made against an older one stays Not verified.
- 4D.4 D url host "on the Acquisition.gov / SAM.gov / eCFR / agency list": the agency list
  is not given, so only those three hosts (and their subdomains) pass without an alternate
  reason.
- 4D.4 D "checked_date ≥ bid issue date and ≤ release date": the bid has no issue date and
  no release date yet; only a date after today is refused.
- 4D.4 D "verified_value / applies (Y/N) and rationale: Required": applies Yes or No and a
  rationale are required; a verified value too for every subject type except Clause.
- 7.4c T1 has no materiality column: a Not verified T1 row is material unless every
  regulatory_check linked to it by req_id records material "N"; with no linked check its
  materiality is Unknown (5.4) and it holds. A check with material "" or "Unknown" holds.
- Who records baselines and checks is not stated: the bid team, on the latest version.
- Seeding suggested checks (7.10 editions, 11.1, 9.4) and EST-05's clause list: later blocks.
"""

from __future__ import annotations

from datetime import date
from urllib.parse import urlsplit

from django.db import transaction
from django.utils import timezone

from app.core.audit import audit_context
from app.core.models import User
from app.estimating import evaluation
from app.estimating.acceptance import Outcome, TestResult
from app.estimating.grids import GridInputError, team_people
from app.estimating.models import (
    BASELINE_BASES,
    MATERIAL,
    Bid,
    BidVersion,
    ComplianceReq,
    RegulationBaseline,
    RegulatoryCheck,
)
from app.rules.contracts import Marker

SUBJECT_TYPES = ("Clause", "Threshold", "DayCount", "FormEdition", "WageDecision", "CMMCLevel")
OFFICIAL_HOSTS = ("acquisition.gov", "sam.gov", "ecfr.gov")  # 4D.4 D, agency list Unknown
GATE_ID = "G-6"
CHECK_ID = "03"  # T12 "No material Not verified rows in the compliance matrix."
BEFORE_BASELINE = "checked before the regulation baseline was recorded: check it again (4D.4 D)"
NO_BASELINE = (
    "no regulation baseline recorded (4D.4 D: a check with no baseline stays Not verified)"
)
OLD_BASELINE = "checked against an earlier regulation baseline of this version (4D.4 D)"
VERIFIED = (Marker.NONE, "")

type Current = dict[object, object]  # version_id → the current baseline_id


def latest_version(bid: Bid) -> BidVersion | None:
    return BidVersion.objects.filter(bid=bid).order_by("-seq").first()


def current_ids(bid: Bid) -> Current:
    """Each version's current baseline (its newest row); one query."""
    rows = RegulationBaseline.objects.filter(bid=bid).order_by("version_id", "created_at")
    return dict(rows.values_list("version_id", "baseline_id"))


def current_baseline(bid: Bid, version: BidVersion | None = None) -> RegulationBaseline | None:
    """The baseline the version (default: the latest) is checked against now, or None."""
    version = version or latest_version(bid)
    return (
        RegulationBaseline.objects.filter(bid=bid, version=version).order_by("-created_at").first()
    )


def official_host(url: str) -> bool:
    host = (urlsplit(url).hostname or "").lower()
    return any(host == h or host.endswith("." + h) for h in OFFICIAL_HOSTS)


def state(check: RegulatoryCheck, current: Current | None = None) -> tuple[Marker, str]:
    """(Marker.NONE, "") when the check is verified, else (Not verified, why) (4D.4 D)."""
    current = current_ids(check.bid) if current is None else current
    missing = [
        name
        for name, value in (
            ("official source", check.official_source),
            ("section", check.section),
            ("url", check.url),
            ("rationale", check.rationale),
            ("checked by", check.checked_by),
            ("checked date", check.checked_date),
        )
        if not value
    ]
    if check.subject_type != "Clause" and not check.verified_value:
        missing.append("verified value")
    why: list[str] = []
    if check.applies not in ("Yes", "No"):
        why.append("applies is Not verified: not checked yet")
    if missing:
        why.append("missing: " + ", ".join(missing))
    if check.url and not official_host(check.url) and not check.alternate_reason:
        why.append("url host not on the official list and no alternate reason")
    base = check.baseline
    if base is None:
        recorded = current.get(check.version_id) is not None
        why.append(BEFORE_BASELINE if recorded else NO_BASELINE)
    elif current.get(base.version_id) != base.pk:
        why.append(OLD_BASELINE)
    if why:
        return Marker.NOT_VERIFIED, "; ".join(why)
    return VERIFIED


def _refuse_unless_team(bid: Bid, by: User) -> BidVersion:
    version = latest_version(bid)
    if by not in team_people(bid):
        raise GridInputError({"": "only the bid team records regulatory checks"})
    if version is None:
        raise GridInputError({"": "the bid has no version"})
    return version


def record_baseline(
    bid: Bid,
    *,
    basis: str,
    source_ref: str,
    by: User,
    deviation: str = "",
    deviation_date: date | None = None,
    clause_dates: str = "",
) -> RegulationBaseline:
    """Record the latest version's regulation baseline (4D.4 D). A new row supersedes the
    version's earlier one; checks made against the earlier one become Not verified."""
    version = _refuse_unless_team(bid, by)
    errors: dict[str, str] = {}
    if basis not in BASELINE_BASES:
        errors["basis"] = " or ".join(BASELINE_BASES)
    if basis == BASELINE_BASES[1] and not (deviation.strip() and deviation_date):
        errors["deviation"] = "a class deviation needs its name and date (4D.4 D)"
    if not source_ref.strip():
        errors["source_ref"] = "where the solicitation states the baseline"
    if errors:
        raise GridInputError(errors)
    with transaction.atomic(), audit_context(person=str(by.pk), source="user"):
        return RegulationBaseline.objects.create(
            bid=bid,
            version=version,
            basis=basis,
            deviation=deviation.strip() if basis == BASELINE_BASES[1] else "",
            deviation_date=deviation_date if basis == BASELINE_BASES[1] else None,
            clause_dates=clause_dates.strip(),
            source_ref=source_ref.strip(),
            created_by=by,
        )


def add_check(
    bid: Bid,
    subject_type: str,
    citation: str,
    *,
    by: User,
    req_id: str = "",
    package_item_id: str = "",
    material: str = "Unknown",
) -> RegulatoryCheck:
    """A regulatory_check row on the latest version, Not verified until verify()."""
    version = _refuse_unless_team(bid, by)
    errors: dict[str, str] = {}
    if subject_type not in SUBJECT_TYPES:
        errors["subject_type"] = ", ".join(SUBJECT_TYPES)
    if not citation.strip():
        errors["citation"] = "required (4D.4 D)"
    if material not in MATERIAL:
        errors["material"] = "Y, N or Unknown"
    if req_id and not ComplianceReq.objects.filter(bid=bid, req_id=req_id).exists():
        errors["req_id"] = f"no T1 row {req_id} on this bid"
    if errors:
        raise GridInputError(errors)
    with transaction.atomic(), audit_context(person=str(by.pk), source="user"):
        return RegulatoryCheck.objects.create(
            bid=bid,
            version=version,
            subject_type=subject_type,
            citation=citation.strip(),
            req_id=req_id,
            package_item_id=package_item_id,
            material=material,
            created_by=by,
        )


def verify(
    check: RegulatoryCheck,
    *,
    by: User,
    official_source: str,
    section: str,
    url: str,
    applies: str,
    rationale: str,
    verified_value: str = "",
    alternate_reason: str = "",
    checked_date: date | None = None,
) -> RegulatoryCheck:
    """Record a check against the version's current baseline (4D.4 D). Refused with no
    baseline: the check stays Not verified (AT-C12)."""
    bid = check.bid
    _refuse_unless_team(bid, by)
    on = checked_date or timezone.localdate()
    baseline = current_baseline(bid, check.version)
    errors: dict[str, str] = {}
    if baseline is None:
        errors["baseline"] = NO_BASELINE
    for name, value in (
        ("official_source", official_source),
        ("section", section),
        ("url", url),
        ("rationale", rationale),
    ):
        if not value.strip():
            errors[name] = "required to clear Not verified (4D.4 D)"
    if applies not in ("Yes", "No"):
        errors["applies"] = "Yes or No"
    if check.subject_type != "Clause" and not verified_value.strip():
        errors["verified_value"] = "required for a " + check.subject_type
    if url.strip() and not official_host(url) and not alternate_reason.strip():
        errors["url"] = "not on Acquisition.gov, SAM.gov or eCFR: record an alternate reason"
    if on > timezone.localdate():
        errors["checked_date"] = "not after today"
    if errors:
        raise GridInputError(errors)
    check.official_source, check.section, check.url = (
        official_source.strip(),
        section.strip(),
        url.strip(),
    )
    check.applies, check.rationale, check.verified_value = (
        applies,
        rationale.strip(),
        verified_value.strip(),
    )
    check.alternate_reason = "" if official_host(url) else alternate_reason.strip()
    check.checked_by, check.checked_date = by.username, on
    check.baseline, check.updated_by = baseline, by
    with transaction.atomic(), audit_context(person=str(by.pk), source="user"):
        check.save()
    return check


def problems(bid: Bid) -> list[str]:
    """G-6 reasons on the latest version (empty = none); four fixed queries."""
    version = latest_version(bid)
    current = current_ids(bid)
    checks = list(
        RegulatoryCheck.objects.filter(bid=bid, version=version)
        .select_related("baseline")
        .order_by("subject_type", "citation")
    )
    reasons: list[str] = []
    linked: dict[str, set[str]] = {}
    for c in checks:
        if c.req_id:
            linked.setdefault(c.req_id, set()).add(c.material)
        marker, why = state(c, current)
        if marker is not Marker.NONE and c.material != "N":
            reasons.append(
                f"{c.subject_type} {c.citation}: Not verified ({why}); "
                f"section to check: {c.section or 'Unknown'}"
            )
    t1 = ComplianceReq.objects.filter(bid=bid, applicability="Not verified").order_by("req_id")
    for req_id, section in t1.values_list("req_id", "section_page_clause"):
        materials = linked.get(req_id)
        if materials == {"N"}:
            continue
        how = "material" if materials and "Y" in materials else "materiality Unknown"
        reasons.append(
            f"T1 {req_id}: Not verified ({how}); section to check: {section or 'Unknown'}"
        )
    return reasons


def gate(bid: Bid) -> TestResult:
    """G-6 (and the automatic part of T12 check 3): Not verified while any reason stands."""
    reasons = problems(bid)
    return TestResult(Outcome.NOT_VERIFIED, tuple(reasons)) if reasons else TestResult.passed()


def load() -> None:
    """Called by apps.py: gate G-6 (holds) and T12 check 3's automatic part."""
    from app.estimating import release

    evaluation.register(
        evaluation.Kind.GATE, GATE_ID, gate, name=dict(evaluation.GATES)[GATE_ID], holds=True
    )
    release.register_automatic(CHECK_ID, gate)
