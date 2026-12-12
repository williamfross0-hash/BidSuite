"""B46b: Purchasing AI tasks PUR-03 (submittals and deliverables) and PUR-04 (sources and
exceptions), and the whole of AT-P20 (design 9.1, 9.2a, 9.2b, 9.5, 9.6, 10.2a). SAMPLE data
only: no real contract, clause, seller, part or price.

Done when: AT-P20 passes for all four tasks ("PUR-01 to PUR-04 results land only on their own
records (item requirements, Flowdowns, Submittals, Sources and Exceptions), each Not
verified with citations, and change nothing until accepted").
"""

import json
from collections.abc import Iterator
from typing import Any

import pytest
from test_b18a_steps import Team
from test_b20a_estimate import team  # noqa: F401
from test_b27a_gateway import Gate, _connector
from test_b43_vendors_quotes import _item
from test_b44b_flowdowns import _in_package
from test_b46a_pur_tasks import CONTRACT, _baseline, _bid, _cite, _cites, _proposed, _req
from test_b65_clients import FakeNet

from app.ai import purtasks, purtemplates, tasks
from app.ai.clients import provider_clients
from app.ai.contracts import Connector, MissingGateInputs
from app.ai.gateway import Gateway
from app.ai.models import AiReviewRow, Decision
from app.ai.prompting import Harness
from app.ai.schemas import uncited_not_verified
from app.core.access import DbRoleTable
from app.estimating.models import Bid
from app.purchasing import aiaccept
from app.purchasing.models import (
    ExceptionLink,
    FieldBaseline,
    Flowdown,
    ItemRequirement,
    ItemSubmittal,
    PurchasingException,
    PurchasingItem,
    Quote,
    SourceCitation,
    Submittal,
)

pytestmark = pytest.mark.django_db

PUR = ("PUR-01", "PUR-02", "PUR-03", "PUR-04")


def _gateway(team: Team, net: FakeNet, conn: Connector) -> Gateway:  # noqa: F811
    return Gateway(
        clients=provider_clients(net),
        templates=dict(purtemplates.TEMPLATES),
        authority=DbRoleTable(),
        timeout_s=30,
        gate=Gate(frozenset(), str(team.compliance.pk), conn, True),
        post_processors=dict.fromkeys(PUR, uncited_not_verified),
    )


@pytest.fixture
def ai(team: Team) -> Iterator[FakeNet]:  # noqa: F811
    conn, net = _connector().as_connector(), FakeNet()
    tasks.set_gateway_factory(lambda: _gateway(team, net, conn))
    yield net
    tasks.set_gateway_factory(None)
    purtasks.TEXT_SOURCES["contract"] = lambda bid: None


def _run(
    net: FakeNet,
    task: str,
    bid: Bid,
    team: Team,  # noqa: F811
    answer: dict[str, Any],
) -> list[AiReviewRow]:
    purtasks.TEXT_SOURCES["contract"] = lambda bid: CONTRACT
    net.content = json.dumps(answer)
    start = tasks.start_task(task, bid, team.estimator)
    return list(AiReviewRow.objects.filter(start=start).order_by("row_no"))


def _sub(title: str, page: int | None = 12, **more: object) -> dict[str, object]:
    return {"deliverable_type": "Construction submittal", "title": title,
            "citations": _cite(page), **more}  # fmt: skip


def _finding(kind: str, page: int | None = 4, **more: object) -> dict[str, object]:
    return {"kind": kind, "citations": _cite(page), **more}


def _snapshot(bid: Bid) -> dict[str, int]:
    """How many rows each Purchasing record holds on the bid (citations per record type)."""
    counts = {
        "item_requirement": ItemRequirement.objects.filter(bid=bid).count(),
        "flowdown": Flowdown.objects.filter(bid=bid).count(),
        "submittal": Submittal.objects.filter(bid=bid).count(),
        "item_submittal": ItemSubmittal.objects.filter(bid=bid).count(),
        "exception": PurchasingException.objects.filter(bid=bid).count(),
        "exception_link": ExceptionLink.objects.filter(bid=bid).count(),
        "quote": Quote.objects.filter(bid=bid).count(),
        "baseline": FieldBaseline.objects.filter(bid=bid).count(),
    }
    for kind in ("Item", "Submittal", "Flowdown", "Quote", "Exception"):
        counts[f"cite:{kind}"] = SourceCitation.objects.filter(bid=bid, record_type=kind).count()
    return counts


