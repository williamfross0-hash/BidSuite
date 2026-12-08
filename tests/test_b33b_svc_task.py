"""B33b: AI task SVC-01, service-quote requirements and flowdowns (design 7.11 step 2, 9.6,
10.2a, 4D.7). SAMPLE data only: no real customer, RFQ, part, specification, rate or price.

Done when: AT-S1 passes ("An RFQ requiring FAI and oxygen cleaning yields T1 rows, an FAI
deliverable and priced steps; missing spec stays Unknown") and the SVC-01 fixture corpus
(SAMPLE RFQ text, model answer through a fake transport, expected Review rows) matches.
"""

import json
from collections.abc import Iterator
from decimal import Decimal

import pytest
from test_b18a_steps import Team, _bid
from test_b19a_grids import _doc, _file
from test_b27a_gateway import Gate, _connector
from test_b33a_service_lines import FULL, TEXTS, _quote, _t
from test_b65_clients import FakeNet

from app.ai import esttemplates, svctask, tasks
from app.ai.clients import provider_clients
from app.ai.contracts import Connector, MissingGateInputs
from app.ai.gateway import Gateway
from app.ai.models import AiCallLog, AiReviewRow, Decision
from app.ai.prompting import Harness
from app.ai.schemas import uncited_not_verified
from app.core.access import DbRoleTable
from app.estimating.models import Bid, ComplianceReq, ComplianceReqItem
from app.rules.tracked import Tracked
from app.servicequote import deliverables, lines
from app.servicequote.contracts import TEXT_COLUMNS, Deliverable, LineInputs
from app.servicequote.models import ServiceLine


@pytest.fixture
def team() -> Team:
    return Team()


RFQ = {
    "D-001": {
        "1": "SAMPLE PO clause Q1: seller shall hold an AS9100 quality system.",
        "2": "SAMPLE: clean valve bodies for oxygen service per buyer specification.",
        "3": "SAMPLE: AS9102 FAI with first lot; hydrostatic test report with each lot.",
        "4": "SAMPLE: bag and cap each part.",
    }
}


def _cite(page: int | None) -> list[dict[str, object]]:
    return [{"document_id": "D-001", "revision": "0", "page": page, "record": ""}]


def _req(
    req_id: str, page: int | None, text: str, items: list[str], deliverable: str = ""
) -> dict[str, object]:
    return {
        "req_id": req_id,
        "source_doc_id": "D-001",
        "section_page_clause": f"SAMPLE p.{page}",
        "obligation": text,
        "due_phase": "Performance",
        "item_ids": items,
        "deliverable": deliverable,
        "citations": _cite(page),
    }


# ---- the SAMPLE fixture corpus: answer -> expected Review panel rows ------------------
CORPUS = {
    "answer": {
        "requirements": [
            _req("SQ-001", 1, "SAMPLE: hold an AS9100 quality system", []),
            _req("SQ-002", 2, "SAMPLE: clean for oxygen service per buyer spec", ["SVC-0001"]),
            _req("SQ-003", 3, "SAMPLE: AS9102 FAI with first lot", ["SVC-0001"], "FAI"),
            _req("SQ-004", 3, "SAMPLE: hydrostatic test report", ["SVC-0002"], "Test Report"),
            _req("SQ-005", None, "SAMPLE: bag and cap each part", ["SVC-0001"]),
            _req("SQ-006", 3, "SAMPLE: gold certificate", ["SVC-0001"], "Gold"),
        ],
        "missing_inputs": [
            {
                "field_key": "SVC-0001 customer_spec",
                "why_needed": "SAMPLE: spec not named",
                "step": "1",
                "document_hint": "D-001 p.2",
            },  # fmt: skip
        ],
    },
    "expected": [
        ("SQ-001", "", []),
        ("SQ-002", "", ["SVC-0001"]),
        ("SQ-003", "FAI", ["SVC-0001"]),
        ("SQ-004", "Test Report", ["SVC-0002"]),
        ("SQ-005", "", ["SVC-0001"]),
        ("SQ-006", "Gold", ["SVC-0001"]),
    ],
}


def _gateway(team: Team, net: FakeNet, conn: Connector) -> Gateway:
    return Gateway(
        clients=provider_clients(net),
        templates=dict(svctask.TEMPLATES),
        authority=DbRoleTable(),
        timeout_s=30,
        gate=Gate(frozenset(), str(team.compliance.pk), conn, True),
        post_processors={"SVC-01": uncited_not_verified},
    )


