"""B46a: Purchasing AI tasks PUR-01 (item requirements) and PUR-02 (flowdown clauses)
(design 9.1, 9.2a, 9.2b, 9.5, 10.2a). SAMPLE data only: no real contract, clause, seller,
part or price.

Done when (B46a part of B46): the PUR-01 and PUR-02 half of AT-P20 ("PUR-01 to PUR-04 results
land only on their own records (item requirements, Flowdowns, ...), each Not verified with
citations, and change nothing until accepted"); an accepted value sets the field's Agent
Baseline unless a person owns it (9.5); locked records are never changed by an AI task, the
finding becomes a proposed update (9.2a Record control).
"""

import json
from collections.abc import Iterator
from typing import Any

import pytest
from test_b18a_steps import Team
from test_b19a_grids import _doc, _file
from test_b20a_estimate import team  # noqa: F401
from test_b27a_gateway import Gate, _connector
from test_b43_vendors_quotes import _item
from test_b45c1_export import _filled
from test_b45c2_import import _edit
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
from app.purchasing import aiaccept, workbooksheets
from app.purchasing.models import (
    ExceptionLink,
    FieldBaseline,
    Flowdown,
    ItemRequirement,
    PurchasingException,
    PurchasingItem,
    PurchasingWorkbook,
    SourceCitation,
)
from app.purchasing.quotes import current, set_lock
from app.purchasing.workbook import export_workbook
from app.purchasing.workbookimport import import_workbook

pytestmark = pytest.mark.django_db

CONTRACT = {
    "D-001": {
        "4": "SAMPLE clause H-5: valves shall be SAMPLE Valve Co model SAMPLE-V100, bought "
        "only from SAMPLE Mandated Seller.",
        "9": "SAMPLE clause 52.000-2 flows to every supplier order over the SAMPLE threshold.",
    }
}


def _cite(page: int | None) -> list[dict[str, object]]:
    return [{"document_id": "D-001", "revision": "0", "page": page, "record": ""}]


def _req(item_id: str, page: int | None, **more: object) -> dict[str, object]:
    return {"item_id": item_id, "manufacturer": "SAMPLE Valve Co", "model_number": "SAMPLE-V100",
            "source_restriction": "Required manufacturer/model", "search_restricted": False,
            "citations": _cite(page), **more}  # fmt: skip


def _gateway(team: Team, net: FakeNet, conn: Connector) -> Gateway:  # noqa: F811
    return Gateway(
        clients=provider_clients(net),
        templates=dict(purtemplates.TEMPLATES),
        authority=DbRoleTable(),
        timeout_s=30,
        gate=Gate(frozenset(), str(team.compliance.pk), conn, True),
        post_processors={"PUR-01": uncited_not_verified, "PUR-02": uncited_not_verified},
    )


@pytest.fixture
def ai(team: Team) -> Iterator[FakeNet]:  # noqa: F811
    conn, net = _connector().as_connector(), FakeNet()
    tasks.set_gateway_factory(lambda: _gateway(team, net, conn))
    yield net
    tasks.set_gateway_factory(None)
    purtasks.TEXT_SOURCES["contract"] = lambda bid: None


def _bid(team: Team, no: str) -> tuple[Bid, str]:  # noqa: F811
    """B45c1's SAMPLE Purchasing bid plus the contract as T2 D-001."""
    bid, item, _ = _filled(team, no)
    _doc(bid, "D-001", _file(bid, "SAMPLE-CONTRACT.pdf", team.estimator), team.estimator,
         title="SAMPLE contract", revision="0")  # fmt: skip
    return bid, item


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


def _baseline(bid: Bid, sheet: str, rid: str) -> dict[str, tuple[str, bool]]:
    rows = FieldBaseline.objects.filter(bid=bid, sheet=sheet, record_id=rid)
    return {r.field: (r.value, r.user_owned) for r in rows}


def _cites(bid: Bid, kind: str, rid: str) -> list[tuple[str, int | None]]:
    rows = SourceCitation.objects.filter(bid=bid, record_type=kind, record_id=rid)
    return [(c.doc_id, c.pdf_page) for c in rows.order_by("citation_id")]


def _proposed(bid: Bid) -> list[PurchasingException]:
    rows = PurchasingException.objects.filter(bid=bid, description__startswith="Proposed update")
    return list(rows.order_by("issue_id"))


def test_b46a_templates_pass_the_harness() -> None:
    """10.2a "Testing": both templates fill from SAMPLE fixtures with every rule present."""
    fixtures: dict[str, object] = {
        "bid": {"bid_no": "SAMPLE-1"},
        "register": [{"doc_id": "D-001"}],
        "contract": CONTRACT,
        "items": [{"item_id": "MP-0001", "description": "SAMPLE valve"}],
        "search": {"search_mode": "Vendors list only", "vendors": []},
        "exceptions": [],
        "flowdowns": [],
    }
    packages = {"packages": [{"package_id": "PO-1"}]}
    for template, extra in ((purtemplates.PUR_01, {}), (purtemplates.PUR_02, packages)):
        assert Harness().check(template, fixtures | extra, template.task_rules) == []
        assert template.gate_slots == frozenset({"contract"})
    for task in ("PUR-01", "PUR-02"):
        assert task in tasks.TASKS and task in tasks.WRITERS


