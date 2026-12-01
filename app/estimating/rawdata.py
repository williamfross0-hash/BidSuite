"""Bid Raw Data export, first part (design 7.9a; block B26c1).

export_raw_data() writes one workbook for reading, checking and sharing inside the company:
Read Me, Bid Header, Company and Registration, and Bid Team, Approvals, Gates and Status
first, then the T1–T12 sheets exactly as the estimate workbook export writes them (B26a
layout, B26b live formulas, cross-sheet links, the T6 Price Check and the Lists).
B26c2 adds Labor Rates, Wage Decision and Regulatory Checks, the Forms Register and form
data sheets, Post-Award Data and the Defaults sheet.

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
from collections.abc import Iterable
from datetime import date
from decimal import Decimal
from zoneinfo import ZoneInfo

from django.utils import timezone

from app.estimating import evaluation
from app.estimating.contracts import BidType
from app.estimating.markups import price_summary
from app.estimating.models import Bid, BidVersion, RegulatoryCheck
from app.estimating.release import latest_version
from app.estimating.snapshots import snapshot_rows
from app.estimating.typedsnapshots import bid_size_standard, say
from app.estimating.workbook import _grid_data, _sheets
from app.estimating.workbooklive import live_book
from app.exports.contracts import Sheet, WorkbookMeta
from app.exports.live import LiveBook
from app.exports.xlsx import write_live_workbook
from app.rules.categories import InformationCategory
from app.rules.tracked import STORE, Tracked

KIND = "bid-raw-data"
UNKNOWN = "Unknown"
MARKERS = ("Unknown", "Not verified", "Not applicable", "Known zero")
BANNER_CATEGORIES = (
    InformationCategory.CUI.value,
    InformationCategory.FCI.value,
    InformationCategory.EXPORT_CONTROLLED.value,
)  # 7.9a: "On a bid with FCI, CUI or export-controlled information"
FIELDS = ("Item", "Value", "Marker", "Reason", "Source", "As of")
RECORDS = ("Record", "Name", "State", "Person", "Designation", "Date", "Evidence", "Reason")
NOT_HELD = "BidSuite holds no record of this yet"
PERCENT_PLACES = Decimal("0.000001")  # a fraction shown as a percent to 4 places
COMPANY_SNAPSHOTS = (
    "company_cmmc",
    "company_certifications",
    "company_size_status",
    "company_bonding",
    "company_licences",
)

Line = tuple[str, ...]


def _marker(value: str) -> str:
    return next((m for m in MARKERS if value.startswith(m)), "")


def _field(item: str, value: str, reason: str = "", source: str = "", as_of: str = "") -> Line:
    """One Item/Value row; a blank value is Unknown, never blank or zero (5.1)."""
    value = value or UNKNOWN
    if value == UNKNOWN and not reason:
        reason = NOT_HELD
    return (item, value, _marker(value), reason, source, as_of)


def _tracked(item: str, t: Tracked, source: str = "BidSuite", percent: bool = False) -> Line:
    shown = t.rounded(PERCENT_PLACES if percent else STORE) if t.value is not None else t
    return _field(
        item,
        say(shown, percent),
        t.reason or "",
        t.source_ref or source,
        t.as_of.isoformat() if t.as_of else "",
    )


def _yes(flag: bool | None) -> str:
    return UNKNOWN if flag is None else ("Yes" if flag else "No")


def _day(d: date | None) -> str:
    return d.isoformat() if d else ""


def banner(bid: Bid) -> str:
    """The marking banner text for the bid's categories, or "" when none needs one."""
    held = {c.category for c in bid.categories.all()}
    return " / ".join(c for c in BANNER_CATEGORIES if c in held)


def _sheet(key: str, name: str, headers: tuple[str, ...], rows: Iterable[Line]) -> Sheet:
    return Sheet(key=key, name=name, headers=headers, rows=tuple(rows))


def _read_me(bid: Bid, username: str, version: BidVersion | None, marking: str) -> Sheet:
    now = timezone.localtime()
    lines: list[Line] = []
    if marking:
        lines.append(("Marking", marking))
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
    return _sheet("rawdata:readme", "Read Me", ("Item", "Value"), lines)


def _bid_type(bid: Bid) -> Line:
    label = BidType(bid.bid_type).label()
    if not bid.bid_type_confirmed:
        return _field(
            "Bid type",
            f"Not verified: {label}",
            "not yet confirmed by the Contracts Lead (4D.4 A)",
            "Derived from routing",
        )
    return _field(
        "Bid type",
        label,
        bid.bid_type_reason,
        "Contracts Lead",
        _day(bid.bid_type_confirmed_at.date() if bid.bid_type_confirmed_at else None),
    )


def _teaming(bid: Bid) -> Line:
    primes = [p.prime_name for p in bid.primes.order_by("prime_name")]
    jv = getattr(bid, "jv_detail", None)
    parts = [f"Prime: {n}" for n in primes]
    if jv is not None:
        parts += [f"JV partner: {p.partner}" for p in jv.partners.order_by("partner")]
    return _field("Teaming agreements", "; ".join(parts), source="Bid parties (B17c1)")


def _size(size: RegulatoryCheck | None) -> Line:
    """The bid's own size standard row (B17c2b), Not verified until a value is verified."""
    if size is None:
        return _field("Size standard", "", "no size standard recorded for the NAICS code")
    value = size.verified_value or f"Not verified: {size.citation}"
    return _field(
        "Size standard",
        value,
        size.rationale,
        size.official_source or size.citation,
        _day(size.checked_date),
    )


