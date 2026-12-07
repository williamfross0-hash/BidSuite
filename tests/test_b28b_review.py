"""B28b: the 7.8 start rule (AT-E25), offers and the 10.4 Review panel, row by row.
SAMPLE data only; the provider is the B65 client stack over a fake transport (FakeNet)."""

import json
from collections.abc import Iterator
from pathlib import Path

import pytest
from django.db import IntegrityError, transaction
from django.urls import reverse
from pydantic import BaseModel
from test_b17b_wizard import _client
from test_b18a_steps import Team, _bid
from test_b18a_steps import team as team  # noqa: F401 (fixture)
from test_b27a_gateway import Gate, _connector
from test_b65_clients import FakeNet

from app.ai import tasks
from app.ai.clients import provider_clients
from app.ai.contracts import AiInput, AiTask, Connector, DataGateError, SlotSpec
from app.ai.gateway import Gateway
from app.ai.models import AiCallLog, AiCallLogRefused, AiOffer, AiReviewRow, Decision, StartedBy
from app.ai.prompting import Harness, TaskTemplate
from app.ai.schemas import TaskOutput, TrackedOut, uncited_not_verified
from app.core.access import DbRoleTable
from app.estimating.models import Bid, ChangeTrigger
from app.estimating.steps import record_change
from app.rules.contracts import Marker

SP = "estimating@10.1:§3,§4"


class ImpactRow(BaseModel):
    """SAMPLE EST-13 row (the real template and schema belong to B30)."""

    requirement: str
    quantity: TrackedOut


class ImpactOut(TaskOutput):
    rows: list[ImpactRow]


TEMPLATE = TaskTemplate(
    template_id="TPL-EST-13-SAMPLE",
    version="1.0",
    role="SAMPLE estimating assistant",
    task="List the SAMPLE requirements the new addendum changes.",
    system_prompt_id=SP,
    schema=ImpactOut,
    slots=(SlotSpec("addendum", "SAMPLE new addendum", "T2 document register"),),
)
TASK = AiTask("EST-13", TEMPLATE.template_id, SP, ImpactOut, False, None)
SPEC = tasks.TaskSpec(
    task=TASK,
    label="Check what the addendum changes",
    steps=(9,),
    acceptors=("Estimator", "Bid Coordinator"),
    rows_field="rows",
    build_input=lambda bid: AiInput(slots={"addendum": {"number": "SAMPLE-1"}}),
)
CITE = [{"document_id": "7", "revision": "1", "page": 3, "record": ""}]
ANSWER = {
    "rows": [
        {"requirement": "SAMPLE pipe insulation", "quantity": {"value": "40", "citations": CITE}},
        {"requirement": "SAMPLE valve tags", "quantity": {"value": "12", "citations": CITE}},
        {"requirement": "SAMPLE uncited line", "quantity": {"value": "5", "citations": []}},
    ]
}


def _gateway(team: Team, net: FakeNet, conn: Connector) -> Gateway:
    return Gateway(
        clients=provider_clients(net),
        templates={TEMPLATE.template_id: TEMPLATE},
        authority=DbRoleTable(),
        timeout_s=30,
        gate=Gate(frozenset(), str(team.compliance.pk), conn, True),
        post_processors={TASK.task_id: uncited_not_verified},
    )


@pytest.fixture
def ai(team: Team) -> Iterator[tuple[FakeNet, Connector]]:
    """EST-13 registered as a SAMPLE task, the gateway on a fake transport."""
    conn, net = _connector().as_connector(), FakeNet(content=json.dumps(ANSWER))
    # B30c: the app registers the real EST-13 and its writer; lift both for this SAMPLE run
    # and put them back afterwards.
    real_spec = tasks.TASKS.get(TASK.task_id)
    real_writer = tasks.WRITERS.pop(TASK.task_id, None)
    tasks.register(SPEC)
    tasks.set_gateway_factory(lambda: _gateway(team, net, conn))
    yield net, conn
    tasks.set_gateway_factory(None)
    tasks.TASKS.pop(TASK.task_id, None)
    if real_spec is not None:
        tasks.register(real_spec)
    if real_writer is not None:
        tasks.WRITERS[TASK.task_id] = real_writer


