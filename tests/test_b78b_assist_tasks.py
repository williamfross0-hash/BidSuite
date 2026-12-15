"""Block B78b: AI tasks EST-21 Cost codes, EST-22 Qualifications draft and EST-24 Debrief
summary (design 7.8, 7.4f, 4D.4 F, 7.9b A6, 10.2a, 10.4). Done when: test_at_e34_cost_codes,
test_at_e35_qualifications_draft, test_at_e38_debrief_summary; the templates pass the B28
harness. SAMPLE data only; no real AI service, cost-code list, debrief or award."""

import json
from collections.abc import Iterator
from datetime import date
from typing import Any

import pytest
from pydantic import ValidationError
from test_b18a_steps import Team, _bid
from test_b20a_estimate import _calc, _item
from test_b27a_gateway import Gate, _connector
from test_b59b_wage_decisions import team as team  # noqa: PLC0414
from test_b61b_phases import _submitted
from test_b63a_closeout import _dates
from test_b65_clients import FakeNet

from app.ai import costtask, drafttasks, notestask, tasks
from app.ai.clients import provider_clients
from app.ai.contracts import Connector, MissingGateInputs, TaskFailed
from app.ai.gateway import Gateway
from app.ai.models import AiCallLog, AiOffer, AiReviewRow, CallOutcome, Decision
from app.ai.prompting import Harness
from app.ai.schemas import uncited_not_verified
from app.ai.schemas.estimating import CostCodeRow, LessonRow, QualDraftRow
from app.core.access import DbRoleTable
from app.core.models import CostCode, CostCodeList, CostCodeSystem, CostCodeSystemVersion
from app.estimating import closeout, scope, scopeterms, steps
from app.estimating.estimate import save_line
from app.estimating.models import Bid, EstimateLine, Exclusion, Lesson, Qualification, StepState
from app.rules.categories import InformationCategory

pytestmark = pytest.mark.django_db

TASK_IDS = ("EST-21", "EST-22", "EST-24")
CODES = (("SAMPLE-22 10", "SAMPLE piping"), ("SAMPLE-23 05", "SAMPLE ductwork"))


def _gateway(team: Team, net: FakeNet, conn: Connector) -> Gateway:
    return Gateway(
        clients=provider_clients(net),
        templates=dict(costtask.TEMPLATES) | dict(drafttasks.TEMPLATES),
        authority=DbRoleTable(),
        timeout_s=30,
        gate=Gate(
            frozenset({InformationCategory.PROPRIETARY_QUOTES}), str(team.compliance.pk), conn
        ),
        post_processors={t: uncited_not_verified for t in TASK_IDS},
    )


@pytest.fixture
def ai(team: Team) -> Iterator[FakeNet]:
    conn, net = _connector().as_connector(), FakeNet()
    tasks.set_gateway_factory(lambda: _gateway(team, net, conn))
    yield net
    tasks.set_gateway_factory(None)


def _rows(bid: Bid, task_id: str) -> list[AiReviewRow]:
    return list(AiReviewRow.objects.filter(bid=bid, task_id=task_id).order_by("row_no"))


def _sent(net: FakeNet) -> str:
    return json.dumps(net.sent[-1].body)


def _code_list() -> None:
    """A SAMPLE company cost-code list in effect (4D.3), made directly (no file upload)."""
    found = CostCodeList.objects.create(
        system=CostCodeSystem.COMPANY, name="SAMPLE.csv", sha256="0" * 64, size=1,
        code_count=len(CODES), uploaded_by="1",
    )  # fmt: skip
    for line, (code, title) in enumerate(CODES, start=2):
        CostCode.objects.create(code_list=found, line=line, code=code, title=title)
    CostCodeSystemVersion.objects.create(
        version=1, system=CostCodeSystem.COMPANY, code_list=found, changed_by="1",
        reason="SAMPLE",
    )  # fmt: skip


