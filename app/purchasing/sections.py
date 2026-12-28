"""The actions of each Purchasing work page (B152, BS-055; design 9.2-9.9). Each calls one
service of app.purchasing as the signed-in person; the service decides and refuses.

TODO(design): Section 9 names no screens. One page per stage of the work: suppliers and
quotes, award record, package reviews, receipts and closeout.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable, Sequence
from datetime import date
from typing import Any, cast

from app.core.models import User
from app.estimating.models import FASCSA_RESULTS, Bid, ComplianceReq, RegulatoryCheck
from app.estimating.transitions import is_authorized_official
from app.purchasing import (
    awardrecord,
    changerules,
    closeout,
    consent,
    flowdowns,
    packageterms,
    payrollreview,
    qualification,
    quoteprices,
    quotes,
    releasechecks,
    selection,
    vendors,
)
from app.purchasing.contracts import (
    EvidenceType,
    FallbackReason,
    FlowdownApplies,
    PackageKind,
    RecipientType,
    SearchMode,
)
from app.purchasing.forms import Action, Field, enum_field, one, options
from app.purchasing.models import (
    AwardBasis,
    CertifiedPayroll,
    ConsentKind,
    Flowdown,
    NeedKind,
    PoPackage,
    PriceMethod,
    PurchasingItem,
    QualificationKind,
    Quote,
    ReceiptKind,
    Signed,
    TermsDecision,
    TermsForm,
    TermsItem,
    TermsResult,
    Vendor,
    WaiverKind,
)
from app.rules.approvals import ApprovalRecord
from app.rules.tracked import Tracked, TrackedDate

SECTIONS = {
    "suppliers": "Suppliers and quotes",
    "award": "Award record",
    "reviews": "Package reviews",
    "closeout": "Receipts and closeout",
}
USE = options(("Use", "Do not use"))
EVIDENCE = Field("evidence_file_id", "Evidence file", "file")


def _f(name: str, label: str, kind: str = "text", required: bool = True) -> Field:
    return Field(name, label, kind, required=required)


def _choice(name: str, label: str, values: list[tuple[str, str]], required: bool = True) -> Field:
    return Field(name, label, "choice", tuple(values), required)


class Lists:
    """The bid's vendors, items, packages and records the pick lists offer."""

    def __init__(self, bid: Bid) -> None:
        mine = {"bid": bid}
        self.vendors = [
            (v.vendor_id, f"{v.vendor_id} {v.legal_name}")
            for v in Vendor.objects.filter(**mine).order_by("vendor_id")
        ]
        self.items = [
            (i.item_id, f"{i.item_id} {i.description}")
            for i in PurchasingItem.objects.filter(active=True, **mine).order_by("item_id")
        ]
        self.packages = [
            (p.package_id, f"{p.package_id} {p.title}")
            for p in PoPackage.objects.filter(**mine).order_by("package_id")
        ]
        self.quotes = [
            (q.quote_id, f"{q.quote_id} {q.item_id} {q.supplier_name}")
            for q in Quote.objects.filter(is_current=True, **mine).order_by("quote_id")
            if q.supplier_name
        ]
        self.payrolls = [
            (p.payroll_id, f"{p.payroll_id} week ending {p.week_ending}")
            for p in CertifiedPayroll.objects.filter(**mine).order_by("payroll_id")
        ]
        self.flowdowns = [
            (f.flowdown_id, f"{f.flowdown_id} {f.clause_number}")
            for f in Flowdown.objects.filter(**mine).order_by("flowdown_id")
        ]
        self.rows = [
            (str(t.seq), f"{t.package_id} row {t.seq} {t.item}")
            for t in TermsItem.objects.filter(**mine).order_by("package_id", "seq")
        ]
        self.checks = [
            (str(c.check_id), c.citation)
            for c in RegulatoryCheck.objects.filter(**mine).order_by("citation")
        ]
        self.requirements = [
            (r, r)
            for r in ComplianceReq.objects.filter(**mine)
            .order_by("req_id")
            .values_list("req_id", flat=True)
        ]