def _addendum(team: Team, bid: Bid) -> AiOffer:
    change = record_change(
        bid.bid_id, ChangeTrigger.ADDENDUM, by=str(team.estimator.pk), detail="SAMPLE addendum 1"
    )
    return AiOffer.objects.get(source=f"change_event:{change.pk}")


@pytest.mark.django_db
def test_at_e25_ai_tasks_start_only_on_user_action(
    team: Team, ai: tuple[FakeNet, Connector]
) -> None:
    """AT-E25: no AI call runs without a recorded user action; a new addendum shows an offer
    to run EST-13 but makes no AI call."""
    net, conn = ai
    bid = _bid(team, "SAMPLE-B28B-E25")
    assert Harness().check(TEMPLATE, {"addendum": {"number": "SAMPLE-1"}}, ()) == []

    with pytest.raises(DataGateError, match="7.8"):  # the gateway itself refuses
        _gateway(team, net, conn).run(TASK, bid, SPEC.build_input(bid), team.estimator)
    offer = _addendum(team, bid)
    record_change(
        bid.bid_id, ChangeTrigger.REVISED_DRAWING, by=str(team.estimator.pk), detail="SAMPLE"
    )
    assert (offer.task_id, offer.accepted_by) == ("EST-13", None)
    assert "SAMPLE addendum 1" in offer.reason and tasks.open_offers(bid) == [offer]
    assert AiCallLog.objects.count() == 0 and net.sent == []  # an offer, no call

    with pytest.raises(tasks.StartRefused, match="works on this step"):
        tasks.accept_offer(offer, team.outsider)
    tasks.set_gateway_factory(None)
    with pytest.raises(tasks.StartRefused, match=tasks.NOT_AVAILABLE):
        tasks.accept_offer(offer, team.estimator)
    assert AiCallLog.objects.count() == 0 and tasks.open_offers(bid) == [offer]

    tasks.set_gateway_factory(lambda: _gateway(team, net, conn))
    start = tasks.accept_offer(offer, team.estimator)
    offer.refresh_from_db()
    assert (start.how, start.offer, start.user) == (StartedBy.OFFER, offer, team.estimator)
    assert (offer.accepted_by, offer.accepted_at is not None) == (team.estimator, True)
    with pytest.raises(tasks.StartRefused, match="already accepted"):
        tasks.accept_offer(offer, team.coordinator)
    button = tasks.start_task("EST-13", bid, team.coordinator)
    assert (button.how, button.offer) == (StartedBy.BUTTON, None)
    logs = AiCallLog.objects.order_by("pk")
    assert [(log.start_id, log.user) for log in logs] == [
        (start.pk, team.estimator),
        (button.pk, team.coordinator),
    ]
    assert len(net.sent) == 2 and tasks.open_offers(bid) == []
    with pytest.raises(AiCallLogRefused):
        start.delete()

    app = Path(__file__).resolve().parents[1] / "app"
    for source in app.rglob("*.py"):  # only gateway tests may switch the rule off
        assert "require_start=False" not in source.read_text(encoding="utf-8"), source


