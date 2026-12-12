"""The eight sheets of the Purchasing workbook (design 9.2a; block B45c1).

Each sheet is a list of columns in the 9.2a field order: the header, how the cell is read
from the record, and whether a person may edit it in Excel. Editable columns are the ones a
re-upload reads back (9.5, B45c2); every other column (IDs, derived lists, calculated cost
fields, statuses a person sets by a recorded action) is shaded and locked. Values cross as
text: Unknown, Not verified, Not applicable and Known zero are written in words, never as 0
(5.1). Rows are keyed by the permanent text IDs only (9.2b "Import and export").

The Quotes sheet shows the B45b QuotePrice fields and the quoteprices.quote_cost() fields
read-only: a supplier's offer is entered once in BidSuite and never edited (CLAUDE.md), and
the calculated fields are BidSuite's. The sheet is confidential (9.2a §10).

TODO(design): 9.2a lists fields that no table holds yet (Purchasing: the Technical
requirements group, early-release decision, order/fabrication conditions; Vendors: none;
Submittals: transmittal and referral fields live on submittal_event and are shown as the
history text). They are left out rather than written as columns nobody can keep;
recommended: a purchasing_item side table for the Technical requirements group (B46).
"""

import uuid
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import date
from typing import Any

from app.estimating.grids import tracked_text
from app.exports.contracts import Sheet
from app.exports.live import LiveSheet
from app.purchasing import buyout, changes, flowdowns, sources, submittals
from app.purchasing.contracts import (
    ExceptionStatus,
    ResearchAction,
    Responsibility,
    SourceRestriction,
)
from app.purchasing.models import (
    ExceptionLink,
    ItemRequirement,
    ItemSchedule,
    PurchasingException,
    PurchasingItem,
    Quote,
    QuotePrice,
    Submittal,
    SubmittalEvent,
    Vendor,
)
from app.purchasing.quoteprices import QuoteCost, quote_cost
from app.purchasing.schedule import latest_order_date
from app.purchasing.selection import item_flags, quote_flags
from app.rules.tracked import Tracked, TrackedDate

YES_NO = ("Yes", "No")
USE = ("Use", "Do not use")
NOT_RECORDED = "Unknown – not recorded"
CHOICES = {
    "source_restriction": tuple(e.value for e in SourceRestriction),
    "search_restricted": YES_NO,
}
# 9.2a Purchasing, Technical requirements group (ItemRequirement, B46a): attribute, header.
REQUIREMENT = (
    ("manufacturer", "Manufacturer"), ("model_number", "Exact model/part number"),
    ("required_attributes", "Required size, capacity, material, finish, rating, voltage, "
     "configuration, certifications, accessories"),
    ("acceptable_manufacturers", "Acceptable-manufacturer list"),
    ("source_restriction", "Source restriction"),
    ("mandated_seller", "Mandated seller/channel"),
    ("substitution_conditions", "Substitution conditions"),
    ("domestic_content", "Domestic-content and prohibited-source determination"),
    ("search_restricted", "Search restricted"), ("source_evidence", "Source evidence"),
)  # fmt: skip


@dataclass(frozen=True)
class Col:
    header: str
    read: Callable[[Any], str]
    edit: bool = False
    choices: tuple[str, ...] = ()


@dataclass(frozen=True)
class Built:
    """One sheet ready to write, plus its Agent Baseline rows (record ID, field, value)."""

    sheet: Sheet
    live: LiveSheet
    baseline: tuple[tuple[str, str, str], ...]


def text(value: object) -> str:
    """A stored value as the workbook shows it."""
    if isinstance(value, Tracked):
        return tracked_text(value)
    if isinstance(value, TrackedDate):
        if value.value is None:
            return str(value.marker.value)
        shown = value.value.isoformat()
        return f"{shown} ({value.marker.value})" if value.marker.value else shown
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if isinstance(value, date):
        return value.isoformat()
    return "" if value is None else str(value)


