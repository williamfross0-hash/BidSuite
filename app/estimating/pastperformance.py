"""Past performance (design 7.14, block B72a).

"A company record per contract (customer, contract number, value, period, scope, point of
contact and the date the contact agreed to be named, any rating the customer issued with its
evidence, and relevance tags). A bid links the records it cites; T11 can list them as a
reference volume. Ratings are entered from evidence, never estimated."

- record(): a Bid Manager or an Administrator adds a record; a correction names the record it
  replaces, which is marked superseded (never edited or deleted).
- records(tag=""): the current records, optionally with one relevance tag.
- cite(): the bid team cites a current record on the bid; a T11 package_item row (volume
  "Past performance") is made on the bid's latest version, so the cited record appears in T11.
- cited(bid): the bid's citations with their records.

TODO(design): 7.14 names no designation for past-performance records: Bid Managers and
Administrators (who keep company records, as company_credential in B70c). No entry page yet
(service only, like the other 7.14 records).
TODO(design): 7.14/7.4c give no T11 Package Item ID format or volume name for the reference
volume: PP-<NNN> per bid, volume "Past performance", format "Reference"; page limit and
copies Unknown (7.4c "+ _m").
TODO(design): 7.14 gives no rating scale: the rating is the customer's own wording (text).
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from datetime import date

from django.db import transaction

from app.core.access import is_administrator
from app.core.audit import audit_context
from app.core.models import User
from app.estimating import release
from app.estimating.grids import GridInputError, team_people
from app.estimating.models import Bid, PackageItem, PastPerformance, PastPerformanceCitation
from app.estimating.reports import is_bid_manager
from app.rules.contracts import Marker
from app.rules.tracked import Tracked, TrackedDate

SOURCE = "Past performance record (7.14)"
VOLUME = "Past performance"
FORMAT = "Reference"


class RecordRefused(Exception):
    """The entry is refused; the message says why."""


def _date(value: date | None, what: str) -> TrackedDate:
    if value is None:
        return TrackedDate.unknown(f"{what} not entered")
    return TrackedDate(value, Marker.NONE, SOURCE)


def _value(value: Tracked | None) -> Tracked:
    if value is None:
        return Tracked.unknown("contract value not entered")
    if value.value is not None and value.value < 0:
        raise RecordRefused("The contract value cannot be negative.")
    return value


def record(
    user: User,
    *,
    customer: str,
    contract_number: str,
    value: Tracked | None = None,
    period_start: date | None = None,
    period_end: date | None = None,
    scope: str = "",
    poc_name: str = "",
    poc_contact: str = "",
    poc_agreed: date | None = None,
    rating: str = "",
    rating_evidence: str = "",
    relevance_tags: Iterable[str] = (),
    replaces: uuid.UUID | None = None,
) -> PastPerformance:
    """Add a past-performance record. Blank or None is Unknown, never a guess."""
    if not (is_bid_manager(user) or is_administrator(user)):
        raise RecordRefused("Only a Bid Manager or an Administrator records past performance.")
    if not customer.strip() or not contract_number.strip():
        raise RecordRefused("The customer and the contract number are required.")
    if rating.strip() and not rating_evidence.strip():
        raise RecordRefused("A rating is entered from the customer's evidence: name it.")
    if period_start and period_end and period_end < period_start:
        raise RecordRefused("The period end cannot be before its start.")
    old = None
    if replaces is not None:
        old = PastPerformance.objects.filter(pk=replaces, superseded_by=None).first()
        if old is None:
            raise RecordRefused("The record to replace is not a current past-performance record.")
    tags = sorted({t.strip() for t in relevance_tags if t.strip()})
    row = PastPerformance(
        customer=customer.strip(),
        contract_number=contract_number.strip(),
        scope=scope.strip(),
        poc_name=poc_name.strip(),
        poc_contact=poc_contact.strip(),
        rating=rating.strip(),
        rating_evidence=rating_evidence.strip(),
        relevance_tags=tags,
        created_by=user,
    )
    setattr(row, "value", _value(value))  # noqa: B010 (TrackedField property)
    setattr(row, "period_start", _date(period_start, "period start"))  # noqa: B010
    setattr(row, "period_end", _date(period_end, "period end"))  # noqa: B010
    setattr(row, "poc_agreed", _date(poc_agreed, "date the contact agreed"))  # noqa: B010
    with transaction.atomic(), audit_context(person=str(user.pk), source="user", reason=SOURCE):
        row.save()
        if old is not None:
            old.superseded_by, old.updated_by = row, user
            old.save()
    return row


def records(tag: str = "") -> list[PastPerformance]:
    """The current records (not superseded), by customer; with tag, only those tagged so."""
    rows = PastPerformance.objects.filter(superseded_by=None).order_by("customer", "created_at")
    return [r for r in rows if not tag or tag in r.relevance_tags]


def _next_id(bid: Bid) -> str:
    taken = set(PackageItem.objects.filter(bid=bid).values_list("pkg_item_id", flat=True))
    n = 1
    while f"PP-{n:03d}" in taken:
        n += 1
    return f"PP-{n:03d}"


def item_text(row: PastPerformance) -> str:
    """The T11 Package Item text for a cited record."""
    return f"Past performance: {row.customer}, contract {row.contract_number}"


def cite(bid: Bid, record_id: uuid.UUID | str, *, by: User) -> PastPerformanceCitation:
    """The bid team cites a current record; it is listed in T11 on the latest version."""
    if by.pk not in {u.pk for u in team_people(bid)}:
        raise GridInputError({"": "only the bid team cites past performance"})
    row = PastPerformance.objects.filter(pk=record_id, superseded_by=None).first()
    if row is None:
        raise GridInputError({"record_id": "not a current past-performance record"})
    if PastPerformanceCitation.objects.filter(bid=bid, record=row).exists():
        raise GridInputError({"record_id": "this record is already cited on the bid"})
    version = release.latest_version(bid)
    if version is None:
        raise GridInputError({"": "the bid has no version"})
    pkg_item_id = _next_id(bid)
    item = PackageItem(bid=bid, version=version, pkg_item_id=pkg_item_id, item=item_text(row),
                       volume=VOLUME, format=FORMAT, prepared_by=by, created_by=by)  # fmt: skip
    for name in ("page_limit", "copies"):
        setattr(item, f"{name}_m", Marker.UNKNOWN.value)
    with transaction.atomic(), audit_context(person=str(by.pk), source="user", reason=SOURCE):
        item.save()
        return PastPerformanceCitation.objects.create(
            bid=bid, record=row, version=version, pkg_item_id=pkg_item_id, created_by=by
        )


def cited(bid: Bid) -> list[PastPerformanceCitation]:
    """The bid's citations, oldest first, with their records."""
    return list(
        PastPerformanceCitation.objects.filter(bid=bid)
        .select_related("record")
        .order_by("created_at")
    )
