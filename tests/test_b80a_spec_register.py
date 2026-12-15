"""B80a: specification register (TKO-05) and the double-count check across packages
(design 8.3a, 8.3c, 10.2a). SAMPLE data only: synthetic drawings and a synthetic
specification made by WeasyPrint, a fake AI service; no real bid, document or model.

Done when: AT-T19 (test_at_t19_double_count_check) and AT-T28
(test_at_t28_specification_sections) pass; the TKO-05 template passes the harness
(test_b80a_template_passes_the_harness).
"""

import json
from collections.abc import Iterator
from datetime import date
from pathlib import Path

import pytest
from test_b18a_steps import Team
from test_b27a_gateway import Gate, _connector
from test_b34_takeoff import _pdf, _stored, team  # noqa: F401
from test_b35a_measure import _pts, _save, _sheet
from test_b38a_workbook import _bid
from test_b41a_tko import _rows
from test_b41b_tko03 import BOXES, _plan
from test_b65_clients import FakeNet
from test_b68b_checks import _count, _row

from app.ai import spectask, tasks, tkochecks, tkocount, tkoscan, tkotasks, tkotemplates
from app.ai.clients import provider_clients
from app.ai.contracts import UNKNOWN_SLOT, Connector, MissingGateInputs
from app.ai.gateway import Gateway
from app.ai.models import AiReviewRow, Decision
from app.ai.prompting import Harness
from app.core.access import DbRoleTable
from app.estimating.models import Bid, Document
from app.rules.tracked import Tracked
from app.takeoff import qa, specs
from app.takeoff.detail import save_line
from app.takeoff.models import DetailLine, SpecSection

SPEC_PAGES = [
    "SAMPLE PROJECT MANUAL\nSAMPLE TABLE OF CONTENTS",
    "SECTION SAMPLE 23 05 23\nSAMPLE GENERAL-DUTY VALVES FOR HVAC PIPING\n"
    "SAMPLE bronze ball valves\nSAMPLE submit product data for each valve",
    "SECTION SAMPLE 23 21 13\nSAMPLE HYDRONIC PIPING\nSAMPLE pressure test at 150 psig",
]


def _gateway(people: Team, net: FakeNet, conn: Connector) -> Gateway:
    return Gateway(
        clients=provider_clients(net),
        templates=dict(tkotasks.TEMPLATES),
        authority=DbRoleTable(),
        timeout_s=30,
        gate=Gate(frozenset(), str(people.compliance.pk), conn, True),
        post_processors={"TKO-03": tkocount.recount},
    )


@pytest.fixture
def ai(team: Team) -> Iterator[FakeNet]:  # noqa: F811
    conn, net = _connector(image_input=True).as_connector(), FakeNet()
    tasks.set_gateway_factory(lambda: _gateway(team, net, conn))
    yield net
    tasks.set_gateway_factory(None)


def _spec_doc(bid: Bid, people: Team, pages: list[str], doc_id: str = "SAMPLE-SPEC") -> Document:
    """A SAMPLE specification registered as a T2 document of the bid."""
    from django.conf import settings

    name = f"{doc_id}.pdf"
    stored = _stored(bid, name, _pdf(pages), people, Path(settings.BIDSUITE_FILES_ROOT))
    row = Document(bid=bid, doc_id=doc_id, file_name=name, title="SAMPLE Specifications",
                   document_type="Specifications", date_received=date(2026, 11, 2),
                   marking="None", attachment=stored, sha256=stored.sha256,
                   created_by=people.manager)  # fmt: skip
    row.save()
    return row


def _cite(doc: Document, *pages: int) -> list[dict[str, object]]:
    return [{"document_id": doc.doc_id, "page": p} for p in pages]


