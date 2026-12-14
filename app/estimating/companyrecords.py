"""Company records for management reports A4 and A5 (block B70c; design 7.9b records
backlog_entry and company_credential, 5.1).

- record_backlog(): "A Bid Manager enters the backlog figure with an as-of date" (7.9b A4).
  Each entry is a new backlog_entry row; the newest as-of date is in effect (backlog()).
  Blank is refused (there is nothing to enter); 0 is Known zero and needs a reason (5.1).
- record_credential(): one company_credential (kind, holder, issuer, number, issue date,
  expiry or re-check date, Document ID, owner) for the A5 records that no 4D.3 company setting
  holds: insurance certificates, the surety letter, quality and VR certificates, other. A
  renewal is a new row; the row it replaces is marked superseded, never edited or deleted.
- credentials(): the current (not superseded) credentials.

TODO(design): 7.9b names no designation for company_credential: Bid Managers (who run A5) and
Administrators (who keep the 4D.3 company settings) may record them. 7.9b "VR certificates":
"VR" is not explained in the sections read; kept as the kind "VR certificate". "Document ID"
is a T2 ID of a bid (7.4c); a company record has no bid, so it is kept as text ("" = Unknown).
No entry page for credentials yet (service only); the backlog form is on the Reports page.
"""

import re
import uuid
from datetime import date
from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from app.core.access import is_administrator
from app.core.audit import audit_context
from app.core.models import User
from app.estimating.models import BacklogEntry, CompanyCredential, CredentialKind
from app.estimating.reports import is_bid_manager
from app.rules.contracts import Marker
from app.rules.tracked import Tracked, TrackedDate

MONEY_RE = re.compile(r"^\d+(\.\d{1,4})?$")
BACKLOG_SOURCE = "Backlog entered by a Bid Manager"
CREDENTIAL_SOURCE = "Company credential"


class RecordRefused(Exception):
    """The entry is refused; the message says why."""


def _money(text: str, reason: str) -> Tracked:
    text = text.strip().replace(",", "").removeprefix("$")
    if not MONEY_RE.match(text):
        raise RecordRefused("Backlog: enter dollars, for example 4500000.")
    value = Decimal(text)
    if value == 0:
        if not reason.strip():
            raise RecordRefused("A backlog of 0 is Known zero: give the reason.")
        return Tracked.known_zero(reason.strip())
    return Tracked(value, Marker.NONE)


def record_backlog(
    user: User, amount: str, as_of: date, reason: str = "", today: date | None = None
) -> BacklogEntry:
    """A Bid Manager enters the backlog figure with its as-of date (7.9b A4)."""
    if not is_bid_manager(user):
        raise RecordRefused("Only a User holding the Bid Manager designation enters the backlog.")
    if as_of > (today or timezone.localdate()):
        raise RecordRefused("The as-of date cannot be in the future.")
    value = _money(amount, reason)
    value = Tracked(value.value, value.marker, BACKLOG_SOURCE, as_of, value.reason)
    with transaction.atomic(), audit_context(person=str(user.pk), source="user", reason="backlog"):
        entry = BacklogEntry(as_of=as_of, created_by=user)
        setattr(entry, "amount", value)  # noqa: B010 (TrackedField property)
        entry.save()
    return entry


def backlog() -> BacklogEntry | None:
    """The backlog entry in effect: the newest as-of date (then the newest entry)."""
    return BacklogEntry.objects.order_by("-as_of", "-created_at").first()


def _date(value: date | None) -> TrackedDate:
    if value is None:
        return TrackedDate.unknown("no date recorded")
    return TrackedDate(value, Marker.NONE, CREDENTIAL_SOURCE)


def record_credential(
    user: User,
    kind: str,
    *,
    holder: str = "",
    issuer: str = "",
    number: str = "",
    issued: date | None = None,
    expires: date | None = None,
    document_id: str = "",
    owner: User | None = None,
    replaces: uuid.UUID | None = None,
) -> CompanyCredential:
    """Add a company credential; a renewal names the row it replaces (marked superseded)."""
    if not (is_bid_manager(user) or is_administrator(user)):
        raise RecordRefused("Only a Bid Manager or an Administrator records company credentials.")
    if kind not in CredentialKind.values:
        raise RecordRefused("Choose a kind from the list.")
    if issued and expires and expires < issued:
        raise RecordRefused("The expiry or re-check date cannot be before the issue date.")
    old = None
    if replaces is not None:
        old = CompanyCredential.objects.filter(pk=replaces, superseded_by=None).first()
        if old is None:
            raise RecordRefused("The record to replace is not a current company credential.")
    with (
        transaction.atomic(),
        audit_context(person=str(user.pk), source="user", reason="company credential"),
    ):
        row = CompanyCredential(
            kind=kind,
            holder=holder.strip(),
            issuer=issuer.strip(),
            number=number.strip(),
            document_id=document_id.strip(),
            owner=owner,
            created_by=user,
        )
        setattr(row, "issued", _date(issued))  # noqa: B010 (TrackedDateField property)
        setattr(row, "expires", _date(expires))  # noqa: B010
        row.save()
        if old is not None:
            old.superseded_by = row
            old.updated_by = user
            old.save()
    return row


def credentials() -> list[CompanyCredential]:
    """Every current company credential, oldest first."""
    rows = CompanyCredential.objects.filter(superseded_by=None).select_related("owner")
    return list(rows.order_by("created_at", "credential_id"))
