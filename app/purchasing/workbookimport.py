"""The Purchasing workbook re-upload with edit preservation (design 9.5, 9.2a, 9.2b "Import
and export"; block B45c2).

import_workbook(data, by=, file_name=) reads back a workbook export_workbook() wrote:
- bid_id comes from the hidden _bidsuite sheet (kind, bid_ref, workbook_version); a row ID,
  a Selected Quote ID or a package that is not a record of that bid is an import error,
  never a new record (9.2b). Any error refuses the whole file and nothing is applied.
- Only the unlocked columns of Purchasing, Vendors, Quotes, Submittals, Flowdowns and
  Exceptions are read (importfields.SPECS); Sources, Changes and the hidden sheets never.
- Each cell is diffed against its FieldBaseline (the Agent Baseline, by sheet, permanent ID
  and header). A changed cell is applied and its baseline becomes user-owned (9.5).
- A record locked by Research action Keep/Exclude or Keep this quote = Yes stays unchanged;
  its other edited cells become one "proposed update" Exception (9.2a Record control: "new
  findings become proposed updates or exceptions"). Changing the lock cell unlocks it.
- An edit of a field whose BidSuite value also changed since the export keeps both values:
  the record keeps BidSuite's, an Exception (HOLD) holds both, and the item goes to HOLD.
- Vendors!B2: one of the three Search_Mode values is stored; blank or anything else runs
  the B43 guard (one Exception, Search_Mode and research unchanged).
Every change is logged with source "Purchasing workbook upload" and the file's sha256.

TODO(design): 9.5 "conflicts with contract evidence" names no test: built as a field whose
BidSuite value differs from the baseline when the upload changes it too. "HOLD or
Conditional": an item (or a quote's item) goes to HOLD; other records get a HOLD Exception
linked to them. A file older than the latest export is refused (its cells would undo newer
values). No sheet carries an editable citation ID (source_citation is not on a sheet), so
the import half of AT-P6 covers row IDs, Selected Quote ID, package and the file's bid_id.
No upload page and no stored upload file yet (recommended: the Purchasing pages block).
"""

import hashlib
import io
import uuid
from dataclasses import dataclass, field
from typing import Any

from django.db import IntegrityError, transaction
from openpyxl import load_workbook

from app.core.audit import audit_context
from app.core.models import User
from app.estimating.models import Bid
from app.exports.contracts import ReadSheet, WorkbookUnreadable
from app.exports.xlsx import as_text, read_workbook
from app.purchasing.contracts import LinkedRecord, Responsibility, SearchMode
from app.purchasing.exceptions import link
from app.purchasing.importfields import SPECS, Field, Spec, parse
from app.purchasing.initialbuild import _bid, _person
from app.purchasing.models import (
    FieldBaseline,
    Flowdown,
    ItemRequirement,
    ItemSchedule,
    PoPackage,
    PurchasingException,
    PurchasingItem,
    PurchasingWorkbook,
    Quote,
    Submittal,
    Vendor,
)
from app.purchasing.ruleevents import DO_NOT_USE
from app.purchasing.schedule import DURATIONS, NOT_ENTERED
from app.purchasing.vendors import gate, log_exception
from app.purchasing.workbook import KIND
from app.purchasing.workbooksheets import text
from app.rules.tracked import Tracked, TrackedDate

SOURCE = "Purchasing workbook upload"
CONFLICT = "Workbook upload conflicts with a changed BidSuite value – choose the value to keep"
PROPOSED = "Proposed update to a locked record (not applied)"
OTHER_BID = "belongs to another bid or does not exist in this bid"
LOCKING = {"Keep", "Exclude"}


@dataclass(frozen=True)
class Problem:
    sheet: str
    record_id: str
    header: str
    message: str

    def __str__(self) -> str:
        where = " ".join(x for x in (self.sheet, self.record_id, self.header) if x)
        return f"{where}: {self.message}" if where else self.message


class ImportRefused(Exception):
    """The file is not this bid's current Purchasing workbook, or has import errors."""

    def __init__(self, problems: list[Problem]) -> None:
        super().__init__("; ".join(str(p) for p in problems))
        self.problems = tuple(problems)


