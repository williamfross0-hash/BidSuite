"""AI task TKO-06: changes on a revised sheet seen in the page images (design 8.3c, 7.8,
10.2a; block B80b; AT-T29).

Recording a sheet revision (app.takeoff.aids.mark_revision) runs the program's text-layer
comparison and offers TKO-06 (offer_on_revision; 7.8, no AI call by itself). TKO-06 runs only
through tasks.start_task (B28b): from the offer, or from the AI page's button on a revised
sheet (start_on_revision). It sends the old and the new page images, the text changes
already found, and the lines on the new sheet, and proposes clouded or redrawn changes, each
with its location on the new sheet. Each proposed row lands Not verified as an AI review row
and as a Proposed sheet_change row (source Image, with the ai_call_log ID). The Estimator
decides the sheet_change row (app.takeoff.changes.decide, which calls decide_change here):
the review row is decided with it, in one step. No decision changes a line: every line on
the revised sheet stays flagged for re-measure (8.3).

TODO(design): 7.8 lists no TKO-06 step, acceptor or max_category: step 4, Estimator and the
highest category, as TKO-01 to TKO-05. The offer is made once per replaced sheet (source
sheet-revision:<old sheet>). A rotated page is refused (box conversion, as B41b).
TODO(design): a row's box is converted from image-2 pixels to PDF points on the new sheet
(IMAGE_SCALE, crop box); its Item IDs are the ones it names that are lines on the new sheet
plus every line whose geometry lies within 1/2 inch of its box. An accepted or edited row
must cite the new sheet's page. A TKO-06 row decided on the AI page goes through the same
path (decide_row), so the review row and the sheet_change row always agree.
"""

from __future__ import annotations

import contextvars
import dataclasses
from collections.abc import Mapping
from decimal import Decimal
from typing import TYPE_CHECKING, Any

import pypdfium2 as pdfium  # type: ignore[import-untyped]
from django.db import transaction

from app.ai import tasks, tkotasks
from app.ai.contracts import AiInput, AiTask
from app.ai.midtasks import ESTIMATOR
from app.ai.models import CURRENT_START, AiReviewRow, AiTaskStart, Decision
from app.ai.schemas.takeoff import SheetChangeOut
from app.ai.tkocount import _png_size
from app.ai.tkotemplates import ASSET, TKO_06
from app.takeoff import changes
from app.takeoff.models import DetailLine, Sheet, SheetChange
from app.takeoff.register import _stored_path

if TYPE_CHECKING:
    from app.core.models import User
    from app.estimating.models import Bid

TASK_TKO06 = AiTask("TKO-06", TKO_06.template_id, ASSET, SheetChangeOut, False, tkotasks.TOP,
                    True, True)  # fmt: skip
SOURCE = "sheet-revision"
STATUS = {"Accepted": Decision.ACCEPTED, "Edited": Decision.EDITED, "Dismissed": Decision.REJECTED}
_OLD: contextvars.ContextVar[int | None] = contextvars.ContextVar("tko06_old", default=None)
_DECIDING: contextvars.ContextVar[bool] = contextvars.ContextVar("tko06_deciding", default=False)


def start_on_revision(sheet: Sheet, user: User) -> AiTaskStart:
    """Start TKO-06 on a revised sheet (the new sheet of a recorded revision)."""
    try:
        old = changes.change_list(sheet).old
    except changes.ChangeRefused as error:
        raise tasks.StartRefused(str(error)) from None
    token = _OLD.set(old.pk)
    try:
        return tasks.start_task(TASK_TKO06.task_id, sheet.bid, user)
    finally:
        _OLD.reset(token)


def _old_sheet(bid: Bid, start: AiTaskStart | None) -> Sheet:
    """The replaced sheet: the button's (start_on_revision) or the offer's source."""
    pk = _OLD.get()
    if pk is None and start is not None and start.offer is not None:
        prefix, _, rest = start.offer.source.partition(":")
        pk = int(rest) if prefix == SOURCE and rest.isdigit() else None
    old = Sheet.objects.filter(bid=bid, pk=pk, replaced_by__isnull=False).first() if pk else None
    if old is None or old.replaced_by is None:
        raise tasks.StartRefused("Start TKO-06 from a revised sheet")
    return old


def _new(old: Sheet) -> Sheet:
    if old.replaced_by is None:
        raise tasks.StartRefused(f"{old} has no revision")
    return old.replaced_by


def _current_start() -> AiTaskStart | None:
    pk = CURRENT_START.get()
    return AiTaskStart.objects.filter(pk=pk).select_related("offer").first() if pk else None


def _crop(sheet: Sheet) -> tuple[Decimal, Decimal]:
    """Left and top of the sheet's crop box; a rotated page is refused."""
    pdf = pdfium.PdfDocument(_stored_path(sheet.bid_file))
    try:
        page = pdf[sheet.page - 1]
        if page.get_rotation():
            raise tasks.StartRefused(f"{sheet} is a rotated page: compare it on the viewer")
        left, _bottom, _right, top = page.get_cropbox()
        return Decimal(str(left)), Decimal(str(top))
    finally:
        pdf.close()