@pytest.fixture
def ai(team: Team) -> Iterator[FakeNet]:
    conn, net = _connector().as_connector(), FakeNet()
    tasks.set_gateway_factory(lambda: _gateway(team, net, conn))
    yield net
    tasks.set_gateway_factory(None)
    svctask.TEXT_SOURCES["rfq"] = lambda bid: None


def _rows() -> list[AiReviewRow]:
    return list(AiReviewRow.objects.filter(task_id="SVC-01").order_by("pk"))


def _sample_quote(team: Team, bid_no: str) -> Bid:
    """A SAMPLE quote: the RFQ as T2 D-001; SVC-0001 an oxygen-clean line with the customer
    spec not given (Unknown) and every cost entered; SVC-0002 a hydrostatic line whose
    documentation cost is not entered yet (Unknown)."""
    bid = _quote(team, bid_no)
    _doc(bid, "D-001", _file(bid, "SAMPLE-RFQ.pdf", team.estimator), team.estimator,
         title="SAMPLE RFQ", revision="0")  # fmt: skip
    oxygen = LineInputs(TEXTS | {"customer_spec": "", "documentation": "CoC"}, FULL)
    lines.save_line(bid, None, oxygen, by=team.estimator)
    hydro_texts = TEXTS | {"part": "SAMPLE manifold", "process": "Critical Clean",
                           "documentation": ""}  # fmt: skip
    hydro = {**FULL, "documentation_cost": Tracked.unknown("not entered")}
    lines.save_line(bid, None, LineInputs(hydro_texts, hydro), by=team.estimator)
    return bid


def test_b33b_template_passes_the_harness() -> None:
    """10.2a "Testing": SVC-01's template fills from SAMPLE fixtures with every rule present."""
    fixtures: dict[str, object] = {
        "bid": {"bid_no": "SAMPLE-1"},
        "quote": {"customer": "SAMPLE Customer"},
        "register": [{"doc_id": "D-001"}],
        "rfq": RFQ,
        "lines": [{"item_id": "SVC-0001", "process": "Oxygen Clean"}],
        "existing": [],
    }
    template = esttemplates.SVC_01
    assert Harness().check(template, fixtures, template.task_rules) == []
    assert template.gate_slots == frozenset({"rfq"})
    assert "SVC-01" in tasks.TASKS and "SVC-01" in tasks.WRITERS


