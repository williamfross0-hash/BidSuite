"""Teaming and confidentiality agreements (design 7.14, block B70b).

"A teaming_agreement record per partner (prime, subcontractor or supplier) with type (teaming
agreement, NDA, proprietary-information agreement or exclusivity letter), exclusivity and its
scope, workshare, effective and expiry dates, signatory and evidence file. It links to
bid_prime, the JV records and Vendors. Workshare feeds the limitations-on-subcontracting share
(7.4f). An agreement that has expired while its bid is open is flagged on the bid."

- record_agreement(): the bid team adds or updates one agreement (never deleted).
- workshares(bid): each agreement's workshare with its marker kept (Unknown stays Unknown,
  never zero), for the 7.4f share that B71 computes.
- expired(bid): the agreements whose expiry date has passed while the bid is open (home.OPEN),
  shown on the bid page.

TODO(design): 7.4f/7.14 do not say which agreement types carry a workshare into the LOS
share; workshares() returns every agreement with its type and B71 decides by the clause.
TODO(design): 7.14 gives no rule for an Unknown expiry date: it is not flagged as expired;
expiry_unknown() lists it so the bid page shows it as Unknown.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from app.core.audit import audit_context
from app.core.models import BidFile, User
from app.estimating.grids import GridInputError, team_people
from app.estimating.home import OPEN
from app.estimating.models import (
    AgreementType,
    Bid,
    BidPrime,
    Exclusivity,
    JvPartner,
    PartnerRole,
    TeamingAgreement,
)
from app.rules.contracts import Marker
from app.rules.tracked import Tracked, TrackedDate

SOURCE = "Teaming agreement (7.14)"


@dataclass(frozen=True)
class Workshare:
    """One partner's workshare from its teaming record (7.14 → 7.4f)."""

    record_id: uuid.UUID
    partner_name: str
    partner_role: str
    agreement_type: str
    share: Tracked  # fraction 0–1; Unknown, Not verified or Not applicable kept


@dataclass(frozen=True)
class ExpiredAgreement:
    """An agreement that has expired while its bid is open (the flag on the bid)."""

    record_id: uuid.UUID
    partner_name: str
    agreement_type: str
    expiry: date
    not_verified: bool  # the expiry date itself is Not verified

    @property
    def text(self) -> str:
        note = " (expiry date Not verified)" if self.not_verified else ""
        return (
            f"{self.agreement_type} with {self.partner_name} expired on "
            f"{self.expiry.isoformat()} while the bid is open{note}"
        )


def _choice(value: str, allowed: list[str], field: str, errors: dict[str, str]) -> str:
    if value not in allowed:
        errors[field] = "one of: " + ", ".join(allowed)
    return value


def _share(value: Tracked | None, errors: dict[str, str]) -> Tracked:
    if value is None:
        return Tracked.unknown("workshare not entered")
    if value.value is not None and not Decimal(0) <= value.value <= 1:
        errors["workshare"] = "a fraction from 0 to 1 (enter 40 % as 0.40)"
    elif value.value == 0 and value.marker is Marker.NONE:
        errors["workshare"] = "a zero workshare is Known zero with a reason"
    return value


def _date(value: TrackedDate | None, field: str) -> TrackedDate:
    return TrackedDate.unknown(f"{field} not entered") if value is None else value


def _links(
    bid: Bid, bid_prime_id: str, jv_partner: str, vendor_id: str, errors: dict[str, str]
) -> BidPrime | None:
    """Each link must name a record of the same bid (7.14 "links to bid_prime, the JV
    records and Vendors"). Vendors is read only (B43)."""
    prime = None
    if bid_prime_id:
        prime = BidPrime.objects.filter(bid=bid, pk=bid_prime_id).first()
        if prime is None:
            errors["bid_prime_id"] = "not a prime of this bid"
    if jv_partner and not JvPartner.objects.filter(jv_id=bid.bid_id, partner=jv_partner).exists():
        errors["jv_partner"] = "not a JV partner of this bid"
    if vendor_id:
        from app.purchasing.models import Vendor  # read only; Purchasing imports estimating

        if not Vendor.objects.filter(bid=bid, vendor_id=vendor_id).exists():
            errors["vendor_id"] = "not a Vendors row of this bid"
    return prime


