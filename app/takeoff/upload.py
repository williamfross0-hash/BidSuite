"""Upload takeoff workbook: file checks, row checks, recalculation (design 8.7 "Upload and
validation" steps 1 to 4; block B39a).

validate(bid, file_id, confirm_bid=False) checks one current .xlsx of the bid's Documents and
gives an UploadReport: every problem with its sheet, row and column, and every Takeoff Detail
row parsed and recalculated. Nothing is saved; accepting the import (the review screen, Item
IDs for new rows, the change log, a fresh download) is B40's.

1. File checks: the file came through the bid's Documents upload, so it was malware-scanned
   (4C, app.core.files.store_upload). It must be a BidSuite takeoff workbook (_bidsuite kind
   "takeoff-workbook" with a template version). A workbook naming another bid, or no bid (the
   Master Library blank), is refused unless the user confirms the import into this bid; such
   a cross-bid import treats every row as new (8.7 note, AT-T24). Columns are found by header
   name, never by position, whatever the template version.
2. Row checks: required fields; Method, Unit and Confidence from the lists; numbers are
   numbers; a Scaled line cites a register sheet whose scale check passed (8.1 step 4); a
   missing quantity must read "Unknown" with an RFI of the bid, never blank or 0 (5.1); a
   linked RFI must be an RFI of the bid; an Item ID must be a line of the bid (unless
   cross-bid) and appear once; Quantity with Waste and Rounded Purchase Quantity must still
   hold BidSuite's formulas.
3. Recalculation: S and V are worked out from the input cells with the same Tracked
   arithmetic as the program (detail.quantity_with_waste / purchase_quantity); every cached
   value in the file is ignored.
4. Errors block the import; warnings (a Low-confidence line, an older template) do not. The
   error report and the highlighted copy are uploadreport's.

TODO(design): 8.7 "runs in the background worker": no block runs Django Tasks yet, so the
checks run while the page waits.
TODO(design): AT-T4 "an overwritten formula ... is caught": built as an error (the value
would be ignored anyway, 8.7 step 3); 8.7 does not say error or warning.
TODO(design): 8.7 "a missing quantity must read Unknown ..., never blank or 0": a 0 is an
error unless the row is unchanged since the download (a Known zero line is written as 0,
B38a), found by the row fingerprint in _bidsuite.
TODO(design): 8.7 names no row check for Package against the package list or for Cost Code:
Package is required, both are free text here (the dropdowns guide the user).

B64c (8.4a.3 rule 7, AT-T9): the easy-to-miss answer rows on the QA Checks sheet (below the
check rows, found by their header row, columns by header name) are checked cell by cell
like other rows. A row with a blank Answer is Unknown and is skipped. Otherwise: Code a
takeoff checklist category, Package a package of the bid, Answer one of the five 8.4a.3
answers (ReReview is BidSuite's and may only stay as written), one row per package x code,
and the evidence: Taken off = Item IDs of the bid's lines, Not shown = the sheets reviewed,
Out of scope / Not applicable = a reason, RFI raised = an RFI of the bid. They are given in
UploadReport.answers; B40's accept records the ones that differ from BidSuite's
(app.takeoff.importreview).
TODO(design): Checked By and Date in an uploaded row are not read: the person who accepts
the import and the time of the accept are recorded (8.4a.4 checked_by is a person).
TODO(design): a Taken off answer may only cite Item IDs that exist before the import (new
rows get their Item IDs on accept, 8.7).
"""

import hashlib
import io
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Any

from openpyxl import load_workbook
from openpyxl.utils import get_column_letter

