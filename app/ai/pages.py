"""The AI page of a bid: offers, task buttons and the Review panel (block B28b; design 7.8,
10.4 4, 11.2a).

/bids/<uuid>/ai/ (bid_ai): the one main action is the oldest offer's Run button. Task buttons
the person may not press are shown disabled with the reason (11.2a). Every proposed row is
shown Not verified beside its citations (document, revision, page; a numeric document ID
links to the bid file), with Accept, Edit and Reject; decided rows show who and when.
Only the bid team opens the page (app.estimating.pages._open_bid, private).

TODO(design): 10.4 "side by side with the cited page": the page lists each row's citations
and links the file; showing the page itself in a viewer beside the row is not built.
"""

from __future__ import annotations

import json
import uuid
from typing import Any

from django.http import HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_http_methods

from app.ai import (
    dataapproval,
    sheetchangetask,
    spectask,
    submittaltask,
    tasks,
    tkochecks,
    tkocount,
    tkoscan,
    tkotasks,
)
from app.ai.contracts import BudgetExceeded, DataGateError, MissingGateInputs, TaskFailed
from app.ai.models import AiOffer, AiReviewRow, Decision
from app.core.audit import commit_as_it_goes
from app.estimating.models import Document
from app.estimating.pages import _open_bid
from app.takeoff.models import Sheet
from app.takeoff.pages import CHOOSE, package_choices

DECISIONS = {"accept": Decision.ACCEPTED, "edit": Decision.EDITED, "reject": Decision.REJECTED}


def _cites(value: object) -> list[dict[str, Any]]:
    """Every citation inside a proposed row (10.2a CitationOut dicts)."""
    found: list[dict[str, Any]] = []
    if isinstance(value, dict):
        for key, item in value.items():
            if key == "citations" and isinstance(item, list):
                found += [c for c in item if isinstance(c, dict)]
            else:
                found += _cites(item)
    elif isinstance(value, list):
        for item in value:
            found += _cites(item)
    return found


def _fields(row: AiReviewRow) -> list[tuple[str, str]]:
    """Each top-level field as edit text: strings as typed, anything else as JSON."""
    return [(k, v if isinstance(v, str) else json.dumps(v)) for k, v in dict(row.proposed).items()]


def _values(request: HttpRequest, row: AiReviewRow) -> dict[str, object]:
    values: dict[str, object] = {}
    for key, original in dict(row.proposed).items():
        text = request.POST.get(f"v_{key}", "")
        if isinstance(original, str):
            values[key] = text
        else:
            try:
                values[key] = json.loads(text)
            except ValueError:
                raise tasks.DecisionRefused(f"{key}: enter the value as JSON") from None
    return values


