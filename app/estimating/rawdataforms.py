"""Bid Raw Data forms sheets (design 7.9a, 7.10; block B26c2): the Forms Register and one
data sheet per form the bid uses.

The program fills fields only (7.10, CLAUDE.md 5): signature, certification and
bond-execution fields are always left blank, so their Value cell is empty. Every 7.10
edition stays Not verified ("Nothing in this table is treated as verified for a bid").

TODO(design): 7.9a "one sheet per form used on the bid": no form library or per-bid form
selection exists yet (7.10, B31), so the data sheets follow 7.10 "Used by" for the bid type:
SF 1442, SF 24 and SF 30 on Federal and Defense bids, AIA A310/A312 data on Commercial bids,
and the T10 schedule of values on every bid; SF 1449 and SF 18 wait for service quotes
(7.11). The register also says Yes when the bid's T11 names the form.
TODO(design): 7.10 names only some fields of each form (SF 1442: acceptance period, amendment
acknowledgments, name and title of signer (20a), offer date (20c), signature (20b)); the full
field maps are the form library's (B31). Acceptance period, offer date, amendments (SF 30
records), penal sum and surety are Unknown until the bid holds them.
TODO(design): 5.1 "money on forms ... rounds half-up to the cent at the line where the source
rounds it": amounts here are BidSuite's stored values (4 places), as on the Bid Header; the
form filler (B31) rounds at the form's own lines.
"""

import re
from zoneinfo import ZoneInfo

from django.utils import timezone

from app.core.contracts import Designation
from app.estimating import bidguarantee, releaseterms
from app.estimating.contracts import BidType
from app.estimating.markups import price_summary
from app.estimating.models import Bid, BidformLine
from app.estimating.rawdatacells import (
    UNKNOWN,
    Line,
    field,
    left_blank,
    text_sheet,
    tracked,
)
from app.estimating.reconcile import tracked as line_value
from app.estimating.release import latest_version
from app.estimating.snapshots import snapshot_rows
from app.exports.contracts import Sheet

REGISTER = (
    "Form",
    "Title",
    "Edition",
    "Marker",
    "Reason",
    "Used by",
    "Program support",
    "Used on this bid",
    "Data in this file",
)
FORM_FIELDS = ("Field", "Value", "Marker", "Reason", "Source", "As of")
EDITION_REASON = "7.10: re-checked on the bid date as a FormEdition regulatory_check (4D.4 D)"
FEDERAL = (BidType.FEDERAL, BidType.DEFENSE)
SF1442, SF24, SF30, AIA_BONDS, SOV = (
    "SF 1442",
    "SF 24",
    "SF 30",
    "AIA A310 / A312",
    "AIA G702 / G703 (and G702S / G703S)",
)
SERVICE_FORMS = ("SF 1449", "SF 18")