@dataclass(frozen=True)
class Change:
    sheet: str
    record_id: str
    header: str
    old: str
    new: str


@dataclass(frozen=True)
class ImportResult:
    bid_id: uuid.UUID
    sha256: str
    applied: tuple[Change, ...]
    conflicts: tuple[str, ...]  # Issue IDs
    proposed: tuple[str, ...]  # Issue IDs
    search_mode: SearchMode | None  # None = B2 blank or invalid (guard Exception logged)


def _refuse(message: str) -> ImportRefused:
    return ImportRefused([Problem("", "", "", message)])


def _load(bid: Bid, key: str, rid: str) -> Any:
    """The row's record in this bid only, or None (mypy wants one branch per model, B43)."""
    if key == "purchasing":
        return PurchasingItem.objects.filter(bid=bid, item_id=rid).first()
    if key == "vendors":
        return Vendor.objects.filter(bid=bid, vendor_id=rid).first()
    if key == "quotes":
        return Quote.objects.filter(bid=bid, quote_id=rid).first()
    if key == "submittals":
        sid, _, rev = rid.partition(" rev ")
        return Submittal.objects.filter(bid=bid, submittal_id=sid, revision=rev).first()
    if key == "flowdowns":
        return Flowdown.objects.filter(bid=bid, flowdown_id=rid).first()
    return PurchasingException.objects.filter(bid=bid, issue_id=rid).first()


def _links(record: Any) -> list[tuple[LinkedRecord, str]]:
    """The records a conflict or proposed-update Exception is linked to."""
    if isinstance(record, PurchasingItem):
        return [(LinkedRecord.ITEM, record.item_id)]
    if isinstance(record, Vendor):
        return [(LinkedRecord.VENDOR, record.vendor_id)]
    if isinstance(record, Quote):
        return [(LinkedRecord.QUOTE, record.quote_id), (LinkedRecord.ITEM, record.item_id)]
    if isinstance(record, Submittal) and record.is_current:
        return [(LinkedRecord.SUBMITTAL, record.submittal_id)]
    if isinstance(record, Flowdown):
        return [(LinkedRecord.FLOWDOWN, record.flowdown_id)]
    return []  # an Exceptions row: exception_link has no Exception record type (9.2b)


