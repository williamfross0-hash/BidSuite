"""B30c: AI tasks EST-12 Package draft, EST-13 Addendum impact and EST-14 Checkpoint (design
7.8 rows EST-12 to EST-14 and "How AI tasks start", 10.2a, 5.5, 10.4).

"Fixture corpus results match" (the B29a pattern): a SAMPLE corpus per task (the model's
answer through a fake transport and the rows the Review panel must show) is run through
tasks.start_task (or the EST-13 offer a new addendum makes) and compared row by row; accepted
EST-12 Evidence rows become qualification claims, EST-13 rows write nothing, EST-14 is report
only, refused rows stay Pending, and no task sets an approval, a status, a selection or a
price. SAMPLE data only; no real service.
"""

import json
from collections.abc import Iterator
from datetime import date
from typing import Any

import pytest
from test_b18a_steps import Team, _bid
from test_b19a_grids import _file
from test_b20b_estimate_grid import _est_row, _item
from test_b20b_estimate_grid import team as team  # noqa: F401 (fixture)
from test_b27a_gateway import Gate, _connector
from test_b65_clients import FakeNet

from app.ai import esttemplates, packagetasks, tasks
from app.ai.clients import provider_clients
from app.ai.contracts import Connector, MissingGateInputs
from app.ai.gateway import Gateway
from app.ai.models import AiOffer, AiReviewRow, Decision
from app.ai.prompting import Harness, TaskTemplate
from app.ai.schemas import uncited_not_verified
from app.ai.schemas.estimating import CheckpointRow, ImpactRow, PackageRow
from app.core.access import DbRoleTable
from app.estimating import grids, markups, qualifications
from app.estimating.contracts import BidRole
from app.estimating.models import (
    ApprovalAction,
    Bid,
    BidPrime,
    ChangeEvent,
    ChangeTrigger,
    QualificationClaim,
    StepApproval,
)
from app.estimating.steps import record_change

TASK_IDS = ("EST-12", "EST-13", "EST-14")
REC = {"document_id": "", "revision": "", "page": None}
F1 = [{**REC, "record": "evaluation_factor F-1"}]
ADD = [{"document_id": "D-010", "revision": "", "page": 1, "record": ""}]

# ---- the SAMPLE fixture corpus: answer -> expected Review panel rows ------------------
CORPUS_12: dict[str, Any] = {
    "answer": {
        "rows": [
            {
                "kind": "Evidence",
                "factor_id": "F-1",
                "claim_id": "C-001",
                "claim": "SAMPLE: three similar plant rooms",
                "claim_type": "PastPerformance",
                "evidence_file_id": "{file}",
                "project_ref": "SAMPLE-PRJ-1",
                "citations": F1,
            },
            {
                "kind": "Evidence",
                "factor_id": "F-9",
                "claim_id": "C-002",
                "claim": "SAMPLE: no such factor",
                "claim_type": "Capability",
            },
            {
                "kind": "Scope letter",
                "prime": "SAMPLE Prime A",
                "letter_text": "SAMPLE: piping scope, insulation excluded",
                "citations": F1,
            },
            {"kind": "Scope letter", "prime": "SAMPLE Prime Z", "letter_text": "SAMPLE"},
        ],  # fmt: skip
        "missing_inputs": [],
    },
    "expected": [
        ("Evidence", "C-001", ""),
        ("Evidence", "C-002", ""),
        ("Scope letter", "", "SAMPLE Prime A"),
        ("Scope letter", "", "SAMPLE Prime Z"),
    ],
}
CORPUS_13: dict[str, Any] = {
    "answer": {
        "impacts": [
            {
                "kind": "Item",
                "ref": "MP-EST-0001",
                "reason": "SAMPLE: pipe size changed",
                "citations": ADD,
            },
            {"kind": "Step", "ref": "4", "reason": "SAMPLE: takeoff changes", "citations": ADD},
            {"kind": "Requirement", "ref": "R-404", "reason": "SAMPLE: not on the bid"},
            {"kind": "Form", "ref": "P-404", "reason": "SAMPLE: not on the bid"},
        ],  # fmt: skip
        "missing_inputs": [],
    },
    "expected": [
        ("Item", "MP-EST-0001"),
        ("Step", "4"),
        ("Requirement", "R-404"),
        ("Form", "P-404"),
    ],  # fmt: skip
}
CORPUS_14: dict[str, Any] = {
    "answer": {
        "summary": [
            {"section": "Document register", "item": "SAMPLE: no documents yet"},
            {
                "section": "Price and basis",
                "item": "SAMPLE: price Unknown, not approved",
                "citations": [{**REC, "record": "7.6 price"}],
            },
            {"section": "Status", "item": "SAMPLE: HOLD"},
        ],  # fmt: skip
        "missing_inputs": [],
    },
    "expected": ["Document register", "Price and basis", "Status"],
}


