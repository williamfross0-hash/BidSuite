"""Purchasing-system report pack (block B77; design 9.11, 7.9b report rules; AT-P28).

9.11: "A report pack for a date range collects award records with competition and
price-reasonableness basis, sole-source justifications, approvals within authority, flowdowns
with acceptance evidence, SAM.gov, FASCSA and consent records, vendor qualifications, supplier
ratings and NCRs." The pack is management report "PS2 Purchasing-system report pack" (From,
To): one row per record, grouped in the PackRecord order, from every live bid the person may
see (7.9b: a CUI or Export-controlled bid off the person's team only adds to "Restricted
bids"; practice bids are left out, 11.2a). Excel and PDF carry the banner of the bids they
hold (B53c marking_of).

Date of each record (in the range From–To, both included): an award record's preparation
date; an approval's approval date; a flowdown's last change (its decision and acceptance
evidence are recorded after the row is made); a vendor's SAM.gov checked date; a FASCSA
search's search date; any other record's creation date.

TODO(design): 9.11 does not say which date puts a record in the range (above), whether the
pack is per bid or company-wide (company-wide, across bids), its format (one management
report, Excel or PDF), or which approvals it means: the 9.8 award-record approvals (tier
designation and approved value); at-risk and package-terms approvals are not listed. A
sole-source justification is the award record of basis Sole source. Every flowdown is listed
with its acceptance evidence or "No acceptance evidence"; every SAM.gov check is the vendor's
newest (earlier checks are not kept on the vendor row).
"""

from collections.abc import Callable, Iterable, Mapping
from datetime import date, datetime
from typing import Any

from django.utils import timezone

from app.core.models import BidFile, User
from app.estimating.grids import tracked_text
from app.estimating.models import LIVE_BID, Bid, FascsaSearch
from app.estimating.reportdata import _day, _person
from app.estimating.reports import (
    Report,
    ReportRefused,
    ReportTable,
    money_text,
    register,
    split_visible,
)
from app.purchasing.models import (
    AwardBasis,
    AwardRecord,
    Flowdown,
    Ncr,
    NcrDisposition,
    PackRecord,
    SubConsent,
    SupplierRating,
    Vendor,
    VendorQualification,
)
from app.rules.contracts import Marker
from app.rules.tracked import Tracked, TrackedDate

HEADERS = ("Record", "Bid", "Package", "Record ID", "Date", "Vendor", "Detail", "Evidence")
Row = tuple[str, ...]


def _local(at: datetime) -> date:
    return timezone.localdate(at)


def _file(f: BidFile | None) -> str:
    return f"{f.name} (file {f.file_id})" if f is not None else "No file"


def _who(user_id: str) -> str:
    return _person(User.objects.filter(pk=user_id).first() if user_id.isdigit() else None)


def _in(day: date | None, start: date, end: date) -> bool:
    return day is not None and start <= day <= end


def _award(r: AwardRecord, bid: Bid) -> list[tuple[PackRecord, Row]]:
    quotes = ", ".join(str(q) for q in r.competing_quotes) or "none"
    detail = f"Basis: {r.basis}; price reasonableness: {r.price_method}; competing quotes: {quotes}"
    state = "Approved" if r.approved_by_id else "Not approved"
    out: list[tuple[PackRecord, Row]] = [
        (PackRecord.AWARD, (bid.bid_no, r.package_id, r.package_id, detail, state))
    ]
    if r.basis == AwardBasis.SOLE_SOURCE.value:
        why = r.sole_source_justification or "No justification recorded"
        out.append((PackRecord.SOLE_SOURCE, (bid.bid_no, r.package_id, r.package_id, why, state)))
    return out


def _awards(bids: list[Bid], start: date, end: date) -> list[Row]:
    rows: list[Row] = []
    by_bid = {b.bid_id: b for b in bids}
    records = AwardRecord.objects.filter(bid__in=bids).select_related("approved_by")
    for r in records.order_by("created_at"):
        bid, made = by_bid[r.bid_id], _local(r.created_at)
        if _in(made, start, end):
            for kind, (no, pkg, rid, detail, ev) in _award(r, bid):
                rows.append((kind.value, no, pkg, rid, str(made), "", detail, ev))
        if r.approved_at is not None and _in(_local(r.approved_at), start, end):
            value = money_text(Tracked(r.approved_value, Marker.NONE))
            detail = (
                f"Approved by {_person(r.approved_by)} as {r.approver_designation} "
                f"for a package value of {value}"
            )
            rows.append((
                PackRecord.APPROVAL.value, bid.bid_no, r.package_id, r.package_id,
                str(_local(r.approved_at)), "", detail, "Award record approval",
            ))  # fmt: skip
    return rows


Builder = Callable[[Any, Bid], tuple[str, date | None, str, str, str, str]]


def _flowdown(f: Flowdown, bid: Bid) -> tuple[str, date | None, str, str, str, str]:
    evidence = f.acceptance_evidence_attachment_id or "No acceptance evidence"
    detail = f"{f.clause_number}: applies {f.applies}" + (f"; {f.rationale}" if f.rationale else "")
    return f.package_id, _local(f.updated_at), f.flowdown_id, "", detail, evidence


