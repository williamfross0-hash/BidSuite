"""Limitations on subcontracting at bid time (block B71a; design 7.4f "Limitations on
subcontracting", 4D.5 G-18, 7.14 workshare; AT-LOS1, AT-TM1 LOS half).

7.4f: "When the solicitation's T1 rows include a limitations-on-subcontracting clause, the bid
records los_category ... and the cap for that category as a regulatory_check. ... Each performer
in the scope assignment carries similarly_situated (Yes, No or Unknown, with evidence) ... Code
computes the share from the selected quotes, plugs and teaming workshare (7.14), on the basis
the clause states; Unknown propagates. Gate G-18 holds step 6 and READY while the share is over
the cap or Unknown."

- record_los(): the bid's LOS record (category, T1 row, cap as a regulatory_check seeded with
  the 7.4f suggestion, applies Not verified); verify_cap() records the check on the bid.
- record_status(): a performer's similarly_situated status with its evidence file.
- share(): the share paid to subcontractors that are not similarly situated (LosShare).
- gate() / guard(): gate G-18 on READY and its hold on step 6 acceptance.

Build choices (B71a plan, standing approval 2026-12-14), each TODO(design):
- T1 has no clause-type column: a T1 row names the clause when its obligation or section/clause
  text contains "limitations on subcontracting" or "52.219-14" (any case).
- Counted performers: scope performer Subcontract or Service quote; Supplier too, except for the
  two construction categories, where 7.4f excludes the cost of materials (supplier quotes and
  the T5 material cost are left out of the share and of its base). Material inside a
  subcontract quote cannot be separated (no column): it stays in.
- Base ("amount paid under the contract"): the bid's selling price (7.6 price_summary).
- Teaming: only "Teaming agreement" rows with role Subcontractor (or Supplier, as above) carry
  workshare; their amount is workshare × base and their own selected quotes are not added again.
- A plug (7.4g) on a counted item with no selected quote names no subcontractor: share Unknown.
- A Not verified share or amount holds like Unknown (5.1: Not verified stays Not verified).
- Who records and who checks the cap is not named: the bid team.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.utils import timezone

from app.core.audit import audit_context
from app.core.models import BidFile, User
from app.estimating import acceptance, evaluation, regulatory, release
from app.estimating.acceptance import Outcome, TestResult
from app.estimating.grids import GridInputError, team_people
from app.estimating.markups import price_summary
from app.estimating.models import (
    Bid,
    ComplianceReq,
    EstimateLine,
    LosCategory,
    LosPerformer,
    LosRecord,
    QuoteLevel,
    RegulatoryCheck,
    RomPlug,
    ScopeAssignment,
    SimilarlySituated,
)
from app.estimating.teaming import workshares
from app.rules.contracts import Marker
from app.rules.tracked import Tracked, total

GATE_ID = "G-18"
HELD_STEP = 6
OWNER = "Estimator"  # step 6 "limitations-on-subcontracting share checked (gate G-18)"
SOURCE = "7.4f limitations on subcontracting"
SUBJECT = "Limitations on subcontracting cap"
CLAUSE_WORDS = ("limitations on subcontracting", "52.219-14")
CITATION = "FAR 52.219-14"
CONSTRUCTION = {LosCategory.GENERAL_CONSTRUCTION, LosCategory.SPECIAL_TRADE}
# 7.4f "As checked on 2026-11-26 ... the seeded values are suggestions until checked on the
# bid". Supplies and Mixed have no seeded value in 7.4f: Unknown until entered.
SEEDED = {
    LosCategory.SERVICES: Decimal("0.50"),
    LosCategory.GENERAL_CONSTRUCTION: Decimal("0.85"),
    LosCategory.SPECIAL_TRADE: Decimal("0.75"),
}
SUBCONTRACTED = {"Subcontract", "Service quote"}
TEAMING_TYPE = "Teaming agreement"


@dataclass(frozen=True)
class LosShare:
    """The share paid to subcontractors that are not similarly situated, and its parts."""

    applies: bool  # False: no LOS clause, or its T1 row is Inapplicable
    category: str
    paid: Tracked  # amount to non-similarly-situated subcontractors
    base: Tracked  # amount the share is taken of
    share: Tracked  # paid ÷ base (fraction)
    cap: Tracked  # fraction; Not verified until checked on the bid
    unknown: tuple[str, ...]  # why the share is Unknown or Not verified
    not_applicable: str = ""  # why G-18 does not apply

    @property
    def over(self) -> bool:
        return (
            self.share.value is not None
            and self.cap.value is not None
            and self.share.value > self.cap.value
        )


def _percent(t: Tracked) -> str:
    if t.value is None:
        return str(t.marker.value)
    note = " (Not verified)" if t.marker is Marker.NOT_VERIFIED else ""
    return f"{(t.value * 100).quantize(Decimal('0.01'))}%{note}"


def clause_rows(bid: Bid) -> list[ComplianceReq]:
    """T1 rows (Applicable or Not verified) that name a limitations-on-subcontracting clause."""
    rows = ComplianceReq.objects.filter(bid=bid).exclude(applicability="Inapplicable")
    return [
        r
        for r in rows.order_by("req_id")
        if any(w in f"{r.obligation} {r.section_page_clause}".casefold() for w in CLAUSE_WORDS)
    ]


def _team(bid: Bid, by: User) -> None:
    if by.pk not in {u.pk for u in team_people(bid)}:
        raise GridInputError({"": "only the bid team records limitations-on-subcontracting data"})


def record_los(bid: Bid, *, by: User, los_category: str, req_id: str) -> LosRecord:
    """Record (or change) the bid's LOS category and clause row. The cap is a new
    regulatory_check seeded with the 7.4f suggestion, applies Not verified."""
    _team(bid, by)
    errors: dict[str, str] = {}
    if los_category not in LosCategory.values:
        errors["los_category"] = "one of: " + ", ".join(LosCategory.values)
    req = ComplianceReq.objects.filter(bid=bid, req_id=req_id).first()
    if req is None:
        errors["req_id"] = "not a T1 row of this bid"
    if errors or req is None:
        raise GridInputError(errors)
    seed = SEEDED.get(LosCategory(los_category))
    with transaction.atomic(), audit_context(person=str(by.pk), source="user", reason=SOURCE):
        check = RegulatoryCheck.objects.create(
            bid=bid, version=release.latest_version(bid), subject_type=SUBJECT,
            citation=req.section_page_clause.strip() or CITATION, req_id=req_id,
            verified_value="" if seed is None else str(seed),
            rationale=f"{los_category}: suggested cap from 7.4f (checked 2026-11-26)"
            if seed is not None else f"{los_category}: no suggested cap in 7.4f",
            created_by=by,
        )  # fmt: skip
        row = LosRecord.objects.filter(bid=bid).first() or LosRecord(bid=bid, created_by=by)
        row.los_category, row.req_id, row.cap_check = los_category, req_id, check
        row.updated_by = by
        row.save()
    return row


def verify_cap(
    bid: Bid, *, by: User, cap: Decimal, rationale: str, official: Mapping[str, str] | None = None
) -> RegulatoryCheck:
    """Record the cap as checked on the bid (applies Yes, checked by and date). official:
    official_source, section and url, which G-6 needs too (BS-030); a blank one is kept."""
    _team(bid, by)
    record = LosRecord.objects.filter(bid=bid).select_related("cap_check").first()
    if record is None:
        raise GridInputError({"": "record the LOS category and clause first"})
    if not Decimal(0) < cap <= 1:
        raise GridInputError({"cap": "a fraction above 0 and up to 1 (enter 50 % as 0.50)"})
    if not rationale.strip():
        raise GridInputError({"rationale": "say where the cap was checked"})
    check = record.cap_check
    check.verified_value, check.applies, check.rationale = str(cap), "Yes", rationale.strip()
    for name in ("official_source", "section", "url"):
        if (official or {}).get(name, "").strip():
            setattr(check, name, (official or {})[name].strip())
    check.baseline = regulatory.current_baseline(bid, check.version) or check.baseline
    check.checked_by, check.checked_date = by.username, timezone.localdate()
    check.updated_by = by
    with transaction.atomic(), audit_context(person=str(by.pk), source="user", reason=SOURCE):
        check.save()
    return check


def record_status(
    bid: Bid, performer: str, status: str, *, by: User, evidence_id: int | str | None = None,
    basis: str = "",
) -> LosPerformer:  # fmt: skip
    """A performer's similarly_situated status (Yes and No need an evidence file of the bid)."""
    _team(bid, by)
    errors: dict[str, str] = {}
    if not performer.strip():
        errors["performer"] = "the performer's name is required"
    if status not in SimilarlySituated.values:
        errors["similarly_situated"] = "one of: " + ", ".join(SimilarlySituated.values)
    evidence = None
    if evidence_id not in (None, ""):
        evidence = BidFile.objects.filter(pk=evidence_id, bid_ref=str(bid.bid_id)).first()
        if evidence is None:
            errors["evidence_id"] = "not a file of this bid"
    if status != SimilarlySituated.UNKNOWN and evidence is None:
        errors.setdefault("evidence_id", "Yes or No needs its evidence file")
    if errors:
        raise GridInputError(errors)
    row = LosPerformer.objects.filter(bid=bid, performer=performer.strip()).first()
    row = row or LosPerformer(bid=bid, performer=performer.strip(), created_by=by)
    row.similarly_situated, row.evidence, row.basis = status, evidence, basis.strip()
    row.updated_by = by
    with transaction.atomic(), audit_context(person=str(by.pk), source="user", reason=SOURCE):
        row.save()
    return row