def _sections(doc: Document, hidden: DetailLine) -> list[dict[str, object]]:
    return [
        {"kind": "Section", "section_number": "SAMPLE 23 05 23",
         "title": "SAMPLE GENERAL-DUTY VALVES FOR HVAC PIPING",
         "products": [{"text": "SAMPLE bronze ball valves", "page": 2}],
         "requirements": [{"kind": "Submittal", "text": "SAMPLE product data", "page": 2}],
         "citations": _cite(doc, 2)},
        {"kind": "Section", "section_number": "SAMPLE 23 21 13",
         "title": "SAMPLE HYDRONIC PIPING",
         "requirements": [{"kind": "Testing", "text": "SAMPLE pressure test", "page": 3}],
         "citations": []},  # no page cited
        {"kind": "Line", "section_number": "SAMPLE 23 05 23", "item_id": hidden.item_id,
         "citations": _cite(doc, 2)},
    ]  # fmt: skip


def _sent(net: FakeNet) -> str:
    return json.dumps(net.sent[-1].body, ensure_ascii=False)


def test_b80a_template_passes_the_harness() -> None:
    """10.2a "Testing": TKO-05 fills from SAMPLE fixtures with every slot and rule."""
    five = tkotemplates.TKO_05
    fixtures: dict[str, object] = {
        "bid": {"bid_no": "SAMPLE-1"},
        "document": {"doc_id": "SAMPLE-SPEC", "title": "SAMPLE Specifications"},
        "pages": [{"page": 1, "text": "SECTION SAMPLE 23 05 23"}],
        "register": [],
        "lines": [{"item_id": "MECH-0001", "description": "SAMPLE valve"}],
    }
    assert Harness().check(five, fixtures, five.task_rules) == []
    assert (five.template_id, five.version) == ("TPL-TKO-05", "1.0")
    assert five.gate_slots == frozenset({"pages"})
    assert "TKO-05" in tasks.TASKS and "TKO-05" in tasks.WRITERS
    assert tasks.TASKS["TKO-05"].rows_field == "sections"


@pytest.mark.django_db
def test_at_t19_double_count_check(team: Team) -> None:  # noqa: F811
    """AT-T19: two count marks on one spot, one shape measured twice, or two identical lines
    in the same or in different packages each give a QA warning (never a Fail)."""
    sheet = _sheet(team)
    bid = sheet.bid
    assert _row(qa.run(bid), qa.DOUBLE).result is qa.Result.PASS

    a = _count(sheet, team, "V1", (10, 10))
    b = _count(sheet, team, "V2", (10, 10))  # the same spot
    run = _pts((0, 0), (180, 0))
    first = _save(sheet, team, "Length", {"points": run}, description="SAMPLE pipe A")
    second = _save(sheet, team, "Length", {"points": run}, description="SAMPLE pipe B")
    lines = [
        save_line(bid, package=package, description="SAMPLE hanger", method="Counted",
                  unit="EA", raw_quantity=Tracked.unknown("SAMPLE"), confidence="Low",
                  by=team.manager)
        for package in ("MECH", "MECH", "PLMB")
    ]  # fmt: skip

    row = _row(qa.run(bid), qa.DOUBLE)

    assert row.result is qa.Result.WARNING and not row.blocks
    text = "\n".join(row.details)
    assert f"{a.item_id} and {b.item_id}: two count marks on the same spot" in text
    assert f"{first.item_id} and {second.item_id}: same shape measured twice" in text
    assert f"{lines[0].item_id} and {lines[1].item_id}: identical lines (same package)" in text
    assert (
        f"{lines[0].item_id} and {lines[2].item_id}: identical lines (different packages)" in text
    )