def a(name: str, header: str, edit: bool = False, choices: tuple[str, ...] = ()) -> Col:
    """A column read straight from the record's attribute."""
    return Col(header, lambda r: text(getattr(r, name)), edit, choices)


def build(
    key: str, name: str, cols: list[Col], records: Iterable[Any], ident: Callable[[Any], str]
) -> Built:
    rows, base = [], []
    for record in records:
        line = tuple(c.read(record) for c in cols)
        rows.append(line)
        rid = ident(record)
        base += [(rid, c.header, v) for c, v in zip(cols, line, strict=True) if c.edit]
    locked = frozenset(i for i, c in enumerate(cols) if not c.edit)
    sheet = Sheet(
        key=key,
        name=name,
        headers=tuple(c.header for c in cols),
        rows=tuple(rows),
        choices={i: c.choices for i, c in enumerate(cols) if c.choices},
        read_only=locked,
    )
    return Built(sheet, LiveSheet(locked=locked), tuple(base))


def _cost(cost: QuoteCost | None) -> str:
    if cost is None:
        return ""
    if cost.complete:
        return f"{tracked_text(cost.delivered)} ({cost.label})"
    return f"{cost.known_subtotal.normalize():f} ({cost.label})"


def purchasing(bid_id: uuid.UUID) -> Built:
    """1 Purchasing: one row per purchase item (9.2a §6)."""
    items = PurchasingItem.objects.filter(bid_id=bid_id).order_by("item_id")
    sched = {s.item_id: s for s in ItemSchedule.objects.filter(bid_id=bid_id)}
    reqs = {r.item_id: r for r in ItemRequirement.objects.filter(bid_id=bid_id)}
    quotes = Quote.objects.filter(bid_id=bid_id, is_current=True)
    slot = {(q.item_id, q.slot): q for q in quotes}
    prices = {p.quote_id: p for p in QuotePrice.objects.filter(bid_id=bid_id)}
    costs = {q.quote_id: quote_cost(bid_id, q.quote_id) for q in quotes}
    var = {v.key: v for v in buyout.variance(bid_id).items}

    def s(name: str) -> Callable[[Any], str]:
        return lambda i: text(getattr(sched[i.item_id], name)) if i.item_id in sched else ""

    def r(name: str) -> Callable[[Any], str]:
        return lambda i: text(getattr(reqs[i.item_id], name)) if i.item_id in reqs else ""

    def q(n: int, read: Callable[[Quote], str]) -> Callable[[Any], str]:
        return lambda i: read(slot[(i.item_id, n)]) if (i.item_id, n) in slot else ""

    def chosen(i: PurchasingItem) -> str:
        return _cost(costs.get(i.selected_quote_id or ""))

    cols = [
        a("item_id", "Item ID"), a("takeoff_rev", "Takeoff revision"),
        a("parent_item_id", "Parent assembly"),
        Col("Active/superseded", lambda i: "Active" if i.active else "Superseded"),
        a("research_action", "Research action", True, tuple(e.value for e in ResearchAction)),
        a("description", "Description", True), a("trade", "Trade/category", True),
        a("spec_section", "Specification section and paragraph", True),
        a("sheet_detail", "Drawing sheet/detail", True), a("equipment_tag", "Equipment tag", True),
        a("location", "Location", True), a("bid_item", "CLIN or bid item", True),
        a("work_package", "Work package", True), a("alternate", "Base/option/alternate", True),
        a("responsibility", "Purchasing responsibility", True,
          tuple(e.value for e in Responsibility)),
        a("package_id", "PO or subcontract package", True),
        a("include_in_estimate", "Include in estimate", True, YES_NO),
        a("include_reason", "Include in estimate reason", True),
        *(Col(head, r(name), True, CHOICES.get(name, ())) for name, head in REQUIREMENT),
        a("documented_qty", "Documented quantity"), a("base_unit", "Base unit"),
        a("quantity_basis", "Basis"), a("confidence", "Confidence"),
        a("allowance_qty", "Allowance/spares", True),
        a("committed_qty", "Quantity available or committed", True),
        a("override_qty", "User override quantity", True),
        a("override_reason", "User override reason", True),
        Col("Need-by date", s("need_by"), True),
        Col("Schedule activity", s("schedule_activity"), True),
        Col("Long-lead", s("long_lead"), True, YES_NO),
        Col("Latest order date", lambda i: text(latest_order_date(bid_id, i.item_id))),
        Col("Submittal IDs", lambda i: "; ".join(
            f"{sid} rev {rev}" for sid, rev in submittals.item_submittals(bid_id, i.item_id))),
        Col("Release blockers", lambda i: "; ".join(
            submittals.release_blockers(bid_id, i.item_id))),
        a("recommended_quote_id", "Recommended Quote ID"),
        a("selected_quote_id", "Selected Quote ID", True),
        a("estimate_basis_quote_id", "Estimate-basis Quote ID"),
        Col("Buyout amount and completeness", chosen),
        a("basis_amount", "Basis-of-estimate amount"),
        Col("Variance", lambda i: " – ".join(x for x in (tracked_text(var[i.item_id].variance),
            var[i.item_id].flag) if x) if i.item_id in var else ""),
        a("purchase_status", "Purchase status"), a("hold", "HOLD"),
        Col("Review flags", lambda i: "; ".join(item_flags(bid_id, i.item_id))),
        a("notes", "User notes", True),
    ]  # fmt: skip
    for n in (1, 2, 3):
        cols += [
            Col(f"Quote {n} supplier", q(n, lambda x: x.supplier_name or
                (x.slot_not_applicable_reason or ""))),
            Col(f"Quote {n} evidence type", q(n, lambda x: x.evidence_type or "")),
            Col(f"Quote {n} normalized unit price",
                q(n, lambda x: tracked_text(costs[x.quote_id].normalized_unit_price))),
            Col(f"Quote {n} cost", q(n, lambda x: _cost(costs[x.quote_id]))),
            Col(f"Quote {n} lead time", q(n, lambda x: text(
                prices[x.quote_id].lead_time) if x.quote_id in prices else "")),
            Col(f"Quote {n} Quote ID", q(n, lambda x: x.quote_id)),
        ]  # fmt: skip
    return build("purchasing", "Purchasing", cols, items, lambda i: i.item_id)


