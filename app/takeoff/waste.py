"""Waste factors (design 8.3b, 8.2; B67a).

The bid's waste-factor table: rows of package prefix (or all), unit (or all) and waste. A new
Takeoff Detail line with a blank waste takes the most specific row: package and unit, then
package, then unit, then all (8.3b); detail.save_line() calls lookup(). fill_blank_waste()
("Fill blank waste") applies the table to existing lines and never overwrites a typed waste.

Waste is a fraction (0.05 = 5 %), as the T4 Waste % column (B36); the page shows a percentage.
A filled waste carries the row in its source, so a reader can tell it from a typed one.

TODO(design): 8.3b does not say what "blank" means for a saved line. Built: a waste that is
Unknown with no value (B36 saves a blank waste so); a typed Not verified, Known zero or value
is never overwritten. A waste factor row is a value or Known zero (never Unknown).
"""

from django.db import IntegrityError, transaction

from app.core.audit import audit_context
from app.core.models import User
from app.estimating.models import Bid
from app.rules.contracts import Marker
from app.rules.tracked import Tracked
from app.takeoff.models import UNITS, DetailLine, QuotePackage, WasteFactor

SOURCE = "Waste-factor table (8.3b)"


class WasteRefused(ValueError):
    """A waste-factor row cannot be saved; the message says why."""


def _label(package: str, unit: str) -> str:
    return f"{SOURCE}: package {package or 'all'}, unit {unit or 'all'}"


@transaction.atomic
def set_factor(bid: Bid, *, package: str, unit: str, waste: Tracked, by: User) -> WasteFactor:
    """Add a row or change the waste of an existing row (change-logged). package is a quote
    package prefix of the bid or "" for all; unit is a T4 unit or "" for all."""
    package, unit = package.strip().rstrip("-").upper(), unit.strip().upper()
    if package and not QuotePackage.objects.filter(bid=bid, prefix=package).exists():
        raise WasteRefused(f"{package} is not a quote package of this bid (8.1 step 1)")
    if unit and unit not in UNITS:
        raise WasteRefused(f"unit must be blank (all) or one of: {', '.join(UNITS)}")
    if waste.value is None or waste.value < 0 or waste.marker is Marker.NOT_APPLICABLE:
        raise WasteRefused("a waste factor is a value of 0 % or more")
    row = WasteFactor.objects.filter(bid=bid, package=package, unit=unit).first()
    if row is None:
        row = WasteFactor(bid=bid, package=package, unit=unit, created_by=by)
    else:
        row.updated_by = by
    setattr(row, "waste", waste)  # noqa: B010
    try:
        with transaction.atomic():
            row.save()
    except IntegrityError as e:
        raise WasteRefused(f"the waste factor cannot be saved: {e}") from None
    return row


def factors(bid: Bid) -> list[WasteFactor]:
    return list(WasteFactor.objects.filter(bid=bid).order_by("package", "unit"))


def lookup(bid: Bid, package: str, unit: str) -> Tracked | None:
    """The waste from the most specific row (package and unit, package, unit, all); None
    when no row applies."""
    rows = {(r.package, r.unit): r for r in WasteFactor.objects.filter(bid=bid)}
    for key in ((package, unit), (package, ""), ("", unit), ("", "")):
        if (row := rows.get(key)) is not None:
            value: Tracked = getattr(row, "waste")  # noqa: B009
            return Tracked(value.value, value.marker, _label(*key), value.as_of, value.reason)
    return None


def is_blank(waste: Tracked) -> bool:
    return waste.marker is Marker.UNKNOWN and waste.value is None


def fill_blank_waste(bid: Bid, *, by: User) -> list[DetailLine]:
    """Fill blank waste on the bid's existing lines from the table (8.3b "Fill blank
    waste"); a typed waste is never overwritten. Returns the lines changed."""
    changed = []
    with transaction.atomic(), audit_context(person=str(by.pk), reason="Fill blank waste (8.3b)"):
        for line in DetailLine.objects.filter(bid=bid, superseded__isnull=True).order_by("item_id"):
            waste: Tracked = getattr(line, "waste")  # noqa: B009
            if not is_blank(waste) or (found := lookup(bid, line.package, line.unit)) is None:
                continue
            setattr(line, "waste", found)  # noqa: B010
            line.updated_by = by
            line.save()
            changed.append(line)
    return changed
