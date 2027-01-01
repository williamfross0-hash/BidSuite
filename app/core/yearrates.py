"""Company settings: labor rates by year, for the Cost Summary (design 7.15.1; block CS1).

One set per calendar year and business unit (or all units), saved whole as the next version
with a reason. rates_for() gives the set a bid would copy: the unit's own set of that year,
else the all-units set of that year, else none. Another year's rates are never used instead.
"""

from collections.abc import Mapping
from dataclasses import dataclass

from django.db import IntegrityError, transaction

from app.core.access import is_administrator
from app.core.audit import audit_context, record_event
from app.core.companysettings import AnyUser, SettingRefused, require_business_unit
from app.core.models import AuditKind, YearRateLine, YearRateSet
from app.core.ratecards import MAX_LINES, _money
from app.rules.tracked import Tracked

NAMES = ("regular", "ot_premium")


@dataclass(frozen=True)
class YearLine:
    labor_class: str
    regular: Tracked
    ot_premium: Tracked


def values(line: YearRateLine) -> tuple[Tracked, Tracked]:
    return getattr(line, "regular"), getattr(line, "ot_premium")  # noqa: B009


def newest(unit: str | None, year: int) -> YearRateSet | None:
    """The version in use for exactly this unit (None = the all-units set) and year."""
    return YearRateSet.objects.filter(unit_id=unit, year=year).order_by("-version").first()


def rates_for(unit: str, year: int) -> YearRateSet | None:
    return newest(unit, year) or newest(None, year)


def sets_in_use() -> list[YearRateSet]:
    """The newest version of every unit and year, newest year first."""
    found: dict[tuple[str | None, int], YearRateSet] = {}
    for row in YearRateSet.objects.prefetch_related("lines").order_by("version"):
        found[(row.unit_id, row.year)] = row
    return sorted(found.values(), key=lambda r: (-r.year, r.unit_id or ""))


def lines_from_form(data: Mapping[str, str], reason: str) -> list[YearLine]:
    """The page's rows; a wholly blank row is skipped."""
    why = reason.strip() or "entered as 0"
    lines: list[YearLine] = []
    for n in range(1, MAX_LINES + 1):
        name = " ".join(data.get(f"class_{n}", "").split())
        typed = [data.get(f"{f}_{n}", "") for f in NAMES]
        if not name and not any(t.strip() for t in typed):
            continue
        if not name:
            raise SettingRefused(f"row {n}: enter the labor class")
        regular = _money(typed[0], f"{name}, regular rate", why)
        premium = _money(typed[1], f"{name}, overtime premium", why)
        lines.append(YearLine(name, regular, premium))
    return lines


def _check(lines: list[YearLine]) -> None:
    if not lines:
        raise SettingRefused("enter at least one labor class")
    seen: set[str] = set()
    for line in lines:
        if len(line.labor_class) > 120:
            raise SettingRefused("a labor class has at most 120 characters")
        if line.labor_class.casefold() in seen:
            raise SettingRefused(f"{line.labor_class} is entered twice")
        seen.add(line.labor_class.casefold())


def save_set(
    user: AnyUser, unit: str | None, year: int, lines: list[YearLine], reason: str, *,
    shown: int, source_ref: str = "",
) -> YearRateSet:  # fmt: skip
    """Save the next version. shown = the version the person started from (0 = none), so two
    people cannot overwrite each other unseen."""
    if not is_administrator(user):
        raise SettingRefused("only an Administrator changes company settings", 403)
    me, reason = str(user.pk), reason.strip()
    if not reason:
        raise SettingRefused("give a reason for the change")
    if not 2000 <= year <= 2100:
        raise SettingRefused("enter the year as four digits, for example 2027")
    if unit is not None:
        require_business_unit(unit)
    _check(lines)
    where = unit or "all units"
    now = newest(unit, year)
    version = now.version if now else 0
    if version != shown:
        raise SettingRefused(
            f"{year} rates for {where} are at version {version} now. Open them again, "
            "check what changed and enter yours there", 409,
        )  # fmt: skip
    try:
        with transaction.atomic(), audit_context(person=me, reason=reason):
            made = YearRateSet.objects.create(
                unit_id=unit, year=year, version=version + 1, reason=reason, changed_by=me,
                source_ref=source_ref.strip(),
            )  # fmt: skip
            for line in lines:
                row = YearRateLine(rates=made, labor_class=line.labor_class)
                for name in NAMES:
                    setattr(row, name, getattr(line, name))
                row.save()
            record_event(
                AuditKind.ADMIN_ACTION, f"{year} labor rates for {where} saved", person=me,
                detail={"set_id": made.set_id, "version": made.version, "reason": reason},
            )  # fmt: skip
    except IntegrityError as e:
        raise SettingRefused("someone saved these rates just now; open them again", 409) from e
    return made