VENDOR_FIELDS = (
    ("approval_status", "Approval status"), ("scope", "Approval scope"),
    ("approval_basis", "Approval basis"), ("approver", "Approver"),
    ("approval_date", "Approval date"), ("search_priority", "Search priority"),
    ("legal_name", "Legal name"), ("trading_names", "Trading names"),
    ("vendor_type", "Manufacturer/distributor type"), ("product_categories", "Product categories"),
    ("represented_brands", "Represented brands"),
    ("distributor_evidence", "Authorized-distributor evidence"), ("website", "Website"),
    ("us_presence", "US-presence verification"), ("street", "Street"), ("city", "City"),
    ("state", "State"), ("zip_code", "ZIP"), ("country", "Country"),
    ("sam_registration_status", "SAM.gov registration"),
    ("sam_exclusion_status", "SAM.gov exclusion"), ("sam_checked_date", "SAM.gov checked date"),
    ("sam_checked_by", "SAM.gov checked by"), ("size_status", "Size and socioeconomic status"),
    ("size_evidence", "Size evidence"), ("sales_contact", "Sales contact"),
    ("contact_title", "Title/department"), ("rfq_email", "Public RFQ email"),
    ("telephone", "Telephone/extension"), ("alternate_contact", "Alternate contact"),
    ("rfq_url", "RFQ URL"), ("payment_terms", "Standard payment terms"),
    ("shipping_terms", "Shipping terms"), ("last_verified", "Last verified date"),
    ("source", "Source"), ("notes", "User notes"),
)  # fmt: skip


