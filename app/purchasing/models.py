"""Purchasing tables (design 9.1, 9.2, 9.2a, 9.2b; B42a).

PurchasingWorkbook is the bid's Purchasing header (mode, Search_Mode, workbook version).
PoPackage is 9.2b po_package; PurchasingItem is 9.2b purchasing_item, one row per Item ID
(the Purchasing sheet). PurchasingException and ExceptionLink are 9.2b purchasing_exception
and exception_link (the Exceptions sheet; B42b). Keys are (bid_id, own text ID) and every
reference carries bid_id, so a record can only point at records of the same bid (9.2b);
the composite FOREIGN KEYs a ForeignObject does not create are added by migrations 0001
and 0002. Vendor and Quote are 9.2b vendor and quote (the Vendors and Quotes sheets; B43,
migration 0003). Submittal, SubmittalEvent and ItemSubmittal are 9.2b submittal,
submittal_event and item_submittal (the Submittals sheet with the 9.6 deliverable types; B44a,
migration 0004). Flowdown is 9.2b flowdown (the Flowdowns sheet; B44b, migration 0005).
QuotePrice and ItemSchedule are side tables for the 9.2a Quotes price/delivery groups and the
Purchasing schedule durations (B45b, migration 0007), so quote and purchasing_item are not
rebuilt. VendorQualification, PackageQualification and AwardRecord are the 9.7 qualification
records, a package's needed kinds and the 9.8 award record (B52a, migration 0011).
PoReleaseCheck and SubCmmc are the 9.8 release checklist marks and a sub's CMMC record (B52b,
migration 0012). PoRelease (issuance evidence and releaser) and PlanGoal (9.4 subcontracting
plan goals) are B53a's (migration 0014).
Rows are stamped, never deleted
(Stamped) and change-logged (B12).

TODO(design): 9.2b has no table for the workbook header (9.2a control block: mode,
Search_Mode, workbook version); purchasing_workbook here, one row per bid.
TODO(design): 9.2b names recommended/selected/estimate_basis_quote_id FKs to quote; the
quote table is B43's, so they are text here and B43 adds the deferred FKs.
TODO(design): 9.2a lists more purchasing_item fields ("remaining 9.2a Purchasing fields
omitted", 9.2b); built: Identification, Quantities and the 9.2b DDL columns. The Technical,
Schedule and Quote-summary groups are left to the blocks that fill them (B43, B44, B46).
"""

import uuid
from enum import StrEnum
from typing import Any

from django.db import models
from django.db.models import Q

from app.estimating.models import Bid, ItemLink, Stamped
from app.purchasing.contracts import (
    DEFAULT_SEARCH_MODE,
    SLOT_NOT_APPLICABLE,
    CitationRecord,
    EvidenceType,
    ExceptionSource,
    ExceptionStatus,
    FallbackReason,
    FlowdownApplies,
    HoldReason,
    LinkedRecord,
    ListedStatus,
    PackageKind,
    PurchasingMode,
    QuantityBasis,
    RecipientType,
    ResearchAction,
    Responsibility,
    SearchMode,
    SourceRestriction,
    SourcingCategory,
    SubmittalEventKind,
    SubmittalNormalized,
)
from app.rules.fields import TrackedDateField, TrackedField
from app.rules.status import PoStatus, SubmittalStatus


def _values(enum: Any) -> list[str]:
    return sorted(e.value for e in enum)  # sorted: a stable CHECK for makemigrations (B27a)


def _same_bid(model: str, column: str, target: str) -> models.ForeignObject[Any, Any]:
    """ForeignObject on (bid, <column>) → <model> (bid, <target>); the composite FOREIGN
    KEY is added by the migration (9.2b "every reference carries bid_id")."""
    return models.ForeignObject(
        model,
        on_delete=models.PROTECT,
        null=True,
        related_name="+",
        from_fields=("bid", column),
        to_fields=("bid", target),
    )


class PurchasingWorkbook(Stamped):
    """The bid's Purchasing workbook (4A "one-click start"; 9.2a control block).

    bid_type is the bid's confirmed bid type when Purchasing started (9.1: screens and
    flowdown seeds are chosen from it). version increments on every export (9.2a, B45).
    """

    bid = models.OneToOneField(
        Bid, on_delete=models.PROTECT, primary_key=True, related_name="purchasing"
    )
    mode = models.TextField(default=PurchasingMode.INITIAL_BUILD.value)
    search_mode = models.TextField(default=DEFAULT_SEARCH_MODE.value)
    version = models.PositiveIntegerField(default=0)
    bid_type = models.TextField()

    class Meta:
        db_table = "purchasing_workbook"
        constraints = [
            models.CheckConstraint(
                condition=Q(mode__in=_values(PurchasingMode)), name="purchasing_workbook_mode"
            ),
            models.CheckConstraint(  # blank or invalid is logged and kept (9.2a guard, B43)
                condition=Q(search_mode__in=["", *_values(SearchMode)]),
                name="purchasing_workbook_search_mode",
            ),
        ]

    def __str__(self) -> str:
        return f"bid {self.bid_id} purchasing workbook"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


class PoPackage(Stamped):
    """9.2b po_package: one PO or subcontract package, key (bid_id, package_id).
    release_approval_id and issuance_evidence_attachment_id stay text until the
    approval_record and release blocks (B52) use them."""

    pk = models.CompositePrimaryKey("bid", "package_id")
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="po_packages")
    package_id = models.TextField()
    kind = models.TextField()
    title = models.TextField(blank=True, default="")
    recipient = models.TextField(blank=True, default="")
    status = models.TextField(default=PoStatus.HOLD.value)
    release_approval_id = models.TextField(null=True, blank=True)  # noqa: DJ001 (9.2b DDL)
    issuance_evidence_attachment_id = models.TextField(null=True, blank=True)  # noqa: DJ001 (9.2b DDL)

    class Meta:
        db_table = "po_package"
        constraints = [
            models.CheckConstraint(condition=~Q(package_id=""), name="po_package_id_filled"),
            models.CheckConstraint(
                condition=Q(kind__in=_values(PackageKind)), name="po_package_kind"
            ),
            models.CheckConstraint(
                condition=Q(status__in=_values(PoStatus)), name="po_package_status"
            ),
        ]

    def __str__(self) -> str:
        return f"bid {self.bid_id} package {self.package_id}"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


class PurchasingItem(Stamped):
    """9.2b purchasing_item: the Purchasing sheet row of one Item ID (9.2a §6).

    item_id is the takeoff or estimate Item ID, or a new -PUR item (6.2, 9.1); item and
    parent → core.Item, package → po_package, mandatory_seller_req → compliance_req (T1),
    estimate_level → quote_level (T7), all on (bid, …). documented_qty is the source
    quantity in base_unit; override_qty is kept separate from it (9.2a Quantities).
    basis_amount is the basis-of-estimate amount carried from the estimate (9.2a Decision
    and cost). purchase_status follows the 5.3 PO / subcontract machine.
    """

    pk = models.CompositePrimaryKey("bid", "item_id")
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="purchasing_items")
    item_id = models.TextField()
    item = _same_bid("core.Item", "item_id", "item_id")
    takeoff_rev = models.TextField(blank=True, default="")
    parent_item_id = models.TextField(null=True, blank=True)  # noqa: DJ001 (9.2b FK item)
    parent = _same_bid("core.Item", "parent_item_id", "item_id")
    active = models.BooleanField(default=True)
    research_action = models.TextField(null=True, blank=True)  # noqa: DJ001 (9.2b DDL)
    description = models.TextField()
    trade = models.TextField(blank=True, default="")
    spec_section = models.TextField(blank=True, default="")
    sheet_detail = models.TextField(blank=True, default="")
    equipment_tag = models.TextField(blank=True, default="")
    location = models.TextField(blank=True, default="")
    bid_item = models.TextField(blank=True, default="")  # CLIN or bid item
    work_package = models.TextField(blank=True, default="")
    alternate = models.TextField(blank=True, default="")  # base / option / alternate
    responsibility = models.TextField(null=True, blank=True)  # noqa: DJ001 (9.2b DDL)
    package_id = models.TextField(null=True, blank=True)  # noqa: DJ001 (9.2b FK po_package)
    package = _same_bid("purchasing.PoPackage", "package_id", "package_id")
    include_in_estimate = models.BooleanField(null=True, blank=True)
    include_reason = models.TextField(blank=True, default="")
    documented_qty = TrackedField()
    base_unit = models.TextField(blank=True, default="")
    quantity_basis = models.TextField(null=True, blank=True)  # noqa: DJ001 (None = Unknown)
    confidence = models.TextField(blank=True, default="")
    allowance_qty = TrackedField()
    committed_qty = TrackedField()
    override_qty = TrackedField()
    override_reason = models.TextField(blank=True, default="")
    recommended_quote_id = models.TextField(null=True, blank=True)  # noqa: DJ001 (FK quote, B43)
    selected_quote_id = models.TextField(null=True, blank=True)  # noqa: DJ001 (FK quote, B43)
    estimate_basis_quote_id = models.TextField(null=True, blank=True)  # noqa: DJ001 (FK quote, B43)
    # B45a: the same keys as ForeignObjects (no column), so deleting a chosen quote is refused
    # by Django as by the composite FOREIGN KEYs of migration 0003 (9.2b RESTRICT, AT-P11).
    recommended_quote = _same_bid("purchasing.Quote", "recommended_quote_id", "quote_id")
    selected_quote = _same_bid("purchasing.Quote", "selected_quote_id", "quote_id")
    estimate_basis_quote = _same_bid("purchasing.Quote", "estimate_basis_quote_id", "quote_id")
    estimate_level_id = models.TextField(null=True, blank=True)  # noqa: DJ001 (9.2b FK quote_level)
    estimate_level = _same_bid("estimating.QuoteLevel", "estimate_level_id", "level_id")
    mandatory_seller_req_id = models.TextField(null=True, blank=True)  # noqa: DJ001 (9.2b FK compliance_req)
    mandatory_seller_req = _same_bid(
        "estimating.ComplianceReq", "mandatory_seller_req_id", "req_id"
    )
    basis_amount = TrackedField()
    purchase_status = models.TextField(default=PoStatus.HOLD.value)
    hold = models.BooleanField(default=False)
    notes = models.TextField(blank=True, default="")

    class Meta:
        db_table = "purchasing_item"
        constraints = [
            models.CheckConstraint(condition=~Q(item_id=""), name="purchasing_item_id_filled"),
            models.CheckConstraint(
                condition=Q(research_action__isnull=True)
                | Q(research_action__in=_values(ResearchAction)),
                name="purchasing_item_research_action",
            ),
            models.CheckConstraint(
                condition=Q(responsibility__isnull=True)
                | Q(responsibility__in=_values(Responsibility)),
                name="purchasing_item_responsibility",
            ),
            models.CheckConstraint(
                condition=Q(quantity_basis__isnull=True)
                | Q(quantity_basis__in=_values(QuantityBasis)),
                name="purchasing_item_quantity_basis",
            ),
            models.CheckConstraint(
                condition=Q(purchase_status__in=_values(PoStatus)),
                name="purchasing_item_purchase_status",
            ),
            models.CheckConstraint(  # 9.2b, Purchasing §2A: linked to its subcontract package
                condition=~Q(responsibility=Responsibility.SUBCONTRACTOR.value)
                | Q(package_id__isnull=False),
                name="purchasing_item_subcontractor_package",
            ),
        ]
        indexes = [  # 11.6: an index on every foreign key
            models.Index(fields=["bid", "parent_item_id"], name="purchasing_item_parent_idx"),
            models.Index(fields=["bid", "package_id"], name="purchasing_item_package_idx"),
            models.Index(fields=["bid", "estimate_level_id"], name="purchasing_item_level_idx"),
            models.Index(fields=["bid", "mandatory_seller_req_id"], name="purchasing_item_req_idx"),
        ]

    def __str__(self) -> str:
        return f"bid {self.bid_id} purchasing item {self.item_id}"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