@dataclass
class _Run:
    bid: Bid
    user: User
    version: int
    problems: list[Problem] = field(default_factory=list)
    applied: list[Change] = field(default_factory=list)
    conflicts: list[str] = field(default_factory=list)
    proposed: list[str] = field(default_factory=list)

    def sheet(self, spec: Spec, read: ReadSheet) -> None:
        at = {h: i for i, h in enumerate(read.headers)}
        missing = [h for h in spec.ids if h not in at]
        if missing:
            self.problems.append(Problem(read.name, "", missing[0], "ID column missing"))
            return
        base = {(b.record_id, b.field): b
                for b in FieldBaseline.objects.filter(bid=self.bid, sheet=spec.key)}  # fmt: skip
        seen: set[str] = set()
        for row in read.rows:
            rid = " rev ".join(row[at[h]] for h in spec.ids)
            record = _load(self.bid, spec.key, rid) if all(row[at[h]] for h in spec.ids) else None
            if record is None or rid in seen:
                why = "listed twice" if rid in seen else f"{rid or 'a blank ID'} {OTHER_BID}"
                self.problems.append(
                    Problem(
                        read.name,
                        rid,
                        spec.ids[0],
                        f"{why}; new records are added in BidSuite, never by upload",
                    )
                )
                continue
            seen.add(rid)
            cells = {h: row[at[h]] for h in spec.fields if h in at}
            with transaction.atomic():  # a savepoint: a refused save keeps the run usable
                try:
                    self._row(spec, read.name, rid, record, cells, base)
                except IntegrityError as exc:
                    self.problems.append(Problem(read.name, rid, "", f"refused: {exc}"))

    def _row(self, spec: Spec, name: str, rid: str, record: Any, cells: dict[str, str],
             base: dict[tuple[str, str], FieldBaseline]) -> None:  # fmt: skip
        sched = (ItemSchedule.objects.filter(bid=self.bid, item_id=rid).first()
                 if spec.key == "purchasing" else None)  # fmt: skip
        req = (ItemRequirement.objects.filter(bid=self.bid, item_id=rid).first()
               if spec.key == "purchasing" else None)  # fmt: skip

        def current(f: Field) -> str:
            target = sched if f.schedule else req if f.requirement else record
            return "" if target is None else text(getattr(target, f.attr))

        edits: dict[str, tuple[Field, str, str]] = {}  # header → (field, BidSuite now, upload)
        for header, upload in cells.items():
            f = spec.fields[header]
            now = current(f)
            known = base.get((rid, header))
            if upload != (now if known is None else known.value):
                edits[header] = (f, now, upload)
        if not edits:
            return
        values: dict[str, object] = {}
        for header, (f, _now, upload) in edits.items():
            try:
                values[header] = parse(f, upload)
                self._check_reference(spec.key, record, f, values[header])
            except ValueError as exc:
                self.problems.append(Problem(name, rid, header, str(exc)))
        if len(values) < len(edits):
            return
        lock = next((h for h, (f, _, _) in edits.items() if f.lock), None)
        if self._locked(record) and (lock is None or self._locks(edits[lock][0], values[lock])):
            others = {h: e for h, e in edits.items() if not e[0].lock}
            self._exception(spec.key, record, PROPOSED, others, hold=False, into=self.proposed)
            edits = {h: e for h, e in edits.items() if e[0].lock}
        clash = {
            h: e
            for h, e in edits.items()
            if (k := base.get((rid, h))) is not None and e[1] not in (k.value, e[2])
        }
        if clash:
            self._exception(spec.key, record, CONFLICT, clash, hold=True, into=self.conflicts)
        for header, (f, now, upload) in edits.items():
            if header in clash:
                continue
            if f.schedule:
                sched = sched or self._schedule(rid)
            if f.requirement:
                req = req or ItemRequirement(bid=self.bid, item_id=rid, created_by=self.user)
            setattr(sched if f.schedule else req if f.requirement else record, f.attr,
                    values[header])  # fmt: skip
            self._own(spec.key, rid, header, upload, base.get((rid, header)))
            self.applied.append(Change(name, rid, header, now, upload))
        if (
            spec.key == "purchasing"
            and record.responsibility == Responsibility.SUBCONTRACTOR
            and not record.package_id
        ):
            self.problems.append(
                Problem(
                    name,
                    rid,
                    "PO or subcontract package",
                    "a Subcontractor item needs its package (9.2b)",
                )
            )
        for row in (record, sched, req):
            if row is not None:
                row.updated_by = self.user
                row.save()

    def _check_reference(self, key: str, record: Any, f: Field, value: object) -> None:
        if not value or f.attr not in ("selected_quote_id", "package_id"):
            return
        if f.attr == "package_id":
            if not PoPackage.objects.filter(bid=self.bid, package_id=value).exists():
                raise ValueError(f"{value} {OTHER_BID}")
            return
        quote = Quote.objects.filter(bid=self.bid, quote_id=value, item_id=record.item_id).first()
        if quote is None:
            raise ValueError(f"{value} {OTHER_BID} (or is not a quote of {record.item_id})")
        if not quote.is_current or quote.slot_not_applicable_reason:
            raise ValueError(f"{value} is not a Current quote of {record.item_id}")
        vendor = Vendor.objects.filter(bid=self.bid, vendor_id=quote.vendor_id).first()
        if vendor is not None and vendor.use_flag == DO_NOT_USE:
            raise ValueError(f"{value} is from a Do not use vendor")

    @staticmethod
    def _locked(record: Any) -> bool:
        if isinstance(record, Quote):
            return record.keep_lock
        return isinstance(record, PurchasingItem) and record.research_action in LOCKING

    @staticmethod
    def _locks(f: Field, value: object) -> bool:
        return value is True if f.kind == "bool" else value in LOCKING

    def _schedule(self, item_id: str) -> ItemSchedule:
        row = ItemSchedule(bid=self.bid, item_id=item_id, created_by=self.user)
        row.need_by = TrackedDate.unknown(NOT_ENTERED)  # type: ignore[assignment]
        for name in DURATIONS:
            setattr(row, name, Tracked.unknown(NOT_ENTERED))
        return row

    def _own(self, key: str, rid: str, header: str, value: str, row: FieldBaseline | None) -> None:
        if row is None:
            row = FieldBaseline(bid=self.bid, sheet=key, record_id=rid, field=header,
                                version=self.version, created_by=self.user)  # fmt: skip
        row.value, row.user_owned, row.updated_by = value, True, self.user
        row.save()

    def _exception(self, key: str, record: Any, title: str,
                   cells: dict[str, tuple[Field, str, str]], *, hold: bool,
                   into: list[str]) -> None:  # fmt: skip
        if not cells:
            return
        evidence = "; ".join(f"{h}: upload {u!r}, BidSuite {n!r}" for h, (_, n, u) in cells.items())
        exc = log_exception(
            self.bid,
            self.user,
            title,
            evidence=evidence,
            hold=hold,
            consequence="Both values kept; the record keeps BidSuite's value",
            action_needed="Choose the value to keep",
            owner=str(self.user.pk),
        )
        for record_type, record_id in _links(record):
            link(exc, record_type, record_id, self.user)
        if hold:
            item_id = getattr(record, "item_id", None) if key in ("purchasing", "quotes") else None
            item = PurchasingItem.objects.filter(bid=self.bid, item_id=item_id).first()
            if item is not None and not item.hold:
                item.hold, item.updated_by = True, self.user
                item.save()
                if isinstance(record, PurchasingItem):
                    record.hold = True
        into.append(exc.issue_id)


