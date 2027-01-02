"""Wage decisions and gate G-5 (block B59b; design 7.4d, 4D.4 C, 4D.5 G-5, 4D.6
wage_decision / wage_rate).

A bid version holds one or more wage decisions (wage_decision, with its classifications in
wage_rate). A T5 line names one in Wage Decision ID/Mod as "<identifier> / Mod <n>" (7.4d
rule 4) and takes base rate and fringe from that decision's row for its wage class; a class
not in the decision gives Unknown labor cost (AT-E10). A decision becomes Governing only by a
Contracts Lead determination (rule 2). A modification is a new Proposed row that supersedes
the old one; in the same transaction the wage-change reopen fires (steps of Appendix B Q8,
Pricing Approver approval cleared) and every line on the old decision is flagged "re-price:
wage modification" (rule 3). G-5 holds steps 3, 6 and 7 while any reason stands.

TODO(design): 4D.4 C "Required when funding or clauses trigger Davis-Bacon or related acts":
no field records the trigger. G-5 applies when the latest version holds a wage decision; a
bid with none keeps B20a's T5 behaviour (Wage Decision ID/Mod is free text). Its base rate
and fringe stay Not verified, whatever the text says, until the Contracts Lead records that
no wage decision applies (B148, BS-058).
TODO(design): 7.4d replaces estimate_line.wage_decision with a wd_id reference; adding a
column rebuilds estimate_line on SQLite (B54b note), so the text column stays and is resolved
by the rule 4 format. The "re-price" flag is worked out (lines on a decision that has a
successor), not stored. Once the bid holds decisions, a text naming none is refused (rule 4).
TODO(design): wage_rate has no burden: a prevailing-wage line keeps the burden % of the bid
rate row with the same key (Unknown when there is none). Rule 1 rate overrides with a reason,
PD-10, NotApplicable marking and "a prevailing-wage line with no wd_id" (rule 5: nothing marks
a line as prevailing-wage when its Wage Decision ID/Mod is blank) are not built.
TODO(design): 4D.5 places G-5 on step 3, 7.4d rule 5 on step 6 and 4D.4 C on price
approval: the gate guards steps 3, 6 and 7. Who records decisions, rates and checks (not
stated): the bid team.
TODO(design): 7.4d does not say what a modification's rates start from: they are carried over
from the decision it replaces, Not verified, until someone checks the new decision against its
published text (BS-032, B139). 7.4d names no link between labor classes and classifications:
map_class() keeps a person's choice when the names differ (BS-011).
"""

from __future__ import annotations

from dataclasses import replace
from datetime import date

from django.db import transaction
from django.utils import timezone

from app.core.access import DbRoleTable
from app.core.audit import audit_context
from app.core.contracts import Designation
from app.core.models import ItemStatus, User
from app.estimating import acceptance, estimate, evaluation, regulatory, steps
from app.estimating.acceptance import Outcome, TestResult
from app.estimating.capture import latest_version
from app.estimating.grids import GridInputError, team_people
from app.estimating.models import (
    WD_AUTHORITIES,
    Bid,
    ChangeTrigger,
    EstimateLine,
    RegulatoryCheck,
    WageClassMap,
    WageDecision,
    WageDetermination,
    WageNotApplicable,
    WageRate,
)
from app.estimating.transitions import file_of
from app.rules.status import BidStatus
from app.rules.tracked import Marker, Tracked

GATE_ID = "G-5"
GUARDED_STEPS = (3, 6, 7)
LIVE = ("Proposed", "Governing")
REPRICE = "re-price: wage modification"
NOT_CHECKED = "Not verified: checked_by and checked_date not set (4D.4 C)"


def label(d: WageDecision) -> str:
    """7.4d rule 4: identifier + " / Mod " + modification_no."""
    return f"{d.identifier} / Mod {d.modification_no}"


def _label(fields: dict[str, str]) -> str:
    return f"{fields['identifier']} / Mod {fields['modification_no']}"


