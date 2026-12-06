"""10.5 token budgets (B27b): the monthly install budget (4B), project budgets and the
per-connector budget; the PD-16 warning with a notice to the Administrators; refusal at 100 %;
a running job finishes the chunk in progress, then pauses and can be resumed (11.6); only an
Administrator changes a budget, with a reason and an audit entry.

DbBudgetGuard implements app.ai.contracts.BudgetGuard; pass it to Gateway(budget=...).
Usage totals come from ai_call_log (app.ai.gateway.tokens_used).
"""

import re
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING

from django.db import transaction

from app.ai.contracts import BudgetExceeded, Connector
from app.ai.gateway import tokens_used
from app.ai.models import AiBudget, AiBudgetNotice, AiConnector, BudgetKind
from app.core import defaults
from app.core.access import is_administrator, person_id
from app.core.audit import audit_context, record_event
from app.core.contracts import NotPermitted
from app.core.models import AuditKind

if TYPE_CHECKING:
    from app.core.models import User
    from app.estimating.models import Bid

WARNING_KEY = "PD-16"
_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
_FINISHING: ContextVar[bool] = ContextVar("ai_budget_finishing", default=False)


class BudgetRefused(Exception):
    """A budget change was refused (no reason, or a bad value)."""


def warning_percent() -> int:
    """The PD-16 warning level from the Defaults page.

    TODO(design): Appendix B PD-16 is stored as its sentence ("Warn at 80% of ..."); the
    first "N%" in the current value is the level (B27b Q2). No number = refuse to guess."""
    text = defaults.value(WARNING_KEY)
    found = re.search(r"(\d{1,3})\s*%", text)
    if found is None:
        raise BudgetRefused(f"{WARNING_KEY} names no warning percentage: {text!r}")
    return int(found.group(1))


def _month(now: datetime) -> tuple[datetime, datetime]:
    """TODO(design): "monthly" = the calendar month in UTC (B27a Q8)."""
    start = datetime(now.year, now.month, 1, tzinfo=UTC)
    end = datetime(now.year + (now.month == 12), now.month % 12 + 1, 1, tzinfo=UTC)
    return start, end


@dataclass(frozen=True)
class Budget:
    """One budget a call counts against, with what is used of it now."""

    label: str
    limit: int
    used: int
    period_start: datetime


def budgets_for(bid: Bid | None, connector: Connector) -> list[Budget]:
    """The budgets a call counts against (10.5): the monthly budget and the connector's,
    and the project's when there is a bid. A budget that is not set is no limit.

    TODO(design): with no monthly budget set (4B) there is no limit (B27b Q1). A project
    budget names no period: it counts all of the project's usage (B27b Q4)."""
    now = datetime.now(UTC)
    start, end = _month(now)
    found: list[Budget] = []
    monthly = AiBudget.objects.filter(kind=BudgetKind.MONTHLY).first()
    if monthly is not None:
        found.append(Budget("monthly budget", monthly.tokens, tokens_used(start, end), start))
    if connector.monthly_token_budget is not None:
        used = tokens_used(start, end, connector_id=connector.connector_id)
        label = f"monthly budget of connector {connector.name}"
        found.append(Budget(label, connector.monthly_token_budget, used, start))
    if bid is not None:
        project = AiBudget.objects.filter(kind=BudgetKind.PROJECT, project_id=bid.project_id)
        row = project.first()
        if row is not None:
            used = tokens_used(_EPOCH, datetime.max.replace(tzinfo=UTC), project_id=row.project_id)
            found.append(Budget(f"budget of project {row.project_id}", row.tokens, used, _EPOCH))
    return found


def _notify(budget: Budget, percent: int) -> None:
    """One notice to the Administrators per budget per period (10.5)."""
    AiBudgetNotice.objects.get_or_create(
        budget=budget.label,
        period_start=budget.period_start,
        defaults={"used": budget.used, "limit": budget.limit, "percent": percent},
    )


