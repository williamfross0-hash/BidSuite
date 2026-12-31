"""Linked totals (design 8.9.4, 7.6, 5.1; block T14b): an Estimate line whose Quantity Source is
Takeoff takes the sum of the takeoff lines that meet a filter of description, package, tag,
location, layer and unit, in place of one Item ID's quantity.

The sum is of T4 Quantity with Waste, as 7.6 asks of every cost quantity, with total(). It is
Unknown, never a smaller number or 0, when one of the lines is Unknown, when no line matches,
when the matching lines are not all in one unit, and when that is not the unit the Estimate
line is priced per (its production rate and prices are for that unit). It is worked out again
each time a takeoff line of the bid is saved or superseded, and the Estimate line with it.

double_counted() is the warning on the Estimate: a takeoff line that a linked total counts and
that also has its own Estimate line, or is in another linked total. It may be right (labor on
one line, material on another), so it is a warning, not a refusal.

TODO(design): 8.9.4 does not say which items may carry one. Any item of the Estimate may, an
-EST item too, so that the sum can have a line of its own.
"""

from dataclasses import replace

from django.db import transaction
from django.db.models import Q, QuerySet

from app.core.audit import audit_context
from app.core.models import ItemOrigin, User
from app.estimating import estimate, repricing
from app.estimating.grids import GridInputError
from app.estimating.models import Bid, EstimateLine
from app.estimating.release import latest_version
from app.rules.contracts import Marker
from app.rules.tracked import Total, Tracked, total
from app.takeoff.detail import current_lines, quantity_with_waste
from app.takeoff.models import DetailLine, LinkedTotal

PARTS = ("description", "package", "tag", "location", "layer", "unit")


class LinkRefused(ValueError):
    """A linked total cannot be saved; the message says why."""


def active(bid: Bid, item_id: str) -> LinkedTotal | None:
    return LinkedTotal.objects.filter(bid=bid, item_id=item_id, on=True).first()


def lines(link: LinkedTotal) -> QuerySet[DetailLine]:
    """The bid's current takeoff lines that meet every part of the filter that is set."""
    found = current_lines(link.bid).select_related("measurement").order_by("item_id")
    if link.description:
        found = found.filter(description=link.description)
    if link.unit:
        found = found.filter(unit=link.unit)
    if link.package:
        found = found.filter(package=link.package)
    if link.tag:
        found = found.filter(measurement__tag=link.tag)
    if link.location:
        found = found.filter(location=link.location)
    if link.layer:  # a measured line with no layer is on its package's own (8.9.3)
        own = Q(measurement__layer="", package=link.layer)
        found = found.filter(
            Q(measurement__isnull=False) & (Q(measurement__layer=link.layer) | own)
        )
    return found


def words(link: LinkedTotal) -> str:
    return ", ".join(f"{p} {getattr(link, p)}" for p in PARTS if getattr(link, p))


def sums(held: list[DetailLine]) -> dict[str, Total]:
    """The total of each unit; units are never added together."""
    by_unit: dict[str, list[Tracked]] = {}
    for line in held:
        by_unit.setdefault(line.unit, []).append(quantity_with_waste(line))
    return {unit: total(values) for unit, values in sorted(by_unit.items())}


def quantity(link: LinkedTotal) -> tuple[Tracked, str]:
    """The Estimate line's quantity and unit."""
    held = list(lines(link))
    if not held:
        return Tracked.unknown(f"no takeoff line matches the linked total ({words(link)})"), ""
    by_unit = sums(held)
    if len(by_unit) > 1:
        units = ", ".join(by_unit)
        return Tracked.unknown(f"the linked total's lines are in different units: {units}"), ""
    unit, found = next(iter(by_unit.items()))
    if link.priced_per and unit != link.priced_per:
        why = f"the linked total is in {unit} and the estimate line is priced per {link.priced_per}"
        return Tracked.unknown(why), link.priced_per
    count = f"{len(held)} takeoff line{'' if len(held) == 1 else 's'}"
    if found.unknown_count:
        bare = sum(
            getattr(ln, "raw_quantity").value is not None  # noqa: B009 (TrackedField)
            and getattr(ln, "waste").value is None  # noqa: B009
            for ln in held
        )
        why = f"{found.unknown_count} of the linked total's {count} have an Unknown quantity"
        if bare:  # BS-113: the quantity is there; say what is missing
            why += f" with waste; {bare} {'has' if bare == 1 else 'have'} no Waste % yet"
        return Tracked.unknown(why), unit
    value = found.as_tracked()
    if value.value is not None:
        value = replace(value, source_ref=f"T4 Quantity with Waste, {count}: {words(link)}")
    return value, unit


def _line(bid: Bid, item_id: str) -> EstimateLine:
    line = EstimateLine.objects.filter(bid=bid, item_id=item_id).select_related("item").first()
    if line is None:
        raise LinkRefused("choose a line of the Estimate")
    return line


def _closed(bid: Bid) -> str:
    """The status of a submitted, decided or withdrawn bid, whose price does not move."""
    version = latest_version(bid)
    return version.status if version and version.status in repricing.CLOSED else ""


def _open(bid: Bid) -> None:
    if status := _closed(bid):
        raise LinkRefused(f"the bid is {status}: its estimate is not changed")


