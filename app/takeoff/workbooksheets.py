"""The takeoff workbook's other sheets (design 8.5, 8.7, Takeoff §2, §5; block B38a).

sheets() gives the seven sheets in the 8.5 order, taking Takeoff Detail and Quote Packages
from app.takeoff.workbook; instructions() gives the Instructions sheet (8.7). Everything here
is text worked out by BidSuite:
- Summary: project, drawing set and revision, scope included and excluded, the label (READY
  FOR QUOTING or DRAFT, NOT READY FOR QUOTING with its blockers, from qa.run), the 8.5
  notice, open RFI and Low-confidence counts and the totals by package and unit (5.1: the
  known subtotal plus the count of Unknown lines, never 0 for Unknown).
- Sheet Register (Takeoff §2): the register sheets (not replaced by a revision, 8.3).
- Assumptions: takeoff assumptions, intake answers, units, scale tolerance and the waste
  factors (8.7 "the Assumptions and default waste factors").
- RFIs and Clarifications: the bid's open RFIs of origin Takeoff (8.7 "open takeoff RFIs";
  open = blank Response, as qa.open_rfis).
- QA Checks: the fourteen 8.4 checks with their results and details, then (B64c, 8.4a.3
  rule 7) the easy-to-miss answers, one row per in-scope package x EM category: Code,
  Category, Package, Answer, Item IDs / RFI ID / Reason, Checked By and Date. A blank Answer
  is Unknown. The answer rows are input cells (validated on upload, app.takeoff.upload).
Summary is locked whole (READ_ONLY); on QA Checks the check rows, the answer header and the
Checked By and Date columns stay locked (qa_live).

TODO(design): 8.7 "drawing set, revision" are not defined fields: the drawing set is the
register's file names and the revision the sheets' revision tags ("Unknown" when none).
TODO(design): the Instructions wording is this block's, taken from the 8.7 table.
TODO(design): 8.4a.3 rule 7 gives the answer columns but no layout: the answer table sits
below the check rows on the same sheet (a blank row, then its own header row), so the
workbook keeps exactly the seven Takeoff §5 sheets. Item IDs are listed with "; ", and a
"Not shown" answer lists the sheets reviewed in the Item IDs / RFI ID / Reason column.
"""

import hashlib
from typing import Any

from django.utils import timezone

from app.core.models import BidFile
from app.estimating.models import Bid, Rfi
from app.exports.contracts import Sheet
from app.exports.live import LiveSheet
from app.rules.contracts import Marker
from app.rules.status import TakeoffStatus
from app.rules.tracked import Tracked, TrackedDate
from app.takeoff import aids, checklist, qa, register, waste
from app.takeoff.intake import LABELS
from app.takeoff.models import (
    DetailLine,
    EasyAnswer,
    IntakeAnswer,
    TakeoffAssumption,
    TakeoffIntake,
)

READ_ONLY = frozenset({"summary"})


def _text(t: Tracked) -> str:
    if t.value is None:
        return f"{t.marker.value}: {t.reason}" if t.marker is Marker.NOT_APPLICABLE else "Unknown"
    text = f"{t.value.normalize():f}"
    return f"{text} ({t.marker.value})" if t.marker is not Marker.NONE else text


def _get(row: object, name: str) -> Any:
    """A Tracked or TrackedDate column read through the model (mypy types it as the field)."""
    return getattr(row, name)


def _date(d: TrackedDate) -> str:
    return d.value.isoformat() if d.value is not None else str(d.marker.value)


REGISTER_HEADERS = (
    "Sheet Number", "Title", "Discipline", "Revision", "Date", "Scales Shown", "PDF Type",
    "Scale Check", "Used in Takeoff", "Not Used Reason", "File and Page",
)  # fmt: skip
ASSUMPTION_HEADERS = ("Type", "Topic", "Assumption or Value", "Source")
RFI_HEADERS = ("RFI ID", "Sheet and Detail", "Question", "Impact on Quantity",
               "Suggested Resolution")  # fmt: skip
QA_HEADERS = ("No.", "Check", "Result", "Details")
# 8.4a.3 rule 7: the easy-to-miss answer columns on the QA Checks sheet (B64c).
EASY_HEADERS = ("Code", "Category", "Package", "Answer", "Item IDs / RFI ID / Reason",
                "Checked By", "Date")  # fmt: skip
EASY_ANSWER, EASY_EVIDENCE, EASY_CHECKED_BY, EASY_DATE = 3, 4, 5, 6
SUMMARY_HEADERS = ("Item", "Value")


