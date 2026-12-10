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
- QA Checks: the fourteen 8.4 checks with their results and details.
Summary and QA Checks are locked whole (READ_ONLY): they are BidSuite's results.

TODO(design): 8.7 "drawing set, revision" are not defined fields: the drawing set is the
register's file names and the revision the sheets' revision tags ("Unknown" when none).
TODO(design): the Instructions wording is this block's, taken from the 8.7 table.
"""

from typing import Any

from app.core.models import BidFile
from app.estimating.models import Bid, Rfi
from app.exports.contracts import Sheet
from app.rules.contracts import Marker
from app.rules.status import TakeoffStatus
from app.rules.tracked import Tracked, TrackedDate
from app.takeoff import aids, qa, register, waste
from app.takeoff.intake import LABELS
from app.takeoff.models import DetailLine, IntakeAnswer, TakeoffAssumption, TakeoffIntake

READ_ONLY = frozenset({"summary", "qa-checks"})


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
SUMMARY_HEADERS = ("Item", "Value")


def instructions(marking: str = "") -> Sheet:
    """The Instructions sheet; a marked bid's banner is its first row (4C)."""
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
        rows = (("Marking", marking), *rows)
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
        ("Low-confidence lines", str(DetailLine.objects.filter(bid=bid, confidence="Low").count())),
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


def _qa(report: qa.QaReport) -> Sheet:
    rows = tuple((str(r.number), r.name, str(r.result), "; ".join(r.details)) for r in report.rows)
    return Sheet(key="qa-checks", name="QA Checks", headers=QA_HEADERS, rows=rows)


def sheets(bid: Bid, report: qa.QaReport, detail: Sheet, packages: Sheet) -> tuple[Sheet, ...]:
    """The seven sheets in the 8.5 order."""
    return (_summary(bid, report), _register(bid), detail, packages, _assumptions(bid),
            _rfis(bid), _qa(report))  # fmt: skip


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
        Sheet(key="qa-checks", name="QA Checks", headers=QA_HEADERS, rows=checks),
    )
