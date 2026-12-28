"""Takeoff QA runner and the READY FOR QUOTING label (design 8.4, 8.5 label rules; B37).

run(bid) works out the fourteen 8.4 checks in the design's order. Each row has a result:
Pass, Fail, Warning, Information, or Not checked yet (the record the check reads is built by
a later block). label(bid) is READY FOR QUOTING only when no check fails (8.4); the decision
goes through the rules engine's Takeoff workbook machine (5.3, app.rules.status), which
names the blockers. Warnings and information rows are listed and do not block.

Later blocks plug in the checks they build with register_check(name, evaluator). Legend
dispositions and the easy-to-miss checklist are B64a (app.takeoff.checklist). The schedule
cross-check and the double-count check are B68b (app.takeoff.schedule, app.takeoff.doublecount).
Sheet progress and the Not used marking are B68a (app.takeoff.aids).

TODO(design): 8.4 Fail checks whose records are not built yet show "Not checked yet" and
block the label (chosen at the B37 plan), so a takeoff is never called ready unchecked.
TODO(design): T8 RFI status is free text (7.4c); "open RFI" (8.4, Takeoff §6) is read as an
RFI of the bid whose Response is blank.
TODO(design): 8.4 "every in-scope item": no line-level scope flag exists; every takeoff
Detail line is treated as in scope.
TODO(design): 5.3 says a takeoff workbook does not go back from READY FOR QUOTING; no
workbook status is stored yet, so the label is computed each time (8.5 "computed by the
rules engine").
"""

from collections.abc import Callable, Iterable
from contextvars import ContextVar
from dataclasses import dataclass, field
from enum import StrEnum

from app.estimating.models import Bid, Rfi
from app.rules.contracts import Marker
from app.rules.status import Machine, TakeoffStatus, TransitionEvidence, check_transition
from app.rules.tracked import Total, Tracked, total
from app.takeoff import checklist, doublecount, intake, reasonableness, schedule
from app.takeoff.aids import progress_totals, register_sheets
from app.takeoff.detail import current_lines, quantity_with_waste
from app.takeoff.models import NOT_USED, DetailLine, Sheet
from app.takeoff.register import lock_reason

NOTICE = (
    "Quantities are AI-assisted and must be checked by a qualified estimator before any "
    "price is released."
)  # 8.5


class Result(StrEnum):
    PASS = "Pass"  # noqa: S105 (a result, not a password)
    FAIL = "Fail"
    WARNING = "Warning"
    INFORMATION = "Information"
    NOT_CHECKED = "Not checked yet"


BLOCKING = frozenset({Result.FAIL, Result.NOT_CHECKED})


@dataclass(frozen=True)
class CheckRow:
    """One row of the QA Checks list: the check, its result and the lines behind it."""

    number: int
    name: str
    result: Result
    details: tuple[str, ...] = ()

    @property
    def blocks(self) -> bool:
        return self.result in BLOCKING


@dataclass(frozen=True)
class Outcome:
    """What an evaluator gives: a result and its detail lines."""

    result: Result
    details: tuple[str, ...] = ()


NO_LINES = "No takeoff line has been entered yet"

type Evaluator = Callable[[Bid], Outcome]

SHEETS = "Every sheet used or unused-with-reason"
LEGEND = "Every legend symbol / schedule entry / note / keynote taken off or disposed of"
SCALE = "Scale verified on every measured sheet"
SCHEDULE = "Schedule vs plan count cross-check"
REFOOT = "Totals re-foot"
REASONABLE = "Reasonableness"
QUANTITY = "Every in-scope item has a quantity or an open RFI"
ASSUMPTIONS = "Assumptions sheet complete"
REMEASURE = "Lines re-measured after sheet revisions"
EASY = "Easy-to-miss checklist complete for every in-scope package"
ASSEMBLY = "Assembly components still to take off"
DOUBLE = "Double-count check"
LOW = "Low-confidence list"
PROGRESS = "Sheet progress"


