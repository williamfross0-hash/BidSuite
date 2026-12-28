"""The takeoff QA Checks page (design 8.4, 8.5 label rules, 11.2a; B37) with the
easy-to-miss answer and legend disposition forms (8.4a.3 rules 1, 3, 4; B64c).

Shows the label (READY FOR QUOTING, or DRAFT, NOT READY FOR QUOTING with its blockers), the
fourteen 8.4 checks with their results and detail lines, and the 8.5 notice that quantities
are AI-assisted. Only the bid team opens it (estimating.pages._open_bid); Administrators are
refused. The checks are worked out each time the page is opened.

B64c: for each in-scope package (8.4a.3 rule 1: at least one line) a form per EM-01 to EM-09
category (Taken off with Item IDs, Not shown with the sheets reviewed, Out of scope or Not
applicable with a reason, RFI raised with a T8 RFI; a Re-review answer is shown as such) and
a link to run TKO-04 for the package on the AI page; for each legends-table row on a current
sheet a disposition form (rule 4). Both go through app.takeoff.checklist (answer, dispose),
which refuses an answer without its evidence; the AI never sets an answer (rule 2).

B109e: the 8.4 Reasonableness checks are recorded and explained here (actions "reasonable",
"explain", through app.takeoff.reasonableness) and listed with their value and variance.
TODO(design): 8.4a.3 rule 2 "the Estimator who owns the package": package ownership is not
recorded, so any bid team member who opens the page may answer (as B64a's answer()).
TODO(design): the AI page has no way to preselect a package from a link (app/ai, outside
this block): the link opens the AI page, where TKO-04's package is chosen.
"""

import uuid
from typing import Any

from django.db import transaction
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods

from app.core.models import User
from app.estimating.pages import _open_bid
from app.takeoff import checklist, qa, reasonableness
from app.takeoff.models import (
    LEGEND_DISPOSITIONS,
    REASONABLENESS_KINDS,
    EasyAnswer,
    LegendRow,
    ReasonablenessCheck,
)
from app.takeoff.upload import split_ids
from app.takeoff.workbooksheets import evidence

DISPOSITIONS = dict(zip(LEGEND_DISPOSITIONS, ("Taken off", "Scope change (assumption or RFI)",
                        "No quantity", "Out of scope"), strict=True))  # fmt: skip


def _post(request: HttpRequest, bid: Any, user: Any) -> None:
    form = request.POST
    if form.get("action") == "answer":
        checklist.answer(
            bid, form.get("package", ""), form.get("code", ""), form.get("answer", ""),
            by=user, item_ids=split_ids(form.get("item_ids", "")),
            sheets_reviewed=form.get("sheets_reviewed", ""), reason=form.get("reason", ""),
            rfi_id=form.get("rfi_id", ""),
        )  # fmt: skip
    elif form.get("action") == "dispose":
        row = LegendRow.objects.filter(bid=bid, pk=form.get("row", "").strip() or 0).first()
        if row is None:
            raise checklist.ChecklistRefused("not a legends-table row of this bid")
        checklist.dispose(
            row, form.get("disposition", ""), by=user,
            item_ids=split_ids(form.get("item_ids", "")), reason=form.get("reason", ""),
            assumption=form.get("assumption", ""), rfi_id=form.get("rfi_id", ""),
        )  # fmt: skip
    elif form.get("action") == "answer-all":
        _answer_all(bid, form, user)
    elif form.get("action") == "reasonable":
        reasonableness.record(
            bid, form.get("kind", ""), split_ids(form.get("item_ids", "")),
            form.get("reference", ""), basis=form.get("basis", ""),
            explanation=form.get("explanation", ""), by=user,
        )  # fmt: skip
    elif form.get("action") == "explain":
        check = ReasonablenessCheck.objects.filter(bid=bid, pk=form.get("check", "").strip() or 0)
        if not check.exists():
            raise reasonableness.ReasonablenessRefused("not a reasonableness check of this bid")
        reasonableness.explain(check.get(), form.get("explanation", ""), by=user)
    else:
        raise checklist.ChecklistRefused("choose an action")


# B161 (BS-086): the one detail box of the all-at-once form, by answer.
DETAIL = {
    "TakenOff": "item_ids",
    "NotShown": "sheets_reviewed",
    "OutOfScope": "reason",
    "NotApplicable": "reason",
    "RFIRaised": "rfi_id",
}


def _answer_all(bid: Any, form: Any, user: User) -> None:
    """Every answer picked in the all-at-once form, each by checklist.answer()'s own rules. All
    are saved, or none when one is refused; a category left without an answer is not touched."""
    refused, picked = [], 0
    with transaction.atomic():
        for package in checklist.in_scope_packages(bid):
            for category in checklist.categories():
                key = f"{package}|{category.code}"
                value = form.get(f"answer|{key}", "")
                if not value:
                    continue
                picked += 1
                detail = form.get(f"detail|{key}", "").strip()
                given = {DETAIL.get(value, "reason"): detail}
                items = split_ids(given.pop("item_ids", ""))
                try:
                    checklist.answer(bid, package, category.code, value, by=user, item_ids=items,
                                     **given)  # fmt: skip
                except checklist.ChecklistRefused as why:
                    refused.append(f"{package} {category.code}: {why}")
        if refused:
            transaction.set_rollback(True)
    if refused:
        raise checklist.ChecklistRefused("nothing was saved. " + "; ".join(refused))
    if not picked:
        raise checklist.ChecklistRefused("pick at least one answer")


def _packages(bid: Any) -> list[dict[str, Any]]:
    held = {(a.package, a.category_id): a for a in
            EasyAnswer.objects.filter(bid=bid).select_related("checked_by")}  # fmt: skip
    shown = []
    for package in checklist.in_scope_packages(bid):
        rows = []
        for category in checklist.categories():
            a = held.get((package, category.code))
            label = checklist.ANSWERS.get(a.answer, "Re-review") if a else ""
            shown_evidence = evidence(a) if a else ""
            rows.append({"category": category, "answer": a, "evidence": shown_evidence,
                         "label": label})  # fmt: skip
        shown.append({"package": package, "rows": rows})
    return shown


@require_http_methods(["GET", "POST"])
def qa_page(request: HttpRequest, bid_id: uuid.UUID) -> HttpResponse:
    opened = _open_bid(request, bid_id)
    if isinstance(opened, HttpResponse):
        return opened
    user, bid = opened
    error = ""
    if request.method == "POST":
        try:
            _post(request, bid, user)
            return redirect("takeoff_qa", bid_id=bid.bid_id)
        except (checklist.ChecklistRefused, reasonableness.ReasonablenessRefused) as refused:
            error = str(refused)
    legends = LegendRow.objects.filter(bid=bid, sheet__replaced_by__isnull=True)
    context = {
        "bid": bid,
        "report": qa.run(bid),
        "error": error,
        "packages": _packages(bid),
        "answers": checklist.ANSWERS,
        "legends": legends.select_related("sheet", "disposition").order_by("sheet_id", "pk"),
        "dispositions": DISPOSITIONS,
        "checks": reasonableness.evaluate_all(bid),
        "kinds": REASONABLENESS_KINDS,
        "limit": reasonableness.LIMIT,
    }
    return render(request, "takeoff/qa.html", context, status=400 if error else 200)
