"""4D.4 D threshold table and the bid's expected award date (block B73a, AT-C15).

"Dollar thresholds are kept in a table, not as single values. ... A bid picks each
threshold by its own regulation_baseline and its expected award date ... Rows are seeded as
suggested and Not verified." (4D.4 D)

- add_row() / record_check(): an Administrator adds a regulatory_threshold row and records
  who checked it, when, and against which official source. The amount is never edited.
- record_award_date() / award_date(): the bid team records the expected award date.
- pick(bid, key): the row for the bid's current regulation_baseline (basis and deviation
  name) whose date rule starts on or before the expected award date; the latest such
  start wins. Its amount is Not verified until the row is checked (state()).

TODO(design): 4D.4 D names no owner for the table (an Administrator, like the B72a review
stages) or for the award date (the bid team). "for a modification, the contract's date
rule" is not built (no modification record yet). 4D.4 D gives both date rules ("applies to
solicitations issued, or contracts awarded, on or after a date") but picks by the expected
award date only, and the bid holds no solicitation issue date: both rules are compared
with the expected award date. Threshold keys are free text (4D.4 D lists them "for
example"); CERTIFIED_DATA is the key 7.5b's data decision reads.
"""

from __future__ import annotations

import dataclasses
import uuid
from datetime import date, datetime
from typing import cast

from django.db import transaction
from django.utils import timezone

from app.core.access import is_administrator
from app.core.audit import audit_context
from app.core.models import User
from app.estimating import regulatory
from app.estimating.grids import GridInputError, team_people
from app.estimating.models import (
    BASELINE_BASES,
    THRESHOLD_DATE_RULES,
    Bid,
    BidAwardDate,
    RegulatoryThreshold,
)
from app.rules.contracts import Marker
from app.rules.tracked import Tracked, TrackedDate

CERTIFIED_DATA = "Certified cost or pricing data"  # 4D.4 D key read by 7.5b (AT-CP3)
CODIFIED = BASELINE_BASES[0]
SOURCE = "Threshold table (4D.4 D)"
NO_AWARD_DATE = "expected award date Unknown (4D.4 D)"
NO_BASELINE = "no regulation baseline recorded (4D.4 D)"
NOT_CHECKED = "threshold row not checked"


@dataclasses.dataclass(frozen=True)
class Pick:
    """The row a bid picks for one key (None when none can be picked), the amount as the
    bid may use it (Unknown with no row; Not verified while the row or date is), and why."""

    row: RegulatoryThreshold | None
    amount: Tracked
    reasons: tuple[str, ...]


def amount_of(row: RegulatoryThreshold) -> Tracked:
    """The row's amount as stored (Not verified until checked)."""
    return cast(Tracked, row.amount)


def _admin(user: User) -> None:
    if not is_administrator(user):
        raise GridInputError({"": "only an Administrator changes the threshold table"})


def add_row(
    user: User,
    *,
    key: str,
    amount: Tracked,
    baseline_basis: str = CODIFIED,
    deviation: str = "",
    date_rule: str = "",
    effective_from: date | None = None,
    citation: str = "",
    suggested: bool = False,
) -> RegulatoryThreshold:
    """A new row, Not verified until record_check() (its amount is stored Not verified)."""
    _admin(user)
    errors: dict[str, str] = {}
    if not key.strip():
        errors["key"] = "name the threshold key"
    if baseline_basis not in BASELINE_BASES:
        errors["baseline_basis"] = f"one of: {', '.join(BASELINE_BASES)}"
    elif (baseline_basis == CODIFIED) == bool(deviation.strip()):
        errors["deviation"] = "a deviation name goes with an agency class deviation only"
    if date_rule and date_rule not in THRESHOLD_DATE_RULES:
        errors["date_rule"] = f"blank (Unknown) or one of: {', '.join(THRESHOLD_DATE_RULES)}"
    if amount.value is None:
        errors["amount"] = "a threshold row needs an amount"
    if errors:
        raise GridInputError(errors)
    stored = dataclasses.replace(amount, marker=Marker.NOT_VERIFIED)
    with transaction.atomic(), audit_context(person=str(user.pk), source="user", reason=SOURCE):
        return RegulatoryThreshold.objects.create(
            key=key.strip(),
            amount=stored,  # type: ignore[misc]
            baseline_basis=baseline_basis,
            deviation=deviation.strip(),
            date_rule=date_rule,
            effective_from=effective_from,
            citation=citation.strip(),
            suggested=suggested,
            created_by=user,
        )