def decisions(bid: Bid) -> list[WageDecision]:
    """The latest version's wage decisions, oldest first."""
    version = latest_version(bid)
    if version is None:
        return []
    return list(
        WageDecision.objects.filter(bid=bid, version=version)
        .prefetch_related("rates", "successors")
        .order_by("created_at", "wd_id")
    )


def resolve(found: list[WageDecision], text: str) -> WageDecision | None:
    """The decision a T5 Wage Decision ID/Mod names, or None."""
    return next((d for d in found if label(d) == text.strip()), None)


def _checked(d: WageDecision) -> bool:
    return d.checked_by_id is not None and d.checked_date is not None


def class_map(bid: Bid) -> dict[str, str]:
    """Labor class → the classification of the wage decisions a person said it is (BS-011)."""
    rows = WageClassMap.objects.filter(bid=bid)
    return dict(rows.values_list("wage_class", "classification"))


def _rate(d: WageDecision, wage_class: str, names: dict[str, str]) -> WageRate | None:
    """The decision's row of the same name, or of the classification the class is mapped to."""
    rates = {r.classification: r for r in d.rates.all()}
    return rates.get(wage_class) or rates.get(names.get(wage_class, ""))


def line_wage(bid: Bid, wage_class: str, text: str) -> tuple[Tracked, Tracked] | None:
    """Base rate and fringe of a T5 line from its wage decision (7.4d rule 1); None when the
    line names none or the bid holds none (estimate.line_rate then uses the bid rate row).
    Refused (GridInputError) when the bid holds decisions and the text names none of them."""
    if not text.strip():
        return None
    found = decisions(bid)
    if not found:
        return None
    d = resolve(found, text)
    if d is None:
        raise GridInputError(
            {"wage_decision": f"not a wage decision of this bid version: {text} (7.4d rule 4)"}
        )
    row = _rate(d, wage_class, class_map(bid))
    if row is None:
        missing = Tracked.unknown(
            f"classification {wage_class or '(blank)'} not in wage decision {label(d)} (AT-E10)"
        )
        return missing, missing

    def cite(t: Tracked) -> Tracked:
        t = replace(t, source_ref=t.source_ref or f"Wage decision {label(d)}")
        t = replace(t, as_of=t.as_of or d.published_date)
        if t.marker is Marker.NONE and not _checked(d):
            return replace(t, marker=Marker.NOT_VERIFIED, reason=f"{label(d)}: {NOT_CHECKED}")
        return t

    return (
        cite(getattr(row, "base_rate")),  # noqa: B009 (TrackedField property)
        cite(getattr(row, "fringe")),  # noqa: B009
    )


def _team(bid: Bid, by: User) -> None:
    if by.pk not in {u.pk for u in team_people(bid)}:
        raise GridInputError({"": "only the bid team records wage decisions"})


def _current(d: WageDecision) -> None:
    if d.version_id != getattr(latest_version(d.bid), "pk", None):
        raise GridInputError({"": "only the latest bid version's wage decisions change"})


@transaction.atomic
def add_decision(
    bid: Bid,
    *,
    by: User,
    identifier: str,
    modification_no: str,
    locality: str,
    construction_type: str,
    applies_to: str = "",
    source_url: str = "",
    source_doc_id: str = "",
    published_date: date | None = None,
    supersedes: WageDecision | None = None,
    issuing_authority: str = "Federal",
    authority_ref: str = "",
) -> WageDecision:
    """Record a wage decision (status Proposed) on the latest version (4D.4 C); 7.4h:
    issuing_authority Federal, State or Local, with the authority's reference."""
    _team(bid, by)
    version = latest_version(bid)
    fields = {
        "identifier": identifier.strip(),
        "modification_no": modification_no.strip(),
        "locality": locality.strip(),
        "construction_type": construction_type.strip(),
    }
    errors = {k: "required (4D.4 C)" for k, v in fields.items() if not v}
    if issuing_authority not in WD_AUTHORITIES:
        errors["issuing_authority"] = ", ".join(WD_AUTHORITIES) + " (7.4h)"
    if version is None:
        errors[""] = "the bid has no version"
    elif any(label(d) == _label(fields) for d in decisions(bid)):
        errors["modification_no"] = "this decision and modification is already recorded"
    if errors or version is None:
        raise GridInputError(errors)
    standing = estimate.none_applies(bid)
    with audit_context(person=str(by.pk), source="user", reason="wage decision"):
        made = WageDecision.objects.create(
            bid=bid,
            version=version,
            applies_to=applies_to.strip(),
            source_url=source_url.strip(),
            source_doc_id=source_doc_id.strip(),
            published_date=published_date,
            supersedes=supersedes,
            issuing_authority=issuing_authority,
            authority_ref=authority_ref.strip(),
            created_by=by,
            **fields,
        )
    if standing is not None:  # BS-058: a recorded decision ends "none applies"
        _end(standing, by, f"wage decision {label(made)} recorded")
    return made


