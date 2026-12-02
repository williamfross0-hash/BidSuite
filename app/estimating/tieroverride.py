"""The bid's material threshold override (design 4D.4 A material_threshold_override; 4D.2 3
Overrides; 5.4; block B57b).

"Overriding a dollar threshold or an approver also needs an approval record from the Bid
Manager. A bid can never be set to approve at a lower level than the company table
requires." The override is recorded by the Bid Manager with a reason and an evidence file
(the approval record) against the latest version. It is checked against the bid's own copy
of the company table (bid_threshold_tier, 4D.6): at every amount the company table covers,
the override's approver must rank at or above the company's. bid_tiers() returns the
override while that still holds (a refresh may raise the company table under it).

TODO(design): 4A gives no order of designations. Rank = the position of the designation's
first tier in the bid's company table; an approver not in that table is refused. With no
company tiers at bid start there is nothing to compare: the override is refused (G-1 stays).
4D.2 3 does not say whether the Bid Manager asks and approves in one step: one step here.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from app.core.access import DbRoleTable
from app.core.audit import audit_context
from app.core.companysettings import SettingRefused
from app.core.contracts import Designation
from app.core.models import User
from app.core.thresholds import FIRST_LOWER, NO_UPPER, TierInput, validate
from app.estimating.capture import latest_version
from app.estimating.contracts import BID_TEAM_DESIGNATIONS
from app.estimating.grids import team_people
from app.estimating.models import Bid, BidTeamMember, BidThresholdTier, BidTierOverride
from app.estimating.transitions import file_of
from app.rules.tracked import Marker, Tracked

BID_MANAGER = Designation.BID_MANAGER.value
SOURCE = "Bid threshold override (Bid Manager approval)"


class OverrideRefused(ValueError):
    """A threshold override the 4D.2 3 / 4D.4 A rules refuse."""


@dataclass(frozen=True)
class Band:
    """One tier as plain numbers: upper None = no upper limit."""

    lower: Decimal
    upper: Decimal | None
    approver: str


def is_bid_manager(bid: Bid, user: User) -> bool:
    """On the bid team and holding the Bid Manager designation (11.6 matrix, as B55b)."""
    if user.pk not in {u.pk for u in team_people(bid)}:
        return False
    if not DbRoleTable().holds(str(user.pk), BID_MANAGER):
        return False
    if BID_MANAGER in {d.value for d in BID_TEAM_DESIGNATIONS}:
        return BidTeamMember.objects.filter(bid=bid, user=user, designation=BID_MANAGER).exists()
    return True


def _band(lower: Tracked, upper: Tracked, approver: str) -> Band:
    low = lower.value if lower.value is not None else Decimal(0)
    return Band(low, None if upper.marker is Marker.NOT_APPLICABLE else upper.value, approver)


def _at(bands: Sequence[Band], amount: Decimal) -> Band | None:
    """The band an amount falls in (lower bound inclusive, as B15c1 tier_for)."""
    for b in bands:
        if amount >= b.lower and (b.upper is None or amount < b.upper):
            return b
    return None


def below(company: Sequence[Band], override: Sequence[Band]) -> list[str]:
    """Reasons the override approves below the company table (empty = never below)."""
    if not company:
        return ["the bid has no company threshold tiers to compare with (materiality Unknown)"]
    rank: dict[str, int] = {}
    for n, b in enumerate(company):
        rank.setdefault(b.approver, n)
    found = []
    for b in override:
        if b.approver not in rank:
            found.append(f"{b.approver} is not an approver in the company table")
    points = sorted({b.lower for b in company} | {b.lower for b in override})
    for point in points:
        theirs, ours = _at(company, point), _at(override, point)
        if theirs is None:
            continue
        if ours is None:
            found.append(f"the override does not cover {point:,.2f}")
        elif ours.approver in rank and rank[ours.approver] < rank[theirs.approver]:
            found.append(
                f"from {point:,.2f} the override's approver {ours.approver} is below the "
                f"company table's {theirs.approver}"
            )
    return found


def company_bands(rows: Sequence[BidThresholdTier]) -> list[Band]:
    return [
        _band(getattr(r, "lower_amount"), getattr(r, "upper_amount"), r.approver_designation)  # noqa: B009
        for r in rows
    ]


def _bands(row: BidTierOverride) -> list[Band]:
    return [
        Band(Decimal(t["lower"]), Decimal(t["upper"]) if t["upper"] else None, t["approver"])
        for t in row.tiers
    ]


def override_tiers(
    bid: Bid, tiers: list[TierInput], *, reason: str, file_id: str, by: User
) -> BidTierOverride:
    """Record the Bid Manager's override of the bid's threshold tiers (latest version)."""
    from app.estimating.typedsnapshots import snapshot_tiers

    reason = reason.strip()
    if not is_bid_manager(bid, by):
        raise OverrideRefused("only the bid's Bid Manager overrides the threshold tiers")
    if not reason:
        raise OverrideRefused("give the reason for the override (4D.2 3)")
    evidence = file_of(bid, file_id)
    if evidence is None:
        raise OverrideRefused("attach the approval evidence: a current file of this bid")
    try:
        validate(tiers)
    except SettingRefused as refused:
        raise OverrideRefused(refused.reason) from refused
    asked = [_band(t.lower, t.upper, t.approver) for t in tiers]
    problems = below(company_bands(snapshot_tiers(bid)), asked)
    if problems:
        raise OverrideRefused("never below the company table: " + "; ".join(problems))
    version = latest_version(bid)
    if version is None:
        raise OverrideRefused("the bid has no version")
    data = [
        {"tier_no": n, "lower": str(b.lower), "upper": "" if b.upper is None else str(b.upper),
         "approver": b.approver}
        for n, b in enumerate(asked, start=1)
    ]  # fmt: skip
    with transaction.atomic(), audit_context(person=str(by.pk), source="user", reason=reason):
        return BidTierOverride.objects.create(
            bid=bid, version=version, tiers=data, reason=reason, person=by,
            official_name=by.get_full_name() or by.username, on=timezone.localdate(),
            evidence=evidence, created_by=by,
        )  # fmt: skip


def effective(bid: Bid, snapshot: Sequence[BidThresholdTier]) -> BidTierOverride | None:
    """The latest version's newest override, while it is not below the bid's company
    table (a G-10 refresh may have raised the table under it)."""
    version = latest_version(bid)
    if version is None:
        return None
    row = BidTierOverride.objects.filter(bid=bid, version=version).order_by("-created_at").first()
    if row is None or below(company_bands(snapshot), _bands(row)):
        return None
    return row


def as_tiers(row: BidTierOverride) -> list[BidThresholdTier]:
    """The override as unsaved bid_threshold_tier rows (provenance UserEntered), so every
    reader of bid_tiers() (5.4 material test, G-1, plug approvals) sees the bid's tiers."""
    tiers = []
    for n, b in enumerate(_bands(row), start=1):
        tier = BidThresholdTier(
            bid=row.bid, version=row.version, tier_no=n, approver_designation=b.approver,
            provenance="UserEntered",
        )  # fmt: skip
        lower = Tracked.known_zero(FIRST_LOWER) if b.lower == 0 else Tracked(b.lower, Marker.NONE)
        upper = (
            Tracked.not_applicable(NO_UPPER) if b.upper is None else Tracked(b.upper, Marker.NONE)
        )
        setattr(tier, "lower_amount", _sourced(lower, row))  # noqa: B010
        setattr(tier, "upper_amount", _sourced(upper, row))  # noqa: B010
        tiers.append(tier)
    return tiers


def _sourced(t: Tracked, row: BidTierOverride) -> Tracked:
    return Tracked(t.value, t.marker, SOURCE, row.on, t.reason)