from app.core.files import files_root
from app.core.models import BidFile
from app.estimating.models import Bid, Rfi
from app.estimating.workbook import workbook_files
from app.exports.contracts import WorkbookUnreadable
from app.exports.xlsx import as_text, read_workbook
from app.rules.contracts import Marker
from app.rules.tracked import Tracked
from app.takeoff import checklist, intake, register
from app.takeoff.detail import purchase_quantity, quantity_with_waste
from app.takeoff.models import CONFIDENCE, METHODS, UNITS, DetailLine, EasyAnswer, Sheet
from app.takeoff.workbook import (
    DETAIL,
    DETAIL_HEADERS,
    KIND,
    S_FORMULA,
    TEMPLATE_VERSION,
    TEXTS,
    V_FORMULA,
    S,
    V,
    Z,
    fingerprint,
)
from app.takeoff.workbooksheets import EASY_HEADERS, evidence

QA_SHEET = "QA Checks"
EVIDENCE = EASY_HEADERS[4]

ERROR = "Error"
WARNING = "Warning"
REQUIRED = ("Package", "Description", "Measurement Method", "Raw Quantity", "Unit", "Confidence")
LISTS = {"Measurement Method": METHODS, "Unit": UNITS, "Confidence": CONFIDENCE}
NUMBERS = ("Raw Quantity", "Waste %", "Units per Purchase Unit")
FORMULAS = {"Quantity with Waste": S_FORMULA, "Rounded Purchase Quantity": V_FORMULA}
COLUMN = dict(zip(DETAIL_HEADERS, TEXTS, strict=True))


@dataclass(frozen=True)
class Problem:
    """One finding; row and column count from 1 (0 = the whole file)."""

    severity: str
    message: str
    sheet: str = ""
    row: int = 0
    column: int = 0

    @property
    def cell(self) -> str:
        return f"{get_column_letter(self.column)}{self.row}" if self.row and self.column else ""


@dataclass
class UploadRow:
    """One Takeoff Detail row as read and recalculated (cached values ignored)."""

    row: int
    item_id: str
    texts: dict[str, str]
    raw_quantity: Tracked
    waste: Tracked
    units_per_purchase: Tracked
    quantity_with_waste: Tracked
    purchase_quantity: Tracked
    unchanged: bool


@dataclass(frozen=True)
class UploadAnswer:
    """One easy-to-miss answer row as read (B64c); unchanged = as BidSuite holds it."""

    row: int
    code: str
    package: str
    answer: str
    evidence: str
    unchanged: bool


@dataclass
class UploadReport:
    file_id: int
    file_name: str
    sha256: str
    cross_bid: bool = False
    named_bid: str = ""
    problems: list[Problem] = field(default_factory=list)
    rows: list[UploadRow] = field(default_factory=list)
    answers: list[UploadAnswer] = field(default_factory=list)

    def errors(self) -> list[Problem]:
        return [p for p in self.problems if p.severity == ERROR]

    def warnings(self) -> list[Problem]:
        return [p for p in self.problems if p.severity == WARNING]

    @property
    def ok(self) -> bool:
        return not self.errors()


def file_bytes(bid: Bid, file_id: int) -> tuple[BidFile, bytes]:
    """A current .xlsx of the bid's Documents, checked against its recorded hash."""
    row = next((f for f in workbook_files(bid) if f.file_id == file_id), None)
    if row is None:
        raise ValueError("not a current .xlsx file of this bid's Documents")
    root = files_root().resolve()
    path = (root / row.path).resolve()
    if root not in path.parents:
        raise ValueError("the stored file is outside the file store")
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != row.sha256:
        raise ValueError("the stored file does not match its recorded hash")
    return row, data


def _tracked(text: str) -> Tracked | None:
    """A number, "Unknown" or "Not applicable: <reason>" as written by B38a; None = not one."""
    if text.lower() == "unknown":
        return Tracked.unknown("Unknown in the uploaded workbook")
    if text.lower().startswith("not applicable"):
        reason = text.partition(":")[2].strip()
        return Tracked.not_applicable(reason) if reason else None
    try:
        value = Decimal(text)
    except InvalidOperation:
        return None
    return Tracked(value, Marker.NONE, source_ref="workbook upload") if value.is_finite() else None


