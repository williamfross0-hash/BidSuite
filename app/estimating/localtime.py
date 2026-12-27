"""Times on a bid's pages are in the bid's own time zone (block B140; bsbugs BS-021, 11.6).

Every page under /bids/<uuid>/ or named by bid_ref runs with the bid's due_tz active, so a
time shown by a template, and "today" for a record made there, are the bid's local ones: a
check recorded at 19:30 in New York is no longer dated the next day. Pages that belong to no
bid stay in UTC and say so. Stored times are unchanged (UTC).

TODO(design): 11.6 names the bid's time zone for deadlines only; company pages have no time
zone setting (4D.3), so they show UTC.
"""

import uuid
from collections.abc import Callable
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django.conf import settings
from django.http import HttpRequest, HttpResponse
from django.utils import timezone

from app.estimating.models import Bid


def bid_zone(kwargs: dict[str, Any]) -> ZoneInfo | None:
    """The time zone of the bid a page names, or None."""
    try:
        key = uuid.UUID(str(kwargs.get("bid_id") or kwargs.get("bid_ref") or ""))
    except ValueError:
        return None
    name = Bid.objects.filter(bid_id=key).values_list("due_tz", flat=True).first()
    try:
        return ZoneInfo(name) if name else None
    except ZoneInfoNotFoundError, ValueError:
        return None


class BidTimeZoneMiddleware:
    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        try:
            return self.get_response(request)
        finally:
            timezone.deactivate()

    def process_view(
        self, request: HttpRequest, view: Any, args: tuple[Any, ...], kwargs: dict[str, Any]
    ) -> None:
        if getattr(settings, "BIDSUITE_BID_LOCAL_TIMES", True):
            zone = bid_zone(kwargs)
            if zone is not None:
                timezone.activate(zone)
