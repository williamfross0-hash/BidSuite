"""B30a: AI tasks EST-06 Legal screen, EST-07 Scope map and EST-08 Quote extract (design
7.8, 10.2a, 5.5, 10.4).

"Fixture corpus results match" (the B29a pattern): a SAMPLE corpus per task (the model's
answer through a fake transport and the rows the Review panel must show) is run through
tasks.start_task and compared row by row; accepted rows write the task's own record
(regulatory_check, T5 Bid Item/CLIN, T7 quote_level), refused rows stay Pending, and no task
sets an approval, a status, a selection or an adjustment. SAMPLE data only; no real service.
"""

import json
from collections.abc import Iterator, Mapping
from typing import Any

import pytest
from test_b18a_steps import Team, _bid
from test_b19a_grids import _doc, _file
from test_b20b_estimate_grid import _est_row, _item
from test_b20b_estimate_grid import team as team  # noqa: F401 (fixture)
from test_b27a_gateway import Gate, _connector
from test_b65_clients import FakeNet

from app.ai import esttemplates, midtasks, tasks
from app.ai.clients import provider_clients
from app.ai.contracts import Connector, DataGateError, MissingGateInputs
from app.ai.gateway import Gateway
from app.ai.models import AiOffer, AiReviewRow, Decision
from app.ai.prompting import Harness
from app.ai.schemas import uncited_not_verified
from app.ai.schemas.estimating import QuoteRow
from app.core.access import DbRoleTable
from app.estimating import grids, regulatory
from app.estimating.models import (
    Bid,
    EstimateLine,
    LevelAdjustment,
    QuoteLevel,
    RegulatoryCheck,
    StepApproval,
)
from app.rules.categories import InformationCategory
from app.rules.contracts import Marker
from app.rules.tracked import Tracked

QUOTES = InformationCategory.PROPRIETARY_QUOTES

TASK_IDS = ("EST-06", "EST-07", "EST-08")
T1 = [{"document_id": "", "revision": "", "page": None, "record": "T1 R-001"}]
QP1 = [{"document_id": "D-009", "revision": "0", "page": 1, "record": ""}]
QUOTE_TEXT = "SAMPLE quote D-009 p.1: SAMPLE Supplier A, total 1000.00, excludes insulation"

# ---- the SAMPLE fixture corpus: answer -> expected Review panel rows ------------------
CORPUS_06: dict[str, Any] = {
    "answer": {
        "screens": [
            {
                "subject_type": "Clause",
                "citation": "SAMPLE clause 52.000-1",
                "req_id": "R-001",
                "material": "Y",
                "reason": "SAMPLE: T1 R-001 cites it",
                "citations": T1,
            },
            {
                "subject_type": "Threshold",
                "citation": "SAMPLE threshold section 0.0",
                "material": "Unknown",
                "reason": "SAMPLE: Federal bid type",
                "citations": T1,
            },
            {
                "subject_type": "Clause",
                "citation": "SAMPLE clause 52.000-2",
                "req_id": "R-404",
                "reason": "SAMPLE: no such T1 row",
                "citations": T1,
            },
        ],  # fmt: skip
        "missing_inputs": [],
    },
    "expected": [
        ("Clause", "SAMPLE clause 52.000-1", "R-001", "Y"),
        ("Threshold", "SAMPLE threshold section 0.0", "", "Unknown"),
        ("Clause", "SAMPLE clause 52.000-2", "R-404", "Unknown"),
    ],
}
CORPUS_07: dict[str, Any] = {
    "answer": {
        "mappings": [
            {
                "item_id": "MP-EST-0001",
                "bid_item": "0001",
                "reason": "SAMPLE: piping",
                "citations": [{"document_id": "", "record": "T10 0001"}],
            },
            {"item_id": "MP-EST-0002", "bid_item": "", "reason": "SAMPLE: no bid line fits"},
            {"item_id": "MP-EST-0404", "bid_item": "0002", "reason": "SAMPLE: not a T5 line"},
        ],  # fmt: skip
        "missing_inputs": [],
    },
    "expected": [("MP-EST-0001", "0001"), ("MP-EST-0002", ""), ("MP-EST-0404", "0002")],
}
CORPUS_08: dict[str, Any] = {
    "answer": {
        "quotes": [
            {
                "level_id": "L-001",
                "bidder": "SAMPLE Supplier A",
                "work_package": "SAMPLE-PIPE",
                "quote_ref": "SAMPLE-Q-1",
                "as_of": "2026-11-02",
                "original_amount": {"value": "1000.00", "citations": QP1},
                "freight": {"value": "50.00", "citations": []},
                "scope_in": "SAMPLE: pipe and fittings",
                "scope_out": "SAMPLE: no insulation",
                "citations": QP1,
            },
        ],  # fmt: skip
        "missing_inputs": [
            {
                "field_key": "quote_expires",
                "why_needed": "SAMPLE: not stated",
                "step": "5",
                "document_hint": "D-009 p.1",
            }
        ],
    },
    "expected": [("L-001", "SAMPLE Supplier A", "1000.00", "", "Not verified", "Unknown")],
}