def record_agreement(
    bid: Bid,
    *,
    by: User,
    partner_name: str,
    partner_role: str,
    agreement_type: str,
    record_id: uuid.UUID | str | None = None,
    exclusive: str = Exclusivity.UNKNOWN,
    exclusivity_scope: str = "",
    workshare: Tracked | None = None,
    effective: TrackedDate | None = None,
    expiry: TrackedDate | None = None,
    signatory: str = "",
    evidence_id: int | str | None = None,
    bid_prime_id: str = "",
    jv_partner: str = "",
    vendor_id: str = "",
) -> TeamingAgreement:
    """Add (record_id None) or update one teaming_agreement of the bid. Blank or None = Unknown,
    never zero or a guessed date."""
    if by.pk not in {u.pk for u in team_people(bid)}:
        raise GridInputError({"": "only the bid team records teaming agreements"})
    errors: dict[str, str] = {}
    if not partner_name.strip():
        errors["partner_name"] = "the partner's name is required"
    _choice(partner_role, PartnerRole.values, "partner_role", errors)
    _choice(agreement_type, AgreementType.values, "agreement_type", errors)
    _choice(exclusive, Exclusivity.values, "exclusive", errors)
    share = _share(workshare, errors)
    start, end = _date(effective, "effective date"), _date(expiry, "expiry date")
    if start.value is not None and end.value is not None and end.value < start.value:
        errors["expiry"] = "the expiry date is before the effective date"
    evidence = None
    if evidence_id not in (None, ""):
        evidence = BidFile.objects.filter(pk=evidence_id, bid_ref=str(bid.bid_id)).first()
        if evidence is None:
            errors["evidence_id"] = "not a file of this bid"
    prime = _links(bid, bid_prime_id.strip(), jv_partner.strip(), vendor_id.strip(), errors)
    row = (
        TeamingAgreement(bid=bid, created_by=by)
        if record_id is None
        else TeamingAgreement.objects.filter(bid=bid, pk=record_id).first()
    )
    if row is None:
        errors["record_id"] = "no such agreement on this bid"
    if errors or row is None:
        raise GridInputError(errors)
    row.partner_name, row.partner_role = partner_name.strip(), partner_role
    row.agreement_type, row.exclusive = agreement_type, exclusive
    row.exclusivity_scope, row.signatory = exclusivity_scope.strip(), signatory.strip()
    row.evidence, row.bid_prime = evidence, prime
    row.jv_partner, row.vendor_id = jv_partner.strip(), vendor_id.strip()
    setattr(row, "workshare", share)  # noqa: B010 (TrackedField property)
    setattr(row, "effective", start)  # noqa: B010
    setattr(row, "expiry", end)  # noqa: B010
    row.updated_by = by
    with transaction.atomic(), audit_context(person=str(by.pk), source="user", reason=SOURCE):
        row.save()
    return row


def _rows(bid: Bid) -> list[TeamingAgreement]:
    return list(TeamingAgreement.objects.filter(bid=bid).order_by("partner_name", "created_at"))


def workshares(bid: Bid) -> tuple[Workshare, ...]:
    """Every agreement's workshare, read from the teaming record with its marker (7.4f input;
    B71 computes the share). Unknown is kept, never turned into zero."""
    return tuple(
        Workshare(r.record_id, r.partner_name, r.partner_role, r.agreement_type,
                  getattr(r, "workshare"))  # noqa: B009
        for r in _rows(bid)
    )  # fmt: skip


def expired(bid: Bid, today: date | None = None) -> tuple[ExpiredAgreement, ...]:
    """Agreements whose known (or Not verified) expiry date is before today while the bid is
    open (HOLD, READY or SUBMITTED). A closed bid shows no flag."""
    if bid.status not in OPEN:
        return ()
    day = today or timezone.localdate()
    found = []
    for r in _rows(bid):
        end: TrackedDate = getattr(r, "expiry")  # noqa: B009
        value = end.value
        if value is not None and not isinstance(value, date):  # pragma: no cover (date field)
            continue
        if value is not None and value < day:
            found.append(ExpiredAgreement(r.record_id, r.partner_name, r.agreement_type, value,
                                          end.marker is Marker.NOT_VERIFIED))  # fmt: skip
    return tuple(found)


def expiry_unknown(bid: Bid) -> tuple[str, ...]:
    """Agreements of the bid whose expiry date is Unknown (shown as Unknown, never as current)."""
    return tuple(
        f"{r.agreement_type} with {r.partner_name}"
        for r in _rows(bid)
        if getattr(r, "expiry").marker is Marker.UNKNOWN  # noqa: B009
    )


def raw_data_text(bid: Bid) -> str:
    """The agreements for the 7.9a Bid Header "Teaming agreements" line."""
    parts = []
    for r in _rows(bid):
        share: Tracked = getattr(r, "workshare")  # noqa: B009
        end: TrackedDate = getattr(r, "expiry")  # noqa: B009
        share_text = (
            str(share.marker.value) if share.value is None
            else f"{(share.value * 100).normalize():f} %" + (
                f" ({share.marker.value})" if share.marker is not Marker.NONE else "")
        )  # fmt: skip
        expiry_text = end.value.isoformat() if end.value is not None else str(end.marker.value)
        parts.append(f"{r.agreement_type} with {r.partner_name} ({r.partner_role}): "
                     f"workshare {share_text}, expires {expiry_text}")  # fmt: skip
    return "; ".join(parts)
