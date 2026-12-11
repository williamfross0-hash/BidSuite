"""Purchasing tables (design 9.1, 9.2, 9.2a, 9.2b; B42a).

PurchasingWorkbook is the bid's Purchasing header (mode, Search_Mode, workbook version).
PoPackage is 9.2b po_package; PurchasingItem is 9.2b purchasing_item, one row per Item ID
(the Purchasing sheet). PurchasingException and ExceptionLink are 9.2b purchasing_exception
and exception_link (the Exceptions sheet; B42b). Keys are (bid_id, own text ID) and every
reference carries bid_id, so a record can only point at records of the same bid (9.2b);
the composite FOREIGN KEYs a ForeignObject does not create are added by migrations 0001
and 0002. Rows are stamped, never deleted
(Stamped) and change-logged (B12).

TODO(design): 9.2b has no table for the workbook header (9.2a control block: mode,
Search_Mode, workbook version); purchasing_workbook here, one row per bid.
TODO(design): 9.2b names recommended/selected/estimate_basis_quote_id FKs to quote; the
quote table is B43's, so they are text here and B43 adds the deferred FKs.
TODO(design): 9.2a lists more purchasing_item fields ("remaining 9.2a Purchasing fields
omitted", 9.2b); built: Identification, Quantities and the 9.2b DDL columns. The Technical,
Schedule and Quote-summary groups are left to the blocks that fill them (B43, B44, B46).
"""

from typing import Any

from django.db import models
from django.db.models import Q

from app.estimating.models import Bid, Stamped
from app.purchasing.contracts import (
    DEFAULT_SEARCH_MODE,
    ExceptionSource,
    ExceptionStatus,
    LinkedRecord,
    PackageKind,
    PurchasingMode,
    QuantityBasis,
    ResearchAction,
    Responsibility,
    SearchMode,
    SourcingCategory,
)
from app.rules.fields import TrackedField
from app.rules.status import PoStatus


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

    TODO(design): 9.2b checks (bid_id, record_id) per record_type with a trigger; the Quote,
    Submittal, Flowdown and Vendor tables do not exist yet (B43, B44), so the check is in
    exceptions.link() (Item → purchasing_item only); the trigger belongs with those tables.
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