def draft(bid: Bid, item_id: str, parts: dict[str, str]) -> LinkedTotal:
    """An unsaved linked total of the typed filter, to show what it would count."""
    line = _line(bid, item_id)
    chosen = {p: parts.get(p, "").strip() for p in PARTS}
    if not any(v for p, v in chosen.items() if p != "unit"):
        raise LinkRefused(
            "choose more than the unit: a description, package, tag, location or layer"
        )
    link = LinkedTotal(bid=bid, item_id=line.item_id, priced_per=line.unit, **chosen)
    if not lines(link).exists():
        raise LinkRefused(f"no takeoff line matches {words(link)}")
    return link


def _again(bid: Bid, line: EstimateLine, source: str, by: User) -> None:
    inputs = replace(estimate.inputs_of(line), quantity_source=source, qty=None, unit="")
    try:
        estimate.save_line(bid, line.item_id, inputs, by=by)
    except GridInputError as e:
        raise LinkRefused("; ".join(e.errors.values())) from None


@transaction.atomic
def save(bid: Bid, item_id: str, parts: dict[str, str], *, by: User) -> LinkedTotal:
    """Give the line this linked total, and work the line out again from it."""
    _open(bid)
    wanted, line = draft(bid, item_id, parts), _line(bid, item_id)
    link = LinkedTotal.objects.select_for_update().filter(bid=bid, item_id=line.item_id).first()
    wanted.priced_per = wanted.priced_per or quantity(wanted)[1]
    if link is None:
        link = wanted
        link.created_by = by
    else:
        for part in PARTS:
            setattr(link, part, getattr(wanted, part))
        link.priced_per = wanted.priced_per
        link.on, link.updated_by = True, by
    with audit_context(person=str(by.pk), reason=f"Linked total of {line.item_id}"):
        link.save()
        _again(bid, line, "Takeoff", by)
    return link


@transaction.atomic
def turn_off(bid: Bid, item_id: str, *, by: User) -> None:
    """The line takes its own takeoff quantity again. An item that has none (-EST) goes back to
    a Calculated quantity, Unknown until it is entered."""
    _open(bid)
    link = LinkedTotal.objects.select_for_update().filter(bid=bid, item_id=item_id, on=True).first()
    if link is None:
        raise LinkRefused("that line has no linked total")
    line = _line(bid, item_id)
    link.on, link.updated_by = False, by
    with audit_context(person=str(by.pk), reason=f"Linked total of {item_id} turned off"):
        link.save()
        if line.quantity_source == "Takeoff":
            own = line.item.origin == ItemOrigin.TAKEOFF
            _again(bid, line, "Takeoff" if own else "Calculated", by)


def in_use(bid: Bid) -> list[LinkedTotal]:
    """The bid's linked totals whose Estimate line does take its quantity from the takeoff."""
    found = LinkedTotal.objects.filter(bid=bid, on=True)
    links = list(found.select_related("bid").order_by("item_id"))
    if not links:
        return []
    lines = EstimateLine.objects.filter(bid=bid, quantity_source="Takeoff")
    used = set(lines.values_list("item_id", flat=True))
    return [link for link in links if link.item_id in used]


def refresh(bid: Bid, *, by: User) -> None:
    """Work out again each line whose linked total changed; one query when the bid has none. A
    submitted bid keeps the quantities it was submitted with."""
    links = in_use(bid)
    if not links or _closed(bid):
        return
    for link in links:
        line = EstimateLine.objects.get(bid=bid, item_id=link.item_id)
        now, unit = quantity(link)
        was: Tracked = getattr(line, "qty")  # noqa: B009 (TrackedField)
        same = (was.value, was.marker, was.reason, was.source_ref) == (
            now.rounded().value, now.marker, now.reason, now.source_ref,
        )  # fmt: skip
        if not same or line.unit != unit:
            estimate.refresh_takeoff_quantity(bid, link.item_id, by=by)


def double_counted(bid: Bid) -> list[str]:
    """Each takeoff line that two quantities of the Estimate use, in words."""
    links = in_use(bid)
    if not links:
        return []
    linked = {link.item_id for link in links}
    own = set(
        EstimateLine.objects.filter(bid=bid, quantity_source="Takeoff")
        .exclude(item_id__in=linked)
        .values_list("item_id", flat=True)
    )
    used: dict[str, list[str]] = {}
    for link in links:
        for item_id in lines(link).values_list("item_id", flat=True):
            used.setdefault(item_id, []).append(link.item_id)
    out = []
    for item_id, by in sorted(used.items()):
        places = [f"the linked total of {i}" for i in by]
        if item_id in own:
            places.append("its own estimate line")
        if len(places) > 1:
            out.append(
                f"Takeoff line {item_id} is counted in {' and in '.join(places)}: "
                "check that it is not priced twice"
            )
    return out


def choices(bid: Bid) -> dict[str, list[str]]:
    """What each part of the filter may be: the values the current takeoff lines hold."""
    held = list(current_lines(bid).select_related("measurement"))
    measured = [(ln, ln.measurement) for ln in held if ln.measurement is not None]
    found = {
        "description": {ln.description for ln in held},
        "package": {ln.package for ln in held},
        "tag": {m.tag for _, m in measured},
        "location": {ln.location for ln in held},
        "unit": {ln.unit for ln in held},
        "layer": {m.layer or ln.package for ln, m in measured},
    }
    return {part: sorted(values - {""}) for part, values in found.items()}


def is_known(value: Tracked) -> bool:
    return value.marker is not Marker.UNKNOWN