class PurchasingException(Stamped):
    """9.2b purchasing_exception: one row of the Exceptions sheet (9.2a; B42b).

    source_kind says where the issue came from; source_rfi_id is the ORIGINAL RFI ID, never
    renumbered (Purchasing §2A), with a composite FK to rfi (bid, rfi_id) added by migration
    0002. category is one of the 9.2a sourcing categories or blank (Unknown). owner is the
    person's user ID as text (9.2b owner TEXT). review_flag is set by the 9.2b change rules.
    """

    pk = models.CompositePrimaryKey("bid", "issue_id")
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="purchasing_exceptions")
    issue_id = models.TextField()
    source_kind = models.TextField()
    source_rfi_id = models.TextField(null=True, blank=True)  # noqa: DJ001 (9.2b FK rfi)
    source_rfi = _same_bid("estimating.Rfi", "source_rfi_id", "rfi_id")
    category = models.TextField(blank=True, default="")
    description = models.TextField()
    evidence = models.TextField(blank=True, default="")
    consequence = models.TextField(blank=True, default="")
    priority = models.TextField(blank=True, default="")
    hold = models.BooleanField(default=False)
    action_needed = models.TextField(blank=True, default="")
    owner = models.TextField(blank=True, default="")
    status = models.TextField(default=ExceptionStatus.OPEN.value)
    review_flag = models.TextField(blank=True, default="")
    raised_on = models.DateField()

    class Meta:
        db_table = "purchasing_exception"
        constraints = [
            models.CheckConstraint(condition=~Q(issue_id=""), name="purchasing_exception_id"),
            models.CheckConstraint(condition=~Q(description=""), name="purchasing_exception_text"),
            models.CheckConstraint(
                condition=Q(source_kind__in=_values(ExceptionSource)),
                name="purchasing_exception_source_kind",
            ),
            models.CheckConstraint(
                condition=Q(status__in=_values(ExceptionStatus)),
                name="purchasing_exception_status",
            ),
            models.CheckConstraint(
                condition=Q(category__in=["", *_values(SourcingCategory)]),
                name="purchasing_exception_category",
            ),
            models.CheckConstraint(  # 9.2b: (source_kind = 'New') = (source_rfi_id IS NULL)
                condition=Q(source_kind=ExceptionSource.NEW.value, source_rfi_id__isnull=True)
                | (~Q(source_kind=ExceptionSource.NEW.value) & Q(source_rfi_id__isnull=False)),
                name="purchasing_exception_rfi_source",
            ),
        ]
        indexes = [  # 11.6: an index on every foreign key
            models.Index(fields=["bid", "source_rfi_id"], name="purchasing_exception_rfi_idx"),
        ]

    def __str__(self) -> str:
        return f"bid {self.bid_id} exception {self.issue_id}"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


class ExceptionLink(Stamped):
    """9.2b exception_link: an affected record ID of an Exception.

    (bid_id, record_id) is checked per record_type against the same bid by the trigger of
    migration 0005 and by references.check_reference() (9.2b; B44b).
    """

    pk = models.CompositePrimaryKey("bid", "issue_id", "record_type", "record_id")
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="+")
    issue_id = models.TextField()
    exception = models.ForeignObject(
        PurchasingException,
        on_delete=models.PROTECT,
        related_name="links",
        from_fields=("bid", "issue_id"),
        to_fields=("bid", "issue_id"),
    )
    record_type = models.TextField()
    record_id = models.TextField()

    class Meta:
        db_table = "exception_link"
        constraints = [
            models.CheckConstraint(
                condition=Q(record_type__in=_values(LinkedRecord)),
                name="exception_link_record_type",
            ),
            models.CheckConstraint(condition=~Q(record_id=""), name="exception_link_record_id"),
        ]

    def __str__(self) -> str:
        return f"bid {self.bid_id} exception {self.issue_id} → {self.record_type} {self.record_id}"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


USE_VALUES = ("Use", "Do not use")  # 9.2b vendor.use_flag; NULL = blank = not permission


class Vendor(Stamped):
    """9.2b vendor: one row of the Vendors sheet (9.2a Vendor table + SAM.gov check; B43).

    use_flag blank is not permission (the vendor is not researched); Do not use excludes the
    seller, its aliases (trading_names) and marketplace listings in every mode (Purchasing §7).
    The SAM.gov fields are recorded by a person (vendors.record_sam_check); blank = Not
    verified. Newly researched suppliers are never added here (9.2a): they are outside-list
    quotes.
    TODO(design): 9.2a gives the SAM.gov and US-presence fields no value lists; built: an
    exclusion counts only when sam_exclusion_status is "Excluded", and US presence is
    "Verified", "Not in US" or blank (Not verified).
    """

    pk = models.CompositePrimaryKey("bid", "vendor_id")
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="+")
    vendor_id = models.TextField()
    use_flag = models.TextField(null=True, blank=True)  # noqa: DJ001 (9.2b: blank ≠ permission)
    approval_status = models.TextField(blank=True, default="")
    scope = models.TextField(blank=True, default="")
    approval_basis = models.TextField(blank=True, default="")
    approver = models.TextField(blank=True, default="")
    approval_date = models.DateField(null=True, blank=True)
    search_priority = models.TextField(blank=True, default="")
    legal_name = models.TextField()
    trading_names = models.TextField(blank=True, default="")  # aliases, one per line
    vendor_type = models.TextField(blank=True, default="")  # manufacturer / distributor
    product_categories = models.TextField(blank=True, default="")
    represented_brands = models.TextField(blank=True, default="")
    distributor_evidence = models.TextField(blank=True, default="")
    website = models.TextField(blank=True, default="")
    us_presence = models.TextField(blank=True, default="")
    street = models.TextField(blank=True, default="")
    city = models.TextField(blank=True, default="")
    state = models.TextField(blank=True, default="")
    zip_code = models.TextField(blank=True, default="")
    country = models.TextField(blank=True, default="")
    sam_registration_status = models.TextField(blank=True, default="")
    sam_exclusion_status = models.TextField(blank=True, default="")
    sam_checked_date = models.DateField(null=True, blank=True)
    sam_checked_by = models.TextField(blank=True, default="")
    size_status = models.TextField(blank=True, default="")  # size and socioeconomic status
    size_evidence = models.TextField(blank=True, default="")
    sales_contact = models.TextField(blank=True, default="")
    contact_title = models.TextField(blank=True, default="")
    rfq_email = models.TextField(blank=True, default="")
    telephone = models.TextField(blank=True, default="")
    alternate_contact = models.TextField(blank=True, default="")
    rfq_url = models.TextField(blank=True, default="")
    payment_terms = models.TextField(blank=True, default="")
    shipping_terms = models.TextField(blank=True, default="")
    last_verified = models.DateField(null=True, blank=True)
    source = models.TextField(blank=True, default="")
    notes = models.TextField(blank=True, default="")

    class Meta:
        db_table = "vendor"
        constraints = [
            models.CheckConstraint(condition=~Q(vendor_id=""), name="vendor_id_filled"),
            models.CheckConstraint(condition=~Q(legal_name=""), name="vendor_legal_name"),
            models.CheckConstraint(
                condition=Q(use_flag__isnull=True) | Q(use_flag__in=USE_VALUES),
                name="vendor_use_flag",
            ),
        ]

    def __str__(self) -> str:
        return f"bid {self.bid_id} vendor {self.vendor_id}"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


class Quote(Stamped):
    """9.2b quote: one Quotes record per Item ID, supplier offer and revision (9.2a; B43).

    Built groups: Record control, Identity and contacts, Product and eligibility,
    Recommendation and Mandatory seller. A slot that a single-seller contract closes is a
    Current record with slot_not_applicable_reason and no supplier (9.2b). At most one
    Current record per Item ID and slot (partial unique index quote_one_current).
    TODO(design): the Price and order basis and Delivery and terms groups (Tracked prices,
    freight, tax, lead time) are cost rules, B45 (9.3); a side table there keeps this
    table from being rebuilt.
    """

    pk = models.CompositePrimaryKey("bid", "quote_id")
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="+")
    quote_id = models.TextField()
    item_id = models.TextField()
    item = _same_bid("purchasing.PurchasingItem", "item_id", "item_id")
    slot = models.PositiveSmallIntegerField()
    is_current = models.BooleanField()
    keep_lock = models.BooleanField(default=False)
    vendor_id = models.TextField(null=True, blank=True)  # noqa: DJ001 (NULL = outside list)
    vendor = _same_bid("purchasing.Vendor", "vendor_id", "vendor_id")
    listed_status = models.TextField(null=True, blank=True)  # noqa: DJ001 (9.2b DDL)
    supersedes_quote_id = models.TextField(null=True, blank=True)  # noqa: DJ001 (9.2b FK quote)
    supersedes = _same_bid("purchasing.Quote", "supersedes_quote_id", "quote_id")
    mandatory_seller = models.BooleanField(default=False)
    requirement_source = models.TextField(blank=True, default="")  # clause or approval record
    hold_reason = models.TextField(null=True, blank=True)  # noqa: DJ001 (9.2a HOLD cases)
    fallback_reason = models.TextField(null=True, blank=True)  # noqa: DJ001 (9.2b DDL)
    evidence_type = models.TextField(null=True, blank=True)  # noqa: DJ001 (9.2b DDL)
    slot_not_applicable_reason = models.TextField(null=True, blank=True)  # noqa: DJ001 (9.2b DDL)
    supplier_name = models.TextField(blank=True, default="")  # legal supplier name
    contact = models.TextField(blank=True, default="")
    email = models.TextField(blank=True, default="")
    telephone = models.TextField(blank=True, default="")
    address = models.TextField(blank=True, default="")
    website = models.TextField(blank=True, default="")
    rfq_url = models.TextField(blank=True, default="")
    us_presence = models.TextField(blank=True, default="")
    sam_status = models.TextField(blank=True, default="")
    evidence = models.TextField(blank=True, default="")
    manufacturer = models.TextField(blank=True, default="")
    model_number = models.TextField(blank=True, default="")
    seller_sku = models.TextField(blank=True, default="")
    configuration = models.TextField(blank=True, default="")
    condition = models.TextField(blank=True, default="")
    accessories = models.TextField(blank=True, default="")
    match = models.TextField(blank=True, default="")  # exact / alternative
    deviations = models.TextField(blank=True, default="")
    authorization_evidence = models.TextField(blank=True, default="")
    restriction_check = models.TextField(blank=True, default="")
    product_origin = models.TextField(blank=True, default="")
    domestic_evidence = models.TextField(blank=True, default="")
    unresolved_approvals = models.TextField(blank=True, default="")
    eligibility = models.TextField(blank=True, default="")
    ranking_reason = models.TextField(blank=True, default="")
    missing_evidence = models.TextField(blank=True, default="")
    next_action = models.TextField(blank=True, default="")
    notes = models.TextField(blank=True, default="")

    class Meta:
        db_table = "quote"
        constraints = [
            models.CheckConstraint(condition=~Q(quote_id=""), name="quote_id_filled"),
            models.CheckConstraint(condition=Q(slot__in=[1, 2, 3]), name="quote_slot"),
            models.CheckConstraint(
                condition=Q(listed_status__isnull=True)
                | Q(listed_status__in=_values(ListedStatus)),
                name="quote_listed_status",
            ),
            models.CheckConstraint(  # 9.2b: Listed needs a Vendor ID
                condition=~Q(listed_status=ListedStatus.LISTED.value) | Q(vendor_id__isnull=False),
                name="quote_listed_vendor",
            ),
            models.CheckConstraint(
                condition=Q(fallback_reason__isnull=True)
                | Q(fallback_reason__in=_values(FallbackReason)),
                name="quote_fallback_reason",
            ),
            models.CheckConstraint(
                condition=Q(evidence_type__isnull=True)
                | Q(evidence_type__in=_values(EvidenceType)),
                name="quote_evidence_type",
            ),
            models.CheckConstraint(
                condition=Q(hold_reason__isnull=True) | Q(hold_reason__in=_values(HoldReason)),
                name="quote_hold_reason",
            ),
            models.CheckConstraint(  # a closed slot has no supplier; an open one has a name
                condition=Q(slot_not_applicable_reason__isnull=True, supplier_name__gt="")
                | Q(slot_not_applicable_reason=SLOT_NOT_APPLICABLE, supplier_name=""),
                name="quote_slot_not_applicable",
            ),
            models.CheckConstraint(  # 9.2a: the mandatory seller is Quote 1
                condition=Q(mandatory_seller=False) | Q(slot=1), name="quote_mandatory_slot"
            ),
            models.UniqueConstraint(  # 9.2b quote_one_current (§10)
                fields=["bid", "item_id", "slot"],
                condition=Q(is_current=True),
                name="quote_one_current",
            ),
        ]
        indexes = [  # 11.6: an index on every foreign key
            models.Index(fields=["bid", "item_id"], name="quote_item_idx"),
            models.Index(fields=["bid", "vendor_id"], name="quote_vendor_idx"),
            models.Index(fields=["bid", "supersedes_quote_id"], name="quote_supersedes_idx"),
        ]

    def __str__(self) -> str:
        return f"bid {self.bid_id} quote {self.quote_id}"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


class DeliverableType(StrEnum):
    """9.6 deliverable types of a Submittals record. TODO(design): 9.6 names these kinds in
    its list but 9.2a gives no fixed value list; built from the 9.6 headings."""

    SUBMITTAL = "Construction submittal"
    CDRL = "CDRL item (DD 1423)"
    FAI = "First Article Inspection (AS9102)"
    CERTIFICATE = "Certificate or test report"


