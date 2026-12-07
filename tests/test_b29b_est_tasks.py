"""B29b: AI tasks EST-02 Missing inputs, EST-03 Bid/no-bid draft and EST-04 Route (design
7.8, 4D.7, 4D.4 A, 10.2a).

"Fixture corpus results match" (the B29a pattern): a SAMPLE corpus per task (the model's
answer through a fake transport and the rows the Review panel must show) is run through
tasks.start_task and compared row by row; accepted EST-02 lines join the Missing Inputs
panel, accepted EST-04 rows set the routing facts, EST-03 writes nothing. SAMPLE data only;
no real service is called.
"""

import json
from collections.abc import Iterator, Mapping

import pytest
from test_b18a_steps import Team, _bid
from test_b18a_steps import team as team  # noqa: F401 (fixture)
from test_b27a_gateway import Gate, _connector
from test_b29a_est_tasks import SOLICITATION
from test_b65_clients import FakeNet

from app.ai import esttasks, esttemplates, steponetasks, tasks
from app.ai.clients import provider_clients
from app.ai.contracts import Connector, MissingGateInputs
from app.ai.gateway import Gateway
from app.ai.models import AiReviewRow, Decision
from app.ai.prompting import Harness
from app.ai.schemas import uncited_not_verified
from app.core.access import DbRoleTable
from app.estimating.missing import missing_inputs
from app.estimating.models import Bid, BidRouting, StepApproval

CITE = [{"document_id": "D-001", "revision": "0", "page": 4, "record": ""}]
TASK_IDS = ("EST-02", "EST-03", "EST-04")

# ---- the SAMPLE fixture corpus: answer -> expected Review panel rows ------------------
CORPUS_04 = {
    "answer": {
        "answers": [
            {"field": "q1_buyer", "value": "SAMPLE: a federal civilian agency", "citations": CITE},
            {
                "field": "evaluated_price_rule",
                "value": "SAMPLE: lowest base bid (D-001 p.4)",
                "citations": CITE,
            },  # fmt: skip
            {"field": "naics_code", "value": "238220", "citations": CITE},
            {"field": "set_aside_type", "value": "Total small business", "citations": CITE},
            {"field": "subcontracting_plan_required", "value": "Maybe", "citations": CITE},
            {"field": "bid_type", "value": "Defense", "citations": CITE},
            {"field": "q4_payment", "value": "SAMPLE: progress payments", "citations": []},
        ],
        "missing_inputs": [
            {
                "field_key": "q3_delivery",
                "why_needed": "SAMPLE: delivery method not stated",
                "step": "1",
                "document_hint": "Section L",
            },  # fmt: skip
        ],
    },
    "expected": [
        ("q1_buyer", "SAMPLE: a federal civilian agency"),
        ("evaluated_price_rule", "SAMPLE: lowest base bid (D-001 p.4)"),
        ("naics_code", "238220"),
        ("set_aside_type", "Total small business"),
        ("subcontracting_plan_required", "Maybe"),
        ("bid_type", "Defense"),
        ("q4_payment", "SAMPLE: progress payments"),
    ],
}
CORPUS_02 = {
    "answer": {
        "inputs": [
            {
                "field_key": "bid_security_requirement",
                "label": "SAMPLE bid security",
                "owner": "Bid Coordinator",
                "step": 2,
                "why_needed": "SAMPLE: bond form not found",
                "document_hint": "Instructions to bidders",
                "citations": CITE,
            },  # fmt: skip
            {
                "field_key": "evaluated_price_rule",
                "label": "Evaluated-price rule",
                "step": 6,
                "why_needed": "SAMPLE: registry gap",
                "citations": [],
            },  # fmt: skip
            {
                "field_key": "site_visit_date",
                "label": "SAMPLE site visit date",
                "why_needed": "SAMPLE: not in the T3 calendar",
            },  # fmt: skip
        ]
    },
    "expected": [
        ("bid_security_requirement", 2),
        ("evaluated_price_rule", 6),
        ("site_visit_date", None),
    ],
}
CORPUS_03 = {
    "answer": {
        "reasons": [
            {
                "stance": "Bid",
                "reason": "SAMPLE: NAICS 238220 is in the company's work",
                "citations": [{"document_id": "", "record": "bid_routing.naics_code"}],
            },  # fmt: skip
            {
                "stance": "Hold",
                "reason": "SAMPLE: bonding capacity is Unknown",
                "citations": [{"document_id": "", "record": "bonding"}],
            },  # fmt: skip
        ]
    },
    "expected": [
        ("Bid", "SAMPLE: NAICS 238220 is in the company's work"),
        ("Hold", "SAMPLE: bonding capacity is Unknown"),
    ],  # fmt: skip
}


