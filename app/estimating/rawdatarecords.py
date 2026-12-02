"""Bid Raw Data record sheets (design 7.9a, 4D.3, 4D.4 C and D, 7.12, 7.12a, 7.13,
Appendix B; block B26c2): Labor Rates, Wage Decision and Regulatory Checks, Post-Award Data
and the Defaults sheet.

Nothing is added that the bid does not hold (7.9a): a record BidSuite does not keep yet is
Unknown with the reason, and a post-award record is Not applicable with the reason until
the bid is awarded.

openpyxl tab names hold 31 characters, so "Wage Decision and Regulatory Checks" is the tab
"Wage Decision and Reg Checks" (as B26c1's "Bid Team, Approvals, Gates").
TODO(design): 7.9a's note gives no place for the Defaults sheet: it follows Post-Award Data,
and the Lists sheet stays last.
TODO(design): 4D.4 C wage decision records (7.4d) are not built: every field is Unknown, and
so are each rate's governing wage-decision rate and the below-decision flag (4D.3, PD-10).
TODO(design): 4D.3 bid-side rate changes (who, date, reason) are not recorded yet: a row whose
source is not the company rate card shows "Changed by" Unknown.
B58a: each regulatory check shows its 4D.4 D state (regulatory.state: Not verified with the
reason while it has no current regulation baseline), and the current baseline is shown.
"""

from app.core import defaults
from app.estimating import regulatory
from app.estimating.contracts import BidType
from app.estimating.models import RATE_SOURCE, Bid, BidRate, RegulatoryCheck
from app.estimating.rawdatacells import (
    FIELDS,
    NOT_HELD,
    UNKNOWN,
    Line,
    field,
    iso_day,
    not_applicable,
    show,
    text_sheet,
)
from app.estimating.release import latest_version
from app.estimating.snapshots import snapshot_rows
from app.estimating.typedsnapshots import bid_rates
from app.exports.contracts import Sheet
from app.rules.status import BidStatus
from app.rules.tracked import Tracked

RATES = (
    "Classification",
    "Unit",
    "Rate",
    "Bid value",
    "Company value",
    "Marker",
    "Source",
    "Card",
    "As of",
    "Changed by",
    "Wage decision rate",
    "Below decision",
    "Reason",
)
CHECKS = (
    "Record",
    "Subject",
    "Citation",
    "Applies",
    "Value",
    "Marker",
    "Reason",
    "Source",
    "Checked by",
    "Checked date",
    "Linked",
)
DEFAULTS = (
    "ID",
    "Default",
    "Kind",
    "Value this bid uses",
    "Company current value",
    "Reset value",
    "Bid differs from company",
    "Reason",
)
NO_WAGE_DECISION = "no wage decision record yet (4D.4 C)"
WAGE_FIELDS = (
    "wd_identifier",
    "modification_no",
    "locality",
    "construction_type",
    "classifications (classification, base rate, fringe)",
    "governs_bid determination",
)


def _rate_rows(rate: BidRate) -> list[Line]:
    changed = rate.source != RATE_SOURCE
    who = UNKNOWN if changed else "Not applicable"
    why = (
        "bid-side rate changes are not recorded yet (4D.3)"
        if changed
        else "not changed on this bid: the company rate card value"
    )
    rows: list[Line] = []
    for label, bid_name, company_name, percent in (
        ("Base rate", "base_rate", "company_base_rate", False),
        ("Fringe", "fringe", "company_fringe", False),
        ("Burden %", "burden_pct", "company_burden_pct", True),
    ):
        value: Tracked = getattr(rate, bid_name)
        company: Tracked = getattr(rate, company_name)
        shown = show(value, percent)
        reasons = [r for r in (value.reason or "", why, f"wage decision: {NO_WAGE_DECISION}") if r]
        rows.append(
            (
                rate.key,
                rate.unit or UNKNOWN,
                label,
                shown,
                show(company, percent),
                str(value.marker.value),
                rate.source,
                rate.card_name,
                iso_day(rate.as_of),
                who,
                UNKNOWN,
                UNKNOWN,
                "; ".join(reasons),
            )
        )
    return rows


def labor_rates(bid: Bid) -> Sheet:
    """7.9a Labor Rates: company and bid rates side by side, source, who changed them and why,
    and the governing wage decision rate with a below-decision flag (4D.3)."""
    rows: list[Line] = []
    for rate in bid_rates(bid):
        rows += _rate_rows(rate)
    if not rows:
        empty = ("Unknown",) + ("",) * (len(RATES) - 2)
        rows.append(empty + ("no labor rates at bid start: rates Unknown (4D.3, B.3)",))
    return text_sheet("rawdata:rates", "Labor Rates", RATES, rows)


def _check_marker(c: RegulatoryCheck, current: regulatory.Current) -> tuple[str, str]:
    """4D.4 D state of the check (B58a: regulatory.state, baseline included)."""
    marker, why = regulatory.state(c, current)
    return (marker.value or "Verified"), why


