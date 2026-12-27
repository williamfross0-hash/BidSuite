"""Activity schedule and T6 Per-Duration lines (block B60b; design 7.4e activity, AT-R3).

- duration(): 7.4e duration_days = quantity ÷ (prod_rate × crew_size × hours_per_day), by
  5.1 Tracked arithmetic: an Unknown input, or a zero divisor, gives Unknown.
- save_activity(): adds or changes one activity on the bid's latest version, works out its
  duration and refreshes every T6 line that references the schedule, in one transaction.
- A T6 Per Duration line with markup.activity_ref set takes its duration from that
  activity ("TOTAL": the schedule total) when it is prepared (markups.prepare, through
  register_duration_source); an Unknown duration gives an Unknown amount (7.4e, AT-R3).
- The schedule is version-scoped: new_version() copies it (G-11 copier "activity").

Build choices (B60b plan, standing approval 2026-12-03), each TODO(design):
- 7.4e "the schedule total" is not defined: the latest finish, max(start_offset +
  duration) over the version's activities; Unknown if any of them is Unknown or there are
  none. Predecessors are recorded as text and not used to work out offsets.
- 7.4e names no designation for the schedule: a bid-team member.
- The schedule read is the bid's latest version (the highest seq, as B60a's latest()).
"""

from __future__ import annotations

from django.db import transaction

from app.core.audit import audit_context
from app.core.models import User
from app.estimating import markups, repricing, versions
from app.estimating.bidrecords import RecordRefused, _on_team, latest
from app.estimating.models import Activity, Bid, BidVersion, Markup
from app.rules.contracts import Marker, NotApplicableFactor
from app.rules.tracked import Tracked

TOTAL = "TOTAL"  # markup.activity_ref for the schedule total
SOURCE = "Calculated from the activity schedule (7.4e)"


def duration(quantity: Tracked, prod_rate: Tracked, crew: Tracked, hours: Tracked) -> Tracked:
    """7.4e duration_days = qty / (rate × crew × hours); Not applicable is refused (5.1)."""
    try:
        result = quantity / (prod_rate * crew * hours)
    except NotApplicableFactor as exc:
        raise RecordRefused(f"Not applicable cannot be a factor (5.1): {exc}") from exc
    if result.value is None:
        if result.marker is Marker.UNKNOWN:
            return Tracked.unknown("an input of the activity duration is Unknown (7.4e)")
        return result
    return Tracked(result.value, result.marker, SOURCE, reason=result.reason).rounded()


def activities(version: BidVersion) -> list[Activity]:
    return list(Activity.objects.filter(version=version).order_by("activity_id"))


def schedule_total(bid: Bid) -> Tracked:
    """The latest finish of the bid's latest version (TODO(design) above)."""
    found = activities(latest(bid))
    if not found:
        return Tracked.unknown("the activity schedule has no activities (7.4e)")
    ends: list[Tracked] = []
    for row in found:
        end: Tracked = getattr(row, "start_offset") + getattr(row, "duration")  # noqa: B009
        if end.value is None:
            return Tracked.unknown(f"activity {row.activity_id}: start or duration Unknown")
        ends.append(end)
    finish = ends[0]
    for end in ends[1:]:
        if end.ge(finish):
            finish = end
    return Tracked(finish.value, finish.marker, SOURCE, reason=finish.reason)


def activity_duration(bid: Bid, ref: str) -> Tracked:
    """The duration a T6 line references: one activity, or the schedule total."""
    if ref == TOTAL:
        return schedule_total(bid)
    row = Activity.objects.filter(version=latest(bid), activity_id=ref).first()
    if row is None:
        return Tracked.unknown(f"activity {ref} is not on the latest version's schedule")
    found: Tracked = getattr(row, "duration")  # noqa: B009
    return found


def _source(row: Markup) -> Tracked | None:
    """markups' duration source: None leaves the typed duration (no activity_ref)."""
    if not row.activity_ref:
        return None
    return activity_duration(row.bid, row.activity_ref)


def refresh(bid: Bid, by: User) -> int:
    """Re-prepare and save every T6 line of the bid that references the schedule."""
    count = 0
    for row in Markup.objects.filter(bid=bid).exclude(activity_ref=""):
        markups.prepare(row)
        row.updated_by = by
        row.save()
        count += 1
    if count:
        repricing.refresh(bid, by)  # B136: the bid form follows T6
    return count


def link_markup(row: Markup, ref: str, *, by: User) -> Markup:
    """Point a T6 Per Duration line at an activity or the schedule total ("TOTAL"); a
    blank ref goes back to the typed duration. The amount follows at once (AT-R3)."""
    if not _on_team(row.bid, by):
        raise RecordRefused("only the bid team may change a T6 line")
    if ref and row.basis != "Per Duration":
        raise RecordRefused("only a Per Duration line follows the activity schedule (7.4e)")
    with transaction.atomic(), audit_context(person=str(by.pk), source="user"):
        row.activity_ref = ref.strip()
        markups.prepare(row)
        row.updated_by = by
        row.save()
        repricing.refresh(row.bid, by)
    return row


def save_activity(
    bid: Bid,
    activity_id: str,
    *,
    by: User,
    quantity: Tracked,
    prod_rate: Tracked,
    crew_size: Tracked,
    hours_per_day: Tracked,
    start_offset: Tracked | None = None,
    description: str = "",
    work_package: str = "",
    driving_item_id: str | None = None,
    predecessors: str = "",
    access_window: str = "",
) -> Activity:
    """Add or change one activity on the bid's latest version (bid team)."""
    if not _on_team(bid, by):
        raise RecordRefused("only the bid team may change the activity schedule")
    activity_id = activity_id.strip()
    if not activity_id or activity_id == TOTAL:
        raise RecordRefused(f"an activity needs an ID other than {TOTAL!r}")
    version = latest(bid)
    with transaction.atomic(), audit_context(person=str(by.pk), source="user"):
        row = Activity.objects.filter(version=version, activity_id=activity_id).first()
        if row is None:
            row = Activity(bid=bid, version=version, activity_id=activity_id, created_by=by)
        row.updated_by = by
        row.description, row.work_package = description, work_package
        row.driving_item_id = driving_item_id
        row.predecessors, row.access_window = predecessors, access_window
        values = {
            "quantity": quantity,
            "prod_rate": prod_rate,
            "crew_size": crew_size,
            "hours_per_day": hours_per_day,
            "start_offset": start_offset or Tracked.unknown("start offset not given"),
            "duration": duration(quantity, prod_rate, crew_size, hours_per_day),
        }
        for name, value in values.items():
            setattr(row, name, value)
        row.save()
        refresh(bid, by)
    return row


def _copy(old: BidVersion, new: BidVersion, by: User) -> int:
    return versions.copy_rows(Activity, old, new, by, order="activity_id")


def load() -> None:
    """Called by apps.py: the T6 duration source and the G-11 copier."""
    markups.register_duration_source(_source)
    versions.register_copy("activity", _copy)