def _gateway(team: Team, net: FakeNet, conn: Connector) -> Gateway:
    return Gateway(
        clients=provider_clients(net),
        templates=dict(midtasks.TEMPLATES),
        authority=DbRoleTable(),
        timeout_s=30,
        gate=Gate(frozenset({QUOTES}), str(team.compliance.pk), conn, True),
        post_processors={t: uncited_not_verified for t in TASK_IDS},
    )


@pytest.fixture
def ai(team: Team) -> Iterator[FakeNet]:
    conn, net = _connector().as_connector(), FakeNet()
    tasks.set_gateway_factory(lambda: _gateway(team, net, conn))
    yield net
    tasks.set_gateway_factory(None)
    midtasks.QUOTE_TEXT["quote"] = lambda bid, doc: None


def _rows(task_id: str) -> list[AiReviewRow]:
    return list(AiReviewRow.objects.filter(task_id=task_id).order_by("pk"))


def _run(net: FakeNet, corpus: Mapping[str, Any], task_id: str, bid: Bid, user: Any) -> str:
    net.content = json.dumps(corpus["answer"])
    tasks.start_task(task_id, bid, user)
    return json.dumps(net.sent[-1].body)


def test_b30a_templates_pass_the_harness() -> None:
    """10.2a "Testing": each template fills from SAMPLE fixtures with every rule present."""
    bid = {"bid_no": "SAMPLE-1"}
    fixtures = (
        (
            esttemplates.EST_06,
            {"bid": bid, "triggers": {"bid_type": "Federal"}, "requirements": [], "existing": []},
        ),  # fmt: skip
        (esttemplates.EST_07, {"bid": bid, "items": [], "bid_form": []}),
        (
            esttemplates.EST_08,
            {"bid": bid, "document": {"doc_id": "D-009"}, "quote": QUOTE_TEXT, "packages": {}},
        ),  # fmt: skip
    )
    for template, values in fixtures:
        assert Harness().check(template, values, template.task_rules) == []
    assert esttemplates.EST_08.gate_slots == frozenset({"quote"})
    assert set(tasks.TASKS) >= set(TASK_IDS) and set(tasks.WRITERS) >= set(TASK_IDS)
    assert esttemplates.NO_TOTALS in esttemplates.EST_07.task_rules + esttemplates.EST_08.task_rules
    for field in ("selected", "selection_reason", "adj_amount", "leveled_amount"):
        assert field not in QuoteRow.model_fields