def instructions(marking: str = "", designation: tuple[tuple[str, str], ...] = ()) -> Sheet:
    """The Instructions sheet; a marked bid's banner is its first row (4C), followed on a
    CUI bid by the designation indicator lines (B103, cuidesignation.lines)."""
    steps = (
        "Fill in Takeoff Detail, one row per line item. Existing lines keep their Item IDs; "
        "leave Item ID blank on a new row and it gets a permanent ID on upload.",
        "Choose Measurement Method, Unit, Confidence, Package and Cost Code from the lists.",
        'A quantity that cannot be measured reads "Unknown" with a Linked RFI ID, never blank '
        "or 0.",
        "Quantity with Waste, Rounded Purchase Quantity and Extended Price are formulas. They "
        "are protected, and BidSuite works them out again from the input cells on upload.",
        "Upload the workbook from the bid's Takeoff page. Nothing changes until you review "
        "and accept the changes.",
        qa.NOTICE,
    )
    rows = tuple((str(n), text) for n, text in enumerate(steps, start=1))
    if marking:
        rows = (("Marking", marking), *designation, *rows)
    return Sheet(key="instructions", name="Instructions", headers=("Step", "Instruction"),
                 rows=rows)  # fmt: skip


def _summary(bid: Bid, report: qa.QaReport) -> Sheet:
    sheets = list(aids.register_sheets(bid.bid_id))
    files = BidFile.objects.filter(pk__in={s.bid_file_id for s in sheets}).order_by("name")
    revisions = sorted({s.revision for s in sheets if s.revision})
    found = TakeoffIntake.objects.filter(bid=bid).first()
    rows = [
        ("Bid number", bid.bid_no),
        ("Project", bid.name),
        ("Location", bid.location),
        ("Drawing set", "; ".join(f.name for f in files) or "Unknown"),
        ("Revision", "; ".join(revisions) or "Unknown"),
        ("Scope included", found.scope_included if found else "Unknown"),
        ("Scope excluded", found.scope_excluded if found else "Unknown"),
        ("Label", str(report.label)),
        *(("Blocker", b) for b in report.blockers),
        ("Notice", report.notice),
        ("Open RFIs", str(len(qa.open_rfis(bid)))),
        (
            "Low-confidence lines",
            str(
                DetailLine.objects.filter(
                    bid=bid, confidence="Low", superseded__isnull=True
                ).count()
            ),
        ),
    ]
    for (package, unit), t in qa.package_totals(bid).items():
        shown = f"{t.known_subtotal} known + {t.unknown_count} Unknown"
        rows.append(
            (f"Total {package} ({unit})", shown if t.unknown_count else str(t.known_subtotal))
        )
    return Sheet(key="summary", name="Summary", headers=SUMMARY_HEADERS, rows=tuple(rows))


def _register(bid: Bid) -> Sheet:
    rows = []
    for s in aids.register_sheets(bid.bid_id):
        reason = register.lock_reason(s)
        rows.append((
            s.sheet_number, s.title, s.discipline, s.revision, _date(_get(s, "sheet_date")),
            "; ".join(s.scales_found), s.kind, "Pass" if not reason else f"Not passed: {reason}",
            s.progress, s.not_used_reason, s.label,
        ))  # fmt: skip
    return Sheet(key="sheet-register", name="Sheet Register", headers=REGISTER_HEADERS,
                 rows=tuple(rows))  # fmt: skip


def _assumptions(bid: Bid) -> Sheet:
    rows = [
        ("Assumption", a.topic, a.text, a.source)
        for a in TakeoffAssumption.objects.filter(bid=bid).order_by("number")
    ]
    for answer in IntakeAnswer.objects.filter(bid=bid).order_by("pk"):
        rows.append(("Intake answer", LABELS.get(answer.question, answer.question),
                     answer.answer, answer.source))  # fmt: skip
    found = TakeoffIntake.objects.filter(bid=bid).first()
    if found is not None:
        rows.append(("Units", "Units", found.units, "Takeoff intake"))
        rows.append(("Tolerance", "Scale check tolerance", _text(_get(found, "tolerance")),
                     "Takeoff intake"))  # fmt: skip
    for f in waste.factors(bid):
        where = f"{f.package or 'All packages'} / {f.unit or 'All units'}"
        rows.append(("Waste factor", where, _text(_get(f, "waste")), waste.SOURCE))
    return Sheet(key="assumptions", name="Assumptions", headers=ASSUMPTION_HEADERS,
                 rows=tuple(rows))  # fmt: skip


def _rfis(bid: Bid) -> Sheet:
    found = Rfi.objects.filter(bid=bid, origin="Takeoff", response="").order_by("rfi_id")
    rows = tuple(
        (r.rfi_id, r.location, r.question, r.impact_quantity, r.suggested_resolution) for r in found
    )
    return Sheet(key="rfis", name="RFIs and Clarifications", headers=RFI_HEADERS, rows=rows)


