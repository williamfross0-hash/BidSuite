"""Text-layer tag count (design 8.3a; AT-T22; B68b).

search(sheet, tag, by) finds every exact whole-word match of a tag (V1, not V10) in a
vector sheet's PDF text and saves each with the text around it as a pending match. It is
not AI, and it is reviewed like an AI proposal (10.4): nothing changes until a person
decides each match (decide(): accept or reject, so legend and note mentions can be
unticked) and then applies the search (apply()), which saves one Count measurement, with
the tag, from the accepted matches through the B35a measuring service (own Item ID).

TODO(design): 8.3a "each listed with the text around it": 30 characters on each side, line
breaks shown as spaces. The mark is the centre of the matched text's character boxes.
TODO(design): 8.3a does not say what an accepted result becomes: one Count measurement with
the tag; package and description are chosen by the person when applying. A search with no
accepted match saves nothing.
TODO(design): the viewer search panel and the AI review page listing (8.3a "Viewer, AI
review") are not built; services only. Whole word: letters, digits, "_" and "-" join a tag.
"""

from decimal import Decimal
from pathlib import Path

import pypdfium2 as pdfium  # type: ignore[import-untyped]
from django.db import transaction
from django.utils import timezone

from app.core.models import User
from app.takeoff.contracts import SheetKind
from app.takeoff.measuring import save_measurement
from app.takeoff.models import Measurement, Sheet, TagMatch, TagSearch
from app.takeoff.register import _stored_path
from app.takeoff.schedule import tag_pattern

AROUND = 30
DECISIONS = {True: "Accepted", False: "Rejected"}


class TagCountRefused(ValueError):
    """The search or its review cannot go ahead; the message says why."""


def _centre(textpage: object, first: int, last: int) -> tuple[str, str]:
    left, bottom, _, top = textpage.get_charbox(first)  # type: ignore[attr-defined]
    _, _, right, _ = textpage.get_charbox(last)  # type: ignore[attr-defined]
    x = (Decimal(str(left)) + Decimal(str(right))) / 2
    y = (Decimal(str(bottom)) + Decimal(str(top))) / 2
    return f"{x.quantize(Decimal('0.01')):f}", f"{y.quantize(Decimal('0.01')):f}"


def find(path: Path, page: int, tag: str) -> list[tuple[str, str, str]]:
    """(x, y, context) of each whole-word match of the tag on one page, in reading order."""
    pdf = pdfium.PdfDocument(path)
    try:
        textpage = pdf[page - 1].get_textpage()
        text = textpage.get_text_range(0, textpage.count_chars())
        if len(text) != textpage.count_chars():
            raise TagCountRefused("the sheet's text layer cannot be matched to positions")
        found = []
        for m in tag_pattern(tag).finditer(text):
            x, y = _centre(textpage, m.start(), m.end() - 1)
            around = text[max(0, m.start() - AROUND) : m.end() + AROUND]
            found.append((x, y, " ".join(around.split())))
        return found
    finally:
        pdf.close()


@transaction.atomic
def search(sheet: Sheet, tag: str, *, by: User) -> TagSearch:
    """Search a vector sheet's text layer for the tag; every match starts Pending."""
    tag = tag.strip()
    if not tag:
        raise TagCountRefused("give the tag to search for")
    if sheet.kind != SheetKind.VECTOR:
        raise TagCountRefused(f"{sheet.label} is a raster sheet: no text layer to search")
    if sheet.replaced_by_id is not None:
        raise TagCountRefused(f"{sheet.label} was replaced by a revision")
    row = TagSearch.objects.create(bid_id=sheet.bid_id, sheet=sheet, tag=tag, created_by=by)
    for number, (x, y, context) in enumerate(
        find(_stored_path(sheet.bid_file), sheet.page, tag), 1
    ):
        TagMatch.objects.create(search=row, row_no=number, x=x, y=y, context=context, created_by=by)
    return row


@transaction.atomic
def decide(match: TagMatch, accepted: bool, *, by: User) -> TagMatch:
    """Accept (tick) or reject (untick) one match; a match is decided once."""
    match = TagMatch.objects.select_for_update().get(pk=match.pk)
    if match.decision != "Pending":
        raise TagCountRefused(f"match {match.row_no} is already {match.decision}")
    match.decision = DECISIONS[accepted]
    match.decided_by = by
    match.decided_at = timezone.now()
    match.updated_by = by
    match.save()
    return match


@transaction.atomic
def apply(search_row: TagSearch, *, package: str, description: str, by: User) -> Measurement | None:
    """Save one Count measurement with the tag from the accepted matches (None when no
    match was accepted). Refused while any match is still Pending, or a second time."""
    search_row = TagSearch.objects.select_for_update().get(pk=search_row.pk)
    if search_row.measurement_id is not None:
        raise TagCountRefused("this search was already applied")
    matches = list(search_row.matches.order_by("row_no"))
    pending = [str(m.row_no) for m in matches if m.decision == "Pending"]
    if pending:
        raise TagCountRefused(f"decide every match first (pending: {', '.join(pending)})")
    marks = [[m.x, m.y] for m in matches if m.decision == "Accepted"]
    if not marks:
        return None
    saved = save_measurement(
        search_row.sheet,
        tool="Count",
        geometry={"marks": marks},
        package=package,
        description=description,
        by=by,
        tag=search_row.tag,
    )
    search_row.measurement = saved
    search_row.updated_by = by
    search_row.save()
    return saved
