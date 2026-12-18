"""The bid's qualifications draft page (design 7.8 EST-22, 7.4f; B91b) and checkpoint
summary page (7.8 EST-14, Estimating §5; B91c).

B78b built EST-22: the Bid Manager accepts draft clarifications and exclusions on the AI
page, each citing the bid records it rests on, and the accepted rows are the bid's
qualifications draft (drafttasks.qualifications_draft). This read-only page shows that
draft, clarifications first, then exclusions, each with its records and citations, so it
can be copied into the bid package. Nothing here writes a record or changes the package.

TODO(design): 7.8 names no page and no record for the accepted draft; the page reads the
accepted review rows, as qualifications_draft() does.

B91c: EST-14 is report only (no Review rows, nothing written). checkpoint_page shows the
latest report, grouped in the five Estimating §5 parts, with when it was made and its
missing inputs; a person runs a new one with the EST-14 button on the AI page. Like every AI
output it is Not verified until a person checks it against the cited records.
TODO(design): 7.8 EST-14 names no page; it opens from the bid page.
"""

import uuid
from typing import Any

from django.http import HttpRequest, HttpResponse
from django.shortcuts import render
from django.views.decorators.http import require_GET

from app.ai import drafttasks, packagetasks
from app.ai.models import AiCallLog, CallOutcome
from app.estimating.pages import _open_bid


@require_GET
def qualifications_draft_page(request: HttpRequest, bid_id: uuid.UUID) -> HttpResponse:
    opened = _open_bid(request, bid_id)
    if isinstance(opened, HttpResponse):
        return opened
    _user, bid = opened
    rows: list[dict[str, Any]] = drafttasks.qualifications_draft(bid)
    context = {
        "bid": bid,
        "clarifications": [r for r in rows if r.get("kind") == "Clarification"],
        "exclusions": [r for r in rows if r.get("kind") == "Exclusion"],
    }
    return render(request, "ai/qualifications_draft.html", context)


SECTIONS = ("Document register", "Open items", "Price and basis", "Approvals", "Status")


@require_GET
def checkpoint_page(request: HttpRequest, bid_id: uuid.UUID) -> HttpResponse:
    opened = _open_bid(request, bid_id)
    if isinstance(opened, HttpResponse):
        return opened
    _user, bid = opened
    report = packagetasks.checkpoint(bid)
    made = (
        AiCallLog.objects.filter(
            bid=bid, task_id=packagetasks.TASK_14.task_id, outcome=CallOutcome.OK
        )
        .order_by("-at", "-pk")
        .values_list("at", flat=True)
        .first()
    )
    rows = report.summary if report else []
    context = {
        "bid": bid, "report": report, "made": made,
        "sections": [(name, [r for r in rows if r.section == name]) for name in SECTIONS],
        "missing": report.missing_inputs if report else [],
    }  # fmt: skip
    return render(request, "ai/checkpoint.html", context)
