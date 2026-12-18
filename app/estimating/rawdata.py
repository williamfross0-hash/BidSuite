"""Bid Raw Data export, first part (design 7.9a; block B26c1).

export_raw_data() writes one workbook for reading, checking and sharing inside the company:
Read Me, Bid Header, Company and Registration, and Bid Team, Approvals, Gates and Status
first, then the T1–T12 sheets exactly as the estimate workbook export writes them (B26a
layout, B26b live formulas, cross-sheet links, the T6 Price Check and the Lists).
B26c2 adds, after the T6 Price Check: Labor Rates, Wage Decision and Regulatory Checks,
the Forms Register and form data sheets (rawdataforms), Post-Award Data and the Defaults
sheet (rawdatarecords); the Lists sheet stays last.

Rules (7.9a, 5.1): every value keeps its marker (Unknown is a word, never 0; Not verified
stays Not verified), each value shows its source, and nothing is added that the bid does
not hold: a 7.9a item with no record is "Unknown" with the reason. The _bidsuite kind is
"bid-raw-data", so the 7.9 import refuses the file (export only). On a bid with FCI, CUI or
export-controlled information every sheet carries the marking banner (4C).

TODO(design): 7.9a "saved to the Documents page with version and date": generated outputs
are not registered as bid files yet (B13b TODO; the Bid block's file hook); the download is
logged ("rawdata:<bid>").
TODO(design): 4C/7.9a give no banner wording: the category names, as B13b's page banner.
TODO(design): 7.9a "the export follows the data-handling gate": 5.5 gates AI calls and
uploads; the export is open to anyone who can see the bid (7.9a "Where and when").
"""

import re
from zoneinfo import ZoneInfo

from django.utils import timezone

from app.estimating import cuidesignation, evaluation, los, teaming
from app.estimating.contracts import BidType
from app.estimating.markups import price_summary
from app.estimating.models import Bid, BidVersion, RegulatoryCheck
from app.estimating.rawdatacells import (
    FIELDS,
    UNKNOWN,
    Line,
    field,
    iso_day,
    text_sheet,
    tracked,
    yes,
)
from app.estimating.rawdatacells import (
    NOT_HELD as NOT_HELD,  # noqa: PLC0414 (re-exported: rawdata.NOT_HELD, B26c1)
)
from app.estimating.rawdataforms import form_sheets, forms_register
from app.estimating.rawdatarecords import defaults_sheet, labor_rates, post_award, wage_and_checks
from app.estimating.release import latest_version
from app.estimating.snapshots import snapshot_rows
from app.estimating.typedsnapshots import bid_size_standard
from app.estimating.workbook import _grid_data, _sheets
from app.estimating.workbooklive import live_book
from app.exports.contracts import Sheet, WorkbookMeta
from app.exports.live import LiveBook, LiveSheet
from app.exports.xlsx import write_live_workbook
from app.rules.categories import InformationCategory

KIND = "bid-raw-data"
BANNER_CATEGORIES = (
    InformationCategory.CUI.value,
    InformationCategory.FCI.value,
    InformationCategory.EXPORT_CONTROLLED.value,
)  # 7.9a: "On a bid with FCI, CUI or export-controlled information"
RECORDS = ("Record", "Name", "State", "Person", "Designation", "Date", "Evidence", "Reason")
COMPANY_SNAPSHOTS = (
    "company_cmmc",
    "company_certifications",
    "company_size_status",
    "company_bonding",
    "company_licences",
)


PRACTICE = "PRACTICE"  # 11.2a: a practice bid "is marked PRACTICE on every page and file"


def banner(bid: Bid) -> str:
    """The marking banner text for the bid's categories, or "" when none needs one.
    B82b1: a practice bid's banner starts with PRACTICE, so every file made through this
    banner is marked (11.2a). TODO(design): 11.2a gives no wording or place: the word
    PRACTICE, before any category names."""
    held = {c.category for c in bid.categories.all()}
    marks = [PRACTICE] if bid.is_practice else []
    return " / ".join(marks + [c for c in BANNER_CATEGORIES if c in held])


