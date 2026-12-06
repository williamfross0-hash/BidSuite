"""B27b: AI budgets (design 10.5, Appendix B PD-16, 11.6), tested through the B27a Gateway
with a fake provider client. Every value is SAMPLE."""

import pytest
from test_b18a_steps import Team, _bid
from test_b18a_steps import team as team  # noqa: F401 (fixture)
from test_b27a_gateway import TASK, FakeClient, _connector, _gateway, _ok

from app.ai.budgets import BudgetRefused, DbBudgetGuard, notices, run_chunks, set_budget
from app.ai.contracts import AiInput, BudgetExceeded, Usage
from app.ai.gateway import Gateway
from app.ai.models import AiBudgetNotice
from app.core.contracts import NotPermitted
from app.core.models import AuditEvent, AuditKind, ChangeLog

pytestmark = pytest.mark.django_db


def _call(gateway: Gateway, client: FakeClient, team: Team, bid: object, tokens: int) -> None:
    client.answers.append(_ok(usage=Usage(tokens, 0)))
    gateway.run(TASK, bid, AiInput(), team.estimator)  # type: ignore[arg-type]


def test_at_e26_ai_budget_reached(team: Team) -> None:
    """AT-E26: at 80% a warning shows (and the Administrators get one notice); at 100% a new
    task is refused; a running job pauses after its current chunk and resumes; only an
    Administrator can raise the budget, with a reason and an audit entry."""
    bid, row = _bid(team, "SAMPLE-B27B-E26"), _connector()
    conn, guard, client = row.as_connector(), DbBudgetGuard(), FakeClient([])
    gateway = _gateway(team, client, conn)
    gateway.budget = guard

    with pytest.raises(NotPermitted):
        set_budget(team.estimator, 1000, "SAMPLE")
    with pytest.raises(BudgetRefused, match="reason"):
        set_budget(team.admin, 1000, "  ")
    set_budget(team.admin, 1000, "SAMPLE install budget")

    _call(gateway, client, team, bid, 700)
    assert guard.warnings(bid, conn) == [] and not AiBudgetNotice.objects.exists()
    _call(gateway, client, team, bid, 150)  # 850 of 1000: past the PD-16 level (80%)
    assert guard.warnings(bid, conn) == [
        "The monthly budget is at 85% (850 of 1000 tokens; warning level 80%)."
    ]
    _call(gateway, client, team, bid, 200)  # 1050: used up
    assert [n.budget for n in notices()] == ["monthly budget"]  # one notice per period
    calls = client.calls
    with pytest.raises(BudgetExceeded, match="monthly budget is used up"):
        _call(gateway, client, team, bid, 1)
    assert client.calls == calls  # refused before the service is called
    client.answers.clear()

    set_budget(team.admin, 1300, "SAMPLE raise for the takeoff job")
    raised = ChangeLog.objects.get(record_type="ai.AiBudget", field="tokens", new="1300")
    assert raised.reason == "SAMPLE raise for the takeoff job"
    assert raised.person == str(team.admin.pk)
    event = AuditEvent.objects.filter(kind=AuditKind.ADMIN_ACTION).latest("at")
    assert event.detail == {
        "scope": "monthly",
        "old": 1000,
        "new": 1300,
        "reason": "SAMPLE raise for the takeoff job",
    }

    ran: list[int] = []

    def chunk(number: int) -> None:  # two calls per chunk
        _call(gateway, client, team, bid, 150)
        _call(gateway, client, team, bid, 150)
        ran.append(number)

    state = run_chunks([1, 2, 3], chunk, guard=guard, bid=bid, connector=conn)
    assert ran == [1] and state.done == (1,) and state.remaining == (2, 3)
    assert "monthly budget is used up (1350 of 1300" in state.paused
    set_budget(team.admin, 5000, "SAMPLE raise to resume")
    resumed = run_chunks(state.remaining, chunk, guard=guard, bid=bid, connector=conn)
    assert ran == [1, 2, 3] and resumed.remaining == () and resumed.paused == ""


def test_b27b_project_and_connector_budgets(team: Team) -> None:
    """A project budget counts only that project's calls; a connector budget counts every
    call through the connector; each refusal names the budget that is used up."""
    bid, row = _bid(team, "SAMPLE-B27B-PRJ"), _connector()
    guard, client = DbBudgetGuard(), FakeClient([])
    gateway = _gateway(team, client, row.as_connector())
    gateway.budget = guard
    set_budget(team.admin, 100, "SAMPLE project budget", project_id=bid.project_id)
    _call(gateway, client, team, bid, 100)
    with pytest.raises(BudgetExceeded, match=f"budget of project {bid.project_id} is used up"):
        _call(gateway, client, team, bid, 1)
    client.answers.clear()
    set_budget(team.admin, 1000, "SAMPLE project raise", project_id=bid.project_id)

    set_budget(team.admin, 120, "SAMPLE connector budget", connector=row)
    row.refresh_from_db()
    gateway = _gateway(team, client, row.as_connector())
    gateway.budget = guard
    _call(gateway, client, team, bid, 20)
    with pytest.raises(BudgetExceeded, match="monthly budget of connector SAMPLE connector"):
        _call(gateway, client, team, bid, 1)
    logged = ChangeLog.objects.get(
        record_type="ai.AiConnector", field="monthly_token_budget", new="120"
    )
    assert (logged.new, logged.reason) == ("120", "SAMPLE connector budget")
    with pytest.raises(BudgetRefused):
        set_budget(team.admin, 1, "SAMPLE", project_id="P", connector=row)
