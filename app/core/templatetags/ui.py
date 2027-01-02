"""Template helpers of the visual system (block B83c; design 11.2a "Status in words first",
"Visual system", 11.2 and 11.6 markers).

- marker: the class an Unknown or Not verified cell carries (amber / dotted outline). The
  class only adds colour: the cell's own text still reads "Unknown" or "Not verified", so a
  marker is never shown by colour alone (11.6).
- status_badge: a status as icon, word and colour together, the official name in small type
  beside the words (11.2a). The icon is hidden from screen readers; the words carry it.

TODO(design): 11.2a names no icons: a warning sign for statuses that stop work (HOLD, NOT
AWARDED, FAIL, Failed), a tick for those that let it go on (READY, AWARDED, PASS, Done) and a
dot for the rest.
"""

from __future__ import annotations

import re
from decimal import Decimal

from django import template
from django.utils.html import format_html
from django.utils.safestring import SafeString

from app.core.models import User
from app.rules.tracked import Tracked

register = template.Library()

UNKNOWN, NOT_VERIFIED = "Unknown", "Not verified"
STOP = frozenset({"HOLD", "NOT AWARDED", "FAIL", "FAILED", "REFUSED"})
GO = frozenset({"READY FOR AUTHORIZED SUBMISSION", "READY", "AWARDED", "PASS", "DONE"})
ICONS = {"stop": "⚠", "go": "✓", "neutral": "●"}  # ⚠ ✓ ●


@register.filter
def marker(text: object) -> str:
    """ "marker-unknown", "marker-nv" or "" for a cell's shown text."""
    shown = str(text)
    if shown.startswith(UNKNOWN):
        return "marker-unknown"
    if NOT_VERIFIED in shown:
        return "marker-nv"
    return ""


def dollars(value: Decimal) -> str:
    """$250,000.00: thousands separators, two decimals or every stored digit when there are
    more (BS-004). Shown only: records and exports keep the plain number."""
    whole, _, places = f"{value.normalize():,f}".partition(".")
    return f"${whole}.{places.ljust(2, '0')}"


@register.filter
def person(value: object) -> str:
    """{{ v.changed_by|person }}: the name of the account a record keeps by its number
    (BS-002); the number itself when there is no such account."""
    text = str(value or "")
    found = User.objects.filter(pk=int(text)).first() if text.isdecimal() else None
    return text if found is None else found.get_full_name() or found.get_username()


@register.filter
def money(value: object) -> str:
    """{{ amount|money }}: dollars(), or "Unknown" when there is no value."""
    return dollars(value) if isinstance(value, Decimal) else UNKNOWN


@register.filter
def number(value: object) -> str:
    """{{ quantity|number }}: 1234.5000 as 1,234.5; every digit that counts is kept."""
    return f"{value.normalize():,f}" if isinstance(value, Decimal) else UNKNOWN


@register.filter
def plain(value: object) -> str:
    """{{ tier.lower|plain }}: a plain amount as dollars ($250,000.00); words stay as they are
    (BS-125). Shown only."""
    if isinstance(value, Tracked) and value.value is not None:
        value = value.value
    text = str(value)
    return dollars(Decimal(text)) if re.fullmatch(r"\d+(\.\d+)?", text) else text


@register.filter
def tracked(value: object) -> str:
    """{{ line.quantity|tracked }}: a Tracked value in words (BS-102): the number, its marker,
    or both; "" when nothing is recorded."""
    if not isinstance(value, Tracked):
        return "" if value is None else str(value)
    shown = "" if value.value is None else f"{value.value.normalize():,f}"
    words = value.marker.value
    return f"{shown} ({words})" if shown and words else shown or words


@register.filter
def folded(text: object) -> SafeString:
    """{{ hold.clears|folded }}: the first three points, the rest under "and 40 more", so a hold
    on many items is not a page of text (BS-127). Nothing is left out."""
    points = str(text).split("; ")
    if len(points) <= 4:
        return format_html("{}", text)
    return format_html(
        "{}<details><summary>and {} more</summary>{}</details>",
        "; ".join(points[:3]),
        len(points) - 3,
        "; ".join(points[3:]),
    )


def tone(official: str) -> str:
    """stop, go or neutral for an official status name."""
    name = official.strip().upper()
    return "stop" if name in STOP else "go" if name in GO else "neutral"


@register.simple_tag
def status_badge(words: object, official: object) -> SafeString:
    """<span class="status status-<tone>"><icon> <strong>words</strong> <small>OFFICIAL</small>."""
    kind = tone(str(official))
    return format_html(
        '<span class="status status-{}"><span class="status-icon" aria-hidden="true">{}</span>'
        " <strong>{}</strong> <small>{}</small></span>",
        kind,
        ICONS[kind],
        words,
        official,
    )


@register.simple_tag
def print_rules() -> SafeString:
    """CSS shared by the PDF print layouts (release record, reports, outputs; 11.2a): a data
    table (class data) shares the page width among its columns and long words wrap inside
    their cell, so no column runs off the page; markers keep the Light palette's amber and
    dotted outline beside their words."""
    from app.core.theme import PALETTES  # the one palette (print is always Light)

    light = PALETTES["Light"]
    return SafeString(
        "table.data { table-layout: fixed; } th, td { overflow-wrap: break-word; }"
        " tr { break-inside: avoid; }"
        f" .marker-unknown {{ background: {light['unknown-bg']}; color: {light['unknown-text']}; }}"
        f" .marker-nv {{ border: 1.5pt dotted {light['nv']}; }}"
    )