def _read_me(bid: Bid, username: str, version: BidVersion | None, marking: str) -> Sheet:
    now = timezone.localtime()
    lines: list[Line] = []
    if marking:
        lines.append(("Marking", marking))
        lines += cuidesignation.lines(bid)  # B103: the designation indicator (4C)
    lines += [
        (
            "What this file is",
            "Bid Raw Data (design 7.9a): the bid's current data, for "
            "reading, checking and sharing inside the company. It is not an import file: "
            "the estimate workbook (7.9) is the only Excel import.",
        ),
        ("Bid", f"{bid.bid_no} – {bid.name}"),
        ("Bid version", UNKNOWN if version is None else f"v{version.seq} ({version.reason})"),
        ("Exported", now.isoformat(timespec="seconds")),
        ("Exported by", username),
        (
            "How to read it",
            "Each value keeps its marker. Unknown means no value is held and "
            "is never zero; Not verified is not yet confirmed; Not applicable and Known zero "
            "carry a reason. The Source column says where a value comes from. T1–T12 keep "
            "their Product 3 layout, dropdowns and live formulas; shaded columns are worked "
            "out.",
        ),
    ]
    return text_sheet("rawdata:readme", "Read Me", ("Item", "Value"), lines)


def _bid_type(bid: Bid) -> Line:
    label = BidType(bid.bid_type).label()
    if not bid.bid_type_confirmed:
        return field(
            "Bid type",
            f"Not verified: {label}",
            "not yet confirmed by the Contracts Lead (4D.4 A)",
            "Derived from routing",
        )
    return field(
        "Bid type",
        label,
        bid.bid_type_reason,
        "Contracts Lead",
        iso_day(bid.bid_type_confirmed_at.date() if bid.bid_type_confirmed_at else None),
    )


def _teaming(bid: Bid) -> Line:
    primes = [p.prime_name for p in bid.primes.order_by("prime_name")]
    jv = getattr(bid, "jv_detail", None)
    parts = [f"Prime: {n}" for n in primes]
    if jv is not None:
        parts += [f"JV partner: {p.partner}" for p in jv.partners.order_by("partner")]
    agreements = teaming.raw_data_text(bid)  # 7.14 teaming_agreement records (B70b)
    if agreements:
        parts.append(agreements)
    return field("Teaming agreements", "; ".join(parts), source="Bid parties (B17c1); 7.14")


def _size(size: RegulatoryCheck | None) -> Line:
    """The bid's own size standard row (B17c2b), Not verified until a value is verified."""
    if size is None:
        return field("Size standard", "", "no size standard recorded for the NAICS code")
    value = size.verified_value or f"Not verified: {size.citation}"
    return field(
        "Size standard",
        value,
        size.rationale,
        size.official_source or size.citation,
        iso_day(size.checked_date),
    )