def _suppliers(pick: Lists, by: str) -> list[Action]:
    vendor = _choice("vendor_id", "Supplier", pick.vendors)
    item = _choice("item_id", "Item", pick.items)
    quote = _choice("quote_id", "Quote", pick.quotes)

    def price(bid: uuid.UUID, _: str, v: dict[str, Any]) -> object:
        known = {
            k: x
            for k, x in v.items()
            if not (isinstance(x, Tracked | TrackedDate) and x.value is None)
        }
        return quoteprices.set_price(bid, known.pop("quote_id"), by=by, **known)

    return [
        Action(
            "mode",
            "Set the supplier search mode",
            (enum_field("mode", "Mode", SearchMode),),
            lambda b, _, v: vendors.set_search_mode(b, SearchMode(v["mode"]), by=by),
        ),
        Action(
            "vendor",
            "Add a supplier to the list",
            (
                _f("legal_name", "Legal name"),
                _choice("use_flag", "Use", list(USE), False),
                _f("trading_names", "Other trading names", "long", False),
                _f("us_presence", "US presence", required=False),
            ),
            lambda b, _, v: vendors.add_vendor(b, v.pop("legal_name"), by=by, **v),
        ),
        Action(
            "sam",
            "Record a SAM.gov check you did",
            (
                vendor,
                _f("registration", "Registration status"),
                _choice(
                    "exclusion",
                    "Exclusion found on SAM.gov",
                    [("None", "No exclusion found"), (vendors.SAM_EXCLUDED, "Excluded")],
                ),
                _f("checked", "Date checked", "date"),
            ),
            lambda b, _, v: vendors.record_sam_check(b, v.pop("vendor_id"), by=by, **v),
        ),
        Action(
            "quote",
            "Enter a supplier quote",
            (
                item,
                _f("slot", "Slot (1 to 3)", "int"),
                _f("supplier_name", "Supplier name"),
                _choice("vendor_id", "From the supplier list", pick.vendors, False),
                enum_field("fallback_reason", "Why outside the list", FallbackReason, False),
                enum_field("evidence_type", "Kind of price", EvidenceType),
            ),
            lambda b, _, v: quotes.place_quote(b, v.pop("item_id"), v.pop("slot"), by=by, **v),
        ),
        Action(
            "price",
            "Record a quote's price and delivery",
            (
                quote,
                _f("quote_number", "Supplier's quote number", required=False),
                _f("unit_price", "Unit price", "number"),
                _f("required_qty", "Quantity required", "number"),
                _f("conversion", "Units per selling unit", "number"),
                _f("minimum_order", "Minimum order", "number"),
                _f("discounts", "Discounts", "number"),
                _f("freight", "Freight", "number"),
                _f("tax", "Tax", "number"),
                _f("other_charges", "Other charges", "number"),
                _f("lead_time", "Lead time (days)", "number"),
                _f("quote_date", "Quote date", "tdate", False),
                _f("expiration", "Good until", "tdate", False),
                _f("date_checked", "Date checked", "tdate", False),
                _f("currency", "Currency", required=False),
                _f("selling_unit", "Selling unit", required=False),
                _f("completeness", "Completeness", required=False),
                _f("payment_terms", "Payment terms", required=False),
                _f("source_reference", "Where the price comes from", required=False),
            ),
            price,
        ),
        Action(
            "select",
            "Select the quote for an item",
            (item, quote, _f("estimate_basis", "Use as the estimate basis only", "bool")),
            lambda b, _, v: selection.select_quote(
                b, v["item_id"], v["quote_id"], by=by, estimate_basis=v["estimate_basis"]
            ),
        ),
    ]


def _award(pick: Lists, by: str) -> list[Action]:
    package = _choice("package_id", "Package", pick.packages)
    return [
        Action(
            "prepare",
            "Write the award record (buyer)",
            (
                package,
                enum_field("basis", "Basis of award", AwardBasis),
                enum_field("price_method", "Why the price is reasonable", PriceMethod),
                _f("narrative", "Explanation", "long"),
                _f("sole_source_justification", "Sole-source justification", "long", False),
            ),
            lambda b, _, v: awardrecord.prepare(
                b,
                v.pop("package_id"),
                by=by,
                basis=AwardBasis(v.pop("basis")),
                price_method=PriceMethod(v.pop("price_method")),
                **v,
            ),
        ),
        Action(
            "approve",
            "Approve the award record (approver)",
            (package,),
            lambda b, _, v: awardrecord.approve(b, v["package_id"], by=by),
        ),
    ]


