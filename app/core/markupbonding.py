"""Company settings: standard markup bases and bonding (4D.3; 4D.6 has no table for either).

B15c3b (second part of B15c3, split 2026-11-28; plan approved under the standing approval of
all plans and recommendations).

Standard markup bases (4D.3 "Standard markup bases: overhead, fee, insurance, by BU | T6
basis + rate | Optional | Unknown | Basis from Lists M"):
- Categories Overhead, Fee and Insurance, as named in the 7.4b Lists column L (plan Q2). A
  row covers one business unit, or all units (unit None); a unit's own version wins over the
  all-units version for that unit, even when it is blank (plan Q1).
- The basis is one of the 7.4b Lists column M values, any for each category (plan Q3). A
  "% of Cost" rate is entered as a percent and stored as a fraction 0 to 1; Fixed and Per
  Duration rates are dollars; never negative; an entered 0 is Known zero with the reason
  (plan Q4). A rate with no basis is refused; a blank basis and a blank rate read Unknown; a
  basis with a blank rate keeps the rate Unknown (plan Q5).
Bonding (4D.3 "Bonding: single and aggregate capacity, surety contact | Tracked money |
Optional | Unknown"): company-wide; capacities are Tracked money, never negative; a blank
value is Unknown, never zero (Appendix B B.3 "bonding capacity"); surety contact blank =
Unknown (plan Q7). 4D.3 gives no validation ("—"), so no single-versus-aggregate rule.

Both: each save is a new version with an effective_from and a reason; the latest version
starting on or before a day is in effect (plan Q8). Administrators only; applies when saved;
no second approval. Every save writes B12a change-log rows (person, reason) and an
"Administrator action" event.

TODO(design): 7.4b Lists M "Per Duration": the duration unit is not in the sections read
(4D.3, 4D.6, 7.4b Lists, Appendix B); the rate is dollars per duration, unit Unknown (Q6).
TODO(design): 7.4b T6 "MarkupType" (Lists N): the 4D.3 row asks for "T6 basis + rate" only,
so no markup type is stored (plan Q9).
"""

import re
from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal

from django.db import transaction
from django.db.models import QuerySet
from django.utils import timezone

from app.core.access import is_administrator
from app.core.audit import audit_context, record_event
from app.core.companysettings import AnyUser, SettingRefused, business_units, require_business_unit
from app.core.models import AuditKind, BondingVersion, MarkupBase, MarkupBasis, MarkupCategory
from app.rules.contracts import Marker
from app.rules.tracked import Tracked

CATEGORIES: tuple[str, ...] = tuple(MarkupCategory.values)  # 7.4b Lists L (plan Q2)
BASES: tuple[str, ...] = tuple(MarkupBasis.values)  # 7.4b Lists M (plan Q3)
MARKUP_SOURCE = "Company standard markup base"
BONDING_SOURCE = "Company bonding"
NO_VERSION = "no value entered in company settings (Appendix B B.3)"
BLANK = "left blank in company settings"
MONEY_RE = re.compile(r"[0-9]{1,14}(\.[0-9]{1,4})?\Z")  # fits numeric(18,4)
PERCENT_RE = re.compile(r"[0-9]{1,3}(\.[0-9]{1,2})?\Z")  # 2 places -> a 4-place fraction


@dataclass(frozen=True)
class MarkupInEffect:
    """A standard markup base in effect for a unit on a day. basis None = Unknown."""

    category: str
    unit: str | None
    version: MarkupBase | None
    basis: str | None
    rate: Tracked

    @property
    def known(self) -> bool:
        return self.basis is not None and self.rate.value is not None

    @property
    def inherited(self) -> bool:
        return self.version is not None and self.unit is not None and self.version.unit_id is None


