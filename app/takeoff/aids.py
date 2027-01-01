"""Takeoff aids: typical copies, sheet revisions and sheet progress (design 8.3, 8.3a; B68a).

copy_typical() copies a Takeoff Detail line to other locations (8.3a "Copy a line to other
locations (for example Levels 3 to 6). Each copy gets its own Item ID and is marked as
typical of the original"). mark_revision() marks a new page as the revision of an old
sheet (8.3 Revisions): the old sheet's lines move to the new sheet with their Item IDs,
carry the new revision tag and a re-measure flag, and the old sheet leaves the register.
remeasure_checked() clears the flag once a person has checked the line ("Flagged lines
block the label until checked"). set_progress() records the 8.3a sheet progress (Not
started, In progress, Complete, or Not used with a reason); progress_totals() gives the
register's totals. register_sheets() is the register: every sheet not replaced by a revision.

TODO(design): 8.3a does not say which columns a typical copy takes: every T4 column is
copied except Location (the new location) and the measurement link (a measurement belongs
to one line). A copy of a copy is marked typical of the first original. An assembly run's
components are not copied with it.
TODO(design): 8.3 "adds an item_revision with the new revision tag": the 6.2 item_revision
table is not built (app/core, B16 TODO). The tag is written to the line's Revision column.
TODO(design): 8.3 "resets the affected packages' easy-to-miss answers to Re-review (AT-T8)":
the easy-to-miss checklist (8.4a) is B64; nothing to reset yet.
TODO(design): 8.3 "moves the old sheet's lines": a measurement is never changed (B35a), so
its geometry stays on the old sheet; measurements without a line stay there too.
B80b: mark_revision then compares the two sheets' text layers (8.3c, changes.compare); the
TKO-06 offer follows from the saved replacement (app.ai.sheetchangetask).
TODO(design): 8.3a sheet progress is set by a person; it is not worked out from the
measurements.
"""

import uuid
from collections.abc import Sequence

from django.db import transaction
from django.db.models import QuerySet

from app.core.models import User
from app.rules.tracked import Tracked
from app.takeoff import changes, checklist, columnvalues, comparing
from app.takeoff.detail import LineRefused, save_line
from app.takeoff.models import NOT_USED, SHEET_PROGRESS, TEXT_COLUMNS, DetailLine, Sheet


class AidRefused(ValueError):
    """A takeoff aid cannot do what was asked; the message says why."""


def _tracked(line: DetailLine, name: str) -> Tracked:
    value: Tracked = getattr(line, name)
    return value


def register_sheets(bid_id: uuid.UUID) -> QuerySet[Sheet]:
    """The bid's sheet register: sheets not replaced by a newer revision (8.3)."""
    return Sheet.objects.filter(bid_id=bid_id, replaced_by__isnull=True).order_by("pk")


@transaction.atomic
def copy_typical(line: DetailLine, locations: Sequence[str], *, by: User) -> list[DetailLine]:
    """One typical copy of the line per location, each with its own new Item ID."""
    wanted = [loc.strip() for loc in locations]
    if not wanted or any(not loc for loc in wanted):
        raise AidRefused("give a location for every copy")
    if len(set(wanted)) != len(wanted):
        raise AidRefused("each copy needs a different location")
    original = line.typical_of or line.item_id
    texts = {n: getattr(line, n) for n in TEXT_COLUMNS if n not in ("package", "description")}
    if line.parent_item_id:
        texts["parent_item_id"] = line.parent_item_id
    copies = []
    for location in wanted:
        try:
            copy = save_line(
                line.bid,
                package=line.package,
                description=line.description,
                method=line.method,
                unit=line.unit,
                raw_quantity=_tracked(line, "raw_quantity"),
                confidence=line.confidence,
                by=by,
                sheet=line.sheet,
                template=line.template,
                waste=_tracked(line, "waste"),
                units_per_purchase=_tracked(line, "units_per_purchase"),
                texts=texts | {"location": location},
            )
        except LineRefused as e:
            raise AidRefused(f"copy for {location}: {e}") from None
        copy.typical_of = original
        copy.remeasure = line.remeasure
        copy.save(update_fields=["typical_of", "remeasure", "updated_at"])
        columnvalues.carry(line, copy, by=by)
        copies.append(copy)
    return copies


@transaction.atomic
def mark_revision(old: Sheet, new: Sheet, revision: str, *, by: User) -> list[DetailLine]:
    """Mark new as the revision of old (8.3): move old's lines, flag them for re-measure, and
    set the affected packages' easy-to-miss answers to ReReview (8.4a.3 rule 1)."""
    revision = revision.strip()
    if not revision:
        raise AidRefused("give the new revision tag")
    if old.bid_id != new.bid_id:
        raise AidRefused("both sheets must be on the same bid")
    if old.pk == new.pk:
        raise AidRefused("a sheet cannot be its own revision")
    for sheet in (old, new):
        sheet.refresh_from_db()
        if sheet.replaced_by_id is not None:
            raise AidRefused(f"{sheet.label} has already been replaced by a revision")
    checklist.re_review(old, by=by)  # 8.4a.3 rule 1 (B64a)
    moved = list(DetailLine.objects.select_for_update().filter(sheet=old).order_by("item_id"))
    for ln in moved:
        ln.sheet = new
        ln.sheet_ref = new.sheet_number or new.label
        ln.revision = revision
        ln.remeasure = True
        ln.updated_by = by
        ln.save()
    new.revision = revision
    if new.assigned_to_id is None:  # T16f: the revision stays with the person who had the sheet
        new.assigned_to_id = old.assigned_to_id
    new.updated_by = by
    new.save()
    old.replaced_by = new
    old.updated_by = by
    old.save()
    changes.compare(old, new, revision, by=by)  # 8.3c sheet change list, text part (B80b)
    comparing.ask(new, by=by)  # 8.9.5: what is drawn differently, by the worker (T16d)
    return moved


@transaction.atomic
def remeasure_checked(line: DetailLine, *, by: User) -> DetailLine:
    """A person has re-measured or checked a flagged line: the flag clears (8.3)."""
    if not line.remeasure:
        raise AidRefused(f"{line.item_id} is not flagged for re-measure")
    line.remeasure = False
    line.updated_by = by
    line.save()
    return line


@transaction.atomic
def set_progress(sheet: Sheet, progress: str, *, by: User, reason: str = "") -> Sheet:
    """8.3a sheet progress; Not used needs a reason, the other states keep none."""
    if progress not in SHEET_PROGRESS:
        raise AidRefused(f"progress must be one of: {', '.join(SHEET_PROGRESS)}")
    sheet.refresh_from_db()
    if sheet.replaced_by_id is not None:
        raise AidRefused(f"{sheet.label} has been replaced by a revision")
    reason = reason.strip()
    if progress == NOT_USED and not reason:
        raise AidRefused("give the reason the sheet is not used")
    sheet.progress = progress
    sheet.not_used_reason = reason if progress == NOT_USED else ""
    sheet.updated_by = by
    sheet.save()
    return sheet


def progress_totals(bid_id: uuid.UUID) -> dict[str, int]:
    """The register's sheets counted by progress, in 8.3a order (every state listed)."""
    counts = dict.fromkeys(SHEET_PROGRESS, 0)
    for progress in register_sheets(bid_id).values_list("progress", flat=True):
        counts[progress] += 1
    return counts