# BS-070: the lines read by one run() are read once and shared by its checks.
_RUN_LINES: ContextVar[dict[object, list[DetailLine]] | None] = ContextVar(
    "takeoff_qa_lines", default=None
)


def _lines(bid: Bid) -> list[DetailLine]:
    """The current lines: a superseded line (8.7, B40) is left out of every check (B109a)."""
    held = _RUN_LINES.get()
    if held is not None and bid.pk in held:
        return held[bid.pk]
    found = list(current_lines(bid).select_related("sheet").order_by("item_id"))
    if held is not None:
        held[bid.pk] = found
    return found


def _raw(line: DetailLine) -> Tracked:
    value: Tracked = getattr(line, "raw_quantity")  # noqa: B009
    return value


def open_rfis(bid: Bid) -> set[str]:
    """RFI IDs of the bid still waiting for a response (see the module TODO)."""
    return set(Rfi.objects.filter(bid=bid, response="").values_list("rfi_id", flat=True))


def check_sheets(bid: Bid) -> Outcome:
    """Fail while a register sheet has no measurement or line and is not marked Not used
    with a reason (8.4, 8.3a sheet progress; B68a). Replaced revisions are not checked."""
    used = set(DetailLine.objects.filter(bid=bid).values_list("sheet_id", flat=True))
    used |= set(
        Sheet.objects.filter(bid=bid, measurements__isnull=False).values_list("pk", flat=True)
    )
    unused = [
        s.label
        for s in register_sheets(bid.bid_id)
        if s.pk not in used and not (s.progress == NOT_USED and s.not_used_reason)
    ]
    if unused:
        return Outcome(
            Result.FAIL,
            tuple(f"{label}: not used and not marked Not used with a reason" for label in unused),
        )
    return Outcome(Result.PASS)


def check_progress(bid: Bid) -> Outcome:
    """Information: the register's sheets by 8.3a progress, Not used with its reason."""
    details = [f"{status}: {n}" for status, n in progress_totals(bid.bid_id).items()]
    details += [
        f"{s.label}: Not used ({s.not_used_reason})"
        for s in register_sheets(bid.bid_id).filter(progress=NOT_USED)
    ]
    return Outcome(Result.INFORMATION, tuple(details))


def check_scale(bid: Bid) -> Outcome:
    """Fail for a Scaled line on a sheet without a passing scale check (8.4, 8.1 step 4)."""
    found = []
    for line in _lines(bid):
        if line.method != "Scaled":
            continue
        if line.sheet is None:
            found.append(f"{line.item_id}: Scaled with no sheet")
        elif reason := lock_reason(line.sheet):
            found.append(f"{line.item_id}: {line.sheet.label}: {reason}")
    return Outcome(Result.FAIL, tuple(found)) if found else Outcome(Result.PASS)


def _shown(t: Total) -> str:
    """A total as the known subtotal plus the count of Unknown lines (5.1); never 0 for Unknown."""
    if t.unknown_count:
        return f"{t.known_subtotal} known + {t.unknown_count} Unknown"
    return str(t.known_subtotal)


def package_totals(bid: Bid) -> dict[tuple[str, str], Total]:
    """Quantity with Waste (T4 S) totalled by package and unit, with total() (5.1)."""
    groups: dict[tuple[str, str], list[Tracked]] = {}
    for line in _lines(bid):
        groups.setdefault((line.package, line.unit), []).append(quantity_with_waste(line))
    return {key: total(values) for key, values in sorted(groups.items())}


def check_refoot(bid: Bid) -> Outcome:
    """Package sum = sum of lines, exact: each package total is footed again line by line."""
    details, failed = [], False
    for (package, unit), t in package_totals(bid).items():
        lines = current_lines(bid).filter(package=package, unit=unit).order_by("-item_id")
        again = total(quantity_with_waste(ln) for ln in lines)
        same = (again.known_subtotal, again.unknown_count) == (t.known_subtotal, t.unknown_count)
        failed |= not same
        details.append(f"{package} {unit}: {_shown(t)}" + ("" if same else f" ≠ {_shown(again)}"))
    return Outcome(Result.FAIL if failed else Result.PASS, tuple(details))


