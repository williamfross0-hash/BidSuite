"""AI tasks TKO-01 (read title blocks into the sheet register) and TKO-02 (read notes,
legends, schedules and keynotes, template 1.1) (design 8.1 steps 3 and 5, 7.8, 10.2a;
block B41a).

Both run only through tasks.start_task (B28b). TKO-01 reads every register sheet of the bid
whose sheet number is still blank, one page image each; a newly registered drawing file
offers it (7.8; apps.py connects offer_on_sheet). TKO-02 reads one sheet: start_on_sheet()
names it (the viewer's button posts it to the AI page). Each call sends the page image and
the 8.1 note slots. An accepted TKO-01 row fills the sheet's register columns; an accepted
TKO-02 row becomes a legends-table row (legends.add_row), a schedule row (schedule.add_row),
or, for a scope note, a takeoff assumption or a T8 RFI (origin Takeoff).

TODO(design): 7.8 lists no step or acceptor for the TKO tasks: step 4 (Scope and takeoff,
D3) and the Estimator. 7.8 gives no max_category: the highest; the 5.5 gate and the
connector's CUI/ITAR mark decide (as B29a).
The specs slot carries the bid's accepted specification sections (8.3c, B80a: specs_slot);
with none it goes as Unknown. TODO(design): 10.2a "the specification sections that govern
the items on the sheet": no rule ties a section to a sheet, so every accepted section of the
bid is sent, to every takeoff template that has the slot.
Page images are rendered at 144 pixels an inch (10.3 gives no resolution); TKO-01 sends
every unread sheet in one call (no chunk rule, as EST-05).
TODO(design): 8.1 "accepted" TKO-01 values: the sheet date is stored as a plain date
sourced "TKO-01 accepted" (the person confirmed it); a blank field leaves the column as is.
"""

from __future__ import annotations

import contextvars
from collections.abc import Mapping
from datetime import date
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from app.ai import tasks
from app.ai.contracts import CATEGORY_ORDER, UNKNOWN_SLOT, AiInput, AiTask
from app.ai.esttasks import _bid, _categories, _register, _save
from app.ai.midtasks import ESTIMATOR
from app.ai.models import AiTaskStart
from app.ai.schemas.takeoff import SCHEDULE, SCOPE_NOTE, LegendOut, SheetReadOut
from app.ai.tkotemplates import ASSET, TKO_01, TKO_02, TKO_03, TKO_04, TKO_05, TKO_06
from app.estimating.models import Rfi
from app.rules.contracts import Marker
from app.rules.tracked import Tracked, TrackedDate
from app.takeoff import intake, legends, schedule, specs
from app.takeoff.aids import register_sheets
from app.takeoff.analyzer import render_png
from app.takeoff.models import LegendRow, ScheduleRow, Sheet
from app.takeoff.register import RegisterRefused, _stored_path, latest_check

if TYPE_CHECKING:
    from app.core.models import User
    from app.estimating.models import Bid

TOP = CATEGORY_ORDER[-1]
TASK_TKO01 = AiTask("TKO-01", TKO_01.template_id, ASSET, SheetReadOut, False, TOP, True, True)
TASK_TKO02 = AiTask("TKO-02", TKO_02.template_id, ASSET, LegendOut, False, TOP, True, True)
TEMPLATES = {t.template_id: t for t in (TKO_01, TKO_02, TKO_03, TKO_04, TKO_05, TKO_06)}
IMAGE_SCALE = 2  # 144 pixels an inch

_SHEET: contextvars.ContextVar[int | None] = contextvars.ContextVar("tko_sheet", default=None)


def start_on_sheet(task_id: str, sheet: Sheet, user: User) -> AiTaskStart:
    """Start a one-sheet takeoff task (TKO-02) on this register sheet."""
    if sheet.replaced_by_id is not None:
        raise tasks.StartRefused(f"{sheet} was replaced by a revision")
    token = _SHEET.set(sheet.pk)
    try:
        return tasks.start_task(task_id, sheet.bid, user)
    finally:
        _SHEET.reset(token)


def _or_unknown(value: object) -> object:
    return value if value not in ("", None, []) else dict(UNKNOWN_SLOT)


def _entry(sheet: Sheet) -> dict[str, object]:
    date_: TrackedDate = getattr(sheet, "sheet_date")  # noqa: B009
    return {
        "sheet_id": sheet.pk,
        "document_id": str(sheet.bid_file.file_id),
        "page": sheet.page,
        "label": sheet.label,
        "kind": sheet.kind,
        **{
            n: _or_unknown(getattr(sheet, n))
            for n in ("sheet_number", "title", "discipline", "revision")
        },  # fmt: skip
        "sheet_date": date_.value.isoformat() if date_.value else dict(UNKNOWN_SLOT),
    }