def test_b78b_templates_pass_the_harness() -> None:
    """10.2a "Testing": each template fills from SAMPLE fixtures with every rule present;
    no schema has a total, status, approval, price or owner field."""
    bid = {"bid_no": "SAMPLE-1"}
    fixtures: tuple[tuple[Any, dict[str, Any]], ...] = (
        (costtask.EST_21, {"bid": bid, "codes": [{"code": "SAMPLE-22", "title": "SAMPLE"}],
                           "lines": [{"item_id": "MP-EST-0001"}]}),
        (drafttasks.EST_22, {"bid": bid, "assumptions": {"A-1": "SAMPLE"}, "exclusions": {},
                             "rfis": {}, "scope_map": {}}),
        (drafttasks.EST_24, {"bid": bid, "closeout": {"result": "AWARDED"}, "award": None,
                             "variance": None, "lessons": []}),
    )  # fmt: skip
    for template, values in fixtures:
        assert Harness().check(template, values, template.task_rules) == []
    assert costtask.EST_21.gate_slots == frozenset({"codes", "lines"})
    assert drafttasks.EST_24.gate_slots == frozenset({"closeout"})
    assert tasks.TASKS["EST-21"].acceptors == ("Estimator",)
    assert tasks.TASKS["EST-22"].acceptors == ("Bid Manager",)
    assert tasks.TASKS["EST-24"].acceptors == ("Bid Manager",)
    assert tasks.WRITERS["EST-21"] is costtask.write_21
    assert tasks.WRITERS["EST-22"] is drafttasks.write_22
    assert tasks.WRITERS["EST-24"] is drafttasks.write_24
    banned = {"total", "status", "approved_by", "price", "owner", "amount"}
    for row in (CostCodeRow, QualDraftRow, LessonRow):
        assert not banned & set(row.model_fields)


def _answer_21(code: str) -> dict[str, Any]:
    return {
        "lines": [
            {"item_id": "MP-EST-0001", "cost_code": "SAMPLE-22 10"},
            {"item_id": "MP-EST-0002", "cost_code": ""},
            {"item_id": "MP-EST-0003", "cost_code": code},
        ],
        "missing_inputs": [],
    }


def test_at_e34_cost_codes(team: Team, ai: FakeNet) -> None:
    """AT-E34: EST-21 proposes only codes from the bid's cost-code list; a code outside the
    list fails the schema check; a line it cannot match stays Unknown."""
    bid = _bid(team, "SAMPLE-B78B-E34")
    for n in (1, 2, 3):
        _item(bid, team, f"MP-EST-000{n}")
        save_line(bid, f"MP-EST-000{n}", _calc(), by=team.estimator)
    (offer,) = AiOffer.objects.filter(bid=bid, task_id="EST-21")  # one open offer, no call
    assert offer.source == f"cost-codes:{bid.bid_id}:1" and ai.sent == []

    with pytest.raises(MissingGateInputs):  # no cost-code list loaded: Unknown, refused
        tasks.start_task("EST-21", bid, team.estimator)
    _code_list()

    ai.content = json.dumps(_answer_21("SAMPLE-99 99"))  # outside the list
    with pytest.raises(TaskFailed):
        tasks.start_task("EST-21", bid, team.estimator)
    outcomes = list(AiCallLog.objects.filter(bid=bid, task_id="EST-21").values_list(
        "outcome", flat=True))  # fmt: skip
    assert outcomes == [CallOutcome.SCHEMA_FAILED, CallOutcome.SCHEMA_FAILED]
    assert not _rows(bid, "EST-21")
    with pytest.raises(ValidationError):  # the schema itself refuses it during a call only
        CostCodeRow.model_validate({"item_id": "MP-EST-0001", "extra": "x"})

    ai.content = json.dumps(_answer_21("SAMPLE-23 05"))
    tasks.accept_offer(offer, team.estimator)
    assert "SAMPLE-22 10" in _sent(ai) and "MP-EST-0003" in _sent(ai)
    rows = _rows(bid, "EST-21")
    assert [r.proposed["cost_code"] for r in rows] == ["SAMPLE-22 10", "", "SAMPLE-23 05"]
    assert set(EstimateLine.objects.filter(bid=bid).values_list("cost_code", flat=True)) == {""}

    with pytest.raises(tasks.DecisionRefused, match="Estimator"):
        tasks.decide(rows[0], team.outsider, Decision.ACCEPTED)
    tasks.decide(rows[0], team.estimator, Decision.ACCEPTED)
    tasks.decide(rows[1], team.estimator, Decision.ACCEPTED)  # no match: stays Unknown
    with pytest.raises(tasks.DecisionRefused, match="not in the bid's cost-code list"):
        tasks.decide(rows[2], team.estimator, Decision.EDITED,
                     {"item_id": "MP-EST-0003", "cost_code": "SAMPLE-99 99"})  # fmt: skip
    assert AiReviewRow.objects.get(pk=rows[2].pk).decision == Decision.PENDING
    tasks.decide(rows[2], team.estimator, Decision.ACCEPTED)

    codes = dict(EstimateLine.objects.filter(bid=bid).values_list("item_id", "cost_code"))
    assert codes == {"MP-EST-0001": "SAMPLE-22 10", "MP-EST-0002": "", "MP-EST-0003":
                     "SAMPLE-23 05"}  # fmt: skip
    again = {"item_id": "MP-EST-0001", "cost_code": "SAMPLE-23 05"}
    with pytest.raises(tasks.DecisionRefused, match="already has cost code"):
        costtask.write_21(bid, team.estimator, again)