def check_reasonableness(bid: Bid) -> Outcome:
    """8.4: "variance over 5% requires an explanation. Warning when no check is recorded"
    (B109e: app.takeoff.reasonableness; an Unknown variance also needs an explanation)."""
    checked = reasonableness.evaluate_all(bid)
    if not checked:
        return Outcome(Result.WARNING, ("no reasonableness check recorded",))
    problems = tuple(p for c in checked for p in c.problems)
    return Outcome(Result.FAIL, problems) if problems else Outcome(Result.PASS)


def check_quantities(bid: Bid) -> Outcome:
    """Fail for an Unknown quantity without an open RFI of the bid (Takeoff §6)."""
    rfis, found = open_rfis(bid), []
    for line in _lines(bid):
        if _raw(line).marker is not Marker.UNKNOWN:
            continue
        if not line.linked_rfi_id:
            found.append(f"{line.item_id}: quantity Unknown and no RFI")
        elif line.linked_rfi_id not in rfis:
            found.append(
                f"{line.item_id}: quantity Unknown and RFI {line.linked_rfi_id} is not open"
            )
    return Outcome(Result.FAIL, tuple(found)) if found else Outcome(Result.PASS)


def check_assumptions(bid: Bid) -> Outcome:
    """Fail while an intake question is unanswered and has no default (8.1 step 1)."""
    missing = intake.unanswered(bid)
    if missing:
        return Outcome(Result.FAIL, tuple(f"{label}: unanswered, no default" for label in missing))
    return Outcome(Result.PASS)


def check_remeasure(bid: Bid) -> Outcome:
    found = tuple(f"{ln.item_id}: re-measure flag" for ln in _lines(bid) if ln.remeasure)
    return Outcome(Result.FAIL, found) if found else Outcome(Result.PASS)


def check_low_confidence(bid: Bid) -> Outcome:
    low = tuple(f"{ln.item_id}: {ln.description}" for ln in _lines(bid) if ln.confidence == "Low")
    return Outcome(Result.INFORMATION, low or ("no Low lines",))


def check_schedule(bid: Bid) -> Outcome:
    """8.3 cross-check (B68b): Fail, else Warning when an RFI names the tag, else Pass; rows
    marked Out of scope or No quantity are listed as not counted."""
    found = schedule.cross_check(bid)
    details = found.failures + found.warnings + found.not_counted
    if found.failures:
        return Outcome(Result.FAIL, details)
    return Outcome(Result.WARNING if found.warnings else Result.PASS, details)


def check_double_count(bid: Bid) -> Outcome:
    """8.3a double-count check (B68b): a Warning, never a Fail."""
    found = doublecount.warnings(bid)
    return Outcome(Result.WARNING, found) if found else Outcome(Result.PASS)


def check_legend(bid: Bid) -> Outcome:
    """8.4a.3 rule 4 (B64a): every legend, symbol-key and keynote row disposed of."""
    found = checklist.legend_problems(bid)
    return Outcome(Result.FAIL, found) if found else Outcome(Result.PASS)


def check_easy(bid: Bid) -> Outcome:
    """8.4a.3 rule 6 (B64a): every in-scope package answered, none Unknown or Re-review."""
    found = checklist.easy_problems(bid)
    return Outcome(Result.FAIL, found) if found else Outcome(Result.PASS)


def check_assembly(bid: Bid) -> Outcome:
    """8.3a Assemblies (B109d): Warning while a component line counted from the drawing, or
    made without a factor, is still Unknown (the reminders on its run's line page)."""
    found = tuple(
        f"{ln.item_id}: {ln.description} (component of {ln.parent_item_id})"
        for ln in _lines(bid)
        if ln.parent_item_id and _raw(ln).marker is Marker.UNKNOWN
    )
    return Outcome(Result.WARNING, found) if found else Outcome(Result.PASS)


def _not_built(result: Result, block: str) -> Evaluator:
    def evaluate(bid: Bid) -> Outcome:
        return Outcome(result, (f"Not checked yet: built in {block}",))

    return evaluate