class Submittal(Stamped):
    """9.2b submittal: one Submittals record per Submittal ID and revision (9.2a §11; B44a).

    At most one Current revision per Submittal ID (partial unique index
    submittal_one_current); prior revisions are kept. The items a submittal covers are never
    stored here: ItemSubmittal is the single authority and the displayed lists are derived
    (9.2a). status is the 5.3 submittal machine; normalized_status and original_code are the
    9.2a review status (contract terminology kept as given). approval_date is Not verified
    when a person enters it without evidence (approval_evidence blank, 9.2a §11).
    9.6: a CDRL item carries frequency and distribution from its DD 1423; an FAI record
    carries the customer PO that requires it; a certificate or test report links to its T1
    requirement (customer_req → compliance_req).
    """

    pk = models.CompositePrimaryKey("bid", "submittal_id", "revision")
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="+")
    submittal_id = models.TextField()
    revision = models.TextField()
    is_current = models.BooleanField()
    deliverable_type = models.TextField(default=DeliverableType.SUBMITTAL.value)
    title = models.TextField()
    spec_section = models.TextField(blank=True, default="")
    drawing_ref = models.TextField(blank=True, default="")
    required_deliverable = models.TextField(blank=True, default="")
    sd_designation = models.TextField(blank=True, default="")  # contract SD designation
    government_approval = models.BooleanField(null=True, blank=True)  # None = Unknown
    proposed_product = models.TextField(blank=True, default="")  # manufacturer/model
    supplier = models.TextField(blank=True, default="")
    preparer = models.TextField(blank=True, default="")
    qc_reviewer = models.TextField(blank=True, default="")
    approving_authority = models.TextField(blank=True, default="")
    cdrl_frequency = models.TextField(blank=True, default="")  # 9.6, from DD 1423
    cdrl_distribution = models.TextField(blank=True, default="")
    customer_po = models.TextField(blank=True, default="")  # 9.6 FAI: the PO requiring it
    customer_req_id = models.TextField(null=True, blank=True)  # noqa: DJ001 (FK compliance_req)
    customer_req = _same_bid("estimating.ComplianceReq", "customer_req_id", "req_id")
    planned_preparation = TrackedDateField()
    planned_submission = TrackedDateField()
    review_period = TrackedField()  # days
    review_basis = models.TextField(blank=True, default="")  # calendar or working days
    approval_needed = TrackedDateField()
    material_needed = TrackedDateField()
    schedule_activity = models.TextField(blank=True, default="")
    status = models.TextField(default=SubmittalStatus.HOLD.value)
    normalized_status = models.TextField(default=SubmittalNormalized.NOT_STARTED.value)
    original_code = models.TextField(blank=True, default="")
    comments = models.TextField(blank=True, default="")
    resubmission_required = models.BooleanField(null=True, blank=True)
    approval_date = TrackedDateField()
    approval_authority = models.TextField(blank=True, default="")
    approval_evidence = models.TextField(blank=True, default="")  # attachment reference
    release_conditions = models.TextField(blank=True, default="")
    agency_register_required = models.BooleanField(null=True, blank=True)
    agency_system_name = models.TextField(blank=True, default="")

    class Meta:
        db_table = "submittal"
        constraints = [
            models.CheckConstraint(condition=~Q(submittal_id=""), name="submittal_id_filled"),
            models.CheckConstraint(condition=~Q(revision=""), name="submittal_revision_filled"),
            models.CheckConstraint(
                condition=Q(deliverable_type__in=_values(DeliverableType)),
                name="submittal_deliverable_type",
            ),
            models.CheckConstraint(
                condition=Q(status__in=_values(SubmittalStatus)), name="submittal_status"
            ),
            models.CheckConstraint(
                condition=Q(normalized_status__in=_values(SubmittalNormalized)),
                name="submittal_normalized_status",
            ),
            models.UniqueConstraint(  # 9.2b submittal_one_current
                fields=["bid", "submittal_id"],
                condition=Q(is_current=True),
                name="submittal_one_current",
            ),
        ]
        indexes = [  # 11.6: an index on every foreign key
            models.Index(fields=["bid", "customer_req_id"], name="submittal_req_idx"),
        ]

    def __str__(self) -> str:
        return f"bid {self.bid_id} submittal {self.submittal_id} rev {self.revision}"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


def _submittal_of() -> models.ForeignObject[Any, Any]:
    return models.ForeignObject(
        Submittal,
        on_delete=models.PROTECT,
        related_name="+",
        from_fields=("bid", "submittal_id", "revision"),
        to_fields=("bid", "submittal_id", "revision"),
    )


class SubmittalEvent(Stamped):
    """9.2b submittal_event: one review-cycle step of a revision (submission, receipt,
    referral, action, return, resubmission). Rows are only added, so history is never
    overwritten (9.2a Actual dates and history)."""

    pk = models.CompositePrimaryKey("bid", "submittal_id", "revision", "event_no")
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="+")
    submittal_id = models.TextField()
    revision = models.TextField()
    submittal = _submittal_of()
    event_no = models.PositiveIntegerField()
    event = models.TextField()
    event_date = models.DateField()
    actor = models.TextField(blank=True, default="")
    action_code = models.TextField(blank=True, default="")
    transmittal_no = models.TextField(blank=True, default="")
    attachment_id = models.TextField(blank=True, default="")

    class Meta:
        db_table = "submittal_event"
        constraints = [
            models.CheckConstraint(
                condition=Q(event__in=_values(SubmittalEventKind)), name="submittal_event_kind"
            ),
        ]

    def __str__(self) -> str:
        return f"bid {self.bid_id} {self.submittal_id} rev {self.revision} event {self.event_no}"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


class ItemSubmittal(Stamped):
    """9.2b item_submittal: the single authority for which Item IDs a submittal revision
    covers (§11). Many items per submittal and many submittals per item; it holds the
    item-specific exclusions, partial approvals and conditions. Rows of earlier revisions
    are kept as history."""

    pk = models.CompositePrimaryKey("bid", "item_id", "submittal_id", "revision")
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="+")
    item_id = models.TextField()
    item = _same_bid("purchasing.PurchasingItem", "item_id", "item_id")
    submittal_id = models.TextField()
    revision = models.TextField()
    submittal = _submittal_of()
    item_exclusions = models.TextField(blank=True, default="")
    partial_approval = models.TextField(blank=True, default="")
    conditions = models.TextField(blank=True, default="")

    class Meta:
        db_table = "item_submittal"
        indexes = [  # 11.6: an index on every foreign key
            models.Index(fields=["bid", "submittal_id", "revision"], name="item_submittal_sub_idx"),
        ]

    def __str__(self) -> str:
        return f"bid {self.bid_id} {self.item_id} ↔ {self.submittal_id} rev {self.revision}"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


class SubmittalAnswer(StrEnum):
    """9.6 submittal check answers (PUR-08)."""

    MET = "Met"
    NOT_MET = "Not met"
    CANNOT_TELL = "Cannot tell"


class SubmittalCheck(Stamped):
    """9.6 submittal check matrix (B81c): one row per PUR-08 row a person accepted (or
    edited), kept with the submittal revision and the attached supplier file it checked.
    requirement and requirement_citation are copied from the accepted PUR-01 requirement;
    submittal_pages are the pages of that file supporting the answer (none for Cannot
    tell). A row is never edited or deleted; a later check adds rows (the newest per
    requirement is current). The submittal's 5.3 status is never changed here."""

    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="+")
    submittal_id = models.TextField()
    revision = models.TextField()
    file_id = models.BigIntegerField()  # core BidFile attached to the submittal
    supplier = models.TextField()
    requirement_id = models.TextField()  # "<Item ID>/<requirement field>"
    item_id = models.TextField()
    requirement = models.TextField()
    requirement_citation = models.TextField()
    answer = models.TextField()
    submittal_pages = models.JSONField(default=list)
    reason = models.TextField(blank=True, default="")
    ai_call_log_id = models.BigIntegerField()
    ai_review_row_id = models.BigIntegerField(unique=True)

    class Meta:
        db_table = "submittal_check"
        constraints = [
            models.CheckConstraint(
                condition=Q(answer__in=_values(SubmittalAnswer)), name="submittal_check_answer"
            ),
            models.CheckConstraint(
                condition=~Q(requirement_citation=""), name="submittal_check_req_cited"
            ),
            models.CheckConstraint(condition=~Q(supplier=""), name="submittal_check_supplier"),
        ]
        indexes = [
            models.Index(fields=["bid", "submittal_id", "revision"], name="submittal_check_sub_idx")
        ]

    def save(self, *args: Any, **kwargs: Any) -> None:
        if not self._state.adding:
            raise ValueError("a submittal check row is never edited (9.6)")
        super().save(*args, **kwargs)

    def __str__(self) -> str:
        return f"bid {self.bid_id} {self.submittal_id} rev {self.revision} {self.requirement_id}"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


class Flowdown(Stamped):
    """9.2b flowdown: one row of the Flowdowns sheet, one clause per PO or subcontract
    package (9.2, 9.2a §12; B44b). FAR/DFARS clauses and the customer quality flowdowns
    (AS9100-related PO clauses, 9.6) are rows of the same table; a customer clause cites its
    T1 row (source_req_id) and its PO document (source_doc_id).

    applies is Yes, No or Not verified (default); Yes and No need a rationale and the
    reviewer who decided (the person's user ID as text, 9.2b reviewer TEXT). regulatory_check
    is the version/date check of the clause (4D.4 D); with none the clause is Not verified.
    Rows of a WITHDRAWN package stay as history (9.2b change rules).
    """

    pk = models.CompositePrimaryKey("bid", "flowdown_id")
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="+")
    flowdown_id = models.TextField()
    package_id = models.TextField()
    package = _same_bid("purchasing.PoPackage", "package_id", "package_id")
    recipient_type = models.TextField(null=True, blank=True)  # noqa: DJ001 (9.2b DDL)
    clause_number = models.TextField()
    clause_title = models.TextField(blank=True, default="")
    regulatory_check = models.ForeignKey(
        "estimating.RegulatoryCheck", on_delete=models.PROTECT, null=True, blank=True,
        related_name="+",
    )  # fmt: skip
    source_doc_id = models.TextField(null=True, blank=True)  # noqa: DJ001 (9.2b FK document)
    source_doc = _same_bid("estimating.Document", "source_doc_id", "doc_id")
    source_req_id = models.TextField(null=True, blank=True)  # noqa: DJ001 (9.2b FK compliance_req)
    source_req = _same_bid("estimating.ComplianceReq", "source_req_id", "req_id")
    trigger = models.TextField(blank=True, default="")  # 9.2a: threshold, work type, CUI/FCI …
    applies = models.TextField(default=FlowdownApplies.NOT_VERIFIED.value)
    rationale = models.TextField(blank=True, default="")
    acceptance_evidence_attachment_id = models.TextField(blank=True, default="")
    reviewer = models.TextField(blank=True, default="")

    class Meta:
        db_table = "flowdown"
        constraints = [
            models.CheckConstraint(condition=~Q(flowdown_id=""), name="flowdown_id_filled"),
            models.CheckConstraint(condition=~Q(clause_number=""), name="flowdown_clause"),
            models.CheckConstraint(
                condition=Q(recipient_type__isnull=True)
                | Q(recipient_type__in=_values(RecipientType)),
                name="flowdown_recipient_type",
            ),
            models.CheckConstraint(
                condition=Q(applies__in=_values(FlowdownApplies)), name="flowdown_applies"
            ),
            models.CheckConstraint(  # Yes/No carry a rationale and a reviewer (9.2)
                condition=Q(applies=FlowdownApplies.NOT_VERIFIED.value)
                | (~Q(rationale="") & ~Q(reviewer="")),
                name="flowdown_decided_has_rationale",
            ),
            models.UniqueConstraint(  # one row per clause per package (9.2a)
                fields=["bid", "package_id", "clause_number"], name="flowdown_one_per_package"
            ),
        ]
        indexes = [  # 11.6: an index on every foreign key
            models.Index(fields=["bid", "source_doc_id"], name="flowdown_doc_idx"),
            models.Index(fields=["bid", "source_req_id"], name="flowdown_req_idx"),
        ]

    def __str__(self) -> str:
        return f"bid {self.bid_id} flowdown {self.flowdown_id} ({self.clause_number})"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


class SourceCitation(Stamped):
    """9.2b source_citation: where a Purchasing record's requirement comes from in the
    document register (T2). Sources sheet = T2 rows (no Sources table); a citation points at
    one T2 row (same bid) and one Item, Submittal, Flowdown, Quote or Exception, checked per
    record_type by the trigger of migration purchasing 0006 (B45a). stale is set when the
    cited document is superseded or changed by an addendum (9.2b change rules); the row is
    never re-pointed or deleted.
    """

    pk = models.CompositePrimaryKey("bid", "citation_id")
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="+")
    citation_id = models.TextField()
    doc_id = models.TextField()
    doc = _same_bid("estimating.Document", "doc_id", "doc_id")
    pdf_page = models.PositiveIntegerField(null=True, blank=True)
    printed_page = models.TextField(blank=True, default="")
    spec_paragraph = models.TextField(blank=True, default="")
    sheet_detail = models.TextField(blank=True, default="")
    record_type = models.TextField()
    record_id = models.TextField()
    stale = models.BooleanField(default=False)

    class Meta:
        db_table = "source_citation"
        constraints = [
            models.CheckConstraint(condition=~Q(citation_id=""), name="source_citation_id"),
            models.CheckConstraint(
                condition=Q(record_type__in=_values(CitationRecord)),
                name="source_citation_record_type",
            ),
        ]
        indexes = [  # 11.6: an index on every foreign key
            models.Index(fields=["bid", "doc_id"], name="source_citation_doc_idx"),
            models.Index(
                fields=["bid", "record_type", "record_id"], name="source_citation_record_idx"
            ),
        ]

    def __str__(self) -> str:
        return (
            f"bid {self.bid_id} citation {self.citation_id} → {self.record_type} {self.record_id}"
        )

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