ANSWER_22: dict[str, Any] = {
    "items": [
        {"kind": "Exclusion", "text": "SAMPLE: Valves furnished by the owner.",
         "records": [{"record": "Assumption", "record_id": "A-1"}]},
        {"kind": "Clarification", "text": "SAMPLE: Insulation per the answer to RFI-1.",
         "records": [{"record": "RFI", "record_id": "RFI-1"},
                     {"record": "Exclusion", "record_id": "X-1"}]},
        {"kind": "Clarification", "text": "SAMPLE: uncited item", "records": []},
        {"kind": "Exclusion", "text": "SAMPLE: answered RFI",
         "records": [{"record": "RFI", "record_id": "RFI-2"}]},
        {"kind": "Clarification", "text": "SAMPLE: rejected",
         "records": [{"record": "Assumption", "record_id": "A-1"}]},
    ],
    "missing_inputs": [],
}  # fmt: skip


def test_at_e35_qualifications_draft(team: Team, ai: FakeNet) -> None:
    """AT-E35: every EST-22 item cites an accepted assumption, exclusion, RFI or scope-map
    record; an item with no record is rejected; the draft changes nothing until the Bid
    Manager accepts it."""
    bid = _bid(team, "SAMPLE-B78B-E35")
    scopeterms.add_qualification(bid, "A-1", "Assumption", "SAMPLE: owner supplies valves",
                                 by=team.coordinator)  # fmt: skip
    scope.add_exclusion(bid, "X-1", "SAMPLE: insulation", "SAMPLE: by others", "SAMPLE owner",
                        by=team.coordinator)  # fmt: skip
    notestask._rfi(bid, team.coordinator, {"rfi_id": "RFI-1", "question": "SAMPLE: insulation?"})
    notestask._rfi(bid, team.coordinator, {"rfi_id": "RFI-2", "question": "SAMPLE: answered?"})
    rfi2 = bid.rfis.get(rfi_id="RFI-2")
    rfi2.response = "SAMPLE answer"
    rfi2.save()

    steps._set(steps._row(bid, 8), StepState.IN_PROGRESS, str(team.manager.pk))
    (offer,) = AiOffer.objects.filter(bid=bid, task_id="EST-22")
    assert offer.source == f"package-step:{bid.bid_id}:1" and ai.sent == []
    before = (Qualification.objects.count(), Exclusion.objects.count())

    ai.content = json.dumps(ANSWER_22)
    with pytest.raises(tasks.StartRefused, match="Only a person"):
        tasks.accept_offer(offer, team.outsider)
    tasks.accept_offer(offer, team.manager)
    sent = _sent(ai)
    assert "A-1" in sent and "X-1" in sent and "RFI-1" in sent and "SAMPLE: answered?" not in sent
    rows = _rows(bid, "EST-22")
    assert len(rows) == 5 and drafttasks.qualifications_draft(bid) == []

    with pytest.raises(tasks.DecisionRefused, match="Bid Manager"):
        tasks.decide(rows[0], team.estimator, Decision.ACCEPTED)
    tasks.decide(rows[0], team.manager, Decision.ACCEPTED)
    tasks.decide(rows[1], team.manager, Decision.ACCEPTED)
    with pytest.raises(tasks.DecisionRefused, match="cites no record"):
        tasks.decide(rows[2], team.manager, Decision.ACCEPTED)
    with pytest.raises(tasks.DecisionRefused, match="RFI RFI-2 is not on this bid"):
        tasks.decide(rows[3], team.manager, Decision.ACCEPTED)  # answered: not an open RFI
    tasks.decide(rows[2], team.manager, Decision.REJECTED)
    tasks.decide(rows[4], team.manager, Decision.REJECTED)

    draft = drafttasks.qualifications_draft(bid)
    assert [d["text"] for d in draft] == [ANSWER_22["items"][0]["text"],
                                          ANSWER_22["items"][1]["text"]]  # fmt: skip
    assert (Qualification.objects.count(), Exclusion.objects.count()) == before


