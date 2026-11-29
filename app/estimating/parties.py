"""Subcontract and JV bid basics: bid_prime, jv_detail, jv_partner (block B17c1).

Design 4B bid basics row ("for a subcontract bid, each prime and the scope offered to it
(bid_prime); for a JV, each partner, share, managing and signing partner, JV legal name
and registration, work and risk split (jv_detail)"), 7.4 (C-7).

B17a's BidStart is frozen and carries no primes or partners, so the wizard calls
start_bid() and then record_primes() / record_jv() inside one transaction
(start_parties()): a refusal rolls the whole bid back.

TODO(design): 4B row "Required": managing and signing partner are free text (7.4 TEXT);
whether they must be one of the partners is not stated, so it is not enforced.
TODO(design): 7.4 jv_partner.share numeric(18,4): entered as a percent, stored as a
fraction 0–1 (B15c3b pattern); blank = Unknown; 0 refused (a Known zero needs a reason
the wizard does not ask for).
"""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal

from django.db import transaction

from app.core.models import User
from app.estimating.bids import start_bid
from app.estimating.contracts import BidRole, BidStart, BidStartRefused
from app.estimating.models import Bid, BidPrime, JvDetail, JvPartner
from app.estimating.snapshots import take_snapshots
from app.rules.contracts import Marker
from app.rules.tracked import Tracked

SHARE_SOURCE = "Bid start"  # Tracked source of a share entered in the wizard


@dataclass(frozen=True)
class PrimeEntry:
    prime_name: str
    scope_offered: str


@dataclass(frozen=True)
class PartnerEntry:
    partner: str
    share_pct: Decimal | None = None  # None = Unknown
    work_split: str = ""
    risk_split: str = ""
    registration_verified: str = ""


@dataclass(frozen=True)
class JvEntry:
    jv_legal_name: str
    managing_partner: str
    signing_partner: str
    partners: tuple[PartnerEntry, ...]
    jv_registration: str = ""


def _bid(bid_id: uuid.UUID, role: BidRole) -> Bid:
    bid = Bid.objects.select_for_update().filter(bid_id=bid_id).first()
    if bid is None:
        raise BidStartRefused("unknown bid")
    if bid.role != role.value:
        raise BidStartRefused(f"this is a {bid.role} bid; these rows are for {role.value} bids")
    return bid


def _person(by: str) -> User:
    user = User.objects.filter(pk=int(by)).first() if by.isdigit() else None
    if user is None:
        raise BidStartRefused("unknown person")
    return user


def share(pct: Decimal | None) -> Tracked:
    """A partner share from a percent: None = Unknown (never zero); 0 < pct ≤ 100."""
    if pct is None:
        return Tracked.unknown("share not entered at bid start")
    if not Decimal(0) < pct <= Decimal(100):
        raise BidStartRefused("a JV share is more than 0 % and at most 100 %")
    return Tracked(pct / Decimal(100), Marker.NONE, source_ref=SHARE_SOURCE)


@transaction.atomic
def record_primes(bid_id: uuid.UUID, primes: Sequence[PrimeEntry], *, by: str) -> None:
    """Adds each prime and the scope offered to it to a Subcontractor bid (at least one)."""
    bid, user = _bid(bid_id, BidRole.SUBCONTRACTOR), _person(by)
    cleaned = [PrimeEntry(p.prime_name.strip(), p.scope_offered.strip()) for p in primes]
    if not cleaned or any(not p.prime_name or not p.scope_offered for p in cleaned):
        raise BidStartRefused("a subcontract bid needs each prime and the scope offered to it")
    if len({p.prime_name.casefold() for p in cleaned}) != len(cleaned):
        raise BidStartRefused("each prime is entered once")
    for p in cleaned:
        BidPrime.objects.create(
            bid=bid, prime_name=p.prime_name, scope_offered=p.scope_offered, created_by=user
        )


@transaction.atomic
def record_jv(bid_id: uuid.UUID, jv: JvEntry, *, by: str) -> None:
    """Adds the JV detail and its partners to a JV bid (at least one partner)."""
    bid, user = _bid(bid_id, BidRole.JV), _person(by)
    names = [p.partner.strip() for p in jv.partners]
    if not names or not all(names):
        raise BidStartRefused("a JV bid needs each partner")
    if len({n.casefold() for n in names}) != len(names):
        raise BidStartRefused("each JV partner is entered once")
    required = (jv.jv_legal_name, jv.managing_partner, jv.signing_partner)
    if not all(t.strip() for t in required):
        raise BidStartRefused("a JV bid needs its legal name and managing and signing partner")
    detail = JvDetail.objects.create(
        bid=bid,
        jv_legal_name=jv.jv_legal_name.strip(),
        jv_registration=jv.jv_registration.strip(),
        managing_partner=jv.managing_partner.strip(),
        signing_partner=jv.signing_partner.strip(),
        created_by=user,
    )
    for name, p in zip(names, jv.partners, strict=True):
        row = JvPartner(
            jv=detail,
            partner=name,
            work_split=p.work_split.strip(),
            risk_split=p.risk_split.strip(),
            registration_verified=p.registration_verified.strip(),
            created_by=user,
        )
        row.share = share(p.share_pct)  # type: ignore[assignment]
        row.save(force_insert=True)


def start_parties(
    start: BidStart,
    *,
    by: str,
    primes: Sequence[PrimeEntry] = (),
    jv: JvEntry | None = None,
) -> uuid.UUID:
    """start_bid() plus the role's bid_prime or jv_detail rows and the bid-start snapshots
    (B17c2a, 4D.6 versioning rule), in one transaction."""
    with transaction.atomic():
        bid_id = start_bid(start, by=by)
        take_snapshots(Bid.objects.get(pk=bid_id), by=_person(by))
        if start.role is BidRole.SUBCONTRACTOR:
            record_primes(bid_id, primes, by=by)
        elif start.role is BidRole.JV:
            if jv is None:
                raise BidStartRefused("a JV bid needs its JV detail")
            record_jv(bid_id, jv, by=by)
        return bid_id