@pytest.mark.django_db
def test_b28b_proposals_accepted_or_rejected_row_by_row(
    team: Team, ai: tuple[FakeNet, Connector]
) -> None:
    """10.4 4: each proposed row is accepted, edited or rejected on its own; acceptance
    records who and when; nothing is accepted by itself."""
    bid = _bid(team, "SAMPLE-B28B-ROWS")
    start = tasks.start_task("EST-13", bid, team.estimator)
    one, two, three = AiReviewRow.objects.filter(start=start).order_by("row_no")
    assert [r.decision for r in (one, two, three)] == [Decision.PENDING] * 3
    assert three.proposed["quantity"]["marker"] == Marker.NOT_VERIFIED  # uncited (10.4 2)
    assert tasks.accepted_rows(bid, "EST-13") == []

    with pytest.raises(tasks.DecisionRefused, match="Estimator or Bid Coordinator"):
        tasks.decide(one, team.outsider, Decision.ACCEPTED)
    tasks.decide(one, team.coordinator, Decision.ACCEPTED)
    with pytest.raises(tasks.DecisionRefused, match="does not fit"):
        tasks.decide(two, team.estimator, Decision.EDITED, {**two.proposed, "quantity": 4.5})
    edit = {**two.proposed, "quantity": {**two.proposed["quantity"], "value": "14"}}
    tasks.decide(two, team.estimator, Decision.EDITED, edit)
    tasks.decide(three, team.estimator, Decision.REJECTED)
    with pytest.raises(tasks.DecisionRefused, match="already decided"):
        tasks.decide(one, team.estimator, Decision.REJECTED)

    one, two, three = AiReviewRow.objects.filter(start=start).order_by("row_no")
    assert [(r.decision, r.decided_by) for r in (one, two, three)] == [
        (Decision.ACCEPTED, team.coordinator),
        (Decision.EDITED, team.estimator),
        (Decision.REJECTED, team.estimator),
    ]
    assert all(r.decided_at is not None for r in (one, two, three))
    assert two.proposed["quantity"]["value"] == "12"  # the AI's row is kept as proposed
    assert [r["quantity"]["value"] for r in tasks.accepted_rows(bid, "EST-13")] == ["40", "14"]
    with transaction.atomic(), pytest.raises(IntegrityError):  # a decision needs who and when
        AiReviewRow.objects.filter(pk=one.pk).update(decided_by=None)
    with pytest.raises(AiCallLogRefused):
        one.delete()


@pytest.mark.django_db
def test_b28b_review_panel_page(team: Team, ai: tuple[FakeNet, Connector]) -> None:
    """The bid's AI page: the offer's Run button, then Accept / Edit / Reject per row."""
    bid = _bid(team, "SAMPLE-B28B-PAGE")
    offer = _addendum(team, bid)
    url = reverse("bid_ai", kwargs={"bid_id": bid.bid_id})
    client = _client(team.estimator, team.estimator_secret)
    page = client.get(url).content.decode()
    assert "SAMPLE addendum 1" in page and "Run EST-13" in page and "Nothing to review" in page

    assert client.post(url, {"action": "offer", "offer": offer.pk}).status_code == 302
    page = client.get(url).content.decode()
    assert "Rows to review (3)" in page and "Not verified" in page and "page 3" in page
    assert reverse("bid_file_download", kwargs={"bid_ref": bid.bid_id, "file_id": 7}) in page
    rows = list(AiReviewRow.objects.filter(bid=bid).order_by("row_no"))
    assert client.post(url, {"action": "accept", "row": rows[0].pk}).status_code == 302
    edit = {"action": "edit", "row": rows[1].pk, "v_requirement": "SAMPLE valve tags"}
    bad = client.post(url, {**edit, "v_quantity": "not json"})
    assert bad.status_code == 400 and "enter the value as JSON" in bad.content.decode()
    quantity = json.dumps({"value": "13", "marker": "Not verified", "citations": CITE})
    assert client.post(url, {**edit, "v_quantity": quantity}).status_code == 302
    assert client.post(url, {"action": "reject", "row": rows[2].pk}).status_code == 302
    page = client.get(url).content.decode()
    assert "Rows to review (0)" in page and "Accepted with edits" in page and "Rejected" in page
    assert page.count(f"by {team.estimator.get_full_name() or team.estimator.username}") >= 3
    assert tasks.accepted_rows(bid, "EST-13")[1]["quantity"]["value"] == "13"