def _post(request: HttpRequest, bid: Any, user: Any) -> str | None:
    action = request.POST.get("action", "")
    if action == "offer":
        row = get_object_or_404(AiOffer, pk=request.POST.get("offer"), bid=bid)
        tasks.accept_offer(row, user)
    elif action == "run" and request.POST.get("sheet"):  # B41a: a one-sheet takeoff task
        sheet = get_object_or_404(Sheet, pk=request.POST.get("sheet"), bid=bid)
        if request.POST.get("task") == tkocount.TASK_TKO03.task_id:  # B41b: one symbol
            tkocount.start_count(sheet, request.POST.get("tag", ""), user)
        elif request.POST.get("task") == sheetchangetask.TASK_TKO06.task_id:  # B80b
            sheetchangetask.start_on_revision(sheet, user)
        else:
            tkotasks.start_on_sheet(request.POST.get("task", ""), sheet, user)
    elif action == "run" and request.POST.get("task") == spectask.TASK_TKO05.task_id:  # B80a
        doc = Document.objects.filter(bid=bid, doc_id=request.POST.get("document", "")).first()
        if doc is None:
            return "Choose the specification document to read"
        spectask.start_on_document(doc, user)
    elif action == "run" and request.POST.get("task") == submittaltask.TASK_ID:  # B81c
        submittaltask.start_on_choice(bid, request.POST.get("attachment", ""), user)
    elif action == "run" and request.POST.get("task") == tkoscan.TASK_TKO04.task_id:  # B64b
        tkoscan.start_scan(bid, request.POST.get("package", ""), user)
    elif action == "run":
        tasks.start_task(request.POST.get("task", ""), bid, user)
    elif action in DECISIONS:
        row_ = get_object_or_404(AiReviewRow, pk=request.POST.get("row"), bid=bid)
        values = _values(request, row_) if action == "edit" else None
        if row_.task_id == tkocount.TASK_TKO03.task_id:  # B41b: with the chosen package
            package = request.POST.get("package", "")
            tkocount.accept_count(row_, user, DECISIONS[action], package, values)
        elif row_.task_id == sheetchangetask.TASK_TKO06.task_id:  # B80b: as its sheet change
            sheetchangetask.decide_row(row_, user, DECISIONS[action], values)
        elif row_.task_id == submittaltask.TASK_ID:  # B81c: into the submittal's matrix
            submittaltask.decide_row(row_, user, DECISIONS[action], values)
        elif row_.task_id == tkoscan.TASK_TKO04.task_id:  # B64b: line, RFI or dismissal
            how = tkoscan.DISMISS if action == "reject" else request.POST.get("accept_as", "")
            tkoscan.accept_scan(row_, user, how, request.POST.get("reason", ""), values)
        else:
            tasks.decide(row_, user, DECISIONS[action], values)
    else:
        return "Choose an action"
    return None


@commit_as_it_goes("run", "offer")  # B145: these wait for the AI
@require_http_methods(["GET", "POST"])
def bid_ai(request: HttpRequest, bid_id: uuid.UUID) -> HttpResponse:
    opened = _open_bid(request, bid_id)
    if isinstance(opened, HttpResponse):
        return opened
    user, bid = opened
    error = None
    if request.method == "POST":
        try:
            error = _post(request, bid, user)
        except (
            tasks.StartRefused,
            tasks.DecisionRefused,
            DataGateError,
            BudgetExceeded,
            MissingGateInputs,
            TaskFailed,
        ) as refused:
            error = str(refused)
        if error is None:
            return redirect("bid_ai", bid_id=bid.bid_id)
    buttons = [
        (spec, tasks.may_work(bid, user, spec))
        for spec in sorted(tasks.TASKS.values(), key=lambda s: s.task.task_id)
    ]
    rows = AiReviewRow.objects.filter(bid=bid).select_related("decided_by", "start__user")
    shown = [
        (
            {
                "row": r,
                "cites": _cites(r.proposed),
                "fields": _fields(r),
                "checks": tkochecks.check(r) if r.decision == Decision.PENDING else None,
                "may_decide": r.task_id in tasks.TASKS
                and tasks.may_decide(bid, user, tasks.TASKS[r.task_id]),
            },
            r,
        )
        for r in rows.order_by("-start__at", "row_no")
    ]
    context = {
        "bid": bid,
        "offers": tasks.open_offers(bid),
        "closed": dataapproval.ai_closed(bid),
        "buttons": buttons,
        "pending": [s for s, r in shown if r.decision == Decision.PENDING],
        "decided": [s for s, r in shown if r.decision != Decision.PENDING],
        "error": error,
        "packages": package_choices(bid),  # 8.1 step 6: blank unless one package (B41b)
        "choose": CHOOSE,
        "accept_as": tkoscan.ACCEPT_AS,  # B64b: TKO-04 rows
        "documents": Document.objects.filter(bid=bid).order_by("doc_id"),  # B80a: TKO-05
        "revised": Sheet.objects.filter(bid=bid, replaces__isnull=False).distinct(),  # B80b
        "attachments": submittaltask.choices(bid),  # B81c: PUR-08
    }
    return render(request, "ai/review.html", context, status=400 if error else 200)
