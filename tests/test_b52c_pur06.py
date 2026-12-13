"""B52c: AI task PUR-06 Award-record draft (design 7.8, 9.8, 10.2a, 10.4, 5.5, 5.6).

Done when: test_b52c_pur06_draft_lands_only_on_award_record, test_b52c_pur06_never_approves
and test_b52c_pur06_sends_only_the_package_quotes pass; AT-P13 to AT-P18 (B52a, B52b) still
pass. SAMPLE data only.
"""

import json
from collections.abc import Iterator
from dataclasses import replace
from typing import Any

import pytest
from django.utils import timezone
from test_b18a_steps import Team
from test_b20a_estimate import team  # noqa: F401
from test_b27a_gateway import Gate, _connector
from test_b43_vendors_quotes import _item
from test_b52a_award import PKG, _formal, _package
from test_b65_clients import FakeNet

from app.ai import awarddraft, tasks
from app.ai.clients import provider_clients
from app.ai.contracts import AiInput, Connector, DataGateError, MissingGateInputs, TaskFailed
from app.ai.gateway import Gateway
from app.ai.models import AiReviewRow, Decision
from app.ai.prompting import Harness
from app.ai.schemas import uncited_not_verified
from app.core.access import DbRoleTable
from app.estimating.models import Bid
from app.purchasing.awardrecord import AwardRecordRefused, approve, competing
from app.purchasing.models import AwardRecord, PoPackage, PurchasingItem
from app.purchasing.releasechecks import Result, checklist
from app.rules.categories import InformationCategory
from app.rules.datagate import ConfidentialQuoteError

pytestmark = pytest.mark.django_db
QUOTES = frozenset({InformationCategory.PROPRIETARY_QUOTES})  # the data approval covers them
OTHER, OTHER_SUPPLIER = "PO-SAMPLE-OTHER", "SAMPLE Other Package Supplier"


def _gateway(team: Team, net: FakeNet, conn: Connector) -> Gateway:  # noqa: F811
    return Gateway(
        clients=provider_clients(net),
        templates=dict(awarddraft.TEMPLATES),
        authority=DbRoleTable(),
        timeout_s=30,
        gate=Gate(QUOTES, str(team.compliance.pk), conn, True),
        post_processors={"PUR-06": uncited_not_verified},
    )


@pytest.fixture
def ai(team: Team) -> Iterator[FakeNet]:  # noqa: F811
    conn, net = _connector().as_connector(), FakeNet()
    tasks.set_gateway_factory(lambda: _gateway(team, net, conn))
    yield net
    tasks.set_gateway_factory(None)


def _other_package(team: Team, bid: Bid, by: str) -> str:  # noqa: F811
    """A second package on the same bid with its own item and a quote from another supplier."""
    PoPackage.objects.create(bid=bid, package_id=OTHER, kind="PO", created_by=team.estimator)
    item = _item(bid, by, "SAMPLE other-package fitting")
    row = PurchasingItem.objects.get(pk=(bid.bid_id, item))
    row.package_id = OTHER
    row.save()
    return _formal(bid, item, by, 1, OTHER_SUPPLIER, "77.70")


def _draft(quote_id: str, **more: object) -> dict[str, object]:
    return {"package_id": PKG, "basis": "Lowest evaluated price", "price_method": "Competition",
            "narrative": f"SAMPLE: three valid formal quotes; {quote_id} is the lowest.",
            "citations": [{"document_id": "", "record": quote_id}]} | more  # fmt: skip


def _run(net: FakeNet, bid: Bid, team: Team, rows: list[dict[str, Any]]) -> list[AiReviewRow]:  # noqa: F811
    net.content = json.dumps({"drafts": rows})
    offer = awarddraft.offer_draft(bid, PKG)
    start = tasks.accept_offer(offer, team.estimator)
    return list(AiReviewRow.objects.filter(start=start).order_by("row_no"))


def _first_quote(bid: Bid) -> str:
    return competing(bid.bid_id, PKG)[0].quote_id


def test_b52c_template_passes_the_harness() -> None:
    """10.2a "Testing": TPL-PUR-06 fills from SAMPLE fixtures with every rule present."""
    fixtures: dict[str, object] = {
        "bid": {"bid_no": "SAMPLE-1"},
        "package": {"package_id": "PO-SAMPLE-1"},
        "items": [{"item_id": "MP-0001"}],
        "quotes": [{"quote_id": "QTE-0001", "supplier": "SAMPLE Supply One"}],
        "quote_count": {"valid": 1, "expected": 3},
        "rom": [],
        "award_record": None,
    }
    template = awarddraft.PUR_06
    assert Harness().check(template, fixtures, template.task_rules) == []
    assert template.gate_slots == frozenset({"package"})
    assert "PUR-06" in tasks.TASKS and "PUR-06" in tasks.WRITERS


