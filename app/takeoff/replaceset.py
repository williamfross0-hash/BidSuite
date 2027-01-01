"""Replacing a revised drawing set in one pass by sheet number (design 8.9.5, 8.3; T16e).

rows() proposes, for each sheet of one registered file, the register sheet it replaces:
- the sheet number a person entered (or accepted from TKO-01) on the new sheet, when just one
  register sheet has it; or
- a registered number printed in the same place on both pages (the title block), when just
  one is. A number printed anywhere else, or in one place on several sheets of a set, is a
  reference to another sheet, so it only makes the row one to choose.
Two new sheets never get the same old one: both are then left to choose. Nothing is saved
until a person presses the button; replace() then runs aids.mark_revision() for every pair,
all or none, which moves the lines, lists the changed words and starts the comparison.

TODO(design): 8.9.5 gives no matching rule. PLACE (how far apart, as a share of the page, two
places may be and still be the same place) is this block's choice, and so is that a sheet left
without a match stays on the register as it is. Letter case, spaces and hyphens in a sheet
number do not count.
"""

import re
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field

import pypdfium2 as pdfium  # type: ignore[import-untyped]
from django.db import transaction

from app.core.models import BidFile, User
from app.estimating.models import Bid
from app.takeoff import aids, changes, comparing, register
from app.takeoff.models import Sheet, SheetChange, SupersededLine

PLACE = 0.05
Spots = Mapping[str, list[tuple[float, float]]]  # number -> places, as shares of the page


class SetRefused(ValueError):
    """The set cannot be replaced as asked; the message says why. sheet is the row's."""


@dataclass
class Row:
    new: Sheet
    old: Sheet | None = None
    why: str = ""
    named: list[str] = field(default_factory=list)  # registered numbers printed on the page


@dataclass(frozen=True)
class Replaced:
    new: Sheet
    old: Sheet
    flagged: int
    status: str  # of the drawing comparison
    note: str
    to_decide: int


def key(number: str) -> str:
    return re.sub(r"[\s\-‐‑–—]+", "", number).upper()


def new_sheets(bid: Bid, file: BidFile) -> list[Sheet]:
    """The file's sheets on the register that do not replace another sheet yet."""
    sheets = aids.register_sheets(bid.bid_id).filter(bid_file=file, replaces__isnull=True)
    return list(sheets.order_by("page"))


def old_sheets(bid: Bid, file: BidFile) -> list[Sheet]:
    """The sheets a set could replace: on the register, from the bid's other files."""
    rows = aids.register_sheets(bid.bid_id).exclude(bid_file=file).select_related("bid_file")
    return sorted(rows, key=lambda s: (s.sheet_number == "", s.sheet_number, s.pk))


def _spots(sheets: Iterable[Sheet], wanted: set[str]) -> dict[int, Spots]:
    """Where the wanted numbers are printed on each sheet; each file is opened once."""
    files: dict[int, list[Sheet]] = defaultdict(list)
    for sheet in sheets:
        files[sheet.bid_file_id].append(sheet)
    found: dict[int, Spots] = {}
    for group in files.values():
        pdf = pdfium.PdfDocument(register._stored_path(group[0].bid_file))
        try:
            for sheet in group:
                page = pdf[sheet.page - 1]
                x0, y0, x1, y1 = page.get_mediabox()
                spots: dict[str, list[tuple[float, float]]] = defaultdict(list)
                for word in changes.page_words(page):
                    if (number := key(word.text.strip(".,;:()[]"))) in wanted:
                        a, b, c, d = (float(v) for v in word.box)
                        spots[number].append(
                            (((a + c) / 2 - x0) / (x1 - x0), ((b + d) / 2 - y0) / (y1 - y0))
                        )
                found[sheet.pk] = spots
        finally:
            pdf.close()
    return found


def _prints(spots: Spots, number: str, place: tuple[float, float]) -> bool:
    x, y = place
    return any(abs(a - x) <= PLACE and abs(b - y) <= PLACE for a, b in spots.get(number, []))