class _Checker:
    def __init__(self, bid: Bid, report: UploadReport, meta: dict[str, str], sheet: str) -> None:
        self.bid, self.report, self.meta, self.sheet = bid, report, meta, sheet
        self.lines = set(DetailLine.objects.filter(bid=bid).values_list("item_id", flat=True))
        self.rfis = set(Rfi.objects.filter(bid=bid).values_list("rfi_id", flat=True))
        self.sheets = {
            key: s
            for s in Sheet.objects.filter(bid=bid, replaced_by__isnull=True)
            for key in (s.sheet_number, s.label)
            if key
        }
        self.seen: dict[str, int] = {}

    def add(self, severity: str, message: str, row: int = 0, column: int = 0) -> None:
        self.report.problems.append(Problem(severity, message, self.sheet, row, column))

    def row(self, r: int, cells: dict[str, tuple[int, str]]) -> None:
        def text(header: str) -> str:
            return cells.get(header, (0, ""))[1]

        def err(header: str, message: str) -> None:
            self.add(ERROR, message, r, cells.get(header, (0, ""))[0])

        for header in REQUIRED:
            if not text(header):
                err(header, f"{header} is required" + (
                    ': a quantity that cannot be found is entered as "Unknown" with an RFI'
                    if header == "Raw Quantity" else ""))  # fmt: skip
        for header, allowed in LISTS.items():
            if text(header) and text(header) not in allowed:
                err(header, f"{header} must be one of: {', '.join(allowed)}")
        values: dict[str, Tracked] = {}
        for header in NUMBERS:
            t = _tracked(text(header)) if text(header) else Tracked.unknown(f"{header} blank")
            if t is None:
                err(header, f'{header} must be a number, "Unknown" or "Not applicable: <reason>"')
            values[header] = t or Tracked.unknown(f"{header} unreadable")
        item_id = text("Item ID")
        row_text = tuple("" if i in (S, V) else text(h) for i, h in enumerate(DETAIL_HEADERS))
        unchanged = bool(item_id) and self.meta.get(f"row:{item_id}") == fingerprint(row_text)
        raw, rfi = values["Raw Quantity"], text("Linked RFI ID")
        if raw.marker is Marker.UNKNOWN and text("Raw Quantity") and not rfi:
            err("Linked RFI ID", "an Unknown quantity needs the RFI reference in Linked RFI ID")
        if raw.value == 0 and not unchanged:
            err("Raw Quantity", 'a quantity of 0 is refused: enter "Unknown" with an RFI')
        if rfi and rfi not in self.rfis:
            err("Linked RFI ID", f"{rfi} is not an RFI of this bid (T8)")
        if item_id:
            if item_id in self.seen:
                err("Item ID", f"duplicate Item ID {item_id} (also on row {self.seen[item_id]})")
            self.seen.setdefault(item_id, r)
            if not self.report.cross_bid and item_id not in self.lines:
                err("Item ID", f"{item_id} is not a Takeoff Detail line of this bid; leave "
                               "Item ID blank for a new row")  # fmt: skip
        if text("Measurement Method") == "Scaled":
            sheet = self.sheets.get(text("Sheet"))
            reason = "no such sheet on the Sheet Register" if sheet is None else (
                register.lock_reason(sheet))  # fmt: skip
            if reason:
                err("Sheet", f"a Scaled line needs a sheet whose scale check passed: {reason}")
        for header, formula in FORMULAS.items():
            if header in cells and cells[header][1] != formula.format(r=r):
                err(header, f"{header} must keep BidSuite's formula; the formula was overwritten")
        if text("Confidence") == "Low":
            self.add(WARNING, "Low-confidence line", r, cells["Confidence"][0])
        line = DetailLine(bid=self.bid)
        setattr(line, "raw_quantity", raw)  # noqa: B010
        setattr(line, "waste", values["Waste %"])  # noqa: B010
        setattr(line, "units_per_purchase", values["Units per Purchase Unit"])  # noqa: B010
        texts = {COLUMN[h]: text(h) for h in DETAIL_HEADERS
                 if COLUMN[h] and h not in NUMBERS and h != "Item ID"}  # fmt: skip
        self.report.rows.append(UploadRow(
            row=r, item_id=item_id, texts=texts, raw_quantity=raw, waste=values["Waste %"],
            units_per_purchase=values["Units per Purchase Unit"],
            quantity_with_waste=quantity_with_waste(line),
            purchase_quantity=purchase_quantity(line), unchanged=unchanged,
        ))  # fmt: skip