def vendors(bid_id: uuid.UUID) -> Built:
    """2 Vendors: the vendor table (9.2a §7); the Search selector is written above it."""
    cols = [a("vendor_id", "Vendor ID"), a("use_flag", "Use", True, USE)]
    cols += [a(n, h, True) for n, h in VENDOR_FIELDS]
    rows = Vendor.objects.filter(bid_id=bid_id).order_by("vendor_id")
    return build("vendors", "Vendors", cols, rows, lambda v: v.vendor_id)


QUOTE_TEXT = (
    ("contact", "Contact or department"), ("email", "Email"), ("telephone", "Telephone/extension"),
    ("address", "Address"), ("website", "Website"), ("rfq_url", "RFQ URL"),
    ("us_presence", "US presence"), ("sam_status", "SAM.gov status"), ("evidence", "Evidence"),
    ("manufacturer", "Manufacturer"), ("model_number", "Full model/part number"),
    ("seller_sku", "Seller SKU"), ("configuration", "Configuration"), ("condition", "Condition"),
    ("accessories", "Included accessories"), ("match", "Exact/alternative match"),
    ("deviations", "Deviations"), ("authorization_evidence", "Seller authorization evidence"),
    ("restriction_check", "Source restriction check"), ("product_origin", "Product origin"),
    ("domestic_evidence", "Domestic-content and prohibited-source evidence"),
    ("unresolved_approvals", "Unresolved approvals"),
)  # fmt: skip
PRICE_FIELDS = (
    ("quote_number", "Quote number"), ("quote_date", "Quote date"), ("expiration", "Expiration"),
    ("date_checked", "Date checked"), ("currency", "Currency"),
    ("unit_price", "Price per selling unit"), ("selling_unit", "Selling unit"),
    ("pack_content", "Pack content"), ("minimum_order", "Minimum order"),
    ("price_tier", "Price tier"), ("required_qty", "Required quantity"),
)  # fmt: skip
CHARGES = (("discounts", "Discounts"), ("freight", "Freight"), ("tax", "Tax"),
           ("other_charges", "Other charges"))  # fmt: skip
DELIVERY = (
    ("completeness", "Completeness and exclusions"), ("stock", "Stock"),
    ("availability", "Availability"), ("lead_time", "Lead time (days)"),
    ("lead_time_clock", "Lead time clock starts"), ("quoted_delivery", "Quoted delivery date"),
    ("destination", "Destination and assumptions"), ("payment_terms", "Payment terms"),
    ("retainage", "Retainage"), ("warranty", "Warranty"),
    ("return_terms", "Return/restocking terms"), ("source_reference", "Source URL or quote file"),
)  # fmt: skip
RECOMMENDATION = (
    ("eligibility", "Eligibility status"), ("ranking_reason", "Ranking reason"),
    ("fallback_reason", "Fallback reason"), ("missing_evidence", "Missing evidence"),
    ("next_action", "Next action"), ("notes", "User notes"),
)  # fmt: skip