@transaction.atomic
def add_rate(
    d: WageDecision, classification: str, *, by: User, base_rate: Tracked, fringe: Tracked
) -> WageRate:
    """Record (or change) one classification of a decision (4D.6 wage_rate)."""
    _team(d.bid, by)
    _current(d)
    if not classification.strip():
        raise GridInputError({"classification": "required (4D.4 C)"})
    row = WageRate.objects.filter(decision=d, classification=classification.strip()).first()
    if row is None:
        row = WageRate(decision=d, classification=classification.strip(), created_by=by)
    else:
        row.updated_by = by
    setattr(row, "base_rate", base_rate)  # noqa: B010 (TrackedField property)
    setattr(row, "fringe", fringe)  # noqa: B010
    with audit_context(person=str(by.pk), source="user", reason="wage rate"):
        row.save()
    return row


@transaction.atomic
def record_check(d: WageDecision, *, by: User, checked_date: date | None = None) -> None:
    """Record who checked the decision against its published text, and when (4D.4 C)."""
    _team(d.bid, by)
    _current(d)
    day = checked_date or timezone.localdate()
    if day > timezone.localdate():
        raise GridInputError({"checked_date": "not in the future"})
    d.checked_by, d.checked_date, d.updated_by = by, day, by
    with audit_context(person=str(by.pk), source="user", reason="wage decision checked"):
        d.save()
        for row in carried(d):  # the check compared every rate with the published text
            for name in ("base_rate", "fringe"):
                t: Tracked = getattr(row, name)
                if t.marker is Marker.NOT_VERIFIED and (t.reason or "").startswith(CARRIED):
                    setattr(row, name, replace(t, marker=Marker.NONE, reason=None))
            row.updated_by = by
            row.save()


CARRIED = "carried over from "


def carried(d: WageDecision) -> list[WageRate]:
    """The rates of d that were carried over from the decision it replaces and not checked."""
    return [
        r
        for r in WageRate.objects.filter(decision=d).order_by("classification")
        if any((getattr(r, n).reason or "").startswith(CARRIED) for n in ("base_rate", "fringe"))
    ]


def _carry_rates(old: WageDecision, new: WageDecision, by: User) -> None:
    """BS-032: a modification often changes one rate; the others are not typed again."""
    for row in WageRate.objects.filter(decision=old).order_by("classification"):
        kept: dict[str, Tracked] = {}
        for name in ("base_rate", "fringe"):
            t: Tracked = getattr(row, name)
            if t.value is not None and t.marker is not Marker.KNOWN_ZERO:
                t = Tracked(
                    t.value, Marker.NOT_VERIFIED, f"Wage decision {label(new)}",
                    reason=f"{CARRIED}{label(old)}",
                )  # fmt: skip
            kept[name] = t
        add_rate(new, row.classification, by=by, **kept)


def governing(bid: Bid) -> WageDecision | None:
    """The bid's one Governing decision; None when there is none or more than one (each then
    covers its own part of the work, and the line has to say which)."""
    found = [d for d in decisions(bid) if d.status == "Governing" and not d.successors.all()]
    return found[0] if len(found) == 1 else None