class QuotePrice(Stamped):
    """9.2a Quotes: the Price and order basis and Delivery and terms groups of one quote, as a
    side table so quote is not rebuilt (B45b; 9.3). Money and quantities are Tracked: a
    missing price, tax, freight or fee stays Unknown ("blank numeric inputs with status").
    The calculated fields (vendor order quantity, normalized unit price, extension, Known
    subtotal, Complete delivered cost) are worked out by quoteprices.quote_cost(), never
    stored. A known value is never changed (the supplier's offer is kept as given; a new
    offer is a revised quote); only Unknown or blank fields can be filled in.
    """

    pk = models.CompositePrimaryKey("bid", "quote_id")
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="+")
    quote_id = models.TextField()
    quote = _same_bid("purchasing.Quote", "quote_id", "quote_id")
    quote_number = models.TextField(blank=True, default="")
    quote_date = TrackedDateField()
    expiration = TrackedDateField()  # Unknown unless provided (9.2a)
    date_checked = TrackedDateField()
    currency = models.TextField(blank=True, default="")
    unit_price = TrackedField()  # price per selling unit
    selling_unit = models.TextField(blank=True, default="")
    pack_content = models.TextField(blank=True, default="")
    minimum_order = TrackedField()  # selling units
    price_tier = models.TextField(blank=True, default="")
    required_qty = TrackedField()  # base units, as delivered by takeoff (9.3)
    conversion = TrackedField()  # base units per selling unit
    discounts = TrackedField()  # money, taken off the extension
    freight = TrackedField()
    tax = TrackedField()
    other_charges = TrackedField()
    completeness = models.TextField(blank=True, default="")  # completeness and exclusions
    stock = models.TextField(blank=True, default="")
    availability = models.TextField(blank=True, default="")
    lead_time = TrackedField()  # calendar days
    lead_time_clock = models.TextField(blank=True, default="")  # when the clock starts
    quoted_delivery = TrackedDateField()
    destination = models.TextField(blank=True, default="")
    payment_terms = models.TextField(blank=True, default="")
    retainage = models.TextField(blank=True, default="")
    warranty = models.TextField(blank=True, default="")
    return_terms = models.TextField(blank=True, default="")
    source_reference = models.TextField(blank=True, default="")  # URL or uploaded quote

    class Meta:
        db_table = "quote_price"

    def __str__(self) -> str:
        return f"bid {self.bid_id} quote {self.quote_id} price"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


class ItemSchedule(Stamped):
    """9.2a Purchasing, Schedule and submittals group: the need-by date and the durations
    the latest order date is back-scheduled through (submittal preparation, review,
    resubmittal allowance, fabrication, shipping; calendar days), as a side table so
    purchasing_item is not rebuilt (B45b; 9.3). A duration counts only with a documented
    or user-entered source (its _source column); the latest order date is calculated by
    schedule.latest_order_date(), never stored.
    """

    pk = models.CompositePrimaryKey("bid", "item_id")
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="+")
    item_id = models.TextField()
    item = _same_bid("purchasing.PurchasingItem", "item_id", "item_id")
    need_by = TrackedDateField()
    schedule_activity = models.TextField(blank=True, default="")
    long_lead = models.BooleanField(null=True, blank=True)  # None = Unknown
    submittal_prep = TrackedField()
    review = TrackedField()
    resubmittal = TrackedField()
    fabrication = TrackedField()
    shipping = TrackedField()

    class Meta:
        db_table = "item_schedule"

    def __str__(self) -> str:
        return f"bid {self.bid_id} item {self.item_id} schedule"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


class ItemRequirement(Stamped):
    """9.2a Purchasing, Technical requirements group, one row per item (B46a), as a side
    table so purchasing_item is not rebuilt (B42a note). Filled by an accepted PUR-01 row
    (9.1) or by a person in the workbook; every text is as the contract documents state it,
    blank = not stated. search_restricted None = Unknown (9.2a §0).
    """

    pk = models.CompositePrimaryKey("bid", "item_id")
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="+")
    item_id = models.TextField()
    item = _same_bid("purchasing.PurchasingItem", "item_id", "item_id")
    manufacturer = models.TextField(blank=True, default="")
    model_number = models.TextField(blank=True, default="")  # exact model/part number
    required_attributes = models.TextField(blank=True, default="")  # size, rating, …
    acceptable_manufacturers = models.TextField(blank=True, default="")
    source_restriction = models.TextField(null=True, blank=True)  # noqa: DJ001 (None = not set)
    mandated_seller = models.TextField(blank=True, default="")  # mandated seller/channel
    substitution_conditions = models.TextField(blank=True, default="")
    domestic_content = models.TextField(blank=True, default="")  # and prohibited sources
    search_restricted = models.BooleanField(null=True, blank=True)
    source_evidence = models.TextField(blank=True, default="")

    class Meta:
        db_table = "item_requirement"
        constraints = [
            models.CheckConstraint(
                condition=Q(source_restriction__isnull=True)
                | Q(source_restriction__in=_values(SourceRestriction)),
                name="item_requirement_source_restriction",
            ),
        ]

    def __str__(self) -> str:
        return f"bid {self.bid_id} item {self.item_id} requirements"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


class FieldBaseline(Stamped):
    """9.5 Agent Baseline: one row per bid, Purchasing sheet, record ID and field (B45c1).

    value is the last value BidSuite generated for the field, as the workbook shows it, and
    is what a re-upload is diffed against (9.5 "diffs by header and permanent ID"). Once a
    person changes the field it is user_owned and BidSuite no longer replaces it (B45c2).
    TODO(design): 9.5 "the stored last AI-generated value per field": no Purchasing AI task
    writes values yet (PUR-01 to PUR-05 are B46), so the baseline is the last value the
    export wrote; B46 sets it when an accepted AI value lands.
    """

    pk = models.CompositePrimaryKey("bid", "sheet", "record_id", "field")
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="+")
    sheet = models.TextField()  # the sheet key, for example "purchasing"
    record_id = models.TextField()  # the row's permanent ID as the sheet shows it
    field = models.TextField()  # the header
    value = models.TextField(blank=True, default="")
    user_owned = models.BooleanField(default=False)
    version = models.PositiveIntegerField()  # the workbook version that last wrote it

    class Meta:
        db_table = "field_baseline"

    def __str__(self) -> str:
        return f"bid {self.bid_id} {self.sheet} {self.record_id} {self.field}"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


class ErpTemplate(Stamped):
    """4B "Generic accounting export": one version of the company's accounting-system import
    template, uploaded by an Administrator (B46c2). Install-wide, not per bid. Every version
    is kept (a new upload is a new row; rows are never edited or deleted, Stamped.delete
    refuses) and the newest is the one in use. The file is stored unchanged under
    <files root>/erp-templates/<sha256>; headers is its header row as read at upload.
    """

    version = models.PositiveIntegerField(primary_key=True)
    file_name = models.TextField()
    kind = models.TextField()  # "csv" or "xlsx"
    sha256 = models.TextField()
    size = models.PositiveIntegerField()
    headers = models.JSONField(default=list)
    reason = models.TextField()

    class Meta:
        db_table = "erp_template"
        constraints = [
            models.CheckConstraint(condition=Q(kind__in=["csv", "xlsx"]), name="erp_template_kind"),
            models.CheckConstraint(condition=~Q(reason=""), name="erp_template_reason"),
        ]

    def __str__(self) -> str:
        return f"ERP template v{self.version} {self.file_name}"


class QualificationKind(StrEnum):
    """9.7 qualification record kinds, from its list (B52a). SAM.gov registration and
    exclusion stay the Vendor fields (9.2a), not a record kind."""

    INSURANCE = "Insurance certificate or endorsement"
    LICENCE = "Contractor licence"
    SAFETY = "Safety record"
    BOND = "Bond"  # sub bid, performance or payment bond
    FINANCIAL = "Financial capacity"
    QUALITY = "Quality approval"
    AFFIDAVIT = "Affidavit"


class VendorQualification(Stamped):
    """9.7 one qualification record of a vendor or subcontractor (B52a): kind, what it
    covers (trade and state, bond type, affidavit), evidence file, issue and expiry dates and
    checked_by. Records are never edited or deleted: a renewal is a new record, and the
    newest record of a kind decides (qualification.state)."""

    pk = models.CompositePrimaryKey("bid", "qualification_id")
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="+")
    qualification_id = models.TextField()
    vendor_id = models.TextField()
    vendor = _same_bid("purchasing.Vendor", "vendor_id", "vendor_id")
    kind = models.TextField()
    covers = models.TextField(blank=True, default="")
    evidence = models.ForeignKey(
        "core.BidFile", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    issued = TrackedDateField()
    expires = TrackedDateField()
    checked_by = models.TextField(blank=True, default="")  # person's user ID ("" = unchecked)

    class Meta:
        db_table = "vendor_qualification"
        constraints = [
            models.CheckConstraint(condition=~Q(qualification_id=""), name="vqual_id_filled"),
            models.CheckConstraint(
                condition=Q(kind__in=_values(QualificationKind)), name="vqual_kind"
            ),
        ]
        indexes = [models.Index(fields=["bid", "vendor_id"], name="vqual_vendor_idx")]

    def __str__(self) -> str:
        return f"bid {self.bid_id} {self.qualification_id} ({self.kind})"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


class PackageQualification(Stamped):
    """9.7 "Which records a package needs": one needed kind per package, with where the need
    comes from (a T1 row, source_req_id, or the company setting, B52a)."""

    pk = models.CompositePrimaryKey("bid", "package_id", "kind")
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="+")
    package_id = models.TextField()
    package = _same_bid("purchasing.PoPackage", "package_id", "package_id")
    kind = models.TextField()
    source_req_id = models.TextField(null=True, blank=True)  # noqa: DJ001 (FK compliance_req)
    source_req = _same_bid("estimating.ComplianceReq", "source_req_id", "req_id")
    basis = models.TextField()  # "T1 <req>" or "Company setting …"

    class Meta:
        db_table = "package_qualification"
        constraints = [
            models.CheckConstraint(
                condition=Q(kind__in=_values(QualificationKind)), name="pqual_kind"
            ),
            models.CheckConstraint(condition=~Q(basis=""), name="pqual_basis"),
        ]
        indexes = [models.Index(fields=["bid", "source_req_id"], name="pqual_req_idx")]

    def __str__(self) -> str:
        return f"bid {self.bid_id} package {self.package_id} needs {self.kind}"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


class AwardBasis(StrEnum):
    """9.8 award record basis."""

    LOWEST = "Lowest evaluated price"
    BEST_VALUE = "Best value"
    DELIVERY = "Delivery"
    MANDATORY = "Mandatory seller"
    SOLE_SOURCE = "Sole source"


class PriceMethod(StrEnum):
    """9.8 price-reasonableness method."""

    COMPETITION = "Competition"
    ROM = "Comparison with the ROM"
    ESTIMATE = "Estimate basis or history"
    COST_ANALYSIS = "Cost analysis"