class DbBudgetGuard:
    """Satisfies app.ai.contracts.BudgetGuard.

    TODO(design): 10.5 "At 100%": a budget is used up when tokens used >= the budget; the
    pre-run estimate is not added (B27b Q3)."""

    def _reached(self, bid: Bid | None, connector: Connector) -> tuple[list[Budget], int]:
        percent = warning_percent()
        reached = [b for b in budgets_for(bid, connector) if b.used * 100 >= b.limit * percent]
        for budget in reached:
            _notify(budget, percent)
        return reached, percent

    def check(self, bid: Bid | None, connector: Connector, estimate_tokens: int) -> None:
        reached, _ = self._reached(bid, connector)
        if _FINISHING.get():
            return  # a running job finishes the chunk in progress (10.5)
        for budget in reached:
            if budget.used >= budget.limit:
                raise BudgetExceeded(
                    f"New AI tasks are refused: the {budget.label} is used up "
                    f"({budget.used} of {budget.limit} tokens). Only an Administrator can "
                    "raise it. Manual work is not affected."
                )

    def warnings(self, bid: Bid | None, connector: Connector) -> list[str]:
        reached, percent = self._reached(bid, connector)
        return [
            f"The {b.label} is at {b.used * 100 // b.limit if b.limit else 100}% "
            f"({b.used} of {b.limit} tokens; warning level {percent}%)."
            for b in reached
        ]


@contextmanager
def finishing_chunk() -> Iterator[None]:
    """Inside, budget checks do not refuse: the chunk in progress is finished (10.5)."""
    token = _FINISHING.set(True)
    try:
        yield
    finally:
        _FINISHING.reset(token)


@dataclass(frozen=True)
class JobState[C]:
    """Where a chunked job stands (11.6): resume by running .remaining again."""

    done: tuple[C, ...]
    remaining: tuple[C, ...]
    paused: str = ""  # the budget message when the job paused


def run_chunks[C](
    chunks: Sequence[C],
    step: Callable[[C], None],
    *,
    guard: DbBudgetGuard,
    bid: Bid | None,
    connector: Connector,
) -> JobState[C]:
    """Run a large job chunk by chunk (10.3, 11.6). Before each chunk the budgets are
    checked; once one is used up the job pauses after the chunk in progress.
    TODO(design): 11.6 checkpointing and the one retry of a failed chunk belong to the
    background-jobs block; this only pauses and resumes."""
    done: list[C] = []
    for index, chunk in enumerate(chunks):
        try:
            guard.check(bid, connector, 0)
        except BudgetExceeded as used_up:
            return JobState(tuple(done), tuple(chunks[index:]), str(used_up))
        with finishing_chunk():
            step(chunk)
        done.append(chunk)
    return JobState(tuple(done), ())


def set_budget(
    by: User,
    tokens: int,
    reason: str,
    *,
    project_id: str = "",
    connector: AiConnector | None = None,
) -> None:
    """Set the monthly budget, a project's budget (project_id) or a connector's monthly
    budget (connector). Only an Administrator, with a reason; the change goes to change_log
    with the reason, and to the audit log (10.5)."""
    if not is_administrator(by):
        raise NotPermitted("Only an Administrator can change an AI budget (10.5).")
    if not reason.strip():
        raise BudgetRefused("A budget change needs a reason (10.5).")
    if tokens < 0 or (project_id and connector is not None):
        raise BudgetRefused("A budget is a token count for one scope.")
    person = person_id(by)
    with transaction.atomic(), audit_context(person=person, reason=reason.strip()):
        if connector is not None:
            old: int | None = connector.monthly_token_budget
            connector.monthly_token_budget = tokens
            connector.save(update_fields=["monthly_token_budget"])
            scope = f"connector {connector.name}"
        else:
            kind = BudgetKind.PROJECT if project_id else BudgetKind.MONTHLY
            row = AiBudget.objects.filter(kind=kind, project_id=project_id).first()
            old = None if row is None else row.tokens
            if row is None:
                AiBudget.objects.create(kind=kind, project_id=project_id, tokens=tokens)
            else:
                row.tokens = tokens
                row.save(update_fields=["tokens"])
            scope = f"project {project_id}" if project_id else "monthly"
        record_event(
            AuditKind.ADMIN_ACTION,
            f"AI budget changed ({scope}): {old} -> {tokens} tokens",
            person=person,
            detail={"scope": scope, "old": old, "new": tokens, "reason": reason.strip()},
        )


def notices() -> list[AiBudgetNotice]:
    """The notices to the Administrators, newest first."""
    return list(AiBudgetNotice.objects.order_by("-at"))
