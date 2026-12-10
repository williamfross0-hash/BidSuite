"""AI task TKO-04 Easy-to-miss scan (design 8.4a.3 rule 5, 10.2a; block B64b; AT-T10).

start_scan(bid, package, user) runs TKO-04 for one quote package: it sends the package's
sheets (one page image each), the TKO-02 notes and keynotes read from them, the package's
current lines and checklist answers, the EM-01 to EM-09 categories with their hints and the
8.1 note slots. Each candidate lands on AI review as Not verified and changes nothing.

accept_scan() is the estimator's decision on one candidate (8.4a.3 rule 5):
- "TakenOff": a new takeoff line with a new Item ID (LineEntry way "Accepted AI proposal",
  change log source "TKO-04 accepted"), then the answer Taken off linking that Item ID;
- "RFIRaised": the proposed T8 RFI (origin Takeoff), then the answer RFI raised;
- "Dismiss": the row is rejected and the reason kept (checklist.dismiss); no answer changes.
Answers are written only through app.takeoff.checklist.answer, with ai_proposal_id
"ai_review_row:<pk>"; the AI never sets an answer (8.4a.3 rule 2).

TODO(design): "reads the package's sheets": read as the current register sheets holding a
current line or measurement of the package (the B64a revision-reset rule); a package with no
such sheet is refused. All its sheets go in one call (no chunk rule, as TKO-01).
TODO(design): 8.4a gives no confidence for an accepted TKO-04 line: Medium (as TKO-03). An
Unknown quantity needs a linked RFI (8.2): accept such a candidate as an RFI, or edit in a
quantity. One answer is held per package and category (8.4a.4 key), so a later accept
replaces an earlier answer (Taken off adds its Item ID to those already linked).
TODO(design): 7.8 lists no step or acceptor for TKO-04: step 4 and the Estimator (as TKO-01
to TKO-03); 8.4a.3 rule 2 "the Estimator who owns the package" is not checked per package.
"""

from __future__ import annotations

import contextvars
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

from django.db import transaction

from app.ai import tasks, tkotasks
from app.ai.contracts import AiInput, AiTask
from app.ai.esttasks import _save
from app.ai.midtasks import ESTIMATOR
from app.ai.models import AiReviewRow, AiTaskStart, Decision
from app.ai.schemas.takeoff import EasyScanOut
from app.ai.tkotemplates import TKO_04
from app.core.audit import audit_context
from app.rules.contracts import Marker
from app.takeoff import checklist, intake, manual
from app.takeoff.aids import register_sheets
from app.takeoff.detail import LineRefused, save_line
from app.takeoff.models import DetailLine, EasyAnswer, LegendRow, LineEntry, Measurement

if TYPE_CHECKING:
    from app.core.models import User
    from app.estimating.models import Bid

TASK_TKO04 = AiTask("TKO-04", TKO_04.template_id, TKO_04.system_prompt_id, EasyScanOut, False,
                    tkotasks.TOP, True, True)  # fmt: skip
CONFIDENCE = "Medium"
SOURCE = "TKO-04 accepted"
WAY = "Accepted AI proposal"  # 8.7a LineEntry way
ACCEPT_AS = {"TakenOff": "Taken off (new takeoff line)", "RFIRaised": "RFI raised"}
DISMISS = "Dismiss"
_PACKAGE: contextvars.ContextVar[str] = contextvars.ContextVar("tko04_package", default="")
_ACCEPT: contextvars.ContextVar[tuple[str, int]] = contextvars.ContextVar(
    "tko04_accept", default=("", 0)
)


def start_scan(bid: Bid, package: str, user: User) -> AiTaskStart:
    """Run TKO-04 for one quote package of the bid (8.4a.3 rule 5)."""
    token = _PACKAGE.set(package.strip())
    try:
        return tasks.start_task(TASK_TKO04.task_id, bid, user)
    finally:
        _PACKAGE.reset(token)


def input_tko04(bid: Bid) -> AiInput:
    package = _PACKAGE.get()
    found = {p.prefix: p for p in intake.packages(bid)}
    if package not in found:
        raise tasks.StartRefused("Choose a quote package of this bid to scan")
    lines = DetailLine.objects.filter(bid=bid, package=package, superseded__isnull=True)
    held = set(lines.exclude(sheet=None).values_list("sheet_id", flat=True))
    held |= set(
        Measurement.objects.filter(bid=bid, package=package).values_list("sheet_id", flat=True)
    )
    sheets = list(register_sheets(bid.bid_id).filter(pk__in=held).select_related("bid_file"))
    if not sheets:
        raise tasks.StartRefused(f"{package} has no line on a register sheet yet: take it off "
                                 "first, then scan it")  # fmt: skip
    notes = []
    for r in LegendRow.objects.filter(sheet__in=sheets).select_related("sheet").order_by("pk"):
        done = r.disposition if hasattr(r, "disposition") else None
        notes.append({"sheet": str(r.sheet), "kind": r.kind, "tag": r.tag,
                      "description": r.description,
                      "disposition": done.disposition if done else ""})  # fmt: skip
    answers = EasyAnswer.objects.filter(bid=bid, package=package).order_by("category_id")
    slots: dict[str, object] = {
        "package": {
            "prefix": package,
            "scope": found[package].scope_description,
            "inclusions": found[package].inclusions,
            "exclusions": found[package].exclusions,
        },  # fmt: skip
        "categories": [
            {"code": c.code, "label": c.label, "hint": c.hint or ""} for c in checklist.categories()
        ],  # fmt: skip
        "sheets": [tkotasks._entry(s) for s in sheets],
        "notes": notes,
        "lines": [
            {"item_id": x.item_id, "description": x.description, "unit": x.unit}
            for x in lines.order_by("item_id")
        ],  # fmt: skip
        "answers": [{"code": a.category_id, "answer": a.answer} for a in answers],
    }
    return tkotasks._input(bid, sheets, slots)