def line_start(bid: Bid) -> dict[str, str]:
    """What a new T5 line starts with (BS-011): the governing decision."""
    d = governing(bid)
    return {} if d is None else {"wage_decision": label(d)}


def to_link(bid: Bid) -> list[EstimateLine]:
    """Lines with labor that name no decision, or one the governing decision replaced."""
    d = governing(bid)
    if d is None:
        return []
    found = decisions(bid)
    out = []
    for line in EstimateLine.objects.filter(bid=bid, item__status=ItemStatus.ACTIVE).order_by(
        "item_id"
    ):
        named = resolve(found, line.wage_decision)
        labor = getattr(line, "labor_cost").marker is not Marker.NOT_APPLICABLE  # noqa: B009
        if labor and line.wage_class and (
            not line.wage_decision or (named is not None and d.supersedes_id == named.pk)
        ):  # fmt: skip
            out.append(line)
    return out


@transaction.atomic
def link_lines(bid: Bid, *, by: User) -> list[str]:
    """Name the governing decision on every line of to_link() and price them again."""
    _team(bid, by)
    d = governing(bid)
    if d is None:
        raise GridInputError({"": "the bid has no single governing wage decision"})
    rows = to_link(bid)
    with audit_context(person=str(by.pk), source="user", reason=f"wage decision {label(d)}"):
        for line in rows:
            estimate.use_wage_decision(bid, line, label(d), by=by)
    return [line.item_id for line in rows]


def unmapped(bid: Bid) -> list[str]:
    """Labor classes of the estimate that the governing decision has no rate for."""
    d = governing(bid)
    if d is None:
        return []
    names = class_map(bid)
    used = {line.wage_class for line in [*_lines(bid), *to_link(bid)] if line.wage_class}
    return sorted(c for c in used if _rate(d, c, names) is None)


@transaction.atomic
def map_class(bid: Bid, wage_class: str, classification: str, *, by: User) -> None:
    """Record that a labor class is a classification of the governing decision (BS-011)."""
    _team(bid, by)
    d = governing(bid)
    if d is None:
        raise GridInputError({"": "the bid has no single governing wage decision"})
    if not wage_class or classification not in {r.classification for r in d.rates.all()}:
        raise GridInputError({"classification": f"choose a classification of {label(d)}"})
    row = WageClassMap.objects.filter(bid=bid, wage_class=wage_class).first()
    if row is None:
        row = WageClassMap(bid=bid, wage_class=wage_class, created_by=by)
    row.classification, row.updated_by = classification, by
    with audit_context(person=str(by.pk), source="user", reason="wage class"):
        row.save()
        for line in _lines(bid):
            if line.wage_class == wage_class and line.wage_decision == label(d):
                estimate.use_wage_decision(bid, line, label(d), by=by)


@transaction.atomic
def receive_modification(
    old: WageDecision,
    *,
    by: User,
    modification_no: str,
    published_date: date | None = None,
    source_doc_id: str = "",
) -> WageDecision:
    """7.4d rule 3: a new Proposed decision superseding old; in the same transaction the
    wage-change reopen fires (Q8 steps, Pricing Approver approval cleared) and every line on
    old is flagged "re-price: wage modification" (reprice_lines)."""
    _current(old)
    if old.status not in LIVE or old.successors.exists():
        raise GridInputError({"": f"{label(old)} already has a modification or is not live"})
    new = add_decision(
        old.bid,
        by=by,
        identifier=old.identifier,
        modification_no=modification_no,
        locality=old.locality,
        construction_type=old.construction_type,
        applies_to=old.applies_to,
        source_url=old.source_url,
        source_doc_id=source_doc_id,
        published_date=published_date,
        supersedes=old,
        issuing_authority=old.issuing_authority,
        authority_ref=old.authority_ref,
    )
    _carry_rates(old, new, by)
    try:
        steps.record_change(
            old.bid.bid_id,
            ChangeTrigger.WAGE_CHANGE,
            by=str(by.pk),
            detail=f"Wage modification {label(new)} supersedes {label(old)}",
            rows=tuple(reprice_lines(old.bid)),
        )
    except steps.StepRefused as exc:
        raise GridInputError({"": str(exc)}) from exc
    return new


