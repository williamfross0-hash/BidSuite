"""B30b: AI tasks EST-09 Leveling compare, EST-10 Basis draft and EST-11 Challenge (design
7.8, 10.2a, 5.5, 5.6, 10.4).

"Fixture corpus results match" (the B29a pattern): a SAMPLE corpus per task (the model's
answer through a fake transport and the rows the Review panel must show) is run through
tasks.start_task (or the offer) and compared row by row; accepted rows write the task's own
record (level_adjustment and T7 Gap/Overlap Note, T5 Basis Notes; EST-11 none), refused rows
stay Pending, and no task sets an approval, a status, a selection or a price. The program
works out every EST-11 effect. SAMPLE data only; no real service.
"""

import json
from collections.abc import Iterator, Mapping
from decimal import Decimal
from typing import Any

import pytest
from test_b18a_steps import Team, _bid
from test_b19a_grids import _file
from test_b20b_estimate_grid import _est_row, _item
from test_b20b_estimate_grid import team as team  # noqa: F401 (fixture)
from test_b22_quotes import _quote
from test_b27a_gateway import Gate, _connector
from test_b65_clients import FakeNet

from app.ai import esttemplates, latetasks, tasks
from app.ai.clients import provider_clients
from app.ai.contracts import Connector, MissingGateInputs
from app.ai.gateway import Gateway
from app.ai.models import AiOffer, AiReviewRow, Decision
from app.ai.prompting import Harness, TaskTemplate
from app.ai.schemas import uncited_not_verified
from app.ai.schemas.estimating import BasisRow, ChallengeRow, LevelRow
from app.core.access import DbRoleTable
from app.estimating import grids
from app.estimating.models import Bid, EstimateLine, LevelAdjustment, QuoteLevel, StepApproval
from app.estimating.reconcile import tracked
from app.rules.categories import InformationCategory
from app.rules.contracts import Marker
from app.rules.tracked import Tracked, total

TASK_IDS = ("EST-09", "EST-10", "EST-11")
T7 = [{"document_id": "", "revision": "", "page": None, "record": "T7 L-001"}]
T5 = [{"document_id": "", "revision": "", "page": None, "record": "T5 MP-EST-0001"}]
HIST = [{"document_id": "", "revision": "", "page": None, "record": "SAMPLE history H-1"}]
PIPE = "SAMPLE-PIPE"

# ---- the SAMPLE fixture corpus: answer -> expected Review panel rows ------------------
CORPUS_09: dict[str, Any] = {
    "answer": {
        "findings": [
            {
                "level_id": "L-001",
                "kind": "Gap",
                "description": "SAMPLE: insulation excluded",
                "citations": T7,
            },
            {
                "level_id": "L-001",
                "kind": "Adjustment",
                "adj_id": "A-001",
                "description": "SAMPLE: add insulation",
                "amount": {"value": "250.00", "citations": T5},
                "basis": "SAMPLE: in package scope",
                "citations": T7,
            },
            {
                "level_id": "L-001",
                "kind": "Adjustment",
                "adj_id": "A-002",
                "description": "SAMPLE: hangers",
                "amount": {"value": "75.00", "citations": []},
                "basis": "SAMPLE: guess",
                "citations": T7,
            },
            {"level_id": "L-404", "kind": "Overlap", "description": "SAMPLE: no such quote"},
        ],  # fmt: skip
        "missing_inputs": [],
    },
    "expected": [
        ("L-001", "Gap", "", "Unknown"),
        ("L-001", "Adjustment", "A-001", ""),
        ("L-001", "Adjustment", "A-002", "Not verified"),
        ("L-404", "Overlap", "", "Unknown"),
    ],
}
CORPUS_10: dict[str, Any] = {
    "answer": {
        "notes": [
            {
                "item_id": "MP-EST-0001",
                "basis_notes": "SAMPLE: 120 LF calculated, sheet M-101",
                "citations": T5,
            },
            {"item_id": "MP-EST-0002", "basis_notes": "SAMPLE: second line"},
            {"item_id": "MP-EST-0404", "basis_notes": "SAMPLE: not a T5 line"},
        ],  # fmt: skip
        "missing_inputs": [],
    },
    "expected": ["MP-EST-0001", "MP-EST-0002", "MP-EST-0404"],
}
CORPUS_11: dict[str, Any] = {
    "answer": {
        "findings": [
            {
                "kind": "Sensitivity",
                "item_ids": ["MP-EST-0001"],
                "change": {"value": "0.10", "citations": T5},
                "case": "SAMPLE: productivity 10 percent lower",
            },
            {
                "kind": "Variance",
                "item_ids": ["MP-EST-0001"],
                "column": "mat_unit_cost",
                "benchmark": {"value": "11.00", "citations": HIST},
                "reason": "SAMPLE",
            },
            {
                "kind": "Variance",
                "item_ids": ["MP-EST-0404"],
                "column": "mat_unit_cost",
                "benchmark": {"value": "11.00", "citations": []},
            },
        ],  # fmt: skip
        "missing_inputs": [
            {
                "field_key": "historical_cost",
                "why_needed": "SAMPLE: no history",
                "step": "7",
                "document_hint": "cost history",
            }
        ],
    },
    "expected": [
        ("Sensitivity", ["MP-EST-0001"], "", ""),
        ("Variance", ["MP-EST-0001"], "mat_unit_cost", ""),
        ("Variance", ["MP-EST-0404"], "mat_unit_cost", "Not verified"),
    ],
}


