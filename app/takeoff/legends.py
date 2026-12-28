"""The legends table and the cross-sheet symbol list (design 8.1 step 5; block B41a).

add_row() records one legend, symbol-key or keynote row read from a sheet (TKO-02 rows
accepted on AI review, or typed). symbol_options(sheet) is the symbol list a plan sheet
offers (AT-T16): that sheet's own legend rows first, then legend, symbol-key and schedule
rows from the bid's other current sheets, marked "(legend on M-001)"; one option per tag,
a legend row preferred to a schedule row.

TODO(design): 8.1 step 5 does not say whether the sheet's own schedule rows or keynotes are
offered: own schedule rows follow own legend rows (unmarked); keynotes are not symbols and
are not offered. "Current sheets" = the register (not replaced, aids.register_sheets).
"""

from __future__ import annotations

from dataclasses import dataclass

from django.db import transaction

from app.core.models import User
from app.takeoff.aids import register_sheets
from app.takeoff.models import LEGEND_KINDS, LegendRow, ScheduleRow, Sheet

SYMBOL_KINDS = ("Legend", "Symbol key")


class LegendRefused(Exception):
    """A legend row was not recorded; the message says why."""


@dataclass(frozen=True)
class SymbolOption:
    tag: str
    description: str
    kind: str  # Legend, Symbol key or Schedule
    sheet: str  # "" = this sheet, else the sheet it comes from ("M-001")

    @property
    def text(self) -> str:
        where = f" (legend on {self.sheet})" if self.sheet else ""
        return f"{self.tag} – {self.description}{where}"


@transaction.atomic
def add_row(
    sheet: Sheet, *, kind: str, tag: str, description: str, source: str, by: User
) -> LegendRow:
    if kind not in LEGEND_KINDS:
        raise LegendRefused(f"kind must be one of {', '.join(LEGEND_KINDS)}")
    if not tag.strip() or not description.strip() or not source.strip():
        raise LegendRefused("a legend row needs its tag, description and source")
    if sheet.replaced_by_id is not None:
        raise LegendRefused(f"{sheet.label} was replaced by a revision")
    return LegendRow.objects.create(
        bid_id=sheet.bid_id,
        sheet=sheet,
        kind=kind,
        tag=tag.strip(),
        description=description.strip(),
        source=source.strip(),
        created_by=by,
    )


def _candidates(sheet: Sheet, own: bool) -> list[SymbolOption]:
    name = "" if own else str(sheet)
    legends = LegendRow.objects.filter(sheet=sheet, kind__in=SYMBOL_KINDS).order_by("pk")
    schedules = ScheduleRow.objects.filter(sheet=sheet).order_by("pk")
    found = [SymbolOption(r.tag, r.description, r.kind, name) for r in legends]
    return found + [SymbolOption(r.tag, r.title, "Schedule", name) for r in schedules]


def symbol_options(sheet: Sheet) -> list[SymbolOption]:
    """The symbol list on a plan sheet (8.1 step 5, AT-T16)."""
    found = _candidates(sheet, own=True)
    # BS-093: until the revised sheet's own legend is read, the sheet it replaced supplies it.
    for before in Sheet.objects.filter(replaced_by=sheet).order_by("-pk"):
        found += [o for o in _candidates(before, own=False) if o.kind != "Schedule"]
    for other in register_sheets(sheet.bid_id).exclude(pk=sheet.pk):
        found += _candidates(other, own=False)
    best: dict[str, SymbolOption] = {}
    for option in found:  # order: own before other sheets, legend before schedule
        held = best.get(option.tag)
        if held is None or (held.kind == "Schedule" and option.kind != "Schedule"):
            best[option.tag] = option
    chosen = set(map(id, best.values()))
    return [o for o in found if id(o) in chosen]
