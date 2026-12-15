"""Block B78a: AI tasks EST-18 Wage determination read, EST-19 RFI draft and EST-20 Meeting
notes (design 7.8, 7.4d, 4D.4 C, 10.2a, 10.4). Done when: test_at_e31_wage_determination_read,
test_at_e32_rfi_draft, test_at_e33_meeting_notes; the templates pass the B28 harness.
SAMPLE data only; no real AI service, wage determination or meeting."""

import json
from collections.abc import Iterator
from decimal import Decimal
from typing import Any

import pytest
from pydantic import ValidationError
from test_b18a_steps import Team, _bid
from test_b19a_grids import _doc, _file
from test_b20a_estimate import WAGE, _item
from test_b27a_gateway import Gate, _connector
from test_b59b_wage_decisions import _labor, _line
from test_b59b_wage_decisions import team as team  # noqa: PLC0414
from test_b65_clients import FakeNet

from app.ai import notestask, tasks, wagetask
from app.ai.clients import provider_clients
from app.ai.contracts import Connector, MissingGateInputs
from app.ai.gateway import Gateway
from app.ai.models import AiOffer, AiReviewRow, Decision
from app.ai.prompting import Harness
from app.ai.schemas import uncited_not_verified
from app.ai.schemas.estimating import NoteRow, RfiDraftRow, WageRateRow, WageReadOut
from app.core.access import DbRoleTable
from app.estimating import evaluation, missing
from app.estimating import wagedecisions as wd
from app.estimating.models import (
    Bid,
    CalendarEvent,
    ComplianceReq,
    Qualification,
    Rfi,
    WageDecision,
    WageRate,
)
from app.rules.categories import InformationCategory
from app.rules.contracts import Marker
from app.rules.tracked import Tracked

TASK_IDS = ("EST-18", "EST-19", "EST-20")
P2 = [{"document_id": "D-020", "revision": "", "page": 2, "record": ""}]
WD_TEXT = "SAMPLE determination D-020 p.2: SAMPLE Pipefitter 42.00 + 11.00; SAMPLE Laborer 30.00"
NOTES = "SAMPLE pre-bid minutes D-030 p.1: site visit 2026-12-20 10:00; owner supplies valves"