def _gateway(team: Team, net: FakeNet, conn: Connector) -> Gateway:
    return Gateway(
        clients=provider_clients(net),
        templates=dict(latetasks.TEMPLATES),
        authority=DbRoleTable(),
        timeout_s=30,
        gate=Gate(
            frozenset({InformationCategory.PROPRIETARY_QUOTES}), str(team.compliance.pk), conn, True
        ),  # fmt: skip
        post_processors={t: uncited_not_verified for t in TASK_IDS},
    )


@pytest.fixture
def ai(team: Team) -> Iterator[FakeNet]:
    conn, net = _connector().as_connector(), FakeNet()
    tasks.set_gateway_factory(lambda: _gateway(team, net, conn))
    yield net
    tasks.set_gateway_factory(None)


def _rows(task_id: str) -> list[AiReviewRow]:
    return list(AiReviewRow.objects.filter(task_id=task_id).order_by("pk"))


def _sent(net: FakeNet) -> str:
    return json.dumps(net.sent[-1].body)


def _lines(bid: Bid, team: Team) -> None:
    for item_id in ("MP-EST-0001", "MP-EST-0002"):
        _item(bid, team, item_id)
        data = _est_row(team, item_id=item_id, work_package=PIPE, basis_notes="SAMPLE kept")
        grids.save_row(grids.GRIDS["estimate"], bid, team.estimator, data)


def test_b30b_templates_pass_the_harness() -> None:
    """10.2a "Testing": each template fills from SAMPLE fixtures with every rule present."""
    bid = {"bid_no": "SAMPLE-1"}
    fixtures: tuple[tuple[TaskTemplate, dict[str, object]], ...] = (
        (esttemplates.EST_09,
         {"bid": bid, "quote": {"level_id": "L-001"}, "package": [], "adjustments": []}),
        (esttemplates.EST_10, {"bid": bid, "lines": []}),
        (esttemplates.EST_11, {"bid": bid, "lines": [], "history": None}),
    )  # fmt: skip
    for template, values in fixtures:
        assert Harness().check(template, values, template.task_rules) == []
        assert esttemplates.NO_TOTALS in template.task_rules
    assert esttemplates.EST_09.gate_slots == frozenset({"quote"})
    assert esttemplates.NO_OTHER_SUPPLIER in esttemplates.EST_09.task_rules
    assert set(tasks.TASKS) >= set(TASK_IDS) and set(tasks.WRITERS) >= {"EST-09", "EST-10"}
    assert "EST-11" not in tasks.WRITERS  # review only
    for model in (LevelRow, BasisRow, ChallengeRow):  # no selection, status, price or total
        for field in ("selected", "selection_reason", "status", "price", "total", "effect"):
            assert field not in model.model_fields