@pytest.mark.django_db
def test_at_t28_specification_sections(team: Team, ai: FakeNet) -> None:  # noqa: F811
    """AT-T28: TKO-05 section rows each cite their page and enter the register only when the
    Estimator accepts them; the specification slot of TKO-03 and TKO-04 is filled from
    accepted sections and is Unknown otherwise."""
    bid, _run, hidden = _bid(team)
    plan = _plan(team)
    doc = _spec_doc(bid, team, SPEC_PAGES)
    assert tkotasks.specs_slot(bid) == UNKNOWN_SLOT

    ai.content = json.dumps(
        {
            "counts": [
                {
                    "tag": "V1",
                    "count": 2,
                    "boxes": BOXES,
                    "citations": [{"document_id": "1", "page": 1}],
                }
            ]
        }
    )
    tkocount.start_count(plan, "V1", team.estimator)  # fmt: skip
    assert "Governing specification sections" in _sent(ai)
    assert "SAMPLE 23 05 23" not in _sent(ai)  # Unknown: no register yet

    ai.content = json.dumps({"sections": _sections(doc, hidden)})
    spectask.start_on_document(doc, team.estimator)
    text = _sent(ai)
    assert "Specification pages" in text and "SAMPLE bronze ball valves" in text
    assert hidden.item_id in text  # a line with a blank Material/Spec Ref
    rows = _rows("TKO-05")
    assert [r.decision for r in rows] == [Decision.PENDING] * 3
    assert not SpecSection.objects.filter(bid=bid).exists()  # proposals change nothing
    assert tkochecks.check(rows[0]) == tkochecks.Checked()  # 8.4b is for drawing pages

    with pytest.raises(tasks.DecisionRefused, match="accept the section first"):
        tasks.decide(rows[2], team.estimator, Decision.ACCEPTED)
    with pytest.raises(tasks.DecisionRefused, match="cite a page"):
        tasks.decide(rows[1], team.estimator, Decision.ACCEPTED)
    assert AiReviewRow.objects.get(pk=rows[1].pk).decision == Decision.PENDING

    tasks.decide(rows[0], team.estimator, Decision.ACCEPTED)
    tasks.decide(rows[1], team.estimator, Decision.REJECTED)
    section = SpecSection.objects.get(bid=bid)
    assert (section.section_number, section.doc_id, section.pages) == (
        "SAMPLE 23 05 23", "SAMPLE-SPEC", [2])  # fmt: skip
    assert section.accepted_by == team.estimator
    assert section.requirements == [{"kind": "Submittal", "text": "SAMPLE product data",
                                     "page": 2}]  # fmt: skip
    assert specs.options(bid) == [("SAMPLE 23 05 23", str(section))]

    rows = _rows("TKO-05")
    row = next(r for r in rows if r.proposed["kind"] == "Line")
    with pytest.raises(tasks.DecisionRefused, match="already decided"):
        tasks.decide(rows[0], team.estimator, Decision.ACCEPTED)
    tasks.decide(AiReviewRow.objects.get(pk=row.pk), team.estimator, Decision.ACCEPTED)
    assert DetailLine.objects.get(pk=hidden.pk).material_spec == "SAMPLE 23 05 23"

    slot = tkotasks.specs_slot(bid)
    assert isinstance(slot, list) and slot[0]["section_number"] == "SAMPLE 23 05 23"
    tkocount.start_count(plan, "V1", team.estimator)
    assert "SAMPLE 23 05 23" in _sent(ai)  # TKO-03
    ai.content = json.dumps({"candidates": []})
    tkoscan.start_scan(bid, "MECH", team.estimator)
    assert "SAMPLE 23 05 23" in _sent(ai) and "SAMPLE product data" in _sent(ai)  # TKO-04


@pytest.mark.django_db
def test_b80a_refusals(team: Team, ai: FakeNet) -> None:  # noqa: F811
    """No document, a specification with no text layer (gate slot Unknown), a section twice,
    and a section of a document outside the register are refused."""
    bid, _run, _hidden = _bid(team)
    with pytest.raises(tasks.StartRefused, match="specification document"):
        tasks.start_task("TKO-05", bid, team.estimator)
    raster = _spec_doc(bid, team, [""], doc_id="SAMPLE-SCAN")
    with pytest.raises(MissingGateInputs):
        spectask.start_on_document(raster, team.estimator)
    assert not ai.sent  # the gate stopped the call

    def add(doc_id: str, number: str = "SAMPLE 01", page: int = 1) -> SpecSection:
        return specs.add_section(bid, section_number=number, title="SAMPLE", doc_id=doc_id,
                                 pages=[page], source="SAMPLE", by=team.estimator)  # fmt: skip

    add("SAMPLE-SCAN")
    with pytest.raises(specs.SpecRefused, match="already in the register"):
        add("SAMPLE-SCAN")
    with pytest.raises(specs.SpecRefused, match="not a document"):
        add("SAMPLE-NONE")
    with pytest.raises(specs.SpecRefused, match="page number"):
        add("SAMPLE-SCAN", "SAMPLE 02", 0)