@transaction.atomic
def accept_scan(
    row: AiReviewRow,
    user: User,
    accept_as: str,
    reason: str = "",
    values: Mapping[str, object] | None = None,
) -> AiReviewRow:
    """Decide one TKO-04 candidate on AI review (8.4a.3 rule 5): TakenOff or RFIRaised
    (accepted, or with the person's edits when values are given), or Dismiss with a reason."""
    if row.task_id != TASK_TKO04.task_id or row.bid is None:
        raise tasks.DecisionRefused("Not a TKO-04 row of a bid")
    if accept_as == DISMISS:
        decided = tasks.decide(row, user, Decision.REJECTED)
        data = dict(row.proposed)
        try:
            checklist.dismiss(
                row.bid, str(data.get("package", "")), str(data.get("code", "")), by=user,
                description=str(data.get("description", "")), reason=reason,
                ai_proposal_id=f"ai_review_row:{row.pk}",
            )  # fmt: skip
        except checklist.ChecklistRefused as error:
            raise tasks.DecisionRefused(str(error)) from None
        return decided
    if accept_as not in ACCEPT_AS:
        raise tasks.DecisionRefused("Accept as Taken off or RFI raised, or dismiss with a reason")
    decision = Decision.EDITED if values is not None else Decision.ACCEPTED
    token = _ACCEPT.set((accept_as, row.pk))
    try:
        return tasks.decide(row, user, decision, values)
    finally:
        _ACCEPT.reset(token)


def _new_line(bid: Bid, user: User, row: Mapping[str, Any], cites: str) -> DetailLine:
    """A new takeoff line from the candidate, on the sheet of its first page citation."""
    try:
        sheet = tkotasks._sheet_of_row(bid, row)
    except tasks.DecisionRefused:
        raise tasks.DecisionRefused(
            "TKO-04: the row must cite a page of a register sheet"
        ) from None
    method, unit = str(row.get("method") or ""), str(row.get("unit") or "")
    quantity = tkotasks._quantity(row.get("quantity"), f"{SOURCE}: {cites}")
    if quantity.marker is Marker.UNKNOWN:
        raise tasks.DecisionRefused("An Unknown quantity needs a linked RFI (8.2): accept the "
                                    "candidate as an RFI, or edit in its quantity")  # fmt: skip
    if quantity.value == 0:
        raise tasks.DecisionRefused("A quantity is never 0: edit in the quantity")
    try:
        manual._check_source(bid, sheet, "", "", method)
        with audit_context(person=str(user.pk), source=SOURCE, reason=cites):
            line = save_line(
                bid, package=str(row.get("package") or ""), unit=unit, method=method,
                description=str(row.get("description") or ""), raw_quantity=quantity,
                confidence=CONFIDENCE, by=user, sheet=sheet,
                texts={"sheet_ref": sheet.sheet_number or sheet.label, "revision": sheet.revision},
            )  # fmt: skip
    except LineRefused as error:
        raise tasks.DecisionRefused(str(error)) from None
    LineEntry.objects.create(line=line, way=WAY, created_by=user)
    return line


def write_tko04(bid: Bid, user: User, row: Mapping[str, Any]) -> None:
    """An accepted TKO-04 candidate: its line or RFI, then the checklist answer."""
    accept_as, row_pk = _ACCEPT.get()
    if accept_as not in ACCEPT_AS:
        raise tasks.DecisionRefused("Accept a TKO-04 row as Taken off or RFI raised")
    cites = tkotasks._cite(row, "TKO-04")
    package, code = str(row.get("package") or ""), str(row.get("code") or "")
    if package not in {p.prefix for p in intake.packages(bid)}:
        raise tasks.DecisionRefused(f"{package} is not a package of this bid")
    if code not in {c.code for c in checklist.categories()}:
        raise tasks.DecisionRefused(f"{code} is not a takeoff checklist category")
    proposal = f"ai_review_row:{row_pk}"
    try:
        if accept_as == "TakenOff":
            line = _new_line(bid, user, row, cites)
            checklist.answer(bid, package, code, "TakenOff", by=user, item_ids=[line.item_id],
                             ai_proposal_id=proposal)  # fmt: skip
        else:
            rfi = row.get("rfi")
            if not rfi:
                raise tasks.DecisionRefused("This candidate proposes no RFI: edit one in first")
            _save("rfi", bid, user, {**rfi, "origin": "Takeoff"})
            checklist.answer(bid, package, code, "RFIRaised", by=user, rfi_id=str(rfi["rfi_id"]),
                             ai_proposal_id=proposal)  # fmt: skip
    except checklist.ChecklistRefused as error:
        raise tasks.DecisionRefused(str(error)) from None


SPEC = tasks.TaskSpec(TASK_TKO04, "Scan a package for easy-to-miss items", (4,), (ESTIMATOR,),
                      "candidates", input_tko04)  # fmt: skip


def load() -> None:
    """Called from apps.py: registers TKO-04 and its record writer."""
    tasks.register(SPEC)
    tasks.WRITERS[TASK_TKO04.task_id] = write_tko04