def _changed(before: dict[str, int], after: dict[str, int]) -> set[str]:
    return {k for k in before if before[k] != after[k]}


def test_b46b_templates_pass_the_harness() -> None:
    """10.2a "Testing": PUR-03 and PUR-04 fill from SAMPLE fixtures with every rule present;
    all four PUR tasks are registered with their writers."""
    fixtures: dict[str, object] = {
        "bid": {"bid_no": "SAMPLE-1"},
        "register": [{"doc_id": "D-001"}],
        "contract": CONTRACT,
        "items": [{"item_id": "MP-0001", "description": "SAMPLE valve"}],
        "search": {"search_mode": "Vendors list only", "vendors": []},
        "exceptions": [],
        "flowdowns": [],
        "packages": [{"package_id": "PO-1"}],
        "submittals": [{"submittal_id": "SUB-SAMPLE-1"}],
        "requirements": {"items": [], "submittals": [], "flowdowns": []},
        "sources": [{"doc_id": "D-001"}],
    }
    for template in (purtemplates.PUR_03, purtemplates.PUR_04):
        used = {s.name for s in template.slots}
        filled = {k: v for k, v in fixtures.items() if k in used}
        assert Harness().check(template, filled, template.task_rules) == []
        assert template.gate_slots == frozenset({"contract"})
    assert "CDRL item (DD 1423)" in " ".join(purtemplates.PUR_03.task_rules)
    for task in PUR:
        assert task in tasks.TASKS and task in tasks.WRITERS


def test_at_p20_pur03_submittals(team: Team, ai: FakeNet) -> None:  # noqa: F811
    """AT-P20 (PUR-03): submittals and deliverables (CDRL, FAI) land only on the Submittals
    sheet and its item mapping, Not verified with citations, nothing until accepted."""
    bid, item = _bid(team, "SAMPLE-B46B-1")
    with pytest.raises(MissingGateInputs):
        tasks.start_task("PUR-03", bid, team.estimator)
    _in_package(bid, item, "PO-SAMPLE-1")
    answer = {"submittals": [
        _sub("SAMPLE test report", deliverable_type="CDRL item (DD 1423)",
             cdrl_frequency="SAMPLE once", cdrl_distribution="SAMPLE 1 copy",
             package_id="PO-SAMPLE-1", government_approval=True),
        _sub("SAMPLE first article", deliverable_type="First Article Inspection (AS9102)",
             customer_po="SAMPLE-PO-7", item_ids=[item]),
        _sub("SAMPLE odd", deliverable_type="SAMPLE kind"),
        _sub("SAMPLE uncited", page=None),
        _sub("SAMPLE stranger", item_ids=["MP-9999"]),
    ]}  # fmt: skip
    before = _snapshot(bid)
    rows = _run(ai, "PUR-03", bid, team, answer)
    sent = json.dumps(ai.sent[-1].body)
    assert "SUB-SAMPLE-1" in sent and "PO-SAMPLE-1" in sent  # packages and submittals slots
    assert [r.decision for r in rows] == [Decision.PENDING] * 5  # Not verified, in review
    assert all(r.proposed["citations"] for r in rows[:2])
    assert _snapshot(bid) == before  # nothing until accepted

    tasks.decide(rows[0], team.estimator, Decision.ACCEPTED)
    tasks.decide(rows[1], team.estimator, Decision.ACCEPTED)
    cdrl = Submittal.objects.get(bid=bid, submittal_id="SUB-0001")
    assert (cdrl.deliverable_type, cdrl.cdrl_frequency, cdrl.cdrl_distribution) == (
        "CDRL item (DD 1423)", "SAMPLE once", "SAMPLE 1 copy")  # fmt: skip
    assert cdrl.government_approval is True and cdrl.normalized_status == "Not started"
    assert cdrl.status == "HOLD"  # status only by a person's action (5.3)
    assert [i.item_id for i in ItemSubmittal.objects.filter(bid=bid, submittal_id="SUB-0001")] \
        == [item]  # the package's items  # fmt: skip
    fai = Submittal.objects.get(bid=bid, submittal_id="SUB-0002")
    assert (fai.deliverable_type, fai.customer_po) == (
        "First Article Inspection (AS9102)", "SAMPLE-PO-7")  # fmt: skip
    assert _cites(bid, "Submittal", "SUB-0001") == [("D-001", 12)]
    assert _baseline(bid, "submittals", "SUB-0001 rev 0") == {
        "Title": ("SAMPLE test report", False),
        "Government approval (Yes) or information only (No)": ("Yes", False),
    }
    for review, why in ((rows[2], "not a 9.6 type"), (rows[3], "page citation"),
                        (rows[4], "Not a Purchasing item")):  # fmt: skip
        with pytest.raises(tasks.DecisionRefused, match=why):
            tasks.decide(review, team.estimator, Decision.ACCEPTED)
    assert Submittal.objects.filter(bid=bid).count() == before["submittal"] + 2