# 7.10 form table (Form, Title, Edition verified, Used by, Program support), links dropped.
FORMS: tuple[tuple[str, str, str, str, str], ...] = (
    (SF1442, "Solicitation, Offer and Award (Construction, Alteration, or Repair)",
     "Rev. 12/2022 (FAR 53.236-1)",
     "Contractors on federal construction above the simplified acquisition threshold",
     "Native fill of the offeror section from the bid record: acceptance period, amendment "
     "acknowledgments, name and title of signer (20a), offer date (20c); signature (20b) left "
     "blank"),
    ("OF 347", "Order for Supplies or Services", "REV. 2/2012",
     "Federal construction at or below the simplified acquisition threshold (FAR 36.701)",
     "Data export"),
    (SF24, "Bid Bond", "REV. 10/2023 (FAR 53.228)", "Contractor federal bids",
     "Native fill of principal and bid data; penal sum checked against final offer (release "
     "check)"),
    ("SF 25 / SF 25A / SF 25B", "Performance Bond / Payment Bond / Continuation Sheet",
     "REV. 10/2023 / REV. 10/2023 / REV. 10/2023", "Contractor after federal award (Miller Act)",
     "Native fill of contract data; tracked in Purchasing control block"),
    ("SF 28", "Affidavit of Individual Surety", "REV. 10/2023",
     "Only if an individual surety is used", "Track"),
    (SF30, "Amendment of Solicitation / Modification of Contract", "Rev. 11/2016 (FAR 53.213)",
     "Every federal bid with amendments; post-award modifications",
     "Native import: each SF 30 creates an addendum record that reopens affected steps (A3) "
     "and an acknowledgment row on the bid form"),
    ("SF 33", "Solicitation, Offer and Award", "REV. 12/2022",
     "Non-construction sealed bids and negotiated buys", "Native fill (phase 2)"),
    ("SF 1449", "Solicitation/Contract/Order for Commercial Products and Commercial Services",
     "Rev. Nov 2021 (FAR 53.212)",
     "Cleaning, testing and fabrication services bought by federal agencies",
     "Native fill of schedule of supplies/services (block 20 continuation) from the service "
     "quote"),
    ("SF 18", "Request for Quotations", "Rev. 6/95 (FAR 53.213)", "Small federal service buys",
     "Native fill"),
    ("SF 1413", "Statement and Acknowledgment", "REV. 10/2023 (FAR 53.300 list)",
     "Federal construction subcontracts (labor-standards forms, FAR 53.222)",
     "Track; exact use Not verified"),
    ("WH-347", "Davis-Bacon and Related Acts Weekly Certified Payroll",
     "Rev. January 2025; OMB 1235-0008, expires 01/31/2028 (DOL)",
     "Contractor site work on federal or federally assisted construction",
     "Not a bid form: estimate uses the same wage classifications so the labor rates priced "
     "match what will be paid and reported; payroll export is a phase-2 option"),
    ("DD 1423", "Contract Data Requirements List (CDRL)", "FEB 2024 (DoD forms)",
     "Defense contracts and subcontracts with data deliverables",
     "Each CDRL item becomes a Submittals record and is priced as a deliverable"),
    ("WAWF Receiving Report / DD 250", "Material Inspection and Receiving Report",
     "DFARS Appendix F",
     "Direct DoD contracts; WAWF RR is the electronic equivalent of DD 250",
     "Track acceptance evidence only"),
    ("AS9102 Forms 1–3", "First Article Inspection Report",
     "Rev C referenced by primes (GDLS guide)", "Fabricated assemblies for aerospace primes",
     "Track requirement and price the FAI effort; the form itself is filled in the company's "
     "quality system"),
    (AIA_BONDS, "Bid Bond / Performance and Payment Bond", "2010 editions (AIA)",
     "Contractor commercial and private bids", "Data export only (licensed documents)"),
    (SOV, "Application and Certificate for Payment / Continuation Sheet (subcontractor "
     "editions)", "1992 (2017 for S editions)",
     "Contractor commercial pay applications after award",
     "Schedule of values exported from the bid-form reconciliation (T10)"),
)  # fmt: skip