def cap_of(check: RegulatoryCheck) -> Tracked:
    """The cap as a Tracked fraction: plain once checked on the bid, else Not verified."""
    try:
        value = Decimal(check.verified_value)
    except InvalidOperation:
        return Tracked.unknown(f"no cap for this category: enter it from the clause ({SUBJECT})")
    if check.applies == "Yes" and check.checked_by and check.checked_date is not None:
        return Tracked(value, Marker.NONE, source_ref=check.citation, as_of=check.checked_date)
    return Tracked(value, Marker.NOT_VERIFIED, source_ref=check.citation,
                   reason="suggested cap, not checked on the bid")  # fmt: skip


def _statuses(bid: Bid) -> dict[str, str]:
    return {
        name.casefold(): status
        for name, status in LosPerformer.objects.filter(bid=bid).values_list(
            "performer", "similarly_situated"
        )
    }


def _paid(name: str, amount: Tracked, statuses: dict[str, str], why: list[str]) -> Tracked | None:
    """The amount if paid to a subcontractor that is not similarly situated; None if it is."""
    status = statuses.get(name.strip().casefold(), SimilarlySituated.UNKNOWN)
    if status == SimilarlySituated.YES:
        return None
    if status == SimilarlySituated.UNKNOWN:
        why.append(f"{name or 'a performer with no name'}: similarly situated status is Unknown")
        return Tracked.unknown("similarly situated status Unknown")
    if amount.marker is Marker.NOT_VERIFIED:
        why.append(f"{name}: amount is Not verified")
    elif amount.value is None and amount.marker is not Marker.NOT_APPLICABLE:
        why.append(f"{name}: amount is Unknown")
    return amount