def quotes(bid_id: uuid.UUID) -> Built:
    """3 Quotes: one record per Item ID, supplier offer and revision (9.2a §8–§10)."""
    prices = {p.quote_id: p for p in QuotePrice.objects.filter(bid_id=bid_id)}
    rows = list(Quote.objects.filter(bid_id=bid_id).order_by("item_id", "slot", "quote_id"))
    costs = {r.quote_id: quote_cost(bid_id, r.quote_id) for r in rows}

    def p(name: str, header: str) -> Col:
        return Col(header, lambda r: text(getattr(prices[r.quote_id], name))
                   if r.quote_id in prices else NOT_RECORDED)  # fmt: skip

    def c(read: Callable[[QuoteCost], object], header: str) -> Col:
        return Col(header, lambda r: text(read(costs[r.quote_id])))

    cols = [
        a("quote_id", "Quote ID"), a("item_id", "Item ID"), a("slot", "Slot"),
        Col("Current/Archived", lambda r: "Current" if r.is_current else "Archived"),
        a("keep_lock", "Keep this quote", True, YES_NO), a("vendor_id", "Vendor ID"),
        a("supplier_name", "Legal supplier name"), a("listed_status", "Listed/outside-list status"),
        *(a(n, h, True) for n, h in QUOTE_TEXT),
        a("evidence_type", "Evidence type"), *(p(n, h) for n, h in PRICE_FIELDS),
        c(lambda k: k.order_qty, "Vendor order quantity"), p("conversion", "Base-unit conversion"),
        c(lambda k: k.normalized_unit_price, "Normalized unit price"),
        c(lambda k: k.extension, "Extension"), *(p(n, h) for n, h in CHARGES),
        c(lambda k: k.known_subtotal.normalize(), "Known subtotal"),
        c(lambda k: k.delivered, "Complete delivered cost"), c(lambda k: k.label, "Cost label"),
        *(p(n, h) for n, h in DELIVERY), *(a(n, h, n != "fallback_reason")
                                           for n, h in RECOMMENDATION),
        a("mandatory_seller", "Mandatory seller"), a("requirement_source", "Requirement source"),
        a("hold_reason", "HOLD reason"), a("slot_not_applicable_reason", "Slot not applicable"),
        Col("Review flags", lambda r: "; ".join(quote_flags(bid_id, r.quote_id))),
    ]  # fmt: skip
    return build("quotes", "Quotes", cols, rows, lambda r: r.quote_id)


SUBMITTAL_EDIT = (
    ("title", "Title"), ("spec_section", "Specification section and paragraph"),
    ("drawing_ref", "Drawing reference"), ("required_deliverable", "Required deliverable"),
    ("sd_designation", "Contract SD designation"),
    ("government_approval", "Government approval (Yes) or information only (No)"),
    ("proposed_product", "Proposed manufacturer/model"), ("supplier", "Supplier"),
    ("preparer", "Responsible preparer/subcontractor"), ("qc_reviewer", "Contractor QC reviewer"),
    ("approving_authority", "Approving authority"),
    ("planned_preparation", "Planned preparation date"),
    ("planned_submission", "Planned submission date"), ("review_period", "Review period (days)"),
    ("review_basis", "Calendar/working-day basis"), ("approval_needed", "Approval-needed date"),
    ("material_needed", "Material-needed date"), ("schedule_activity", "Schedule activity"),
)  # fmt: skip


def _history(sub: Submittal) -> str:
    events = SubmittalEvent.objects.filter(
        bid_id=sub.bid_id, submittal_id=sub.submittal_id, revision=sub.revision
    ).order_by("event_no")
    return "; ".join(
        " ".join(
            x
            for x in (e.event_date.isoformat(), e.event, e.action_code, e.transmittal_no, e.actor)
            if x
        )  # fmt: skip
        for e in events
    )


def submittals_sheet(bid_id: uuid.UUID) -> Built:
    """4 Submittals: one row per package or deliverable and revision (9.2a §11)."""
    cols = [
        a("submittal_id", "Submittal ID"), a("revision", "Revision"),
        Col("Current/superseded", lambda r: "Current" if r.is_current else "Superseded"),
        a("deliverable_type", "Deliverable type"),
        Col("Affected Item IDs", lambda r: "; ".join(
            submittals.affected_items(bid_id, r.submittal_id, r.revision))),
        *(a(n, h, True) for n, h in SUBMITTAL_EDIT),
        Col("Review history", _history), a("status", "Status"),
        a("normalized_status", "Normalized status"),
        a("original_code", "Original disposition code"),
        a("comments", "Comments and conditions", True),
        a("resubmission_required", "Resubmission required"),
        a("approval_date", "Actual approval date"), a("approval_authority", "Approval authority"),
        a("approval_evidence", "Approval record source"),
        a("release_conditions", "Release conditions", True),
        a("agency_register_required", "Agency register required", True, YES_NO),
        a("agency_system_name", "Agency system name", True),
    ]  # fmt: skip
    rows = Submittal.objects.filter(bid_id=bid_id).order_by("submittal_id", "revision")
    return build("submittals", "Submittals", cols, rows,
                 lambda r: f"{r.submittal_id} rev {r.revision}")  # fmt: skip