def _sam(v: Vendor, bid: Bid) -> tuple[str, date | None, str, str, str, str]:
    detail = (
        f"Registration: {v.sam_registration_status or 'Not verified'}; "
        f"exclusion: {v.sam_exclusion_status or 'Not verified'}"
    )
    by = f"Checked by {_who(v.sam_checked_by)}" if v.sam_checked_by else "Checker not recorded"
    return "", v.sam_checked_date, v.vendor_id, v.legal_name, detail, by


def _fascsa(s: FascsaSearch, bid: Bid) -> tuple[str, date | None, str, str, str, str]:
    detail = s.result + (f": {s.order_ref}" if s.order_ref else "")
    where = s.package_id or "Bid, before release"
    return where, s.searched_on, s.search_id, "", detail, _file(s.evidence)


def _consent(c: SubConsent, bid: Bid) -> tuple[str, date | None, str, str, str, str]:
    need = c.kind if c.required else "Not required"
    got = f"{_file(c.evidence)}, obtained {c.obtained_on}" if c.evidence else "No letter"
    return c.package_id, _local(c.created_at), c.consent_id, "", f"{need}: {c.basis}", got


def _qualification(q: VendorQualification, bid: Bid) -> tuple[str, date | None, str, str, str, str]:
    expires: TrackedDate = q.expires  # type: ignore[assignment]
    detail = q.kind + (f" ({q.covers})" if q.covers else "")
    detail += f"; expires {expires.value or expires.marker.value}"
    checked = f"checked by {_who(q.checked_by)}" if q.checked_by else "not checked"
    return "", _local(q.created_at), q.qualification_id, q.vendor_id, detail, (
        f"{_file(q.evidence)}; {checked}"
    )  # fmt: skip


def _rating(r: SupplierRating, bid: Bid) -> tuple[str, date | None, str, str, str, str]:
    overall: Tracked = r.overall  # type: ignore[assignment]
    threshold: Tracked = r.threshold  # type: ignore[assignment]
    detail = (
        f"{r.result}: overall {tracked_text(overall)}, threshold {tracked_text(threshold)}; "
        f"{r.basis}"
    )
    return r.package_id, _local(r.created_at), r.rating_id, r.vendor_id, detail, "Calculated"


def _ncr(n: Ncr, bid: Bid) -> tuple[str, date | None, str, str, str, str]:
    done = NcrDisposition.objects.filter(bid=bid, ncr_id=n.ncr_id).first()
    detail = f"{n.description} (found {n.found_at}); " + (
        f"disposition {done.disposition}" if done else "no disposition yet"
    )
    return n.package_id, _local(n.created_at), n.ncr_id, n.vendor_id, detail, _file(n.evidence)


SECTIONS: tuple[tuple[PackRecord, type[Any], Builder], ...] = (
    (PackRecord.FLOWDOWN, Flowdown, _flowdown),
    (PackRecord.SAM, Vendor, _sam),
    (PackRecord.FASCSA, FascsaSearch, _fascsa),
    (PackRecord.CONSENT, SubConsent, _consent),
    (PackRecord.QUALIFICATION, VendorQualification, _qualification),
    (PackRecord.RATING, SupplierRating, _rating),
    (PackRecord.NCR, Ncr, _ncr),
)


def pack_rows(bids: Iterable[Bid], start: date, end: date) -> list[Row]:
    """Every record of the pack for the bids with its date in start–end, in PackRecord order."""
    bids = list(bids)
    rows = _awards(bids, start, end)
    for kind, model, build in SECTIONS:
        for bid in bids:
            for record in model.objects.filter(bid=bid).order_by("created_at"):
                package, day, rid, vendor, detail, evidence = build(record, bid)
                if _in(day, start, end):
                    rows.append(
                        (kind.value, bid.bid_no, package, rid, str(day), vendor, detail, evidence)
                    )
    order = {k.value: n for n, k in enumerate(PackRecord)}
    return sorted(rows, key=lambda r: (order[r[0]], r[4], r[1], r[3]))


def report_pack(user: User, filters: Mapping[str, str], now: datetime) -> ReportTable:
    """PS2 (AT-P28): the purchasing records of every visible live bid dated From–To."""
    start, end = _day(filters, "from", "From"), _day(filters, "to", "To")
    if end < start:
        raise ReportRefused("To must be on or after From.")
    shown, hidden = split_visible(user, list(Bid.objects.filter(mode=LIVE_BID).order_by("bid_no")))
    rows = pack_rows(shown, start, end)
    counts = tuple((k.value, str(sum(r[0] == k.value for r in rows))) for k in PackRecord)
    return ReportTable(
        key="PS2",
        title="Purchasing-system report pack",
        filters_text=f"Records dated from {start} to {end}",
        headers=HEADERS,
        rows=tuple(rows),
        totals=(("Records", str(len(rows))), *counts),
        restricted=hidden,
        notes=(
            "Dates: award record prepared; approval given; flowdown last changed; SAM.gov "
            "checked; FASCSA searched; other records created.",
        ),
        bids=tuple(b for b in shown if any(r[1] == b.bid_no for r in rows)),
    )


register(Report("PS2", "Purchasing-system report pack", report_pack, ("from", "to")))