def _file_checks(bid: Bid, report: UploadReport, meta: dict[str, str], confirm: bool) -> bool:
    if meta.get("kind") != KIND or not meta.get("template_version"):
        report.problems.append(
            Problem(
                ERROR,
                "not a takeoff workbook made from the BidSuite "
                "template (download it from the bid's Takeoff page)",
            )
        )
        return False  # fmt: skip
    if meta.get("bid_ref") != str(bid.bid_id):
        report.cross_bid = True
        report.named_bid = meta.get("bid_no") or "no bid (blank workbook)"
        if not confirm:
            report.problems.append(
                Problem(
                    ERROR,
                    f"this workbook names {report.named_bid}, "
                    "not this bid: confirm the import into this bid",
                )
            )
            return False  # fmt: skip
        report.problems.append(Problem(WARNING, f"cross-bid import from {report.named_bid}: "
                                       "every row is treated as new"))  # fmt: skip
    if meta["template_version"] != TEMPLATE_VERSION:
        report.problems.append(Problem(WARNING, f"template version {meta['template_version']}: "
                                       "columns are matched by header"))  # fmt: skip
    return True


def _detail_rows(data: bytes, title: str) -> tuple[list[str], list[tuple[int, list[Any]]]]:
    book = load_workbook(io.BytesIO(data), read_only=True, data_only=False)
    try:
        rows = book[title].iter_rows(values_only=True)
        headers = [as_text(v) for v in next(rows, ())]
        return headers, [(r, list(v)) for r, v in enumerate(rows, start=2)]
    finally:
        book.close()


def split_ids(text: str) -> list[str]:
    return [p.strip() for p in text.replace(",", ";").split(";") if p.strip()]


def _answer_rows(data: bytes, title: str) -> list[tuple[int, dict[str, tuple[int, str]]]]:
    """The QA Checks answer rows below their header row, columns by header name."""
    book = load_workbook(io.BytesIO(data), read_only=True, data_only=False)
    try:
        if title not in book.sheetnames:
            return []
        found, where = [], dict[str, int]()
        for r, values in enumerate(book[title].iter_rows(values_only=True), start=1):
            texts = [as_text(v) for v in values]
            if not where:
                if set(EASY_HEADERS[:5]) <= set(texts):
                    where = {h: i for i, h in enumerate(texts) if h in EASY_HEADERS}
                continue
            cells = {h: (i + 1, texts[i] if i < len(texts) else "") for h, i in where.items()}
            if any(cells[h][1] for h in ("Code", "Package", "Answer", EVIDENCE) if h in cells):
                found.append((r, cells))
        return found
    finally:
        book.close()