def test_at_p20_pur01_item_requirements(team: Team, ai: FakeNet) -> None:  # noqa: F811
    """AT-P20 (PUR-01): results land only on the item's requirements (and Quote 1 for the
    mandatory seller), Not verified with citations, and change nothing until accepted."""
    bid, item = _bid(team, "SAMPLE-B46A-1")
    with pytest.raises(MissingGateInputs):  # no contract text: the gate slot stops the call
        tasks.start_task("PUR-01", bid, team.estimator)

    seller = {"mandatory_seller": "SAMPLE Mandated Seller", "requirement_source": "SAMPLE H-5"}
    answer = {"items": [_req(item, 4, **seller), _req("MP-9999", 4), _req(item, None)]}
    rows = _run(ai, "PUR-01", bid, team, answer)
    sent = json.dumps(ai.sent[-1].body)
    assert "SAMPLE clause H-5" in sent and item in sent and "Prioritize Vendors list" in sent
    assert [r.decision for r in rows] == [Decision.PENDING] * 3  # Not verified, in review
    slot_one = current(bid, item)[1].quote_id
    assert not ItemRequirement.objects.filter(bid=bid).exists()  # nothing until accepted
    assert _cites(bid, "Item", item) == []

    tasks.decide(rows[0], team.estimator, Decision.ACCEPTED)
    req = ItemRequirement.objects.get(bid=bid, item_id=item)
    assert (req.manufacturer, req.model_number, req.search_restricted) == (
        "SAMPLE Valve Co", "SAMPLE-V100", False)  # fmt: skip
    assert req.source_restriction == "Required manufacturer/model"
    assert req.source_evidence == "PUR-01: D-001 p.4"
    assert _cites(bid, "Item", item) == [("D-001", 4)]
    first = current(bid, item)[1]  # the mandatory seller in Quote slot 1 (9.1)
    assert first.quote_id != slot_one and first.mandatory_seller
    assert (first.supplier_name, first.requirement_source) == (
        "SAMPLE Mandated Seller",
        "SAMPLE H-5",
    )
    version = PurchasingWorkbook.objects.get(bid=bid).version
    base = _baseline(bid, "purchasing", item)
    assert base["Manufacturer"] == ("SAMPLE Valve Co", False)  # the Agent Baseline (9.5)
    assert base["Source evidence"] == ("PUR-01: D-001 p.4", False)
    assert (
        FieldBaseline.objects.get(bid=bid, record_id=item, field="Manufacturer").version == version
    )

    with pytest.raises(tasks.DecisionRefused, match="not a Purchasing item"):
        tasks.decide(rows[1], team.estimator, Decision.ACCEPTED)
    with pytest.raises(tasks.DecisionRefused, match="page citation"):
        tasks.decide(rows[2], team.estimator, Decision.ACCEPTED)
    assert not ItemRequirement.objects.filter(bid=bid, item_id="MP-9999").exists()

    # The Technical requirements group is on the Purchasing sheet, editable (9.2a).
    sheet = workbooksheets.purchasing(bid.bid_id).sheet
    at = sheet.headers.index("Manufacturer")
    assert sheet.rows[0][at] == "SAMPLE Valve Co" and at not in sheet.read_only


def test_b46a_locked_and_person_owned_become_proposed_updates(team: Team, ai: FakeNet) -> None:  # noqa: F811
    """9.2a Record control and 9.5: a Keep/Exclude item, a kept Quote 1 and a person-owned
    field are never changed by an accepted AI row; each finding is a proposed update."""
    bid, item = _bid(team, "SAMPLE-B46A-2")
    other = _item(bid, str(team.estimator.pk), "SAMPLE strainer")
    row = PurchasingItem.objects.get(bid=bid, item_id=other)
    row.research_action = "Keep"
    row.save()
    set_lock(bid.bid_id, current(bid, item)[1].quote_id, True, by=str(team.estimator.pk))
    FieldBaseline.objects.create(bid=bid, sheet="purchasing", record_id=item, field="Manufacturer",
                                 value="SAMPLE Person Valve", user_owned=True, version=1,
                                 created_by=team.estimator)  # fmt: skip
    seller = {"mandatory_seller": "SAMPLE Mandated Seller", "requirement_source": "SAMPLE H-5"}
    rows = _run(ai, "PUR-01", bid, team, {"items": [_req(other, 4), _req(item, 4, **seller)]})
    kept_quote = current(bid, item)[1].quote_id

    for review in rows:
        tasks.decide(review, team.estimator, Decision.ACCEPTED)
    assert not ItemRequirement.objects.filter(bid=bid, item_id=other).exists()  # locked item
    req = ItemRequirement.objects.get(bid=bid, item_id=item)
    assert req.manufacturer == "" and req.model_number == "SAMPLE-V100"  # owned field kept
    assert _baseline(bid, "purchasing", item)["Manufacturer"] == ("SAMPLE Person Valve", True)
    assert current(bid, item)[1].quote_id == kept_quote  # Keep this quote: unchanged
    found = _proposed(bid)
    assert len(found) == 3 and not any(e.hold for e in found)
    linked = {(link.record_type, link.record_id) for link in ExceptionLink.objects.filter(
        bid=bid, issue_id__in=[e.issue_id for e in found])}  # fmt: skip
    assert linked == {("Item", other), ("Item", item), ("Quote", kept_quote)}
    assert "SAMPLE Valve Co" in found[0].evidence
    assert all(_cites(bid, "Exception", e.issue_id) == [("D-001", 4)] for e in found)

    # A value the person edited before accepting is the person's (user-owned baseline).
    rows = _run(ai, "PUR-01", bid, team, {"items": [_req(item, 4, model_number="SAMPLE-V1")]})
    edited = dict(rows[0].proposed) | {"model_number": "SAMPLE-V2"}
    tasks.decide(rows[0], team.estimator, Decision.EDITED, values=edited)
    assert ItemRequirement.objects.get(bid=bid, item_id=item).model_number == "SAMPLE-V2"
    assert _baseline(bid, "purchasing", item)["Exact model/part number"] == ("SAMPLE-V2", True)


