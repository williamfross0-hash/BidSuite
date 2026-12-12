"""9.7 vendor and subcontractor qualification (B52a).

9.7: "Each vendor gets qualification records, each with an evidence file, issue and expiry
dates, and checked_by ... Which records a package needs comes from its T1 rows and a company
setting, 'qualification requirements by package type'. Missing evidence is Not verified; an
expired record fails. Expiry notices go to the buyer at the 11.6 notification intervals."

- add_qualification(): a new VendorQualification (QUA-<NNNN>) for a vendor of the bid. A
  renewal is a new record; records are never edited, and the newest record of a kind for a
  vendor decides.
- need(): one needed kind for a package, with its basis (a T1 row, or the company setting
  named by the caller).
- package_state() / current(): each needed kind for each supplier the package will use (the
  suppliers of its items' Selected quotes) is Current, Expired (fails) or Not verified (no
  record, no evidence file, not checked, or expiry Unknown). current() gives release check 4
  (B52b) its result and reasons.
- expiring(): newest records that expire within a number of days, for the buyer's notices.

TODO(design): 9.7 "a company setting, 'qualification requirements by package type'" is not a
4D.3 row built in app/core (outside this block's folders): the caller passes the needed kinds
with a basis text. Recommended: a core settings block for that table, then need() seeds from it.
TODO(design): 9.7 "the vendor and subcontractor that a package will use" is not a po_package
field: built from the Selected quotes of the package's items (a supplier not on the Vendors
list cannot hold records, so it stays Not verified). po_package.recipient is free text.
TODO(design): 9.7 "Expiry notices go to the buyer at the 11.6 notification intervals":
there is no notification channel and po_package has no buyer; expiring() lists the records,
the caller passes the interval in days.
TODO(design): 9.7 gives no Qualification ID form (QUA-<NNNN>) and no kind list beyond its
bullets (QualificationKind); "checked against the contract's requirements" is the person's
check (checked_by), not a field-by-field comparison.
"""

import re
import uuid
from dataclasses import dataclass
from datetime import date, datetime
from enum import StrEnum

from django.db import transaction
from django.utils import timezone

from app.core.audit import audit_context
from app.estimating.transitions import file_of
from app.purchasing.flowdowns import _open
from app.purchasing.models import (
    PackageQualification,
    PoPackage,
    PurchasingItem,
    QualificationKind,
    Quote,
    Vendor,
    VendorQualification,
)
from app.rules.contracts import Marker
from app.rules.tracked import TrackedDate

SOURCE = "Vendor qualification"  # change_log source (6.1)
PREFIX = "QUA-"
_NUMBER = re.compile(r"QUA-(\d+)\Z")


class QualificationRefused(ValueError):
    """No such vendor, package or file on this bid, or a check without evidence."""


class QualState(StrEnum):
    CURRENT = "Current"
    EXPIRED = "Expired"
    NOT_VERIFIED = "Not verified"


@dataclass(frozen=True)
class QualRow:
    """One needed kind for one supplier of the package, and its state."""

    supplier: str
    vendor_id: str | None
    kind: str
    state: QualState
    reason: str
    qualification_id: str = ""


def _today(today: date | None) -> date:
    return timezone.localdate() if today is None else today


def _day(value: date | datetime) -> date:
    return value.date() if isinstance(value, datetime) else value


def add_qualification(
    bid_id: uuid.UUID,
    vendor_id: str,
    kind: QualificationKind,
    *,
    by: str,
    issued: TrackedDate,
    expires: TrackedDate,
    covers: str = "",
    evidence_file_id: str | None = None,
    checked: bool = False,
) -> VendorQualification:
    """Record one qualification of a vendor; checked=True records the person as checked_by."""
    bid, user = _open(bid_id, by)
    if not Vendor.objects.filter(bid=bid, vendor_id=vendor_id).exists():
        raise QualificationRefused(f"{vendor_id} is not a vendor of this bid")
    evidence = None
    if evidence_file_id:
        evidence = file_of(bid, evidence_file_id)
        if evidence is None:
            raise QualificationRefused("the evidence must be a current file of this bid")
    if checked and evidence is None:
        raise QualificationRefused("a qualification is checked against its evidence file")
    with transaction.atomic(), audit_context(person=by, source=SOURCE):
        ids = VendorQualification.objects.filter(bid=bid).values_list("qualification_id", flat=True)
        numbers = [int(m.group(1)) for i in ids if (m := _NUMBER.match(i))]
        row = VendorQualification(
            bid=bid,
            qualification_id=f"{PREFIX}{max(numbers, default=0) + 1:04d}",
            vendor_id=vendor_id,
            kind=QualificationKind(kind).value,
            covers=covers.strip(),
            evidence=evidence,
            checked_by=str(user.pk) if checked else "",
            created_by=user,
        )
        setattr(row, "issued", issued)  # noqa: B010 (TrackedDateField)
        setattr(row, "expires", expires)  # noqa: B010
        row.save()
        return row