# ---- "No wage decision applies" (B148, BS-058) ----
LEAD_RECORDS = "only the bid's Contracts Lead records whether a wage decision applies"
CLOSED = (
    BidStatus.SUBMITTED.value,
    BidStatus.AWARDED.value,
    BidStatus.NOT_AWARDED.value,
    BidStatus.WITHDRAWN.value,
)


def _lead_may_change(bid: Bid, by: User, reason: str) -> None:
    errors: dict[str, str] = {}
    if not is_contracts_lead(bid, by):
        errors[""] = LEAD_RECORDS
    elif Bid.objects.get(pk=bid.pk).status in CLOSED:
        errors[""] = "the bid is submitted, decided or withdrawn"
    if not reason.strip():
        errors["reason"] = "give the reason"
    if errors:
        raise GridInputError(errors)


@transaction.atomic
def record_not_applicable(bid: Bid, *, by: User, reason: str) -> WageNotApplicable:
    """The Contracts Lead records that no wage decision applies to the bid (who, when, why)."""
    _lead_may_change(bid, by, reason)
    if decisions(bid):
        raise GridInputError({"": "the bid holds a wage decision, so one applies"})
    if estimate.none_applies(bid) is not None:
        raise GridInputError({"": "it is already recorded"})
    with audit_context(person=str(by.pk), source="user", reason="no wage decision applies"):
        row = WageNotApplicable.objects.create(
            bid=bid,
            person=by,
            official_name=by.get_full_name() or by.username,
            designation=Designation.CONTRACTS_LEAD.value,
            on=timezone.localdate(),
            reason=reason.strip(),
            created_by=by,
        )
    _after_change(bid, by, "Recorded: no wage decision applies")
    return row


@transaction.atomic
def withdraw_not_applicable(bid: Bid, *, by: User, reason: str) -> None:
    _lead_may_change(bid, by, reason)
    standing = estimate.none_applies(bid)
    if standing is None:
        raise GridInputError({"": "nothing is recorded"})
    _end(standing, by, reason.strip())


def _end(row: WageNotApplicable, by: User, reason: str) -> None:
    row.withdrawn_by, row.withdrawn_on = by, timezone.localdate()
    row.withdrawn_reason, row.updated_by = reason, by
    with audit_context(person=str(by.pk), source="user", reason="no wage decision withdrawn"):
        row.save()
    _after_change(row.bid, by, f"Withdrawn: no wage decision applies ({reason})")


def _after_change(bid: Bid, by: User, detail: str) -> None:
    """Price every T5 line again, then reopen as for a wage change (Appendix B Q8), which
    clears the price approval."""
    with audit_context(person=str(by.pk), source="user", reason=detail):
        found = decisions(bid)
        for line in EstimateLine.objects.filter(bid=bid, item__status=ItemStatus.ACTIVE).order_by(
            "item_id"
        ):
            text = line.wage_decision
            if found and text.strip() and resolve(found, text) is None:
                text = ""  # 7.4d rule 4: names no decision of this bid; the change log keeps it
            estimate.use_wage_decision(bid, line, text, by=by)
    try:
        steps.record_change(bid.bid_id, ChangeTrigger.WAGE_CHANGE, by=str(by.pk), detail=detail)
    except steps.StepRefused as exc:
        raise GridInputError({"": str(exc)}) from exc


def is_contracts_lead(bid: Bid, user: User) -> bool:
    return user.pk in {u.pk for u in team_people(bid)} and DbRoleTable().holds(
        str(user.pk), Designation.CONTRACTS_LEAD
    )


