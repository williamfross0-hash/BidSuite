"""Block B81c: AI task PUR-08 Submittal check (design 9.6, 10.2a, 10.4, 5.3, 5.5).

Done when: AT-P29 "PUR-08 answers each requirement Met, Not met or Cannot tell with both
citations; it sends only that supplier's submittal; the submittal's status changes only by a
person's action" (test_at_p29_submittal_check), with the 10.2a harness test of the PUR-08
template. SAMPLE data only; no real AI service.
"""

import json
from collections.abc import Iterator
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from django.conf import settings
from test_b18a_steps import Team
from test_b20a_estimate import team as team  # noqa: PLC0414
from test_b27a_gateway import Gate, _connector
from test_b34_takeoff import _pdf, _stored
from test_b43_vendors_quotes import _item, _started
from test_b65_clients import FakeNet
from test_b80a_spec_register import _spec_doc

from app.ai import submittaltask, tasks
from app.ai.clients import provider_clients
from app.ai.contracts import AiInput, Connector, MissingGateInputs
from app.ai.gateway import Gateway
from app.ai.models import CURRENT_START, AiReviewRow, Decision
from app.ai.prompting import Harness
from app.ai.schemas.purchasing import SubmittalAnswerOut, SubmittalCheckRow
from app.core.access import DbRoleTable, grant_designation
from app.core.contracts import Designation
from app.core.models import BidFile
from app.estimating.models import Bid
from app.purchasing import aiaccept, submittalcheck
from app.purchasing.contracts import SubmittalEventKind
from app.purchasing.models import Submittal, SubmittalAnswer, SubmittalCheck
from app.purchasing.submittals import add_submittal, record_event, set_status
from app.rules.datagate import ConfidentialQuoteError
from app.rules.status import SubmittalStatus

pytestmark = pytest.mark.django_db
DAY = date(2026, 12, 1)
VALVE_SUPPLIER, PUMP_SUPPLIER = "SAMPLE Valve Supply", "SAMPLE Pump Supply"
VALVE_PAGES = ["SAMPLE VALVE PRODUCT DATA\nSAMPLE Maker Co ball valve", "SAMPLE page two"]
PUMP_PAGES = ["SAMPLE PUMP CERTIFICATE\nSAMPLE pump test report 150 psig"]


@pytest.fixture(autouse=True)
def files_root(settings: Any, tmp_path: Path) -> None:
    settings.BIDSUITE_FILES_ROOT = str(tmp_path)


def _gateway(people: Team, net: FakeNet, conn: Connector) -> Gateway:
    return Gateway(
        clients=provider_clients(net),
        templates=dict(submittaltask.TEMPLATES),
        authority=DbRoleTable(),
        timeout_s=30,
        gate=Gate(frozenset(), str(people.compliance.pk), conn),
    )


@pytest.fixture
def ai(team: Team) -> Iterator[FakeNet]:
    conn, net = _connector().as_connector(), FakeNet()
    tasks.set_gateway_factory(lambda: _gateway(team, net, conn))
    yield net
    tasks.set_gateway_factory(None)


def _file(bid: Bid, people: Team, name: str, pages: list[str]) -> BidFile:
    return _stored(bid, name, _pdf(pages), people, Path(settings.BIDSUITE_FILES_ROOT))