def _check_row(c: RegulatoryCheck, current: regulatory.Current) -> Line:
    marker, reason = _check_marker(c, current)
    linked = [
        f"{label} {value}"
        for label, value in (("Req", c.req_id), ("Package item", c.package_item_id))
        if value
    ]
    if c.version is not None:
        linked.append(f"version {c.version.seq}")
    source = " ".join(p for p in (c.official_source, c.section, c.url) if p)
    return (
        "Regulatory check",
        c.subject_type,
        c.citation,
        c.applies,
        c.verified_value or UNKNOWN,
        marker,
        "; ".join(p for p in (c.rationale, reason) if p),
        source or UNKNOWN,
        c.checked_by or UNKNOWN,
        iso_day(c.checked_date) or UNKNOWN,
        "; ".join(linked),
    )


def wage_and_checks(bid: Bid) -> Sheet:
    """7.9a Wage Decision and Regulatory Checks: the 4D.4 C and 4D.4 D records."""
    rows: list[Line] = [
        ("Wage decision", name, "", "", UNKNOWN, UNKNOWN, NO_WAGE_DECISION, "", "", "", "")
        for name in WAGE_FIELDS
    ]
    base = regulatory.current_baseline(bid)
    if base is None:
        rows.append(
            ("Regulation baseline", "", "", "", UNKNOWN, UNKNOWN, f"{NOT_HELD} (4D.4 D)")
            + ("",) * 4
        )
    else:
        named = f"{base.deviation} of {iso_day(base.deviation_date)}" if base.deviation else ""
        rows.append(
            ("Regulation baseline", base.basis, named, "", base.clause_dates or UNKNOWN, "", "")
            + (base.source_ref, base.created_by.username, iso_day(base.created_at.date()), "")
        )
    current = regulatory.current_ids(bid)
    checks = bid.regulatory_checks.select_related("version", "baseline")
    rows += [_check_row(c, current) for c in checks.order_by("subject_type", "citation")]
    return text_sheet("rawdata:checks", "Wage Decision and Reg Checks", CHECKS, rows)


AWARD_ITEMS = (
    ("Award setup (7.12)", "7.12"),
    ("Bid-to-award comparison", "7.12"),
    ("Performance and payment bonds (SF 25/25A, A312 or owner's form)", "7.12"),
    ("Insurance certificates and endorsements", "7.12"),
    ("Notice to proceed", "7.12"),
    ("Contract start and completion dates", "7.12"),
    ("Liquidated-damages rate", "7.12"),
    ("Contract record", "7.12"),
    ("Contract changes (7.13)", "7.13"),
    ("At-risk purchases (9.1)", "9.1"),
    ("Prime closeout (7.12a)", "7.12a"),
)


def post_award(bid: Bid) -> Sheet:
    """7.9a Post-Award Data: each item Not applicable with a reason until it applies."""
    awarded = bid.status == BidStatus.AWARDED
    version = latest_version(bid)
    rows: list[Line] = []
    notice = version.outcome_attachment_id if version is not None else ""
    if notice:
        rows.append(field("Award notice", f"file {notice}", source="Outcome recorded"))
    for item, section in AWARD_ITEMS:
        if awarded:
            rows.append(field(item, "", f"{NOT_HELD} ({section})"))
        else:
            rows.append(not_applicable(item, f"the bid is not awarded (status {bid.status})"))
    rows.append(
        not_applicable(
            "Retention clock (11.6)",
            "starts at the final payment date recorded at prime closeout (7.12a)",
        )
    )
    rows.append(
        not_applicable("Cost proposal (7.5b)", "BidSuite holds no cost proposal for this bid")
    )
    if bid.bid_type == BidType.STATE_LOCAL:
        rows.append(field("State and local requirements (7.4h)", "", f"{NOT_HELD} (7.4h)"))
    else:
        label = BidType(bid.bid_type).label()
        rows.append(
            not_applicable("State and local requirements (7.4h)", f"the bid type is {label}")
        )
    return text_sheet("rawdata:postaward", "Post-Award Data", FIELDS, rows)


def defaults_sheet(bid: Bid) -> Sheet:
    """7.9a Defaults: every Appendix B default with its kind, the value this bid uses (the
    bid-start snapshot, 4D.6), the company's current value and the reset value."""
    snap = next((s for s in snapshot_rows(bid) if s.field_id == "company_defaults"), None)
    used: dict[str, str] = {} if snap is None else snap.value_json.get("values", {})
    rows: list[Line] = []
    for row in defaults.listing():
        key = row.entry.key
        company = row.current.value or UNKNOWN
        bid_value = used.get(key, "") or UNKNOWN
        reason = "" if key in used else "no bid-start snapshot of this default (4D.6)"
        if company == UNKNOWN or bid_value == UNKNOWN:
            differs = UNKNOWN
            reason = reason or "No default - enter a value (B.3)"
        else:
            differs = "Yes" if bid_value != company else "No"
        rows.append(
            (
                key,
                row.entry.name,
                row.current.kind,
                bid_value,
                company,
                row.current.reset_value or UNKNOWN,
                differs,
                reason,
            )
        )
    return text_sheet("rawdata:defaults", "Defaults", DEFAULTS, rows)
