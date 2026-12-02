"""Typed bid-start snapshots (block B17c2b; design 4D.6, 4D.3 "Bid labor rates", 4D.4 A).

4D.6 versioning rule: "Company tables are never referenced live by a bid after bid start,
only through the snapshot rows above." At bid start, against the Initial bid_version:

- the bid unit's approved threshold tiers → bid_threshold_tier (none = "materiality
  Unknown", G-1);
- the Labor rate card rows in effect that day → bid_rate, each with the company value kept
  beside it (none = rates Unknown);
- the size standard for the bid's NAICS code → the bid's own regulatory_check row, only
  when the company row has one (none = Unknown). The size status itself is the
  bid_capture_value row company_size_status (app.estimating.snapshots).

Values are copied with their markers, so Unknown stays Unknown, never zero (5.1, B.3).

TODO(design): 4D.5 G-10 refresh, G-11 copy-forward to a new version, bid-side rate changes
and their reasons (4D.3), PD-10 wage floor, the full AT-C14, G-17 / release check 19 and
what "current" size status means (4D.4 A "recorded and current") are later blocks.
"""

from dataclasses import replace
from datetime import date

from django.utils import timezone

from app.core import ratecards, sizestatus, thresholds
from app.core.models import User
from app.estimating.models import (
    RATE_SOURCE,
    TIER_SOURCE,
    Bid,
    BidRate,
    BidThresholdTier,
    BidVersion,
    RegulatoryCheck,
)
from app.rules.tracked import Tracked

LABOR = "Labor"
SIZE_STANDARD = sizestatus.SUBJECT_TYPE  # "Size standard", as the company row (B15c4b)


def naics_of(bid: Bid) -> str:
    """The bid's NAICS code from its routing ("" = Unknown)."""
    routing = getattr(bid, "routing", None)
    return "" if routing is None else routing.naics_code.strip()


def _stamped(t: Tracked, source: str, as_of: date) -> Tracked:
    """A copied value keeps its value, marker and reason; source and as-of are filled when
    the company value carries none."""
    return replace(t, source_ref=t.source_ref or source, as_of=t.as_of or as_of)


def _tiers(bid: Bid, version: BidVersion, by: User) -> None:
    found = thresholds.current_set(bid.business_unit_id)
    if found is None or found.effective_from is None:
        return  # no approved tiers: the bid shows "materiality Unknown" (G-1)
    as_of = timezone.localdate(found.effective_from)
    for tier in found.tiers.order_by("tier_no"):
        lower, upper = thresholds.bounds(tier)
        row = BidThresholdTier(
            bid=bid,
            version=version,
            tier_no=tier.tier_no,
            approver_designation=tier.approver_designation,
            created_by=by,
        )
        setattr(row, "lower_amount", _stamped(lower, TIER_SOURCE, as_of))  # noqa: B010
        setattr(row, "upper_amount", _stamped(upper, TIER_SOURCE, as_of))  # noqa: B010
        row.save(force_insert=True)


def _rates(bid: Bid, version: BidVersion, by: User, day: date) -> None:
    for r in ratecards.rates_in_effect(bid.business_unit_id, day, LABOR):
        row = BidRate(
            bid=bid,
            version=version,
            kind=LABOR,
            key=r.key,
            unit=r.unit,
            source=RATE_SOURCE,
            card_name=r.card_name,
            card_id=r.card_id,
            as_of=r.as_of,
            created_by=by,
        )
        for name, value in (
            ("base_rate", r.base_rate),
            ("fringe", r.fringe),
            ("burden_pct", r.burden_pct),
        ):
            copied = _stamped(value, RATE_SOURCE, r.as_of)
            setattr(row, name, copied)
            setattr(row, f"company_{name}", copied)
        row.save(force_insert=True)


def company_size_status(bid: Bid, day: date) -> sizestatus.NaicsSizeStatus | None:
    """The company row for the bid's NAICS code; None when the code is blank (Unknown)."""
    code = naics_of(bid)
    return sizestatus.size_status(code, day) if code else None


