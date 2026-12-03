"""Company settings: labor rate card and service process rate card (4D.3, 4D.6).

Design 4D.3 rows "Rate card" and "Service process rate card", the 4D.3 note "Bid labor
rates" (AT-C14) and Appendix B B.3 (rates have no default); B15c2 (second part of B15c,
plan approved by the design owner 2026-11-28 under the standing approval of all plans).

- A card is a whole version: kind, scope (one business unit, or all units when unit is
  None), name, effective_from, optional effective_to, its lines and a reason (plan Q5). A
  change applies when saved; rate-card changes need no second approval (B15c).
- Effective dates of cards of one kind and one scope never overlap (plan Q4). A new card
  that starts after an open-ended card closes that card the day before; any other overlap
  is refused. On a day, a unit's own card wins over an all-units card.
- Labor lines: classification, base rate and fringe in dollars per hour, burden entered as a
  percent and stored as a fraction 0 to 1 (plan Q1, "burden is a fraction"). Service lines:
  process from 7.4b Lists J and test type from Lists K, rate and a unit from the Lists "Unit"
  column (plan Q3, Q6). A blank value is Unknown, never zero; an entered 0 is Known zero with
  the card's reason (5.1).
- rates_in_effect() gives the rows the Bid block copies into a new bid's rate table, each
  value with source "Company rate card", the card name and the as-of date (4D.3, AT-C14).
- Every save writes B12a change-log rows with person and reason, and an "Administrator
  action" audit event.

TODO(design): 4D.6 kind "Equipment": 4D.3 names no equipment rate card; refused (plan Q2).
TODO(design): 4D.3 "Service process rate card ... rate, unit": no unit list; the 7.4b Lists
"Unit" column (a T4 list) is used (plan Q3).
TODO(design): 4D.3 "Effective dates must not overlap": applied per kind and scope (plan Q4);
an all-units card and a unit card may overlap, the unit card winning for that unit.
TODO(design): 4D.3 "Bid labor rates ... as-of date": the line's as_of, which is the card's
effective_from (plan Q7). Copying into a bid, bid changes and refresh are the Bid block's.
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import date, timedelta
from decimal import Decimal

from django.db import transaction
from django.db.models import Q, QuerySet

from app.core.access import is_administrator
from app.core.audit import audit_context, record_event
from app.core.companysettings import AnyUser, SettingRefused, require_business_unit
from app.core.models import RATE_UNITS, AuditKind, RateCard, RateCardKind, RateCardLine
from app.rules.contracts import Marker
from app.rules.tracked import Tracked

SOURCE = "Company rate card"  # 4D.3 "Bid labor rates"
LABOR_UNIT = "HR"
SERVICE_UNITS = RATE_UNITS
PROCESSES = (  # 7.4b Lists sheet, column J "Process"
    "Critical Clean",
    "Oxygen Clean",
    "Ultrasonic Clean",
    "Passivation",
    "Field Clean",
    "AM Part Clean",
    "Fabrication",
    "Welding",
    "Blast and Paint",
)
TESTS = (  # 7.4b Lists sheet, column K "Test"
    "None",
    "Hydrostatic",
    "Pneumatic",
    "Cryogenic/Coldshock",
    "Bubble Point",
    "Valve Recertification",
)
BUILT_KINDS = (RateCardKind.LABOR, RateCardKind.SERVICE_PROCESS)
MAX_LINES = 20  # rows offered on the page (build choice)
SEPARATOR = " | "  # service key = process | test (plan Q6)
MONEY_RE = re.compile(r"[0-9]{1,14}(\.[0-9]{1,4})?\Z")  # fits numeric(18,4)
PERCENT_RE = re.compile(r"[0-9]{1,3}(\.[0-9]{1,2})?\Z")  # 2 places -> a 4-place fraction
BLANK = "left blank on the company rate card"
NO_FRINGE = "service process line: no fringe or burden (4D.3)"


@dataclass(frozen=True)
class LineInput:
    key: str
    unit: str
    base_rate: Tracked
    fringe: Tracked
    burden_pct: Tracked


@dataclass(frozen=True)
class CompanyRate:
    """One company row in effect on a day, for the bid rate table (4D.3, AT-C14)."""

    kind: str
    key: str
    unit: str
    base_rate: Tracked
    fringe: Tracked
    burden_pct: Tracked
    source: str
    card_id: int
    card_name: str
    as_of: date


def line_values(line: RateCardLine) -> tuple[Tracked, Tracked, Tracked]:
    """A line's base rate, fringe and burden as Tracked values (5.1)."""
    return (
        getattr(line, "base_rate"),  # noqa: B009 (TrackedField property)
        getattr(line, "fringe"),  # noqa: B009
        getattr(line, "burden_pct"),  # noqa: B009
    )


def can_view(user: AnyUser) -> bool:
    return is_administrator(user)


