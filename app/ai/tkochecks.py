"""Checks on takeoff AI results (design 8.4b; block B69a; AT-T20, AT-T21).

check(row) runs in the program on a TKO-01 to TKO-04 row waiting on AI review, after the
gateway's schema check (10.4). It never accepts or changes a row: it gives flags the
estimator sees on AI review, and notes saying which checks could not run and why.

- Citation on the page (TKO-01, TKO-02, TKO-04): on a vector sheet with a text layer, every
  piece of cited text (split at ";", "|", "." and ",") must be in the page text.
- No repeats (TKO-02): a row repeating a recorded legend row, RFI or assumption, or citing
  no page of a register sheet, is flagged.
- Mark positions (TKO-03): the tag's whole-word matches in the text layer (B68b
  tagcount.find) are paired with the proposed marks by maximum matching within 1/2 inch on
  paper; a different number of tags than the proposed count, and every mark left without a
  tag within 1/2 inch, are flagged. Skipped when the tag is not printed on the sheet.
- Raster sheets: no text layer, so none of the checks can run; the note says so and the
  confidence stays Medium (TKO-03 and TKO-04 accept at Medium, B41b and B64b).

TODO(design): 8.4b names no field for "cited text": the text a row reads off the page is
checked (TKO-01 sheet number, title, revision; TKO-02 tag, description, schedule title;
TKO-04 description). Comparison ignores case and runs of spaces. Recommended: a quote field
in the next TKO template versions, since TKO-04 descriptions may be paraphrases.
TODO(design): 8.4b "tags not printed beside every symbol" is read as: no whole-word match of
the tag on the page. Tags printed in the sheet's own legend are counted as matches (the
count flag then shows the difference). Rotated pages are skipped (B41b box conversion).
TODO(design): repeats are matched on kind, tag and description (legend rows, any sheet),
the RFI question, or the assumption text, each ignoring case and spacing.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import TYPE_CHECKING, Any

import pypdfium2 as pdfium  # type: ignore[import-untyped]

from app.ai import tasks, tkocount, tkotasks
from app.ai.models import AiReviewRow
from app.estimating.models import Rfi
from app.takeoff.aids import register_sheets
from app.takeoff.contracts import POINTS_PER_INCH, SheetKind
from app.takeoff.models import LegendRow, Sheet
from app.takeoff.register import _stored_path
from app.takeoff.tagcount import TagCountRefused, find

if TYPE_CHECKING:
    from app.estimating.models import Bid

HALF_INCH = POINTS_PER_INCH / 2
PIECES = re.compile(r"[;|.,]")
CITED = {
    "TKO-01": ("sheet_number", "title", "revision"),
    "TKO-02": ("tag", "description", "schedule_title"),
    "TKO-04": ("description",),
}
RASTER = ("Raster sheet: it has no text layer, so the citation and mark checks cannot run; "
          "confidence stays at Medium (8.2)")  # fmt: skip


@dataclass(frozen=True)
class Checked:
    """flags: what the estimator should look at; notes: checks that could not run, why."""

    flags: tuple[str, ...] = ()
    notes: tuple[str, ...] = ()


def _plain(text: str) -> str:
    return " ".join(text.split()).casefold()


def _page_text(sheet: Sheet) -> str:
    pdf = pdfium.PdfDocument(_stored_path(sheet.bid_file))
    try:
        textpage = pdf[sheet.page - 1].get_textpage()
        return str(textpage.get_text_range(0, textpage.count_chars()))
    finally:
        pdf.close()


def _sheet(bid: Bid, row: Mapping[str, Any]) -> Sheet | None:
    sheet_id = row.get("sheet_id")
    if isinstance(sheet_id, int):
        return register_sheets(bid.bid_id).filter(pk=sheet_id).first()
    try:
        return tkotasks._sheet_of_row(bid, row)
    except tasks.DecisionRefused:
        return None


def missing_pieces(row: Mapping[str, Any], fields: Sequence[str], page_text: str) -> list[str]:
    """Each piece of the row's cited text that is not in the page text."""
    page = _plain(page_text)
    missing = []
    for name in fields:
        for piece in PIECES.split(str(row.get(name) or "")):
            if (plain := _plain(piece)) and plain not in page:
                missing.append(piece.strip())
    return missing