@pytest.mark.django_db
def test_at_s1_service_quote(team: Team, ai: FakeNet) -> None:
    """AT-S1 and the SVC-01 fixture corpus: an RFQ requiring FAI and oxygen cleaning yields T1
    rows, an FAI deliverable and priced steps; the missing spec stays Unknown."""
    bid = _sample_quote(team, "SAMPLE-B33B-1")

    # No RFQ text: the gate slot stops the call (10.2a); nothing is proposed.
    with pytest.raises(MissingGateInputs):
        tasks.start_task("SVC-01", bid, team.coordinator)
    assert _rows() == []

    svctask.TEXT_SOURCES["rfq"] = lambda bid: RFQ
    ai.content = json.dumps(CORPUS["answer"])
    tasks.start_task("SVC-01", bid, team.coordinator)
    sent = json.dumps(ai.sent[-1].body)
    assert "SAMPLE: clean valve bodies for oxygen service" in sent and "SVC-0002" in sent
    assert '\\"customer_spec\\": {\\"marker\\": \\"Unknown\\", \\"value\\": null}' in sent
    log = AiCallLog.objects.filter(bid=bid, task_id="SVC-01").latest("pk")
    assert "customer_spec" in json.dumps(log.output)  # the model's missing input is kept

    rows = _rows()
    got = [(r.proposed["req_id"], r.proposed["deliverable"], r.proposed["item_ids"]) for r in rows]
    assert got == CORPUS["expected"]  # fixture results match
    assert ComplianceReq.objects.filter(bid=bid).count() == 0  # nothing until accepted

    for row in rows[:4]:
        tasks.decide(row, team.coordinator, Decision.ACCEPTED)
    with pytest.raises(tasks.DecisionRefused, match="page citation"):
        tasks.decide(rows[4], team.coordinator, Decision.ACCEPTED)
    with pytest.raises(tasks.DecisionRefused, match="Deliverable must be one of"):
        tasks.decide(rows[5], team.coordinator, Decision.ACCEPTED)
    tasks.decide(rows[4], team.coordinator, Decision.REJECTED)
    tasks.decide(rows[5], team.coordinator, Decision.REJECTED)

    # T1 rows, Not verified, linked to the quote lines.
    reqs = ComplianceReq.objects.filter(bid=bid).order_by("req_id")
    assert [(r.req_id, r.applicability) for r in reqs] == [
        (f"SQ-00{n}", "Not verified") for n in (1, 2, 3, 4)
    ]
    links = ComplianceReqItem.objects.filter(bid=bid).order_by("req_id")
    assert [(link.req_id, link.item_id) for link in links] == [
        ("SQ-002", "SVC-0001"), ("SQ-003", "SVC-0001"), ("SQ-004", "SVC-0002"),
    ]  # fmt: skip

    # The FAI deliverable on the oxygen-clean line, priced in X; the step stays priced.
    found = deliverables.deliverables(bid)
    assert [(d.item_id, d.deliverables, d.req_ids) for d in found] == [
        ("SVC-0001", ("CoC", "FAI"), ("SQ-002", "SQ-003")),
        ("SVC-0002", ("Test Report",), ("SQ-004",)),
    ]
    assert found[0].documentation_cost.value == Decimal("15")
    oxygen = ServiceLine.objects.get(bid=bid, item_id="SVC-0001")
    assert oxygen.process == "Oxygen Clean"
    assert lines.tracked(oxygen, "line_total").value == Decimal("305")  # Q..AA kept

    # The test report is not priced yet: the line stays Unknown, never 0, until X is entered.
    hydro = ServiceLine.objects.get(bid=bid, item_id="SVC-0002")
    assert lines.tracked(hydro, "line_total").value is None
    assert found[1].documentation_cost.value is None
    texts = {n: getattr(hydro, n) for n in TEXT_COLUMNS}
    priced = {**FULL, "documentation_cost": _t("40")}
    lines.save_line(bid, "SVC-0002", LineInputs(texts, priced), by=team.estimator)
    hydro.refresh_from_db()
    assert lines.tracked(hydro, "line_total").value == Decimal("330")

    # The missing customer spec stays Unknown: SVC-01 wrote no spec.
    assert oxygen.customer_spec == ""
    assert "Required Specification" in lines.unknown_intake(oxygen)


@pytest.mark.django_db
def test_b33b_refusals(team: Team, ai: FakeNet) -> None:
    """SVC-01 needs a service quote; a deliverable needs its lines; lines must be the
    quote's; an edited row is checked again; a refused row writes nothing."""
    plain = _bid(team, "SAMPLE-B33B-2")
    with pytest.raises(tasks.StartRefused, match="service quote"):
        tasks.start_task("SVC-01", plain, team.coordinator)

    bid = _sample_quote(team, "SAMPLE-B33B-3")
    svctask.TEXT_SOURCES["rfq"] = lambda bid: RFQ
    answer = {"requirements": [
        _req("SQ-010", 3, "SAMPLE: FAI", [], "FAI"),
        _req("SQ-011", 3, "SAMPLE: CoC", ["SVC-9999"], "CoC"),
    ]}  # fmt: skip
    ai.content = json.dumps(answer)
    tasks.start_task("SVC-01", bid, team.coordinator)
    first, second = _rows()
    with pytest.raises(tasks.DecisionRefused, match="needs the quote lines"):
        tasks.decide(first, team.coordinator, Decision.ACCEPTED)
    with pytest.raises(tasks.DecisionRefused, match="Not a line of this quote"):
        tasks.decide(second, team.coordinator, Decision.ACCEPTED)
    assert ComplianceReq.objects.filter(bid=bid).count() == 0
    with pytest.raises(tasks.DecisionRefused, match="Bid Coordinator"):
        tasks.decide(first, team.outsider, Decision.ACCEPTED)

    edited = {**first.proposed, "item_ids": ["SVC-0002"]}
    tasks.decide(first, team.coordinator, Decision.EDITED, edited)
    hydro = ServiceLine.objects.get(bid=bid, item_id="SVC-0002")
    assert hydro.documentation == "FAI"
    assert ComplianceReq.objects.get(bid=bid, req_id="SQ-010").applicability == "Not verified"
    # Adding a deliverable the line already lists changes nothing.
    assert not deliverables.add_deliverable(bid, "SVC-0002", Deliverable.FAI,
                                            by=team.coordinator)  # fmt: skip
