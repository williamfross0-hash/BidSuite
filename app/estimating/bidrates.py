"""Bid-side labor rate changes (design 4D.3 "Bid labor rates", block B57b; AT-C14).

A bid starts with its own rate table copied from the company rate card (B17c2b BidRate,
source "Company rate card", the company value kept beside each bid value). A User with edit
rights on step 6 changes any rate on the bid: the new value, who (updated_by and the change
log), the date and a reason or source are recorded, and the row's source becomes "Bid rate".
A change never alters the company rate card or any other bid. Refresh (G-10, refresh.py)
updates only rows that still carry the company value; a reset puts the company value back.

TODO(design): 4D.3 "A User with edit rights on step 6": the bid team (as B20a). Whether a
rate change by itself reopens steps is not stated (only refresh "clears the affected
approvals"): it does not. PD-10 (bid rate below the governing wage decision) needs 7.4d
wage_decision: not built. Recomputing saved T5 lines after a rate change: not stated.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date

from django.db import transaction
from django.utils import timezone

from app.core.audit import audit_context
from app.core.models import User
from app.core.ratecards import CompanyRate, rates_in_effect
from app.estimating.capture import latest_version as _latest
from app.estimating.grids import team_people
from app.estimating.models import RATE_SOURCE, Bid, BidRate
from app.estimating.typedsnapshots import LABOR
from app.rules.tracked import Tracked

BID_RATE = "Bid rate"  # 4D.3: "the row's source becomes 'Bid rate'"
PARTS = ("base_rate", "fringe", "burden_pct")


class RateRefused(ValueError):
    """A bid rate change or reset the 4D.3 rules refuse."""


@dataclass(frozen=True)
class RateUpdate:
    """One row a refresh changed (or kept), for the refresh result."""

    key: str
    what: str


def _get(row: BidRate, name: str) -> Tracked:
    value: Tracked = getattr(row, name)  # TrackedField property
    return value


def _same(a: Tracked, b: Tracked) -> bool:
    return a.value == b.value and a.marker == b.marker


def changed(row: BidRate) -> bool:
    """The row no longer carries the company value (4D.3)."""
    return not all(_same(_get(row, n), _get(row, f"company_{n}")) for n in PARTS)


def _row(bid: Bid, key: str) -> BidRate:
    version = _latest(bid)
    row = None if version is None else version.rates.filter(key=key).first()
    if row is None:
        raise RateRefused(f"the bid has no labor rate {key!r}")
    return row


def _check(name: str, value: Tracked) -> None:
    if value.value is not None and value.value < 0:
        raise RateRefused(f"{name}: a rate cannot be negative")
    if name == "burden_pct" and value.value is not None and value.value > 1:
        raise RateRefused("burden %: enter a fraction from 0 to 1 (100 % = 1)")


def change_rate(
    bid: Bid,
    key: str,
    *,
    by: User,
    reason: str,
    base_rate: Tracked | None = None,
    fringe: Tracked | None = None,
    burden_pct: Tracked | None = None,
) -> BidRate:
    """Change one bid rate row (latest version). reason: the reason or source, for example
    the governing wage decision, a project labor agreement or a negotiated crew rate."""
    reason = reason.strip()
    if not reason:
        raise RateRefused("give a reason or source for the bid rate")
    if by.pk not in {u.pk for u in team_people(bid)}:
        raise RateRefused("only the bid team changes the bid's labor rates")
    given = {"base_rate": base_rate, "fringe": fringe, "burden_pct": burden_pct}
    if all(v is None for v in given.values()):
        raise RateRefused("enter at least one new value")
    today = timezone.localdate()
    with transaction.atomic(), audit_context(person=str(by.pk), source="user", reason=reason):
        row = _row(bid, key)
        for name, value in given.items():
            if value is None:
                continue
            _check(name, value)
            setattr(row, name, replace(value, source_ref=f"{BID_RATE}: {reason}", as_of=today))
        row.source = BID_RATE if changed(row) else RATE_SOURCE
        row.updated_by = by
        row.save()
    return row


def reset_rate(bid: Bid, key: str, *, by: User) -> BidRate:
    """Put the company value back on a changed row (4D.3 "unless a user resets them")."""
    if by.pk not in {u.pk for u in team_people(bid)}:
        raise RateRefused("only the bid team resets the bid's labor rates")
    why = "Reset to the company value"
    with transaction.atomic(), audit_context(person=str(by.pk), source="user", reason=why):
        row = _row(bid, key)
        for name in PARTS:
            setattr(row, name, _get(row, f"company_{name}"))
        row.source = RATE_SOURCE
        row.updated_by = by
        row.save()
    return row


def changed_rates(bid: Bid) -> list[BidRate]:
    """Rows carrying a bid value, for the second review (7.3b) and the price-approval
    summary (4D.3 "Changed rates are listed")."""
    version = _latest(bid)
    rows = [] if version is None else list(version.rates.order_by("key"))
    return [r for r in rows if changed(r)]


def _company(row: BidRate, rate: CompanyRate) -> None:
    for name in PARTS:
        new: Tracked = getattr(rate, name)
        source, as_of = new.source_ref or RATE_SOURCE, new.as_of or rate.as_of
        copied = replace(new, source_ref=source, as_of=as_of)
        setattr(row, f"company_{name}", copied)
    row.card_name, row.card_id, row.as_of = rate.card_name, rate.card_id, rate.as_of


def _differs(row: BidRate, rate: CompanyRate) -> bool:
    return row.card_id != rate.card_id or not all(
        _same(_get(row, f"company_{n}"), getattr(rate, n)) for n in PARTS
    )


def refresh_rates(bid: Bid, *, by: User, day: date) -> tuple[list[RateUpdate], list[RateUpdate]]:
    """G-10 refresh of the latest version's rate rows (called inside refresh's
    transaction). Returns (updated, kept): rows that took the company value, and rows that
    keep a bid value or are no longer on the company card.

    TODO(design): a classification no longer on the company card in effect: the row keeps
    its values and is reported (rows are never deleted; 4D.3 does not say).
    """
    version = _latest(bid)
    if version is None:
        return [], []
    current = {r.key: r for r in rates_in_effect(bid.business_unit_id, day, LABOR)}
    updated: list[RateUpdate] = []
    kept: list[RateUpdate] = []
    rows = {r.key: r for r in version.rates.all()}
    for key, row in sorted(rows.items()):
        rate = current.get(key)
        if rate is None:
            kept.append(RateUpdate(key, "not on the company rate card in effect: kept"))
            continue
        if changed(row):
            if _differs(row, rate):
                _company(row, rate)
                row.updated_by = by
                row.save()
            kept.append(RateUpdate(key, "bid rate kept; company value beside it updated"))
            continue
        if _differs(row, rate):
            _company(row, rate)
            for name in PARTS:
                setattr(row, name, _get(row, f"company_{name}"))
            row.source, row.updated_by = RATE_SOURCE, by
            row.save()
            updated.append(RateUpdate(key, "company value taken"))
    for key, rate in sorted(current.items()):
        if key in rows:
            continue
        row = BidRate(bid=bid, version=version, kind=LABOR, key=key, unit=rate.unit,
                      source=RATE_SOURCE, created_by=by)  # fmt: skip
        _company(row, rate)
        for name in PARTS:
            setattr(row, name, _get(row, f"company_{name}"))
        row.save(force_insert=True)
        updated.append(RateUpdate(key, "added from the company rate card"))
    return updated, kept


def pending_rates(bid: Bid, day: date) -> list[str]:
    """Company rate changes the bid has not taken yet (read live, for the refresh page;
    never used to change the bid: 4D.6)."""
    version = _latest(bid)
    rows = {} if version is None else {r.key: r for r in version.rates.all()}
    found = []
    for rate in rates_in_effect(bid.business_unit_id, day, LABOR):
        row = rows.get(rate.key)
        if row is None:
            found.append(f"Labor rate {rate.key}: new on the company rate card")
        elif _differs(row, rate):
            found.append(f"Labor rate {rate.key}: company rate card changed ({rate.card_name})")
    return found
