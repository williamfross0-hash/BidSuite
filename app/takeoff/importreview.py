"""Accept a takeoff workbook upload (design 8.7 "Review before anything changes" and "After
import"; block B40).

compare(bid, file_id) builds the review from B39a's validate() and its UploadReport.rows:
rows added (no Item ID, or every row of a cross-bid import), changed (old and new value per
field), unchanged, edit conflicts (the line was also changed in the program after the
download: its current fingerprint differs from the one _bidsuite recorded at download), and
rows missing from the upload (in the downloaded workbook, not in the upload).

accept(...) refuses until every missing row has Keep or Mark superseded and every conflict
has Keep program or Use upload; nothing is overwritten silently and nothing is deleted. In
one transaction it issues permanent Item IDs for new rows (detail.save_line; LineEntry
"Workbook upload"), applies the changed fields (detail.change_line), marks superseded rows
(SupersededLine) and records the WorkbookImport. Every write runs inside audit_context(source
"Workbook upload", person = the user, reason = file name and SHA-256), so each change-log row
carries the source, the user and the file hash. A cross-bid import keeps the original Item
ID in the line's source reference (LineEntry source document; 8.7 note, AT-T24).

TODO(design): 8.7 "rows missing from the upload": built as lines that were in the downloaded
workbook (a row fingerprint in _bidsuite) and are absent; a line added in the program after
the download is not missing. A row the same as at download is unchanged even when the
program changed the line since (the program's value stands).
TODO(design): Parent Item ID is not changed by an upload (change_line keeps it); a cross-bid
row's parent names the other system's Item ID, so it is kept in the source reason only.
TODO(design): 8.7 names no effect of "Mark superseded" on QA or totals: superseded lines are
left out of the next download only (workbook._lines); QA, the Takeoff page and estimate
quantities still count them (recommended: a follow-up that filters them everywhere).
TODO(design): a changed Sheet cell updates the line's Sheet text, not its register link.
B64c: the easy-to-miss answers typed on the QA Checks sheet (UploadReport.answers) that differ
from BidSuite's are recorded on accept through checklist.answer, by the accepting person,
after the new rows have their Item IDs (TODO(design): 8.4a.3 rule 7 says only "validated on
upload like other rows"; recording them on accept is 8.7's "Accepting the import" reading).
B109g (Linux port): a download records each answer's fingerprint in _bidsuite; an uploaded
answer that differs from BidSuite's, where BidSuite's answer was set or changed after the
download, is an answer conflict: both are shown and the user picks Keep program or Use upload
(decision key "answer:<package>:<code>"), as 8.7 asks for lines ("nothing is overwritten
silently"). A workbook downloaded before B109g carries no fingerprints and has no conflicts.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field

from django.db import transaction

from app.core.audit import audit_context
from app.core.models import User
from app.estimating.models import Bid
from app.exports.xlsx import read_workbook
from app.rules.tracked import Tracked
from app.takeoff import checklist
from app.takeoff.detail import TRACKED_COLUMNS, LineRefused, change_line, save_line
from app.takeoff.lineedit import supersede_item
from app.takeoff.models import (
    DetailLine,
    EasyAnswer,
    LineEntry,
    Sheet,
    SupersededLine,
    WorkbookImport,
)
from app.takeoff.upload import (
    UploadAnswer,
    UploadReport,
    UploadRow,
    file_bytes,
    split_ids,
    validate,
)
from app.takeoff.workbook import DETAIL_HEADERS, TEXTS, _detail, tracked_cell
from app.takeoff.workbooksheets import ANSWER_PRINTS, answer_key, answer_print, evidence

SOURCE = "Workbook upload"
KEEP, SUPERSEDE = "Keep", "Mark superseded"
PROGRAM, UPLOAD = "Keep program", "Use upload"
LABEL = {name: header for header, name in zip(DETAIL_HEADERS, TEXTS, strict=True) if name}
FIXED = ("item_id", "parent_item_id")  # never changed by an upload
COMPARED = tuple(name for name in LABEL if name not in FIXED)
NAMED = ("package", "description", "method", "unit", "confidence")  # save_line arguments


class ImportRefused(ValueError):
    """The upload cannot be accepted; the message says why."""


@dataclass(frozen=True)
class FieldChange:
    field: str
    label: str
    old: str
    new: str


@dataclass
class Compared:
    row: UploadRow
    line: DetailLine
    changes: list[FieldChange]


@dataclass(frozen=True)
class AnswerConflict:
    uploaded: UploadAnswer
    held: EasyAnswer
    held_evidence: str

    @property
    def key(self) -> str:
        return answer_key(self.uploaded.package, self.uploaded.code)


@dataclass
class Review:
    report: UploadReport
    added: list[UploadRow] = field(default_factory=list)
    changed: list[Compared] = field(default_factory=list)
    unchanged: list[UploadRow] = field(default_factory=list)
    conflicts: list[Compared] = field(default_factory=list)
    missing: list[DetailLine] = field(default_factory=list)
    answer_conflicts: list[AnswerConflict] = field(default_factory=list)
    accepted: WorkbookImport | None = None


def _shown(value: object) -> str:
    return tracked_cell(value)[0] if isinstance(value, Tracked) else str(value or "")


def _uploaded(row: UploadRow, name: str) -> object:
    return getattr(row, name) if name in TRACKED_COLUMNS else row.texts.get(name, "")


def _changes(line: DetailLine, row: UploadRow) -> list[FieldChange]:
    found = []
    for name in COMPARED:
        old, new = _shown(getattr(line, name)), _shown(_uploaded(row, name))
        if old != new:
            found.append(FieldChange(name, LABEL[name], old, new))
    return found


def _print(line: DetailLine) -> str:
    """The line's fingerprint as a download today would record it (B38a)."""
    return _detail([line])[2][0][1]