def _reviews(pick: Lists, by: str) -> list[Action]:
    package = _choice("package_id", "Package", pick.packages)
    vendor = _choice("vendor_id", "Supplier", pick.vendors)
    row = _choice("seq", "Terms row", pick.rows)
    return [
        Action(
            "need",
            "Say what a package needs from its supplier",
            (
                package,
                enum_field("kind", "Record needed", QualificationKind),
                _f("basis", "Why", required=False),
                _choice("source_req_id", "Requirement", pick.requirements, False),
            ),
            lambda b, _, v: qualification.need(
                b, v.pop("package_id"), QualificationKind(v.pop("kind")), by=by, **v
            ),
        ),
        Action(
            "qualification",
            "Record a supplier's qualification",
            (
                vendor,
                enum_field("kind", "Record", QualificationKind),
                _f("issued", "Issued", "tdate"),
                _f("expires", "Expires", "tdate"),
                _f("covers", "Covers", required=False),
                EVIDENCE,
                _f("checked", "I checked it", "bool"),
            ),
            lambda b, _, v: qualification.add_qualification(
                b, v.pop("vendor_id"), QualificationKind(v.pop("kind")), by=by, **v
            ),
        ),
        Action(
            "flowdown",
            "Add a flowdown clause",
            (
                package,
                _f("clause_number", "Clause number"),
                _f("clause_title", "Title", required=False),
                enum_field("recipient_type", "Recipient", RecipientType, False),
            ),
            lambda b, _, v: flowdowns.add_flowdown(
                b, v.pop("package_id"), v.pop("clause_number"), by=by, **v
            ),
        ),
        Action(
            "applies",
            "Decide whether a clause applies",
            (
                _choice("flowdown_id", "Clause", pick.flowdowns),
                enum_field("applies", "Applies", FlowdownApplies),
                _f("rationale", "Why", "long", False),
                _f("acceptance_evidence", "Acceptance evidence", required=False),
            ),
            lambda b, _, v: flowdowns.set_applies(
                b, v.pop("flowdown_id"), FlowdownApplies(v.pop("applies")), by=by, **v
            ),
        ),
        Action(
            "version",
            "Link a clause to its version check",
            (
                _choice("flowdown_id", "Clause", pick.flowdowns),
                _choice("check_id", "Regulatory check", pick.checks),
            ),
            lambda b, _, v: flowdowns.set_check(
                b, v["flowdown_id"], uuid.UUID(v["check_id"]), by=by
            ),
        ),
        Action(
            "cmmc",
            "Record a supplier's CMMC status",
            (vendor, _f("status", "Status"), EVIDENCE),
            lambda b, _, v: releasechecks.record_cmmc(
                b, v.pop("vendor_id"), v.pop("status"), by=by, **v
            ),
        ),
        Action(
            "fascsa",
            "Record a FASCSA order search",
            (
                package,
                _f("searched_on", "Date searched", "date"),
                _choice("result", "Result", list(options(FASCSA_RESULTS))),
                _f("order_ref", "Order reference", required=False),
                Field("evidence_file_id", "Evidence file", "file", required=False),
                _f("note", "Note", required=False),
            ),
            lambda b, _, v: releasechecks.record_fascsa_search(b, v.pop("package_id"), by=by, **v),
        ),
        Action(
            "consent",
            "Say whether consent or notice is required",
            (
                package,
                _f("required", "Required", "bool"),
                _f("basis", "Basis"),
                enum_field("kind", "Kind", ConsentKind, False),
            ),
            lambda b, _, v: consent.set_requirement(
                b,
                v["package_id"],
                by=by,
                required=v["required"],
                basis=v["basis"],
                kind=ConsentKind(v["kind"]) if "kind" in v else None,
            ),
        ),
        Action(
            "letter",
            "Attach the consent letter or notice",
            (package, EVIDENCE, _f("obtained_on", "Date", "date")),
            lambda b, _, v: consent.attach_letter(b, v.pop("package_id"), by=by, **v),
        ),
        Action(
            "terms",
            "Record the package's terms",
            (
                package,
                enum_field("form_used", "Terms form", TermsForm),
                _f("payment_days", "Payment days", "number"),
                _f("retainage_pct", "Retainage %", "number"),
                _f("retainage_release", "Retainage release", required=False),
                _f("prime_payment_days", "Prime contract payment days", "number"),
                _f("prime_retainage_pct", "Prime contract retainage %", "number"),
            ),
            lambda b, _, v: packageterms.record_terms(
                b, v.pop("package_id"), by=by, form_used=TermsForm(v.pop("form_used")), **v
            ),
        ),
        Action(
            "term",
            "Compare one terms row",
            (
                package,
                row,
                enum_field("result", "Result", TermsResult),
                _f("prime_value", "Prime contract says", required=False),
                _f("prime_source", "Where", required=False),
                _f("package_value", "Package says", required=False),
                _f("package_source", "Where (package)", required=False),
                _f("reason", "Reason", required=False),
            ),
            lambda b, _, v: packageterms.set_item(
                b,
                v.pop("package_id"),
                int(v.pop("seq")),
                by=by,
                result=TermsResult(v.pop("result")),
                **v,
            ),
        ),
        Action(
            "term_ok",
            "Approve a different or unknown terms row (Contracts Lead)",
            (
                package,
                row,
                _f("reason", "Reason"),
                Field("evidence_file_id", "Evidence file", "file", required=False),
            ),
            lambda b, _, v: packageterms.approve(
                b, v.pop("package_id"), int(v.pop("seq")), by=by, **v
            ),
        ),
        Action(
            "exception",
            "Record a supplier's exception to the terms",
            (
                package,
                _f("clause", "Clause"),
                _f("summary", "Summary", "long"),
                enum_field("decision", "Decision", TermsDecision),
            ),
            lambda b, _, v: packageterms.add_exception(
                b, v.pop("package_id"), by=by, decision=TermsDecision(v.pop("decision")), **v
            ),
        ),
    ]