def _header(bid: Bid, ev: evaluation.BidEvaluation, version: BidVersion | None) -> Sheet:
    r = bid.routing
    size = bid_size_standard(bid)
    due = timezone.localtime(bid.due_utc, timezone=ZoneInfo(bid.due_tz))
    categories = ", ".join(c.category for c in bid.categories.order_by("category"))
    price = price_summary(bid)
    rows: list[Line] = [
        field("Bid number", bid.bid_no),
        field("Bid name", bid.name),
        field("Project ID", bid.project_id),
        field("Location", bid.location),
        field("Owner / agency", bid.owner_agency),
        field("Business unit", bid.business_unit_id),
        field("Role", bid.role),
        field("Procurement phase", bid.procurement_phase),
        field("Price required this phase", yes(bid.price_required_this_phase)),
        _bid_type(bid),
        field("Derived bid type", BidType(bid.derived_bid_type).label(), source="Routing"),
        field("Information categories", categories or "None recorded", source="Bid start"),
        field("Funding source", r.funding_source, source="Routing (4D.4 A)"),
        field("Defense buyer", yes(r.defense_buyer), source="Routing (4D.4 A)"),
        field("DFARS clauses", yes(r.dfars_clauses), source="Routing (4D.4 A)"),
        field("Q1 Buyer", r.q1_buyer, source="Routing Q1"),
        field("Q2 Selection", r.q2_selection, source="Routing Q2"),
        field("Q3 Delivery", r.q3_delivery, source="Routing Q3"),
        field("Q3 Ordering", r.q3_ordering, source="Routing Q3"),
        field("Q4 Payment type", r.q4_payment, source="Routing Q4 (4D.4 B)"),
        field(
            "Evaluated price rule",
            r.evaluated_price_rule,
            ""
            if r.evaluated_price_rule
            else "Unknown until it cites a solicitation location (4D.4 A)",
            "Routing",
        ),
        field("CPPPC flag", yes(r.cpppc_flag), source="Routing"),
        field("NAICS code", r.naics_code, source="Routing (4D.4 A)"),
        _size(size),
        field("Set-aside type", r.set_aside_type, source="Routing (4D.4 A)"),
        field(
            "Subcontracting plan required",
            r.subcontracting_plan_required,
            source="Routing (4D.4 A)",
        ),
        field(
            "Limitations-on-subcontracting category and cap",
            los.raw_data_text(bid),
            source="7.4f LOS record (B71a)",
        ),
        _teaming(bid),
        field("Pricing inputs (4D.4 B)", ""),
        field("Due date and time", due.strftime("%Y-%m-%d %H:%M"), source=bid.due_tz),
        field("Delivery and release inputs (4D.4 E)", ""),
        field(
            "Bid version",
            "" if version is None else str(version.seq),
            source="" if version is None else version.reason,
            as_of="" if version is None else iso_day(version.created_at.date()),
        ),
        field("Copy source (7.3c)", ""),
    ]
    rows += [field(f"Total: {t.label}", t.text, source="Evaluation service") for t in ev.totals]
    rows += [
        tracked("Cost (direct + indirects)", price.cost),
        tracked("Markup on cost", price.markup, percent=True),
        tracked("Selling price (offer total)", price.price),
        tracked("Margin on revenue", price.margin, percent=True),
        field("Status", f"{ev.status_words} ({ev.status})", source="Evaluation service"),
        field("Stored status", bid.status, source="Bid record"),
    ]
    rows += [
        field("Hold reason", h.text, f"{h.clears} Owner: {h.owner}.", "Evaluation service")
        for h in ev.hold_reasons
    ]
    return text_sheet("rawdata:header", "Bid Header", FIELDS, rows)


def _company(bid: Bid) -> Sheet:
    snaps = {s.field_id: s for s in snapshot_rows(bid)}
    rows: list[Line] = []
    reg = snaps.get("company_registration")
    if reg is not None:
        v = reg.value_json
        for item, key in (("Legal name", "legal_name"), ("UEI", "uei"), ("CAGE", "cage")):
            rows.append(
                field(item, v.get(key) or "", source=reg.source_ref, as_of=iso_day(reg.as_of))
            )
        for item, key in (
            ("SAM.gov expires", "sam_expires"),
            ("SAM.gov last checked", "last_checked"),
        ):
            d = v.get(key) or {}
            rows.append(
                field(
                    item,
                    d.get("value") or d.get("marker") or "",
                    d.get("reason") or "",
                    reg.source_ref,
                    iso_day(reg.as_of),
                )
            )
    for key in COMPANY_SNAPSHOTS:
        s = snaps.get(key)
        if s is None:
            rows.append(
                field(
                    key.removeprefix("company_").replace("_", " ").capitalize(),
                    "",
                    "no bid-start snapshot (4D.6)",
                )
            )
            continue
        text = s.value_json.get("text", "")
        value = f"{s.marker}: {text}" if s.marker and not text.startswith(s.marker) else text
        rows.append(field(s.field.label, value, s.override_reason, s.source_ref, iso_day(s.as_of)))
    defaults = (
        snaps["company_defaults"].value_json.get("values", {})
        if "company_defaults" in snaps
        else {}
    )
    rows += [
        field("Representations and certifications", ""),
        field("SPRS assessment date", ""),
        field("SAM.gov re-check window", "", "not in the bid-start snapshot (4D.6)"),
        field(
            "Record retention (Q33)",
            defaults.get("Q33", ""),
            source="Company Defaults page (Appendix B) at bid start",
        ),
    ]
    return text_sheet("rawdata:company", "Company and Registration", FIELDS, rows)