def evidence(row: EasyAnswer) -> str:
    """The Item IDs / RFI ID / Reason cell of an answer (a Re-review shows what it held)."""
    items = "; ".join(sorted(row.items.values_list("item_id", flat=True)))
    by_answer = {"TakenOff": items, "NotShown": row.sheets_reviewed, "RFIRaised": row.rfi_id,
                 "OutOfScope": row.reason, "NotApplicable": row.reason}  # fmt: skip
    if row.answer in by_answer:
        return by_answer[row.answer] or ""
    return items or row.rfi_id or row.sheets_reviewed or row.reason


ANSWER_PRINTS = "answer_prints"  # _bidsuite flag: the download recorded its answers (B109g)


def answer_key(package: str, code: str) -> str:
    return f"answer:{package}:{code}"


def answer_print(row: EasyAnswer) -> str:
    """The fingerprint of one easy-to-miss answer as the download held it (B109g)."""
    return hashlib.sha256(f"{row.answer}\x1f{evidence(row)}".encode()).hexdigest()


def answer_prints(bid: Bid) -> tuple[tuple[str, str], ...]:
    held = EasyAnswer.objects.filter(bid=bid).order_by("package", "category_id")
    return ((ANSWER_PRINTS, "1"),
            *((answer_key(a.package, a.category_id), answer_print(a)) for a in held))  # fmt: skip


def easy_rows(bid: Bid) -> tuple[tuple[str, ...], ...]:
    """One row per in-scope package x Takeoff category (8.4a.3 rule 7); blank = Unknown."""
    held = {(a.package, a.category_id): a for a in
            EasyAnswer.objects.filter(bid=bid).select_related("checked_by")}  # fmt: skip
    rows = []
    for package in checklist.in_scope_packages(bid):
        for category in checklist.categories():
            a = held.get((package, category.code))
            if a is None:
                rows.append((category.code, category.label, package, "", "", "", ""))
                continue
            when = timezone.localdate(a.checked_at).isoformat() if a.checked_at else ""
            who = a.checked_by.username if a.checked_by else ""
            rows.append((category.code, category.label, package, a.answer, evidence(a), who, when))
    return tuple(rows)


def _qa_sheet(checks: tuple[tuple[str, ...], ...], answers: tuple[tuple[str, ...], ...]) -> Sheet:
    rows = (*checks, ("",) * len(QA_HEADERS), EASY_HEADERS, *answers)
    return Sheet(key="qa-checks", name="QA Checks", headers=QA_HEADERS, rows=rows)


def qa_live(sheet: Sheet) -> LiveSheet:
    """Check rows and the answer header locked; answer rows (and the empty rows below them,
    for answers typed by hand) open, except Checked By and Date, which BidSuite fills."""
    first = sheet.rows.index(EASY_HEADERS) + 1
    return LiveSheet(locked=frozenset({EASY_CHECKED_BY, EASY_DATE}), first_input=first,
                     lists={2: "Package", EASY_ANSWER: "Answer"})  # fmt: skip


def _qa(bid: Bid, report: qa.QaReport) -> Sheet:
    rows = tuple((str(r.number), r.name, str(r.result), "; ".join(r.details)) for r in report.rows)
    return _qa_sheet(rows, easy_rows(bid))


def sheets(bid: Bid, report: qa.QaReport, detail: Sheet, packages: Sheet) -> tuple[Sheet, ...]:
    """The seven sheets in the 8.5 order."""
    return (_summary(bid, report), _register(bid), detail, packages, _assumptions(bid),
            _rfis(bid), _qa(bid, report))  # fmt: skip


def blank_sheets(detail: Sheet, packages: Sheet) -> tuple[Sheet, ...]:
    """The seven sheets of the Master Library blank (4C, 8.7): no bid, so nothing is
    pre-filled; the label is DRAFT and every check reads "Not checked yet" until the
    workbook is uploaded into a bid (TODO(design), BLOCKNOTES B38b)."""
    summary = (
        ("Bid number", ""),
        ("Project", ""),
        ("Location", ""),
        ("Drawing set", "Unknown"),
        ("Revision", "Unknown"),
        ("Label", str(TakeoffStatus.DRAFT)),
        ("Blocker", "Not checked yet: blank workbook, not yet uploaded into a bid"),
        ("Notice", qa.NOTICE),
    )
    checks = tuple(
        (str(n), name, str(qa.Result.NOT_CHECKED), "") for n, name in enumerate(qa.NAMES, start=1)
    )
    return (
        Sheet(key="summary", name="Summary", headers=SUMMARY_HEADERS, rows=summary),
        Sheet(key="sheet-register", name="Sheet Register", headers=REGISTER_HEADERS, rows=()),
        detail,
        packages,
        Sheet(key="assumptions", name="Assumptions", headers=ASSUMPTION_HEADERS, rows=()),
        Sheet(key="rfis", name="RFIs and Clarifications", headers=RFI_HEADERS, rows=()),
        _qa_sheet(checks, ()),
    )
