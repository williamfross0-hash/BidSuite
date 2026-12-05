"""Start a new bid from a past bid, first part (block B84a; design 7.3c, 4D.2, 4D.5).

7.3c: the User picks any bid version they are allowed to see, in any status, and ticks
which groups to copy; the wizard then runs as normal with the copied answers filled in,
and each must still be confirmed. This module gives the wizard those answers
(copy_answers) and starts the copy (start_copy): the normal bid start (parties.
start_parties: step 0 not started, HOLD, fresh company snapshots and the current rate
card, every gate evaluated afresh) plus the bid_copy record. Nothing is written to the
past bid. Scope structure, estimate structure, wording and risk prompts are copied by
B84b (copygroups.copy_groups, called from start_copy); the pages are B84c.

Build choices (B84 plan, standing approval 2026-12-05), each TODO(design):
- 7.3c "The copy is logged on both bids": one bid_copy row, read from both bids; its
  change-log entry carries the new bid, so the past bid is not changed in any way.
- 7.3c "cannot be set lower than the past bid's while any copied record carries a FCI,
  CUI or export-control marking": every record of the past bid carries its information
  categories, so the floor applies whenever any group is copied.
- 7.3c "contract type": no bid column is named; read as the routing answers (Q3
  delivery and ordering, Q4 payment), which the bid basics group copies.
- 7.3c "any bid version": bid basics and the team are kept per bid, not per version, so
  the version chosen matters to B84b's version-scoped groups; it is recorded here.
- 7.3c "Each person must still hold the designation in their account (4A); otherwise
  the slot is left empty": the slot is left empty also when that person may no longer
  hold it on this bid (a Second Reviewer who is the one copying, 4D.4 A) or the account
  is no longer an active User. Team members without a designation are copied while
  their account is an active User. The person copying is the preparer and is put on the
  team by start_bid, as on a blank bid.
- 7.3c does not list the procurement phase, due date, bid number, project or name in
  bid basics: they are not copied (the wizard asks them as on a blank bid).
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field, replace
from decimal import Decimal

from django.db import transaction

from app.core.access import DbRoleTable, can_open_bid, is_user, person_id
from app.core.contracts import Designation
from app.core.models import User
from app.estimating import copygroups
from app.estimating.bids import DbBidTeam
from app.estimating.contracts import (
    BidRole,
    BidStart,
    FundingSource,
    RoutingAnswers,
    SetAside,
    SubcontractingPlan,
    TeamAssignment,
)
from app.estimating.models import COPY_GROUPS, Bid, BidCopy, BidVersion
from app.estimating.parties import JvEntry, PartnerEntry, PrimeEntry, start_parties
from app.rules.categories import InformationCategory

# 7.3c: every group is ticked by default except risk prompts.
DEFAULT_GROUPS: tuple[str, ...] = tuple(g for g in COPY_GROUPS if g != "risk")
GROUP_LABELS = {
    "basics": "Bid basics",
    "team": "Bid team",
    "scope": "Scope structure",
    "estimate": "Estimate structure",
    "wording": "Wording",
    "risk": "Risk prompts",
}
# 7.3c "a FCI, CUI or export-control marking".
MARKED: frozenset[InformationCategory] = frozenset(
    {
        InformationCategory.FCI,
        InformationCategory.CUI,
        InformationCategory.EXPORT_CONTROLLED,
    }
)


class CopyRefused(Exception):
    """The copy is refused: no access to the past bid, an unknown group, or categories
    set lower than the past bid's markings (7.3c)."""


@dataclass(frozen=True)
class CopyAnswers:
    """The copied wizard answers (7.3c bid basics and bid team), each still to be
    confirmed in the wizard. None / empty = not copied (the group was not ticked)."""

    source: BidVersion
    groups: tuple[str, ...]
    owner_agency: str = ""
    business_unit: str = ""
    location: str = ""
    role: BidRole | None = None
    routing: RoutingAnswers | None = None
    categories: frozenset[InformationCategory] = frozenset()
    primes: tuple[PrimeEntry, ...] = ()
    jv: JvEntry | None = None
    team: tuple[TeamAssignment, ...] = ()
    left_empty: tuple[str, ...] = field(default_factory=tuple)  # team slots not copied
    category_floor: frozenset[InformationCategory] = frozenset()


def may_copy(user: User, bid: Bid) -> bool:
    """7.3c "A user can only copy from a bid they can see" (4A: creator or bid team;
    Administrators are refused, as on every bid page)."""
    return can_open_bid(user, str(bid.created_by_id), str(bid.bid_id), DbBidTeam())


def _groups(groups: Iterable[str]) -> tuple[str, ...]:
    chosen = set(groups)
    unknown = chosen - set(COPY_GROUPS)
    if unknown:
        raise CopyRefused(f"not a copy group: {', '.join(sorted(unknown))}")
    return tuple(g for g in COPY_GROUPS if g in chosen)


def _source(user: User, version: BidVersion) -> Bid:
    bid = Bid.objects.select_related("routing").get(pk=version.bid_id)
    if not may_copy(user, bid):
        raise CopyRefused("you may copy only from a bid you can open (7.3c, 4A)")
    return bid


def category_floor(bid: Bid, groups: Sequence[str]) -> frozenset[InformationCategory]:
    """The categories a copy may not drop (7.3c): the past bid's FCI, CUI and
    Export-controlled categories, whenever any group is copied."""
    if not groups:
        return frozenset()
    held = {InformationCategory(c) for c in bid.categories.values_list("category", flat=True)}
    return frozenset(held & MARKED)