ANSWER_24: dict[str, Any] = {
    "lessons": [
        {"lesson_id": "L-AI-1", "lesson": "SAMPLE: ask for the debrief within the window",
         "action": "SAMPLE: add a reminder", "source": "Debrief",
         "citations": [{"document_id": "", "record": "Debrief"}]},
        {"lesson_id": "L-AI-2", "lesson": "SAMPLE: buyout came in under the estimate",
         "source": "Variance report", "citations": [{"document_id": "", "record": "A6"}]},
        {"lesson_id": "L-AI-3", "lesson": "SAMPLE: uncited", "source": "Debrief",
         "citations": []},
        {"lesson_id": "L-AI-4", "lesson": "SAMPLE: no award document linked",
         "source": "Award document", "citations": [{"document_id": "D-090", "page": 1}]},
        {"lesson_id": "L-AI-5", "lesson": "SAMPLE: rejected", "source": "Debrief",
         "citations": [{"document_id": "", "record": "Debrief"}]},
    ],
    "missing_inputs": [],
}  # fmt: skip


def test_at_e38_debrief_summary(team: Team, ai: FakeNet) -> None:
    """AT-E38: every EST-24 lesson cites the debrief, the award document or the variance
    report; nothing enters the lessons until the Bid Manager accepts it."""
    bid, notice = _submitted(team, "SAMPLE-B78B-E38")
    with pytest.raises(MissingGateInputs):  # not closed: no closeout record
        tasks.start_task("EST-24", bid, team.manager)
    closeout.record_result(bid, "AWARDED", notice_file_id=str(notice.file_id),
                           by=team.manager, dates=_dates(None))  # fmt: skip
    assert not AiOffer.objects.filter(bid=bid, task_id="EST-24")  # no debrief yet
    closeout.record_debrief(bid, by=team.manager, held=date(2027, 5, 10),
                            notes="SAMPLE debrief: price high on piping")  # fmt: skip
    (offer,) = AiOffer.objects.filter(bid=bid, task_id="EST-24")
    assert offer.source == f"debrief:{bid.bid_id}:1" and ai.sent == []

    ai.content = json.dumps(ANSWER_24)
    with pytest.raises(tasks.StartRefused, match="Only a person"):
        tasks.accept_offer(offer, team.outsider)
    tasks.accept_offer(offer, team.manager)
    sent = _sent(ai)
    assert "SAMPLE debrief: price high on piping" in sent and "Margin at award" in sent
    rows = _rows(bid, "EST-24")
    assert len(rows) == 5 and not Lesson.objects.filter(bid=bid).exists()

    with pytest.raises(tasks.DecisionRefused, match="Bid Manager"):
        tasks.decide(rows[0], team.estimator, Decision.ACCEPTED)
    tasks.decide(rows[0], team.manager, Decision.ACCEPTED)
    tasks.decide(rows[1], team.manager, Decision.ACCEPTED)
    for row in (rows[2], rows[3]):
        with pytest.raises(tasks.DecisionRefused, match="must cite the debrief"):
            tasks.decide(row, team.manager, Decision.ACCEPTED)
    tasks.decide(rows[4], team.manager, Decision.REJECTED)

    got = {x.lesson_id: x for x in Lesson.objects.filter(bid=bid)}
    assert set(got) == {"L-AI-1", "L-AI-2"}
    assert got["L-AI-1"].owner == team.manager and got["L-AI-1"].action == "SAMPLE: add a reminder"
    with pytest.raises(tasks.DecisionRefused, match="already exists"):
        tasks.decide(AiReviewRow.objects.get(pk=rows[2].pk), team.manager, Decision.EDITED,
                     {**rows[0].proposed})  # fmt: skip