def test_at_p20_pur02_flowdowns(team: Team, ai: FakeNet) -> None:  # noqa: F811
    """AT-P20 (PUR-02): clauses land only on the Flowdowns sheet, applies Not verified with
    citations, and change nothing until accepted."""
    bid, _ = _bid(team, "SAMPLE-B46A-3")
    before = list(Flowdown.objects.filter(bid=bid).values_list("flowdown_id", flat=True))

    def clause(package: str, number: str, page: int | None = 9) -> dict[str, object]:
        return {"package_id": package, "clause_number": number, "clause_title": "SAMPLE title",
                "recipient_type": "Supplier", "trigger": "SAMPLE order over threshold",
                "citations": _cite(page)}  # fmt: skip

    answer = {"flowdowns": [clause("PO-SAMPLE-1", "SAMPLE 52.000-2"),
                            clause("PO-SAMPLE-1", "SAMPLE 52.000-1"),
                            clause("PO-OTHER-9", "SAMPLE 52.000-3")]}  # fmt: skip
    rows = _run(ai, "PUR-02", bid, team, answer)
    assert "PO-SAMPLE-1" in json.dumps(ai.sent[-1].body)
    assert list(Flowdown.objects.filter(bid=bid).values_list("flowdown_id", flat=True)) == before

    tasks.decide(rows[0], team.estimator, Decision.ACCEPTED)
    made = Flowdown.objects.filter(bid=bid).exclude(flowdown_id__in=before).get()
    assert (made.clause_number, made.applies, made.source_doc_id) == (
        "SAMPLE 52.000-2", "Not verified", "D-001")  # fmt: skip
    assert _cites(bid, "Flowdown", made.flowdown_id) == [("D-001", 9)]
    assert _baseline(bid, "flowdowns", made.flowdown_id) == {
        "Clause title": ("SAMPLE title", False),
        "Trigger": ("SAMPLE order over threshold", False),
    }
    with pytest.raises(tasks.DecisionRefused, match="already on package"):
        tasks.decide(rows[1], team.estimator, Decision.ACCEPTED)
    with pytest.raises(tasks.DecisionRefused, match="not a package of this bid"):
        tasks.decide(rows[2], team.estimator, Decision.ACCEPTED)
    assert Flowdown.objects.filter(bid=bid).count() == len(before) + 1


def test_b46a_requirement_columns_round_trip(team: Team, ai: FakeNet) -> None:  # noqa: F811
    """9.5: a person's edit of a Technical requirements cell is kept and owns the field; a
    later PUR-01 value for it becomes a proposed update."""
    bid, item = _bid(team, "SAMPLE-B46A-4")
    by = str(team.estimator.pk)
    data = export_workbook(bid.bid_id, by=by).data
    edited = _edit(data, "Purchasing", item, {"Manufacturer": "SAMPLE Typed Valve"})
    import_workbook(edited, by=by, file_name="SAMPLE.xlsx")
    assert ItemRequirement.objects.get(bid=bid, item_id=item).manufacturer == "SAMPLE Typed Valve"
    assert _baseline(bid, "purchasing", item)["Manufacturer"] == ("SAMPLE Typed Valve", True)

    rows = _run(ai, "PUR-01", bid, team, {"items": [_req(item, 4)]})
    tasks.decide(rows[0], team.estimator, Decision.ACCEPTED)
    assert ItemRequirement.objects.get(bid=bid, item_id=item).manufacturer == "SAMPLE Typed Valve"
    assert [e.description for e in _proposed(bid)] == [aiaccept.PROPOSED.format(task="PUR-01")]