def _gateway(team: Team, net: FakeNet, conn: Connector) -> Gateway:
    return Gateway(
        clients=provider_clients(net),
        templates={**esttasks.TEMPLATES, **steponetasks.TEMPLATES},
        authority=DbRoleTable(),
        timeout_s=30,
        gate=Gate(frozenset(), str(team.compliance.pk), conn, True),
        post_processors={t: uncited_not_verified for t in TASK_IDS},
    )


@pytest.fixture
def ai(team: Team) -> Iterator[FakeNet]:
    conn, net = _connector().as_connector(), FakeNet()
    tasks.set_gateway_factory(lambda: _gateway(team, net, conn))
    yield net
    tasks.set_gateway_factory(None)
    esttasks.TEXT_SOURCES["solicitation"] = lambda bid: None


def _rows(task_id: str) -> list[AiReviewRow]:
    return list(AiReviewRow.objects.filter(task_id=task_id).order_by("pk"))


def _run(net: FakeNet, corpus: Mapping[str, object], task_id: str, bid: Bid, user: object) -> str:
    net.content = json.dumps(corpus["answer"])
    tasks.start_task(task_id, bid, user)  # type: ignore[arg-type]
    return json.dumps(net.sent[-1].body)


def test_b29b_templates_pass_the_harness() -> None:
    """10.2a "Testing": each template fills from SAMPLE fixtures with every rule present."""
    bid = {"bid_no": "SAMPLE-1"}
    fixtures = (
        (
            esttemplates.EST_02,
            {
                "bid": bid,
                "register": [{"doc_id": "D-001"}],
                "gaps": [],
                "ai_missing": [],
                "requirements": [],
            },
        ),  # fmt: skip
        (
            esttemplates.EST_03,
            {"bid": bid, "eligibility": {"licences": []}, "capacity": None, "calendar": []},
        ),  # fmt: skip
        (esttemplates.EST_04, {"bid": bid, "register": [], "solicitation": SOLICITATION}),
    )
    for template, values in fixtures:
        assert Harness().check(template, values, template.task_rules) == []
    assert esttemplates.EST_04.gate_slots == frozenset({"solicitation"})
    assert not esttemplates.EST_02.gate_slots  # 4D.7 2: its purpose is to find them
    assert set(tasks.TASKS) >= set(TASK_IDS)
    assert "EST-04" in tasks.WRITERS and "EST-02" not in tasks.WRITERS
    assert "EST-03" not in tasks.WRITERS  # no record for the reasons (TODO(design))