@transaction.atomic
def determine(
    d: WageDecision,
    *,
    by: User,
    authority: str,
    file_id: str,
    timing_check: RegulatoryCheck | None = None,
) -> WageDetermination:
    """7.4d rule 2: the Contracts Lead's determination that d governs the bid (authority,
    date, evidence file). A modification also needs a verified WageDecision regulatory_check
    of publication timing versus bid opening that applies. Any other Governing decision of
    the same applies_to scope, and the decision d supersedes, become Superseded."""
    bid = d.bid
    errors: dict[str, str] = {}
    if not is_contracts_lead(bid, by):
        errors[""] = "only the bid's Contracts Lead records the determination (7.4d rule 2)"
    _current(d)
    if d.status != "Proposed":
        errors["status"] = f"{label(d)} is {d.status}, not Proposed"
    if not authority.strip():
        errors["authority"] = "state the authority (4D.4 C)"
    evidence = file_of(bid, file_id)
    if evidence is None:
        errors["file_id"] = "a current file of this bid"
    if d.supersedes_id is not None and not _timing_ok(d, timing_check):
        errors["timing_check"] = (
            "a modification governs only with a verified WageDecision regulatory check of "
            "publication timing versus bid opening that applies (7.4d rule 2)"
        )
    if errors or evidence is None:
        raise GridInputError(errors)
    with audit_context(person=str(by.pk), source="user", reason="wage determination"):
        det = WageDetermination.objects.create(
            bid=bid,
            decision=d,
            person=by,
            official_name=by.get_full_name() or by.username,
            designation=Designation.CONTRACTS_LEAD.value,
            on=timezone.localdate(),
            authority=authority.strip(),
            evidence=evidence,
            timing_check=timing_check,
            created_by=by,
        )
        for other in decisions(bid):
            if other.pk != d.pk and (
                other.pk == d.supersedes_id
                or (other.status == "Governing" and other.applies_to == d.applies_to)
            ):
                other.status, other.updated_by = "Superseded", by
                other.save()
        d.status, d.governs, d.updated_by = "Governing", det, by
        d.save()
    return det


def _timing_ok(d: WageDecision, check: RegulatoryCheck | None) -> bool:
    return (
        check is not None
        and check.bid_id == d.bid_id
        and check.version_id == d.version_id
        and check.subject_type == "WageDecision"
        and check.applies == "Yes"
        and regulatory.state(check) == regulatory.VERIFIED
    )


def _lines(bid: Bid) -> list[EstimateLine]:
    return list(
        EstimateLine.objects.filter(bid=bid, item__status=ItemStatus.ACTIVE)
        .exclude(wage_decision="")
        .order_by("item_id")
    )


def reprice_lines(bid: Bid) -> list[str]:
    """Item IDs of T5 lines on a decision that a modification supersedes (7.4d rule 3)."""
    found = decisions(bid)
    return [
        line.item_id
        for line in _lines(bid)
        if (d := resolve(found, line.wage_decision)) is not None and d.successors.all()
    ]


def problems(bid: Bid) -> list[str]:
    """G-5 reasons (4D.5, 7.4d rule 5): unchecked decisions, a scope with no Governing
    decision, a modification awaiting its determination, and each T5 line that names an
    unrecorded, superseded or non-Governing decision or an unmapped classification."""
    found = decisions(bid)
    if not found:
        return []  # TODO(design): not triggered (see the module docstring)
    lines, names = _lines(bid), class_map(bid)
    live = [d for d in found if d.status in LIVE]
    reasons = [f"{label(d)}: {NOT_CHECKED}" for d in live if not _checked(d)]
    for scope in sorted({d.applies_to for d in live}):
        if not any(d.status == "Governing" for d in live if d.applies_to == scope):
            where = f" for {scope}" if scope else ""
            reasons.append(f"no Governing wage decision{where}: Contracts Lead determination")
    reasons += [
        f"{label(d)}: modification awaits the Contracts Lead determination (7.4d rule 3)"
        for d in live
        if d.supersedes_id is not None and d.status == "Proposed"
    ]
    for line in lines:
        if getattr(line, "labor_cost").marker is Marker.NOT_APPLICABLE:  # noqa: B009
            continue  # BS-052: 7.4d rule 1 covers only lines "using prevailing-wage labor"
        d = resolve(found, line.wage_decision)
        where = f"T5 {line.item_id}"
        if d is None:
            reasons.append(f"{where}: wage decision {line.wage_decision} not recorded")
        elif d.successors.all():
            reasons.append(f"{where}: {REPRICE} ({label(d)})")
        elif d.status != "Governing":
            reasons.append(f"{where}: {label(d)} is {d.status}, not Governing (7.4d rule 5)")
        elif _rate(d, line.wage_class, names) is None:
            reasons.append(
                f"{where}: classification {line.wage_class or '(blank)'} not in {label(d)}: "
                "labor cost Unknown (G-5)"
            )
    from app.estimating import costsummaryprice  # noqa: PLC0415 (it imports this module)

    return reasons + costsummaryprice.wage_problems(bid)  # CS2d (7.15.3)