def _search_cell(data: bytes) -> str:
    book = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    try:
        if "Vendors" not in book.sheetnames:
            return ""
        return as_text(book["Vendors"]["B2"].value)
    finally:
        book.close()


def _search(run: _Run, raw: str) -> SearchMode | None:
    book = PurchasingWorkbook.objects.get(bid=run.bid)
    mode = gate(run.bid, run.user, raw)  # blank or invalid: one Exception, nothing changed
    if mode is not None and book.search_mode != mode.value:
        run.applied.append(Change("Vendors", "B2", "Search_Mode", book.search_mode, mode.value))
        book.search_mode, book.updated_by = mode.value, run.user
        book.save()
    return mode


def import_workbook(
    data: bytes, *, by: str, file_name: str, bid_id: uuid.UUID | None = None
) -> ImportResult:
    """Apply a re-uploaded Purchasing workbook; raises ImportRefused (nothing applied)."""
    digest = hashlib.sha256(data).hexdigest()
    try:
        book = read_workbook(data)
        raw_mode = _search_cell(data)
    except WorkbookUnreadable as exc:
        raise _refuse(str(exc)) from None
    meta = book.meta
    if meta.get("kind") != KIND:
        raise _refuse("not a Purchasing workbook (the _bidsuite sheet names another kind)")
    try:
        file_bid = uuid.UUID(meta.get("bid_ref", ""))
    except ValueError:
        raise _refuse("the _bidsuite sheet names no bid") from None
    if bid_id is not None and file_bid != bid_id:
        raise _refuse("the file belongs to another bid (9.2b): upload it on that bid")
    bid = _bid(file_bid)
    user = _person(bid, by)
    reason = f"{file_name} sha256 {digest}"
    with transaction.atomic(), audit_context(person=by, source=SOURCE, reason=reason):
        stored = PurchasingWorkbook.objects.select_for_update().filter(bid=bid).first()
        if stored is None:
            raise _refuse("Purchasing has not been started for this bid (9.1)")
        if meta.get("workbook_version") != str(stored.version):
            raise _refuse(
                f"this is workbook version {meta.get('workbook_version')}; the latest export "
                f"is version {stored.version}: upload the latest export"
            )
        run = _Run(bid, user, stored.version)
        for read in book.sheets:
            if read.key in SPECS:  # Sources, Changes and the hidden sheets are never read
                run.sheet(SPECS[read.key], read)
        if run.problems:
            raise ImportRefused(run.problems)
        mode = _search(run, raw_mode)
    return ImportResult(bid.bid_id, digest, tuple(run.applied), tuple(run.conflicts),
                        tuple(run.proposed), mode)  # fmt: skip