@pytest.mark.django_db
def test_b30a_fixture_corpus_results_match(team: Team, ai: FakeNet) -> None:
    """Done when: each SAMPLE corpus gives exactly the expected rows, and the 7.8 acceptor's
    accepted rows write the task's own record; refusals stay Pending."""
    bid = _bid(team, "SAMPLE-B30A-1")
    before = Bid.objects.get(pk=bid.pk)
    grids.save_row(grids.GRIDS["compliance"], bid, team.estimator, {
        "req_id": "R-001", "obligation": "SAMPLE obligation", "applicability": "Not verified",
        "section_page_clause": "SAMPLE 1.1"})  # fmt: skip

    # EST-06 Legal screen: T1 rows and triggers sent; screens become regulatory checks.
    sent = _run(ai, CORPUS_06, "EST-06", bid, team.lead)
    assert "SAMPLE obligation" in sent and "Slot: triggers" in sent and "dfars_clauses" in sent
    rows = _rows("EST-06")
    got = [(r.proposed["subject_type"], r.proposed["citation"], r.proposed["req_id"],
            r.proposed["material"]) for r in rows]  # fmt: skip
    assert got == CORPUS_06["expected"]
    with pytest.raises(tasks.DecisionRefused, match="Contracts Lead"):
        tasks.decide(rows[0], team.estimator, Decision.ACCEPTED)
    tasks.decide(rows[0], team.lead, Decision.ACCEPTED)
    tasks.decide(rows[1], team.lead, Decision.ACCEPTED)
    with pytest.raises(tasks.DecisionRefused, match="R-404"):
        tasks.decide(rows[2], team.lead, Decision.ACCEPTED)
    rows[2].refresh_from_db()
    assert rows[2].decision == Decision.PENDING
    checks = list(RegulatoryCheck.objects.filter(bid=bid).order_by("subject_type"))
    assert [(c.subject_type, c.citation, c.req_id, c.material) for c in checks] == [
        ("Clause", "SAMPLE clause 52.000-1", "R-001", "Y"),
        ("Threshold", "SAMPLE threshold section 0.0", "", "Unknown"),
    ]
    assert all(regulatory.state(c)[0] == Marker.NOT_VERIFIED for c in checks)  # 4D.4 D

    # EST-07 Scope map: accepted mappings set T5 Bid Item/CLIN; unmapped writes nothing.
    for item_id in ("MP-EST-0001", "MP-EST-0002"):
        _item(bid, team, item_id)
        grids.save_row(
            grids.GRIDS["estimate"], bid, team.estimator, _est_row(team, item_id=item_id)
        )
    sent = _run(ai, CORPUS_07, "EST-07", bid, team.estimator)
    assert "MP-EST-0002" in sent and "Slot: bid_form" in sent
    rows = _rows("EST-07")
    assert [(r.proposed["item_id"], r.proposed["bid_item"]) for r in rows] == CORPUS_07["expected"]
    with pytest.raises(tasks.DecisionRefused, match="Estimator"):
        tasks.decide(rows[0], team.outsider, Decision.ACCEPTED)
    tasks.decide(rows[0], team.estimator, Decision.ACCEPTED)
    tasks.decide(rows[1], team.estimator, Decision.ACCEPTED)
    with pytest.raises(tasks.DecisionRefused, match="MP-EST-0404"):
        tasks.decide(rows[2], team.estimator, Decision.ACCEPTED)
    lines = {e.item_id: e for e in EstimateLine.objects.filter(bid=bid)}
    assert (lines["MP-EST-0001"].bid_item, lines["MP-EST-0002"].bid_item) == ("0001", "")
    assert lines["MP-EST-0001"].description == "SAMPLE carbon steel pipe, welded"  # kept

    # EST-08 Quote extract: a T2 Quote row offers it (no AI call); one quote per request.
    calls = len(ai.sent)
    quote = _doc(bid, "D-009", _file(bid, "SAMPLE-quote.pdf", team.coordinator),
                 team.coordinator, document_type="Quote", received_from="SAMPLE Supplier A",
                 title="SAMPLE quote")  # fmt: skip
    _doc(bid, "D-010", _file(bid, "SAMPLE-spec.pdf", team.coordinator), team.coordinator,
         document_type="Specification")  # fmt: skip
    (offer,) = AiOffer.objects.filter(bid=bid, task_id="EST-08")
    assert offer.source == f"document:{bid.bid_id}:D-009" and len(ai.sent) == calls
    with pytest.raises(MissingGateInputs):  # a button start names no quote (gate slot)
        tasks.start_task("EST-08", bid, team.estimator)
    with pytest.raises(MissingGateInputs):  # no text extraction yet (B29a)
        tasks.accept_offer(offer, team.estimator)
    assert _rows("EST-08") == [] and len(ai.sent) == calls
    assert quote.document_type == "Quote"
    after = Bid.objects.get(pk=bid.pk)  # no task sets a status or an approval (7.8)
    assert (after.status, after.bid_type) == (before.status, before.bid_type)
    assert not StepApproval.objects.filter(bid=bid).exists()