class AwardRecord(Stamped):
    """9.8 award record, one per PO or subcontract package (B52a). The buyer (created_by /
    updated_by) prepares it; competing_quotes is the package's Current quote IDs when last
    prepared. Approval: approved_by holds the tier's designation for the package value and is
    never the person who prepared it (CHECK award_record_separation). An approved record is
    not changed. source is "Manual" or "PUR-06" (the AI draft, B52c). citations (B52c): the
    accepted PUR-06 draft's citations (quotes, items or ROM of the package); NULL for a
    record a person wrote."""

    pk = models.CompositePrimaryKey("bid", "package_id")
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="+")
    package_id = models.TextField()
    package = _same_bid("purchasing.PoPackage", "package_id", "package_id")
    basis = models.TextField()
    competing_quotes = models.JSONField(default=list)
    price_method = models.TextField()
    narrative = models.TextField(blank=True, default="")
    sole_source_justification = models.TextField(blank=True, default="")
    source = models.TextField(default="Manual")
    citations = models.JSONField(null=True, blank=True)  # B52c: PUR-06 draft citations
    prepared_by = models.ForeignKey("core.User", on_delete=models.PROTECT, related_name="+")
    approved_by = models.ForeignKey(
        "core.User", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    approved_at = models.DateTimeField(null=True, blank=True)
    approver_designation = models.TextField(blank=True, default="")
    approved_value = models.DecimalField(max_digits=18, decimal_places=4, null=True, blank=True)

    class Meta:
        db_table = "award_record"
        constraints = [
            models.CheckConstraint(condition=Q(basis__in=_values(AwardBasis)), name="award_basis"),
            models.CheckConstraint(
                condition=Q(price_method__in=_values(PriceMethod)), name="award_price_method"
            ),
            models.CheckConstraint(
                condition=Q(source__in=["Manual", "PUR-06"]), name="award_record_source"
            ),
            models.CheckConstraint(  # approval fields together
                condition=Q(
                    approved_by__isnull=True,
                    approved_at__isnull=True,
                    approver_designation="",
                    approved_value__isnull=True,
                )
                | Q(
                    approved_by__isnull=False,
                    approved_at__isnull=False,
                    approved_value__isnull=False,
                )
                & ~Q(approver_designation=""),
                name="award_record_approval",
            ),  # fmt: skip
            models.CheckConstraint(  # 9.8 separation of duties
                condition=Q(approved_by__isnull=True) | ~Q(approved_by=models.F("prepared_by")),
                name="award_record_separation",
            ),
        ]

    def __str__(self) -> str:
        return f"bid {self.bid_id} award record {self.package_id}"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


class CheckMark(StrEnum):
    """A person's mark on a 9.8 release check (B52b): Not applicable with a reason, or
    Confirmed (a check whose records are not built yet, confirmed against evidence)."""

    NOT_APPLICABLE = "Not applicable"
    CONFIRMED = "Confirmed"


class PoReleaseCheck(Stamped):
    """9.8 release checklist row, seeded per package (B52b): checks 1 to 15. The result is
    worked out from the records each time (releasechecks.checklist); this row holds only the
    person's mark, its reason, evidence file, who and when. Re-marking is change-logged."""

    pk = models.CompositePrimaryKey("bid", "package_id", "check_no")
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="+")
    package_id = models.TextField()
    package = _same_bid("purchasing.PoPackage", "package_id", "package_id")
    check_no = models.PositiveSmallIntegerField()
    mark = models.TextField(blank=True, default="")
    reason = models.TextField(blank=True, default="")
    evidence = models.ForeignKey(
        "core.BidFile", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    marked_by = models.ForeignKey(
        "core.User", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    marked_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "po_release_check"
        constraints = [
            models.CheckConstraint(
                condition=Q(check_no__gte=1, check_no__lte=15), name="po_release_check_no"
            ),
            models.CheckConstraint(
                condition=Q(mark="") | Q(mark__in=_values(CheckMark)), name="po_release_check_mark"
            ),
            models.CheckConstraint(  # a mark always has its reason, person and time
                condition=Q(mark="", marked_by__isnull=True, marked_at__isnull=True)
                | (
                    ~Q(mark="")
                    & ~Q(reason="")
                    & Q(marked_by__isnull=False, marked_at__isnull=False)
                ),
                name="po_release_check_marked",
            ),  # fmt: skip
        ]

    def __str__(self) -> str:
        return f"bid {self.bid_id} package {self.package_id} check {self.check_no}"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


class SubCmmc(Stamped):
    """9.4 / 9.8 check 6: a subcontractor's recorded CMMC status and assessment evidence
    (B52b). Records are never edited; the newest for a vendor decides (CMM-<NNNN>)."""

    pk = models.CompositePrimaryKey("bid", "cmmc_id")
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="+")
    cmmc_id = models.TextField()
    vendor_id = models.TextField()
    vendor = _same_bid("purchasing.Vendor", "vendor_id", "vendor_id")
    status = models.TextField()  # as recorded, e.g. the level and assessment type
    evidence = models.ForeignKey("core.BidFile", on_delete=models.PROTECT, related_name="+")

    class Meta:
        db_table = "sub_cmmc"
        constraints = [
            models.CheckConstraint(condition=~Q(cmmc_id=""), name="sub_cmmc_id_filled"),
            models.CheckConstraint(condition=~Q(status=""), name="sub_cmmc_status_filled"),
        ]
        indexes = [models.Index(fields=["bid", "vendor_id"], name="sub_cmmc_vendor_idx")]

    def __str__(self) -> str:
        return f"bid {self.bid_id} {self.cmmc_id} ({self.vendor_id})"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


class PoRelease(Stamped):
    """5.3 PO / subcontract RELEASED (B53a): the issuance evidence file and the person who
    released the package (created_by, created_at), so a later receipt record can refuse the
    releaser (9.8 separation). One row per released package; never edited or deleted."""

    pk = models.CompositePrimaryKey("bid", "package_id")
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="+")
    package_id = models.TextField()
    package = _same_bid("purchasing.PoPackage", "package_id", "package_id")
    evidence = models.ForeignKey("core.BidFile", on_delete=models.PROTECT, related_name="+")

    class Meta:
        db_table = "po_release"

    def __str__(self) -> str:
        return f"bid {self.bid_id} package {self.package_id} released"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


class GoalBasis(StrEnum):
    """How the plan states a goal (B53a build choice; 9.4 names no form)."""

    PERCENT = "Percent of subcontract dollars"
    DOLLARS = "Dollars"


class PlanGoal(Stamped):
    """9.4 subcontracting plan goal (B53a): one per category as entered from the plan, the
    goal a Tracked value read in its basis, and the plan reference it was entered from.
    A bid with goals has a plan that applies. Changes are change-logged; never deleted."""

    pk = models.CompositePrimaryKey("bid", "category")
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="+")
    category = models.TextField()  # as the plan writes it, e.g. "Small business"
    basis = models.TextField()
    goal = TrackedField()
    plan_ref = models.TextField()

    class Meta:
        db_table = "plan_goal"
        constraints = [
            models.CheckConstraint(condition=~Q(category=""), name="plan_goal_category_filled"),
            models.CheckConstraint(condition=~Q(plan_ref=""), name="plan_goal_ref_filled"),
            models.CheckConstraint(
                condition=Q(basis__in=_values(GoalBasis)), name="plan_goal_basis"
            ),
        ]

    def __str__(self) -> str:
        return f"bid {self.bid_id} plan goal {self.category}"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


class ReceiptKind(StrEnum):
    """9.9 receiving and inspection evidence per line (B53b1). ACCEPTANCE is the 9.6
    acceptance evidence (WAWF receiving report or customer receiving record): it closes the
    line. TODO(design): 9.9 names no kind list; built from its wording."""

    RECEIVING = "Receiving record"
    INSPECTION = "Inspection record"
    ACCEPTANCE = "Acceptance evidence"


class LineReceipt(Stamped):
    """9.9 receiving / inspection evidence for one line of a released package (B53b1),
    RCV-<NNNN>. The recorder is created_by; it is never the package's releaser (9.8).
    Never edited or deleted; an Acceptance evidence row closes the line (9.6)."""

    pk = models.CompositePrimaryKey("bid", "receipt_id")
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="+")
    receipt_id = models.TextField()
    package_id = models.TextField()
    package = _same_bid("purchasing.PoPackage", "package_id", "package_id")
    item_id = models.TextField()
    item = _same_bid("purchasing.PurchasingItem", "item_id", "item_id")
    kind = models.TextField()
    evidence = models.ForeignKey("core.BidFile", on_delete=models.PROTECT, related_name="+")
    note = models.TextField(blank=True, default="")

    class Meta:
        db_table = "line_receipt"
        constraints = [
            models.CheckConstraint(condition=~Q(receipt_id=""), name="line_receipt_id_filled"),
            models.CheckConstraint(
                condition=Q(kind__in=_values(ReceiptKind)), name="line_receipt_kind"
            ),
        ]
        indexes = [models.Index(fields=["bid", "package_id"], name="line_receipt_package_idx")]

    def __str__(self) -> str:
        return f"bid {self.bid_id} {self.receipt_id} ({self.item_id})"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


class NeedKind(StrEnum):
    """What a package's closeout may need (9.9), settled per package by a person."""

    WAIVER = "Final lien waiver or release"
    PAYROLL = "Final certified payroll"


class CloseoutNeed(Stamped):
    """9.9 "where required": whether the contract or state law calls for lien waivers, or
    the package is prevailing-wage work needing certified payrolls (B53b1). One row per
    package and kind: required Yes/No with its basis (clause, statute or reason)."""

    pk = models.CompositePrimaryKey("bid", "package_id", "need")
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="+")
    package_id = models.TextField()
    package = _same_bid("purchasing.PoPackage", "package_id", "package_id")
    need = models.TextField()
    required = models.BooleanField()
    basis = models.TextField()

    class Meta:
        db_table = "closeout_need"
        constraints = [
            models.CheckConstraint(
                condition=Q(need__in=_values(NeedKind)), name="closeout_need_kind"
            ),
            models.CheckConstraint(condition=~Q(basis=""), name="closeout_need_basis_filled"),
        ]

    def __str__(self) -> str:
        return f"bid {self.bid_id} package {self.package_id} {self.need}"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


class PayrollStatus(StrEnum):
    """9.9 certified payroll status (B53b1). TODO(design): 9.9 names no status list; the
    review (AT-E27) adds its own record later."""

    EXPECTED = "Expected"
    RECEIVED = "Received"


class CertifiedPayroll(Stamped):
    """9.9 a subcontractor's weekly certified payroll on prevailing-wage work (B53b1),
    CPR-<NNNN>: record, file, owner and status. Received needs the file."""

    pk = models.CompositePrimaryKey("bid", "payroll_id")
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="+")
    payroll_id = models.TextField()
    package_id = models.TextField()
    package = _same_bid("purchasing.PoPackage", "package_id", "package_id")
    week_ending = models.DateField()
    final = models.BooleanField(default=False)
    owner = models.ForeignKey("core.User", on_delete=models.PROTECT, related_name="+")
    status = models.TextField(default=PayrollStatus.EXPECTED.value)
    file = models.ForeignKey(
        "core.BidFile", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )

    class Meta:
        db_table = "certified_payroll"
        constraints = [
            models.CheckConstraint(condition=~Q(payroll_id=""), name="certified_payroll_id_filled"),
            models.CheckConstraint(
                condition=Q(status=PayrollStatus.EXPECTED.value)
                | Q(status=PayrollStatus.RECEIVED.value, file__isnull=False),
                name="certified_payroll_received_file",
            ),
            models.UniqueConstraint(
                fields=["bid", "package_id", "week_ending"], name="certified_payroll_one_week"
            ),
        ]

    def __str__(self) -> str:
        return f"bid {self.bid_id} {self.payroll_id} ({self.package_id})"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


class WaiverKind(StrEnum):
    """9.9 "lien waivers and releases"."""

    WAIVER = "Lien waiver"
    RELEASE = "Release"


class LienWaiver(Stamped):
    """9.9 a lien waiver or release on file for a package (B53b1), LWR-<NNNN>; final marks
    the closing one. Never edited or deleted."""

    pk = models.CompositePrimaryKey("bid", "waiver_id")
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="+")
    waiver_id = models.TextField()
    package_id = models.TextField()
    package = _same_bid("purchasing.PoPackage", "package_id", "package_id")
    kind = models.TextField()
    final = models.BooleanField(default=False)
    evidence = models.ForeignKey("core.BidFile", on_delete=models.PROTECT, related_name="+")

    class Meta:
        db_table = "lien_waiver"
        constraints = [
            models.CheckConstraint(condition=~Q(waiver_id=""), name="lien_waiver_id_filled"),
            models.CheckConstraint(
                condition=Q(kind__in=_values(WaiverKind)), name="lien_waiver_kind"
            ),
        ]

    def __str__(self) -> str:
        return f"bid {self.bid_id} {self.waiver_id} ({self.package_id})"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


class ChangeOrder(Stamped):
    """9.9 PO or subcontract change order (B53b2), CO-<NNNN>: a new revision of a RELEASED
    package (revision 1 is the first change order after the original release), its
    change-order file, reason and value change (Tracked). The package stays RELEASED (5.3
    has no RELEASED → HOLD arrow); the revision counts as re-released only once a
    ChangeOrderRelease row exists. Never edited or deleted; changes show on the Changes sheet."""

    pk = models.CompositePrimaryKey("bid", "change_order_id")
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="+")
    change_order_id = models.TextField()
    package_id = models.TextField()
    package = _same_bid("purchasing.PoPackage", "package_id", "package_id")
    revision = models.PositiveIntegerField()
    reason = models.TextField()
    document = models.ForeignKey("core.BidFile", on_delete=models.PROTECT, related_name="+")
    value_change = TrackedField()

    class Meta:
        db_table = "change_order"
        constraints = [
            models.CheckConstraint(condition=~Q(change_order_id=""), name="change_order_id_filled"),
            models.CheckConstraint(condition=~Q(reason=""), name="change_order_reason_filled"),
            models.CheckConstraint(condition=Q(revision__gte=1), name="change_order_revision"),
            models.UniqueConstraint(
                fields=["bid", "package_id", "revision"], name="change_order_one_per_revision"
            ),
        ]

    def __str__(self) -> str:
        return f"bid {self.bid_id} {self.change_order_id} ({self.package_id} rev {self.revision})"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