def test_b46b_submittal_record_control(team: Team, ai: FakeNet) -> None:  # noqa: F811
    """9.2a Record control and 9.5 on PUR-03: a person-owned field, a submittal whose review
    has started and a Keep item are never changed; each finding is a proposed update."""
    bid, item = _bid(team, "SAMPLE-B46B-2")
    kept = _item(bid, str(team.estimator.pk), "SAMPLE kept strainer")
    row = PurchasingItem.objects.get(bid=bid, item_id=kept)
    row.research_action = "Keep"
    row.save()
    FieldBaseline.objects.create(bid=bid, sheet="submittals", record_id="SUB-SAMPLE-1 rev 0",
                                 field="Title", value="SAMPLE valve data", user_owned=True,
                                 version=1, created_by=team.estimator)  # fmt: skip
    answer = {"submittals": [
        _sub("SAMPLE valve product data", submittal_id="SUB-SAMPLE-1", spec_section="SAMPLE 2.1",
             item_ids=[item, kept]),
    ]}  # fmt: skip
    rows = _run(ai, "PUR-03", bid, team, answer)
    tasks.decide(rows[0], team.estimator, Decision.ACCEPTED)
    sub = Submittal.objects.get(bid=bid, submittal_id="SUB-SAMPLE-1", is_current=True)
    assert (sub.title, sub.spec_section) == ("SAMPLE valve data", "SAMPLE 2.1")  # owned kept
    spec = "Specification section and paragraph"
    assert _baseline(bid, "submittals", "SUB-SAMPLE-1 rev 0")[spec] == ("SAMPLE 2.1", False)
    mapped = set(ItemSubmittal.objects.filter(bid=bid, submittal_id="SUB-SAMPLE-1")
                 .values_list("item_id", flat=True))  # fmt: skip
    assert mapped == {item}  # the Keep item is not mapped
    found = _proposed(bid)
    assert [e.description for e in found] == [aiaccept.PROPOSED.format(task="PUR-03")] * 2
    links = {(x.record_type, x.record_id) for x in ExceptionLink.objects.filter(
        bid=bid, issue_id__in=[e.issue_id for e in found])}  # fmt: skip
    assert links == {("Item", kept), ("Submittal", "SUB-SAMPLE-1")}

    # Once its review has started, the submittal is locked: the whole finding is proposed.
    sub.normalized_status = "Under review"
    sub.save()
    late = _sub("SAMPLE new title", submittal_id="SUB-SAMPLE-1", drawing_ref="SAMPLE M-101")
    rows = _run(ai, "PUR-03", bid, team, {"submittals": [late]})
    tasks.decide(rows[0], team.estimator, Decision.ACCEPTED)
    sub.refresh_from_db()
    assert sub.drawing_ref == "" and len(_proposed(bid)) == 3
    assert "SAMPLE M-101" in _proposed(bid)[-1].evidence