def _quotes(
    bid: Bid, counted: set[str], performers: dict[str, str], partners: set[str],
    statuses: dict[str, str], why: list[str],
) -> tuple[list[Tracked], set[str]]:  # fmt: skip
    amounts, quoted = [], set()
    for q in QuoteLevel.objects.filter(bid=bid, selected=True).order_by("level_id"):
        if not q.item_id:
            why.append(f"selected quote {q.level_id} names no Item ID: its performer is Unknown")
            amounts.append(Tracked.unknown("performer Unknown"))
            continue
        quoted.add(q.item_id)
        performer = performers.get(q.item_id, "Unknown")
        if performer == "Unknown":
            why.append(f"Item {q.item_id} (quote {q.level_id}) has no performer assigned")
            amounts.append(Tracked.unknown("performer Unknown"))
        elif performer in counted and q.bidder.strip().casefold() not in partners:
            found = _paid(q.bidder, getattr(q, "leveled_amount"), statuses, why)  # noqa: B009
            if found is not None:
                amounts.append(found)
    return amounts, quoted


def share(bid: Bid) -> LosShare:
    """The 7.4f share on the bid's latest version (a fixed number of queries)."""
    record = LosRecord.objects.filter(bid=bid).select_related("cap_check").first()
    if record is None:
        none = Tracked.unknown("no LOS record")
        return LosShare(False, "", none, none, none, none, (), "no LOS record")
    req = ComplianceReq.objects.filter(bid=bid, req_id=record.req_id).first()
    if req is not None and req.applicability == "Inapplicable":
        cap = cap_of(record.cap_check)
        none = Tracked.unknown("clause Inapplicable")
        return LosShare(False, record.los_category, none, none, none, cap, (),
                        f"T1 row {record.req_id} is Inapplicable")  # fmt: skip
    category = LosCategory(record.los_category)
    counted = SUBCONTRACTED | (set() if category in CONSTRUCTION else {"Supplier"})
    roles = {"Subcontractor"} | (set() if category in CONSTRUCTION else {"Supplier"})
    version = release.latest_version(bid)
    performers = dict(
        ScopeAssignment.objects.filter(bid=bid, version=version).values_list("item_id", "performer")
    )
    statuses, why = _statuses(bid), []
    base = price_summary(bid).price
    if category in CONSTRUCTION:
        materials = total(getattr(r, "mat_cost") for r in EstimateLine.objects.filter(bid=bid))  # noqa: B009
        base = base - materials.as_tracked()
    if base.value is None:
        why.append("the bid's selling price (less materials for construction) is Unknown")
    teamed = [
        w for w in workshares(bid) if w.agreement_type == TEAMING_TYPE and w.partner_role in roles
    ]
    partners = {w.partner_name.strip().casefold() for w in teamed}
    amounts, quoted = _quotes(bid, counted, performers, partners, statuses, why)
    for w in teamed:
        if w.share.marker is Marker.NOT_APPLICABLE:
            continue
        found = _paid(w.partner_name, w.share * base, statuses, why)
        if found is not None:
            amounts.append(found)
    for plug in RomPlug.objects.filter(bid=bid, version=version).order_by("rom_id"):
        if performers.get(plug.item_id) in counted and plug.item_id not in quoted:
            why.append(f"plug {plug.rom_id} on Item {plug.item_id} names no subcontractor")
            amounts.append(Tracked.unknown("plug performer Unknown"))
    paid = total(amounts).as_tracked()
    if paid.marker is Marker.NOT_APPLICABLE:
        paid = Tracked.known_zero("nothing paid to subcontractors that are not similarly situated")
    portion = paid / base if base.marker is not Marker.NOT_APPLICABLE else Tracked.unknown("base")
    cap = cap_of(record.cap_check)
    return LosShare(True, category.value, paid, base, portion, cap, tuple(why))


