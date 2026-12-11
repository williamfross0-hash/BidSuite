"""Vendors sheet and the Search_Mode guard (design 9.2, 9.2a Vendors, 9.2b vendor; B43).

add_vendor() / update_vendor() keep the Vendors list. Use (and approval) is set only from an
explicit user list or documented authorization (Purchasing §7), so these are a person's
actions on the bid's team; researched suppliers are never added here (9.2a).
record_sam_check() records a SAM.gov check that a person did on SAM.gov (the AI does not
certify it; unchecked = Not verified).

search_gate() is the 9.2a guard every supplier search runs first (PUR-01, B46): if
Vendors!B2 is blank or not one of the three Search_Mode values it logs one Exception
("Search_Mode blank or invalid"), changes nothing else and returns None, so no supplier
search runs and the mode is never broadened (AT-P3). value is the B2 cell of an uploaded
workbook (B45 re-upload); None reads the stored mode.

TODO(design): 9.2a/9.2b fix no Vendor ID form; built: VEN-<NNNN>. 9.2a gives no category,
priority or owner for the Search_Mode Exception; built: category blank, HOLD No, owner =
the person whose action was refused.
TODO(design): "Recorded scope limits research" (9.2a) gives no rule for matching a scope to
an item; scope is stored, not yet applied (PUR-01, B46).
"""

import re
import uuid
from datetime import date

from django.db import transaction
from django.utils import timezone

from app.core.audit import audit_context
from app.core.models import User
from app.estimating.models import Bid
from app.purchasing.contracts import ExceptionSource, PurchasingStartRefused, SearchMode
from app.purchasing.exceptions import next_issue_id
from app.purchasing.initialbuild import _bid, _person
from app.purchasing.models import USE_VALUES, PurchasingException, PurchasingWorkbook, Vendor

SOURCE = "Vendors"
INVALID_MODE = "Search_Mode blank or invalid"
SAM_EXCLUDED = "Excluded"  # sam_exclusion_status that counts as an exclusion (TODO above)
US_VERIFIED, NOT_IN_US = "Verified", "Not in US"
VENDOR_PREFIX = "VEN-"
_NUMBER = re.compile(rf"^{VENDOR_PREFIX}(\d+)$")
_FIXED = {"bid", "bid_id", "vendor_id", "pk", "created_by", "created_at"}
_SAM = {"sam_registration_status", "sam_exclusion_status", "sam_checked_date", "sam_checked_by"}


def workbook(bid: Bid) -> PurchasingWorkbook:
    book = PurchasingWorkbook.objects.filter(bid=bid).first()
    if book is None:
        raise PurchasingStartRefused("Purchasing has not been started on this bid")
    return book


def log_exception(bid: Bid, user: User, description: str, **fields: object) -> PurchasingException:
    """A new Exception (source New) raised by a Purchasing rule."""
    exc = PurchasingException(
        bid=bid,
        issue_id=next_issue_id(bid),
        source_kind=ExceptionSource.NEW.value,
        description=description,
        raised_on=timezone.localdate(),
        created_by=user,
        **fields,
    )
    exc.save(force_insert=True)
    return exc


def gate(bid: Bid, user: User, value: str | None = None) -> SearchMode | None:
    """The guard inside a caller's transaction; one open Exception, never repeated."""
    raw = workbook(bid).search_mode if value is None else value
    if raw in {m.value for m in SearchMode}:
        return SearchMode(raw)
    open_one = PurchasingException.objects.filter(bid=bid, description=INVALID_MODE).exclude(
        status="Closed"
    )
    if not open_one.exists():
        log_exception(
            bid,
            user,
            INVALID_MODE,
            evidence=f"Vendors!B2 = {raw!r}",
            consequence="No supplier search runs; existing research is kept",
            action_needed="Choose one of the three Search_Mode values in Vendors!B2",
            owner=str(user.pk),
        )
    return None