def _repeats(bid: Bid, row: Mapping[str, Any]) -> list[str]:
    """8.4b No repeats (TKO-02 template 1.1)."""
    flags, text = [], _plain(str(row.get("description") or ""))
    kind, tag = str(row.get("kind") or ""), _plain(str(row.get("tag") or ""))
    for rec in LegendRow.objects.filter(bid=bid, kind=kind).select_related("sheet"):
        if _plain(rec.tag) == tag and _plain(rec.description) == text:
            flags.append(f"Repeats the recorded {kind.lower()} row {rec.tag} on {rec.sheet}")
    rfi = row.get("rfi") or {}
    question = _plain(str(rfi.get("question") or "")) if isinstance(rfi, Mapping) else ""
    for found in Rfi.objects.filter(bid=bid).order_by("rfi_id"):
        if question and _plain(found.question) == question:
            flags.append(f"Repeats recorded RFI {found.rfi_id}")
    assumption = _plain(str(row.get("assumption") or ""))
    for a in bid.takeoff_assumptions.order_by("number"):
        if assumption and _plain(a.text) == assumption:
            flags.append(f"Repeats recorded assumption {a.number}")
    return flags


def _pair(marks: list[tuple[Decimal, Decimal]], tags: list[tuple[Decimal, Decimal]]) -> list[int]:
    """Maximum matching of marks to tags within 1/2 inch (augmenting paths); returns the
    numbers (from 1) of the marks left without a tag."""
    near = [[j for j, (tx, ty) in enumerate(tags)
             if (mx - tx) ** 2 + (my - ty) ** 2 <= HALF_INCH**2] for mx, my in marks]  # fmt: skip
    owner: dict[int, int] = {}

    def place(i: int, seen: set[int]) -> bool:
        for j in near[i]:
            if j not in seen:
                seen.add(j)
                if j not in owner or place(owner[j], seen):
                    owner[j] = i
                    return True
        return False

    return [i + 1 for i in range(len(marks)) if not place(i, set())]


def _positions(sheet: Sheet, row: Mapping[str, Any]) -> Checked:
    """8.4b Mark positions (TKO-03)."""
    tag, boxes = str(row.get("tag") or "").strip(), list(row.get("boxes") or [])
    try:
        tags = [(Decimal(x), Decimal(y)) for x, y, _ in find(_stored_path(sheet.bid_file),
                                                            sheet.page, tag)]  # fmt: skip
        marks = [(Decimal(x), Decimal(y)) for x, y in tkocount._marks(sheet, boxes)]
    except (tasks.DecisionRefused, TagCountRefused) as why:
        return Checked(notes=(f"Mark positions not checked: {why}",))
    if not tags:
        return Checked(notes=(f"Mark positions not checked: tag {tag} is not printed on "
                              f"{sheet}, so it cannot be paired with the marks",))  # fmt: skip
    flags = []
    if len(tags) != len(marks):
        flags.append(f"The sheet's text shows {tag} {len(tags)} times; the AI proposes "
                     f"{len(marks)}")  # fmt: skip
    for number in _pair(marks, tags):
        flags.append(f"Mark {number} is more than 1/2 inch on paper from any {tag} tag")
    return Checked(tuple(flags))


def check(row: AiReviewRow) -> Checked:
    """The 8.4b flags and notes for one TKO row (empty for other tasks or no bid). TKO-05
    reads specifications, not drawing sheets, so 8.4b does not apply to it (B80a)."""
    if row.bid is None or not row.task_id.startswith("TKO-") or row.task_id == "TKO-05":
        return Checked()
    proposed: Mapping[str, Any] = row.proposed if isinstance(row.proposed, Mapping) else {}
    flags = _repeats(row.bid, proposed) if row.task_id == "TKO-02" else []
    sheet = _sheet(row.bid, proposed)
    if sheet is None:
        flags.append("No citation on a drawing page of this bid's sheet register")
        return Checked(tuple(flags))
    if sheet.kind != SheetKind.VECTOR:
        return Checked(tuple(flags), (RASTER,))
    if row.task_id == "TKO-03":
        found = _positions(sheet, proposed)
        return Checked((*flags, *found.flags), found.notes)
    fields = CITED.get(row.task_id, ())
    for piece in missing_pieces(proposed, fields, _page_text(sheet) if fields else ""):
        flags.append(f'Cited text "{piece}" is not on {sheet}')
    return Checked(tuple(flags))
