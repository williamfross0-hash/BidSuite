"""The takeoff side of two estimating hooks (block B95).

quantity() is T5's Quantity Source "Takeoff": the item's T4 Quantity with Waste (formula S)
and Unit, looked up by Item ID and never retyped (7.4b T4 to T5, 7.6 quantity basis); None
when the bid has no takeoff line for the item, so the estimate shows Unknown.
scope_problems() is gate G-12 condition 6 (7.4f, 8.4a.3 rule 3, 7.4f F-8): an easy-to-miss
answer "Out of scope" links to its disclosed exclusion EM-<package>-<code>, and every item a
"Taken off" answer links has a scope assignment whose performer is not Unknown.
on_line_saved() sends a saved T4 line's new quantity to the item's Takeoff-sourced T5 line
(estimate.refresh_takeoff_quantity), as the workbook's INDEX/MATCH formula would.
load() registers all three; app.estimating's AppConfig calls it. Before B95 nothing registered
them in production, so every Takeoff-sourced estimate line showed Unknown quantity.

TODO(design): the refresh is made in the name of the person who changed the T4 line, though
they may not be on the bid team; 7.6 names no person for a formula's recalculation.
"""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING, Any

from django.db.models.signals import post_save

from app.rules.tracked import Tracked
from app.takeoff import detail, linkedtotals
from app.takeoff.checklist import ANSWERS
from app.takeoff.models import DetailLine, EasyAnswer, SupersededLine

if TYPE_CHECKING:
    from app.core.models import User
    from app.estimating.models import Bid, BidVersion


def quantity(bid: Bid, item_id: str) -> tuple[Tracked, str] | None:
    """T4 Quantity with Waste and Unit for one Item ID, or None with no takeoff line. A line
    with a linked total (8.9.4) takes that sum instead."""
    link = linkedtotals.active(bid, item_id)
    if link is not None:
        return linkedtotals.quantity(link)
    line = DetailLine.objects.filter(bid=bid, item_id=item_id, superseded__isnull=True).first()
    if line is None:  # no line, or superseded (8.7; B109a)
        return None
    found = detail.quantity_with_waste(line)
    if found.value is not None:
        found = replace(found, source_ref=f"T4 Quantity with Waste, {item_id}")
    return found, line.unit


def scope_problems(bid: Bid) -> list[str]:
    """G-12 condition 6 failures, by package and category (a fixed number of queries)."""
    from app.estimating.models import Exclusion, ScopeAssignment  # noqa: PLC0415
    from app.estimating.release import latest_version  # noqa: PLC0415

    answers = list(
        EasyAnswer.objects.filter(bid=bid, answer__in=("OutOfScope", "TakenOff"))
        .select_related("category")
        .prefetch_related("items")
        .order_by("package", "category_id")
    )
    if not answers:
        return []
    disclosed = set(
        Exclusion.objects.filter(bid_id=bid.pk, disclosed_in_package=True).values_list(
            "exclusion_id", flat=True
        )
    )
    version = latest_version(bid)
    performer = (
        dict(
            ScopeAssignment.objects.filter(bid_id=bid.pk, version=version).values_list(
                "item_id", "performer"
            )
        )
        if version is not None
        else {}
    )
    out = []
    for row in answers:
        where = f"{row.package}, {row.category.label}"
        if row.answer == "OutOfScope":
            if f"EM-{row.package}-{row.category_id}" not in disclosed:
                out.append(
                    f"Easy-to-miss answer {ANSWERS['OutOfScope']} ({where}) "
                    "has no disclosed exclusion"
                )
            continue
        for link in sorted(row.items.all(), key=lambda x: x.item_id):
            if performer.get(link.item_id, "Unknown") == "Unknown":
                out.append(
                    f"Item {link.item_id} is {ANSWERS['TakenOff']} for {where} and has no performer"
                )
    return out


def on_line_saved(sender: type, instance: DetailLine, **kwargs: Any) -> None:
    from app.estimating import estimate  # noqa: PLC0415
    from app.estimating.models import EstimateLine  # noqa: PLC0415

    linkedtotals.refresh(instance.bid, by=instance.updated_by or instance.created_by)
    if (
        kwargs.get("raw")
        or not EstimateLine.objects.filter(
            bid_id=instance.bid_id, item_id=instance.item_id, quantity_source="Takeoff"
        ).exists()
    ):
        return  # one query for a T4 line with no Takeoff-sourced T5 line
    by = instance.updated_by or instance.created_by
    estimate.refresh_takeoff_quantity(instance.bid, instance.item_id, by=by)


def on_line_superseded(sender: type, instance: SupersededLine, **kwargs: Any) -> None:
    """8.9.4: a superseded line leaves the linked totals it was in."""
    if not kwargs.get("raw"):
        linkedtotals.refresh(instance.line.bid, by=instance.created_by)


def follow_again(old: BidVersion, new: BidVersion, by: User) -> int:
    """BS-112: a closed bid's estimate stood still, so a new version catches up with the
    takeoff. Counts the lines whose quantity changed. Runs as a G-11 copier, after the others."""
    from app.estimating import estimate  # noqa: PLC0415

    changed = 0
    for line in estimate.lines(new.bid):
        if line.quantity_source != "Takeoff":
            continue
        now = quantity(new.bid, line.item_id)
        was: Tracked = getattr(line, "qty")  # noqa: B009 (TrackedField)
        if now is None or (now[0].rounded().value, now[0].marker, now[1]) == (
            was.value, was.marker, line.unit,
        ):  # fmt: skip
            continue
        if estimate.refresh_takeoff_quantity(new.bid, line.item_id, by=by) is not None:
            changed += 1
    return changed


def load() -> None:
    from app.estimating import estimate, scope, versions  # noqa: PLC0415

    versions.register_copy("takeoff_quantity", follow_again)
    estimate.register_quantity_lookup(quantity)
    scope.register_takeoff_check(scope_problems)
    post_save.connect(on_line_saved, sender=DetailLine, dispatch_uid="takeoff_t5_quantity")
    post_save.connect(
        on_line_superseded, sender=SupersededLine, dispatch_uid="takeoff_t5_linked_total"
    )