@dataclass(frozen=True)
class Bonding:
    """The company's bonding in effect on a day; each blank part is Unknown."""

    version: BondingVersion | None
    single_capacity: Tracked
    aggregate_capacity: Tracked
    surety_contact: str | None

    @property
    def known(self) -> bool:
        return self.single_capacity.value is not None and self.aggregate_capacity.value is not None

    def describe(self) -> str:
        """In words, for the Defaults page's B.3 row (plan Q10): Unknown, never zero."""

        def money(value: Tracked) -> str:
            return "Unknown" if value.value is None else f"${value.value.normalize():f}"

        return (
            f"single capacity {money(self.single_capacity)}; aggregate capacity "
            f"{money(self.aggregate_capacity)}; surety contact "
            + ("entered" if self.surety_contact else "Unknown")
        )


def _today(day: date | None) -> date:
    return day or timezone.localdate()


def _admin(user: AnyUser, reason: str) -> tuple[str, str]:
    if not is_administrator(user):
        raise SettingRefused("only an Administrator changes company settings", 403)
    if not reason.strip():
        raise SettingRefused("give a reason for the change")
    return str(user.pk), reason.strip()


def _event(person: str, action: str, detail: dict[str, object]) -> None:
    record_event(AuditKind.ADMIN_ACTION, action, person=person, detail={"action": action, **detail})


def _text(value: Tracked) -> str:
    return str(value.marker) if value.value is None else str(value.value)


def _stamped(value: Tracked, source: str, as_of: date) -> Tracked:
    return replace(value, source_ref=source, as_of=as_of)


def _money(text: str, what: str, reason: str) -> Tracked:
    text = text.strip().replace(",", "").removeprefix("$")
    if text == "":
        return Tracked.unknown(BLANK)
    if not MONEY_RE.match(text):
        raise SettingRefused(f"{what}: enter dollars, for example 2500000, or leave it blank")
    value = Decimal(text)
    return Tracked.known_zero(reason) if value == 0 else Tracked(value, Marker.NONE)


def _percent(text: str, what: str, reason: str) -> Tracked:
    text = text.strip().removesuffix("%").strip()
    if text == "":
        return Tracked.unknown(BLANK)
    if not PERCENT_RE.match(text) or Decimal(text) > 100:
        raise SettingRefused(f"{what}: enter a percent from 0 to 100, for example 12.5")
    value = Decimal(text) / 100  # stored as a fraction 0 to 1 (plan Q4)
    return Tracked.known_zero(reason) if value == 0 else Tracked(value, Marker.NONE)


# --- standard markup bases ---


def _category(category: str) -> MarkupCategory:
    if category not in CATEGORIES:
        raise SettingRefused(f"{category!r} is not a standard markup base (4D.3)", 404)
    return MarkupCategory(category)


def _markup_scope(category: str, unit: str | None) -> QuerySet[MarkupBase]:
    found = MarkupBase.objects.filter(category=category)
    return found.filter(unit__isnull=True) if unit is None else found.filter(unit_id=unit)


def markup_rate(text: str, basis: str, reason: str) -> Tracked:
    """The rate typed on the page: percent for "% of Cost", dollars otherwise (plan Q4, Q5)."""
    if basis == "":
        if text.strip():
            raise SettingRefused("Rate: choose a basis from the Lists (column M) first (4D.3)")
        return Tracked.unknown(BLANK)
    if basis not in BASES:
        raise SettingRefused("Basis: choose Fixed, % of Cost or Per Duration (Lists column M)")
    if basis == MarkupBasis.PERCENT_OF_COST:
        return _percent(text, "Rate", reason)
    return _money(text, "Rate", reason)


def markup_history(category: str, unit: str | None) -> list[MarkupBase]:
    """Every version of a category and scope, newest start first."""
    return list(_markup_scope(_category(category), unit).order_by("-effective_from", "-markup_id"))