def need(
    bid_id: uuid.UUID,
    package_id: str,
    kind: QualificationKind,
    *,
    by: str,
    source_req_id: str | None = None,
    basis: str = "",
) -> PackageQualification:
    """Record that the package needs a kind of record (9.7), from a T1 row or a setting."""
    bid, user = _open(bid_id, by)
    if not PoPackage.objects.filter(bid=bid, package_id=package_id).exists():
        raise QualificationRefused(f"{package_id} is not a package of this bid")
    text = f"T1 {source_req_id}" if source_req_id else basis.strip()
    if not text:
        raise QualificationRefused("a needed record names its T1 row or the company setting")
    with transaction.atomic(), audit_context(person=by, source=SOURCE):
        found = PackageQualification.objects.filter(
            bid=bid, package_id=package_id, kind=QualificationKind(kind).value
        ).first()
        if found is not None:
            return found
        return PackageQualification.objects.create(
            bid=bid, package_id=package_id, kind=QualificationKind(kind).value,
            source_req_id=source_req_id, basis=text, created_by=user,
        )  # fmt: skip


def state(row: VendorQualification | None, today: date | None = None) -> tuple[QualState, str]:
    """One record's state: an expired record fails; anything unproven is Not verified."""
    if row is None:
        return QualState.NOT_VERIFIED, "no record"
    expires: TrackedDate = getattr(row, "expires")  # noqa: B009 (TrackedDateField)
    if expires.value is not None and _day(expires.value) < _today(today):
        return QualState.EXPIRED, f"expired {_day(expires.value).isoformat()}"
    if row.evidence_id is None:
        return QualState.NOT_VERIFIED, "no evidence file"
    if not row.checked_by:
        return QualState.NOT_VERIFIED, "not checked"
    if expires.marker is not Marker.NONE and expires.marker is not Marker.NOT_APPLICABLE:
        return QualState.NOT_VERIFIED, f"expiry date {expires.marker}"
    return QualState.CURRENT, ""


def newest(bid_id: uuid.UUID, vendor_id: str, kind: str) -> VendorQualification | None:
    return (
        VendorQualification.objects.filter(bid_id=bid_id, vendor_id=vendor_id, kind=kind)
        .order_by("-created_at", "-qualification_id")
        .first()
    )


def suppliers(bid_id: uuid.UUID, package_id: str) -> list[tuple[str, str | None]]:
    """(supplier name, vendor ID or None) of the Selected quotes of the package's items."""
    chosen = PurchasingItem.objects.filter(
        bid_id=bid_id, package_id=package_id, selected_quote_id__isnull=False
    ).values_list("selected_quote_id", flat=True)
    found: dict[str, str | None] = {}
    for q in Quote.objects.filter(bid_id=bid_id, quote_id__in=list(chosen)).order_by("quote_id"):
        found.setdefault(q.supplier_name, q.vendor_id)
    return sorted(found.items())


def package_state(bid_id: uuid.UUID, package_id: str, today: date | None = None) -> list[QualRow]:
    """Every needed kind for every supplier the package uses (9.7)."""
    kinds = list(
        PackageQualification.objects.filter(bid_id=bid_id, package_id=package_id)
        .order_by("kind")
        .values_list("kind", flat=True)
    )
    used = suppliers(bid_id, package_id)
    if kinds and not used:
        return [QualRow("", None, k, QualState.NOT_VERIFIED, "no Selected supplier") for k in kinds]
    rows = []
    for name, vendor_id in used:
        for kind in kinds:
            if vendor_id is None:
                rows.append(QualRow(name, None, kind, QualState.NOT_VERIFIED,
                                    "supplier is not on the Vendors list"))  # fmt: skip
                continue
            record = newest(bid_id, vendor_id, kind)
            st, why = state(record, today)
            rows.append(QualRow(name, vendor_id, kind, st, why,
                                record.qualification_id if record else ""))  # fmt: skip
    return rows


def current(
    bid_id: uuid.UUID, package_id: str, today: date | None = None
) -> tuple[bool, list[str]]:
    """Release check 4 (9.8): every needed record Current; else the reasons, one per row."""
    reasons = [
        f"{r.supplier or 'package'}: {r.kind} {r.state}" + (f" ({r.reason})" if r.reason else "")
        for r in package_state(bid_id, package_id, today)
        if r.state is not QualState.CURRENT
    ]
    return not reasons, reasons


def expiring(
    bid_id: uuid.UUID, within_days: int, today: date | None = None
) -> list[VendorQualification]:
    """Newest records per vendor and kind that expire within the days given (buyer notices)."""
    day = _today(today)
    latest: dict[tuple[str, str], VendorQualification] = {}
    for row in VendorQualification.objects.filter(bid_id=bid_id).order_by(
        "created_at", "qualification_id"
    ):
        latest[(row.vendor_id, row.kind)] = row
    out = []
    for row in latest.values():
        expires: TrackedDate = getattr(row, "expires")  # noqa: B009
        if expires.value is not None and 0 <= (_day(expires.value) - day).days <= within_days:
            out.append(row)
    return sorted(out, key=lambda r: r.qualification_id)
