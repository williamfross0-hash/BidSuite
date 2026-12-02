"""Gate G-10 "Company default changed mid-bid": the Bid Manager's logged "refresh from
company settings" (design 4D.2 2, 4D.3 "Bid labor rates", 4D.5 G-10, 4D.6, 7.3; block B57b;
AT-C10).

A company change never reaches a bid under way by itself (the bid reads only its own
snapshot rows, 4D.6). On refresh the latest version's CompanyDefault rows are read again:
the bid rate table (only rows that still carry the company value take the new value;
bid-changed rows keep theirs), the copied threshold tiers, and every CompanyDefault
bid_capture_value row (UserEntered and other overrides are kept). The refresh is written
under an audit context (change-log rows with person and reason), and when a price input
changed it records a 7.3 change that re-opens the affected approvals.

TODO(design): 7.3's reopen table has no "company settings refresh" row. A refresh that
changes a price input (labor rates, threshold tiers, markup bases, ROM settings) is recorded
as "Any change to the approved price" (steps 6 and 7, Pricing Approver approval cleared);
other snapshot rows are refreshed and change-logged without reopening steps.
TODO(design): tiers are rows that are never deleted: when the company table now has fewer
tiers than the bid's copy, the tier part is not refreshed and the result says so. The size
standard regulatory_check (B17c2b) is not refreshed (4D.4 D owns regulatory checks).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Any

from django.db import transaction
from django.utils import timezone

from app.core import thresholds
from app.core.audit import audit_context
from app.core.models import ThresholdTier, User
from app.estimating import evaluation, steps
from app.estimating.acceptance import TestResult
from app.estimating.bidrates import pending_rates, refresh_rates
from app.estimating.capture import latest_version
from app.estimating.models import (
    TIER_SOURCE,
    Bid,
    BidCaptureValue,
    BidThresholdTier,
    BidVersion,
    ChangeEvent,
    ChangeTrigger,
)
from app.estimating.snapshots import READERS
from app.estimating.tieroverride import is_bid_manager
from app.estimating.typedsnapshots import _stamped
from app.rules.tracked import Tracked

GATE_ID = "G-10"
REASON = "Refresh from company settings (4D.2 2, G-10)"
COMPANY_DEFAULT = "CompanyDefault"
PRICE_KEYS = frozenset({"company_markup_bases", "company_rom_settings"})


class RefreshRefused(ValueError):
    """A refresh the 4D.2 rules refuse."""


@dataclass
class RefreshResult:
    """What a refresh changed, kept and could not refresh; change = the 7.3 record."""

    updated: list[str] = field(default_factory=list)
    kept: list[str] = field(default_factory=list)
    not_refreshed: list[str] = field(default_factory=list)
    change: ChangeEvent | None = None


# --- threshold tiers ---


def _key(t: Tracked) -> tuple[Any, str]:
    return (t.value, t.marker.value)


def _company_tiers(bid: Bid) -> tuple[list[ThresholdTier], date | None]:
    found = thresholds.current_set(bid.business_unit_id)
    if found is None or found.effective_from is None:
        return [], None
    return list(found.tiers.order_by("tier_no")), timezone.localdate(found.effective_from)


def _tier_differs(row: BidThresholdTier, tier: ThresholdTier) -> bool:
    lower, upper = thresholds.bounds(tier)
    mine = (_key(getattr(row, "lower_amount")), _key(getattr(row, "upper_amount")))  # noqa: B009
    return row.approver_designation != tier.approver_designation or mine != (
        _key(lower),
        _key(upper),
    )


def _tiers_pending(bid: Bid, version: BidVersion) -> str:
    company, _ = _company_tiers(bid)
    rows = list(version.threshold_tiers.order_by("tier_no"))
    if not company:
        return ""
    if len(company) != len(rows) or any(
        _tier_differs(r, t) for r, t in zip(rows, company, strict=True)
    ):
        return "Approval threshold tiers: company table changed"
    return ""


def _refresh_tiers(bid: Bid, version: BidVersion, by: User, result: RefreshResult) -> bool:
    company, as_of = _company_tiers(bid)
    if not company or as_of is None:
        if version.threshold_tiers.exists():
            result.kept.append("Approval threshold tiers: no approved company tiers now; kept")
        return False
    rows = {r.tier_no: r for r in version.threshold_tiers.all()}
    if len(company) < len(rows):
        result.not_refreshed.append(
            "Approval threshold tiers: the company table now has fewer tiers than the bid's "
            "copy (bid rows are never deleted); record a threshold override instead"
        )
        return False
    changed = False
    for tier in company:
        row = rows.get(tier.tier_no)
        if row is not None and not _tier_differs(row, tier):
            continue
        if row is None:
            row = BidThresholdTier(bid=bid, version=version, tier_no=tier.tier_no, created_by=by)
        lower, upper = thresholds.bounds(tier)
        row.approver_designation, row.updated_by = tier.approver_designation, by
        setattr(row, "lower_amount", _stamped(lower, TIER_SOURCE, as_of))  # noqa: B010
        setattr(row, "upper_amount", _stamped(upper, TIER_SOURCE, as_of))  # noqa: B010
        row.save(force_insert=tier.tier_no not in rows)
        changed = True
    if changed:
        result.updated.append("Approval threshold tiers: company table taken")
    return changed


# --- untyped snapshot rows (B17c2a READERS) ---


def _capture_changes(
    bid: Bid, version: BidVersion, day: date
) -> list[tuple[str, BidCaptureValue | None, dict[str, Any]]]:
    rows = {r.field_id: r for r in version.capture_values.all()}
    found = []
    for key, read in READERS.items():
        snap = read(bid, day)
        new = {
            "value_json": snap.value | {"text": snap.text},
            "marker": snap.marker.value,
            "source_ref": snap.source,
            "as_of": snap.as_of,
        }
        row = rows.get(key)
        if row is not None and row.provenance != COMPANY_DEFAULT:
            continue
        if row is None or any(getattr(row, k) != v for k, v in new.items()):
            found.append((key, row, new))
    return found


def _refresh_capture(
    bid: Bid, version: BidVersion, by: User, day: date, result: RefreshResult
) -> bool:
    price = False
    for key, row, new in _capture_changes(bid, version, day):
        if row is None:
            row = BidCaptureValue(bid=bid, version=version, field_id=key, created_by=by)
            row.provenance = COMPANY_DEFAULT
        for name, value in new.items():
            setattr(row, name, value)
        row.updated_by = by
        row.save()
        result.updated.append(f"{key}: company value taken")
        price = price or key in PRICE_KEYS
    for row in version.capture_values.exclude(provenance=COMPANY_DEFAULT):
        if row.field_id in READERS:
            result.kept.append(f"{row.field_id}: entered on the bid ({row.provenance}); kept")
    return price


# --- the refresh ---


def refresh_from_company(bid: Bid, *, by: User) -> RefreshResult:
    """The Bid Manager's "refresh from company settings" on the latest version."""
    if not is_bid_manager(bid, by):
        raise RefreshRefused("only the bid's Bid Manager refreshes from company settings")
    version = latest_version(bid)
    if version is None:
        raise RefreshRefused("the bid has no version")
    day = timezone.localdate()
    result = RefreshResult()
    with transaction.atomic(), audit_context(person=str(by.pk), source="user", reason=REASON):
        updated, kept = refresh_rates(bid, by=by, day=day)
        result.updated += [f"Labor rate {u.key}: {u.what}" for u in updated]
        result.kept += [f"Labor rate {k.key}: {k.what}" for k in kept]
        price = bool(updated)
        price = _refresh_tiers(bid, version, by, result) or price
        price = _refresh_capture(bid, version, by, day, result) or price
        if price:
            detail = f"{REASON}: " + "; ".join(result.updated)
            result.change = steps.record_change(
                bid.bid_id, ChangeTrigger.PRICE_CHANGE, by=str(by.pk), detail=detail
            )
    return result


def pending(bid: Bid) -> list[str]:
    """Company changes the bid has not taken (read for the refresh page only; the bid
    itself never reads the company tables live, 4D.6)."""
    version = latest_version(bid)
    if version is None:
        return []
    day = timezone.localdate()
    found = pending_rates(bid, day)
    tiers = _tiers_pending(bid, version)
    found += [tiers] if tiers else []
    found += [f"{key}: company value changed" for key, _, _ in _capture_changes(bid, version, day)]
    return found


def _g10(bid: Bid) -> TestResult:
    """No silent change (4D.5 G-10): company changes reach the bid only through refresh,
    so the gate holds by construction; pending() lists what a refresh would take."""
    return TestResult.passed()


def load() -> None:
    evaluation.register(
        evaluation.Kind.GATE,
        GATE_ID,
        _g10,
        name="Company default changed mid-bid",
        holds=False,
        owner="Bid Manager",
    )