def _scaling(sheets: list[Sheet]) -> list[dict[str, object]]:
    out = []
    for sheet in sheets:
        check = latest_check(sheet)
        out.append({
            "sheet_id": sheet.pk,
            "scales_found": _or_unknown(sheet.scales_found),
            "not_to_scale": sheet.not_to_scale_line or False,
            "check": {"stated_scale": check.stated_scale, "written": check.written_text,
                      "result": check.result} if check else dict(UNKNOWN_SLOT),
            "only_written_dimensions": not (check and check.result == "Pass")
            or sheet.not_to_scale,
        })  # fmt: skip
    return out


def specs_slot(bid: Bid) -> object:
    """The specification slot (8.3c): the bid's accepted sections, else Unknown."""
    found = [{"section_number": s.section_number, "title": s.title, "document_id": s.doc_id,
              "pages": s.pages, "products": s.products, "requirements": s.requirements}
             for s in specs.sections(bid)]  # fmt: skip
    return found or dict(UNKNOWN_SLOT)


def _context(bid: Bid, sheets: list[Sheet]) -> dict[str, object]:
    """The 8.1 note slots shared by every takeoff template (tkotemplates.SHEET_SLOTS)."""
    replaced = Sheet.objects.filter(replaced_by__in=sheets).order_by("pk")
    rfis = Rfi.objects.filter(bid=bid, origin="Takeoff", response="").order_by("rfi_id")
    answers = intake.answers(bid)
    assumptions = [{"number": a.number, "topic": a.topic, "text": a.text}
                   for a in bid.takeoff_assumptions.order_by("number")]  # fmt: skip
    return {
        "bid": _bid(bid),
        "scaling": _scaling(sheets),
        "specs": specs_slot(bid),
        "addenda": {
            "register": _or_unknown(_register(bid)),
            "replaced_sheets": [_entry(s) for s in replaced],
        },  # fmt: skip
        "intake": {
            "answers": {q: a.answer for q, a in answers.items()} or dict(UNKNOWN_SLOT),
            "assumptions": assumptions,
        },  # fmt: skip
        "rfis": [{"rfi_id": r.rfi_id, "question": r.question} for r in rfis],
    }


def _input(bid: Bid, sheets: list[Sheet], slots: dict[str, object]) -> AiInput:
    files = list({s.bid_file.pk: s.bid_file for s in sheets}.values())
    try:
        images = tuple(render_png(_stored_path(s.bid_file), s.page, IMAGE_SCALE) for s in sheets)
    except RegisterRefused as error:
        raise tasks.StartRefused(str(error)) from None
    return AiInput(
        slots={**slots, **_context(bid, sheets)},
        images=images,
        categories=_categories(bid, files),
        file_ids=tuple(str(f.file_id) for f in files),
    )


def input_tko01(bid: Bid) -> AiInput:
    sheets = list(register_sheets(bid.bid_id).filter(sheet_number="").select_related("bid_file"))
    if not sheets:
        raise tasks.StartRefused("Every register sheet already has its sheet number")
    return _input(bid, sheets, {"sheets": [_entry(s) for s in sheets]})


def _sheet_of(bid: Bid, sheet_id: int | None) -> Sheet:
    sheet = register_sheets(bid.bid_id).filter(pk=sheet_id).first() if sheet_id else None
    if sheet is None:
        raise tasks.StartRefused("Start this task from a sheet in the bid's register")
    return sheet


def _recorded(bid: Bid) -> dict[str, object]:
    return {
        "legend_rows": [{"sheet": str(r.sheet), "kind": r.kind, "tag": r.tag,
                         "description": r.description}
                        for r in LegendRow.objects.filter(bid=bid).select_related("sheet")],
        "schedule_rows": [{"sheet": str(r.sheet), "title": r.title, "tag": r.tag}
                          for r in ScheduleRow.objects.filter(bid=bid).select_related("sheet")],
        "assumptions": [a.text for a in bid.takeoff_assumptions.order_by("number")],
        "rfis": [r.question for r in Rfi.objects.filter(bid=bid).order_by("rfi_id")],
    }  # fmt: skip


def input_tko02(bid: Bid) -> AiInput:
    sheet = _sheet_of(bid, _SHEET.get())
    return _input(bid, [sheet], {"sheet": _entry(sheet), "recorded": _recorded(bid)})


def _cite(row: Mapping[str, Any], what: str) -> str:
    """The row's page citations as text; a row with none is refused."""
    pages = [c for c in row.get("citations") or [] if c.get("page") is not None]
    if not pages:
        raise tasks.DecisionRefused(f"{what}: a row needs a page citation")
    return "; ".join(f"{c['document_id']} p.{c['page']}" for c in pages)