def problems(bid: Bid) -> tuple[list[str], list[str]]:
    """(failed, not verified) reasons for gate G-18; both empty = within the cap or no clause."""
    s = share(bid)
    if not s.applies:
        rows = clause_rows(bid)
        if s.not_applicable == "no LOS record" and rows:
            names = ", ".join(r.req_id for r in rows)
            return [], [f"T1 row {names} names a limitations-on-subcontracting clause: record the "
                        "LOS category and cap (7.4f)"]  # fmt: skip
        return [], []
    unverified = list(s.unknown)
    if s.cap.value is None:
        unverified.append(f"cap is Unknown for {s.category}: enter it from the clause")
    elif s.cap.marker is Marker.NOT_VERIFIED:
        unverified.append(f"cap {_percent(s.cap)} for {s.category} is Not verified: check it on "
                          "the bid")  # fmt: skip
    if s.share.value is None:
        unverified.append("share paid to subcontractors that are not similarly situated is Unknown")
    if s.over:
        return [f"share {_percent(s.share)} is over the cap {_percent(s.cap)}"], unverified
    return [], unverified


def gate(bid: Bid) -> TestResult:
    """Gate G-18 (4D.5): holds READY while the share is over the cap or Unknown, or the cap is
    Unknown or Not verified."""
    failed, unverified = problems(bid)
    if failed:
        return TestResult(Outcome.FAILED, tuple(failed + unverified))
    if unverified:
        return TestResult(Outcome.NOT_VERIFIED, tuple(unverified))
    return TestResult.passed()


def guard(bid: Bid) -> list[str]:
    """G-18's hold on step 6 acceptance (every reason holds)."""
    failed, unverified = problems(bid)
    return failed + unverified


def raw_data_text(bid: Bid) -> str:
    """Bid Raw Data line "Limitations-on-subcontracting category and cap" ("" = Unknown)."""
    s = share(bid)
    if not s.category:
        return ""
    if not s.applies:
        return f"{s.category}; {s.not_applicable}"
    return f"{s.category}; cap {_percent(s.cap)}; share {_percent(s.share)}"


def load() -> None:
    """Called by apps.py: gate G-18 and its hold on step 6 acceptance."""
    evaluation.register(
        evaluation.Kind.GATE,
        GATE_ID,
        gate,
        name=dict(evaluation.GATES)[GATE_ID],
        holds=True,
        owner=OWNER,
    )
    acceptance.register_guard(HELD_STEP, GATE_ID, guard)