def input_tko06(bid: Bid) -> AiInput:
    old = _old_sheet(bid, _current_start())
    new = _new(old)
    _crop(new)
    found = changes.change_list(new)
    texts = [{"kind": r.kind, "text_before": r.text_before, "text_after": r.text_after}
             for r in found.rows if r.source == changes.TEXT]  # fmt: skip
    lines = [{"item_id": n.item_id, "package": n.package, "description": n.description}
             for n in DetailLine.objects.filter(sheet=new).order_by("item_id")]  # fmt: skip
    slots: dict[str, object] = {
        "old_sheet": tkotasks._entry(old), "new_sheet": tkotasks._entry(new),
        "revision": new.revision, "lines": lines,
        "text_changes": {"image_only": found.image_only, "rows": texts},
    }  # fmt: skip
    built = tkotasks._input(bid, [old, new], slots)
    width, height = _png_size(built.images[1])
    image = {"width_px": width, "height_px": height, "origin": "top-left",
             "pixels_per_inch": 72 * tkotasks.IMAGE_SCALE}  # fmt: skip
    return dataclasses.replace(built, slots={**built.slots, "image": image})


def _box(sheet: Sheet, box: Mapping[str, Any]) -> changes.Box:
    """A box in image-2 pixels (top-left origin) as PDF points on the new sheet."""
    left, top = _crop(sheet)
    scale = Decimal(tkotasks.IMAGE_SCALE)
    xs = sorted(left + Decimal(int(box[k])) / scale for k in ("x0", "x1"))
    ys = sorted(top - Decimal(int(box[k])) / scale for k in ("y0", "y1"))
    return xs[0], ys[0], xs[1], ys[1]


def land(sender: object, instance: AiReviewRow, created: bool, **_: object) -> None:
    """post_save on AiReviewRow: each new TKO-06 row is also a Proposed sheet_change row."""
    if not created or instance.task_id != TASK_TKO06.task_id or instance.bid is None:
        return
    old = _old_sheet(instance.bid, instance.start)
    new = _new(old)
    row: Mapping[str, Any] = instance.proposed
    changes.add_image_row(
        old, new, kind=str(row["kind"]), text_before=str(row.get("text_before") or ""),
        text_after=str(row.get("text_after") or ""), location=str(row["location"]),
        box=_box(new, row["box"]), item_ids=[str(i) for i in row.get("item_ids") or []],
        ai_call_log_id=instance.call_log_id, ai_proposal_id=f"ai_review_row:{instance.pk}",
        by=instance.start.user if instance.start else new.created_by,
    )  # fmt: skip


def _cites_new_sheet(change: SheetChange, row: Mapping[str, Any]) -> bool:
    new = change.new_sheet
    ids = {str(new.bid_file_id), str(new.bid_file.file_id)}
    return any(str(c.get("document_id")) in ids and c.get("page") == new.page
               for c in row.get("citations") or [])  # fmt: skip


def decide_change(
    change: SheetChange, user: User, status: str, values: Mapping[str, Any] | None
) -> SheetChange:
    """changes.IMAGE_DECIDER: decide a TKO-06 sheet_change row and its AI review row."""
    review = AiReviewRow.objects.get(pk=int(change.ai_proposal_id.split(":")[1]))
    edited = changes.edited_values(change, values or {}) if status == "Edited" else None
    if status != "Dismissed" and not _cites_new_sheet(change, review.proposed):
        raise changes.ChangeRefused("TKO-06: the row must cite the new sheet's page")
    row = {**review.proposed, **edited} if edited is not None else None
    token = _DECIDING.set(True)
    try:
        with transaction.atomic():
            tasks.decide(review, user, STATUS[status], row)
            return changes.record(change, status, by=user, edited=edited)
    except tasks.DecisionRefused as error:
        raise changes.ChangeRefused(str(error)) from None
    finally:
        _DECIDING.reset(token)


def decide_row(row: AiReviewRow, user: User, decision: Decision,
               values: Mapping[str, object] | None) -> SheetChange:  # fmt: skip
    """A TKO-06 row decided on the AI page: decided as its sheet_change row."""
    change = SheetChange.objects.filter(ai_proposal_id=f"ai_review_row:{row.pk}").first()
    if change is None:
        raise tasks.DecisionRefused("This TKO-06 row has no sheet change row")
    status = next(s for s, d in STATUS.items() if d == decision)
    picked = {k: v for k, v in (values or {}).items() if k in changes.EDITABLE}
    try:
        return changes.decide(change, status, by=user, values=picked if values else None)
    except changes.ChangeRefused as error:
        raise tasks.DecisionRefused(str(error)) from None


def _write(bid: Bid, user: User, row: Mapping[str, Any]) -> None:
    """TKO-06 writes nothing itself; a decision outside decide_change is refused."""
    if not _DECIDING.get():
        raise tasks.DecisionRefused("Decide TKO-06 rows on the revised sheet's change list")


def offer_on_revision(sender: object, instance: Sheet, created: bool, **_: object) -> None:
    """post_save on Sheet: a sheet replaced by a revision offers TKO-06 (7.8), once."""
    if instance.replaced_by_id is not None:
        tasks.offer(instance.bid, TASK_TKO06.task_id,
                    f"Revised sheet: compare {instance} with its revision",
                    f"{SOURCE}:{instance.pk}")  # fmt: skip


SPEC = tasks.TaskSpec(TASK_TKO06, "Find changes on a revised sheet", (4,), (ESTIMATOR,),
                      "changes", input_tko06)  # fmt: skip


def load() -> None:
    """Called from apps.py: registers TKO-06, its writer guard and the sheet_change decider."""
    tasks.register(SPEC)
    tasks.WRITERS[TASK_TKO06.task_id] = _write
    changes.IMAGE_DECIDER[:] = [decide_change]
