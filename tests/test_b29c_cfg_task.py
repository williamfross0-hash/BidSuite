"""B29c: AI task CFG-01 Company setup draft, run and reviewed by the Administrator with no bid
(design 7.2, 4D.7 6, 10.2a, 10.4). AT-E24.

"Fixture corpus results match" (the B29a pattern): a SAMPLE answer through a fake transport
and the Review rows it must give, compared row by row. SAMPLE data only; no real service.
"""

import json
from collections.abc import Iterator
from typing import Any

import pytest
from django.urls import reverse
from test_b17b_wizard import _client
from test_b18a_steps import Team, _bid
from test_b18a_steps import team as team  # noqa: F401 (fixture)
from test_b27a_gateway import Gate, _connector
from test_b65_clients import FakeNet

from app.ai import cfgtask, tasks
from app.ai.clients import provider_clients
from app.ai.contracts import Connector
from app.ai.gateway import Gateway
from app.ai.models import AiCallLog, AiReviewRow, AiTaskStart, Decision
from app.ai.prompting import Harness
from app.ai.schemas import uncited_not_verified
from app.core import defaults
from app.core.access import DbRoleTable
from app.core.models import DefaultChangeRequest, RequestStatus

NOTES = "SAMPLE notes: bids follow the latest company values; one second reviewer per bid."
NOTE_CITE = [{"document_id": "", "revision": "", "page": None, "record": "notes"}]
CORPUS: dict[str, Any] = {
    "answer": {
        "proposals": [
            {
                "field_key": "Q3",
                "value": "SAMPLE: a bid always follows the latest company values",
                "basis": "SAMPLE notes",
                "citations": NOTE_CITE,
            },  # fmt: skip
            {
                "field_key": "Q1",
                "value": "SAMPLE: No, the Bid Manager may not override limits",
                "citations": NOTE_CITE,
            },  # fmt: skip
            {"field_key": "Q43", "value": "SAMPLE: One only", "citations": NOTE_CITE},
            {"field_key": "Bonding capacity", "value": "SAMPLE: 1000000", "citations": []},
            {"field_key": "Q19", "value": "SAMPLE: two lists", "citations": NOTE_CITE},
        ],
        "missing_inputs": [
            {
                "field_key": "Approval thresholds",
                "why_needed": "SAMPLE: no thresholds in the notes",
                "step": "setup",
                "document_hint": "Company settings",
            },  # fmt: skip
        ],
    },
    "expected": [
        ("Q3", "SAMPLE: a bid always follows the latest company values"),
        ("Q1", "SAMPLE: No, the Bid Manager may not override limits"),
        ("Q43", "SAMPLE: One only"),
        ("Bonding capacity", "SAMPLE: 1000000"),
        ("Q19", "SAMPLE: two lists"),
    ],
}


def _gateway(team: Team, net: FakeNet, conn: Connector) -> Gateway:
    return Gateway(
        clients=provider_clients(net),
        templates=cfgtask.TEMPLATES,
        authority=DbRoleTable(),
        timeout_s=30,
        gate=Gate(frozenset(), str(team.compliance.pk), conn, True),
        post_processors={cfgtask.TASK_ID: uncited_not_verified},
    )


@pytest.fixture
def ai(team: Team) -> Iterator[FakeNet]:
    conn, net = _connector().as_connector(), FakeNet()
    tasks.set_gateway_factory(lambda: _gateway(team, net, conn))
    yield net
    tasks.set_gateway_factory(None)


def _rows() -> list[AiReviewRow]:
    return list(AiReviewRow.objects.filter(task_id=cfgtask.TASK_ID).order_by("pk"))


def test_b29c_template_passes_the_harness() -> None:
    """10.2a "Testing": the template fills from SAMPLE fixtures with every rule present."""
    values = {
        "defaults": [{"id": "Q3", "question": "SAMPLE", "current_value": "SAMPLE", "kind": "x"}],
        "no_default": [{"name": "Bonding capacity", "marker": "Unknown"}],
        "notes": NOTES,
    }
    template = cfgtask.TEMPLATE
    assert Harness().check(template, values, template.task_rules) == []
    assert not template.gate_slots
    assert (cfgtask.CFG_01.needs_bid, cfgtask.CFG_01.max_category) == (False, None)
    assert cfgtask.TASK_ID not in tasks.TASKS  # never a bid task button