def _routing(bid: Bid) -> RoutingAnswers:
    r = bid.routing
    return RoutingAnswers(
        funding_source=FundingSource(r.funding_source),
        defense_buyer=r.defense_buyer,
        dfars_clauses=r.dfars_clauses,
        q1_buyer=r.q1_buyer,
        q2_selection=r.q2_selection,
        q3_delivery=r.q3_delivery,
        q3_ordering=r.q3_ordering,
        q4_payment=r.q4_payment,
        evaluated_price_rule=r.evaluated_price_rule,
        cpppc_flag=r.cpppc_flag,
        naics_code=r.naics_code,
        set_aside_type=SetAside(r.set_aside_type),
        subcontracting_plan_required=SubcontractingPlan(r.subcontracting_plan_required),
    )


def _pct(share: Decimal | None) -> Decimal | None:
    return None if share is None else share * 100


def _parties(bid: Bid) -> tuple[tuple[PrimeEntry, ...], JvEntry | None]:
    primes = tuple(
        PrimeEntry(p.prime_name, p.scope_offered) for p in bid.primes.order_by("prime_name")
    )
    detail = getattr(bid, "jv_detail", None)
    if detail is None:
        return primes, None
    partners = tuple(
        PartnerEntry(
            partner=p.partner,
            share_pct=_pct(p.share.value),  # Unknown stays Unknown (None), never zero
            work_split=p.work_split,
            risk_split=p.risk_split,
            registration_verified=p.registration_verified,
        )
        for p in detail.partners.order_by("partner")
    )
    jv = JvEntry(
        jv_legal_name=detail.jv_legal_name,
        managing_partner=detail.managing_partner,
        signing_partner=detail.signing_partner,
        partners=partners,
        jv_registration=detail.jv_registration,
    )
    return primes, jv


def _team(bid: Bid, me: str) -> tuple[tuple[TeamAssignment, ...], tuple[str, ...]]:
    """7.3c bid team: each person with their bid designation, while they still hold it."""
    roles = DbRoleTable()
    kept: list[TeamAssignment] = []
    empty: list[str] = []
    for row in bid.team.select_related("user").order_by("user_id", "designation"):
        person = str(row.user_id)
        name = row.user.get_full_name() or row.user.get_username()
        if person == me and not row.designation:
            continue  # the preparer is put on the team by start_bid
        if person == me and row.designation == Designation.SECOND_REVIEWER:
            empty.append(f"Second Reviewer: {name} is preparing this bid (4D.4 A)")
            continue
        if not row.designation:
            if is_user(row.user):
                kept.append(TeamAssignment(person))
            else:
                empty.append(f"{name}: no longer an active User account")
            continue
        designation = Designation(row.designation)
        if not roles.holds(person, designation):
            empty.append(f"{designation.value}: {name} no longer holds it (4A)")
        else:
            kept.append(TeamAssignment(person, designation))
    return tuple(kept), tuple(empty)


def copy_answers(user: User, version: BidVersion, groups: Iterable[str]) -> CopyAnswers:
    """The wizard's starting values from the past bid version (7.3c). Refused
    (CopyRefused) without access to the past bid. Reads only; nothing is written."""
    chosen = _groups(groups)
    bid = _source(user, version)
    answers = CopyAnswers(source=version, groups=chosen, category_floor=category_floor(bid, chosen))
    if "basics" in chosen:
        primes, jv = _parties(bid)
        answers = replace(
            answers,
            owner_agency=bid.owner_agency,
            business_unit=bid.business_unit_id,
            location=bid.location,
            role=BidRole(bid.role),
            routing=_routing(bid),
            categories=frozenset(
                InformationCategory(c) for c in bid.categories.values_list("category", flat=True)
            ),
            primes=primes,
            jv=jv,
        )
    if "team" in chosen:
        team, empty = _team(bid, person_id(user))
        answers = replace(answers, team=team, left_empty=empty)
    return answers


def start_copy(
    user: User,
    version: BidVersion,
    groups: Iterable[str],
    start: BidStart,
    *,
    primes: Sequence[PrimeEntry] = (),
    jv: JvEntry | None = None,
) -> uuid.UUID:
    """Start the new bid from the confirmed wizard answers and record the copy (7.3c).

    The bid starts exactly as a blank bid (parties.start_parties): step 0, HOLD, no
    approval, fresh company snapshots and rates. Refused (CopyRefused) without access to
    the past bid or with categories lower than its markings; BidStartRefused as a blank
    bid. One transaction: a refusal leaves nothing behind.
    """
    chosen = _groups(groups)
    bid = _source(user, version)
    floor = category_floor(bid, chosen)
    dropped = floor - start.categories
    if dropped:
        names = ", ".join(sorted(c.value for c in dropped))
        raise CopyRefused(
            f"the new bid's information categories cannot be lower than the past bid's "
            f"while copied records carry {names} (7.3c)"
        )
    with transaction.atomic():
        new_id = start_parties(start, by=person_id(user), primes=primes, jv=jv)
        BidCopy.objects.create(
            source_bid=bid,
            source_version=version,
            new_bid_id=new_id,
            groups=list(chosen),
            created_by=user,
        )
        # B84b: the scope, estimate, wording and risk groups, in the same transaction.
        copygroups.copy_groups(user, version, Bid.objects.get(pk=new_id), chosen)
    return new_id


def copied_from(bid: Bid) -> BidCopy | None:
    """The 7.3c "copied from" record of a bid, if it was started from a past bid."""
    return BidCopy.objects.filter(new_bid=bid).select_related("source_bid").first()


def copied_to(bid: Bid) -> list[BidCopy]:
    """The 7.3c "copied to" records of a past bid, oldest first."""
    return list(BidCopy.objects.filter(source_bid=bid).order_by("created_at", "copy_id"))