class ChangeOrderRelease(Stamped):
    """9.9 a change order re-released through the 9.8 checklist (B53b2): the issuance
    evidence file and the re-releaser (created_by), who may not record receipt (9.8).
    One row per change order; never edited or deleted."""

    pk = models.CompositePrimaryKey("bid", "change_order_id")
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="+")
    change_order_id = models.TextField()
    change_order = _same_bid("purchasing.ChangeOrder", "change_order_id", "change_order_id")
    evidence = models.ForeignKey("core.BidFile", on_delete=models.PROTECT, related_name="+")

    class Meta:
        db_table = "change_order_release"

    def __str__(self) -> str:
        return f"bid {self.bid_id} {self.change_order_id} re-released"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


class ChangeOrderSource(Stamped):
    """7.13 / 9.9: where a change order's revision comes from: the contract_change it names,
    or company-initiated (exactly one). One row per change order, written with it by
    changeorders.add_change_order; never edited or deleted. A change order with no row (made
    before B74b) has no named source: it is read as company-initiated."""

    pk = models.CompositePrimaryKey("bid", "change_order_id")
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="+")
    change_order_id = models.TextField()
    change_order = _same_bid("purchasing.ChangeOrder", "change_order_id", "change_order_id")
    contract_change = models.ForeignKey(
        "estimating.ContractChange", on_delete=models.PROTECT, null=True, related_name="+"
    )
    company_initiated = models.BooleanField()

    class Meta:
        db_table = "change_order_source"
        constraints = [
            models.CheckConstraint(
                condition=(Q(company_initiated=True) & Q(contract_change__isnull=True))
                | (Q(company_initiated=False) & Q(contract_change__isnull=False)),
                name="change_order_source_named",
            ),
        ]

    def __str__(self) -> str:
        return f"bid {self.bid_id} {self.change_order_id} source"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


class ChangeAtRisk(Stamped):
    """7.13 / 9.1: the Authorized Official's approval to re-release a change order's
    revision at risk, before its contract change is Executed, with an amount cap (a Tracked
    value, known and above zero). Approval fields as 5.4: person (created_by), designation,
    date (created_at), evidence file. One per change order; never edited or deleted.

    TODO(design): 5.4's approval_record table is not built: the fields are kept here."""

    pk = models.CompositePrimaryKey("bid", "change_order_id")
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="+")
    change_order_id = models.TextField()
    change_order = _same_bid("purchasing.ChangeOrder", "change_order_id", "change_order_id")
    amount_cap = TrackedField()
    reason = models.TextField()
    designation = models.TextField()
    evidence = models.ForeignKey("core.BidFile", on_delete=models.PROTECT, related_name="+")

    class Meta:
        db_table = "change_at_risk"
        constraints = [
            models.CheckConstraint(condition=~Q(reason=""), name="change_at_risk_reason"),
        ]

    def __str__(self) -> str:
        return f"bid {self.bid_id} {self.change_order_id} at risk"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


class AtRiskStatus(StrEnum):
    """9.1 at-risk purchase request states (Approved = the provisional package exists)."""

    REQUESTED = "Requested"
    APPROVED = "Approved"
    CONVERTED = "Converted"
    CLOSED = "Closed"


class AtRiskRequest(Stamped):
    """9.1 "Two kinds of early purchase": a request to buy before the award setup (7.12) is
    accepted: items (AtRiskItem), an amount cap, the reason, the cancellation and restocking
    exposure, and a T9 risk row (risk_id). Approved by the Authorized Official, and the
    Pricing Approver when the cap is above the company tier (AtRiskApproval); the last
    approval creates the provisional package (package_id), the only exception to gate G-14.
    cancellation_cost is recorded when the award does not come (status Closed)."""

    pk = models.CompositePrimaryKey("bid", "request_id")
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="+")
    request_id = models.TextField()
    package_kind = models.TextField()
    title = models.TextField(blank=True, default="")
    reason = models.TextField()
    amount_cap = TrackedField()
    cancellation_exposure = TrackedField()
    restocking_exposure = TrackedField()
    risk_id = models.TextField()
    risk = _same_bid("estimating.Risk", "risk_id", "risk_id")
    package_id = models.TextField(null=True, blank=True)  # noqa: DJ001 (FK po_package)
    package = _same_bid("purchasing.PoPackage", "package_id", "package_id")
    status = models.TextField(default=AtRiskStatus.REQUESTED.value)
    cancellation_cost = TrackedField()
    closed_reason = models.TextField(blank=True, default="")

    class Meta:
        db_table = "at_risk_request"
        constraints = [
            models.CheckConstraint(condition=~Q(request_id=""), name="at_risk_request_id"),
            models.CheckConstraint(condition=~Q(reason=""), name="at_risk_request_reason"),
            models.CheckConstraint(
                condition=Q(package_kind__in=_values(PackageKind)), name="at_risk_request_kind"
            ),
            models.CheckConstraint(
                condition=Q(status__in=_values(AtRiskStatus)), name="at_risk_request_status"
            ),
        ]

    def __str__(self) -> str:
        return f"bid {self.bid_id} {self.request_id} at risk"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


class AtRiskItem(ItemLink):
    """9.1: an Item ID the at-risk request covers."""

    pk = models.CompositePrimaryKey("bid", "request_id", "item_id")
    request_id = models.TextField()
    request = models.ForeignObject(
        AtRiskRequest,
        on_delete=models.PROTECT,
        related_name="item_links",
        from_fields=("bid", "request_id"),
        to_fields=("bid", "request_id"),
    )

    class Meta:
        db_table = "at_risk_item"


class AtRiskApproval(Stamped):
    """9.1 / 5.4: one approval of an at-risk request: person (created_by), designation
    (Authorized Official or Pricing Approver), date (created_at) and evidence file. One per
    designation; never edited or deleted.

    TODO(design): 5.4's approval_record table is not built: the fields are kept here."""

    pk = models.CompositePrimaryKey("bid", "request_id", "designation")
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="+")
    request_id = models.TextField()
    request = models.ForeignObject(
        AtRiskRequest,
        on_delete=models.PROTECT,
        related_name="approvals",
        from_fields=("bid", "request_id"),
        to_fields=("bid", "request_id"),
    )
    designation = models.TextField()
    evidence = models.ForeignKey("core.BidFile", on_delete=models.PROTECT, related_name="+")

    class Meta:
        db_table = "at_risk_approval"

    def __str__(self) -> str:
        return f"bid {self.bid_id} {self.request_id} approved by {self.designation}"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


class FlowdownReview(Stamped):
    """9.9 / 7.13: the Flowdowns sheet of one package re-reviewed after a contract change
    altered a clause (reviewer = created_by). One per change and package; never edited or
    deleted. Release check 5 fails for the package until every due review is on file."""

    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="+")
    change = models.ForeignKey(
        "estimating.ContractChange", on_delete=models.PROTECT, related_name="+"
    )
    package_id = models.TextField()
    package = _same_bid("purchasing.PoPackage", "package_id", "package_id")
    note = models.TextField(blank=True, default="")

    class Meta:
        db_table = "flowdown_review"
        constraints = [
            models.UniqueConstraint(fields=["change", "package_id"], name="flowdown_review_one")
        ]

    def __str__(self) -> str:
        return f"bid {self.bid_id} {self.change_id} {self.package_id} flowdowns reviewed"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


class ConsentKind(StrEnum):
    """9.8 check 12: what the prime contract's subcontracts clause asks for (B75a)."""

    CONSENT = "Consent to subcontract"
    ADVANCE = "Advance notification"


class SubConsent(Stamped):
    """9.8 check 12: whether the prime contract's subcontracts clause requires consent or
    advance notification for a package (required, kind, basis: the clause PUR-02 extracted,
    optionally its T1 row), and the consent letter or notice once obtained (evidence file and
    date). Rows are never edited: the newest row of the package decides (B75a)."""

    pk = models.CompositePrimaryKey("bid", "consent_id")
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="+")
    consent_id = models.TextField()
    package_id = models.TextField()
    package = _same_bid("purchasing.PoPackage", "package_id", "package_id")
    required = models.BooleanField()
    kind = models.TextField(blank=True, default="")
    basis = models.TextField()
    source_req_id = models.TextField(null=True, blank=True)  # noqa: DJ001 (FK compliance_req)
    source_req = _same_bid("estimating.ComplianceReq", "source_req_id", "req_id")
    evidence = models.ForeignKey(
        "core.BidFile", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    obtained_on = models.DateField(null=True, blank=True)

    class Meta:
        db_table = "sub_consent"
        constraints = [
            models.CheckConstraint(condition=~Q(consent_id=""), name="sub_consent_id"),
            models.CheckConstraint(condition=~Q(basis=""), name="sub_consent_basis"),
            models.CheckConstraint(
                condition=Q(kind__in=["", *_values(ConsentKind)]), name="sub_consent_kind"
            ),
            models.CheckConstraint(  # a requirement names its kind; none requires no letter
                condition=Q(required=True, kind__in=_values(ConsentKind))
                | Q(required=False, kind="", evidence__isnull=True, obtained_on__isnull=True),
                name="sub_consent_required_kind",
            ),
            models.CheckConstraint(  # the letter and its date come together
                condition=Q(evidence__isnull=True, obtained_on__isnull=True)
                | Q(evidence__isnull=False, obtained_on__isnull=False),
                name="sub_consent_letter",
            ),
        ]
        indexes = [models.Index(fields=["bid", "package_id"], name="sub_consent_package_idx")]

    def __str__(self) -> str:
        return f"bid {self.bid_id} {self.consent_id} ({self.package_id})"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


class ConcernKind(StrEnum):
    """5.6 Ethics concern kinds."""

    KICKBACK = "Possible kickback or gratuity"
    CONFLICT = "Conflict of interest"
    IMPROPER = "Improperly received information"


class ConcernTarget(StrEnum):
    VENDOR = "Vendor"
    QUOTE = "Quote"
    PACKAGE = "Package"


class ConcernStatus(StrEnum):
    OPEN = "Open"
    DECIDED = "Decided"


class EthicsConcern(Stamped):
    """5.6: a purchasing Ethics concern on a vendor, quote or package (B75a). Raised by any
    User (raiser = created_by); visible only to the raiser, the Ethics Reviewer and the audit
    log. While Open it blocks every package it names (gate G-15). The Ethics Reviewer records
    the decision with a reason; the row stays."""

    pk = models.CompositePrimaryKey("bid", "concern_id")
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="+")
    concern_id = models.TextField()
    kind = models.TextField()
    target_kind = models.TextField()
    target_id = models.TextField()
    description = models.TextField()
    status = models.TextField(default=ConcernStatus.OPEN.value)
    decision = models.TextField(blank=True, default="")
    decided_by = models.ForeignKey(
        "core.User", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    decided_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "ethics_concern"
        constraints = [
            models.CheckConstraint(condition=~Q(concern_id=""), name="ethics_concern_id"),
            models.CheckConstraint(condition=~Q(description=""), name="ethics_concern_text"),
            models.CheckConstraint(
                condition=Q(kind__in=_values(ConcernKind)), name="ethics_concern_kind"
            ),
            models.CheckConstraint(
                condition=Q(target_kind__in=_values(ConcernTarget)), name="ethics_concern_target"
            ),
            models.CheckConstraint(
                condition=Q(status=ConcernStatus.OPEN.value, decided_by__isnull=True)
                | (
                    Q(status=ConcernStatus.DECIDED.value, decided_by__isnull=False)
                    & ~Q(decision="")
                ),
                name="ethics_concern_decided",
            ),  # fmt: skip
        ]

    def __str__(self) -> str:
        return f"bid {self.bid_id} {self.concern_id}"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


class RetainageKind(StrEnum):
    """9.9 "retainage held and released per subcontract" (B53b2)."""

    HELD = "Held"
    RELEASED = "Released"


class Retainage(Stamped):
    """9.9 retainage held or released on a subcontract package (B53b2), RET-<NNNN>, the
    amount a Tracked value. Never edited or deleted."""

    pk = models.CompositePrimaryKey("bid", "retainage_id")
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="+")
    retainage_id = models.TextField()
    package_id = models.TextField()
    package = _same_bid("purchasing.PoPackage", "package_id", "package_id")
    kind = models.TextField()
    amount = TrackedField()
    note = models.TextField(blank=True, default="")

    class Meta:
        db_table = "retainage"
        constraints = [
            models.CheckConstraint(condition=~Q(retainage_id=""), name="retainage_id_filled"),
            models.CheckConstraint(
                condition=Q(kind__in=_values(RetainageKind)), name="retainage_kind"
            ),
        ]

    def __str__(self) -> str:
        return f"bid {self.bid_id} {self.retainage_id} ({self.package_id} {self.kind})"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


