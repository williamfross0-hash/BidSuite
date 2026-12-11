"""Need-by date, durations and the latest order date of a Purchasing item (design 9.3; B45b).

9.3: "Latest order date is back-scheduled only from documented or user-entered durations,
otherwise Unknown." 9.2a: "Latest order date back-scheduled from need-by through submittal
prep, review, resubmittal allowance, fabrication and shipping using documented or user
durations only, else Unknown."

set_schedule() records the need-by date and the five durations (calendar days) in the item's
ItemSchedule side table. A duration with a value must name its source: the document it comes
from, or "user-entered" for a person's own figure. Not applicable (with its reason) means the
step does not occur and adds no days. latest_order_date() subtracts the durations from the
need-by date and labels the result "calculated"; any Unknown or unsourced duration, or an
Unknown need-by date, gives Unknown.

TODO(design): 9.2a "calendars": 5.1 defines no working-day calendar; built: calendar days only.
TODO(design): 9.2a does not say whether a quote's lead time stands for fabrication and
shipping; built: only the item's own durations count.
"""

import uuid
from typing import Any

from django.db import transaction

from app.core.audit import audit_context
from app.purchasing.initialbuild import _bid, _person
from app.purchasing.models import ItemSchedule, PurchasingItem
from app.purchasing.quotes import QuoteRefused
from app.rules.tracked import Marker, Tracked, TrackedDate, total

SOURCE = "Purchasing"
NOT_ENTERED = "Not entered"
USER_ENTERED = "user-entered"
DURATIONS = ("submittal_prep", "review", "resubmittal", "fabrication", "shipping")
OTHERS = ("need_by", "schedule_activity", "long_lead")


class ScheduleRefused(QuoteRefused):
    """set_schedule() refused: an unsourced, negative or fractional duration."""


def _check(name: str, value: Tracked) -> None:
    if value.value is None:
        return
    if not value.source_ref:
        raise ScheduleRefused(f"{name}: a duration needs its document or '{USER_ENTERED}'")
    if value.value < 0 or value.value != value.value.to_integral_value():
        raise ScheduleRefused(f"{name}: whole calendar days, not negative")


def set_schedule(bid_id: uuid.UUID, item_id: str, *, by: str, **values: Any) -> ItemSchedule:
    """Record the need-by date and the durations of one item (9.2a Schedule and submittals)."""
    bid = _bid(bid_id)
    user = _person(bid, by)
    unknown = set(values) - set(DURATIONS) - set(OTHERS)
    if unknown:
        raise ScheduleRefused(f"not a Schedule field: {sorted(unknown)}")
    for name in DURATIONS:
        if name in values:
            _check(name, values[name])
    with transaction.atomic(), audit_context(person=by, source=SOURCE):
        PurchasingItem.objects.get(bid=bid, item_id=item_id)
        row = ItemSchedule.objects.select_for_update().filter(bid=bid, item_id=item_id).first()
        if row is None:
            row = ItemSchedule(bid=bid, item_id=item_id, created_by=user)
            row.need_by = TrackedDate.unknown(NOT_ENTERED)  # type: ignore[assignment]
            for name in DURATIONS:
                setattr(row, name, Tracked.unknown(NOT_ENTERED))
        for name, value in values.items():
            setattr(row, name, value)
        row.updated_by = user
        row.save()
        return row


def _sourced(value: Tracked) -> Tracked:
    if value.value is not None and not value.source_ref:
        return Tracked.unknown("duration not documented or user-entered")
    return value


def latest_order_date(bid_id: uuid.UUID, item_id: str) -> TrackedDate:
    """Need-by minus the documented or user-entered durations, else Unknown (9.3)."""
    row = ItemSchedule.objects.filter(bid_id=bid_id, item_id=item_id).first()
    if row is None:
        return TrackedDate.unknown("no need-by date or durations recorded")
    need_by: TrackedDate = getattr(row, "need_by")  # noqa: B009
    if need_by.value is None:
        return TrackedDate.unknown("need-by date Unknown")
    days = total(_sourced(getattr(row, name)) for name in DURATIONS)
    if not days.complete:
        return TrackedDate.unknown(f"{days.unknown_count} duration(s) Unknown or undocumented")
    span = days.as_tracked()
    if span.marker is Marker.NOT_APPLICABLE:
        return need_by
    return need_by.plus_days(span.negate())
