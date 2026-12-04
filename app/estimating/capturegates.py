"""Gates G-1 "Thresholds absent" and G-2 "Role not assigned" (block B57a; design 4D.5).

G-1 blocks: "The material test returns Unknown; the bid cannot leave HOLD for any item
whose materiality depends on dollars" – while missing: "Unknown; Missing Inputs entry to
the Administrator / Bid Manager" (AT-C1). G-2 blocks: "Acceptance of any step whose
designation is unassigned" – while missing: "Unknown owner" (AT-C2). Each gate is one
set-based check registered with the evaluation service (4D.5 closing paragraph, 11.6).

TODO(design): 4D.5 G-1 "any item whose materiality depends on dollars": no material-item
table exists (B18b note); every bid that prices this phase depends on dollars at step 7
price approval (5.4), so G-1 holds while the bid has no threshold tiers and price is
required (G-3 phases QualificationsOnly and Phase1 are not held).
TODO(design): 4D.5 G-2 names no owner for the gate itself ("Unknown owner"); the steps
checked are those READY needs (B18b), not steps after submission.
"""

from dataclasses import dataclass
from typing import Any

from app.core.contracts import Role
from app.core.models import CompanyRole, DesignationGrant, User
from app.core.roledefaults import role_default
from app.estimating import evaluation
from app.estimating.acceptance import TestResult
from app.estimating.contracts import BID_TEAM_DESIGNATIONS
from app.estimating.evaluation import NOT_REQUIRED_G3, qualifications_only
from app.estimating.models import Bid, BidStep, BidTeamMember, StepDefinition, StepState
from app.estimating.typedsnapshots import bid_tiers
from app.rules.contracts import Marker
from app.rules.tracked import Tracked

G1, G2 = "G-1", "G-2"
ESTIMATOR, BID_COORDINATOR = "Estimator", "Bid Coordinator"
NO_TIERS = "materiality Unknown: no approval threshold tiers on the bid (5.4, G-1)"


@dataclass(frozen=True)
class Materiality:
    """The 5.4 material test of an amount: the tier and its approver, or Unknown."""

    tier_no: int | None
    approver: str
    reason: str  # why it is Unknown; "" when known

    @property
    def known(self) -> bool:
        return self.tier_no is not None


def _bound(tier: Any, name: str) -> Tracked:
    """A TrackedField read through Any (mypy sees the field class on attribute access)."""
    found: Tracked = getattr(tier, name)
    return found


def material(bid: Bid, amount: Tracked) -> Materiality:
    """The bid's own tier for a dollar amount (4D.6 bid_threshold_tier; never the company
    table live). Unknown amount, no tiers or no covering tier = "materiality Unknown"."""
    tiers = bid_tiers(bid)
    if not tiers:
        return Materiality(None, "", NO_TIERS)
    if amount.value is None or amount.marker in (Marker.UNKNOWN, Marker.NOT_APPLICABLE):
        return Materiality(None, "", "materiality Unknown: the amount is Unknown")
    for tier in tiers:
        low, up = _bound(tier, "lower_amount"), _bound(tier, "upper_amount")
        if low.value is None or amount.value < low.value:
            continue
        if up.marker is Marker.NOT_APPLICABLE or (up.value is not None and amount.value < up.value):
            return Materiality(tier.tier_no, tier.approver_designation, "")
    return Materiality(None, "", "materiality Unknown: no threshold tier covers the amount (5.4)")


def g1(bid: Bid) -> TestResult:
    """G-1: held while the bid prices this phase and has no threshold tiers."""
    if qualifications_only(bid) or bid_tiers(bid):
        return TestResult.passed()
    return TestResult.failed([f"{NO_TIERS}; the Administrator or Bid Manager supplies them"])


def _assigned(bid: Bid) -> set[str]:
    """Designations someone on this bid's team may act for (11.6 matrix, as
    steps._may_act), worked out with a fixed number of queries."""
    team = list(BidTeamMember.objects.filter(bid=bid).values_list("user_id", "designation"))
    members = {user_id for user_id, _ in team}
    users = set(
        User.objects.filter(pk__in=members, is_active=True, role=Role.USER).values_list(
            "pk", flat=True
        )
    )
    held = set(
        DesignationGrant.objects.filter(user_id__in=users, revoked_at__isnull=True).values_list(
            "user_id", "designation"
        )
    )
    named = {(u, d) for u, d in team if d}
    bid_team = {d.value for d in BID_TEAM_DESIGNATIONS}
    found = {d for u, d in held if d not in bid_team or (u, d) in named}
    if users:
        found.add(ESTIMATOR)
    group = role_default(CompanyRole.BID_COORDINATOR.value, bid.business_unit_id)
    if {str(u) for u in members} & set(group.members):
        found.add(BID_COORDINATOR)
    return found


def unassigned_steps(bid: Bid) -> list[tuple[int, str, str]]:
    """(number, name, designation) of every step READY needs, not yet accepted, whose
    designation nobody on the bid may act for."""
    # TODO(design) (B61a): on a qualifications-only version step 7 is the qualifications
    # review (Second Reviewer); G-2 still skips 4D.5 G-3's steps 5–7 there.
    skip = NOT_REQUIRED_G3 | {4} if qualifications_only(bid) else frozenset()
    accepted = set(
        BidStep.objects.filter(bid=bid, state=StepState.ACCEPTED).values_list("step_id", flat=True)
    )
    found = _assigned(bid)
    return [
        (number, name, designation)
        for number, name, designation, start_after in StepDefinition.objects.order_by(
            "number"
        ).values_list("number", "name", "accountable_designation", "start_after")
        if "status:SUBMITTED" not in start_after
        and number not in skip
        and number not in accepted
        and designation not in found
    ]


def g2(bid: Bid) -> TestResult:
    """G-2: every listed step has an Unknown owner until someone holding its designation
    is on the bid team."""
    missing = unassigned_steps(bid)
    return TestResult.failed(
        [f"Unknown owner: step {n} {name} needs a {d} on the bid team" for n, name, d in missing]
    ) if missing else TestResult.passed()  # fmt: skip


def load() -> None:
    """Register G-1 and G-2 (called from apps.py)."""
    evaluation.register(
        evaluation.Kind.GATE, G1, g1, name="Thresholds absent (company and bid)", holds=True,
        owner="Administrator / Bid Manager",
    )  # fmt: skip
    evaluation.register(evaluation.Kind.GATE, G2, g2, name="Role not assigned", holds=True)