def test_at_p20_pur04_sources_and_exceptions(team: Team, ai: FakeNet) -> None:  # noqa: F811
    """AT-P20 (PUR-04): source links land only on Sources citations and findings only on
    Exceptions, Not verified with citations, nothing until accepted."""
    bid, item = _bid(team, "SAMPLE-B46B-3")
    answer = {"findings": [
        _finding("Source link", record_type="Item", record_id=item, spec_paragraph="SAMPLE 2.1",
                 printed_page="SAMPLE A-4"),
        _finding("Source link", 12, record_type="Submittal", record_id="SUB-SAMPLE-1"),
        _finding("Conflict", description="SAMPLE spec and SAMPLE drawing differ",
                 consequence="SAMPLE wrong valve", affected=[f"Item {item}", "Document D-001"]),
        _finding("Missing information", description="SAMPLE valve rating not stated",
                 record_type="Item", record_id=item),
        _finding("Not covered", description="SAMPLE spare parts list required"),
        _finding("SAMPLE guess", description="SAMPLE"),
        _finding("Source link", record_type="Item", record_id="MP-9999"),
        _finding("Conflict", page=None, description="SAMPLE uncited"),
    ]}  # fmt: skip
    before, old = _snapshot(bid), set(PurchasingException.objects.filter(bid=bid).values_list(
        "issue_id", flat=True))  # fmt: skip
    rows = _run(ai, "PUR-04", bid, team, answer)
    sent = json.dumps(ai.sent[-1].body)
    assert "SAMPLE-CONTRACT.pdf" in sent and "SUB-SAMPLE-1" in sent  # Sources, requirements
    assert [r.decision for r in rows] == [Decision.PENDING] * 8
    assert _snapshot(bid) == before

    for review in rows[:5]:
        tasks.decide(review, team.estimator, Decision.ACCEPTED)
    cite = SourceCitation.objects.get(bid=bid, record_type="Item", record_id=item)
    assert (cite.doc_id, cite.pdf_page, cite.spec_paragraph, cite.printed_page) == (
        "D-001", 4, "SAMPLE 2.1", "SAMPLE A-4")  # fmt: skip
    assert _cites(bid, "Submittal", "SUB-SAMPLE-1") == [("D-001", 12)]
    new = list(PurchasingException.objects.filter(bid=bid).exclude(issue_id__in=old)
               .order_by("issue_id"))  # fmt: skip
    assert [e.description for e in new] == [
        "Conflict: SAMPLE spec and SAMPLE drawing differ",
        "Missing information: SAMPLE valve rating not stated",
        "Not covered: SAMPLE spare parts list required",
    ]
    assert all(not e.hold and e.source_kind == "New" and e.evidence == "PUR-04: D-001 p.4"
               for e in new)  # fmt: skip
    links = {(x.record_type, x.record_id) for x in ExceptionLink.objects.filter(
        bid=bid, issue_id=new[0].issue_id)}  # fmt: skip
    assert links == {("Item", item), ("Document", "D-001")}
    assert all(_cites(bid, "Exception", e.issue_id) == [("D-001", 4)] for e in new)
    assert _baseline(bid, "exceptions", new[0].issue_id)["Consequence"] == (
        "SAMPLE wrong valve", False)  # fmt: skip
    for review, why in ((rows[5], "not one of"), (rows[6], "not a Item"),
                        (rows[7], "page citation")):  # fmt: skip
        with pytest.raises(tasks.DecisionRefused, match=why):
            tasks.decide(review, team.estimator, Decision.ACCEPTED)
    assert PurchasingException.objects.filter(bid=bid).count() == before["exception"] + 3


def test_at_p20_purchasing_extraction_tasks(team: Team, ai: FakeNet) -> None:  # noqa: F811
    """AT-P20: PUR-01 to PUR-04 results land only on their own records (item requirements,
    Flowdowns, Submittals, Sources and Exceptions), each Not verified with citations, and
    change nothing until accepted."""
    bid, item = _bid(team, "SAMPLE-B46B-4")
    answers: dict[str, dict[str, Any]] = {
        "PUR-01": {"items": [_req(item, 4)]},
        "PUR-02": {"flowdowns": [{"package_id": "PO-SAMPLE-1", "clause_number": "SAMPLE 52.000-2",
                                  "citations": _cite(9)}]},
        "PUR-03": {"submittals": [_sub("SAMPLE certificate of conformance",
                                       deliverable_type="Certificate or test report",
                                       item_ids=[item])]},
        "PUR-04": {"findings": [_finding("Not covered", description="SAMPLE spare parts")]},
    }  # fmt: skip
    lands = {
        "PUR-01": {"item_requirement", "cite:Item", "baseline"},
        "PUR-02": {"flowdown", "cite:Flowdown", "baseline"},
        "PUR-03": {"submittal", "item_submittal", "cite:Submittal", "baseline"},
        "PUR-04": {"exception", "cite:Exception", "baseline"},
    }
    for task in PUR:
        before = _snapshot(bid)
        rows = _run(ai, task, bid, team, answers[task])
        assert len(rows) == 1 and rows[0].decision == Decision.PENDING  # Not verified
        assert rows[0].proposed["citations"]  # with citations
        assert rows[0].call_log.template_id == f"TPL-{task}"
        assert _snapshot(bid) == before, task  # changes nothing until accepted
        tasks.decide(rows[0], team.estimator, Decision.ACCEPTED)
        assert _changed(before, _snapshot(bid)) == lands[task], task  # only its own records
