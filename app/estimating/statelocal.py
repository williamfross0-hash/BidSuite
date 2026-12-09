"""State, local and commercial requirements, part 1 (block B51a; design 7.4h, AT-ST3).

7.4h "Contract-terms checklist (bid types State and local and Commercial, step 3). Seeded
items, each answered from the contract with a citation or left Unknown ... A material item
opens a T9 risk row, and step 3 cannot be accepted while a material item is unanswered."

The state and local wage decisions of 7.4h (issuing_authority, authority_ref, the
applicability regulatory_check, AT-ST1) are in app.estimating.wagedecisions. State
certifications, participation goals, release check 18 (AT-ST2) and tax treatment are B51b.

Build choices (B51a plan, standing approval 2026-12-08), each TODO(design):
- 7.4h does not say when the checklist is seeded: seed() adds the ten items on a State and
  local or Commercial bid the first time the bid team opens or answers it; a bid with no
  rows has no material item, so it is not held. B51c (B51a's approved recommendation):
  seed_at_start() also adds them when a construction bid starts as, or its bid type is
  confirmed as, State and local or Commercial (bids.start_bid, bids.confirm_bid_type).
- 7.4h does not say who answers or who marks an item material: the bid team. Material is
  Y, N or Unknown (as T9); only Y holds step 3 (an Unknown materiality does not).
- 7.4h gives no Risk ID for the opened T9 row: "CT-<nn>" (nn = the item's number); the row
  is opened once, when the item is first marked material, with the bid team member as
  owner, its amounts Unknown and Material Y; it is never closed from here.
- Changing a bid's type does not remove rows; the guard reads the bid type each time.
"""

from __future__ import annotations

from django.db import transaction
from django.utils import timezone

from app.core.audit import audit_context
from app.core.models import User
from app.estimating import acceptance
from app.estimating.capture import latest_version
from app.estimating.contracts import BidType
from app.estimating.grids import GridInputError, team_people
from app.estimating.models import T9_MATERIAL, Bid, ContractTerm, Risk
from app.rules.tracked import Tracked

GUARD_ID = "7.4h"
STEP = 3
APPLIES_TO = frozenset({BidType.STATE_LOCAL.value, BidType.COMMERCIAL.value})
# 7.4h seeded items, word for word, in the design's order.
ITEMS: tuple[str, ...] = (
    "liquidated damages",
    "indemnity",
    "warranty",
    "insurance limits and endorsements",
    "payment terms, including pay-when-paid or pay-if-paid",
    "retainage",
    "lien rights and notices",
    "termination",
    "dispute resolution",
    "consequential-damages waiver",
)
RISK_PREFIX = "CT-"


def applies(bid: Bid) -> bool:
    return bid.bid_type in APPLIES_TO


def _team(bid: Bid, by: User) -> None:
    if by.pk not in {u.pk for u in team_people(bid)}:
        raise GridInputError({"": "only the bid team answers the contract-terms checklist"})


def seed(bid: Bid, *, by: User) -> list[ContractTerm]:
    """The ten 7.4h items of a State and local or Commercial bid (added once)."""
    _team(bid, by)
    if not applies(bid):
        raise GridInputError(
            {"": "the contract-terms checklist is for State and local and Commercial bids (7.4h)"}
        )
    _add_items(bid, by)
    return terms(bid)


def seed_at_start(bid: Bid, by: User) -> None:
    """B51c: the items of a bid that starts as, or is confirmed as, State and local or
    Commercial (the person starting the bid or the Contracts Lead; no team check)."""
    if applies(bid):
        _add_items(bid, by)


def _add_items(bid: Bid, by: User) -> None:
    with transaction.atomic(), audit_context(person=str(by.pk), source="user"):
        have = set(ContractTerm.objects.filter(bid=bid).values_list("seq", flat=True))
        for seq, item in enumerate(ITEMS, start=1):
            if seq not in have:
                ContractTerm.objects.create(bid=bid, seq=seq, item=item, created_by=by)


def terms(bid: Bid) -> list[ContractTerm]:
    return list(ContractTerm.objects.filter(bid=bid).order_by("seq"))


def answered(term: ContractTerm) -> bool:
    return bool(term.answer and term.citation)


@transaction.atomic
def answer(
    bid: Bid,
    seq: int,
    *,
    by: User,
    answer: str = "",
    citation: str = "",
    material: str = "Unknown",
) -> ContractTerm:
    """Answer one item from the contract with a citation, or leave both blank (Unknown).
    Marking it material (Y) opens its T9 risk row once."""
    _team(bid, by)
    term = ContractTerm.objects.filter(bid=bid, seq=seq).first()
    text, cited = answer.strip(), citation.strip()
    errors: dict[str, str] = {}
    if term is None:
        errors["seq"] = f"no contract-terms item {seq} on this bid"
    if bool(text) != bool(cited):
        errors["citation" if text else "answer"] = (
            "answer from the contract with a citation, or leave both blank (Unknown, 7.4h)"
        )
    if material not in T9_MATERIAL:
        errors["material"] = ", ".join(T9_MATERIAL)
    if errors or term is None:
        raise GridInputError(errors)
    term.answer, term.citation, term.material, term.updated_by = text, cited, material, by
    term.answered_by = by if text else None
    term.answered_on = timezone.localdate() if text else None
    with audit_context(person=str(by.pk), source="user", reason="contract-terms checklist"):
        if material == "Y" and not term.risk_id:
            term.risk_id = _open_risk(bid, term, by)
        term.save()
    return term


def _open_risk(bid: Bid, term: ContractTerm, by: User) -> str:
    """7.4h: "A material item opens a T9 risk row"."""
    risk_id = f"{RISK_PREFIX}{term.seq:02d}"
    if Risk.objects.filter(bid=bid, risk_id=risk_id).exists():
        raise GridInputError({"material": f"T9 already has a risk {risk_id}; it is not reused"})
    risk = Risk(
        bid=bid,
        version=latest_version(bid),
        risk_id=risk_id,
        description=f"Material contract term: {term.item}",
        category="Contract terms",
        basis="7.4h contract-terms checklist item marked material"
        + (f" ({term.citation})" if term.citation else " (answer Unknown)"),
        owner=by,
        material="Y",
        created_by=by,
    )
    for name in ("low", "likely", "high", "carried"):
        setattr(risk, name, Tracked.unknown("not priced yet (7.4h material contract term)"))
    risk.save()
    return risk_id


def unanswered_material(bid: Bid) -> list[str]:
    """Step 3 guard (AT-ST3): each material item without an answer and citation, on a
    State and local or Commercial bid."""
    if not applies(bid):
        return []
    return [
        f"contract-terms item {t.seq} ({t.item}) is material and unanswered (7.4h)"
        for t in terms(bid)
        if t.material == "Y" and not answered(t)
    ]


def load() -> None:
    """Called by apps.py: the 7.4h hold on step 3."""
    acceptance.register_guard(STEP, GUARD_ID, unanswered_material)
