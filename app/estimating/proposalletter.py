"""The bid proposal letter (block B153; bsbugs BS-082; design 7.9, 7.10 LT06, 7.4f F-6, 5.1).

A PDF to the customer for any construction bid: price by bid line and in total, how long the
price holds, the addenda acknowledged, and the disclosed qualifications, clarifications,
assumptions, substitutions and exclusions. It follows the blanks of the library's SAMPLE
template LT06 and has no legal wording of its own. No cost, markup, item ID or internal reason
is shown, and the signature is left blank for the Authorized Official (7.10).

The letter goes to the owner; on a subcontract bid with one prime it goes to that prime. With
several primes the addressee is left blank, so one prime's name never reaches another, and a
qualification made for one prime refuses the letter (use that prime's scope letter).

It says DRAFT for the same reasons as the priced bid schedule, and while an addendum is not
acknowledged or the validity period is not confirmed.

TODO(design): 7.9 names no proposal letter for construction bids and LT06 is offered only as a
blank Word file (owner request 2026-12-28 to add what a small shop needs). The contents are the
LT06 blanks the bid holds; the lead time is not held and is not shown.
"""

from typing import Any

from django.template.loader import render_to_string

from app.core.contracts import Designation
from app.core.pdflock import html_to_pdf
from app.estimating import outputs, priceschedule, reconcile, releaseterms
from app.estimating.models import (
    QUALIFICATION_KINDS,
    Bid,
    BidPrime,
    BidTeamMember,
    Exclusion,
    Qualification,
)

KIND = "proposal-letter"
PLURAL = {"Qualification": "Qualifications", "Clarification": "Clarifications",
          "Assumption": "Assumptions", "Substitution": "Substitutions"}  # fmt: skip


def _addressee(bid: Bid, primes: list[BidPrime]) -> str:
    if not primes:
        return bid.owner_agency
    return primes[0].prime_name if len(primes) == 1 else ""


def _terms(ctx: outputs.Context, primes: list[BidPrime]) -> list[tuple[str, list[str]]]:
    """The disclosed qualifications by kind, then the disclosed exclusions, as plain text."""
    rows = Qualification.objects.filter(bid=ctx.bid, version=ctx.version, disclosed=True)
    if len(primes) > 1 and rows.filter(bid_prime__isnull=False).exists():
        raise outputs.OutputRefused(
            "A qualification is made for one prime only: use that prime's scope letter, so it is "
            "not sent to the others."
        )
    found = list(rows.order_by("qual_id"))
    groups = [(PLURAL[k], [q.text for q in found if q.kind == k]) for k in QUALIFICATION_KINDS]
    out = Exclusion.objects.filter(bid=ctx.bid, disclosed_in_package=True)
    groups.append(("Exclusions", [e.description for e in out.order_by("exclusion_id")]))
    return [(heading, texts) for heading, texts in groups if texts]


def _signer(bid: Bid) -> tuple[str, str]:
    from app.forms.models import OfferData  # noqa: PLC0415 (forms imports estimating)

    row = BidTeamMember.objects.filter(
        bid=bid, designation=Designation.AUTHORIZED_OFFICIAL.value
    ).first()
    offer = OfferData.objects.filter(bid=bid).first()
    return row.user.get_full_name().strip() if row else "", offer.signer_title if offer else ""


def letter_html(ctx: outputs.Context) -> str:
    from app.forms.models import AmendmentAck  # noqa: PLC0415 (forms imports estimating)
    from app.forms.sf30 import unacknowledged  # noqa: PLC0415

    bid = ctx.bid
    lines, groups = priceschedule.priced_groups(bid)
    primes = list(BidPrime.objects.filter(bid=bid).order_by("prime_name"))
    why = priceschedule.drafts(bid, lines)
    if unacknowledged(bid):
        why.append("an addendum is not acknowledged")
    terms = releaseterms.terms(bid)
    days = reconcile.tracked(terms, "bid_validity_days") if terms is not None else None
    if days is None or days.value is None or not days.usable:
        why.append("how long the price holds is not confirmed")
    signer, title = _signer(bid)
    context: dict[str, Any] = {
        "ctx": ctx,
        "groups": groups,
        "why": why,
        "offeror": priceschedule.offeror(bid),
        "letterhead": priceschedule.letterhead(bid),
        "to": _addressee(bid, primes),
        "to_blank": len(primes) > 1,
        "days": "" if days is None or days.value is None else f"{days.value.normalize():f}",
        "acks": AmendmentAck.objects.filter(bid=bid).order_by("change__created_at", "pk"),
        "terms": _terms(ctx, primes),
        "signer": signer,
        "signer_title": title,
    }
    return render_to_string("estimating/proposal_letter_pdf.html", context)


def letter(ctx: outputs.Context) -> bytes:
    return html_to_pdf(letter_html(ctx))


def load() -> None:
    """Called by apps.py: the output on the Outputs page."""
    outputs.WORDS[KIND] = "Proposal letter"
    outputs.FILE_STEM[KIND] = ("Proposal_Letter", "pdf")
    outputs.BUILDERS[KIND] = letter