def _header(bid: Bid, ev: evaluation.BidEvaluation, version: BidVersion | None) -> Sheet:
    r = bid.routing
    size = bid_size_standard(bid)
    due = timezone.localtime(bid.due_utc, timezone=ZoneInfo(bid.due_tz))
    categories = ", ".join(c.category for c in bid.categories.order_by("category"))
    price = price_summary(bid)
    rows: list[Line] = [
        _field("Bid number", bid.bid_no),
        _field("Bid name", bid.name),
        _field("Project ID", bid.project_id),
        _field("Location", bid.location),
        _field("Owner / agency", bid.owner_agency),
        _field("Business unit", bid.business_unit_id),
        _field("Role", bid.role),
        _field("Procurement phase", bid.procurement_phase),
        _field("Price required this phase", _yes(bid.price_required_this_phase)),
        _bid_type(bid),
        _field("Derived bid type", BidType(bid.derived_bid_type).label(), source="Routing"),
        _field("Information categories", categories or "None recorded", source="Bid start"),
        _field("Funding source", r.funding_source, source="Routing (4D.4 A)"),
        _field("Defense buyer", _yes(r.defense_buyer), source="Routing (4D.4 A)"),
        _field("DFARS clauses", _yes(r.dfars_clauses), source="Routing (4D.4 A)"),
        _field("Q1 Buyer", r.q1_buyer, source="Routing Q1"),
        _field("Q2 Selection", r.q2_selection, source="Routing Q2"),
        _field("Q3 Delivery", r.q3_delivery, source="Routing Q3"),
        _field("Q3 Ordering", r.q3_ordering, source="Routing Q3"),
        _field("Q4 Payment type", r.q4_payment, source="Routing Q4 (4D.4 B)"),
        _field(
            "Evaluated price rule",
            r.evaluated_price_rule,
            ""
            if r.evaluated_price_rule
            else "Unknown until it cites a solicitation location (4D.4 A)",
            "Routing",
        ),
        _field("CPPPC flag", _yes(r.cpppc_flag), source="Routing"),
        _field("NAICS code", r.naics_code, source="Routing (4D.4 A)"),
        _size(size),
        _field("Set-aside type", r.set_aside_type, source="Routing (4D.4 A)"),
        _field(
            "Subcontracting plan required",
            r.subcontracting_plan_required,
            source="Routing (4D.4 A)",
        ),
        _field("Limitations-on-subcontracting category and cap", ""),
        _teaming(bid),
        _field("Pricing inputs (4D.4 B)", ""),
        _field("Due date and time", due.strftime("%Y-%m-%d %H:%M"), source=bid.due_tz),
        _field("Delivery and release inputs (4D.4 E)", ""),
        _field(
            "Bid version",
            "" if version is None else str(version.seq),
            source="" if version is None else version.reason,
            as_of="" if version is None else _day(version.created_at.date()),
        ),
        _field("Copy source (7.3c)", ""),
    ]
    rows += [_field(f"Total: {t.label}", t.text, source="Evaluation service") for t in ev.totals]
    rows += [
        _tracked("Cost (direct + indirects)", price.cost),
        _tracked("Markup on cost", price.markup, percent=True),
        _tracked("Selling price (offer total)", price.price),
        _tracked("Margin on revenue", price.margin, percent=True),
        _field("Status", f"{ev.status_words} ({ev.status})", source="Evaluation service"),
        _field("Stored status", bid.status, source="Bid record"),
    ]
    rows += [
        _field("Hold reason", h.text, f"{h.clears} Owner: {h.owner}.", "Evaluation service")
        for h in ev.hold_reasons
    ]
    return _sheet("rawdata:header", "Bid Header", FIELDS, rows)


def _company(bid: Bid) -> Sheet:
    snaps = {s.field_id: s for s in snapshot_rows(bid)}
    rows: list[Line] = []
    reg = snaps.get("company_registration")
    if reg is not None:
        v = reg.value_json
        for item, key in (("Legal name", "legal_name"), ("UEI", "uei"), ("CAGE", "cage")):
            rows.append(
                _field(item, v.get(key) or "", source=reg.source_ref, as_of=_day(reg.as_of))
            )
        for item, key in (
            ("SAM.gov expires", "sam_expires"),
            ("SAM.gov last checked", "last_checked"),
        ):
            d = v.get(key) or {}
            rows.append(
                _field(
                    item,
                    d.get("value") or d.get("marker") or "",
                    d.get("reason") or "",
                    reg.source_ref,
                    _day(reg.as_of),
                )
            )
    for key in COMPANY_SNAPSHOTS:
        s = snaps.get(key)
        if s is None:
            rows.append(
                _field(
                    key.removeprefix("company_").replace("_", " ").capitalize(),
                    "",
                    "no bid-start snapshot (4D.6)",
                )
            )
            continue
        text = s.value_json.get("text", "")
        value = f"{s.marker}: {text}" if s.marker and not text.startswith(s.marker) else text
        rows.append(_field(s.field.label, value, s.override_reason, s.source_ref, _day(s.as_of)))
    defaults = (
        snaps["company_defaults"].value_json.get("values", {})
        if "company_defaults" in snaps
        else {}
    )
    rows += [
        _field("Representations and certifications", ""),
        _field("SPRS assessment date", ""),
        _field("SAM.gov re-check window", "", "not in the bid-start snapshot (4D.6)"),
        _field(
            "Record retention (Q33)",
            defaults.get("Q33", ""),
            source="Company Defaults page (Appendix B) at bid start",
        ),
    ]
    return _sheet("rawdata:company", "Company and Registration", FIELDS, rows)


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
    return _sheet("rawdata:team", "Bid Team, Approvals, Gates", RECORDS, rows)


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
    live = LiveBook(estimate.lists, estimate.sheets, estimate.extra, front, marking)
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