def _team(bid: Bid, ev: evaluation.BidEvaluation) -> Sheet:
    rows: list[Line] = []
    for m in bid.team.select_related("user").order_by("user__username", "designation"):
        rows.append(
            ("Bid team", "", "Current", m.user.username, m.designation or "Team member", "", "", "")
        )
    for a in bid.step_approvals.select_related("step", "person").order_by("on", "step_id"):
        rows.append(
            (
                "Step approval",
                f"Step {a.step_id} {a.step.name}: {a.action}",
                "Cleared" if a.cleared_at else "Current",
                a.official_name,
                a.designation,
                a.on.isoformat(),
                a.evidence_file,
                a.decision,
            )
        )
    for b in bid.approvals.order_by("on", "action"):
        rows.append(
            (
                "Bid approval",
                b.action,
                "Current",
                b.official_name,
                b.designation,
                b.on.isoformat(),
                f"file {b.evidence_id}",
                b.req_id,
            )
        )
    for s in ev.steps:
        rows.append(
            ("Step", f"{s.number} {s.name}", f"{s.words} ({s.state})", s.owner, "", "", "", s.note)
        )
    for kind, lines in (
        ("Gate", ev.gates),
        ("Release check (T12)", ev.release_checks),
        ("QA check", ev.qa),
    ):
        for c in lines:
            rows.append(
                (
                    kind,
                    f"{c.check_id} {c.name}",
                    c.outcome or UNKNOWN,
                    "",
                    "",
                    "",
                    "",
                    "; ".join(c.reasons),
                )
            )
    rows.append(("Bid status", ev.status_words, ev.status, "", "", "", "", ""))
    for h in ev.hold_reasons:
        rows.append(("Hold reason", h.text, "HOLD", h.owner, "", "", "", h.clears))
    return text_sheet("rawdata:team", "Bid Team, Approvals, Gates", RECORDS, rows)


def export_raw_data(bid: Bid, username: str) -> bytes:
    """The Bid Raw Data workbook (.xlsx) for the bid's current data and latest version."""
    version = latest_version(bid)
    marking = banner(bid)
    ev = evaluation.evaluation_for(bid)
    data = _grid_data(bid)
    sheets = _sheets(data)
    estimate = live_book(bid, data, {s.key: s for s in sheets})
    front = (
        _read_me(bid, username, version, marking),
        _header(bid, ev, version),
        _company(bid),
        _team(bid, ev),
    )
    back = (
        labor_rates(bid),
        wage_and_checks(bid),
        forms_register(bid),
        *form_sheets(bid),
        post_award(bid),
        defaults_sheet(bid),
    )  # 7.9a order after T1–T12 (B26c2); the Lists sheet stays last
    extra = estimate.extra + tuple((s, LiveSheet()) for s in back)
    live = LiveBook(estimate.lists, estimate.sheets, extra, front, marking)
    meta = WorkbookMeta(
        kind=KIND,
        bid_ref=str(bid.bid_id),
        bid_no=bid.bid_no,
        version=None if version is None else version.seq,
        exported_at=timezone.now(),
        exported_by=username,
    )
    return write_live_workbook(meta, sheets, live)


def file_name(bid: Bid) -> str:
    """7.9a: Bid_Raw_Data_<bid>_<YYYY-MM-DD>_v<version>.xlsx."""
    version = latest_version(bid)
    seq = "" if version is None else f"_v{version.seq}"
    day = timezone.localdate().isoformat()
    return re.sub(r"[^A-Za-z0-9._-]", "_", f"Bid_Raw_Data_{bid.bid_no}_{day}{seq}.xlsx")
