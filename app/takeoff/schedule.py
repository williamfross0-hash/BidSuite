"""Schedule rows and the schedule vs plan count cross-check (design 8.3, 8.4 check 4; B68b).

add_row() records one schedule row read from a sheet (title, tag, schedule quantity);
set_disposition() marks a row Out of scope or No quantity with a reason (8.3 "on the
Legends page, with a reason"), or back In scope. cross_check(bid) works out 8.3 per tag:
- a register sheet whose text has a schedule title but no schedule rows read fails;
- a schedule quantity that differs from the plan count fails until an RFI names the tag,
  then it is a warning;
- Out of scope and No quantity rows are left out and listed as "not counted".

TODO(design): 8.3 does not define a schedule title: a text line written in capitals that
ends with the word SCHEDULE (for example "EQUIPMENT SCHEDULE"; "PIPE SCHEDULE 40" is not).
Raster sheets have no text layer, so no title is found on them.
TODO(design): 8.3 "no schedule rows read": read per sheet (the sheet with the title has at
least one schedule row).
TODO(design): 8.3 does not say where the plan count comes from: the total of the Count
measurements with the tag on the register sheets, and the schedule quantity is the total of
the tag's In scope rows, both across the whole bid.
TODO(design): an Unknown schedule quantity cannot be compared (Unknown is never 0, 5.1): it
is treated as an unexplained difference.
TODO(design): 8.3 "an open or answered RFI names the tag": T8 status is free text (7.4c),
so any RFI of the bid whose Question, Location or Conflict Between has the tag as a whole
word counts.
TODO(design): the Legends page (8.4a.3) is not built; these are services only.
"""

import re
from dataclasses import dataclass

from django.db import transaction

from app.core.models import User
from app.estimating.models import Bid, Rfi
from app.rules.tracked import Tracked, total
from app.takeoff.aids import register_sheets
from app.takeoff.analyzer import PdfiumReader
from app.takeoff.contracts import PdfReader, SheetKind
from app.takeoff.models import IN_SCOPE, SCHEDULE_DISPOSITIONS, Measurement, ScheduleRow, Sheet
from app.takeoff.register import _stored_path

TITLE = re.compile(r"^[A-Z0-9][A-Z0-9 &/,.()-]*\bSCHEDULE$")


class ScheduleRefused(ValueError):
    """A schedule row cannot be saved or marked as asked; the message says why."""


def schedule_titles(sheet: Sheet, reader: PdfReader | None = None) -> list[str]:
    """The schedule titles in the sheet's text layer (see the module TODO)."""
    if sheet.kind != SheetKind.VECTOR:
        return []
    path = _stored_path(sheet.bid_file)
    for page in (reader or PdfiumReader()).pages(path):
        if page.page == sheet.page:
            lines = (" ".join(line.split()) for line in page.text.splitlines())
            return [line for line in lines if TITLE.match(line)]
    return []


def _tracked(row: ScheduleRow) -> Tracked:
    value: Tracked = getattr(row, "quantity")  # noqa: B009
    return value


@transaction.atomic
def add_row(sheet: Sheet, *, title: str, tag: str, quantity: Tracked, by: User) -> ScheduleRow:
    """Record one schedule row read from the sheet (In scope)."""
    if not title.strip() or not tag.strip():
        raise ScheduleRefused("a schedule row needs its schedule title and tag")
    if sheet.replaced_by_id is not None:
        raise ScheduleRefused(f"{sheet.label} was replaced by a revision")
    row = ScheduleRow(
        bid_id=sheet.bid_id, sheet=sheet, title=title.strip(), tag=tag.strip(), created_by=by
    )
    setattr(row, "quantity", quantity)  # noqa: B010
    row.save()
    return row


@transaction.atomic
def set_disposition(row: ScheduleRow, disposition: str, *, by: User, reason: str = "") -> None:
    """Mark a row In scope, Out of scope or No quantity (the last two need a reason)."""
    if disposition not in SCHEDULE_DISPOSITIONS:
        raise ScheduleRefused(f"not a schedule row disposition: {disposition}")
    if disposition != IN_SCOPE and not reason.strip():
        raise ScheduleRefused(f"{disposition} needs a reason")
    row.disposition = disposition
    row.reason = reason.strip() if disposition != IN_SCOPE else ""
    row.updated_by = by
    row.save()


def tag_pattern(tag: str) -> re.Pattern[str]:
    """The tag as a whole word: V1 matches V1, not V10, SV1 or V1-2."""
    return re.compile(rf"(?<![\w-]){re.escape(tag)}(?![\w-])")


def names_tag(text: str, tag: str) -> bool:
    return tag_pattern(tag).search(text) is not None


def rfis_naming(bid: Bid, tag: str) -> list[str]:
    """RFI IDs of the bid whose question, location or conflict names the tag."""
    return sorted(
        r.rfi_id
        for r in Rfi.objects.filter(bid=bid)
        if any(names_tag(t, tag) for t in (r.question, r.location, r.conflict_between))
    )


def plan_count(bid: Bid, tag: str) -> Tracked:
    """The total of the Count measurements with this tag on the register sheets."""
    sheets = register_sheets(bid.bid_id)
    rows = Measurement.objects.filter(bid=bid, tool="Count", tag=tag, sheet__in=sheets)
    return total(getattr(m, "quantity") for m in rows).as_tracked()  # noqa: B009


@dataclass(frozen=True)
class CrossCheck:
    """failures block; warnings and not_counted are listed only."""

    failures: tuple[str, ...]
    warnings: tuple[str, ...]
    not_counted: tuple[str, ...]


def _show(value: Tracked) -> str:
    return "Unknown" if value.value is None else f"{value.value.normalize():f}"


def cross_check(bid: Bid, reader: PdfReader | None = None) -> CrossCheck:
    """8.3 schedule vs plan count cross-check (see the module docstring)."""
    failures: list[str] = []
    warnings: list[str] = []
    not_counted: list[str] = []
    sheets = list(register_sheets(bid.bid_id))
    rows = list(ScheduleRow.objects.filter(bid=bid, sheet__in=sheets).order_by("tag", "pk"))
    read = {r.sheet_id for r in rows}
    for sheet in sheets:
        for title in schedule_titles(sheet, reader):
            if sheet.pk not in read:
                failures.append(f"{sheet.label}: {title} has no schedule rows read")
    by_tag: dict[str, list[ScheduleRow]] = {}
    for row in rows:
        if row.disposition == IN_SCOPE:
            by_tag.setdefault(row.tag, []).append(row)
        else:
            not_counted.append(f"{row.tag} ({row.title}): not counted, {row.reason}")
    for tag, tag_rows in by_tag.items():
        scheduled = total(_tracked(r) for r in tag_rows).as_tracked()
        counted = plan_count(bid, tag)
        if scheduled.value is not None and scheduled.value == counted.value:
            continue
        text = f"{tag}: schedule {_show(scheduled)}, plan count {_show(counted)}"
        rfis = rfis_naming(bid, tag)
        if rfis:
            warnings.append(f"{text} (RFI {', '.join(rfis)})")
        else:
            failures.append(f"{text}: no RFI names the tag")
    return CrossCheck(tuple(failures), tuple(warnings), tuple(not_counted))