def compare(bid: Bid, file_id: int, *, confirm_bid: bool = False) -> Review:
    """8.7 comparison screen data for one uploaded file; saves nothing."""
    review = Review(validate(bid, file_id, confirm_bid=confirm_bid))
    review.accepted = WorkbookImport.objects.filter(bid=bid, file_id=file_id).first()
    report = review.report
    if not report.ok:
        return review
    meta = dict(read_workbook(file_bytes(bid, file_id)[1]).meta)
    lines = {ln.item_id: ln for ln in DetailLine.objects.filter(bid=bid).select_related("sheet")}
    seen = set()
    for row in report.rows:
        line = None if report.cross_bid or not row.item_id else lines.get(row.item_id)
        if line is None:
            review.added.append(row)
            continue
        seen.add(line.item_id)
        changes = _changes(line, row)
        if row.unchanged or not changes:
            review.unchanged.append(row)
        elif meta.get(f"row:{line.item_id}") != _print(line):
            review.conflicts.append(Compared(row, line, changes))
        else:
            review.changed.append(Compared(row, line, changes))
    if not report.cross_bid:
        gone = set(SupersededLine.objects.filter(line__bid=bid).values_list("line_id", flat=True))
        review.missing = [
            lines[i] for i in sorted(lines)
            if i not in seen and f"row:{i}" in meta and lines[i].pk not in gone
        ]  # fmt: skip
    review.answer_conflicts = _answer_conflicts(bid, report, meta)
    return review


def _answer_conflicts(
    bid: Bid, report: UploadReport, meta: Mapping[str, str]
) -> list[AnswerConflict]:
    """B109g: answers BidSuite set or changed after the download that the upload also changes."""
    if meta.get(ANSWER_PRINTS) != "1" or report.cross_bid:
        return []
    held = {(a.package, a.category_id): a for a in EasyAnswer.objects.filter(bid=bid)}
    found = []
    for a in report.answers:
        now = held.get((a.package, a.code))
        if a.unchanged or now is None:
            continue
        if meta.get(answer_key(a.package, a.code)) != answer_print(now):
            found.append(AnswerConflict(a, now, evidence(now)))
    return found


def _source(report: UploadReport, row: UploadRow) -> tuple[str, str]:
    if not report.cross_bid:
        return report.file_name, f"row {row.row} of the uploaded takeoff workbook"
    original = row.item_id or "none"
    parent = row.texts.get("parent_item_id", "")
    reason = "cross-bid workbook import (8.7); original Item ID kept"
    return (f"{report.file_name}: {report.named_bid} Item ID {original}",
            reason + (f", original parent {parent}" if parent else ""))  # fmt: skip