def _setup(people: Team) -> tuple[Bid, str, str, str, BidFile, BidFile]:
    """Two items with accepted PUR-01 requirements, two suppliers' submittals and files."""
    bid, valve, by = _started(people, "SAMPLE-B81C-PUR08")
    pump = _item(bid, by, "SAMPLE pump")
    spec = _spec_doc(bid, people, ["SAMPLE cover", "SAMPLE valves", "SAMPLE pumps"])
    for item_id, page, fields in (
        (valve, 2, {"manufacturer": "SAMPLE Maker Co", "model_number": "SAMPLE BV-100",
                    "required_attributes": "SAMPLE 600 psi WOG"}),
        (pump, 3, {"manufacturer": "SAMPLE Pump Maker"}),
    ):  # fmt: skip
        row = {"item_id": item_id, **fields, "citations": [{"document_id": spec.doc_id,
                                                            "page": page}]}  # fmt: skip
        aiaccept.accept_item_requirements(bid, people.estimator, row, person=False)
    b = bid.bid_id
    add_submittal(b, "SUB-23-01", "SAMPLE valve product data", items=(valve,), by=by,
                  supplier=VALVE_SUPPLIER)  # fmt: skip
    add_submittal(b, "SUB-23-02", "SAMPLE pump test report", items=(pump,), by=by,
                  supplier=PUMP_SUPPLIER)  # fmt: skip
    valve_file = _file(bid, people, "SAMPLE_valve_data.pdf", VALVE_PAGES)
    pump_file = _file(bid, people, "SAMPLE_pump_cert.pdf", PUMP_PAGES)
    for sub_id, file in (("SUB-23-01", valve_file), ("SUB-23-02", pump_file)):
        record_event(b, sub_id, SubmittalEventKind.RECEIVED, by=by, event_date=DAY,
                     actor="SAMPLE supplier", attachment_id=str(file.file_id))  # fmt: skip
    grant_designation(people.admin, people.manager, Designation.QUALITY_REVIEWER)
    return bid, valve, pump, by, valve_file, pump_file


def _req(file: BidFile | None, page: int | None, answer: str, rid: str) -> dict[str, Any]:
    subs = [] if file is None else [{"document_id": str(file.file_id), "page": page}]
    return {"requirement_id": rid, "answer": answer, "reason": "SAMPLE",
            "requirement_citations": [{"document_id": "SAMPLE-SPEC", "page": 2}],
            "submittal_citations": subs}  # fmt: skip


def test_b81c_template_passes_the_harness() -> None:
    """10.2a "Testing": the PUR-08 template fills from SAMPLE fixtures with every rule."""
    fixtures = {
        "bid": {"bid_no": "SAMPLE-1"},
        "submittal": {"submittal_id": "SUB-SAMPLE-1", "revision": "0", "file_id": "101"},
        "requirements": [{"requirement_id": "MP-0001-EST/model_number",
                          "requirement": "SAMPLE BV-100", "citation": "SAMPLE-SPEC p.2"}],
        "submittal_pages": [{"file_id": "101", "page": 1, "text": "SAMPLE product data"}],
    }  # fmt: skip
    template = submittaltask.PUR_08
    assert Harness().check(template, fixtures, template.task_rules) == []
    assert template.gate_slots == frozenset({"requirements", "submittal_pages"})
    assert submittaltask.NO_STATUS in template.task_rules
    assert tasks.TASKS["PUR-08"].acceptors == ("Quality Reviewer", "Estimator")
    assert tasks.WRITERS["PUR-08"] is submittaltask.write_pur08
    assert set(SubmittalAnswerOut.__args__) == {a.value for a in SubmittalAnswer}  # type: ignore[attr-defined]
    fields = set(SubmittalCheckRow.model_fields)
    assert not {"status", "normalized_status", "approval", "approved_by", "price"} & fields