def _kind(kind: str) -> RateCardKind:
    if kind not in BUILT_KINDS:
        raise SettingRefused(
            f"rate card kind {kind!r} is not built (4D.3 names Labor and ServiceProcess only)", 404
        )
    return RateCardKind(kind)


def _scope(kind: str, unit: str | None) -> QuerySet[RateCard]:
    found = RateCard.objects.filter(kind=kind)
    return found.filter(unit__isnull=True) if unit is None else found.filter(unit_id=unit)


def cards(kind: str, unit: str | None) -> list[RateCard]:
    """Every card of a kind and scope, newest start first."""
    return list(_scope(_kind(kind), unit).order_by("-effective_from", "-card_id"))


def all_cards(kind: str) -> list[RateCard]:
    """Every card of a kind, all scopes, for the page."""
    return list(
        RateCard.objects.filter(kind=_kind(kind))
        .prefetch_related("lines")
        .order_by("unit_id", "-effective_from", "-card_id")
    )


def _covers(day: date) -> Q:
    return Q(effective_from__lte=day) & (Q(effective_to__isnull=True) | Q(effective_to__gte=day))


def active_scopes(day: date) -> set[tuple[str, str | None]]:
    """Rate-card kinds and scopes that cover the day. None covers all units."""
    return set(RateCard.objects.filter(_covers(day)).values_list("kind", "unit_id").distinct())


def card_in_effect(kind: str, unit: str | None, day: date) -> RateCard | None:
    """The card of a kind in effect for a unit on a day: the unit's own card, else the
    all-units card (B15c); None = no rates (Unknown, B.3)."""
    scopes = ([unit] if unit is not None else []) + [None]
    for scope in scopes:
        found = _scope(_kind(kind), scope).filter(_covers(day)).first()
        if found is not None:
            return found
    return None


def rates_in_effect(business_unit: str, day: date, kind: str | None = None) -> list[CompanyRate]:
    """The company rows in effect for a business unit on a day (4D.3 "Bid labor rates").

    Each value keeps its marker (a blank rate stays Unknown) and carries source "Company rate
    card" and the line's as-of date. kind None gives Labor and ServiceProcess rows. Refuses a
    unit not in company settings or inactive. [] = no card in effect: rates Unknown.
    """
    require_business_unit(business_unit)
    rows: list[CompanyRate] = []
    for each in [kind] if kind is not None else list(BUILT_KINDS):
        card = card_in_effect(each, business_unit, day)
        if card is None:
            continue
        for line in card.lines.order_by("key"):
            base, fringe, burden = (
                replace(v, source_ref=SOURCE, as_of=line.as_of) for v in line_values(line)
            )
            rows.append(
                CompanyRate(
                    card.kind,
                    line.key,
                    line.unit,
                    base,
                    fringe,
                    burden,
                    SOURCE,
                    card.card_id,
                    card.name,
                    line.as_of,
                )
            )
    return rows


# --- form input ---


def _money(text: str, what: str, reason: str) -> Tracked:
    text = text.strip().replace(",", "").removeprefix("$")
    if text == "":
        return Tracked.unknown(BLANK)
    if not MONEY_RE.match(text):
        raise SettingRefused(f"{what}: enter dollars, for example 42.50, or leave it blank")
    value = Decimal(text)
    return Tracked.known_zero(reason) if value == 0 else Tracked(value, Marker.NONE)


def _burden(text: str, what: str, reason: str) -> Tracked:
    text = text.strip().removesuffix("%").strip()
    if text == "":
        return Tracked.unknown(BLANK)
    if not PERCENT_RE.match(text) or Decimal(text) > 100:
        raise SettingRefused(f"{what}: enter a percent from 0 to 100, for example 35")
    value = Decimal(text) / 100  # burden is a fraction (4D.3, plan Q1)
    return Tracked.known_zero(reason) if value == 0 else Tracked(value, Marker.NONE)


def lines_from_form(kind: str, data: Mapping[str, str], reason: str) -> list[LineInput]:
    """Lines from the page's rows; rows left wholly blank are skipped."""
    kind = _kind(kind)
    reason = reason.strip() or "entered as 0"
    lines: list[LineInput] = []
    for n in range(1, MAX_LINES + 1):
        row = {
            f: data.get(f"{f}_{n}", "").strip()
            for f in ("key", "process", "test", "unit", "base", "fringe", "burden")
        }
        if not any(row.values()):
            continue
        what = f"row {n}"
        if kind == RateCardKind.LABOR:
            if not row["key"]:
                raise SettingRefused(f"{what}: enter the labor classification")
            lines.append(
                LineInput(
                    row["key"],
                    LABOR_UNIT,
                    _money(row["base"], f"{what} base rate", reason),
                    _money(row["fringe"], f"{what} fringe", reason),
                    _burden(row["burden"], f"{what} burden", reason),
                )
            )
        else:
            if row["process"] not in PROCESSES:
                raise SettingRefused(f"{what}: choose a process from the Lists (column J)")
            if row["test"] not in TESTS:
                raise SettingRefused(f"{what}: choose a test type from the Lists (column K)")
            if row["unit"] not in SERVICE_UNITS:
                raise SettingRefused(f"{what}: choose a unit ({', '.join(SERVICE_UNITS)})")
            lines.append(
                LineInput(
                    row["process"] + SEPARATOR + row["test"],
                    row["unit"],
                    _money(row["base"], f"{what} rate", reason),
                    Tracked.not_applicable(NO_FRINGE),
                    Tracked.not_applicable(NO_FRINGE),
                )
            )
    return lines