def test_b52c_pur06_draft_lands_only_on_award_record(team: Team, ai: FakeNet) -> None:  # noqa: F811
    bid, _item_id, _by = _package(team, "SAMPLE-B52C-1")
    with pytest.raises(MissingGateInputs):  # a button start names no package: the gate stops it
        tasks.start_task("PUR-06", bid, team.estimator)
    quote = _first_quote(bid)
    rows = _run(ai, bid, team, [_draft(quote), _draft(quote, narrative="SAMPLE second draft")])
    assert len(rows) == 2 and all(r.decision == Decision.PENDING for r in rows)
    assert not AwardRecord.objects.filter(bid=bid).exists()  # nothing written before acceptance

    tasks.decide(rows[1], team.estimator, Decision.REJECTED)
    assert not AwardRecord.objects.filter(bid=bid).exists()  # a rejected row writes nothing
    uncited = rows[0].proposed | {"citations": [{"document_id": "", "record": "QTE-9999"}]}
    with pytest.raises(tasks.DecisionRefused, match="not a record of"):
        tasks.decide(rows[0], team.estimator, Decision.EDITED, uncited)
    assert not AwardRecord.objects.filter(bid=bid).exists()  # refused decision rolled back

    rows = _run(ai, bid, team, [_draft(quote)])
    tasks.decide(rows[0], team.estimator, Decision.ACCEPTED)
    record = AwardRecord.objects.get(bid=bid, package_id=PKG)
    assert record.source == "PUR-06" and record.prepared_by == team.estimator
    assert record.basis == "Lowest evaluated price" and record.price_method == "Competition"
    assert record.citations == [{"document_id": "", "revision": "", "page": None,
                                 "record": quote}]  # fmt: skip
    assert record.competing_quotes == [q.quote_id for q in competing(bid.bid_id, PKG)]
    assert record.approved_by_id is None


def test_b52c_pur06_never_approves(team: Team, ai: FakeNet) -> None:  # noqa: F811
    bid, _item_id, _by = _package(team, "SAMPLE-B52C-2")
    quote = _first_quote(bid)
    with pytest.raises(TaskFailed):  # a draft carrying approval or status fields fails 10.4
        _run(ai, bid, team, [_draft(quote, approved_by="SAMPLE", status="READY")])
    assert not AiReviewRow.objects.filter(bid=bid).exists()

    rows = _run(ai, bid, team, [_draft(quote)])
    tasks.decide(rows[0], team.estimator, Decision.ACCEPTED)
    record = AwardRecord.objects.get(bid=bid, package_id=PKG)
    assert record.approved_by_id is None and record.approved_at is None
    assert PoPackage.objects.get(bid=bid, package_id=PKG).status == "HOLD"
    today = timezone.localdate()
    check2 = checklist(bid.bid_id, PKG, today)[1]
    result, reasons = check2.result, check2.reasons
    assert result == Result.FAIL and "award record not approved" in reasons  # check 2

    with pytest.raises(AwardRecordRefused, match="cannot approve"):
        approve(bid.bid_id, PKG, by=str(team.estimator.pk))  # the accepting buyer prepared it
    approve(bid.bid_id, PKG, by=str(team.pricing.pk))  # a person approves
    assert checklist(bid.bid_id, PKG, today)[1].result == Result.PASS


def test_b52c_pur06_sends_only_the_package_quotes(team: Team, ai: FakeNet) -> None:  # noqa: F811
    bid, _item_id, by = _package(team, "SAMPLE-B52C-3")
    other_quote = _other_package(team, bid, by)
    own = competing(bid.bid_id, PKG)
    _run(ai, bid, team, [_draft(own[0].quote_id)])
    body = json.dumps(ai.sent[-1].body, ensure_ascii=False)
    for q in own:
        assert q.quote_id in body
    assert "SAMPLE Bidder 2" in body and "SAMPLE Mech Sub LLC" in body
    assert other_quote not in body and OTHER_SUPPLIER not in body and "77.7" not in body
    assert OTHER not in body and "SAMPLE other-package fitting" not in body

    # The gateway's package scope refuses any quote or supplier from outside the package.
    sent = [{"quote_id": q.quote_id} for q in own]
    forged = AiInput(slots={"package": {"package_id": PKG}, "quotes": [*sent,
                     {"quote_id": other_quote}]}, quote_suppliers=())  # fmt: skip
    named = AiInput(slots={"package": {"package_id": PKG}, "quotes": sent},
                    quote_suppliers=(OTHER_SUPPLIER,))  # fmt: skip
    one = AiInput(slots={"package": {"package_id": PKG}, "quotes": sent},
                  supplier="SAMPLE Bidder 2", quote_suppliers=("SAMPLE Bidder 2",))  # fmt: skip
    for bad in (forged, named, one):
        with pytest.raises(ConfidentialQuoteError):
            awarddraft.check_scope(bid, bad)
    conn = _connector("SAMPLE second", is_default=False).as_connector()
    gateway = _gateway(team, ai, conn)
    with pytest.raises(DataGateError):
        gateway._check(awarddraft.TASK_PUR06, bid, forged, conn)
    # Any other task keeps the one-supplier check (5.5): several suppliers are refused.
    several = AiInput(slots={}, quote_suppliers=("SAMPLE Bidder 2", "SAMPLE Bidder 3"))
    with pytest.raises(DataGateError):
        gateway._check(replace(awarddraft.TASK_PUR06, task_id="PUR-99"), bid, several, conn)