@pytest.mark.django_db
def test_b29b_fixture_corpus_results_match(team: Team, ai: FakeNet) -> None:
    """Done when: each SAMPLE corpus gives exactly the expected rows. EST-04 accepted rows
    set the routing facts (never the bid type); EST-02 accepted lines join the Missing
    Inputs panel; EST-03 reasons write nothing; only the 7.8 acceptor decides."""
    bid = _bid(team, "SAMPLE-B29B-1")
    before = Bid.objects.get(pk=bid.pk)

    # EST-04 Route: no solicitation text -> the gate slot stops the call (10.2a).
    with pytest.raises(MissingGateInputs):
        tasks.start_task("EST-04", bid, team.lead)
    assert _rows("EST-04") == []
    esttasks.TEXT_SOURCES["solicitation"] = lambda bid: SOLICITATION
    assert "bid bond of 5%" in _run(ai, CORPUS_04, "EST-04", bid, team.lead)
    rows = _rows("EST-04")
    got = [(r.proposed["field"], r.proposed["value"]) for r in rows]
    assert got == CORPUS_04["expected"]
    with pytest.raises(tasks.DecisionRefused, match="Contracts Lead"):
        tasks.decide(rows[0], team.manager, Decision.ACCEPTED)
    for row in rows[:4] + [rows[5]]:
        tasks.decide(row, team.lead, Decision.ACCEPTED)
    with pytest.raises(tasks.DecisionRefused, match="subcontracting_plan_required"):
        tasks.decide(rows[4], team.lead, Decision.ACCEPTED)
    rows[4].refresh_from_db()
    assert rows[4].decision == Decision.PENDING
    tasks.decide(rows[4], team.lead, Decision.EDITED, {**rows[4].proposed, "value": "No"})
    with pytest.raises(tasks.DecisionRefused, match="page citation"):
        tasks.decide(rows[6], team.lead, Decision.ACCEPTED)
    tasks.decide(rows[6], team.lead, Decision.REJECTED)
    routing = BidRouting.objects.get(bid=bid)
    assert (routing.q1_buyer, routing.evaluated_price_rule, routing.naics_code,
            routing.set_aside_type, routing.subcontracting_plan_required, routing.q4_payment) == (
        "SAMPLE: a federal civilian agency", "SAMPLE: lowest base bid (D-001 p.4)", "238220",
        "Total small business", "No", "",
    )  # fmt: skip
    after = Bid.objects.get(pk=bid.pk)  # the bid type is never set by a task (4D.4 A)
    assert (after.bid_type, after.derived_bid_type, after.bid_type_confirmed_at) == (
        before.bid_type,
        before.derived_bid_type,
        None,
    )

    # EST-02 Missing inputs: the other tasks' missing_inputs are sent (4D.7 4).
    sent = _run(ai, CORPUS_02, "EST-02", bid, team.manager)
    assert "delivery method not stated" in sent and "SAMPLE: lowest base bid" in sent
    rows = _rows("EST-02")
    assert [(r.proposed["field_key"], r.proposed["step"]) for r in rows] == CORPUS_02["expected"]
    with pytest.raises(tasks.DecisionRefused, match="Bid Manager"):
        tasks.decide(rows[0], team.lead, Decision.ACCEPTED)
    for row in rows[:2]:
        tasks.decide(row, team.manager, Decision.ACCEPTED)
    tasks.decide(rows[2], team.manager, Decision.REJECTED)
    panel = missing_inputs(bid)
    added = [e for e in panel if e.field_key == "bid_security_requirement"]
    assert len(added) == 1
    assert (added[0].owner, added[0].step, added[0].default, added[0].blocks) == (
        "Bid Coordinator", 2, "No default", False,
    )  # fmt: skip
    assert "D-001 p.4" in added[0].cite
    assert not [e for e in panel if e.why == "SAMPLE: registry gap"]  # registry key: left out
    assert not [e for e in panel if e.field_key == "site_visit_date"]  # rejected

    # EST-03 Bid/no-bid draft: reasons only; the Bid Manager decides; nothing is written.
    sent = _run(ai, CORPUS_03, "EST-03", bid, team.manager)
    assert "single_capacity" in sent and "sam_expires" in sent and "Slot: calendar" in sent
    rows = _rows("EST-03")
    assert [(r.proposed["stance"], r.proposed["reason"]) for r in rows] == CORPUS_03["expected"]
    tasks.decide(rows[0], team.manager, Decision.ACCEPTED)
    tasks.decide(rows[1], team.manager, Decision.REJECTED)
    assert [r["stance"] for r in tasks.accepted_rows(bid, "EST-03")] == ["Bid"]
    assert not StepApproval.objects.filter(bid=bid).exists()  # no decision, no status
    assert Bid.objects.get(pk=bid.pk).status == before.status
