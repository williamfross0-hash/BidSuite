"""The takeoff data feed's pages (design 8.9.4, 11.1; block T14a).

    /bids/<bid_id>/takeoff/feed/                       the bid's addresses: make one, revoke one
    /bids/<bid_id>/takeoff/feed/<token>/takeoff.csv    the feed itself; no sign-in, the token
    /administration/company/takeoff-feed/              the company setting

Each use of a feed address, allowed or refused, is one download-log row. The token is never
written to a log. Every refusal looks the same from outside.
"""

import hashlib
import uuid
from typing import Any

from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_variables
from django.views.decorators.http import require_http_methods, require_safe

from app.core.audit import record_download
from app.core.companypages import administrator_required
from app.core.companysettings import SettingRefused
from app.core.models import DownloadLog
from app.estimating.pages import _open_bid
from app.takeoff import feed as feeds
from app.takeoff.models import FeedSetting, FeedToken


def _ref(row: FeedToken | None) -> str:
    return f"takeoff-feed:{row.pk if row else 'unknown'}"


@never_cache
@require_safe
@sensitive_variables("token")
def feed(request: HttpRequest, bid_id: uuid.UUID, token: str) -> HttpResponse:
    row = feeds.find(bid_id, token)
    why = "not an address of this bid" if row is None else feeds.may_use(row)
    person: Any = row.created_by_id if row else ""
    if row is None or why:
        record_download(person, _ref(row), allowed=False, bid_id=str(bid_id),
                        detail={"reason": why})  # fmt: skip
        return HttpResponse("This address does not work.", status=403, content_type="text/plain")
    data = feeds.to_csv(row.bid)
    detail = {"label": row.label, "sha256": hashlib.sha256(data).hexdigest(), "size": len(data)}
    record_download(person, _ref(row), allowed=True, bid_id=str(bid_id), detail=detail)
    response = HttpResponse(data, content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = 'attachment; filename="takeoff.csv"'
    response["X-Content-Type-Options"] = "nosniff"
    response["Referrer-Policy"] = "no-referrer"
    return response


@never_cache
@require_http_methods(["GET", "POST"])
def bid_page(request: HttpRequest, bid_id: uuid.UUID) -> HttpResponse:
    opened = _open_bid(request, bid_id)
    if isinstance(opened, HttpResponse):
        return opened
    user, bid = opened
    context: dict[str, Any] = {"bid": bid, "done": request.GET.get("done", "")}
    status = 200
    if request.method == "POST":
        try:
            if request.POST.get("action") == "revoke":
                feeds.revoke(bid, request.POST.get("address"), by=user)
                return redirect(f"{reverse('takeoff_feeds', args=[bid.bid_id])}?done=revoked")
            row, token = feeds.create(bid, request.POST.get("label", ""), by=user)
            path = reverse("takeoff_feed_csv", args=[bid.bid_id, token])
            context |= {"address": request.build_absolute_uri(path), "made": row}  # shown once
        except feeds.FeedRefused as e:
            context |= {"error": str(e), "label": request.POST.get("label", "")}
            status = 400
    rows = FeedToken.objects.filter(bid=bid).select_related("created_by", "revoked_by")
    refs = {_ref(r): r.pk for r in rows}
    last: dict[int, Any] = {}
    for used in DownloadLog.objects.filter(file_ref__in=refs, outcome="Allowed").order_by("at"):
        last[refs[used.file_ref]] = used.at
    context["addresses"] = [(r, last.get(r.pk)) for r in rows.order_by("-pk")]
    context["refused"] = feeds.refusal(bid)
    return render(request, "takeoff/feeds.html", context, status=status)


@require_http_methods(["GET", "POST"])
@administrator_required
def setting_page(request: HttpRequest) -> HttpResponse:
    context: dict[str, Any] = {}
    status = 200
    if request.method == "POST":
        try:
            on = request.POST.get("on") == "yes"
            feeds.switch(request.user, on, reason=request.POST.get("reason", ""))
            return redirect("takeoff_feed_setting")
        except SettingRefused as e:
            context, status = (
                {"error": e.reason, "reason": request.POST.get("reason", "")},
                e.status,
            )
    context |= {
        "on": feeds.is_on(),
        "history": FeedSetting.objects.select_related("created_by").order_by("-version"),
    }
    return render(request, "takeoff/feed_setting.html", context, status=status)