def flowdowns_sheet(bid_id: uuid.UUID) -> Built:
    """5 Flowdowns: one row per clause per package (9.2a §12). Applies, rationale and
    reviewer change only through flowdowns.set_applies (a person's recorded decision)."""
    names = ("package_id", "recipient_type", "clause_number", "clause_title", "verified",
             "source", "trigger", "applies", "rationale", "acceptance_evidence", "reviewer",
             "state")  # fmt: skip
    heads = ("Package", "Recipient type", "Clause number", "Clause title",
             "Version/date verified", "Source", "Trigger", "Applies", "Rationale",
             "Recipient acceptance evidence", "Reviewer", "State")  # fmt: skip
    edit = {"clause_title", "trigger"}
    cols = [a("flowdown_id", "Flowdown ID")]
    cols += [a(n, h, n in edit) for n, h in zip(names, heads, strict=True)]
    return build("flowdowns", "Flowdowns", cols, flowdowns.flowdowns(bid_id),
                 lambda r: r.flowdown_id)  # fmt: skip


def sources_sheet(bid_id: uuid.UUID) -> Built:
    """6 Sources: the document register (T2) and mapped Sheet Register, read-only here."""
    names = ("doc_id", "file_name", "title", "revision_date", "role", "status",
             "pages_reviewed", "readability", "gaps")  # fmt: skip
    heads = ("Document ID", "Exact filename", "Title", "Revision/date", "Role",
             "Current/superseded", "Pages reviewed", "Readability/OCR status", "Gaps")  # fmt: skip
    cols = [a(n, h) for n, h in zip(names, heads, strict=True)]
    return build("sources", "Sources", cols, sources.sources(bid_id), lambda r: r.doc_id)


def exceptions_sheet(bid_id: uuid.UUID) -> Built:
    """7 Exceptions (9.2a §12)."""
    links: dict[str, list[str]] = {}
    for link in ExceptionLink.objects.filter(bid_id=bid_id).order_by("record_type", "record_id"):
        links.setdefault(link.issue_id, []).append(f"{link.record_type} {link.record_id}")
    cols = [
        a("issue_id", "Issue ID"),
        Col("Source ID", lambda e: e.source_rfi_id or e.source_kind),
        Col("Affected record IDs", lambda e: "; ".join(links.get(e.issue_id, []))),
        a("category", "Category", True), a("description", "Description", True),
        a("evidence", "Evidence", True), a("consequence", "Consequence", True),
        a("priority", "Priority", True), a("hold", "HOLD"),
        a("action_needed", "Decision or action needed", True), a("owner", "Owner", True),
        a("status", "Status", True, tuple(e.value for e in ExceptionStatus)),
        a("raised_on", "Date"), a("review_flag", "Review flag"),
    ]  # fmt: skip
    rows = PurchasingException.objects.filter(bid_id=bid_id).order_by("issue_id")
    return build("exceptions", "Exceptions", cols, rows, lambda e: e.issue_id)


def changes_sheet(bid_id: uuid.UUID) -> Built:
    """8 Changes: the Purchasing change log, read-only (9.2a §12)."""
    names = ("timestamp", "record_id", "field", "previous", "new", "reason", "source")
    heads = ("Timestamp", "Record ID", "Field", "Previous value", "New or proposed value",
             "Reason", "Source")  # fmt: skip
    cols = [a(n, h) for n, h in zip(names, heads, strict=True)]
    rows = changes.changes(bid_id)
    return build("changes", "Changes", cols, rows, lambda r: r.record_id)


def all_sheets(bid_id: uuid.UUID) -> tuple[Built, ...]:
    """The eight sheets in the 9.2a order."""
    return (
        purchasing(bid_id), vendors(bid_id), quotes(bid_id), submittals_sheet(bid_id),
        flowdowns_sheet(bid_id), sources_sheet(bid_id), exceptions_sheet(bid_id),
        changes_sheet(bid_id),
    )  # fmt: skip