def markup_in_effect(category: str, unit: str | None, day: date | None = None) -> MarkupInEffect:
    """The unit's own version in effect on a day, else the all-units one (plan Q1, Q8).

    No version, or a blank one, reads Unknown, never zero. The rate carries the source
    "Company standard markup base" and the version's effective_from as its as-of date."""
    category = _category(category)
    for scope in ([unit] if unit is not None else []) + [None]:
        found = (
            _markup_scope(category, scope)
            .filter(effective_from__lte=_today(day))
            .order_by("-effective_from", "-markup_id")
            .first()
        )
        if found is not None:
            rate = _stamped(getattr(found, "rate"), MARKUP_SOURCE, found.effective_from)  # noqa: B009
            return MarkupInEffect(category, unit, found, found.basis or None, rate)
    return MarkupInEffect(category, unit, None, None, Tracked.unknown(NO_VERSION))


def markups(day: date | None = None) -> list[MarkupInEffect]:
    """Each category for all units and for each active unit, as in effect on a day."""
    scopes: list[str | None] = [None] + [v.unit_id for v in business_units()]
    return [markup_in_effect(c, s, day) for c in CATEGORIES for s in scopes]


def save_markup(
    user: AnyUser,
    category: str,
    unit: str | None,
    effective_from: date,
    basis: str,
    rate_text: str,
    reason: str,
) -> MarkupBase:
    """Save a new version of one category and scope (plan Q5, Q8). Administrators only."""
    me, reason = _admin(user, reason)
    category = _category(category)
    if unit is not None:
        require_business_unit(unit)
    basis = basis.strip()
    rate = markup_rate(rate_text, basis, reason)
    with transaction.atomic(), audit_context(person=me, reason=reason):
        version = MarkupBase(
            category=category,
            unit_id=unit,
            basis=basis,
            effective_from=effective_from,
            reason=reason,
            changed_by=me,
        )
        setattr(version, "rate", rate)  # noqa: B010 (TrackedField property)
        version.save()
        action = f"standard markup base {category} saved"
        _event(
            me,
            action,
            {
                "markup_id": version.markup_id,
                "unit": unit or "all units",
                "effective_from": effective_from.isoformat(),
                "basis": basis or "Unknown",
                "rate": _text(rate),
                "reason": reason,
            },
        )
        return version


# --- bonding ---


def bonding_history() -> list[BondingVersion]:
    """Every bonding version, newest start first."""
    return list(BondingVersion.objects.order_by("-effective_from", "-bonding_id"))


def bonding_in_effect(day: date | None = None) -> Bonding:
    """The bonding in effect on a day; no version, or a blank part, reads Unknown (B.3)."""
    found = (
        BondingVersion.objects.filter(effective_from__lte=_today(day))
        .order_by("-effective_from", "-bonding_id")
        .first()
    )
    if found is None:
        unknown = Tracked.unknown(NO_VERSION)
        return Bonding(None, unknown, unknown, None)
    single, aggregate = (
        _stamped(getattr(found, f), BONDING_SOURCE, found.effective_from)
        for f in ("single_capacity", "aggregate_capacity")
    )
    return Bonding(found, single, aggregate, found.surety_contact or None)


def save_bonding(
    user: AnyUser,
    effective_from: date,
    single_text: str,
    aggregate_text: str,
    surety_contact: str,
    reason: str,
) -> BondingVersion:
    """Save a new company-wide bonding version (plan Q7, Q8). Administrators only."""
    me, reason = _admin(user, reason)
    single = _money(single_text, "Single capacity", reason)
    aggregate = _money(aggregate_text, "Aggregate capacity", reason)
    contact = surety_contact.strip()
    with transaction.atomic(), audit_context(person=me, reason=reason):
        version = BondingVersion(
            surety_contact=contact, effective_from=effective_from, reason=reason, changed_by=me
        )
        setattr(version, "single_capacity", single)  # noqa: B010 (TrackedField property)
        setattr(version, "aggregate_capacity", aggregate)  # noqa: B010
        version.save()
        action = "bonding saved"
        _event(
            me,
            action,
            {
                "bonding_id": version.bonding_id,
                "effective_from": effective_from.isoformat(),
                "single_capacity": _text(single),
                "aggregate_capacity": _text(aggregate),
                "surety_contact": "entered" if contact else "Unknown",
                "reason": reason,
            },
        )
        return version
