"""The Purchasing workbook export (design 9.2a, 9.2b "Import and export", 9.5; block B45c1).

export_workbook(bid_id, by=) writes the eight visible sheets in the 9.2a order (Purchasing,
Vendors, Quotes, Submittals, Flowdowns, Sources, Exceptions, Changes), with:
- the control block above the Purchasing table (Identification, Data handling, Instructions
  and legend, Summary (calculated) with the workflow state);
- Vendors!A2 = "Search" and Vendors!B2 = Search_Mode, a dropdown of exactly the three values;
- the hidden identification sheet _bidsuite (kind, bid_ref = bid_id, workbook version: the
  re-upload takes bid_id from it, 9.2b) and the hidden Agent Baseline sheet (one row per
  editable field: sheet, record ID, field, baseline value, user-owned; 9.2a §5, §13, 9.5);
- the bid's marking banner (rawdata.banner, capitals, bold, centred) as the print header and
  footer of every sheet (CUI marking guide; B38a);
- filters on every header row, frozen ID columns, read-only columns shaded and locked; no
  merged cells, macros or external links (the writer makes none).
The workbook version goes up by one on every export (9.2a "Version increments on every
export") and the file is named <project>_<YYYY-MM-DD>_v<version>.xlsx (§15). Each editable
field's exported value is stored as its FieldBaseline unless a person already owns it.

TODO(design): 9.2a control block fields with no record in BidSuite: contract number,
delivery location, currency, estimate purpose, basis-of-estimate reference, packages done /
remaining; shown "Unknown – not recorded". Data-handling approval: no per-bid data-approval
record is stored yet (B09 DataApprovalRecord has no table), so it reads Unknown, AI blocked.
TODO(design): "Instructions and legend … Fixed text from the master template": no Purchasing
master template exists in library/ (4C); the text below is this block's.
TODO(design): 9.2a "Structured Excel tables with filters": header filters, not Excel Table
objects; row 1 of Vendors is not specified (title written). "collapsible grouped detail
fields" not built. The §14 pre-delivery checks and §15 handoff summary are not built (not in
B45's Done when; recommended B46). CUI guide: no designation block or ITAR/EAR notice
(BidSuite holds no CUI category codes, export flag or POC; as B38a).
"""

import re
import uuid
from dataclasses import dataclass

from django.db import transaction
from django.utils import timezone

from app.core.audit import audit_context
from app.core.models import User
from app.estimating.rawdata import banner
from app.exports.contracts import Sheet, WorkbookMeta
from app.exports.live import LiveBook, LiveSheet
from app.exports.xlsx import write_live_workbook
from app.purchasing import buyout, losrelease, subplan
from app.purchasing.contracts import ExceptionStatus, SearchMode, SubmittalNormalized
from app.purchasing.initialbuild import _bid, _person
from app.purchasing.models import (
    FieldBaseline,
    ItemSchedule,
    PurchasingException,
    PurchasingItem,
    PurchasingWorkbook,
    Submittal,
)
from app.purchasing.workbooksheets import NOT_RECORDED, Built, all_sheets

KIND = "purchasing-workbook"
TEMPLATE_VERSION = "1"
BASELINE_SHEET = "Agent Baseline"
BASELINE_HEADERS = ("Sheet", "Record ID", "Field", "Baseline value", "User-owned")
SOURCE = "Purchasing workbook export"
NO_DATA_APPROVAL = "Unknown – no data-approval record (AI blocked)"
INSTRUCTIONS = (
    "Edit the unshaded cells only and upload the workbook again. Shaded cells are worked "
    "out or recorded by BidSuite and are not read back. Never change an ID, add rows for "
    "new records, or edit the hidden sheets: rows are matched by header and permanent ID."
)
LEGEND = (
    "Inputs: unshaded cells. Formulas and calculated values: shaded. Researched data: "
    "Not verified until a person accepts it. Judgments: user notes. Unknown and Not "
    "verified are written in words, never as 0."
)
DONE = {SubmittalNormalized.APPROVED.value, SubmittalNormalized.CLOSED.value}


class ExportRefused(Exception):
    """No Purchasing workbook has been started for the bid, or the person is not on it."""


@dataclass(frozen=True)
class ExportedWorkbook:
    file_name: str
    data: bytes
    version: int


def file_name(project: str, day: str, version: int) -> str:
    safe = re.sub(r"[^A-Za-z0-9._-]+", "_", project).strip("_") or "project"
    return f"{safe}_{day}_v{version}.xlsx"