def _check_answers(bid: Bid, report: UploadReport, rows: list[Any], title: str) -> None:
    codes = {c.code for c in checklist.categories()}
    packages = {p.prefix for p in intake.packages(bid)}
    lines = set(DetailLine.objects.filter(bid=bid).values_list("item_id", flat=True))
    rfis = set(Rfi.objects.filter(bid=bid).values_list("rfi_id", flat=True))
    held = {(a.package, a.category_id): a for a in EasyAnswer.objects.filter(bid=bid)}
    seen: dict[tuple[str, str], int] = {}
    for r, cells in rows:

        def text(header: str, cells: Any = cells) -> str:
            return str(cells.get(header, (0, ""))[1])

        def err(header: str, message: str, r: int = r, cells: Any = cells) -> None:
            column = cells.get(header, (0, ""))[0]
            report.problems.append(Problem(ERROR, message, title, r, column))

        code, package, value, proof = text("Code"), text("Package"), text("Answer"), text(EVIDENCE)
        if not value:
            continue  # a blank answer is Unknown (8.4a.3 rule 3): nothing to check or record
        if code not in codes:
            err("Code", f"Code must be a takeoff checklist category ({', '.join(sorted(codes))})")
        if package not in packages:
            err("Package", f"{package or 'a blank Package'} is not a package of this bid")
        if (package, code) in seen:
            err("Code", f"{package} {code} is also on row {seen[(package, code)]}")
        seen.setdefault((package, code), r)
        old = held.get((package, code))
        same = old is not None and old.answer == value and evidence(old) == proof
        if value == checklist.RE_REVIEW and not same:
            err("Answer", "Re-review is set by BidSuite after a revision: choose an answer")
        elif value and value not in checklist.ANSWERS and value != checklist.RE_REVIEW:
            err("Answer", f"Answer must be one of: {', '.join(checklist.ANSWERS)}")
        elif value in ("OutOfScope", "NotApplicable", "NotShown") and not proof:
            need = "the sheets reviewed" if value == "NotShown" else "a reason"
            err(EVIDENCE, f"{value}: {need} is required in {EVIDENCE}")
        elif value == "TakenOff":
            ids = split_ids(proof)
            if not ids:
                err(EVIDENCE, f"TakenOff: list at least one Item ID in {EVIDENCE}")
            elif bad := [i for i in ids if i not in lines]:
                err(EVIDENCE, f"not a takeoff line of this bid: {', '.join(bad)}")
        elif value == "RFIRaised" and proof not in rfis:
            err(EVIDENCE, f"RFIRaised: {proof or 'a blank RFI ID'} is not an RFI of this bid (T8)")
        # TODO(design): a blank Answer is Unknown; it never clears a recorded answer.
        report.answers.append(UploadAnswer(r, code, package, value, proof, same))


def validate(bid: Bid, file_id: int, *, confirm_bid: bool = False) -> UploadReport:
    """Steps 1 to 3 of 8.7 upload and validation for one uploaded file; saves nothing."""
    row, data = file_bytes(bid, file_id)
    report = UploadReport(file_id, row.name, row.sha256)
    try:
        book = read_workbook(data)
    except WorkbookUnreadable as e:
        report.problems.append(Problem(ERROR, str(e)))
        return report
    meta = dict(book.meta)
    if not _file_checks(bid, report, meta, confirm_bid):
        return report
    title = next((s.name for s in book.sheets if s.key == "takeoff-detail"), DETAIL)
    headers, rows = _detail_rows(data, title)
    where = {h: i for i, h in enumerate(headers) if h}
    missing = [h for h in DETAIL_HEADERS if h not in where and h != DETAIL_HEADERS[Z]]
    if missing:
        report.problems.append(Problem(ERROR, f"{title}: missing columns {', '.join(missing)}",
                                       title, 1))  # fmt: skip
        return report
    checker = _Checker(bid, report, meta, title)
    for r, values in rows:
        cells = {h: (i + 1, as_text(values[i]) if i < len(values) else "")
                 for h, i in where.items() if h in COLUMN}  # fmt: skip
        if any(v for h, (_, v) in cells.items() if h not in FORMULAS and h != "Re-measure"):
            checker.row(r, cells)
    qa_title = next((s.name for s in book.sheets if s.key == "qa-checks"), QA_SHEET)
    _check_answers(bid, report, _answer_rows(data, qa_title), qa_title)
    return report