def _code(text: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", text.upper()).removeprefix("AIA")


def _t11_uses(bid: Bid, form: str) -> list[str]:
    version = latest_version(bid)
    codes = {_code(part) for part in form.split("/")} - {""}
    rows = bid.package_items.filter(version=version).order_by("pkg_item_id")
    return [p.pkg_item_id for p in rows if p.form_number and _code(p.form_number) in codes]


def _legal_name(bid: Bid) -> Line:
    reg = next((s for s in snapshot_rows(bid) if s.field_id == "company_registration"), None)
    name = "" if reg is None else (reg.value_json.get("legal_name") or "")
    source = "" if reg is None else reg.source_ref
    return field("Principal / contractor legal name", name, source=source)


def _signer(bid: Bid) -> Line:
    official = bid.team.filter(designation=Designation.AUTHORIZED_OFFICIAL).select_related("user")
    names = [m.user.get_full_name() or m.user.username for m in official]
    return field("Name of signer (20a)", "; ".join(names), source="Bid team: Authorized Official")


def _bid_date(bid: Bid) -> Line:
    due = timezone.localtime(bid.due_utc, timezone=ZoneInfo(bid.due_tz))
    return field("Bid date", due.date().isoformat(), source=f"Bid due date ({bid.due_tz})")


def _lines(bid: Bid) -> list[BidformLine]:
    return list(bid.bidform_lines.filter(version=latest_version(bid)).order_by("bid_line"))


def _schedule(bid: Bid, label: str) -> list[Line]:
    """T10 lines as schedule rows, each value with its marker (7.9a "from T10")."""
    rows: list[Line] = []
    for line in _lines(bid):
        name = f"{label} {line.bid_line}"
        rows += [
            field(f"{name} bid item / CLIN", line.bid_item, source="T10"),
            field(f"{name} description", line.description, source="T10"),
            tracked(f"{name} quantity", line_value(line, "owner_qty"), "T10 Owner Quantity"),
            field(f"{name} unit", line.unit, source="T10"),
            tracked(f"{name} unit price", line_value(line, "unit_price"), "T10"),
            tracked(f"{name} amount", line_value(line, "extended"), "T10 Extended"),
        ]
    return rows or [field(f"{label} lines", "", "the bid has no T10 bid-form lines yet")]


def _sf1442(bid: Bid) -> list[Line]:
    return [
        field("Acceptance period", ""),
        field("Amendment acknowledgments", "", "no SF 30 amendment records yet (7.10)"),
        _signer(bid),
        field("Title of signer (20a)", ""),
        field("Offer date (20c)", ""),
        left_blank("Signature (20b)"),
        *_schedule(bid, "Bid schedule line"),
    ]


def _guarantee(bid: Bid) -> list[Line]:
    """SF 24 amount of bid = the final offer, and the bid guarantee against the solicitation's
    rule (B73b, AT-F2: "SF 24 principal and bid data match the final offer")."""
    offer = bidguarantee.final_offer(bid)
    row = releaseterms.terms(bid)
    lines = [tracked("Amount of bid (final offer, T10)", offer)]
    if row is None or row.security_required != "Yes":
        why = "the solicitation's bid-security requirement is " + (
            "No" if row is not None and row.security_required == "No" else "Unknown"
        )
        return [*lines, field("Penal sum", "", why), field("Surety", "", why)]
    amount, reasons = bidguarantee.required(bid, row, offer)
    rule = f"{row.guarantee_rule} rule, T1 {row.guarantee_req_id}" if row.guarantee_rule else ""
    return [
        *lines,
        tracked("Penal sum", bidguarantee.offered(row, offer), source="release inputs (4D.4 E)"),
        field(
            "Bid guarantee the rule requires",
            bidguarantee.money(amount) if not reasons else "",
            "; ".join(reasons),
            rule,
        ),  # fmt: skip
        field("Surety", row.surety, source="release inputs (4D.4 E)"),
    ]


def _sf24(bid: Bid) -> list[Line]:
    return [
        _legal_name(bid),
        field("Bid identification", f"{bid.bid_no} {bid.project_id}".strip(), source="Bid"),
        _bid_date(bid),
        *_guarantee(bid),
        left_blank("Principal signature and seal"),
        left_blank("Surety bond execution (signature and seal)"),
    ]


def _sf30(bid: Bid) -> list[Line]:
    return [
        field("Amendments received", "", "no SF 30 amendment records yet (7.10 native import)"),
        field("Acknowledgment rows on the bid form", "", "no SF 30 amendment records yet"),
        left_blank("Signature of person authorized to sign"),
    ]


def _aia_bonds(bid: Bid) -> list[Line]:
    return [
        _legal_name(bid),
        field("Owner", bid.owner_agency, source="Bid"),
        field("Project", f"{bid.name} {bid.location}".strip(), source="Bid"),
        _bid_date(bid),
        tracked("Bid amount (offer total)", price_summary(bid).price),
        field("Bond amount", ""),
        field("Surety", ""),
        left_blank("Contractor signature"),
        left_blank("Surety bond execution (signature and seal)"),
    ]


def _sov(bid: Bid) -> list[Line]:
    return _schedule(bid, "Schedule of values line")


SHEETS = {
    SF1442: ("SF 1442 Offer and Schedule", _sf1442),
    SF24: ("SF 24 Bid Bond", _sf24),
    SF30: ("SF 30 Amendments", _sf30),
    AIA_BONDS: ("AIA A310 A312 Bond Data", _aia_bonds),
    SOV: ("Schedule of Values (T10)", _sov),
}


def used_forms(bid: Bid) -> tuple[str, ...]:
    """The forms that get a data sheet on this bid, in 7.9a order."""
    forms = [SF1442, SF24, SF30] if bid.bid_type in FEDERAL else []
    if bid.bid_type == BidType.COMMERCIAL:
        forms.append(AIA_BONDS)
    return (*forms, SOV)


def form_sheets(bid: Bid) -> list[Sheet]:
    """7.9a form data sheets: one per form used on the bid."""
    sheets = []
    for i, form in enumerate(used_forms(bid)):
        name, rows = SHEETS[form]
        sheets.append(text_sheet(f"rawdata:form:{i}", name, FORM_FIELDS, rows(bid)))
    return sheets


def _use(bid: Bid, form: str, used: tuple[str, ...]) -> tuple[str, str, str]:
    t11 = _t11_uses(bid, form)
    if form in used:
        why = f"7.10 Used by, for a {BidType(bid.bid_type).label()} bid"
        if t11:
            why += "; T11 " + ", ".join(t11)
        return "Yes", why, SHEETS[form][0]
    if t11:
        return "Yes", "T11 " + ", ".join(t11), "T11 Package index"
    if form in SERVICE_FORMS:
        return "Not applicable", "not a service quote (7.11)", ""
    return UNKNOWN, "no form selection for this bid yet (7.10 form library)", ""


def forms_register(bid: Bid) -> Sheet:
    """7.9a Forms Register: every 7.10 form with its edition and marker, the program support,
    whether this bid uses it, and where its data sits in the file."""
    used = used_forms(bid)
    rows: list[Line] = []
    for form, title, edition, used_by, support in FORMS:
        use, why, where = _use(bid, form, used)
        rows.append(
            (
                form,
                title,
                f"Not verified: {edition}",
                "Not verified",
                f"{EDITION_REASON}. Use: {why}",
                used_by,
                support,
                use,
                where or "None",
            )
        )
    return text_sheet("rawdata:forms", "Forms Register", REGISTER, rows)
