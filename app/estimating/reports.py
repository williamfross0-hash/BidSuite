"""Report framework (block B62c; design 7.9b, 4.1 WeasyPrint, 5.1).

A report builds one ReportTable of text cells: every figure keeps its marker (Unknown is
never shown as zero, Not verified stays Not verified) and a total that includes an Unknown
shows the known subtotal and the Unknown count (5.1). The same table is written as Excel
(the shared app.exports.xlsx writer) and as PDF (WeasyPrint, from one HTML template), so both
files hold the same figures (AT-RP5). Reports only read data; run() writes one report_run
row and one download-log row and changes nothing else.

Management reports (A1, A3 here; A2, A4–A7 later) are for Users holding the Bid Manager
designation (4A). A bid whose information category is CUI or Export-controlled appears only
when the person running the report is on its team (creator or team member, 4A); otherwise it
adds one to "Restricted bids" and shows nothing else (AT-RP2).

TODO(design): 12.2 puts shared PDF writers in app/exports; this block may not edit app/exports,
so the PDF writer lives here. B82b2: practice bids (bid.is_practice) are "left out of
reports" (11.2a, 6.3): split_visible() drops them, so no management report lists them.

Bid-team reports (B63c: B1, B2 in BID_REPORTS) run through run_bid() for anyone who can open
the bid (7.9b "for anyone who can see the bid"), carry the bid's marking banner (4C) and are
logged the same way, with the bid in the filters.
B53c: a management report's file carries marking_of() the bids it holds (restricted bids the
person may not see are left out, so they add nothing to the banner).
TODO(design): 7.9b "any report can be sent on a schedule" but only Bid Managers schedule:
bid-team reports are not offered on the Schedules page (B62d question, kept open).
"""

import hashlib
import re
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field, replace
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal

from django.template.loader import render_to_string
from django.utils import timezone

from app.core.access import DbRoleTable
from app.core.audit import record_download
from app.core.contracts import Designation
from app.core.models import User
from app.estimating import cuidesignation
from app.estimating.grids import tracked_text
from app.estimating.models import Bid, BidCategory, BidTeamMember, ReportRun, ReportSchedule
from app.exports.contracts import Sheet, WorkbookMeta
from app.exports.live import LiveBook
from app.exports.xlsx import write_live_workbook
from app.rules.categories import RESTRICTED
from app.rules.contracts import Marker
from app.rules.tracked import Total, Tracked

CENT = Decimal("0.01")
FORMATS = {"xlsx": "Excel", "pdf": "PDF"}
CONTENT_TYPES = {
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "pdf": "application/pdf",
    "zip": "application/zip",
}
FILE_TYPES = {**FORMATS, "zip": "Zip"}  # B63d1: B8 downloads as a zip (bid reports only)


class ReportRefused(Exception):
    """The report cannot run: not permitted, unknown report or format, or a bad filter."""


@dataclass(frozen=True)
class ReportTable:
    """One report as text: rows in header order, total lines and the restricted count."""

    key: str
    title: str
    filters_text: str
    headers: tuple[str, ...]
    rows: tuple[tuple[str, ...], ...]
    totals: tuple[tuple[str, str], ...] = ()
    restricted: int = 0
    notes: tuple[str, ...] = field(default_factory=tuple)
    bids: tuple[Bid, ...] = ()  # B62d: the bids this copy holds (7.9b email attachment rule)
    marking: str = ""  # B63c: a bid report's marking banner (CUI / FCI / Export-controlled)


@dataclass(frozen=True)
class Report:
    key: str
    name: str
    build: Callable[[User, Mapping[str, str], datetime], ReportTable]
    filters: tuple[str, ...]  # filter names the page asks for


REPORTS: dict[str, Report] = {}


def register(report: Report) -> None:
    REPORTS[report.key] = report


@dataclass(frozen=True)
class BidReport:
    """A bid-team report (7.9b B1–B8): built for one bid by anyone who can open it."""

    key: str
    name: str
    build: Callable[[User, Bid, Mapping[str, str]], ReportTable]
    filters: tuple[str, ...]
    formats: tuple[str, ...] = ("xlsx", "pdf")  # B63d1: B8 is ("zip",), run by recordpack


