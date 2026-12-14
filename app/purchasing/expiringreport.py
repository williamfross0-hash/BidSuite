"""Management report A5 Company expiring items (block B70c; design 7.9b A5, 4D.3, 9.7, 5.1,
AT-RP8).

7.9b A5: "every company record with an expiry or re-check date in the chosen window, such as
insurance certificates, contractor licences, SAM.gov registration, size status and
socioeconomic certifications, the surety letter, quality and VR certificates, and
subcontractor insurance and qualification evidence (9.7), each with its owner and the date it
lapses. A record with no date shows Unknown."

Sources (read only): the 4D.3 company settings in effect today (licences, each unit's SAM.gov
registration, size status by NAICS code, certifications), the current 7.9b company_credential
rows (companyrecords), and the newest 9.7 vendor qualification of each vendor and kind on
AWARDED live bids (purchasing is open only after award). The window is the next 30, 60 or 90
days (the A3 choices). A record whose date is Unknown is always listed with "Unknown"; a
record that has already lapsed is listed as "Lapsed".

Owner: a company_credential's owner (none = Unknown). A 9.7 record's owner is its bid's
creator (A1's reading of "owner"; 9.7 sends notices to the buyer, who has no record).
TODO(design): the 4D.3 licence, registration, size status and certification records have no
owner field: shown "Unknown – no owner recorded". 4D.3 gives size status no expiry or re-check
date (B15c4b Q7): every recorded status is listed with the date Unknown. "In the chosen
window" is read as today to today + N days, with lapsed records kept. The SAM.gov re-check
(last checked date) is a per-bid T12 rule, so only the SAM.gov expiry is listed.
"""

from collections import Counter
from collections.abc import Mapping
from datetime import date, datetime, timedelta

from app.core import certifications, licences, sizestatus
from app.core.models import User
from app.estimating.companyrecords import credentials
from app.estimating.models import LIVE_BID, Bid
from app.estimating.reportdata import WINDOWS, _person
from app.estimating.reports import Report, ReportRefused, ReportTable, register, split_visible
from app.purchasing.models import Vendor, VendorQualification
from app.rules.status import BidStatus
from app.rules.tracked import TrackedDate

HEADERS = ("Record", "Holder or vendor", "Number or detail", "Owner", "Lapses on", "State", "Bid")
NO_OWNER = "Unknown – no owner recorded"
UNKNOWN = "Unknown"


def _day(value: TrackedDate) -> date | None:
    if value.value is None:
        return None
    return value.value.date() if isinstance(value.value, datetime) else value.value


def _state(lapses: date | None, today: date, last: date) -> str | None:
    """The row's state, or None when its date is after the window."""
    if lapses is None:
        return "Date Unknown"
    if lapses < today:
        return "Lapsed"
    return "Lapses in the window" if lapses <= last else None


def _text(value: str | None) -> str:
    return value or UNKNOWN


def _iso(value: date | None) -> str:
    return UNKNOWN if value is None else value.isoformat()


def company_rows(today: date) -> list[tuple[str, str, str, str, date | None]]:
    """(record, holder, number, owner, lapse date) of every company record in effect today."""
    out: list[tuple[str, str, str, str, date | None]] = []
    for c in credentials():
        owner = _person(c.owner) if c.owner else UNKNOWN
        expires: TrackedDate = getattr(c, "expires")  # noqa: B009 (TrackedDateField)
        out.append((str(c.kind), _text(c.holder), _text(c.number), owner, _day(expires)))
    for lic in licences.licences(today):
        what = f"{_text(lic.state)} {_text(lic.license_type)}"
        out.append(("Contractor licence", _text(lic.holder), f"{what} {_text(lic.number)}",
                    NO_OWNER, _day(lic.expires)))  # fmt: skip
    for reg in licences.registrations(today):
        if reg.version is not None:
            out.append(("SAM.gov registration", _text(reg.legal_name), f"unit {reg.unit} UEI "
                        f"{_text(reg.uei)}", NO_OWNER, _day(reg.sam_expires)))  # fmt: skip
    for size in sizestatus.size_statuses(today):
        if size.version is not None:
            out.append(
                ("Size status", f"NAICS {size.naics_code}", str(size.status), NO_OWNER, None)
            )
    for cert in certifications.certifications(today):
        out.append(("Socioeconomic certification", cert.label(), _text(cert.number), NO_OWNER,
                    _day(cert.expires)))  # fmt: skip
    return out


def vendor_rows(bid: Bid) -> list[tuple[str, str, str, str, date | None]]:
    """The newest 9.7 record of each vendor and kind on the bid."""
    latest: dict[tuple[str, str], VendorQualification] = {}
    for row in VendorQualification.objects.filter(bid=bid).order_by(
        "created_at", "qualification_id"
    ):
        latest[(row.vendor_id, row.kind)] = row
    names = dict(Vendor.objects.filter(bid=bid).values_list("vendor_id", "legal_name"))
    owner = _person(bid.created_by)
    return [
        (
            f"Subcontractor {row.kind.lower()} (9.7)",
            names.get(row.vendor_id, row.vendor_id),
            f"{row.qualification_id} {row.covers}".strip(),
            owner,
            _day(getattr(row, "expires")),  # noqa: B009 (TrackedDateField)
        )
        for row in latest.values()
    ]


def expiring_report(user: User, filters: Mapping[str, str], now: datetime) -> ReportTable:
    """A5 (AT-RP8): records lapsing in the window, lapsed, or with no date, with owners."""
    days = filters.get("window", "")
    if days not in WINDOWS:
        raise ReportRefused("Choose the next 30, 60 or 90 days.")
    today = now.date()
    last = today + timedelta(days=int(days))
    lines: list[tuple[str, ...]] = []
    for record, holder, number, owner, lapses in company_rows(today):
        state = _state(lapses, today, last)
        if state:
            lines.append((record, holder, number, owner, _iso(lapses),
                          state, "Company"))  # fmt: skip
    awarded = Bid.objects.filter(status=BidStatus.AWARDED.value, mode=LIVE_BID)
    shown, hidden = split_visible(user, list(awarded.order_by("due_utc", "bid_no")))
    held: list[Bid] = []
    for bid in shown:
        for record, holder, number, owner, lapses in vendor_rows(bid):
            state = _state(lapses, today, last)
            if state:
                lines.append((record, holder, number, owner,
                              _iso(lapses), state, bid.bid_no))  # fmt: skip
                held.append(bid)
    lines.sort(key=lambda r: (r[4] == UNKNOWN, r[4], r[0], r[1]))
    counts = Counter(r[5] for r in lines)
    return ReportTable(
        key="A5",
        title="Company expiring items",
        filters_text=f"Next {days} days from {today} (lapsed and undated records included)",
        headers=HEADERS,
        rows=tuple(lines),
        totals=tuple(
            (state, str(counts[state]))
            for state in ("Lapsed", "Lapses in the window", "Date Unknown")
        ),  # fmt: skip
        restricted=hidden,
        notes=(
            "Company licences, registrations, size statuses and certifications have no owner "
            "field: their owner shows Unknown.",
            "Size status has no expiry or re-check date in company settings: its date is Unknown.",
        ),
        bids=tuple(dict.fromkeys(held)),
    )


register(Report("A5", "Company expiring items", expiring_report, ("window",)))