def _workers(text: str) -> list[payrollreview.WorkerLine]:
    out = []
    for number, line in enumerate(filter(str.strip, text.splitlines()), start=1):
        parts = [p.strip() for p in line.split(";")]
        if len(parts) != 4:
            raise ValueError(f"Worker line {number}: name; classification; rate; fringe")
        rate, fringe = (
            cast(Tracked, one(_f(n, n, "number"), v))
            for n, v in zip(("rate", "fringe"), parts[2:], strict=True)
        )
        out.append(payrollreview.WorkerLine(parts[0], parts[1], rate, fringe))
    return out


def _closeout(pick: Lists, by: str, user: User, bid_row: Bid) -> list[Action]:
    package = _choice("package_id", "Package", pick.packages)
    team = [
        (str(u.pk), u.get_full_name() or u.username)
        for u in User.objects.filter(is_active=True).order_by("username")
    ]
    payroll = _choice("payroll_id", "Payroll", pick.payrolls)

    def withdraw(bid: uuid.UUID, _: str, v: dict[str, Any]) -> object:
        if not is_authorized_official(bid_row, user):
            raise ValueError("only the bid's Authorized Official withdraws a package")
        approval = ApprovalRecord(
            "Withdraw package",
            by,
            user.get_full_name() or user.username,
            "Authorized Official",
            date.today(),
            v["evidence_file_id"],
        )
        return changerules.withdraw_package(
            bid, v["package_id"], by=by, approval=approval, reason=v["reason"]
        )

    return [
        Action(
            "receipt",
            "Record receiving, inspection or acceptance",
            (
                package,
                _choice("item_id", "Item", pick.items),
                enum_field("kind", "Evidence", ReceiptKind),
                EVIDENCE,
                _f("note", "Note", required=False),
            ),
            lambda b, _, v: closeout.record_receipt(
                b, v.pop("package_id"), v.pop("item_id"), ReceiptKind(v.pop("kind")), by=by, **v
            ),
        ),
        Action(
            "need",
            "Settle whether a final waiver or payroll is needed",
            (
                package,
                enum_field("need", "Record", NeedKind),
                _f("required", "Required", "bool"),
                _f("basis", "Basis"),
            ),
            lambda b, _, v: closeout.set_need(
                b, v.pop("package_id"), NeedKind(v.pop("need")), by=by, **v
            ),
        ),
        Action(
            "payroll",
            "Add a certified payroll week",
            (
                package,
                _f("week_ending", "Week ending", "date"),
                _choice("owner", "Who follows it up", team),
                _f("final", "Final", "bool"),
                Field("file_id", "Payroll file", "file", required=False),
            ),
            lambda b, _, v: closeout.add_payroll(
                b, v.pop("package_id"), v.pop("week_ending"), by=by, **v
            ),
        ),
        Action(
            "received",
            "Mark an expected payroll received",
            (payroll, Field("file_id", "Payroll file", "file")),
            lambda b, _, v: closeout.receive_payroll(b, v.pop("payroll_id"), by=by, **v),
        ),
        Action(
            "payroll_review",
            "Review a certified payroll",
            (
                payroll,
                _f("workers", "One worker a line: name; classification; rate; fringe", "long"),
                _choice("signed", "Statement signed", [("Yes", "Yes"), ("No", "No")]),
                Field("signed_evidence_file_id", "Signed statement", "file", required=False),
            ),
            lambda b, _, v: payrollreview.review_payroll(
                b,
                v.pop("payroll_id"),
                by=by,
                lines=_workers(v.pop("workers")),
                signed=Signed(v.pop("signed")),
                **v,
            ),
        ),
        Action(
            "waiver",
            "Record a lien waiver or release",
            (
                package,
                enum_field("kind", "Kind", WaiverKind),
                EVIDENCE,
                _f("final", "Final", "bool"),
            ),
            lambda b, _, v: closeout.add_waiver(
                b, v.pop("package_id"), WaiverKind(v.pop("kind")), by=by, **v
            ),
        ),
        Action(
            "close",
            "Close a released package",
            (package,),
            lambda b, _, v: closeout.close_package(b, v["package_id"], by=by),
        ),
        Action(
            "withdraw",
            "Withdraw a package (Authorized Official)",
            (package, _f("reason", "Reason"), EVIDENCE),
            withdraw,
        ),
    ]