@pytest.mark.django_db
def test_b30b_fixture_corpus_results_match(team: Team, ai: FakeNet) -> None:
    """Done when: each SAMPLE corpus gives exactly the expected rows; the 7.8 acceptor's
    accepted rows write the task's own record; refusals stay Pending; the program works out
    every EST-11 effect; no approval, status, selection or price is set."""
    bid = _bid(team, "SAMPLE-B30B-1")
    before = Bid.objects.get(pk=bid.pk)
    _lines(bid, team)
    file_a = _file(bid, "SAMPLE-quote-a.pdf", team.estimator).file_id
    file_b = _file(bid, "SAMPLE-quote-b.pdf", team.estimator).file_id

    # EST-09 Leveling compare: a new T7 quote offers it (no AI call); one quote per request.
    calls = len(ai.sent)
    _quote(bid, team, "L-001", file_a, work_package=PIPE, bidder="SAMPLE Supplier A",
           scope_out="SAMPLE: no insulation")  # fmt: skip
    _quote(bid, team, "L-002", file_b, work_package=PIPE, bidder="SAMPLE Supplier B",
           original_amount="9999.99")  # fmt: skip
    offers = {o.source: o for o in AiOffer.objects.filter(bid=bid, task_id="EST-09")}
    assert set(offers) == {f"level:{bid.bid_id}:L-001", f"level:{bid.bid_id}:L-002"}
    assert len(ai.sent) == calls
    with pytest.raises(MissingGateInputs):  # a button start names no quote (gate slot)
        tasks.start_task("EST-09", bid, team.estimator)
    ai.content = json.dumps(CORPUS_09["answer"])
    tasks.accept_offer(offers[f"level:{bid.bid_id}:L-001"], team.estimator)
    sent = _sent(ai)
    assert "SAMPLE Supplier A" in sent and "SAMPLE: no insulation" in sent and "MP-EST-0002" in sent
    for other in ("SAMPLE Supplier B", "L-002", "9999.99"):  # 5.5, 5.6
        assert other not in sent
    rows = _rows("EST-09")
    got = [(r.proposed["level_id"], r.proposed["kind"], r.proposed["adj_id"],
            r.proposed["amount"]["marker"]) for r in rows]  # fmt: skip
    assert got == CORPUS_09["expected"]
    with pytest.raises(tasks.DecisionRefused, match="Estimator"):
        tasks.decide(rows[0], team.outsider, Decision.ACCEPTED)
    tasks.decide(rows[0], team.estimator, Decision.ACCEPTED)
    tasks.decide(rows[1], team.estimator, Decision.ACCEPTED)
    with pytest.raises(tasks.DecisionRefused, match="amount needs a citation"):
        tasks.decide(rows[2], team.estimator, Decision.ACCEPTED)
    tasks.decide(rows[2], team.estimator, Decision.REJECTED)
    with pytest.raises(tasks.DecisionRefused, match="L-404"):
        tasks.decide(rows[3], team.estimator, Decision.ACCEPTED)
    rows[3].refresh_from_db()
    assert rows[3].decision == Decision.PENDING
    (adj,) = LevelAdjustment.objects.filter(bid=bid)
    amount: Tracked = getattr(adj, "amount")  # noqa: B009
    assert (adj.adj_id, adj.level_id, adj.basis, amount.value) == (
        "A-001", "L-001", "SAMPLE: in package scope", Decimal("250"))  # fmt: skip
    a, b = (
        QuoteLevel.objects.get(bid=bid, level_id="L-001"),
        QuoteLevel.objects.get(bid=bid, level_id="L-002"),
    )
    assert a.gap_note == "Gap: SAMPLE: insulation excluded" and b.gap_note == ""
    assert tracked(a, "original_amount").value == Decimal("10000")  # original unchanged
    assert tracked(a, "leveled_amount").value == Decimal("10750")  # the program's re-level
    assert (a.selected, a.selection_reason, a.gap_owner, b.selected) == (None, "", "", None)

    # EST-10 Basis draft: T5 lines and sources sent; accepted notes become Basis Notes.
    ai.content = json.dumps(CORPUS_10["answer"])
    tasks.start_task("EST-10", bid, team.estimator)
    sent = _sent(ai)
    assert "SAMPLE kept" in sent and "quantity_source" in sent and "Slot: lines" in sent
    rows = _rows("EST-10")
    assert [r.proposed["item_id"] for r in rows] == CORPUS_10["expected"]
    tasks.decide(rows[0], team.estimator, Decision.ACCEPTED)
    tasks.decide(rows[1], team.estimator, Decision.REJECTED)
    with pytest.raises(tasks.DecisionRefused, match="MP-EST-0404"):
        tasks.decide(rows[2], team.estimator, Decision.ACCEPTED)
    lines = {e.item_id: e for e in EstimateLine.objects.filter(bid=bid)}
    assert lines["MP-EST-0001"].basis_notes == "SAMPLE: 120 LF calculated, sheet M-101"
    assert lines["MP-EST-0002"].basis_notes == "SAMPLE kept"
    assert lines["MP-EST-0001"].description == "SAMPLE carbon steel pipe, welded"  # kept

    # EST-11 Challenge: history is Unknown; rows stay Review rows; the program works out effects.
    ai.content = json.dumps(CORPUS_11["answer"])
    with pytest.raises(tasks.StartRefused):
        tasks.start_task("EST-11", bid, team.outsider)
    tasks.start_task("EST-11", bid, team.reviewer)
    sent = _sent(ai)
    assert "Slot: history" in sent and '\\"marker\\": \\"Unknown\\"' in sent
    rows = _rows("EST-11")
    got11 = [(r.proposed["kind"], r.proposed["item_ids"], r.proposed["column"],
              r.proposed["benchmark"]["marker"] if r.proposed["kind"] == "Variance"
              else r.proposed["change"]["marker"]) for r in rows]  # fmt: skip
    assert got11 == CORPUS_11["expected"]
    direct = tracked(lines["MP-EST-0001"], "direct_cost")
    effects = [latetasks.effect(bid, r.proposed) for r in rows]
    assert effects[0].value == direct.value * Decimal("0.10")  # type: ignore[operator]
    assert effects[1].value == Decimal("1.5")  # 12.5 - 11.00
    assert effects[2].marker == Marker.UNKNOWN  # never 0
    with pytest.raises(tasks.DecisionRefused, match="Second Reviewer"):
        tasks.decide(rows[0], team.outsider, Decision.ACCEPTED)
    tasks.decide(rows[0], team.reviewer, Decision.ACCEPTED)
    assert (
        tasks.accepted_rows(bid, "EST-11")[0]["case"] == CORPUS_11["answer"]["findings"][0]["case"]
    )

    after = Bid.objects.get(pk=bid.pk)  # no task sets a status or an approval (7.8)
    assert (after.status, after.bid_type) == (before.status, before.bid_type)
    assert not StepApproval.objects.filter(bid=bid).exists()