@pytest.mark.django_db
def test_at_e24_cfg01_company_setup_draft(team: Team, ai: FakeNet) -> None:
    """AT-E24: CFG-01 sends only company settings fields; its proposals change nothing until
    the Administrator accepts each; a blank field stays Unknown."""
    bid = _bid(team, "SAMPLE-B29C-BID")  # a bid exists, and none of it may be sent
    before = {r.entry.key: r.current.value for r in defaults.listing()}
    with pytest.raises(cfgtask.SetupRefused, match="Administrator"):
        cfgtask.start(team.manager, NOTES)
    assert not AiTaskStart.objects.filter(task_id=cfgtask.TASK_ID).exists()

    ai.content = json.dumps(CORPUS["answer"])
    start = cfgtask.start(team.admin, NOTES)
    assert (start.bid, start.user) == (None, team.admin)
    log = AiCallLog.objects.get(start=start)
    assert log.bid is None
    sent = json.dumps(ai.sent[-1].body)
    # Only company settings fields and the notes: three slots, no bid data.
    for slot in ("defaults", "no_default", "notes"):
        assert f"Slot: {slot}" in sent
    assert "SAMPLE notes: bids follow the latest" in sent
    assert bid.bid_no not in sent and bid.name not in sent
    assert "One shared takeoff list" not in sent  # build rules are not company fields to fill
    assert "Bonding capacity" in sent and "Unknown" in sent  # B.3 sent as Unknown

    rows = _rows()
    assert [(r.proposed["field_key"], r.proposed["value"]) for r in rows] == CORPUS["expected"]
    assert all(r.bid is None and r.decision == Decision.PENDING for r in rows)
    # Nothing changed until accepted.
    assert {r.entry.key: r.current.value for r in defaults.listing()} == before
    assert not DefaultChangeRequest.objects.exists()

    # Only an Administrator decides.
    with pytest.raises(cfgtask.SetupRefused, match="Administrator"):
        cfgtask.decide(rows[0], team.compliance, Decision.ACCEPTED)
    # A Setting takes effect when accepted.
    cfgtask.decide(rows[0], team.admin, Decision.ACCEPTED)
    assert defaults.value("Q3") == CORPUS["expected"][0][1]
    rows[0].refresh_from_db()
    assert (rows[0].decision, rows[0].decided_by) == (Decision.ACCEPTED, team.admin)
    # A Protected setting still needs a second person (4D.3).
    cfgtask.decide(rows[1], team.admin, Decision.ACCEPTED)
    assert defaults.value("Q1") == before["Q1"]
    request = DefaultChangeRequest.objects.get(key="Q1")
    assert (request.status, request.value) == (RequestStatus.PENDING, CORPUS["expected"][1][1])
    with pytest.raises(defaults.DefaultRefused):
        defaults.approve(team.admin, request.pk)
    defaults.approve(team.compliance, request.pk)
    assert defaults.value("Q1") == CORPUS["expected"][1][1]
    # Rejected: nothing written.
    cfgtask.decide(rows[2], team.admin, Decision.REJECTED)
    assert defaults.value("Q43") == before["Q43"]
    # A blank field stays Unknown: a B.3 value or a build rule cannot be filled here.
    for row, field in ((rows[3], "Bonding capacity"), (rows[4], "Q19")):
        with pytest.raises(cfgtask.SetupRefused, match=field):
            cfgtask.decide(row, team.admin, Decision.ACCEPTED)
        row.refresh_from_db()
        assert row.decision == Decision.PENDING
    assert "Bonding capacity" in defaults.no_default()
    assert defaults.value("Q19") == before["Q19"]
    with pytest.raises(cfgtask.SetupRefused, match="already decided"):
        cfgtask.decide(rows[0], team.admin, Decision.REJECTED)


@pytest.mark.django_db
def test_b29c_fixture_corpus_results_match(team: Team, ai: FakeNet) -> None:
    """Done when: the SAMPLE corpus gives exactly the expected rows; an edit is checked
    against the schema and written as edited; blank notes go as Unknown."""
    ai.content = json.dumps(CORPUS["answer"])
    cfgtask.start(team.admin, "   ")
    sent = json.dumps(ai.sent[-1].body)
    assert "Slot: notes" in sent and NOTES not in sent
    rows = _rows()
    assert [(r.proposed["field_key"], r.proposed["value"]) for r in rows] == CORPUS["expected"]
    assert [r.row_no for r in rows] == [1, 2, 3, 4, 5]
    with pytest.raises(cfgtask.SetupRefused, match="does not fit"):
        cfgtask.decide(rows[2], team.admin, Decision.EDITED, {"value": "SAMPLE"})
    cfgtask.decide(
        rows[2], team.admin, Decision.EDITED, {**rows[2].proposed, "value": "SAMPLE: Three"}
    )
    assert defaults.value("Q43") == "SAMPLE: Three"
    rows[2].refresh_from_db()
    assert rows[2].edited is not None
    assert (rows[2].decision, rows[2].edited["value"]) == (Decision.EDITED, "SAMPLE: Three")


@pytest.mark.django_db
def test_b29c_company_setup_page(team: Team, ai: FakeNet) -> None:
    """The Administrator's page: Generate with AI, assumptions Unknown, rows Not verified,
    accept; other people are refused."""
    url = reverse("company_setup_ai")
    assert _client(team.estimator, team.estimator_secret).get(url).status_code == 403
    admin = _client(team.admin, team.admin_secret)
    page = admin.get(url).content.decode()
    assert "Generate with AI" in page and "<li>Bonding capacity</li>" in page
    assert "Each stays <strong>Unknown</strong> until a person enters it" in page
    ai.content = json.dumps(CORPUS["answer"])
    response = admin.post(url, {"action": "generate", "notes": NOTES})
    assert response.status_code == 302
    page = admin.get(url).content.decode()
    assert "Not verified" in page and "Proposals to review (5)" in page
    row = _rows()[0]
    assert admin.post(url, {"action": "accept", "row": row.pk}).status_code == 302
    assert defaults.value("Q3") == CORPUS["expected"][0][1]
    refused = admin.post(url, {"action": "accept", "row": _rows()[3].pk})
    assert refused.status_code == 400 and "own Company settings page" in refused.content.decode()
