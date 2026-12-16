"""Practice bids (block B82b1; design 11.2a "Practice bids", 6.3 bid.is_practice, 1A).

11.2a: "any User can start a practice bid (bid.is_practice, 6.3) built from a SAMPLE bid of
the example content pack (1A), which is available for practice even when the company did
not load the pack into its library. A practice bid is marked PRACTICE on every page and
file". The SAMPLE bids are shipped here, in code, so they never depend on the library.

- start(user, key) makes the bid through bids.start_practice_bid() (is_practice set at
  creation; migration 0060's trigger refuses a change) and takes the bid-start snapshots, as
  parties.start_parties does for a Prime bid. The starter is its only team member.
- Pages: PracticeBannerMiddleware puts the PRACTICE banner at the top of every HTML page
  whose URL names a practice bid (bid_id or bid_ref). Files: rawdata.banner() starts with
  PRACTICE for a practice bid, and every generated file carries that banner.

B82b2 adds the refusals (submit, release, supplier messages) and the exclusions (reports,
cost history, other people's notifications); AI follows the 5.5 gate as on any bid.

Build choices, each TODO(design):
- 1A's sample bids are "Appendix A (WT-1 to WT-3)"; Appendix A is not among this block's
  design sections, so SAMPLES are three synthetic SAMPLE bids (one per funding source kind:
  Commercial, State and local, Federal) holding bid basics and routing only; a later block
  replaces them with WT-1 to WT-3 and their contents.
- 11.2a names no bid number, due date, business unit or time zone for a practice bid:
  PRACTICE-<person>-<nnn>, due 30 days after it is started, the first active business unit
  (as the AI evaluation kit, B69b2), time zone UTC (settings TIME_ZONE).
- The samples are construction bids, so a practice bid needs the construction work type on
  (1A: a work type that is off hides its templates).
- Uploaded files are kept byte for byte (4C); the Documents page marks them PRACTICE through
  the page banner, not inside the file.
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta

from django.db import transaction
from django.http import HttpRequest, HttpResponse
from django.utils import timezone
from django.utils.html import escape

from app.core.companysettings import business_units
from app.core.models import User
from app.estimating.bids import start_practice_bid
from app.estimating.contracts import (
    BidRole,
    BidStart,
    BidStartRefused,
    FundingSource,
    ProcurementPhase,
    RoutingAnswers,
)
from app.estimating.models import Bid
from app.estimating.rawdata import PRACTICE
from app.estimating.snapshots import take_snapshots

DUE_DAYS = 30
TIME_ZONE = "UTC"
BANNER_WORDS = (
    "this is a practice bid with SAMPLE data. It cannot be submitted, "
    "released or used to send supplier messages, and it is left out of reports, cost "
    "history and other people's notifications."
)
_BODY = re.compile(rb"<body[^>]*>", re.IGNORECASE)


class PracticeRefused(Exception):
    """A practice bid could not be started (unknown sample, no business unit, work type off)."""


@dataclass(frozen=True)
class SampleBid:
    key: str
    name: str
    funding: FundingSource
    phase: ProcurementPhase
    about: str


SAMPLES: tuple[SampleBid, ...] = (
    SampleBid(
        "SAMPLE-1",
        "SAMPLE commercial piping bid",
        FundingSource.PRIVATE,
        ProcurementPhase.RFQ,
        "A privately funded request for quotation (bid type Commercial).",
    ),
    SampleBid(
        "SAMPLE-2",
        "SAMPLE state and local sealed bid",
        FundingSource.STATE_LOCAL,
        ProcurementPhase.SEALED_BID,
        "A state- or locally funded sealed bid (bid type State and local).",
    ),
    SampleBid(
        "SAMPLE-3",
        "SAMPLE federal proposal",
        FundingSource.DIRECT_FEDERAL,
        ProcurementPhase.RFP,
        "A directly federally funded request for proposal (bid type Federal).",
    ),
)


def sample(key: str) -> SampleBid:
    for found in SAMPLES:
        if found.key == key:
            return found
    raise PracticeRefused(f"{key or 'That'} is not one of the SAMPLE bids")


def practice_bids(user: User) -> list[Bid]:
    """The person's own practice bids, newest first."""
    return list(Bid.objects.filter(is_practice=True, created_by=user).order_by("-created_at"))


def _bid_no(user: User) -> str:
    n = Bid.objects.filter(is_practice=True, created_by=user).count() + 1
    while Bid.objects.filter(bid_no=f"PRACTICE-{user.pk}-{n:03d}").exists():
        n += 1
    return f"PRACTICE-{user.pk}-{n:03d}"


def start(user: User, key: str, now: datetime | None = None) -> Bid:
    """Start a practice bid from one SAMPLE bid. Raises PracticeRefused."""
    chosen = sample(key)
    units = business_units()
    if not units:
        raise PracticeRefused("Add a business unit in company settings before practising")
    bid_no = _bid_no(user)
    request = BidStart(
        bid_no=bid_no,
        project_id=bid_no,
        name=f"{PRACTICE} {chosen.name}",
        location="SAMPLE",
        owner_agency="SAMPLE",
        business_unit=units[0].unit_id,
        role=BidRole.PRIME,
        procurement_phase=chosen.phase,
        due_utc=(now or timezone.now()) + timedelta(days=DUE_DAYS),
        due_tz=TIME_ZONE,
        routing=RoutingAnswers(
            funding_source=chosen.funding, defense_buyer=False, dfars_clauses=False
        ),
    )
    try:
        with transaction.atomic():  # as parties.start_parties: the bid and its snapshots
            bid = Bid.objects.get(bid_id=start_practice_bid(request, by=str(user.pk)))
            take_snapshots(bid, by=user)
    except BidStartRefused as refused:
        raise PracticeRefused(str(refused)) from refused
    return bid


def _named_bid(request: HttpRequest) -> str:
    match = getattr(request, "resolver_match", None)
    kwargs = {} if match is None else match.kwargs
    ref = kwargs.get("bid_id") or kwargs.get("bid_ref")
    try:
        return str(uuid.UUID(str(ref)))
    except ValueError:
        return ""


def is_practice_page(request: HttpRequest) -> bool:
    ref = _named_bid(request)
    return bool(ref) and Bid.objects.filter(bid_id=ref, is_practice=True).exists()


class PracticeBannerMiddleware:
    """11.2a "marked PRACTICE on every page": the banner is put first in the body of every
    HTML response for a URL naming a practice bid. Other responses pass unchanged."""

    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        response = self.get_response(request)
        html = response.get("Content-Type", "").startswith("text/html")
        if response.streaming or not html or not is_practice_page(request):
            return response
        mark = (
            f'<p role="note" id="practice-banner" class="practice-banner">'
            f"<strong>{escape(PRACTICE)}</strong>: {escape(BANNER_WORDS)}</p>"
        ).encode()
        body = response.content
        found = _BODY.search(body)
        at = found.end() if found else 0
        response.content = body[:at] + mark + body[at:]
        if response.has_header("Content-Length"):
            response["Content-Length"] = str(len(response.content))
        return response