def _own(number: str, old: Sheet, printed: Mapping[int, Spots], new: list[Sheet]) -> set[int]:
    """The new sheets that print this number where the old sheet does. A place where several
    sheets of one set print it is a note they share, not a title block."""
    found: set[int] = set()
    new_ids = {s.pk for s in new}
    for place in printed[old.pk].get(number, []):
        here = {pk for pk, spots in printed.items() if _prints(spots, number, place)}
        if here - new_ids == {old.pk} and len(here & new_ids) == 1:
            found |= here & new_ids
    return found


def rows(new: list[Sheet], old: list[Sheet]) -> list[Row]:
    numbered: dict[str, list[Sheet]] = defaultdict(list)
    for sheet in old:
        if number := key(sheet.sheet_number):
            numbered[number].append(sheet)
    single = {number: found[0] for number, found in numbered.items() if len(found) == 1}
    unread = [s for s in new if not key(s.sheet_number)]
    printed = _spots([*unread, *(single.values() if unread else ())], set(numbered))
    own: dict[int, list[Sheet]] = defaultdict(list)
    for number, sheet in single.items() if unread else ():
        for pk in _own(number, sheet, printed, unread):
            own[pk].append(sheet)
    result = []
    for sheet in new:
        row = Row(sheet)
        if entered := key(sheet.sheet_number):
            row.old = single.get(entered)
            if row.old is not None:
                row.why = "the sheet number on the register"
            elif entered in numbered:
                row.why = f"more than one sheet on the register is {sheet.sheet_number}"
        else:
            here = printed[sheet.pk]
            row.named = sorted(numbered[n][0].sheet_number for n in here)
            same = own[sheet.pk]
            if len(same) == 1:
                row.old = same[0]
                row.why = f"{row.old.sheet_number} is printed in the same place on both sheets"
        result.append(row)
    taken = Counter(r.old.pk for r in result if r.old is not None)
    for row in result:
        if row.old is not None and taken[row.old.pk] > 1:
            row.why = f"more than one new sheet looks like {row.old}"
            row.old = None
    return result


@transaction.atomic
def replace(
    bid: Bid,
    file: BidFile,
    pairs: Mapping[int, tuple[int, str]],  # new sheet -> (old sheet, revision tag)
    *,
    by: User,
) -> int:
    """Mark every new sheet as the revision of its old one, all or none; how many lines moved."""
    if not pairs:
        raise SetRefused("choose at least one sheet that is replaced")
    new = {s.pk: s for s in new_sheets(bid, file)}
    old = {s.pk: s for s in old_sheets(bid, file)}
    used = Counter(o for o, _ in pairs.values())
    moved = 0
    with register.files_read_once():
        for new_id, (old_id, tag) in pairs.items():
            if new_id not in new:
                raise SetRefused("a sheet of this set has been changed since; look again")
            sheet = new[new_id]
            if old_id not in old:
                raise SetRefused(f"{sheet}: that sheet is no longer on the register; look again")
            if used[old_id] > 1:
                raise SetRefused(f"{old[old_id]} is chosen for more than one new sheet")
            if not tag.strip():
                raise SetRefused("give the new revision tag")
            if not sheet.sheet_number:
                sheet.sheet_number = old[old_id].sheet_number
                sheet.updated_by = by
                sheet.save()
            try:
                lines = aids.mark_revision(old[old_id], sheet, tag, by=by)
            except (aids.AidRefused, changes.ChangeRefused) as e:
                raise SetRefused(f"{sheet}: {e}") from None
            gone = SupersededLine.objects.filter(line__in=lines).count()  # as BS-016
            moved += len(lines) - gone
    return moved


def replaced(bid: Bid, file: BidFile) -> list[Replaced]:
    """The file's sheets that replaced another, with what is left to look at on each."""
    result = []
    olds = Sheet.objects.filter(bid=bid, replaced_by__bid_file=file).select_related("replaced_by")
    for old in olds.order_by("replaced_by__page", "pk"):
        new = old.replaced_by
        assert new is not None  # noqa: S101 (the filter)
        last = comparing.latest(new)
        open_rows = SheetChange.objects.filter(new_sheet=new, status="Proposed").count()
        flagged = new.detail_lines.filter(remeasure=True).count()
        status, note = (last.status, last.note) if last else ("", "")
        result.append(Replaced(new, old, flagged, status, note, open_rows))
    return result
