"""The per-bid evaluation service and its cache (design 11.6 Evaluation and caching, B18b).

11.6: "Gates, HOLD reasons, release checks, QA results and totals are worked out by one
evaluation service per bid, with set-based queries (never one query per row), and cached
under the bid and its revision. Pages read the cached result; the first read after a
write works it out again, so no page shows a result older than the last write." Test
AT-X4.

Later blocks add their checks with register(): a gate (4D.5: "Each gate is one
AcceptanceTest class"), a T12 release check, a QA check, or a total. A check takes the
Bid and returns a TestResult; it must use a fixed number of set-based queries. A check
that is not registered is shown "Not verified: check not built yet" and never passes.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum

from django.core.cache import cache

from app.core.models import Item
from app.estimating import revision
from app.estimating.acceptance import Outcome, TestResult
from app.estimating.contracts import ProcurementPhase
from app.estimating.models import Bid, BidStep, BidVersion, StepDefinition, StepState
from app.rules.status import BidStatus
from app.rules.tracked import Total
from app.servicequote.models import ServiceQuote

# 4D.5 gate names, verbatim.
GATES: tuple[tuple[str, str], ...] = (
    ("G-1", "Thresholds absent (company and bid)"),
    ("G-2", "Role not assigned"),
    ("G-3", "Procurement phase = QualificationsOnly or Phase1"),
    ("G-4", "Pricing inputs for the Q4 branch incomplete"),
    ("G-5", "Wage decision missing or not verified where triggered"),
    ("G-6", "Material regulatory_check not verified"),
    ("G-7", "Release inputs missing (security, validity, delivery, editions, reps/certs, CMMC)"),
    ("G-8", "Closeout deadlines unverified"),
    ("G-9", "Redaction not authorized"),
    ("G-10", "Company default changed mid-bid"),
    ("G-11", "New bid version created"),
    ("G-12", "Scope coverage"),
    ("G-13", "Plug approval"),
    ("G-14", "Award setup"),
    ("G-15", "PO or subcontract release checklist"),
    ("G-16", "Cost-proposal inputs"),
    ("G-17", "Set-aside and size eligibility"),
    ("G-18", "Limitations on subcontracting"),
)
# 4D.5 G-3: "steps 5–7 are not required for READY". 7.3a.4 (B61a): on a qualifications-
# only version READY needs steps 0, 1, 2, 3, 8 and the step 7 qualifications review
# (accepted by qualifications.qualifications_review); 4–6 are optional and carried
# forward, and step 9 is not in the list. TODO(design): on a priced version step 9 is
# still required for READY (B18b choice: every step before submission).
NOT_REQUIRED_G3 = frozenset({5, 6, 7})
NOT_REQUIRED_QUALIFICATIONS = frozenset({4, 5, 6, 9})
# 7.3a.2 (B61a): these phases make a version qualifications-only. TODO(design): 4D.5 G-3
# names QualificationsOnly and Phase1 only; 7.3a.2 and AT-Q1 add Prequalification.
G3_PHASES = frozenset(
    {
        ProcurementPhase.PREQUALIFICATION.value,
        ProcurementPhase.QUALIFICATIONS_ONLY.value,
        ProcurementPhase.PHASE1.value,
    }
)


def qualifications_only(bid: Bid) -> bool:
    """7.3a.2: the bid's latest version is a qualifications-only version (its phase is
    Prequalification, QualificationsOnly or Phase1). The phase belongs to the version."""
    phase = (
        BidVersion.objects.filter(bid=bid)
        .order_by("-seq")
        .values_list("procurement_phase", flat=True)
        .first()
    )
    return (phase or bid.procurement_phase) in G3_PHASES


NOT_BUILT = "Not verified: check not built yet"
STATE_WORDS = {
    StepState.NOT_STARTED: "Not started",
    StepState.IN_PROGRESS: "In progress",
    StepState.AWAITING_APPROVAL: "Waiting for approval",
    StepState.ACCEPTED: "Done",
    StepState.FAILED: "Failed",
    StepState.REOPENED: "Reopened",
}
STATUS_WORDS = {
    BidStatus.HOLD: "On hold",
    BidStatus.READY: "Ready for authorized submission",
    BidStatus.SUBMITTED: "Submitted",
    BidStatus.AWARDED: "Awarded",
    BidStatus.NOT_AWARDED: "Not awarded",
    BidStatus.WITHDRAWN: "Withdrawn",
}


class Kind(StrEnum):
    GATE = "gate"
    RELEASE = "release"
    QA = "qa"


type Check = Callable[[Bid], TestResult]
type TotalCheck = Callable[[Bid], Total]


@dataclass(frozen=True)
class Registered:
    check: Check
    name: str
    holds: bool  # a result other than Passed is a HOLD reason (5.3)
    owner: str


_CHECKS: dict[Kind, dict[str, Registered]] = {k: {} for k in Kind}
# B82b2 (11.2a, 6.3): "submit and release refuse" a practice bid; one HOLD reason keeps it
# from READY, and transitions.submit and PO release (app/purchasing/release.py) refuse it.
PRACTICE_NEVER = "a practice bid is never submitted or released (11.2a)"
_TOTALS: dict[str, TotalCheck] = {}
_generation = 0  # part of the cache key: registering a check changes every result


def _changed() -> None:
    global _generation
    _generation += 1


def register(
    kind: Kind, check_id: str, check: Check, *, name: str, holds: bool, owner: str = "Unknown"
) -> None:
    """Add a set-based check (gate, release check or QA). holds=True: anything but Passed
    keeps the bid on HOLD."""
    _CHECKS[kind][check_id] = Registered(check, name, holds, owner)
    _changed()


def register_total(label: str, check: TotalCheck) -> None:
    """Add a total (5.1 total(); Unknown components are counted, never zero)."""
    _TOTALS[label] = check
    _changed()


def unregister(kind: Kind | None, check_id: str) -> None:
    """Remove a check (kind None: a total)."""
    (_TOTALS if kind is None else _CHECKS[kind]).pop(check_id, None)
    _changed()


@dataclass(frozen=True)
class CheckLine:
    check_id: str
    name: str
    outcome: str
    reasons: tuple[str, ...]


@dataclass(frozen=True)
class StepLine:
    number: int
    name: str
    state: str  # 7.3 StepState value (the official name)
    words: str
    owner: str
    note: str


@dataclass(frozen=True)
class HoldReason:
    text: str
    owner: str
    link: str  # anchor on the bid page where it is cleared
    clears: str  # 11.2a: one sentence saying what clears it


@dataclass(frozen=True)
class TotalLine:
    label: str
    text: str  # 5.1: known subtotal plus a count of unpriced items


@dataclass(frozen=True)
class BidEvaluation:
    bid_id: uuid.UUID
    revision: int
    steps: tuple[StepLine, ...]
    gates: tuple[CheckLine, ...]
    release_checks: tuple[CheckLine, ...]
    qa: tuple[CheckLine, ...]
    totals: tuple[TotalLine, ...]
    item_count: int
    hold_reasons: tuple[HoldReason, ...]
    status: str  # BidStatus value worked out by compute_status

    @property
    def status_words(self) -> str:
        words = STATUS_WORDS[BidStatus(self.status)]
        n = len(self.hold_reasons)
        return f"{words} · {n} item{'s' if n != 1 else ''}" if n else words


def _run(kind: Kind, bid: Bid) -> list[tuple[CheckLine, Registered]]:
    rows = []
    for check_id, reg in sorted(_CHECKS[kind].items()):
        result = reg.check(bid)
        rows.append((CheckLine(check_id, reg.name, result.outcome.value, result.reasons), reg))
    return rows


def _steps(bid: Bid) -> tuple[StepLine, ...]:
    rows = list(BidStep.objects.filter(bid=bid).values_list("step_id", "state", "note"))
    found = {step: state for step, state, _ in rows}  # one query (the quote check uses one)
    notes = {step: note for step, _, note in rows if note}
    lines = []
    for number, name, owner in StepDefinition.objects.order_by("number").values_list(
        "number", "name", "accountable_designation"
    ):
        state = StepState(found.get(number, StepState.NOT_STARTED))
        lines.append(
            StepLine(number, name, state.value, STATE_WORDS[state], owner, notes.get(number, ""))
        )
    return tuple(lines)


def _step_holds(bid: Bid, step_lines: tuple[StepLine, ...]) -> list[HoldReason]:
    """5.3: READY only when "every required approval record exists". Steps before
    submission (start_after not "status:SUBMITTED") must be accepted.
    TODO(design): 5.3 does not list which approvals are "required"; every step before
    submission is (G-3, 7.3a.3: steps 4–6 are not on a qualifications-only version)."""
    after_submission = {
        number
        for number, start_after in StepDefinition.objects.values_list("number", "start_after")
        if "status:SUBMITTED" in start_after
    }
    skip = NOT_REQUIRED_QUALIFICATIONS if qualifications_only(bid) else frozenset()
    holds = []
    for line in step_lines:
        if line.number in after_submission or line.number in skip:
            continue
        if line.state != StepState.ACCEPTED:
            why = f": {line.note}" if line.state == StepState.REOPENED and line.note else ""
            holds.append(
                HoldReason(
                    f"Step {line.number} {line.name} – {line.words}{why}",
                    line.owner,
                    f"#step-{line.number}",
                    f"Clears when the {line.owner} accepts step {line.number}.",
                )
            )
    return holds


def _total_text(t: Total) -> str:
    if t.component_count == 0:
        return "Unknown – nothing priced yet"
    text = f"{t.known_subtotal} known"
    if t.unknown_count:
        text += f" + {t.unknown_count} unpriced item{'s' if t.unknown_count != 1 else ''}"
    return text


def _shown_total(label: str, t: Total) -> str:
    """BS-066: a bid may have no indirect rows (T6); that is zero, not a missing price."""
    if t.component_count == 0 and label.startswith("Indirects"):
        return "0.00 – none entered"
    return _total_text(t)


# TODO(design): 7.11 "status follows 5.3" does not say what a service quote's READY needs
# (BS-075). It needs the data-handling step (0), the gates that block READY (G-4 is the
# construction Q4 branch, so not it), every applicable T12-S check and both 7.11 step 6
# approvals. The construction steps 1-9 and the T12 checklist are not part of a quote.
QUOTE_SKIP_GATES = frozenset({"G-4"})


def _quote_holds(bid: Bid) -> list[HoldReason]:
    from app.servicequote import release  # noqa: PLC0415 (servicequote imports estimating)

    return [
        HoldReason(text, "Service quote team", "#release-checks", "See Release and quote letter.")
        for text in release.blockers(bid)
    ]


def evaluate(bid: Bid, rev: int | None = None) -> BidEvaluation:
    """Work out every result for the bid now (fixed number of queries, never per row)."""
    step_lines = _steps(bid)
    # A quote worked through the construction steps (1 to 9) keeps the 5.3 construction rule,
    # as AT-E30 does; otherwise the shorter 7.11 path decides.
    quote = ServiceQuote.objects.filter(bid=bid).exists() and not any(
        s.number > 0 and s.state != StepState.NOT_STARTED.value for s in step_lines
    )
    skipped = QUOTE_SKIP_GATES if quote else frozenset()
    holds = _step_holds(bid, tuple(s for s in step_lines if s.number == 0) if quote else step_lines)
    if bid.is_practice:
        never = f"Nothing clears it: {PRACTICE_NEVER}."
        holds.append(HoldReason("Practice bid", "Nobody", "#practice-banner", never))
    gate_rows = dict((line.check_id, (line, reg)) for line, reg in _run(Kind.GATE, bid))
    gates = []
    for gate_id, name in GATES:
        line, reg = gate_rows.get(gate_id, (CheckLine(gate_id, name, NOT_BUILT, ()), None))
        gates.append(CheckLine(gate_id, name, line.outcome, line.reasons))
        if (
            reg is not None
            and reg.holds
            and line.outcome != Outcome.PASSED.value
            and gate_id not in skipped
        ):
            holds.append(
                HoldReason(
                    f"{gate_id} {name}",
                    reg.owner,
                    "#gates",
                    "; ".join(line.reasons) or f"Clears when {gate_id} passes.",  # B83a (11.2a)
                )
            )
    release = _run(Kind.RELEASE, bid)  # shown for every bid
    if quote:  # 7.11: T12-S decides, not the T12 checklist
        holds.extend(_quote_holds(bid))
    elif not release:  # T12 not built: the checklist cannot pass (5.3)
        holds.append(
            HoldReason(
                "Release checklist (T12) – Not verified: not built yet",
                "Unknown",
                "#release-checks",
                "Clears when every T12 release check passes.",
            )
        )
    for line, reg in [] if quote else release:
        if reg.holds and line.outcome != Outcome.PASSED.value:
            holds.append(
                HoldReason(
                    f"Release check {line.check_id} {line.name} – {line.outcome}",
                    reg.owner,
                    "#release-checks",
                    "; ".join(line.reasons) or "Clears when the check passes.",
                )
            )
    qa = _run(Kind.QA, bid)
    for line, reg in qa:
        if reg.holds and line.outcome != Outcome.PASSED.value:
            clears = "; ".join(line.reasons) or "Clears when the QA check passes."  # B83a
            holds.append(HoldReason(f"QA {line.check_id} {line.name}", reg.owner, "#qa", clears))
    totals = tuple(
        TotalLine(label, _shown_total(label, fn(bid))) for label, fn in sorted(_TOTALS.items())
    )
    stored = BidStatus(bid.status)
    status = _status(stored, bool(holds))
    return BidEvaluation(
        bid_id=bid.bid_id,
        revision=revision.current(bid.bid_id) if rev is None else rev,
        steps=step_lines,
        gates=tuple(gates),
        release_checks=tuple(line for line, _ in release),
        qa=tuple(line for line, _ in qa),
        totals=totals,
        item_count=Item.objects.filter(bid_id=bid.bid_id).count(),
        hold_reasons=tuple(holds),
        status=status.value,
    )


def _status(stored: BidStatus, held: bool) -> BidStatus:
    """7.3 compute_status: "HOLD unless every gate in 5.3 is met". 5.3: "Any open
    material item forces HOLD". Only HOLD and READY are worked out; SUBMITTED and later
    states are set by their evidence (5.3) and kept. Nothing here writes bid.status.
    TODO(design): open material items have no table yet; T12 release checks cover them."""
    if stored in (BidStatus.HOLD, BidStatus.READY):
        return BidStatus.HOLD if held else BidStatus.READY
    return stored


def _key(bid_id: uuid.UUID, rev: int) -> str:
    return f"bidsuite:evaluation:{bid_id}:{rev}:{_generation}"


def evaluation_for(bid: Bid) -> BidEvaluation:
    """The cached result under (bid, revision); worked out again on the first read after
    a write. A bid this connection has written in an uncommitted transaction is worked
    out without caching (its revision is not committed yet).
    TODO(design): no CACHES setting (app/config): Django's per-process default cache. The
    revision in the key keeps every process fresh; a shared cache is a settings change."""
    rev = revision.current(bid.bid_id)
    if revision.pending(bid.bid_id):
        return evaluate(bid, rev)
    key = _key(bid.bid_id, rev)
    found = cache.get(key)
    if not isinstance(found, BidEvaluation):
        # BS-080: the caller may have read the bid before another person's write that made
        # this revision. Read it again, after the revision, so an old bid (its status) is
        # never kept under the new revision.
        found = evaluate(Bid.objects.get(pk=bid.pk), rev)
        cache.set(key, found)
    return found


def compute_status(bid: Bid) -> BidStatus:
    """7.3 StepEngine.compute_status: HOLD unless every gate in 5.3 is met."""
    return BidStatus(evaluation_for(bid).status)