# ---- 7.4h state and local wage decisions (block B51a) ----
STATE_LOCAL = ("State", "Local")
NOT_APPLICABLE_YET = (
    "applicability Not verified: no verified regulatory check that the {who} act applies (7.4h)"
)


@transaction.atomic
def link_applicability(d: WageDecision, check: RegulatoryCheck, *, by: User) -> None:
    """7.4h "Whether a state act applies is a regulatory_check": link a WageDecision
    regulatory_check of the same bid version to a State or Local decision."""
    _team(d.bid, by)
    _current(d)
    errors: dict[str, str] = {}
    if d.issuing_authority not in STATE_LOCAL:
        errors["issuing_authority"] = "only a State or Local decision takes this check (7.4h)"
    if (check.bid_id, check.version_id, check.subject_type) != (
        d.bid_id,
        d.version_id,
        "WageDecision",
    ):
        errors["applicability_check"] = "a WageDecision regulatory check of this bid version"
    if errors:
        raise GridInputError(errors)
    d.applicability_check, d.updated_by = check, by
    with audit_context(person=str(by.pk), source="user", reason="wage act applicability"):
        d.save()


def applicability(d: WageDecision) -> tuple[Marker, str]:
    """7.4h, AT-ST1: a State or Local decision's applicability is Not verified until its
    linked regulatory check is verified and applies; (Marker.NONE, "") otherwise. A Federal
    decision keeps the 7.4d rules (no 7.4h check)."""
    if d.issuing_authority not in STATE_LOCAL:
        return regulatory.VERIFIED
    why = NOT_APPLICABLE_YET.format(who=d.issuing_authority.lower())
    check = d.applicability_check
    if check is None:
        return Marker.NOT_VERIFIED, why
    marker, reason = regulatory.state(check)
    if marker is not Marker.NONE:
        return Marker.NOT_VERIFIED, f"{why}: {reason}"
    if check.applies != "Yes":
        return Marker.NOT_VERIFIED, f"{why}: the check found the act does not apply"
    return regulatory.VERIFIED


def applicability_problems(bid: Bid) -> list[str]:
    """G-5 reasons from 7.4h: each Governing State or Local decision not yet verified."""
    reasons = []
    for d in decisions(bid):
        marker, why = applicability(d)
        if d.status == "Governing" and marker is not Marker.NONE:
            reasons.append(f"{label(d)}: {why}")
    return reasons


def gate(bid: Bid) -> TestResult:
    """4D.5 G-5: Not verified while any reason stands (7.4h applicability included; it
    does not guard the steps, TODO(design) in the B51 BLOCKNOTES entry)."""
    reasons = problems(bid) + applicability_problems(bid)
    return TestResult(Outcome.NOT_VERIFIED, tuple(reasons)) if reasons else TestResult.passed()


def load() -> None:
    """Called by apps.py: gate G-5 (holds), its step guards and the T5 wage-rate source."""
    evaluation.register(
        evaluation.Kind.GATE, GATE_ID, gate, name=dict(evaluation.GATES)[GATE_ID], holds=True
    )
    for step in GUARDED_STEPS:
        acceptance.register_guard(step, GATE_ID, problems)
    estimate.register_wage_rates(line_wage)