def _size_standard(bid: Bid, version: BidVersion, by: User, day: date) -> None:
    found = company_size_status(bid, day)
    standard = None if found is None else found.size_standard
    if standard is None:
        return  # no size standard recorded: Unknown
    RegulatoryCheck.objects.create(
        bid=bid,
        version=version,
        subject_type=standard.subject_type,
        citation=standard.citation,
        official_source=standard.official_source or "",
        section=standard.section or "",
        url=standard.url or "",
        applies=str(standard.applies),
        verified_value=standard.verified_value,
        rationale=standard.rationale or "",
        checked_by=standard.checked_by or "",
        checked_date=standard.checked_date,
        created_by=by,
    )


def take_typed(bid: Bid, version: BidVersion, *, by: User, day: date) -> None:
    """Copy tiers, Labor rates and the size standard (inside take_snapshots()'s caller's
    transaction)."""
    _tiers(bid, version, by)
    _rates(bid, version, by, day)
    _size_standard(bid, version, by, day)


# --- reading (the bid's own rows, latest version) ---


def _latest(bid: Bid) -> BidVersion | None:
    return bid.versions.order_by("-seq").first()


def snapshot_tiers(bid: Bid) -> list[BidThresholdTier]:
    """The company tiers copied at bid start (or by a G-10 refresh); [] = Unknown."""
    version = _latest(bid)
    return [] if version is None else list(version.threshold_tiers.order_by("tier_no"))


def bid_tiers(bid: Bid) -> list[BidThresholdTier]:
    """The bid's tiers: the Bid Manager's override (4D.4 A, B57b) while it is not below
    the company snapshot, else the snapshot. [] = "materiality Unknown" (G-1)."""
    from app.estimating import tieroverride

    snapshot = snapshot_tiers(bid)
    override = tieroverride.effective(bid, snapshot) if snapshot else None
    return snapshot if override is None else tieroverride.as_tiers(override)


def bid_rates(bid: Bid) -> list[BidRate]:
    """[] = rates Unknown."""
    version = _latest(bid)
    return [] if version is None else list(version.rates.order_by("key"))


def bid_size_standard(bid: Bid) -> RegulatoryCheck | None:
    """None = size standard Unknown."""
    version = _latest(bid)
    if version is None:
        return None
    return version.regulatory_checks.filter(subject_type=SIZE_STANDARD).first()


# --- page lines ---


def say(t: Tracked, percent: bool = False) -> str:
    """A value in words: the number (with its marker), or the marker alone; never zero for
    Unknown. percent shows a fraction as a percent."""
    if t.value is None:
        return str(t.marker.value)
    shown = (t.value * 100) if percent else t.value
    text = f"{shown.normalize():f}{' %' if percent else ''}"
    return f"{text} ({t.marker.value})" if t.marker.value not in ("", "Known zero") else text


def tier_lines(bid: Bid) -> list[dict[str, str]]:
    lines = []
    for row in bid_tiers(bid):
        lower: Tracked = getattr(row, "lower_amount")  # noqa: B009 (TrackedField property)
        upper: Tracked = getattr(row, "upper_amount")  # noqa: B009
        upper_text = "no upper limit" if upper.marker.value == "Not applicable" else say(upper)
        lines.append(
            {
                "tier_no": str(row.tier_no),
                "lower": say(lower),
                "upper": upper_text,
                "approver": row.approver_designation,
                "source": lower.source_ref or TIER_SOURCE,
                "as_of": lower.as_of.isoformat() if lower.as_of else "Unknown",
            }
        )
    return lines


def rate_lines(bid: Bid) -> list[dict[str, str]]:
    lines = []
    for row in bid_rates(bid):
        lines.append(
            {
                "key": row.key,
                "unit": row.unit or "Unknown",
                "base_rate": say(getattr(row, "base_rate")),  # noqa: B009
                "fringe": say(getattr(row, "fringe")),  # noqa: B009
                "burden_pct": say(getattr(row, "burden_pct"), percent=True),  # noqa: B009
                "source": f"{row.source} – {row.card_name}",
                "as_of": row.as_of.isoformat(),
                "company": _company_beside(row),
            }
        )
    return lines


def _company_beside(row: BidRate) -> str:
    """4D.3: the company value stays visible beside a bid rate ("" when they agree)."""
    parts = [("base_rate", False), ("fringe", False), ("burden_pct", True)]
    bid = [say(getattr(row, n), percent=p) for n, p in parts]
    company = [say(getattr(row, f"company_{n}"), percent=p) for n, p in parts]
    return "" if bid == company else "Company: " + " / ".join(company)