def _gateway(team: Team, net: FakeNet, conn: Connector) -> Gateway:
    return Gateway(
        clients=provider_clients(net),
        templates=dict(packagetasks.TEMPLATES),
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


def _rows(task_id: str) -> list[AiReviewRow]:
    return list(AiReviewRow.objects.filter(task_id=task_id).order_by("pk"))


def _sent(net: FakeNet) -> str:
    return json.dumps(net.sent[-1].body)


def _answer(corpus: dict[str, Any], **fill: str) -> str:
    text = json.dumps(corpus["answer"])
    for key, value in fill.items():
        text = text.replace("{" + key + "}", value)
    return text


def _approve_price(bid: Bid, team: Team) -> None:
    """A SAMPLE uncleared step 7 Price approval (written directly: no task may write one)."""
    StepApproval.objects.create(
        bid=bid, step_id=7, action=ApprovalAction.PRICE_APPROVAL, person=team.pricing,
        official_name="SAMPLE Pricing", designation="Pricing Approver", on=date.today(),
        evidence_file="SAMPLE-evidence.pdf", created_by=team.pricing,
    )  # fmt: skip


def test_b30c_templates_pass_the_harness() -> None:
    """10.2a "Testing": each template fills from SAMPLE fixtures with every rule present."""
    bid = {"bid_no": "SAMPLE-1"}
    fixtures: tuple[tuple[TaskTemplate, dict[str, object]], ...] = (
        (esttemplates.EST_12, {"bid": bid, "price": None, "factors": [], "claims": [],
                               "files": [], "primes": [], "scope": []}),
        (esttemplates.EST_13, {"bid": bid, "addendum": {"detail": "SAMPLE"}, "register": [],
                               "requirements": [], "items": [], "forms": [], "steps": []}),
        (esttemplates.EST_14, {"bid": bid, "register": [], "open_items": {}, "price": None,
                               "approvals": [], "steps": []}),
    )  # fmt: skip
    for template, values in fixtures:
        assert Harness().check(template, values, template.task_rules) == []
        assert esttemplates.NO_TOTALS in template.task_rules
        assert esttemplates.NO_STATUS in template.task_rules
    assert esttemplates.EST_13.gate_slots == frozenset({"addendum"})
    assert set(tasks.TASKS) >= set(TASK_IDS) and set(tasks.WRITERS) >= {"EST-12", "EST-13"}
    assert "EST-14" not in tasks.WRITERS and tasks.TASKS["EST-14"].rows_field == ""  # report
    assert tasks.TASKS["EST-13"].task is packagetasks.TASK_13  # the app's own, not B28b's
    for model in (PackageRow, ImpactRow, CheckpointRow):  # no approval, status, price, total
        for field in ("approval", "status", "selected", "price", "total", "reopen"):
            assert field not in model.model_fields


@pytest.mark.django_db
def test_b30c_fixture_corpus_results_match(team: Team, ai: FakeNet) -> None:
    """Done when: each SAMPLE corpus gives exactly the expected rows; the 7.8 acceptor's
    accepted rows write the task's own record (EST-12 claims) or nothing (EST-13, EST-14);
    refusals stay Pending; no approval, status, selection or price is set."""
    bid = _bid(team, "SAMPLE-B30C-1")
    bid.role = BidRole.SUBCONTRACTOR.value
    bid.save()
    BidPrime.objects.create(bid=bid, prime_name="SAMPLE Prime A", scope_offered="SAMPLE piping",
                            created_by=team.estimator)  # fmt: skip
    qualifications.add_factor(bid, "F-1", "SAMPLE: relevant experience", by=team.estimator)
    evidence = str(_file(bid, "SAMPLE-past-performance.pdf", team.estimator).file_id)
    for item_id in ("MP-EST-0001",):
        _item(bid, team, item_id)
        grids.save_row(
            grids.GRIDS["estimate"], bid, team.estimator, _est_row(team, item_id=item_id)
        )
    before = Bid.objects.get(pk=bid.pk)
    approvals = StepApproval.objects.filter(bid=bid).count()

    # EST-12 Package draft (Bid Coordinator): price Unknown until step 7 approves it.
    ai.content = _answer(CORPUS_12, file=evidence)
    with pytest.raises(tasks.StartRefused):
        tasks.start_task("EST-12", bid, team.outsider)
    tasks.start_task("EST-12", bid, team.coordinator)
    sent = _sent(ai)
    assert "SAMPLE: relevant experience" in sent and "SAMPLE Prime A" in sent
    assert "Slot: price" in sent and packagetasks.input_12(bid).slots["price"] is None
    rows = _rows("EST-12")
    got = [(r.proposed["kind"], r.proposed["claim_id"], r.proposed["prime"]) for r in rows]
    assert got == CORPUS_12["expected"]
    tasks.decide(rows[0], team.coordinator, Decision.ACCEPTED)
    with pytest.raises(tasks.DecisionRefused, match="F-9"):
        tasks.decide(rows[1], team.coordinator, Decision.ACCEPTED)
    tasks.decide(rows[2], team.coordinator, Decision.ACCEPTED)
    with pytest.raises(tasks.DecisionRefused, match="SAMPLE Prime Z"):
        tasks.decide(rows[3], team.coordinator, Decision.ACCEPTED)
    for refused in (rows[1], rows[3]):
        refused.refresh_from_db()
        assert refused.decision == Decision.PENDING
    (claim,) = QualificationClaim.objects.filter(bid=bid)
    assert (claim.claim_id, claim.factor_id, claim.evidence_attachment_id, claim.marker) == (
        "C-001", "F-1", evidence, "Not verified")  # fmt: skip
    assert claim.reviewed_by is None  # the step 7 review stays with people
    _approve_price(bid, team)  # the program's 7.6 price goes only once step 7 approved it
    approvals += 1
    price = markups.price_summary(bid).price
    assert packagetasks.input_12(bid).slots["price"] == {
        "value": None if price.value is None else str(price.value),
        "marker": price.marker.value,
    }

    # EST-13 Addendum impact: a new addendum offers it (no AI call); a button start stops.
    calls = len(ai.sent)
    change = record_change(bid.bid_id, ChangeTrigger.ADDENDUM, by=str(team.estimator.pk),
                           detail="SAMPLE addendum 2: pipe size")  # fmt: skip
    assert isinstance(change, ChangeEvent) and len(ai.sent) == calls
    offer = AiOffer.objects.get(task_id="EST-13", source=f"change_event:{change.pk}")
    with pytest.raises(MissingGateInputs):
        tasks.start_task("EST-13", bid, team.estimator)
    ai.content = json.dumps(CORPUS_13["answer"])
    tasks.accept_offer(offer, team.estimator)
    sent = _sent(ai)
    assert "SAMPLE addendum 2: pipe size" in sent and "MP-EST-0001" in sent
    rows = _rows("EST-13")
    assert [(r.proposed["kind"], r.proposed["ref"]) for r in rows] == CORPUS_13["expected"]
    steps_before = list(ChangeEvent.objects.filter(bid=bid).values_list("steps_reopened"))
    with pytest.raises(tasks.DecisionRefused, match="Estimator"):
        tasks.decide(rows[0], team.outsider, Decision.ACCEPTED)
    tasks.decide(rows[0], team.estimator, Decision.ACCEPTED)
    tasks.decide(rows[1], team.coordinator, Decision.ACCEPTED)
    for refused, ref in ((rows[2], "R-404"), (rows[3], "P-404")):
        with pytest.raises(tasks.DecisionRefused, match=ref):
            tasks.decide(refused, team.estimator, Decision.ACCEPTED)
    assert list(ChangeEvent.objects.filter(bid=bid).values_list("steps_reopened")) == steps_before
    assert [r["ref"] for r in tasks.accepted_rows(bid, "EST-13")] == ["MP-EST-0001", "4"]

    # EST-14 Checkpoint: any team member, report only; no Review rows, no writer.
    ai.content = json.dumps(CORPUS_14["answer"])
    with pytest.raises(tasks.StartRefused):
        tasks.start_task("EST-14", bid, team.outsider)
    tasks.start_task("EST-14", bid, team.estimator)
    sent = _sent(ai)
    for slot in ("register", "open_items", "price", "approvals", "steps"):
        assert f"Slot: {slot}" in sent
    # the addendum cleared the step 7 approval (7.3), so the report sees it as not approved
    assert '\\"approved\\": false' in sent and "Price approval" not in sent
    assert not _rows("EST-14")
    report = packagetasks.checkpoint(bid)
    assert report is not None
    assert [r.section for r in report.summary] == CORPUS_14["expected"]

    after = Bid.objects.get(pk=bid.pk)  # no task sets a status or an approval (7.8)
    assert (after.status, after.bid_type) == (before.status, before.bid_type)
    assert StepApproval.objects.filter(bid=bid).count() == approvals


@pytest.mark.django_db
def test_b30c_refusals(team: Team) -> None:
    """A scope letter on a prime bid is refused; an unknown step or a step 0-10 outside the
    table is refused; no checkpoint report before EST-14 has run."""
    bid = _bid(team, "SAMPLE-B30C-2")
    with pytest.raises(tasks.DecisionRefused, match="subcontract"):
        packagetasks.write_12(bid, team.coordinator, {"kind": "Scope letter", "prime": "X"})
    with pytest.raises(tasks.DecisionRefused, match="step 'x'"):
        packagetasks.write_13(bid, team.estimator, {"kind": "Step", "ref": "x"})
    with pytest.raises(tasks.DecisionRefused, match="step '99'"):
        packagetasks.write_13(bid, team.estimator, {"kind": "Step", "ref": "99"})
    packagetasks.write_13(bid, team.estimator, {"kind": "Step", "ref": "9"})
    assert packagetasks.checkpoint(bid) is None