@pytest.mark.django_db
def test_b30a_quote_extract_writes_t7(team: Team, ai: FakeNet) -> None:
    """EST-08 accepted: a T7 quote_level row with the cited quote file as the original; the
    uncited freight is Not verified and refused until cited or blanked; never selected, no
    adjustment; another supplier's quote is never in the request (5.5)."""
    bid = _bid(team, "SAMPLE-B30A-2")
    quote = _doc(
        bid,
        "D-009",
        _file(bid, "SAMPLE-quote.pdf", team.coordinator),
        team.coordinator,
        document_type="quote",
        received_from="SAMPLE Supplier A",
    )
    _doc(bid, "D-011", _file(bid, "SAMPLE-quote-b.pdf", team.coordinator), team.coordinator,
         document_type="Quote", received_from="SAMPLE Supplier B")  # fmt: skip
    offers = {o.source: o for o in AiOffer.objects.filter(bid=bid, task_id="EST-08")}
    assert len(offers) == 2
    midtasks.QUOTE_TEXT["quote"] = lambda b, doc: QUOTE_TEXT if doc.doc_id == "D-009" else None
    ai.content = json.dumps(CORPUS_08["answer"])
    tasks.accept_offer(offers[f"document:{bid.bid_id}:D-009"], team.estimator)
    sent = json.dumps(ai.sent[-1].body)
    assert QUOTE_TEXT in sent and "SAMPLE Supplier B" not in sent and "D-011" not in sent
    (row,) = _rows("EST-08")
    p = row.proposed
    got = [
        (
            p["level_id"],
            p["bidder"],
            p["original_amount"]["value"],
            p["original_amount"]["marker"],
            p["freight"]["marker"],
            p["tax"]["marker"],
        )
    ]
    assert got == CORPUS_08["expected"]
    with pytest.raises(tasks.DecisionRefused, match="freight needs a citation"):
        tasks.decide(row, team.estimator, Decision.ACCEPTED)
    row.refresh_from_db()
    assert row.decision == Decision.PENDING and not QuoteLevel.objects.filter(bid=bid).exists()
    edited = {**p, "freight": {"value": None, "marker": "Unknown", "citations": []}}
    tasks.decide(row, team.estimator, Decision.EDITED, edited)
    level = QuoteLevel.objects.get(bid=bid, level_id="L-001")
    assert (level.bidder, level.scope_out, level.original_attachment_id) == (
        "SAMPLE Supplier A",
        "SAMPLE: no insulation",
        quote.attachment_id,
    )
    amount: Tracked = getattr(level, "original_amount")  # noqa: B009
    freight: Tracked = getattr(level, "freight")  # noqa: B009
    assert (str(amount.value), amount.marker, freight.marker) == (
        "1000.0000",
        Marker.NONE,
        Marker.UNKNOWN,
    )
    assert level.selected is None and not LevelAdjustment.objects.filter(bid=bid).exists()
    assert not StepApproval.objects.filter(bid=bid).exists()


@pytest.mark.django_db
def test_b30a_quote_needs_its_supplier_alone(team: Team, ai: FakeNet) -> None:
    """5.5: an EST-08 request about one supplier carrying another supplier's quote is refused
    by the gateway; the input names only the offered quote's supplier."""
    bid = _bid(team, "SAMPLE-B30A-3")
    _doc(bid, "D-009", _file(bid, "SAMPLE-quote.pdf", team.coordinator), team.coordinator,
         document_type="Quote", received_from="SAMPLE Supplier A")  # fmt: skip
    (offer,) = AiOffer.objects.filter(bid=bid, task_id="EST-08")
    midtasks.QUOTE_TEXT["quote"] = lambda b, doc: QUOTE_TEXT
    original = midtasks.input_08

    def mixed(b: Bid) -> Any:
        base = original(b)
        assert (base.supplier, base.quote_suppliers) == (
            "SAMPLE Supplier A",
            ("SAMPLE Supplier A",),
        )
        return type(base)(
            **{**base.__dict__, "quote_suppliers": ("SAMPLE Supplier A", "SAMPLE Supplier B")}
        )

    spec = tasks.TASKS["EST-08"]
    tasks.register(
        tasks.TaskSpec(spec.task, spec.label, spec.steps, spec.acceptors, spec.rows_field, mixed)
    )
    try:
        with pytest.raises(DataGateError):
            tasks.accept_offer(offer, team.estimator)
    finally:
        tasks.register(spec)
    assert _rows("EST-08") == []