def validate(kind: str, lines: list[LineInput]) -> None:
    """The 4D.3 rules a card's lines must meet (also applied to lines not from the form)."""
    kind = _kind(kind)
    if not lines:
        raise SettingRefused("enter at least one line")
    keys = [line.key for line in lines]
    if any(not k or len(k) > 120 for k in keys):
        raise SettingRefused("each line needs a name of 1 to 120 characters")
    if len(set(keys)) != len(keys):
        raise SettingRefused("each line may appear only once on a card")
    for line in lines:
        if kind == RateCardKind.LABOR:
            if line.unit != LABOR_UNIT:
                raise SettingRefused(f"{line.key}: labor rates are per hour ({LABOR_UNIT})")
            burden = line.burden_pct
            if burden.value is not None and not (0 <= burden.value <= 1):
                raise SettingRefused(f"{line.key}: burden is a fraction from 0 to 1 (4D.3)")
            if burden.marker is Marker.NOT_APPLICABLE:
                raise SettingRefused(f"{line.key}: burden cannot be Not applicable")
        else:
            process, _, test = line.key.partition(SEPARATOR)
            if process not in PROCESSES or test not in TESTS:
                raise SettingRefused(f"{line.key}: process and test must come from the Lists")
            if line.unit not in SERVICE_UNITS:
                raise SettingRefused(f"{line.key}: unit {line.unit!r} is not in the Lists")
        for value in (line.base_rate, line.fringe):
            if value.value is not None and value.value < 0:
                raise SettingRefused(f"{line.key}: rates cannot be negative")


def _overlaps(a_from: date, a_to: date | None, b_from: date, b_to: date | None) -> bool:
    return a_from <= (b_to or date.max) and b_from <= (a_to or date.max)


def save_card(
    user: AnyUser,
    kind: str,
    unit: str | None,
    name: str,
    effective_from: date,
    effective_to: date | None,
    lines: list[LineInput],
    reason: str,
    source_ref: str = "",
) -> RateCard:
    """Save a new card version (plan Q5). Administrators only; applies when saved."""
    if not is_administrator(user):
        raise SettingRefused("only an Administrator changes company settings", 403)
    me = str(user.pk)
    kind = _kind(kind)
    name, reason = name.strip(), reason.strip()
    if not name or len(name) > 120:
        raise SettingRefused("the card needs a name of 1 to 120 characters")
    if not reason:
        raise SettingRefused("give a reason for the change")
    if unit is not None:
        require_business_unit(unit)
    if effective_to is not None and effective_to < effective_from:
        raise SettingRefused("the end date is before the start date")
    validate(kind, lines)
    with transaction.atomic(), audit_context(person=me, reason=reason):
        existing = list(_scope(kind, unit).select_for_update())
        closing = [
            c for c in existing if c.effective_to is None and c.effective_from < effective_from
        ]
        for card in existing:
            card_to = effective_from - timedelta(days=1) if card in closing else card.effective_to
            if _overlaps(card.effective_from, card_to, effective_from, effective_to):
                raise SettingRefused(
                    f"the dates overlap {card.name!r} ({card.effective_from} to "
                    f"{card.effective_to or 'open'}); effective dates must not overlap (4D.3)",
                    409,
                )
        for card in closing:
            card.effective_to = effective_from - timedelta(days=1)
            card.save()
        card = RateCard.objects.create(
            unit_id=unit,
            kind=kind,
            name=name,
            effective_from=effective_from,
            effective_to=effective_to,
            source_ref=source_ref.strip(),
            reason=reason,
            changed_by=me,
        )
        for line in lines:
            row = RateCardLine(card=card, key=line.key, unit=line.unit, as_of=effective_from)
            setattr(row, "base_rate", line.base_rate)  # noqa: B010 (TrackedField property)
            setattr(row, "fringe", line.fringe)  # noqa: B010
            setattr(row, "burden_pct", line.burden_pct)  # noqa: B010
            row.save()
        record_event(
            AuditKind.ADMIN_ACTION,
            f"{kind} rate card {name!r} saved",
            person=me,
            detail={
                "card_id": card.card_id,
                "unit": unit or "all units",
                "effective_from": effective_from.isoformat(),
                "closed": [c.card_id for c in closing],
                "reason": reason,
            },
        )
        return card
