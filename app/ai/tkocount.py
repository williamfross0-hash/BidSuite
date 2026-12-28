"""AI task TKO-03: proposed counts for one legend symbol (template 1.1) and the package
choice on AI review (design 8.1 step 6, 8.4b "New work only", 10.2a worked example; block
B41b; AT-T17).

start_count(sheet, tag, user) runs TKO-03 on one register sheet for one tag of the sheet's
symbol list (B41a legends.symbol_options). The call sends the page image, the sheet's legend,
symbol-key and schedule rows, the image size and the 8.1 note slots. recount() is the task's
post-processor (10.4 3): the count is the number of boxes, whatever number the model gave.
An accepted row becomes one Count measurement (B35a save_measurement, own Item ID, one mark
per box centre in PDF points, the tag) and its takeoff line (B36 line_from_measurement), in
the package the person chose on AI review (accept_count). With no package chosen the accept
is refused unless the bid has exactly one package (8.1 step 6 "so no line lands in a package
by default"; AT-T17).

TODO(design): 8.1/8.2 give no confidence for an AI count: Medium (8.4b "treat AI counts as a
cross-check"; a raster sheet caps it at Medium anyway).
TODO(design): a row with no boxes cannot be accepted (no Count measurement of nothing): the
person rejects it. A rotated page is refused (box-to-point conversion for rotation is not
stated); boxes are page-image pixels at tkotasks.IMAGE_SCALE from the crop box's top-left.
8.4b mark-position and raster checks on TKO-03 results (AT-T21): app.ai.tkochecks (B69a).
"""

from __future__ import annotations

import contextvars
import dataclasses
from collections.abc import Mapping
from decimal import Decimal
from typing import TYPE_CHECKING, Any

import pypdfium2 as pdfium  # type: ignore[import-untyped]
from pydantic import BaseModel

from app.ai import tasks, tkotasks
from app.ai.contracts import AiInput, AiTask
from app.ai.midtasks import ESTIMATOR
from app.ai.models import AiReviewRow, AiTaskStart, Decision
from app.ai.schemas.takeoff import CountOut
from app.ai.tkotemplates import TKO_03
from app.takeoff import legends
from app.takeoff.detail import LineRefused, current_lines, line_from_measurement
from app.takeoff.measuring import MeasurementRefused, save_measurement
from app.takeoff.models import Measurement, Sheet
from app.takeoff.pages import package_choices
from app.takeoff.register import _stored_path

if TYPE_CHECKING:
    from app.core.models import User
    from app.estimating.models import Bid

TASK_TKO03 = AiTask("TKO-03", TKO_03.template_id, TKO_03.system_prompt_id, CountOut, False,
                    tkotasks.TOP, True, True)  # fmt: skip
CONFIDENCE = "Medium"
_TAG: contextvars.ContextVar[str] = contextvars.ContextVar("tko_tag", default="")
_PACKAGE: contextvars.ContextVar[str] = contextvars.ContextVar("tko_package", default="")


def start_count(sheet: Sheet, tag: str, user: User) -> AiTaskStart:
    """Run TKO-03 for one symbol of the sheet's symbol list (8.1 step 6)."""
    tag = tag.strip()
    if tag not in {o.tag for o in legends.symbol_options(sheet)}:
        raise tasks.StartRefused(
            "Choose a symbol from this sheet's legend list (read the legends first with TKO-02)"
        )
    token = _TAG.set(tag)
    try:
        return tkotasks.start_on_sheet(TASK_TKO03.task_id, sheet, user)
    finally:
        _TAG.reset(token)


def _png_size(png: bytes) -> tuple[int, int]:
    return int.from_bytes(png[16:20], "big"), int.from_bytes(png[20:24], "big")


def input_tko03(bid: Bid) -> AiInput:
    sheet = tkotasks._sheet_of(bid, tkotasks._SHEET.get())
    options = legends.symbol_options(sheet)
    symbol = next((o for o in options if o.tag == _TAG.get()), None)
    if symbol is None:
        raise tasks.StartRefused("Start TKO-03 from a sheet with a symbol from its legend list")
    listed = [{"tag": o.tag, "description": o.description, "kind": o.kind,
               "from_sheet": o.sheet or str(sheet)} for o in options]  # fmt: skip
    slots: dict[str, object] = {"sheet": tkotasks._entry(sheet), "legends": listed,
             "symbol": {"tag": symbol.tag, "description": symbol.description}}  # fmt: skip
    built = tkotasks._input(bid, [sheet], slots)
    width, height = _png_size(built.images[0])
    image = {"width_px": width, "height_px": height, "origin": "top-left",
             "pixels_per_inch": 72 * tkotasks.IMAGE_SCALE}  # fmt: skip
    return dataclasses.replace(built, slots={**built.slots, "image": image})