def test_at_p29_submittal_check(team: Team, ai: FakeNet) -> None:  # noqa: PLR0915
    """AT-P29: Met, Not met or Cannot tell with both citations; only that supplier's
    submittal is sent; the submittal's status changes only by a person's action."""
    bid, valve, pump, by, valve_file, pump_file = _setup(team)
    reqs = submittalcheck.requirements(bid, submittalcheck.current(bid, "SUB-23-01"))
    assert [r.requirement_id for r in reqs] == [f"{valve}/manufacturer", f"{valve}/model_number",
                                                f"{valve}/required_attributes"]  # fmt: skip
    assert {r.citation for r in reqs} == {"SAMPLE-SPEC p.2"}

    # Only that supplier's file: another supplier's file is not attached to this submittal.
    with pytest.raises(tasks.StartRefused, match="not a current PDF attached"):
        submittaltask.start_on_attachment(bid, "SUB-23-01", pump_file.file_id, team.estimator)
    with pytest.raises(tasks.StartRefused, match="Start PUR-08 on a file"):
        tasks.start_task("PUR-08", bid, team.estimator)  # a plain button names no file
    with pytest.raises(tasks.StartRefused, match="Only a person"):
        submittaltask.start_on_attachment(bid, "SUB-23-01", valve_file.file_id, team.outsider)
    assert ai.sent == []

    ai.content = json.dumps({"matrix": [
        _req(valve_file, 1, "Met", f"{valve}/manufacturer"),
        _req(None, None, "Not met", f"{valve}/model_number"),  # no submittal page
        _req(None, None, "Cannot tell", f"{valve}/required_attributes"),
        {**_req(valve_file, 1, "Met", f"{valve}/manufacturer"), "requirement_citations": []},
        _req(pump_file, 1, "Met", f"{valve}/required_attributes"),  # another file's page
    ], "missing_inputs": []})  # fmt: skip
    start = submittaltask.start_on_attachment(bid, "SUB-23-01", valve_file.file_id, team.estimator)
    sent = json.dumps(ai.sent[-1].body)
    assert "SAMPLE VALVE PRODUCT DATA" in sent and "SAMPLE BV-100" in sent
    assert "SAMPLE PUMP CERTIFICATE" not in sent and PUMP_SUPPLIER not in sent
    assert "SAMPLE Pump Maker" not in sent and len(ai.sent) == 1

    # The gateway's scope check refuses any other file or supplier in a PUR-08 request.
    token = CURRENT_START.set(start.pk)
    try:
        good = submittaltask.input_pur08(bid)
        submittaltask.check_scope(bid, good)
        for bad in (
            AiInput(slots=good.slots, file_ids=(str(pump_file.file_id),), supplier=VALVE_SUPPLIER),
            AiInput(slots=good.slots, file_ids=good.file_ids, supplier=PUMP_SUPPLIER),
            AiInput(slots=good.slots, file_ids=good.file_ids, supplier=VALVE_SUPPLIER,
                    quote_suppliers=(VALVE_SUPPLIER,)),
        ):  # fmt: skip
            with pytest.raises(ConfidentialQuoteError):
                submittaltask.check_scope(bid, bad)
    finally:
        CURRENT_START.reset(token)

    rows = list(AiReviewRow.objects.filter(bid=bid, task_id="PUR-08").order_by("row_no"))
    assert len(rows) == 5 and all(r.decision == Decision.PENDING for r in rows)
    assert {r.proposed["answer"] for r in rows} <= {"Met", "Not met", "Cannot tell"}
    assert not SubmittalCheck.objects.filter(bid=bid).exists()  # proposals only

    with pytest.raises(tasks.DecisionRefused, match="Quality Reviewer or Estimator"):
        submittaltask.decide_row(rows[0], team.outsider, Decision.ACCEPTED)
    with pytest.raises(tasks.DecisionRefused, match="on the AI page"):
        tasks.decide(rows[0], team.manager, Decision.ACCEPTED)
    submittaltask.decide_row(rows[0], team.manager, Decision.ACCEPTED)  # Quality Reviewer
    with pytest.raises(tasks.DecisionRefused, match="needs the submittal page"):
        submittaltask.decide_row(rows[1], team.estimator, Decision.ACCEPTED)
    edited = {**rows[1].proposed, "answer": "Cannot tell", "reason": "SAMPLE not shown"}
    submittaltask.decide_row(rows[1], team.estimator, Decision.EDITED, edited)  # the buyer
    submittaltask.decide_row(rows[2], team.manager, Decision.ACCEPTED)
    with pytest.raises(tasks.DecisionRefused, match="must cite the requirement"):
        submittaltask.decide_row(rows[3], team.manager, Decision.ACCEPTED)
    with pytest.raises(tasks.DecisionRefused, match="a page of this file"):
        submittaltask.decide_row(rows[4], team.manager, Decision.ACCEPTED)
    submittaltask.decide_row(rows[4], team.manager, Decision.REJECTED)

    matrix = submittalcheck.matrix(bid, "SUB-23-01", "0")
    got = {m.requirement_id: m for m in matrix}
    assert [(m.answer, m.submittal_pages) for m in matrix] == [
        ("Met", [1]), ("Cannot tell", []), ("Cannot tell", [])]  # fmt: skip
    assert {m.requirement_citation for m in matrix} == {"SAMPLE-SPEC p.2"}
    first = got[f"{valve}/manufacturer"]
    assert (first.file_id, first.supplier, first.created_by_id) == (
        valve_file.file_id, VALVE_SUPPLIER, team.manager.pk)  # fmt: skip
    assert first.requirement == "Manufacturer: SAMPLE Maker Co"
    assert first.ai_review_row_id == rows[0].pk and first.ai_call_log_id == rows[0].call_log_id
    with pytest.raises(ValueError, match="never edited"):
        first.save()

    # The submittal's status changes only by a person's action (5.3).
    sub = Submittal.objects.get(bid=bid, submittal_id="SUB-23-01", is_current=True)
    assert (sub.status, sub.normalized_status) == ("HOLD", "Not started")
    set_status(bid.bid_id, "SUB-23-01", SubmittalStatus.READY, by=by)
    assert Submittal.objects.get(pk=sub.pk).status == SubmittalStatus.READY.value


