"""Template helper of the guided pages (blocks B126, B127): where a hold reason is cleared."""

from __future__ import annotations

from django import template

from app.estimating import guide
from app.estimating.bidfiles import _bid
from app.estimating.evaluation import HoldReason
from app.estimating.missing import MissingEntry
from app.estimating.models import Bid
from app.estimating.navigation import HoldPlace
from app.estimating.navigation import hold_place as place_of

register = template.Library()


@register.simple_tag
def hold_place(bid: Bid, hold: HoldReason) -> HoldPlace:
    """{% hold_place bid h as place %}: the page that clears the hold (bsbugs BS-013)."""
    return place_of(bid, hold)


@register.simple_tag
def input_page(bid: Bid, entry: MissingEntry) -> str:
    """{% input_page bid m as page %}: the page that takes a missing input, or "" (B129)."""
    return guide.input_page(bid, entry)


@register.simple_tag
def bid_named(bid_ref: str) -> Bid | None:
    """{% bid_named bid_ref as bid %}: the bid of a page that knows only its reference
    (BS-013: Documents and Upload named the bid by its UUID)."""
    return _bid(bid_ref)