def search_gate(bid_id: uuid.UUID, *, by: str, value: str | None = None) -> SearchMode | None:
    """The Search_Mode in force, or None (Exception logged) when B2 is blank or invalid."""
    bid = _bid(bid_id)
    user = _person(bid, by)
    with transaction.atomic(), audit_context(person=by, source=SOURCE):
        return gate(bid, user, value)


def set_search_mode(bid_id: uuid.UUID, mode: SearchMode, *, by: str) -> None:
    """A person chooses Vendors!B2 (only the three values can be chosen)."""
    bid = _bid(bid_id)
    user = _person(bid, by)
    with transaction.atomic(), audit_context(person=by, source=SOURCE):
        book = workbook(bid)
        book.search_mode = SearchMode(mode).value
        book.updated_by = user
        book.save()


def next_vendor_id(bid: Bid) -> str:
    ids = Vendor.objects.filter(bid=bid).values_list("vendor_id", flat=True)
    numbers = [int(m.group(1)) for i in ids if (m := _NUMBER.match(i))]
    return f"{VENDOR_PREFIX}{max(numbers, default=0) + 1:04d}"


def _apply(vendor: Vendor, fields: dict[str, object]) -> None:
    bad = set(fields) & (_FIXED | _SAM)
    unknown = {f for f in fields if not hasattr(vendor, f)}
    if bad or unknown:
        raise ValueError(f"fields not editable here: {sorted(bad | unknown)}")
    if fields.get("use_flag") not in (None, *USE_VALUES):
        raise ValueError("Use is Use, Do not use or blank")
    for name, value in fields.items():
        setattr(vendor, name, value)


def add_vendor(bid_id: uuid.UUID, legal_name: str, *, by: str, **fields: object) -> Vendor:
    """Add a row to the Vendors list (from the user's list or documented authorization)."""
    bid = _bid(bid_id)
    user = _person(bid, by)
    with transaction.atomic(), audit_context(person=by, source=SOURCE):
        workbook(bid)
        vendor = Vendor(bid=bid, vendor_id=next_vendor_id(bid), legal_name=legal_name)
        _apply(vendor, fields)
        vendor.created_by = user
        vendor.save(force_insert=True)
        return vendor


def update_vendor(bid_id: uuid.UUID, vendor_id: str, *, by: str, **fields: object) -> Vendor:
    """Edit a Vendors row (Vendor ID and the SAM.gov check are not edited here)."""
    bid = _bid(bid_id)
    user = _person(bid, by)
    with transaction.atomic(), audit_context(person=by, source=SOURCE):
        vendor = Vendor.objects.select_for_update().get(bid=bid, vendor_id=vendor_id)
        _apply(vendor, fields)
        vendor.updated_by = user
        vendor.save()
        return vendor


def record_sam_check(
    bid_id: uuid.UUID, vendor_id: str, *, registration: str, exclusion: str, checked: date,
    by: str,
) -> Vendor:  # fmt: skip
    """Record the person's SAM.gov check (sam_checked_by = that person)."""
    bid = _bid(bid_id)
    user = _person(bid, by)
    with transaction.atomic(), audit_context(person=by, source=SOURCE):
        vendor = Vendor.objects.select_for_update().get(bid=bid, vendor_id=vendor_id)
        vendor.sam_registration_status = registration
        vendor.sam_exclusion_status = exclusion
        vendor.sam_checked_date = checked
        vendor.sam_checked_by = str(user.pk)
        vendor.updated_by = user
        vendor.save()
        return vendor


def names(vendor: Vendor) -> set[str]:
    """The seller's legal and trading names, folded for matching aliases."""
    raw = [vendor.legal_name, *vendor.trading_names.splitlines()]
    return {n.strip().casefold() for n in raw if n.strip()}


def do_not_use(bid: Bid, supplier_name: str) -> Vendor | None:
    """The Do not use vendor this supplier name (or alias) belongs to, if any (§7)."""
    key = supplier_name.strip().casefold()
    for vendor in Vendor.objects.filter(bid=bid, use_flag="Do not use"):
        if key in names(vendor):
            return vendor
    return None