def _add(bid: Bid, report: UploadReport, row: UploadRow, by: User) -> DetailLine:
    texts = {k: v for k, v in row.texts.items() if v and k not in NAMED}
    if report.cross_bid:
        texts.pop("parent_item_id", None)
    sheet = None
    if texts.get("sheet_ref"):
        current = Sheet.objects.filter(bid=bid, replaced_by__isnull=True)
        sheet = next((s for s in current if texts["sheet_ref"] in (s.sheet_number, s.label)), None)
    blank_waste = row.waste.reason == "Waste % blank"  # 8.2: filled from the waste table
    line = save_line(
        bid, package=row.texts["package"], description=row.texts["description"],
        method=row.texts["method"], unit=row.texts["unit"], confidence=row.texts["confidence"],
        raw_quantity=row.raw_quantity, by=by, sheet=sheet, texts=texts,
        waste=None if blank_waste else row.waste, units_per_purchase=row.units_per_purchase,
    )  # fmt: skip
    document, reason = _source(report, row)
    LineEntry.objects.create(line=line, way=SOURCE, source_document=document,
                             source_reason=reason, created_by=by)  # fmt: skip
    return line


def _chosen(review: Review, decisions: Mapping[str, str]) -> dict[str, str]:
    needed = {ln.item_id: (KEEP, SUPERSEDE) for ln in review.missing}
    needed |= {c.line.item_id: (PROGRAM, UPLOAD) for c in review.conflicts}
    needed |= {c.key: (PROGRAM, UPLOAD) for c in review.answer_conflicts}
    chosen = {}
    for item_id, allowed in needed.items():
        if decisions.get(item_id) not in allowed:
            shown = item_id.removeprefix("answer:").replace(":", " ")
            raise ImportRefused(f"choose {' or '.join(allowed)} for {shown}")
        chosen[item_id] = decisions[item_id]
    return chosen


@transaction.atomic
def accept(
    bid: Bid,
    file_id: int,
    *,
    by: User,
    decisions: Mapping[str, str],
    confirm_bid: bool = False,
) -> WorkbookImport:
    """8.7 "Accepting the import": Item IDs for new rows, every change change-logged with
    source Workbook upload, the user and the file hash; nothing deleted."""
    review = compare(bid, file_id, confirm_bid=confirm_bid)
    report = review.report
    if review.accepted is not None:
        raise ImportRefused("this file was already accepted into the bid")
    if not report.ok:
        raise ImportRefused("the workbook has errors: fix them and upload it again")
    chosen = _chosen(review, decisions)
    reason = f"{SOURCE} {report.file_name} sha256 {report.sha256}"
    with audit_context(person=str(by.pk), source=SOURCE, reason=reason):
        record = WorkbookImport.objects.create(
            bid=bid, file_id=file_id, sha256=report.sha256, cross_bid=report.cross_bid,
            decisions=chosen, created_by=by,
        )  # fmt: skip
        try:
            for c in review.changed + review.conflicts:
                if chosen.get(c.line.item_id, UPLOAD) == UPLOAD:
                    values = {ch.field: _uploaded(c.row, ch.field) for ch in c.changes}
                    change_line(c.line, by=by, values=values)
            added = [_add(bid, report, row, by).item_id for row in review.added]
        except LineRefused as e:
            raise ImportRefused(str(e)) from None
        try:
            kept = {c.key for c in review.answer_conflicts if chosen[c.key] == PROGRAM}
            for a in report.answers:
                if a.unchanged or answer_key(a.package, a.code) in kept:
                    continue
                kind = a.answer
                checklist.answer(
                    bid, a.package, a.code, kind, by=by,
                    item_ids=split_ids(a.evidence) if kind == "TakenOff" else (),
                    sheets_reviewed=a.evidence if kind == "NotShown" else "",
                    rfi_id=a.evidence if kind == "RFIRaised" else "",
                    reason=a.evidence if kind in ("OutOfScope", "NotApplicable") else "",
                )  # fmt: skip
        except checklist.ChecklistRefused as e:
            raise ImportRefused(f"QA Checks row {a.row}: {e}") from None
        for line in review.missing:
            if chosen[line.item_id] == SUPERSEDE:
                SupersededLine.objects.create(line=line, by_import=record, created_by=by)
                supersede_item(line)  # B121 (6.2)
        record.new_item_ids = added
        record.save()
    return record
