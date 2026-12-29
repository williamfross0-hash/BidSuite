"""Change a bid's team after it starts (design 4A, 4B "Bid team"; block B170, BS-103).

Decided by the design owner on 2026-12-29: the bid's Bid Manager adds or removes a person,
with a reason. A removed row keeps its history (removed_at, removed_by, removed_reason) and
no longer opens the bid; approvals the person already gave stay on record. The bid-start
rules still hold: active User accounts only, a role only for someone who holds that
designation, and the Second Reviewer is never the person who started the bid.

TODO(design): 4A names no way back in when no Bid Manager is on the team; the bid then
needs a new start.
"""

from __future__ import annotations

from collections.abc import Sequence

from django.db import transaction
from django.utils import timezone

from app.core.access import DbRoleTable
from app.core.audit import audit_context
from app.core.contracts import Designation, Role
from app.core.models import User
from app.estimating.contracts import BID_TEAM_DESIGNATIONS
from app.estimating.models import Bid, BidTeamMember
from app.estimating.tieroverride import is_bid_manager

ROLES: tuple[str, ...] = tuple(d.value for d in Designation if d in BID_TEAM_DESIGNATIONS)


class TeamRefused(ValueError):
    """A team change the rules above refuse."""


def _guard(bid: Bid, by: User, reason: str) -> str:
    if not is_bid_manager(bid, by):
        raise TeamRefused("only the Bid Manager on this bid changes its team")
    if not reason.strip():
        raise TeamRefused("give the reason for the change")
    return reason.strip()


def candidates() -> Sequence[User]:
    """Active User accounts, by name (Administrators do not work on bids, 4A)."""
    return list(User.objects.filter(is_active=True, role=Role.USER).order_by("username"))


def add(bid: Bid, person: User | None, role: str, *, reason: str, by: User) -> BidTeamMember:
    """Put a person on the team; role "" = team member only."""
    reason = _guard(bid, by, reason)
    if person is None or not person.is_active or person.role != Role.USER:
        raise TeamRefused("choose a person with an active User account")
    if role and role not in ROLES:
        raise TeamRefused("choose a role from the list")
    if role and not DbRoleTable().holds(str(person.pk), Designation(role)):
        raise TeamRefused(f"{person.username} does not hold the {role} designation")
    if role == Designation.SECOND_REVIEWER and person.pk == bid.created_by_id:
        raise TeamRefused("the Second Reviewer must differ from the person who started the bid")
    with transaction.atomic(), audit_context(person=str(by.pk), source="user", reason=reason):
        Bid.objects.select_for_update().get(pk=bid.pk)  # one team change at a time
        if BidTeamMember.objects.filter(bid=bid, user=person, designation=role).exists():
            raise TeamRefused(f"{person.username} is already on the team in that role")
        return BidTeamMember.objects.create(
            bid=bid, user=person, designation=role, added_reason=reason, created_by=by
        )


def remove(bid: Bid, person: User | None, *, reason: str, by: User) -> int:
    """Take a person off the team, in every role; returns how many rows were closed."""
    reason = _guard(bid, by, reason)
    if person is None:
        raise TeamRefused("choose a person on the team")
    if person.pk == bid.created_by_id:
        raise TeamRefused("the person who started the bid stays on it")
    if person.pk == by.pk:
        raise TeamRefused("you cannot remove yourself: another Bid Manager on the team can")
    with transaction.atomic(), audit_context(person=str(by.pk), source="user", reason=reason):
        Bid.objects.select_for_update().get(pk=bid.pk)
        rows = list(BidTeamMember.objects.filter(bid=bid, user=person))
        if not rows:
            raise TeamRefused(f"{person.username} is not on the team")
        for row in rows:
            row.removed_at, row.removed_by, row.removed_reason = timezone.now(), by, reason
            row.updated_by = by
            row.save()
    return len(rows)