def actions(section: str, bid: Bid, user: User) -> list[Action]:
    pick, by = Lists(bid), str(user.pk)
    if section == "suppliers":
        return _suppliers(pick, by)
    if section == "award":
        return _award(pick, by)
    if section == "reviews":
        return _reviews(pick, by)
    return _closeout(pick, by, user, bid)


def state(section: str, bid: Bid) -> list[tuple[str, Sequence[str], Sequence[Sequence[str]]]]:
    """What each page shows above its forms: (title, headings, rows)."""
    mine = {"bid": bid}
    packages = list(PoPackage.objects.filter(**mine).order_by("package_id"))
    kinds = {k.value for k in PackageKind}
    if section == "suppliers":
        found = [
            (v.vendor_id, v.legal_name, v.use_flag or "", v.sam_exclusion_status or "")
            for v in Vendor.objects.filter(**mine).order_by("vendor_id")
        ]
        picked = {i.selected_quote_id for i in PurchasingItem.objects.filter(**mine)}
        offers = [
            (
                q.quote_id,
                q.item_id,
                str(q.slot),
                q.supplier_name,
                "Selected" if q.quote_id in picked else "",
            )
            for q in Quote.objects.filter(is_current=True, **mine).order_by("item_id", "slot")
        ]
        return [
            ("Suppliers", ("ID", "Name", "Use", "SAM.gov"), found),
            ("Current quotes", ("Quote", "Item", "Slot", "Supplier", ""), offers),
        ]
    check: Callable[[str], Sequence[object]] = {
        "award": lambda p: awardrecord.problems(bid.bid_id, p),
        "closeout": lambda p: closeout.problems(bid.bid_id, p),
    }.get(section, lambda p: releasechecks.failed(bid.bid_id, p))
    out = []
    for p in packages:
        if p.kind in kinds and p.status not in ("CLOSED", "WITHDRAWN"):
            why = [str(getattr(x, "reasons", x)) for x in check(p.package_id)]
            out.append((p.package_id, p.status, "; ".join(why) or "Nothing open"))
        else:
            out.append((p.package_id, p.status, ""))
    return [("Packages", ("Package", "Status", "Still needed"), out)]