class TermsForm(StrEnum):
    """9.8a package_terms "Form used"."""

    COMPANY_PO = "Company PO terms"
    COMPANY_SUBCONTRACT = "Company subcontract form"
    SUPPLIER_OWN = "Supplier's own terms"
    CUSTOMER_FORM = "Form the customer requires"


class TermsResult(StrEnum):
    """9.8a back-to-back checklist result."""

    MATCH = "Match"
    DIFFERENT = "Different"
    NOT_APPLICABLE = "Not applicable"
    UNKNOWN = "Unknown"


class TermsDecision(StrEnum):
    ACCEPTED = "Accepted"
    REJECTED = "Rejected"


class PackageTerms(Stamped):
    """9.8a package_terms: one record per package (B75c): the form used and the package's
    payment terms (payment_days, retainage_pct, retainage_release) beside the prime's
    payment clause (prime_req_id = its T1 row; prime_payment_days = the most days the prime
    allows for paying a sub; prime_retainage_pct = the most retainage it allows). Money and
    durations are Tracked values: Unknown stays Unknown (5.1)."""

    pk = models.CompositePrimaryKey("bid", "package_id")
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="+")
    package_id = models.TextField()
    package = _same_bid("purchasing.PoPackage", "package_id", "package_id")
    form_used = models.TextField()
    payment_days = TrackedField()
    retainage_pct = TrackedField()
    retainage_release = models.TextField(blank=True, default="")
    prime_req_id = models.TextField(null=True, blank=True)  # noqa: DJ001 (FK compliance_req)
    prime_req = _same_bid("estimating.ComplianceReq", "prime_req_id", "req_id")
    prime_payment_days = TrackedField()
    prime_retainage_pct = TrackedField()

    class Meta:
        db_table = "package_terms"
        constraints = [
            models.CheckConstraint(
                condition=Q(form_used__in=_values(TermsForm)), name="package_terms_form"
            ),
        ]

    def __str__(self) -> str:
        return f"bid {self.bid_id} package terms of {self.package_id}"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


class TermsItem(Stamped):
    """9.8a back-to-back checklist row: the prime's value, the package's value and a result
    (Match, Different, Not applicable, Unknown); Not applicable keeps its reason. material is
    Y, N or Unknown (7.4h). source is Manual or PUR-07 (B75d)."""

    pk = models.CompositePrimaryKey("bid", "package_id", "seq")
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="+")
    package_id = models.TextField()
    package = _same_bid("purchasing.PoPackage", "package_id", "package_id")
    seq = models.PositiveSmallIntegerField()
    item = models.TextField()
    prime_value = models.TextField(blank=True, default="")
    prime_source = models.TextField(blank=True, default="")
    package_value = models.TextField(blank=True, default="")
    package_source = models.TextField(blank=True, default="")
    result = models.TextField(default=TermsResult.UNKNOWN.value)
    reason = models.TextField(blank=True, default="")
    material = models.TextField(default="Unknown")
    source = models.TextField(default="Manual")

    class Meta:
        db_table = "terms_item"
        constraints = [
            models.CheckConstraint(
                condition=Q(result__in=_values(TermsResult)), name="terms_item_result"
            ),
            models.CheckConstraint(
                condition=Q(material__in=["N", "Unknown", "Y"]), name="terms_item_material"
            ),
            models.CheckConstraint(
                condition=~Q(result="Not applicable") | ~Q(reason=""), name="terms_item_na_reason"
            ),
        ]

    def __str__(self) -> str:
        return f"bid {self.bid_id} {self.package_id} terms item {self.seq}: {self.item}"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


class TermsException(Stamped):
    """9.8a supplier exception: clause, summary, decision and who decided
    (decided_by = created_by); EXC-<NNNN>. Never edited."""

    pk = models.CompositePrimaryKey("bid", "exception_id")
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="+")
    exception_id = models.TextField()
    package_id = models.TextField()
    package = _same_bid("purchasing.PoPackage", "package_id", "package_id")
    clause = models.TextField()
    summary = models.TextField()
    decision = models.TextField()

    class Meta:
        db_table = "terms_exception"
        constraints = [
            models.CheckConstraint(
                condition=Q(decision__in=_values(TermsDecision)), name="terms_exception_decision"
            ),
            models.CheckConstraint(
                condition=~Q(clause="") & ~Q(summary=""), name="terms_exception_filled"
            ),
        ]

    def __str__(self) -> str:
        return f"bid {self.bid_id} {self.exception_id} ({self.package_id})"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


class TermsApproval(Stamped):
    """9.8a Contracts Lead approval of one Different or Unknown item: reason, the T9 risk row
    (risk_id), designation, and an optional evidence file. Never edited; it holds only while
    the item has not been changed since (created_at after the item's updated_at)."""

    pk = models.CompositePrimaryKey("bid", "approval_id")
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="+")
    approval_id = models.TextField()
    package_id = models.TextField()
    package = _same_bid("purchasing.PoPackage", "package_id", "package_id")
    seq = models.PositiveSmallIntegerField()
    reason = models.TextField()
    risk_id = models.TextField()
    risk = _same_bid("estimating.Risk", "risk_id", "risk_id")
    designation = models.TextField()
    evidence = models.ForeignKey(
        "core.BidFile", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )

    class Meta:
        db_table = "terms_approval"
        constraints = [
            models.CheckConstraint(condition=~Q(reason=""), name="terms_approval_reason"),
            models.CheckConstraint(condition=~Q(risk_id=""), name="terms_approval_risk"),
        ]

    def __str__(self) -> str:
        return f"bid {self.bid_id} {self.approval_id} ({self.package_id} item {self.seq})"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


class FoundAt(StrEnum):
    """9.10 NCR "where it was found"."""

    RECEIVING = "Receiving"
    IN_PROCESS = "In process"
    AT_CUSTOMER = "At the customer"


class Disposition(StrEnum):
    """9.10 NCR dispositions, decided by a material review with a Quality Reviewer approval."""

    USE_AS_IS = "Use as is"
    REWORK = "Rework"
    REPAIR = "Repair"
    RETURN = "Return to supplier"
    SCRAP = "Scrap"


class MoveKind(StrEnum):
    """9.10 "quarantined material cannot be issued or returned until it is dispositioned"
    (B76a). TODO(design): 9.10 names no issue/return record; this is the smallest one."""

    ISSUE = "Issued"
    RETURN = "Returned to supplier"


class Quarantine(Stamped):
    """9.10 a receiving line marked Quarantined (B76a), one per line_receipt row. It holds
    until an NCR on that receipt has a disposition. suspect_counterfeit is 9.10 "suspect
    counterfeit parts: quarantined, never returned to the supplier until decided": its two
    regulatory_check rows (the contract's counterfeit-part clauses, the company's AS9100
    system) are clause_check and as9100_check."""

    pk = models.CompositePrimaryKey("bid", "receipt_id")
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="+")
    receipt_id = models.TextField()
    receipt = _same_bid("purchasing.LineReceipt", "receipt_id", "receipt_id")
    package_id = models.TextField()
    item_id = models.TextField()
    reason = models.TextField()
    suspect_counterfeit = models.BooleanField(default=False)
    clause_check = models.ForeignKey(
        "estimating.RegulatoryCheck", on_delete=models.PROTECT, null=True, related_name="+"
    )
    as9100_check = models.ForeignKey(
        "estimating.RegulatoryCheck", on_delete=models.PROTECT, null=True, related_name="+"
    )

    class Meta:
        db_table = "quarantine"
        constraints = [
            models.CheckConstraint(condition=~Q(reason=""), name="quarantine_reason_filled"),
        ]

    def __str__(self) -> str:
        return f"bid {self.bid_id} quarantine of {self.receipt_id}"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


class Ncr(Stamped):
    """9.10 nonconformance report (B76a), NCR-<NNNN>: package, line (receipt_id, optional),
    Item ID, supplier (vendor_id), description, quantity, where found and evidence.
    customer_approval is whether the contract requires the customer's or Government's
    approval of Use as is / Repair: "Required" with its T1 row (customer_req_id), "Not
    required" with a basis, or "" (not settled; blocks those dispositions)."""

    pk = models.CompositePrimaryKey("bid", "ncr_id")
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="+")
    ncr_id = models.TextField()
    package_id = models.TextField()
    package = _same_bid("purchasing.PoPackage", "package_id", "package_id")
    item_id = models.TextField()
    item = _same_bid("purchasing.PurchasingItem", "item_id", "item_id")
    receipt_id = models.TextField(null=True, blank=True)  # noqa: DJ001 (FK line_receipt)
    receipt = _same_bid("purchasing.LineReceipt", "receipt_id", "receipt_id")
    vendor_id = models.TextField()
    vendor = _same_bid("purchasing.Vendor", "vendor_id", "vendor_id")
    description = models.TextField()
    quantity = TrackedField()
    found_at = models.TextField()
    evidence = models.ForeignKey("core.BidFile", on_delete=models.PROTECT, related_name="+")
    customer_approval = models.TextField(blank=True, default="")
    customer_req_id = models.TextField(null=True, blank=True)  # noqa: DJ001 (FK compliance_req)
    customer_req = _same_bid("estimating.ComplianceReq", "customer_req_id", "req_id")
    customer_basis = models.TextField(blank=True, default="")

    class Meta:
        db_table = "ncr"
        constraints = [
            models.CheckConstraint(condition=~Q(ncr_id=""), name="ncr_id_filled"),
            models.CheckConstraint(condition=~Q(description=""), name="ncr_description"),
            models.CheckConstraint(condition=Q(found_at__in=_values(FoundAt)), name="ncr_found"),
            models.CheckConstraint(
                condition=Q(customer_approval="")
                | Q(customer_approval="Required", customer_req_id__isnull=False)
                | (Q(customer_approval="Not required") & ~Q(customer_basis="")),
                name="ncr_customer_approval",
            ),
        ]

    def __str__(self) -> str:
        return f"bid {self.bid_id} {self.ncr_id} ({self.item_id})"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


class NcrDisposition(Stamped):
    """9.10 the material review's disposition of one NCR with the Quality Reviewer's
    approval (B76a; 5.4 approval fields: action = disposition, person = created_by,
    designation, date = created_at, evidence = the material review record).
    customer_evidence is the customer's or Government's approval, needed for Use as is and
    Repair when the NCR's contract requires it. One per NCR; never edited or deleted."""

    pk = models.CompositePrimaryKey("bid", "ncr_id")
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="+")
    ncr_id = models.TextField()
    ncr = _same_bid("purchasing.Ncr", "ncr_id", "ncr_id")
    disposition = models.TextField()
    reason = models.TextField()
    designation = models.TextField()
    evidence = models.ForeignKey("core.BidFile", on_delete=models.PROTECT, related_name="+")
    customer_evidence = models.ForeignKey(
        "core.BidFile", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )

    class Meta:
        db_table = "ncr_disposition"
        constraints = [
            models.CheckConstraint(
                condition=Q(disposition__in=_values(Disposition)), name="ncr_disposition_kind"
            ),
            models.CheckConstraint(condition=~Q(reason=""), name="ncr_disposition_reason"),
        ]

    def __str__(self) -> str:
        return f"bid {self.bid_id} {self.ncr_id}: {self.disposition}"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


class MaterialMove(Stamped):
    """9.10 material issued or returned to the supplier from a receiving line (B76a),
    MOV-<NNNN>; refused while the line is quarantined and not dispositioned."""

    pk = models.CompositePrimaryKey("bid", "move_id")
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="+")
    move_id = models.TextField()
    receipt_id = models.TextField()
    receipt = _same_bid("purchasing.LineReceipt", "receipt_id", "receipt_id")
    kind = models.TextField()
    note = models.TextField(blank=True, default="")

    class Meta:
        db_table = "material_move"
        constraints = [
            models.CheckConstraint(
                condition=Q(kind__in=_values(MoveKind)), name="material_move_kind"
            ),
        ]

    def __str__(self) -> str:
        return f"bid {self.bid_id} {self.move_id} ({self.receipt_id})"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


class CarEventKind(StrEnum):
    """9.10 supplier corrective action request: "the supplier's response and a verification
    record" (B76b)."""

    RESPONSE = "Supplier response"
    VERIFICATION = "Verification"


class CarOutcome(StrEnum):
    """A verification's outcome; Effective closes the request (B76b). TODO(design): 9.10
    names no outcome list."""

    EFFECTIVE = "Effective"
    NOT_EFFECTIVE = "Not effective"