def _summary(bid_id: uuid.UUID) -> list[tuple[str, str]]:
    totals = buyout.estimate_totals(bid_id)
    base = next((t for t in totals if t.group == buyout.BASE), None)
    fully = sum(t.fully for t in totals)  # item counts, not money (total() is for values)
    partly = sum(t.partially for t in totals)
    unpriced = sum(t.unpriced for t in totals)
    report = buyout.variance(bid_id)
    items = PurchasingItem.objects.filter(bid_id=bid_id)
    known = "" if base is None else f"{base.known_subtotal.normalize():f}"
    complete = base is not None and base.unpriced == 0 and base.partially == 0
    return [
        ("Base-scope known costs", f"{known or '0'} ({'complete' if complete else
                                   'Known subtotal, not a complete estimate'})"),
        ("Pricing completeness", f"{fully} fully priced, {partly} partially priced, "
                                 f"{unpriced} unpriced"),
        ("Unpriced count", str(unpriced)),
        ("Buyout-versus-estimate variance", "; ".join(
            f"{v.key}: {v.flag or 'within threshold'}" for v in report.packages) or "None"),
        ("Pending submittals", str(Submittal.objects.filter(bid_id=bid_id, is_current=True)
                                   .exclude(normalized_status__in=DONE).count())),
        ("Long-lead items", str(ItemSchedule.objects.filter(bid_id=bid_id, long_lead=True)
                                .count())),
        ("HOLD count", str(items.filter(hold=True).count())),
        ("Unresolved issues", str(PurchasingException.objects.filter(bid_id=bid_id)
                                  .exclude(status=ExceptionStatus.CLOSED.value).count())),
    ]  # fmt: skip


def _control(book: PurchasingWorkbook, day: str) -> tuple[tuple[str, ...], ...]:
    bid = book.bid
    rows: list[tuple[str, ...]] = [("Identification",)]
    rows += [
        ("Project ID", bid.project_id), ("Contract number", NOT_RECORDED),
        ("Workbook version", str(book.version)), ("Revision date", day),
        ("Delivery location", NOT_RECORDED), ("Currency", NOT_RECORDED),
        ("Estimate purpose", NOT_RECORDED), ("Basis-of-estimate reference", NOT_RECORDED),
        ("Data handling",), ("Data-handling approval", NO_DATA_APPROVAL),
        ("Instructions and legend",), ("Instructions", INSTRUCTIONS), ("Legend", LEGEND),
        ("Summary (calculated)",), *_summary(bid.bid_id),
        ("Current mode", book.mode), ("Search_Mode in force", book.search_mode),
        ("Packages done and remaining", NOT_RECORDED),
        ("Subcontracting plan", subplan.control_text(bid.bid_id)),
        ("Limitations on subcontracting", losrelease.control_text(bid.bid_id)), ("",),
    ]  # fmt: skip
    return tuple(rows)


def _baseline(bid_id: uuid.UUID, built: tuple[Built, ...], version: int, by: User) -> Sheet:
    owned = {
        (b.sheet, b.record_id, b.field): b
        for b in FieldBaseline.objects.select_for_update().filter(bid_id=bid_id)
    }
    rows = []
    for part in built:
        key = part.sheet.key
        for record_id, field, value in part.baseline:
            row = owned.get((key, record_id, field))
            if row is None:
                row = FieldBaseline(bid_id=bid_id, sheet=key, record_id=record_id, field=field,
                                    value=value, version=version, created_by=by)  # fmt: skip
                row.save()
            elif not row.user_owned and (row.value != value or row.version != version):
                row.value, row.version, row.updated_by = value, version, by
                row.save()
            rows.append((key, record_id, field, row.value, "Yes" if row.user_owned else "No"))
    return Sheet(key="agent-baseline", name=BASELINE_SHEET, headers=BASELINE_HEADERS,
                 rows=tuple(rows))  # fmt: skip


def export_workbook(bid_id: uuid.UUID, *, by: str) -> ExportedWorkbook:
    """The bid's Purchasing workbook as .xlsx bytes; the version goes up by one."""
    bid = _bid(bid_id)
    user = _person(bid, by)
    with transaction.atomic(), audit_context(person=by, source=SOURCE):
        book = PurchasingWorkbook.objects.select_for_update().filter(bid=bid).first()
        if book is None:
            raise ExportRefused("Purchasing has not been started for this bid (9.1)")
        book.version += 1
        book.updated_by = user
        book.save()
        now = timezone.localtime()
        day = now.date().isoformat()
        built = all_sheets(bid.bid_id)
        hidden = _baseline(bid.bid_id, built, book.version, user)
    modes = tuple(m.value for m in SearchMode)
    parts = {b.sheet.key: b.live for b in built}
    parts["purchasing"] = LiveSheet(locked=parts["purchasing"].locked, top=_control(book, day))
    parts["vendors"] = LiveSheet(
        locked=parts["vendors"].locked,
        top=(("Vendors – search selector",), ("Search", book.search_mode), ("",)),
        top_lists={(1, 1): modes},
    )
    meta = WorkbookMeta(
        kind=KIND,
        bid_ref=str(bid.bid_id),
        bid_no=bid.bid_no,
        version=book.version,
        exported_at=now,
        exported_by=user.username,
    )
    live = LiveBook(
        sheets=parts, hidden=(hidden,), hide_lists=True, protect=True, filters=True,
        banner=banner(bid).upper(), meta=(("template_version", TEMPLATE_VERSION),
                                          ("workbook_version", str(book.version))),
    )  # fmt: skip
    data = write_live_workbook(meta, tuple(b.sheet for b in built), live)
    return ExportedWorkbook(file_name(bid.project_id, day, book.version), data, book.version)