def test_b81c_refusals_and_choices(team: Team, ai: FakeNet) -> None:
    """A file another supplier's submittal also attaches, a submittal with no supplier and a
    submittal with no accepted requirement are never sent; the AI page lists the files."""
    bid, _valve, pump, by, valve_file, pump_file = _setup(team)
    assert submittaltask.choices(bid) == [
        (f"SUB-23-01|{valve_file.file_id}",
         f"SUB-23-01 rev 0: SAMPLE_valve_data.pdf ({VALVE_SUPPLIER})"),
        (f"SUB-23-02|{pump_file.file_id}",
         f"SUB-23-02 rev 0: SAMPLE_pump_cert.pdf ({PUMP_SUPPLIER})"),
    ]  # fmt: skip
    with pytest.raises(tasks.StartRefused, match="Choose the submittal file"):
        submittaltask.start_on_choice(bid, "", team.estimator)
    record_event(bid.bid_id, "SUB-23-01", SubmittalEventKind.RECEIVED, by=by, event_date=DAY,
                 attachment_id=str(pump_file.file_id))  # fmt: skip
    with pytest.raises(tasks.StartRefused, match="another supplier's submittal"):
        submittaltask.start_on_attachment(bid, "SUB-23-01", pump_file.file_id, team.estimator)

    add_submittal(bid.bid_id, "SUB-23-03", "SAMPLE no supplier", items=(pump,), by=by)
    other = _file(bid, team, "SAMPLE_other.pdf", ["SAMPLE other data"])
    record_event(bid.bid_id, "SUB-23-03", SubmittalEventKind.RECEIVED, by=by, event_date=DAY,
                 attachment_id=str(other.file_id))  # fmt: skip
    with pytest.raises(tasks.StartRefused, match="names no supplier"):
        submittaltask.start_on_attachment(bid, "SUB-23-03", other.file_id, team.estimator)

    add_submittal(bid.bid_id, "SUB-23-04", "SAMPLE no items", by=by, supplier=PUMP_SUPPLIER)
    lone = _file(bid, team, "SAMPLE_lone.pdf", ["SAMPLE lone data"])
    record_event(bid.bid_id, "SUB-23-04", SubmittalEventKind.RECEIVED, by=by, event_date=DAY,
                 attachment_id=str(lone.file_id))  # fmt: skip
    with pytest.raises(MissingGateInputs):  # no requirement: the gate slot stops the call
        submittaltask.start_on_attachment(bid, "SUB-23-04", lone.file_id, team.estimator)
    assert ai.sent == []