# Design order (8.4). The kind is what the check gives when it finds a problem.
CHECKS: tuple[tuple[str, Evaluator], ...] = (
    (SHEETS, check_sheets),
    (LEGEND, check_legend),
    (SCALE, check_scale),
    (SCHEDULE, check_schedule),
    (REFOOT, check_refoot),
    (REASONABLE, check_reasonableness),
    (QUANTITY, check_quantities),
    (ASSUMPTIONS, check_assumptions),
    (REMEASURE, check_remeasure),
    (EASY, check_easy),
    (ASSEMBLY, check_assembly),
    (DOUBLE, check_double_count),
    (LOW, check_low_confidence),
    (PROGRESS, check_progress),
)
NAMES = tuple(name for name, _ in CHECKS)
_REGISTERED: dict[str, Evaluator] = {}


def register_check(name: str, evaluator: Evaluator | None) -> None:
    """Replace one of the fourteen checks' evaluators (a later block's own check); None
    restores the B37 one."""
    if name not in NAMES:
        raise ValueError(f"not an 8.4 check: {name}")
    if evaluator is None:
        _REGISTERED.pop(name, None)
    else:
        _REGISTERED[name] = evaluator


@dataclass(frozen=True)
class QaReport:
    rows: tuple[CheckRow, ...]
    label: TakeoffStatus
    blockers: tuple[str, ...] = field(default=())
    notice: str = NOTICE

    @property
    def blocking(self) -> tuple[CheckRow, ...]:
        """The checks that keep the takeoff a draft, for a list that can be folded (BS-022)."""
        return tuple(r for r in self.rows if r.blocks)

    @property
    def ready(self) -> bool:
        return self.label is TakeoffStatus.READY


class _NoAuthority:
    """The takeoff transition needs no designation (5.3); nobody holds one through it."""

    def holds(self, person: str, designation: str) -> bool:
        return False


def _rows(bid: Bid) -> tuple[CheckRow, ...]:
    rows = []
    for number, (name, evaluator) in enumerate(CHECKS, start=1):
        outcome = _REGISTERED.get(name, evaluator)(bid)
        rows.append(CheckRow(number, name, outcome.result, outcome.details))
    return tuple(rows)


def _blockers(rows: Iterable[CheckRow]) -> tuple[str, ...]:
    found = []
    for r in rows:
        if r.blocks:
            found.append(f"{r.number}. {r.name}: {r.result}")
            if r.details:
                found[-1] += f" ({'; '.join(r.details)})"
    return tuple(found)


def run(bid: Bid) -> QaReport:
    """Run the fourteen 8.4 checks and work out the label through the rules engine (5.3)."""
    token = _RUN_LINES.set({})
    try:
        rows = _rows(bid)
        empty = not _lines(bid)
    finally:
        _RUN_LINES.reset(token)
    by_name = {r.name: r for r in rows}
    evidence = TransitionEvidence(
        in_scope_items_have_quantity_or_rfi=not by_name[QUANTITY].blocks,
        qa_checks_pass_or_explained=not any(r.blocks for r in rows),
        assumptions_complete=not by_name[ASSUMPTIONS].blocks,
    )
    decision = check_transition(
        Machine.TAKEOFF, TakeoffStatus.DRAFT, TakeoffStatus.READY, evidence, _NoAuthority()
    )
    if empty:  # BS-068: nothing has been taken off, so there is nothing to quote
        return QaReport(rows, TakeoffStatus.DRAFT, (*_blockers(rows), NO_LINES))
    if decision.allowed:
        return QaReport(rows, TakeoffStatus.READY)
    return QaReport(rows, TakeoffStatus.DRAFT, _blockers(rows) + decision.reasons)


def label(bid: Bid) -> tuple[str, tuple[str, ...]]:
    """READY FOR QUOTING, or DRAFT, NOT READY FOR QUOTING with its blockers (8.5)."""
    report = run(bid)
    return str(report.label), report.blockers