def write_tko01(bid: Bid, user: User, row: Mapping[str, Any]) -> None:
    """An accepted TKO-01 row fills the sheet's register columns (blank leaves them)."""
    source = "TKO-01 accepted: " + _cite(row, "TKO-01")
    sheet_id = row.get("sheet_id")
    sheet = register_sheets(bid.bid_id).filter(pk=int(sheet_id)).first() if sheet_id else None
    if sheet is None:
        raise tasks.DecisionRefused("Not a current sheet of this bid's register")
    for name in ("sheet_number", "title", "discipline", "revision"):
        if str(row.get(name) or "").strip():
            setattr(sheet, name, str(row[name]).strip())
    if row.get("sheet_date"):
        try:
            when = date.fromisoformat(str(row["sheet_date"]))
        except ValueError:
            raise tasks.DecisionRefused("sheet_date must be a date (YYYY-MM-DD)") from None
        setattr(sheet, "sheet_date", TrackedDate(when, Marker.NONE, source))  # noqa: B010
    sheet.save()


def _quantity(value: Mapping[str, Any] | None, source: str) -> Tracked:
    value = value or {}
    if value.get("value") is None:
        return Tracked.unknown("not printed in the schedule (TKO-02)")
    marker = Marker.NOT_VERIFIED if value.get("marker") == Marker.NOT_VERIFIED else Marker.NONE
    return Tracked(Decimal(str(value["value"])), marker, source_ref=source)


def write_tko02(bid: Bid, user: User, row: Mapping[str, Any]) -> None:
    """An accepted TKO-02 row goes to its record (see the module docstring)."""
    source = "TKO-02 accepted: " + _cite(row, "TKO-02")
    sheet = _sheet_of_row(bid, row)
    kind, tag, text = row.get("kind"), str(row.get("tag") or ""), str(row.get("description"))
    try:
        if kind == SCHEDULE:
            title = str(row.get("schedule_title") or "")
            schedule.add_row(sheet, title=title, tag=tag, quantity=_quantity(
                row.get("quantity"), source), by=user)  # fmt: skip
        elif kind == SCOPE_NOTE:
            rfi, assumption = row.get("rfi"), str(row.get("assumption") or "").strip()
            if bool(rfi) == bool(assumption):
                raise tasks.DecisionRefused("A scope note is an assumption or an RFI, not both")
            if rfi:
                _save("rfi", bid, user, {**rfi, "origin": "Takeoff"})
            else:
                intake.add_assumption(bid, topic=f"{sheet}: {text}"[:200], text=assumption,
                                      source=source, by=user)  # fmt: skip
        else:
            legends.add_row(sheet, kind=str(kind), tag=tag, description=text, source=source,
                            by=user)  # fmt: skip
    except (schedule.ScheduleRefused, legends.LegendRefused) as error:
        raise tasks.DecisionRefused(str(error)) from None


def _sheet_of_row(bid: Bid, row: Mapping[str, Any]) -> Sheet:
    """The sheet a TKO-02 row was read from: the register sheet of its first page citation
    (document ID = the drawing file, page = the sheet's page)."""
    for cite in row.get("citations") or []:
        if cite.get("page") is not None and str(cite.get("document_id", "")).isdigit():
            found = register_sheets(bid.bid_id).filter(
                bid_file_id=int(cite["document_id"]), page=cite["page"]
            )
            if (sheet := found.first()) is not None:
                return sheet
            if Sheet.objects.filter(  # BS-092
                bid=bid, bid_file_id=int(cite["document_id"]), page=cite["page"],
                replaced_by__isnull=False,
            ).exists():  # fmt: skip
                raise tasks.DecisionRefused(
                    "This row was read from a sheet that a revision has replaced. Reject it and "
                    "run the task on the current sheet."
                )
    raise tasks.DecisionRefused("TKO-02: the row must cite a page of a sheet in the register")


SPECS = (
    tasks.TaskSpec(
        TASK_TKO01,
        "Read title blocks into the sheet register",
        (4,),
        (ESTIMATOR,),
        "sheets",
        input_tko01,
    ),  # fmt: skip
    tasks.TaskSpec(
        TASK_TKO02,
        "Read notes, legends and schedules on a sheet",
        (4,),
        (ESTIMATOR,),
        "items",
        input_tko02,
    ),  # fmt: skip
)


def offer_on_sheet(sender: object, instance: Sheet, created: bool, **_: object) -> None:
    """post_save on Sheet: a newly registered drawing file offers TKO-01 (7.8), once."""
    if created:
        tasks.offer(instance.bid, "TKO-01", f"New drawing set: {instance.bid_file.name}",
                    f"bid_file:{instance.bid_file.pk}")  # fmt: skip


def load() -> None:
    """Called from apps.py: registers TKO-01 and TKO-02 and their record writers."""
    for spec in SPECS:
        tasks.register(spec)
    tasks.WRITERS[TASK_TKO01.task_id] = write_tko01
    tasks.WRITERS[TASK_TKO02.task_id] = write_tko02