def recount(payload: BaseModel, /) -> BaseModel:
    """10.4 3 for TKO-03: the count is the number of boxes (8.1 step 6)."""
    if isinstance(payload, CountOut):
        for row in payload.counts:
            if row.count != len(row.boxes):
                said = f"The model said {row.count}; the program counted {len(row.boxes)} boxes."
                row.notes = f"{row.notes} {said}".strip()
            row.count = len(row.boxes)
    return payload


def accept_count(
    row: AiReviewRow,
    user: User,
    decision: Decision,
    package: str = "",
    values: Mapping[str, object] | None = None,
) -> AiReviewRow:
    """Decide a TKO-03 row on AI review with the package the person chose (8.1 step 6)."""
    token = _PACKAGE.set(package.strip())
    try:
        return tasks.decide(row, user, decision, values)
    finally:
        _PACKAGE.reset(token)


def _package(bid: Bid) -> str:
    listed, chosen = package_choices(bid)
    package = _PACKAGE.get() or chosen
    if not package:
        raise tasks.DecisionRefused(
            "Choose a package for this count: the bid has more than one package"
            if listed else "This bid has no quote packages yet; add them on the takeoff intake page"
        )  # fmt: skip
    if package not in {prefix for prefix, _ in listed}:
        raise tasks.DecisionRefused(f"{package} is not a package of this bid")
    return package


def _marks(sheet: Sheet, boxes: list[Mapping[str, Any]]) -> list[list[str]]:
    """Each box centre, from page-image pixels to PDF points (the viewer's PDF space)."""
    pdf = pdfium.PdfDocument(_stored_path(sheet.bid_file))
    try:
        page = pdf[sheet.page - 1]
        if page.get_rotation():
            raise tasks.DecisionRefused(f"{sheet} is a rotated page: count it on the viewer")
        left, _bottom, _right, top = page.get_cropbox()
    finally:
        pdf.close()
    scale, two = Decimal(tkotasks.IMAGE_SCALE), Decimal(2)
    marks = []
    for box in boxes:
        x = (Decimal(int(box["x0"])) + Decimal(int(box["x1"]))) / two / scale
        y = (Decimal(int(box["y0"])) + Decimal(int(box["y1"]))) / two / scale
        marks.append([str(Decimal(str(left)) + x), str(Decimal(str(top)) - y)])
    return marks


def write_tko03(bid: Bid, user: User, row: Mapping[str, Any]) -> None:
    """An accepted TKO-03 row: one Count measurement and its takeoff line."""
    tkotasks._cite(row, "TKO-03")
    package = _package(bid)
    sheet = tkotasks._sheet_of_row(bid, row)
    boxes, tag = list(row.get("boxes") or []), str(row.get("tag") or "").strip()
    if not boxes:
        raise tasks.DecisionRefused("TKO-03: no boxes, nothing to count; reject the row")
    # BS-091: a second accept of the same symbol on the same sheet would double the quantity.
    held = current_lines(bid).filter(
        item_id__in=Measurement.objects.filter(
            sheet=sheet, tool="Count", tag=tag
        ).values("item_id")
    ).order_by("item_id").first()  # fmt: skip
    if held is not None:
        raise tasks.DecisionRefused(
            f"{tag} is already counted on {sheet} as {held.item_id}. Reject this row, or mark "
            f"{held.item_id} superseded first if this count should replace it."
        )
    text = str(row.get("description") or "").strip() or f"{tag} (TKO-03 count)"
    try:
        found = save_measurement(sheet, tool="Count", geometry={"marks": _marks(sheet, boxes)},
                                 package=package, description=text, by=user, tag=tag)  # fmt: skip
        line_from_measurement(found, confidence=CONFIDENCE, by=user)
    except (MeasurementRefused, LineRefused) as error:
        raise tasks.DecisionRefused(str(error)) from None


SPEC = tasks.TaskSpec(TASK_TKO03, "Count one legend symbol on a sheet", (4,), (ESTIMATOR,),
                      "counts", input_tko03)  # fmt: skip


def load() -> None:
    """Called from apps.py: registers TKO-03 and its record writer."""
    tasks.register(SPEC)
    tasks.WRITERS[TASK_TKO03.task_id] = write_tko03
