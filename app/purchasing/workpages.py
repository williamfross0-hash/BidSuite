"""The Purchasing work pages (B152, BS-055; design 9.2-9.9): /bids/<id>/purchasing/<page>/
and the buyout workbook download and re-upload (9.5). The services hold every rule; a
refusal is listed on the page with status 400 and nothing is saved."""

import uuid

from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_GET, require_http_methods

from app.core.audit import record_download
from app.estimating.home import current_files
from app.estimating.models import Bid
from app.estimating.pages import _open_bid
from app.purchasing import sections, workbook, workbookimport
from app.purchasing.forms import Action, parse
from app.purchasing.models import PurchasingWorkbook

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
# Every refusal of a Purchasing service is one of these (their own classes).
REFUSALS = (
    "Refused", "ValueError", "DoesNotExist", "ValidationError", "IntegrityError",
    "TransitionRefused",
)  # fmt: skip


def _refusal(exc: Exception) -> str:
    """The service's own words; anything that is not a refusal is raised again."""
    names = [c.__name__ for c in type(exc).__mro__]
    if not any(n.endswith(r) for n in names for r in REFUSALS):
        raise exc
    return str(exc)


def _render(
    request: HttpRequest, bid: Bid, section: str, acts: list[Action], errors: list[str]
) -> HttpResponse:
    started = PurchasingWorkbook.objects.filter(bid=bid).exists()
    context = {
        "bid": bid,
        "section": section,
        "title": sections.SECTIONS[section],
        "pages": sections.SECTIONS.items(),
        "started": started,
        "actions": acts,
        "tables": sections.state(section, bid) if started else [],
        "files": current_files(bid),
        "errors": errors,
    }
    status = 400 if errors else 200
    return render(request, "purchasing/work.html", context, status=status)


@require_http_methods(["GET", "POST"])
def work_page(request: HttpRequest, bid_id: uuid.UUID, section: str) -> HttpResponse:
    opened = _open_bid(request, bid_id)
    if isinstance(opened, HttpResponse):
        return opened
    user, bid = opened
    if section not in sections.SECTIONS:
        raise Http404
    errors: list[str] = []
    if request.method == "POST":
        named = {a.key: a for a in sections.actions(section, bid, user)}
        action = named.get(request.POST.get("action", ""))
        try:
            if action is None:
                raise ValueError("choose an action")
            data = {k: str(v) for k, v in request.POST.items()}
            action.run(bid.bid_id, data.get("package_id", ""), parse(action, data))
            return redirect("bid_purchasing_work", bid_id=bid.bid_id, section=section)
        except Exception as exc:  # noqa: BLE001 (refusals only: _refusal raises the rest)
            errors = [_refusal(exc)]
    acts = sections.actions(section, bid, user)
    return _render(request, bid, section, acts, errors)


@require_GET
def buyout_download(request: HttpRequest, bid_id: uuid.UUID) -> HttpResponse:
    opened = _open_bid(request, bid_id)
    if isinstance(opened, HttpResponse):
        return opened
    user, bid = opened
    try:
        data = workbook.export_workbook(bid.bid_id, by=str(user.pk))
    except Exception as exc:  # noqa: BLE001
        return HttpResponse(_refusal(exc), status=400, content_type="text/plain")
    record_download(user.pk, f"buyout:{bid_id}", allowed=True, bid_id=str(bid.bid_id))
    response = HttpResponse(data, content_type=XLSX)
    response["Content-Disposition"] = 'attachment; filename="Buyout_workbook.xlsx"'
    response["X-Content-Type-Options"] = "nosniff"
    return response


@require_http_methods(["POST"])
def buyout_upload(request: HttpRequest, bid_id: uuid.UUID) -> HttpResponse:
    opened = _open_bid(request, bid_id)
    if isinstance(opened, HttpResponse):
        return opened
    user, bid = opened
    upload = request.FILES.get("workbook")
    try:
        if upload is None or (upload.size or 0) > 20 * 1024 * 1024:
            raise ValueError("choose a buyout workbook of 20 MB or less")
        workbookimport.import_workbook(
            upload.read(),
            by=str(user.pk),
            file_name=upload.name or "upload.xlsx",
            bid_id=bid.bid_id,
        )
    except Exception as exc:  # noqa: BLE001
        acts = sections.actions("suppliers", bid, user)
        return _render(request, bid, "suppliers", acts, [_refusal(exc)])
    return redirect("bid_purchasing_work", bid_id=bid.bid_id, section="suppliers")