@pytest.mark.django_db
def test_b30b_leveling_effects_and_refusals(team: Team, ai: FakeNet) -> None:
    """EST-09 writer and EST-11 effect edge cases: a Gap note is added to an existing note,
    an adjustment without a basis is refused, a Sensitivity of an Unknown cost is Unknown,
    and a Variance on a non-Tracked column is Unknown."""
    bid = _bid(team, "SAMPLE-B30B-2")
    _lines(bid, team)
    file_a = _file(bid, "SAMPLE-quote-a.pdf", team.estimator).file_id
    _quote(bid, team, "L-001", file_a, work_package=PIPE, gap_note="SAMPLE earlier note")
    latetasks.write_09(bid, team.estimator, {"level_id": "L-001", "kind": "Overlap",
                                             "description": "SAMPLE: fittings twice"})  # fmt: skip
    level = QuoteLevel.objects.get(bid=bid, level_id="L-001")
    assert level.gap_note == "SAMPLE earlier note; Overlap: SAMPLE: fittings twice"
    with pytest.raises(tasks.DecisionRefused, match="basis"):
        latetasks.write_09(bid, team.estimator, {"level_id": "L-001", "kind": "Adjustment",
                                                 "adj_id": "A-9", "basis": " "})  # fmt: skip
    assert not LevelAdjustment.objects.filter(bid=bid).exists()
    blank: Mapping[str, Any] = {"kind": "Sensitivity", "item_ids": ["MP-EST-0001"]}
    assert latetasks.effect(bid, blank).marker == Marker.UNKNOWN  # Unknown change
    text_col = {"kind": "Variance", "item_ids": ["MP-EST-0001"], "column": "description",
                "benchmark": {"value": "1"}}  # fmt: skip
    assert latetasks.effect(bid, text_col).marker == Marker.UNKNOWN
    two = {"kind": "Sensitivity", "item_ids": ["MP-EST-0001", "MP-EST-0002"],
           "change": {"value": "0.5", "marker": ""}}  # fmt: skip
    cost = total(tracked(e, "direct_cost") for e in EstimateLine.objects.filter(bid=bid))
    assert latetasks.effect(bid, two).value == cost.known_subtotal * Decimal("0.5")