def record_check(
    user: User,
    threshold_id: uuid.UUID | str,
    *,
    official_source: str,
    url: str,
    checked_date: date,
    citation: str = "",
    date_rule: str = "",
    effective_from: date | None = None,
    alternate_reason: str = "",
) -> RegulatoryThreshold:
    """4D.4 D "who checked it and when": the checker confirms the amount, citation, date
    rule and source. Blank citation, date rule or date keep the row's own."""
    _admin(user)
    row = RegulatoryThreshold.objects.filter(pk=threshold_id).first()
    if row is None:
        raise GridInputError({"": "not a threshold row"})
    citation = citation.strip() or row.citation
    date_rule = date_rule or row.date_rule
    effective_from = effective_from or row.effective_from
    errors: dict[str, str] = {}
    for name, value in (
        ("official_source", official_source.strip()),
        ("url", url.strip()),
        ("citation", citation),
        ("date_rule", date_rule),
        ("effective_from", effective_from),
    ):
        if not value:
            errors[name] = "required to clear Not verified (4D.4 D)"
    if date_rule and date_rule not in THRESHOLD_DATE_RULES:
        errors["date_rule"] = f"one of: {', '.join(THRESHOLD_DATE_RULES)}"
    if url.strip() and not regulatory.official_host(url) and not alternate_reason.strip():
        errors["url"] = "host not on the official list: record an alternate reason (4D.4 D)"
    if checked_date > timezone.localdate():
        errors["checked_date"] = "cannot be in the future"
    if errors:
        raise GridInputError(errors)
    row.official_source, row.url = official_source.strip(), url.strip()
    row.citation, row.date_rule, row.effective_from = citation, date_rule, effective_from
    row.alternate_reason = alternate_reason.strip()
    row.checked_by, row.checked_date = user.get_full_name() or user.username, checked_date
    old = amount_of(row)
    row.amount = Tracked(old.value, Marker.NONE, source_ref=row.url, as_of=checked_date)  # type: ignore[assignment]
    row.updated_by = user
    with transaction.atomic(), audit_context(person=str(user.pk), source="user", reason=SOURCE):
        row.save()
    return row


def state(row: RegulatoryThreshold) -> tuple[Marker, str]:
    """(Marker.NONE, "") once checked, else (Not verified, what is missing)."""
    missing = [
        name
        for name, value in (
            ("citation", row.citation),
            ("official source", row.official_source),
            ("url", row.url),
            ("date rule", row.date_rule),
            ("effective date", row.effective_from),
            ("checked by", row.checked_by),
            ("checked date", row.checked_date),
        )
        if not value
    ]
    why = [f"{NOT_CHECKED}: missing " + ", ".join(missing)] if missing else []
    if row.url and not regulatory.official_host(row.url) and not row.alternate_reason:
        why.append("url host not on the official list and no alternate reason")
    if amount_of(row).marker is not Marker.NONE:
        why.append(f"amount {amount_of(row).marker.value}")
    return (Marker.NOT_VERIFIED, "; ".join(why)) if why else (Marker.NONE, "")


def award_date(bid: Bid) -> TrackedDate:
    row = BidAwardDate.objects.filter(bid=bid).first()
    return row.expected_award_date if row else TrackedDate.unknown(NO_AWARD_DATE)  # type: ignore[return-value]


def record_award_date(
    bid: Bid, day: date | None, *, by: User, source_ref: str = "", reason: str = ""
) -> BidAwardDate:
    """The bid team records the expected award date with its source, or Unknown (None)
    with a reason. TODO(design): 4D.4 D names no owner or input; the bid team, any date."""
    if by not in team_people(bid):
        raise GridInputError({"": "only the bid team records the expected award date"})
    if day is not None and not source_ref.strip():
        raise GridInputError({"source_ref": "say where the expected award date comes from"})
    value = (
        TrackedDate(day, Marker.NONE, source_ref=source_ref.strip(), as_of=timezone.localdate())
        if day is not None
        else TrackedDate.unknown(reason.strip() or NO_AWARD_DATE)
    )
    with transaction.atomic(), audit_context(person=str(by.pk), source="user", reason=SOURCE):
        row = BidAwardDate.objects.filter(bid=bid).first()
        if row is None:
            row = BidAwardDate(bid=bid, created_by=by)
        else:
            row.updated_by = by
        row.expected_award_date = value  # type: ignore[assignment]
        row.save()
    return row


def pick(bid: Bid, key: str) -> Pick:
    """4D.4 D: the bid's row for one threshold key, by its current regulation_baseline and
    its expected award date."""
    baseline = regulatory.current_baseline(bid)
    when = award_date(bid)
    reasons = []
    if baseline is None:
        reasons.append(NO_BASELINE)
    if when.value is None:
        reasons.append(when.reason or NO_AWARD_DATE)
    if baseline is None or when.value is None:
        return Pick(None, Tracked.unknown("; ".join(reasons)), tuple(reasons))
    day = when.value.date() if isinstance(when.value, datetime) else when.value
    row = (
        RegulatoryThreshold.objects.filter(
            key=key,
            baseline_basis=baseline.basis,
            deviation=baseline.deviation.strip() if baseline.basis != CODIFIED else "",
            effective_from__lte=day,
        )
        .exclude(date_rule="")
        .order_by("-effective_from", "-created_at")
        .first()
    )
    if row is None:
        why = f"no {key} threshold row for this baseline in effect on {day.isoformat()}"
        return Pick(None, Tracked.unknown(why), (why,))
    marker, why = state(row)
    if when.marker is Marker.NOT_VERIFIED:
        marker, why = Marker.NOT_VERIFIED, "; ".join(filter(None, (why, "award date Not verified")))
    if marker is Marker.NONE:
        return Pick(row, amount_of(row), ())
    amount = Tracked(amount_of(row).value, Marker.NOT_VERIFIED, source_ref=row.url or None)
    return Pick(row, amount, (why,))