BID_REPORTS: dict[str, BidReport] = {}


def register_bid(report: BidReport) -> None:
    BID_REPORTS[report.key] = report


def run_bid(
    user: User, bid: Bid, key: str, fmt: str, filters: Mapping[str, str]
) -> tuple[ReportRun, bytes, str]:
    """Run a bid-team report: access as the bid page (creator or team, 4A), then the file
    with the bid's marking banner; logged as report_run and download-log rows (7.9b)."""
    from app.core.access import can_open_bid
    from app.estimating.bids import DbBidTeam
    from app.estimating.rawdata import banner

    report = BID_REPORTS.get(key)
    if report is None:
        raise ReportRefused("Choose a report from the list.")
    if fmt not in FORMATS or fmt not in report.formats:
        offered = " or ".join(FILE_TYPES[f] for f in report.formats)
        raise ReportRefused(f"{report.name} downloads as {offered}.")
    if not can_open_bid(user, str(bid.created_by_id), str(bid.bid_id), DbBidTeam()):
        raise ReportRefused("Bid reports are for people who can open the bid.")
    now = timezone.now()
    built = report.build(user, bid, filters)
    table = replace(built, marking=banner(bid), bids=(bid,))
    data = to_xlsx(table, user, now) if fmt == "xlsx" else to_pdf(table, now)
    digest = hashlib.sha256(data).hexdigest()
    used = {"bid": str(bid.bid_id), **{k: filters.get(k, "") for k in report.filters}}
    row = ReportRun.objects.create(
        report=key, format=fmt, filters=used, user=user, at=now, file_sha256=digest
    )
    record_download(
        user.pk,
        f"report:{key}:{row.run_id}",
        allowed=True,
        detail={"format": fmt, "filters": used, "sha256": digest},
    )
    return row, data, f"{key}_{bid.bid_no}_{now:%Y%m%d_%H%M}.{fmt}"


def marking_of(bids: Iterable[Bid]) -> str:
    """B53c: a report across several bids carries one banner covering every bid it holds: the
    union of their banner categories, in the 4C order (CUI marking guide: the banner covers all
    CUI in the file). "" when no bid needs a banner."""
    from app.estimating.rawdata import BANNER_CATEGORIES

    held = {c for bid in bids for c in BidCategory.objects.filter(bid=bid).values_list(
        "category", flat=True)}  # fmt: skip
    return " / ".join(c for c in BANNER_CATEGORIES if c in held)


def is_bid_manager(user: User) -> bool:
    return DbRoleTable().holds(str(user.pk), Designation.BID_MANAGER.value)


def on_team(user: User, bid: Bid) -> bool:
    """4A: the person created the bid or is on its team."""
    return bid.created_by_id == user.pk or BidTeamMember.objects.filter(bid=bid, user=user).exists()


def restricted(bid: Bid) -> bool:
    cats = BidCategory.objects.filter(bid=bid).values_list("category", flat=True)
    return any(c in {r.value for r in RESTRICTED} for c in cats)


def split_visible(user: User, bids: list[Bid]) -> tuple[list[Bid], int]:
    """7.9b: the bids the person may see in a management report, and how many are
    restricted (CUI or Export-controlled, person not on the team). Practice bids are left
    out and counted nowhere (11.2a, B82b2)."""
    shown, hidden = [], 0
    for bid in bids:
        if bid.is_practice:
            continue
        if restricted(bid) and not on_team(user, bid):
            hidden += 1
        else:
            shown.append(bid)
    return shown, hidden


def money_text(t: Tracked) -> str:
    """A money cell rounded half-up to the cent (5.1), marker kept; never 0 for Unknown."""
    if t.value is None:
        return tracked_text(t)
    text = f"{t.to_cents().value:.2f}"
    if t.marker in (Marker.NOT_VERIFIED, Marker.KNOWN_ZERO):
        return f"{text} ({t.marker.value})"
    return text


