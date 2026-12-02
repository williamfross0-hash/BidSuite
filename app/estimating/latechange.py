"""Late-addendum escalation (block B57c; design 7.3, AT-E13).

7.3 "When an addendum or SF 30 arrives inside the bid's late-change window (company
setting; default 72 hours before the deadline, accepted 2026-11-24), the program places a
decision in the Bid Manager's Approvals inbox: rework and re-approve; ask the buyer for an
extension (drafted as an RFI for authorized release); or no-bid or withdraw. The second
review then covers only the rows the change reopened (EST-13 lists them), and the Pricing
Approver re-approves the price. No control is skipped: the decision orders the work and
records who chose."

The window is the bid's own company_late_change_window snapshot (4D.6), read through
capture.resolve(); the addendum is recorded with steps.record_change(), which reopens the
7.3 steps and clears their approvals as before (AT-E4) and then calls escalate().

TODO(design): 11.2a / AT-E19 "Approvals inbox" is not built: the decision is its own record
(late_change_decision), listed on the bid page; the inbox block reads open_decisions().
TODO(design): 7.3 "inside the window": the addendum's recorded time is at or after
deadline − window (an addendum recorded after the deadline is also escalated). An Unknown
window escalates and says the window is Unknown (Unknown never becomes "not late").
TODO(design): the choice orders the work, it does not do it: no-bid (step 1), withdraw
(Authorized Official, B25b) and the RFI draft (T8) keep their own controls.
TODO(design): 7.3 "EST-13 lists them": EST-13 is not built; the person recording the
addendum lists the rows it reopens. Row-level reopening of T1–T12 is not built (B18a).
"""

from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.db.models import QuerySet
from django.utils import timezone

from app.core.audit import audit_context
from app.core.models import User
from app.estimating import capture, steps
from app.estimating.models import (
    LATE_CHANGE_CHOICES,
    ApprovalAction,
    Bid,
    ChangeEvent,
    ChangeTrigger,
    LateChangeDecision,
    StepApproval,
)
from app.estimating.tieroverride import is_bid_manager

WINDOW_KEY = "company_late_change_window"
REVIEW_STEP = 7


class DecisionRefused(ValueError):
    """A late-change decision cannot be recorded (the message says why)."""


def _hours(value: str | None) -> Decimal | None:
    try:
        return None if value is None else Decimal(value).normalize()
    except InvalidOperation:
        return None


def window_start(bid: Bid) -> tuple[datetime | None, capture.Resolved]:
    """The moment the bid's late-change window opens (None = window Unknown)."""
    window = capture.resolve(bid, WINDOW_KEY)
    hours = _hours(window.value) if window.known else None
    if hours is None:
        return None, window
    return bid.due_utc - timedelta(hours=float(hours)), window


def escalate(change: ChangeEvent, rows: tuple[str, ...]) -> LateChangeDecision | None:
    """After an addendum is recorded: inside the window (or window Unknown) → a decision
    for the Bid Manager (runs in record_change()'s transaction)."""
    if change.trigger != ChangeTrigger.ADDENDUM.value:
        return None
    bid = change.bid
    start, window = window_start(bid)
    if start is not None and change.created_at < start:
        return None
    return LateChangeDecision.objects.create(
        change=change,
        bid=bid,
        window_hours="" if start is None else f"{_hours(window.value):f}",
        window_marker=window.marker.value,
        deadline=bid.due_utc,
        rows=list(rows),
        created_by_id=change.created_by_id,
    )


def decide(decision: LateChangeDecision, choice: str, *, by: User, note: str = "") -> None:
    """The Bid Manager on this bid chooses; who chose and when are recorded, once."""
    if choice not in LATE_CHANGE_CHOICES:
        raise DecisionRefused("choose one of: " + "; ".join(LATE_CHANGE_CHOICES))
    with transaction.atomic(), audit_context(person=str(by.pk), source="user", reason=choice):
        row = LateChangeDecision.objects.select_for_update().get(pk=decision.pk)
        if row.choice:
            raise DecisionRefused(f"already decided: {row.choice}")
        if not is_bid_manager(row.bid, by):
            raise DecisionRefused("only the Bid Manager on this bid decides (7.3)")
        row.choice, row.chosen_by, row.chosen_at = choice, by, timezone.now()
        row.note, row.updated_by = note.strip(), by
        row.save()
        decision.refresh_from_db()


def open_decisions(bid: Bid) -> QuerySet[LateChangeDecision]:
    """Decisions waiting for the Bid Manager (for the Approvals inbox, when it exists)."""
    return decisions(bid).filter(choice="")


def decisions(bid: Bid) -> QuerySet[LateChangeDecision]:
    return (
        LateChangeDecision.objects.filter(bid=bid)
        .select_related("change", "chosen_by")
        .order_by("created_at")
    )


def window_words(decision: LateChangeDecision) -> str:
    if not decision.window_hours:
        return f"late-change window ({decision.window_marker})"
    return f"late-change window of {decision.window_hours} hours"


@dataclass(frozen=True)
class ReviewScope:
    """What the next second review covers (7.3)."""

    full: bool  # True = the whole bid (first review, or a change with no row list)
    rows: tuple[str, ...]
    changes: int  # changes recorded since the last second review

    def words(self) -> str:
        if self.full:
            return "the whole bid"
        return "only the reopened rows: " + ", ".join(self.rows)


def review_scope(bid: Bid) -> ReviewScope:
    """7.3 "The second review then covers only the rows the change reopened": the rows the
    late addenda listed since the last second review. Any change since then that lists no
    rows (or is not a late addendum) makes it a full review: nothing is skipped."""
    last = (
        StepApproval.objects.filter(
            bid=bid, step_id=REVIEW_STEP, action=ApprovalAction.SECOND_REVIEW
        )
        .order_by("-created_at")
        .first()
    )
    if last is None:
        return ReviewScope(True, (), 0)
    changes = list(
        ChangeEvent.objects.filter(bid=bid, created_at__gt=last.created_at).order_by("created_at")
    )
    late = {d.change_id: d for d in LateChangeDecision.objects.filter(change__in=changes)}
    rows: list[str] = []
    for change in changes:
        found = late.get(change.pk)
        if found is None or not found.rows:
            return ReviewScope(True, (), len(changes))
        rows += [r for r in found.rows if r not in rows]
    return ReviewScope(not changes, tuple(rows), len(changes))


def load() -> None:
    """Connect the escalation to steps.record_change() (AppConfig.ready)."""
    steps.register_after_change(escalate)
