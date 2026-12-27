"""The bid's Forms page (design 7.10, 11.2a; block B31c).

/bids/<uuid>/forms/: the bid team enters the SF 1442 offer data (B31b set_offer_data),
imports an SF 30 from a current bid file or acknowledges a hand-recorded addendum (B31a),
and fills SF 1442, SF 24 and each imported SF 30's 15A (B31b). Each fill is stored as a bid
file (fills.store_fill); the page lists its blank fields with their bid fields before the
download link (7.10 form fill review). Signed-out people go to sign-in and people off the
bid team get 403 (estimating _open_bid); a refused action answers 400 with its message.
On a bid that is not Federal or Defense the three forms are shown under "Not applicable to
this bid" (11.2a) and every action is refused by the services.
B81b (7.10 form fill review, AT-F3): each blank field shows Warning or Not applicable with
its reason; action=na (fill_id, pdf_field, na_reason) marks one blank Not applicable.
"""

import re
import uuid
from datetime import date
from decimal import Decimal

from django.http import HttpRequest, HttpResponse
from django.shortcuts import render
from django.views.decorators.http import require_http_methods

from app.core.models import BidFile, User
from app.estimating import addendumdocs
from app.estimating.contracts import BidType
from app.estimating.models import Bid
from app.estimating.pages import _open_bid
from app.forms.contracts import FormRefused
from app.forms.fill import SF18, SF24, SF30, SF1442, SF1449
from app.forms.fills import latest_fills, store_fill
from app.forms.mapper import published
from app.forms.models import AmendmentAck, FormFill, OfferData
from app.forms.offer import set_offer_data
from app.forms.review import mark_not_applicable, review
from app.forms.sf30 import SF30_BID_TYPES, acknowledge, import_sf30, unacknowledged
from app.rules.contracts import Marker
from app.rules.tracked import Tracked, TrackedDate

FORMS = {
    SF1442.form_id: "Offer form (SF 1442)",
    SF24.form_id: "Bid bond (SF 24)",
    SF30.form_id: "Amendment acknowledgment (SF 30 item 15A)",
    SF18.form_id: "Request for quotations (SF 18)",
    SF1449.form_id: "Commercial products and services offer (SF 1449)",
}
UNKNOWN = "not entered on the Forms page"


def _day(text: str, label: str) -> date | None:
    if not text.strip():
        return None
    try:
        return date.fromisoformat(text.strip())
    except ValueError:
        raise FormRefused(
            f"{label} must be a date (YYYY-MM-DD), or left empty for Unknown"
        ) from None


def _offer(bid: Bid, user: User, post: dict[str, str]) -> str:
    text = post.get("acceptance_days", "").strip()
    if text and not re.fullmatch(r"-?[0-9]{1,6}(\.[0-9]{1,4})?", text):
        raise FormRefused(
            "Acceptance period must be a whole number of calendar days, or left empty for Unknown"
        )
    days = Tracked(Decimal(text), Marker.NONE) if text else Tracked.unknown(UNKNOWN)
    on = _day(post.get("offer_date", ""), "Offer date")
    offered = TrackedDate(on, Marker.NONE) if on else TrackedDate.unknown(UNKNOWN)
    set_offer_data(bid, days, offered, post.get("signer_title", ""), by=user)
    return "Offer data saved."


def _act(bid: Bid, user: User, post: dict[str, str]) -> tuple[str, FormFill | None]:
    action = post.get("action", "")
    if action == "offer":
        return _offer(bid, user, post), None
    if action == "import":
        change = import_sf30(bid, post.get("file_id", ""), by=user)
        return f"SF 30 imported: {change.ack.amendment_no} recorded as an addendum.", None
    if action == "acknowledge":
        chosen = post.get("change_id", "")
        open_one = next((c for c in unacknowledged(bid) if str(c.change_id) == chosen), None)
        if open_one is None:
            raise FormRefused("choose an addendum that is not acknowledged yet")
        on = _day(post.get("amendment_date", ""), "Amendment date")
        acknowledge(open_one, post.get("amendment_no", "").strip(), on, by=user)
        return "Addendum acknowledged.", None
    if action == "fill":
        chosen = post.get("ack", "")
        acks = AmendmentAck.objects.filter(bid=bid)
        ack = next((a for a in acks if chosen and str(a.change_id) == chosen), None)
        made = store_fill(bid, post.get("form", ""), by=user, ack=ack)
        return f"Filled and saved as {made.file.name} (revision {made.file.revision}).", made
    if action == "na":  # B81b, 7.10: a blank field marked Not applicable with a reason
        fill_id = post.get("fill_id", "")
        if not fill_id.isdigit():
            raise FormRefused("choose a blank field of a filled form")
        mark_not_applicable(
            bid, int(fill_id), post.get("pdf_field", ""), post.get("na_reason", ""), by=user
        )
        return "Blank field marked Not applicable.", None
    raise FormRefused("unknown action")


@require_http_methods(["GET", "POST"])
def forms_page(request: HttpRequest, bid_id: uuid.UUID) -> HttpResponse:
    opened = _open_bid(request, bid_id)
    if isinstance(opened, HttpResponse):
        return opened
    user, bid = opened
    errors: tuple[str, ...] = ()
    done, made, status = "", None, 200
    if request.method == "POST":
        try:
            done, made = _act(bid, user, {k: str(v) for k, v in request.POST.items()})
        except FormRefused as exc:
            errors, status = (str(exc),), 400
    applies = bid.bid_type in SF30_BID_TYPES
    acks = list(AmendmentAck.objects.filter(bid=bid).order_by("created_at", "amendment_no"))
    customer = published()  # B32b: published customer forms (4C form mapper), any bid type
    reviewed = review(bid)  # B81b: the blank fields with their status
    labels = FORMS | {m.form_id: f"{m.title} ({m.form_no})" for m in customer}
    context = {
        "bid": bid,
        "applies": applies,
        "bid_type": BidType(bid.bid_type).label(),
        "forms": FORMS,
        "offer": OfferData.objects.filter(bid=bid).first(),
        "acks": acks,
        "sf30_acks": [a for a in acks if a.sf30_file_id],
        "unacknowledged": unacknowledged(bid),
        "unrecorded": addendumdocs.unrecorded(bid),
        "files": BidFile.objects.filter(bid_ref=str(bid.bid_id), superseded=False).order_by("name"),
        "customer": customer,
        "fills": [
            (f, labels.get(f.form_id, f.form_id), [r for r in reviewed if r.fill == f])
            for f in latest_fills(bid)
        ],
        "done": done,
        "made": made,
        "errors": errors,
    }
    return render(request, "forms/forms.html", context, status=status)