def total_text(t: Total) -> str:
    """5.1 / AT-RP3: the known subtotal and the Unknown count; Not verified kept."""
    if t.component_count == 0:
        return "Unknown – nothing to total"
    if t.complete:
        return money_text(t.as_tracked())
    known = t.known_subtotal.quantize(CENT, ROUND_HALF_UP)
    text = f"Unknown – {known} known + {t.unknown_count} Unknown"
    if t.not_verified_count:
        text += f" ({t.not_verified_count} Not verified)"
    return text


def _sheets(table: ReportTable) -> tuple[Sheet, ...]:
    summary = [("Marking", table.marking)] if table.marking else []
    if table.marking and len(table.bids) == 1:  # B107: one bid's designation indicator (4C)
        summary += cuidesignation.lines(table.bids[0])
    summary += [*table.totals, ("Restricted bids", str(table.restricted))]
    summary += [("Filters", table.filters_text), *(("Note", n) for n in table.notes)]
    return (
        Sheet(table.key, re.sub(r"[\\/*?:\[\]]", "-", table.title)[:31], table.headers, table.rows),
        Sheet(f"{table.key}-totals", "Totals", ("Line", "Value"), tuple(summary)),
    )


def to_xlsx(table: ReportTable, user: User, at: datetime) -> bytes:
    """B49c: a bid report's marking banner, in bold capitals, is the centred print header and
    footer of every sheet (CUI marking guide: top and bottom of every page)."""
    meta = WorkbookMeta(f"report-{table.key}", "", "", None, at, user.get_username())
    return write_live_workbook(meta, _sheets(table), LiveBook(banner=table.marking.upper()))


def html(table: ReportTable, at: datetime) -> str:
    """The HTML the PDF is made from (print layout, 11.2a)."""
    context = {"t": table, "at": timezone.localtime(at).strftime("%d %b %Y %H:%M %Z")}
    return render_to_string("estimating/report_pdf.html", context)


def to_pdf(table: ReportTable, at: datetime) -> bytes:
    from weasyprint import HTML  # type: ignore[import-untyped]  # loaded for PDFs (needs Pango)

    pdf: bytes = HTML(string=html(table, at)).write_pdf()
    return pdf


def build(user: User, key: str, filters: Mapping[str, str], now: datetime) -> ReportTable:
    report = REPORTS.get(key)
    if report is None:
        raise ReportRefused("Choose a report from the list.")
    if not is_bid_manager(user):
        raise ReportRefused("Management reports are for Users holding the Bid Manager designation.")
    return report.build(user, filters, now)


def run(
    user: User, key: str, fmt: str, filters: Mapping[str, str], now: datetime | None = None
) -> tuple[ReportRun, bytes, str]:
    """Run one report: the file bytes, its name, and the logged report_run row (7.9b)."""
    row, data, name, _ = run_table(user, key, fmt, filters, now)
    return row, data, name


def run_table(
    user: User,
    key: str,
    fmt: str,
    filters: Mapping[str, str],
    now: datetime | None = None,
    schedule: ReportSchedule | None = None,
) -> tuple[ReportRun, bytes, str, ReportTable]:
    """run(), also returning the table; a scheduled copy (B62d) is logged with its schedule."""
    if fmt not in FORMATS:
        raise ReportRefused("Choose Excel or PDF.")
    now = now or timezone.now()
    table = build(user, key, filters, now)
    if not table.marking:
        table = replace(table, marking=marking_of(table.bids))
    data = to_xlsx(table, user, now) if fmt == "xlsx" else to_pdf(table, now)
    digest = hashlib.sha256(data).hexdigest()
    used = {k: filters.get(k, "") for k in REPORTS[key].filters}
    row = ReportRun.objects.create(
        report=key,
        format=fmt,
        filters=used,
        user=user,
        at=now,
        file_sha256=digest,
        schedule=schedule,
    )
    record_download(
        user.pk,
        f"report:{key}:{row.run_id}",
        allowed=True,
        detail={"format": fmt, "filters": used, "sha256": digest},
    )
    return row, data, f"{key}_{now:%Y%m%d_%H%M}.{fmt}", table
