"""The bid's Outputs page (design 7.9 Outputs, 4C; block B63b1).

/bids/<uuid>/outputs/: one Generate button per output for the bid's latest version (B63b2:
per-prime outputs take a prime and use its chain; the JV and GMP outputs are shown only on
JV / GMP bids, otherwise in "Not applicable to this bid", 11.2a), and
every output generated so far with its version, date and a link to its Documents-page
download (4C). Creator and team only, as on every bid page; refusals answer 400.
"""

import uuid

from django.http import HttpRequest, HttpResponse
from django.shortcuts import render
from django.views.decorators.http import require_http_methods

from app.estimating import outputs, recordletters
from app.estimating.contracts import BidRole
from app.estimating.models import Bid, BidPrime, Rfi
from app.estimating.outputs import OutputRefused
from app.estimating.pages import _open_bid
from app.estimating.release import latest_version


@require_http_methods(["GET", "POST"])
def outputs_page(request: HttpRequest, bid_id: uuid.UUID) -> HttpResponse:
    opened = _open_bid(request, bid_id)
    if isinstance(opened, HttpResponse):
        return opened
    user, bid = opened
    errors: tuple[str, ...] = ()
    made = None
    status = 200
    primes = list(BidPrime.objects.filter(bid=bid).order_by("prime_name"))
    if request.method == "POST":
        chosen = str(request.POST.get("prime", ""))
        prime = next((p for p in primes if str(p.bid_prime_id) == chosen), None)
        try:
            if request.POST.get("kind") == "rfi-letter":  # B157
                made = recordletters.make_rfi(bid, str(request.POST.get("rfi", "")), by=user)
            else:
                kind = str(request.POST.get("kind", ""))
                made = outputs.generate(bid, kind, by=user, prime=prime)
        except OutputRefused as exc:
            errors, status = (str(exc),), 400
    shown, not_applicable = _applies(bid, bool(primes))
    context = {
        "bid": bid,
        "version": latest_version(bid),
        "kinds": [(k, w) for k, w in outputs.WORDS.items() if k in shown],
        "not_applicable": not_applicable,
        "per_prime": outputs.PER_PRIME,
        "primes": primes,
        "rfis": Rfi.objects.filter(bid=bid).order_by("rfi_id"),
        "words": outputs.WORDS | outputs.RECORD_WORDS,
        "rows": outputs.outputs_for(bid),
        "made": made,
        "errors": errors,
    }
    return render(request, "estimating/outputs.html", context, status=status)


def _applies(bid: Bid, has_primes: bool) -> tuple[set[str], list[tuple[str, str]]]:
    """The outputs that apply to the bid, and the others with the reason (11.2a)."""
    routing = getattr(bid, "routing", None)
    reasons = {
        "jv-split": "" if bid.role == BidRole.JV.value else "Not a JV bid",
        "gmp-breakdown": ""
        if routing is not None and routing.q4_payment.strip() == "GMP"
        else "Payment type (Q4) is not GMP",
    }
    for kind in outputs.PER_PRIME:
        reasons[kind] = "" if has_primes else "The bid has no primes (not a subcontract bid)"
    off = [(outputs.WORDS[k], why) for k, why in reasons.items() if why]
    return {k for k in outputs.WORDS if not reasons.get(k)}, off