def _gateway(team: Team, net: FakeNet, conn: Connector) -> Gateway:
    return Gateway(
        clients=provider_clients(net),
        templates=dict(wagetask.TEMPLATES) | dict(notestask.TEMPLATES),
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
    wagetask.WAGE_TEXT["determination"] = lambda b, d: None
    notestask.NOTES_TEXT["notes"] = lambda b, d: None


def _rows(bid: Bid, task_id: str) -> list[AiReviewRow]:
    return list(AiReviewRow.objects.filter(bid=bid, task_id=task_id).order_by("row_no"))


def _sent(net: FakeNet) -> str:
    return json.dumps(net.sent[-1].body)


def test_b78a_templates_pass_the_harness() -> None:
    """10.2a "Testing": each template fills from SAMPLE fixtures with every rule present;
    no schema has a total, status, approval or price field."""
    bid = {"bid_no": "SAMPLE-1"}
    fixtures = (
        (wagetask.EST_18, {"bid": bid, "document": {"doc_id": "D-020"},
                           "determination": WD_TEXT, "recorded": []}),
        (notestask.EST_19, {"bid": bid, "subject": {"field_key": "SAMPLE.key"},
                            "register": [], "rfis": []}),
        (notestask.EST_20, {"bid": bid, "document": {"doc_id": "D-030"}, "notes": NOTES,
                            "recorded": {}}),
    )  # fmt: skip
    for template, values in fixtures:
        assert Harness().check(template, values, template.task_rules) == []
    assert wagetask.EST_18.gate_slots == frozenset({"determination"})
    assert notestask.EST_19.gate_slots == frozenset({"subject"})
    assert notestask.EST_20.gate_slots == frozenset({"notes"})
    assert tasks.TASKS["EST-18"].acceptors == ("Contracts Lead",)
    assert tasks.TASKS["EST-19"].acceptors == ("Estimator", "Bid Coordinator")
    assert tasks.TASKS["EST-20"].acceptors == ("Bid Coordinator",)
    assert tasks.WRITERS["EST-18"] is wagetask.write_18
    assert tasks.WRITERS["EST-19"] is notestask.write_19
    assert tasks.WRITERS["EST-20"] is notestask.write_20
    banned = {"total", "status", "approved_by", "price", "governs", "checked_by", "owner"}
    for row in (WageRateRow, RfiDraftRow, NoteRow):
        assert not banned & set(row.model_fields)


ANSWER_18: dict[str, Any] = {
    "rates": [
        {"source_doc_id": "D-020", "identifier": "SAMPLE-WD-0001", "modification_no": "0",
         "locality": "SAMPLE County", "construction_type": "Building",
         "published_date": "2026-11-01", "classification": WAGE,
         "base_rate": {"value": "42.00", "citations": P2},
         "fringe": {"value": "11.00", "citations": P2}, "citations": P2},
        {"source_doc_id": "D-020", "identifier": "SAMPLE-WD-0001", "modification_no": "0",
         "locality": "SAMPLE County", "construction_type": "Building",
         "classification": "SAMPLE Laborer", "base_rate": {"value": "30.00", "citations": P2},
         "fringe": {"value": None, "marker": "Unknown"}, "citations": P2},
        {"source_doc_id": "D-020", "identifier": "SAMPLE-WD-0001", "modification_no": "0",
         "locality": "SAMPLE County", "construction_type": "Building",
         "classification": "SAMPLE Electrician", "base_rate": {"value": "50.00"},
         "citations": P2},
        {"source_doc_id": "D-020", "identifier": "SAMPLE-WD-0001", "modification_no": "0",
         "locality": "SAMPLE County", "construction_type": "Building",
         "classification": "SAMPLE Plumber", "base_rate": {"value": "44.00", "citations": P2},
         "citations": P2},
    ],
    "missing_inputs": [],
}  # fmt: skip


@pytest.mark.django_db
def test_at_e31_wage_determination_read(team: Team, ai: FakeNet) -> None:
    """AT-E31: EST-18 proposes classifications, base rates and fringes, each citing its page;
    nothing enters wage_rate until the Contracts Lead accepts each row; the program, not the
    model, computes totals; gate G-5 still decides which determination governs."""
    bid = _bid(team, "SAMPLE-B78A-E31")
    _item(bid, team, "MP-EST-0001")
    file = _file(bid, "SAMPLE-wage-determination.pdf", team.lead)
    _doc(bid, "D-020", file, team.lead, document_type="Wage determination", title="SAMPLE WD")
    (offer,) = AiOffer.objects.filter(bid=bid, task_id="EST-18")
    assert offer.source == f"document:{bid.bid_id}:D-020" and ai.sent == []

    with pytest.raises(MissingGateInputs):  # a button start names no determination
        tasks.start_task("EST-18", bid, team.lead)
    wagetask.WAGE_TEXT["determination"] = lambda b, d: WD_TEXT
    ai.content = json.dumps(ANSWER_18)
    with pytest.raises(tasks.StartRefused, match="Only a person"):
        tasks.accept_offer(offer, team.outsider)
    tasks.accept_offer(offer, team.lead)
    assert WD_TEXT in _sent(ai)
    rows = _rows(bid, "EST-18")
    assert [r.proposed["classification"] for r in rows] == [
        WAGE, "SAMPLE Laborer", "SAMPLE Electrician", "SAMPLE Plumber"]  # fmt: skip
    assert rows[2].proposed["base_rate"]["marker"] == Marker.NOT_VERIFIED.value  # no page
    assert not WageDecision.objects.filter(bid=bid).exists()  # proposals only
    assert not WageRate.objects.filter(decision__bid=bid).exists()

    with pytest.raises(tasks.DecisionRefused, match="Contracts Lead"):
        tasks.decide(rows[0], team.estimator, Decision.ACCEPTED)
    tasks.decide(rows[0], team.lead, Decision.ACCEPTED)
    tasks.decide(rows[1], team.lead, Decision.ACCEPTED)
    with pytest.raises(tasks.DecisionRefused, match="citation to its page in D-020"):
        tasks.decide(rows[2], team.lead, Decision.ACCEPTED)
    tasks.decide(rows[3], team.lead, Decision.REJECTED)
    with pytest.raises(tasks.DecisionRefused, match="already recorded"):
        tasks.decide(AiReviewRow.objects.get(pk=rows[2].pk), team.lead, Decision.EDITED,
                     {**rows[0].proposed})  # fmt: skip
    assert AiReviewRow.objects.get(pk=rows[2].pk).decision == Decision.PENDING

    (decision,) = WageDecision.objects.filter(bid=bid)
    assert (decision.status, decision.source_doc_id, decision.checked_by_id) == (
        "Proposed", "D-020", None)  # fmt: skip
    got = {r.classification: r for r in WageRate.objects.filter(decision=decision)}
    assert set(got) == {WAGE, "SAMPLE Laborer"}  # the rejected and refused rows added nothing
    base: Tracked = getattr(got[WAGE], "base_rate")  # noqa: B009 (TrackedField property)
    fringe: Tracked = getattr(got["SAMPLE Laborer"], "fringe")  # noqa: B009
    assert (base.value, base.source_ref) == (Decimal("42.00"), "D-020 p.2")
    assert fringe.marker is Marker.UNKNOWN

    # The program computes the total: 60 h x (42 + 11) x 1.30 burden (bid rate row).
    labor = _labor(_line(bid, team, "MP-EST-0001", "SAMPLE-WD-0001 / Mod 0"))
    assert labor.value == Decimal("4134")
    with pytest.raises(ValidationError):  # a total from the model fails the schema
        WageReadOut.model_validate({**ANSWER_18, "total": "4134"})
    with pytest.raises(ValidationError):
        WageRateRow.model_validate({**ANSWER_18["rates"][0], "total": {"value": "53"}})

    # G-5 still decides: the accepted rows leave the decision Proposed until determined.
    def g5() -> str:
        return {g.check_id: g for g in evaluation.evaluate(bid).gates}[wd.GATE_ID].outcome

    assert g5() != "Passed"
    assert any("no Governing wage decision" in r for r in wd.problems(bid))
    wd.record_check(decision, by=team.lead)
    evidence = _file(bid, "SAMPLE-determination-evidence.pdf", team.lead)
    wd.determine(decision, by=team.lead, authority="SAMPLE authority", file_id=str(evidence.pk))
    assert g5() == "Passed"
    other = {**ANSWER_18["rates"][3], "classification": "SAMPLE Welder"}
    row = AiReviewRow.objects.get(pk=rows[2].pk)
    with pytest.raises(tasks.DecisionRefused, match="G-5 has decided it"):
        tasks.decide(row, team.lead, Decision.EDITED, other)


ANSWER_19: dict[str, Any] = {
    "rfis": [
        {"subject": "", "rfi_id": "RFI-AI-1", "doc_id": "D-001", "location": "SAMPLE 1.2",
         "question": "SAMPLE: please confirm the missing value",
         "suggested_resolution": "SAMPLE: state it in an addendum",
         "citations": [{"document_id": "D-001", "page": 4}]},
        {"subject": "", "rfi_id": "RFI-AI-2", "question": "SAMPLE: uncited",
         "citations": []},
        {"subject": "SAMPLE.not.missing", "rfi_id": "RFI-AI-3", "question": "SAMPLE: wrong",
         "citations": [{"document_id": "D-001", "page": 4}]},
        {"subject": "", "rfi_id": "RFI-AI-4", "question": "SAMPLE: second question",
         "citations": [{"document_id": "D-001", "page": 5}]},
        {"subject": "", "rfi_id": "RFI-AI-5", "question": "SAMPLE: rejected",
         "citations": [{"document_id": "D-001", "page": 6}]},
    ],
    "missing_inputs": [],
}  # fmt: skip


@pytest.mark.django_db
def test_at_e32_rfi_draft(team: Team, ai: FakeNet) -> None:
    """AT-E32: EST-19 drafts an RFI only from a recorded conflict, Unknown or missing input,
    cites its documents, and creates no RFI until the Estimator or Bid Coordinator accepts."""
    bid = _bid(team, "SAMPLE-B78A-E32")
    _doc(bid, "D-001", _file(bid, "SAMPLE-specs.pdf", team.estimator), team.estimator,
         document_type="Specification", title="SAMPLE specifications")  # fmt: skip
    key = missing.missing_inputs(bid)[0].field_key
    answer = {"rfis": [{**r, "subject": r["subject"] or key} for r in ANSWER_19["rfis"]]}

    with pytest.raises(MissingGateInputs):  # a plain button start names no input
        tasks.start_task("EST-19", bid, team.estimator)
    with pytest.raises(tasks.StartRefused, match="not a missing or Unknown input"):
        notestask.draft_rfi(bid, team.estimator, "SAMPLE.not.missing")
    assert ai.sent == []
    ai.content = json.dumps(answer)
    notestask.draft_rfi(bid, team.estimator, key)
    assert key in _sent(ai) and "D-001" in _sent(ai)
    rows = _rows(bid, "EST-19")
    assert len(rows) == 5 and not Rfi.objects.filter(bid=bid).exists()

    with pytest.raises(tasks.DecisionRefused, match="Estimator or Bid Coordinator"):
        tasks.decide(rows[0], team.outsider, Decision.ACCEPTED)
    tasks.decide(rows[0], team.coordinator, Decision.ACCEPTED)
    with pytest.raises(tasks.DecisionRefused, match="citation to a document"):
        tasks.decide(rows[1], team.coordinator, Decision.ACCEPTED)
    with pytest.raises(tasks.DecisionRefused, match="no longer a missing input"):
        tasks.decide(rows[2], team.estimator, Decision.ACCEPTED)
    tasks.decide(rows[3], team.estimator, Decision.ACCEPTED)
    tasks.decide(rows[4], team.estimator, Decision.REJECTED)
    dup = {**rows[3].proposed, "question": "SAMPLE: same ID again"}
    with pytest.raises(tasks.DecisionRefused, match="RFI log"):
        tasks.decide(AiReviewRow.objects.get(pk=rows[1].pk), team.estimator, Decision.EDITED, dup)

    got = list(Rfi.objects.filter(bid=bid).order_by("rfi_id"))
    assert [(r.rfi_id, r.origin, r.doc_id) for r in got] == [
        ("RFI-AI-1", "Estimating", "D-001"), ("RFI-AI-4", "Estimating", None)]  # fmt: skip
    assert got[0].suggested_resolution == "SAMPLE: state it in an addendum"


ANSWER_20: dict[str, Any] = {
    "proposals": [
        {"kind": "RFI", "rfi": {"rfi_id": "RFI-N-1", "question": "SAMPLE: who supplies valves?",
                                "conflict_between": "SAMPLE minutes vs spec 1.2"},
         "citations": [{"document_id": "D-030", "page": 1}]},
        {"kind": "Assumption", "assumption": {"qual_id": "A-N-1",
                                              "text": "SAMPLE: owner supplies valves"},
         "citations": [{"document_id": "D-030", "page": 1}]},
        {"kind": "Calendar event", "event": {"event_id": "E-N-1", "event": "Site Visit",
                                             "due_date": "2026-12-20", "due_time": "10:00"},
         "citations": [{"document_id": "D-030", "page": 1}]},
        {"kind": "Compliance row", "requirement": {"req_id": "R-N-1",
                                                   "obligation": "SAMPLE: sign in at the gate"},
         "citations": [{"document_id": "D-030", "page": 1}]},
        {"kind": "RFI", "rfi": {"rfi_id": "RFI-N-5", "question": "SAMPLE: not from notes"},
         "citations": [{"document_id": "D-031", "page": 2}]},
        {"kind": "Assumption", "assumption": {"qual_id": "A-N-6", "text": "SAMPLE: rejected"},
         "citations": [{"document_id": "D-030", "page": 1}]},
    ],
    "missing_inputs": [],
}  # fmt: skip


@pytest.mark.django_db
def test_at_e33_meeting_notes(team: Team, ai: FakeNet) -> None:
    """AT-E33: EST-20 proposes RFIs, assumptions, calendar events and compliance rows from
    uploaded notes, each citing the notes; each enters the bid only when the Bid Coordinator
    accepts it."""
    bid = _bid(team, "SAMPLE-B78A-E33")
    notes = _file(bid, "SAMPLE-pre-bid-minutes.pdf", team.coordinator)
    _doc(bid, "D-030", notes, team.coordinator, document_type="Pre-bid minutes",
         title="SAMPLE minutes")  # fmt: skip
    _doc(bid, "D-031", _file(bid, "SAMPLE-spec.pdf", team.coordinator), team.coordinator,
         document_type="Specification")  # fmt: skip
    (offer,) = AiOffer.objects.filter(bid=bid, task_id="EST-20")
    assert offer.source == f"document:{bid.bid_id}:D-030" and ai.sent == []
    assert not AiOffer.objects.filter(bid=bid, task_id="EST-20", source__endswith="D-031")

    with pytest.raises(MissingGateInputs):  # a button start names no notes
        tasks.start_task("EST-20", bid, team.coordinator)
    with pytest.raises(ValidationError):  # kind names the one part filled
        NoteRow.model_validate({**ANSWER_20["proposals"][0], "kind": "Assumption"})
    notestask.NOTES_TEXT["notes"] = lambda b, d: NOTES
    ai.content = json.dumps(ANSWER_20)
    tasks.accept_offer(offer, team.coordinator)
    assert NOTES in _sent(ai)
    rows = _rows(bid, "EST-20")
    assert [r.proposed["kind"] for r in rows] == [
        "RFI", "Assumption", "Calendar event", "Compliance row", "RFI", "Assumption"]  # fmt: skip
    assert not Rfi.objects.filter(bid=bid).exists()
    assert not Qualification.objects.filter(bid=bid).exists()
    assert not CalendarEvent.objects.filter(bid=bid).exists()
    assert not ComplianceReq.objects.filter(bid=bid).exists()

    with pytest.raises(tasks.DecisionRefused, match="Bid Coordinator"):
        tasks.decide(rows[0], team.estimator, Decision.ACCEPTED)
    for row in rows[:4]:
        tasks.decide(row, team.coordinator, Decision.ACCEPTED)
    with pytest.raises(tasks.DecisionRefused, match="meeting or site-visit notes"):
        tasks.decide(rows[4], team.coordinator, Decision.ACCEPTED)
    tasks.decide(rows[5], team.coordinator, Decision.REJECTED)

    (rfi,) = Rfi.objects.filter(bid=bid)
    assert (rfi.rfi_id, rfi.origin, rfi.doc_id) == ("RFI-N-1", "Estimating", "D-030")
    (assumption,) = Qualification.objects.filter(bid=bid)
    assert (assumption.qual_id, assumption.kind) == ("A-N-1", "Assumption")
    (event,) = CalendarEvent.objects.filter(bid=bid)
    assert (event.event_id, event.event, event.controlling_source) == (
        "E-N-1", "Site Visit", "Notes D-030")  # fmt: skip
    (req,) = ComplianceReq.objects.filter(bid=bid)
    assert (req.req_id, req.source_doc_id, req.applicability) == ("R-N-1", "D-030", "Not verified")