class CorrectiveAction(Stamped):
    """9.10 supplier corrective action request (B76b), CAR-<NNNN>: issued from an NCR to its
    supplier with a due date and what is asked. The issuer is created_by. Never edited or
    deleted; its responses and verifications are CarEvent rows."""

    pk = models.CompositePrimaryKey("bid", "car_id")
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="+")
    car_id = models.TextField()
    ncr_id = models.TextField()
    ncr = _same_bid("purchasing.Ncr", "ncr_id", "ncr_id")
    vendor_id = models.TextField()
    vendor = _same_bid("purchasing.Vendor", "vendor_id", "vendor_id")
    request = models.TextField()
    due = models.DateField()

    class Meta:
        db_table = "corrective_action"
        constraints = [
            models.CheckConstraint(condition=~Q(car_id=""), name="car_id_filled"),
            models.CheckConstraint(condition=~Q(request=""), name="car_request_filled"),
        ]
        indexes = [models.Index(fields=["bid", "ncr_id"], name="car_ncr_idx")]

    def __str__(self) -> str:
        return f"bid {self.bid_id} {self.car_id} ({self.ncr_id})"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


class CarEvent(Stamped):
    """One supplier response or one verification of a corrective action request (B76b),
    CAE-<NNNN>, with its file. A verification is the Quality Reviewer's approval (4A; 5.4
    fields: action = outcome, person = created_by, designation, date = created_at, evidence).
    Never edited or deleted."""

    pk = models.CompositePrimaryKey("bid", "event_id")
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="+")
    event_id = models.TextField()
    car_id = models.TextField()
    car = _same_bid("purchasing.CorrectiveAction", "car_id", "car_id")
    kind = models.TextField()
    note = models.TextField()
    evidence = models.ForeignKey("core.BidFile", on_delete=models.PROTECT, related_name="+")
    outcome = models.TextField(blank=True, default="")
    designation = models.TextField(blank=True, default="")

    class Meta:
        db_table = "car_event"
        constraints = [
            models.CheckConstraint(condition=~Q(event_id=""), name="car_event_id_filled"),
            models.CheckConstraint(condition=~Q(note=""), name="car_event_note"),
            models.CheckConstraint(
                condition=Q(kind=CarEventKind.RESPONSE.value, outcome="", designation="")
                | Q(
                    kind=CarEventKind.VERIFICATION.value,
                    outcome__in=_values(CarOutcome),
                    designation="Quality Reviewer",
                ),
                name="car_event_kind",
            ),
        ]
        indexes = [models.Index(fields=["bid", "car_id"], name="car_event_car_idx")]

    def __str__(self) -> str:
        return f"bid {self.bid_id} {self.event_id} ({self.car_id} {self.kind})"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


class RatingResult(StrEnum):
    """The supplier rating against the company threshold (B76b). Unknown is never below."""

    BELOW = "Below threshold"
    MEETS = "At or above threshold"
    UNKNOWN = "Unknown"


class SupplierRating(Stamped):
    """9.10 the supplier rating calculated in code when a package closes (B76b), RAT-<NNNN>,
    one per supplier of the package. Parts and overall are Tracked percentages; threshold is
    the company setting in effect at close. Below threshold flags the vendor's qualification
    (9.7) for review. basis says the counts in words. Never edited or deleted."""

    pk = models.CompositePrimaryKey("bid", "rating_id")
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="+")
    rating_id = models.TextField()
    package_id = models.TextField()
    package = _same_bid("purchasing.PoPackage", "package_id", "package_id")
    vendor_id = models.TextField()
    vendor = _same_bid("purchasing.Vendor", "vendor_id", "vendor_id")
    quality = TrackedField()
    delivery = TrackedField()
    documentation = TrackedField()
    overall = TrackedField()
    threshold = TrackedField()
    result = models.TextField()
    basis = models.TextField()

    class Meta:
        db_table = "supplier_rating"
        constraints = [
            models.CheckConstraint(condition=~Q(rating_id=""), name="rating_id_filled"),
            models.CheckConstraint(
                condition=Q(result__in=_values(RatingResult)), name="rating_result"
            ),
            models.CheckConstraint(  # an Unknown overall or threshold is never "below"
                condition=~Q(result=RatingResult.BELOW.value)
                | Q(overall_value__isnull=False, threshold_value__isnull=False),
                name="rating_below_needs_values",
            ),
        ]
        indexes = [models.Index(fields=["bid", "vendor_id"], name="rating_vendor_idx")]

    def __str__(self) -> str:
        return f"bid {self.bid_id} {self.rating_id} ({self.vendor_id}: {self.result})"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


class Signed(StrEnum):
    """9.9 "the payroll signed": a fact the reviewer records from the payroll (B76c)."""

    YES = "Yes"
    NO = "No"


class LineResult(StrEnum):
    """The outcome of one payroll line's review (B76c). TODO(design): 9.9 names no list."""

    PASSED = "Passed"
    FAILED = "Failed"
    NOT_VERIFIED = "Not verified"


class PayrollReview(Stamped):
    """9.9 / AT-E27 the review record of one Received certified payroll (B76c), PRV-<NNNN>.
    Never edited: a later review of the same payroll is a new row and the newest counts.
    signed records whether the payroll is signed, with its evidence (BidSuite never signs);
    due is the date a failed review asks the subcontractor to correct by; issue_id is the
    Exception raised when the payroll is not signed. The reviewer is created_by."""

    pk = models.CompositePrimaryKey("bid", "review_id")
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="+")
    review_id = models.TextField()
    payroll_id = models.TextField()
    payroll = _same_bid("purchasing.CertifiedPayroll", "payroll_id", "payroll_id")
    signed = models.TextField()
    signed_evidence = models.ForeignKey(
        "core.BidFile", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    due = models.DateField(null=True, blank=True)
    issue_id = models.TextField(null=True, blank=True)  # noqa: DJ001 (composite FK)
    exception = _same_bid("purchasing.PurchasingException", "issue_id", "issue_id")

    class Meta:
        db_table = "payroll_review"
        constraints = [
            models.CheckConstraint(
                condition=Q(signed=Signed.NO.value)
                | Q(signed=Signed.YES.value, signed_evidence__isnull=False),
                name="payroll_review_signed_evidence",
            ),
        ]

    def __str__(self) -> str:
        return f"bid {self.bid_id} {self.review_id} of {self.payroll_id}"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


class PayrollReviewLine(Stamped):
    """One worker line of a payroll review (B76c): classification mapped to the governing
    wage decision (7.4d), the rate and fringe paid (Tracked), an apprentice or trainee entry
    with its program-evidence regulatory_check, the result with its reasons, and the
    Exception raised to the subcontractor when the line failed. Never edited."""

    pk = models.CompositePrimaryKey("bid", "review_id", "line_no")
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="+")
    review_id = models.TextField()
    review = _same_bid("purchasing.PayrollReview", "review_id", "review_id")
    line_no = models.PositiveIntegerField()
    worker = models.TextField()
    classification = models.TextField()
    decision = models.ForeignKey(
        "estimating.WageDecision", on_delete=models.PROTECT, null=True, related_name="+"
    )
    rate = TrackedField()
    fringe = TrackedField()
    apprentice = models.BooleanField(default=False)
    program_check = models.ForeignKey(
        "estimating.RegulatoryCheck", on_delete=models.PROTECT, null=True, related_name="+"
    )
    result = models.TextField()
    reasons = models.TextField(blank=True, default="")
    issue_id = models.TextField(null=True, blank=True)  # noqa: DJ001 (composite FK)
    exception = _same_bid("purchasing.PurchasingException", "issue_id", "issue_id")

    class Meta:
        db_table = "payroll_review_line"
        constraints = [
            models.CheckConstraint(condition=~Q(worker=""), name="payroll_line_worker_filled"),
            models.CheckConstraint(
                condition=Q(result__in=_values(LineResult)), name="payroll_line_result"
            ),
            models.CheckConstraint(  # a failed line raises its Exception (9.9)
                condition=~Q(result=LineResult.FAILED.value) | Q(issue_id__isnull=False),
                name="payroll_line_failed_exception",
            ),
        ]

    def __str__(self) -> str:
        return f"bid {self.bid_id} {self.review_id} line {self.line_no}"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


class PayrollWithholding(Stamped):
    """9.9 "the Contracts Lead records whether payment is withheld" for a failed review
    (B76c), WHP-<NNNN>: withheld Yes/No with the reason. Never edited; the newest counts.
    The Contracts Lead is created_by."""

    pk = models.CompositePrimaryKey("bid", "withholding_id")
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="+")
    withholding_id = models.TextField()
    review_id = models.TextField()
    review = _same_bid("purchasing.PayrollReview", "review_id", "review_id")
    withheld = models.BooleanField()
    reason = models.TextField()
    designation = models.TextField(default="Contracts Lead")

    class Meta:
        db_table = "payroll_withholding"
        constraints = [
            models.CheckConstraint(condition=~Q(reason=""), name="payroll_withholding_reason"),
            models.CheckConstraint(
                condition=Q(designation="Contracts Lead"), name="payroll_withholding_lead"
            ),
        ]

    def __str__(self) -> str:
        return f"bid {self.bid_id} {self.withholding_id} ({self.review_id})"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


class SupportKind(StrEnum):
    """9.11: what supports a purchasing-system criterion (B77)."""

    RECORD = "BidSuite record"
    REPORT = "BidSuite report"
    POLICY = "Company policy"


class PackRecord(StrEnum):
    """9.11: the record kinds the purchasing-system report pack collects, in its order (B77)."""

    AWARD = "Award record"
    SOLE_SOURCE = "Sole-source justification"
    APPROVAL = "Approval within authority"
    FLOWDOWN = "Flowdown with acceptance evidence"
    SAM = "SAM.gov check"
    FASCSA = "FASCSA search"
    CONSENT = "Consent or advance notification"
    QUALIFICATION = "Vendor qualification"
    RATING = "Supplier rating"
    NCR = "Nonconformance report"


class SystemCriterion(Stamped):
    """9.11 one criterion of the purchasing-system clause, entered by the Contracts Lead with
    its citation and baseline (B77), PSC-<NNNN>. Company-wide, not per bid. owner is who
    answers for the criterion while it is a gap (the entering Contracts Lead unless named).
    Never deleted (Stamped.delete refuses)."""

    criterion_id = models.TextField(primary_key=True)
    text = models.TextField()
    citation = models.TextField()  # shown as Not verified (9.11)
    baseline = models.TextField()
    owner = models.ForeignKey("core.User", on_delete=models.PROTECT, related_name="+")

    class Meta:
        db_table = "system_criterion"
        constraints = [
            models.CheckConstraint(
                condition=~Q(text="") & ~Q(citation="") & ~Q(baseline=""),
                name="system_criterion_filled",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.criterion_id} ({self.citation})"


class CriterionSupport(Stamped):
    """9.11 one BidSuite record kind, BidSuite report or company policy outside BidSuite that
    supports a criterion (B77), PSS-<NNNN>. A record target is a PackRecord value; a report
    target is a registered report key; a policy names its document in reference. Never edited
    or deleted."""

    support_id = models.TextField(primary_key=True)
    criterion = models.ForeignKey(SystemCriterion, on_delete=models.PROTECT, related_name="+")
    kind = models.TextField()
    target = models.TextField()
    reference = models.TextField(blank=True, default="")

    class Meta:
        db_table = "criterion_support"
        constraints = [
            models.CheckConstraint(condition=Q(kind__in=_values(SupportKind)), name="support_kind"),
            models.CheckConstraint(condition=~Q(target=""), name="support_target"),
            models.CheckConstraint(  # a record target is one of the pack's record kinds
                condition=~Q(kind=SupportKind.RECORD.value) | Q(target__in=_values(PackRecord)),
                name="support_record_kind",
            ),
            models.CheckConstraint(  # a company policy names where it is kept
                condition=~Q(kind=SupportKind.POLICY.value) | ~Q(reference=""),
                name="support_policy_reference",
            ),
            models.UniqueConstraint(
                fields=["criterion", "kind", "target"], name="support_one_per_target"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.support_id} {self.criterion_id}: {self.kind} {self.target}"


# ---- 9.7 qualification requirements by package type (block B104) ----


class QualificationRequirement(Stamped):
    """9.7 "a company setting, 'qualification requirements by package type'" (B104): one
    row says whether a package kind (PO, Subcontract) needs a kind of qualification record,
    with the reason. Never edited or deleted: a change is a new row and the old one is
    marked superseded (superseded_by); the current row of a pair decides."""

    requirement_id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    package_kind = models.TextField()
    kind = models.TextField()
    required = models.BooleanField()
    reason = models.TextField()
    superseded_by = models.ForeignKey(
        "self", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )

    class Meta:
        db_table = "qualification_requirement"
        constraints = [
            models.CheckConstraint(
                condition=Q(package_kind__in=_values(PackageKind)), name="qreq_package_kind"
            ),
            models.CheckConstraint(
                condition=Q(kind__in=_values(QualificationKind)), name="qreq_kind"
            ),
            models.CheckConstraint(condition=~Q(reason=""), name="qreq_reason"),
        ]

    def __str__(self) -> str:
        need = "needs" if self.required else "does not need"
        return f"{self.package_kind} {need} {self.kind}"

    @property
    def audit_bid_ref(self) -> str:
        return ""
