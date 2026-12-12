"""B46c1: AI task PUR-05, supplier research in Update and Source (design 9.1, 9.2a Vendors
and Quotes, 5.5, 5.6, 9.5, 10.2a). SAMPLE data only: no real seller, part, price or URL
(".invalid" addresses).

Done when (PUR-05 half of B46c): PUR-05 runs only under Search_Mode, refuses web search on
SearchRestricted items, and its results change nothing until accepted; an accepted offer
lands in a free Quote slot through the 9.2a quote rules; locked slots and records stay
unchanged (findings become proposed updates); one supplier's quote is never sent in the
request and an RFQ draft never names another supplier.
"""

import json
from collections.abc import Iterator
from decimal import Decimal
from typing import Any

import pytest
from test_b18a_steps import Team
from test_b20a_estimate import team  # noqa: F401
from test_b27a_gateway import Gate, _connector
from test_b43_vendors_quotes import _item
from test_b46a_pur_tasks import _bid, _proposed
from test_b46b_pur_tasks import _changed, _snapshot
from test_b65_clients import FakeNet

from app.ai import purtasks, purtemplates, tasks
from app.ai.clients import provider_clients
from app.ai.contracts import Connector, DataGateError
from app.ai.gateway import Gateway
from app.ai.models import AiReviewRow, Decision
from app.ai.prompting import Harness
from app.ai.schemas import uncited_not_verified
from app.core.access import DbRoleTable
from app.estimating.models import Bid
from app.purchasing.models import (
    ExceptionLink,
    FieldBaseline,
    ItemRequirement,
    PurchasingException,
    PurchasingItem,
    PurchasingWorkbook,
    Quote,
    QuotePrice,
)
from app.purchasing.vendors import INVALID_MODE, add_vendor
from app.rules.categories import InformationCategory
from app.rules.contracts import Marker
from app.rules.tracked import Tracked

pytestmark = pytest.mark.django_db

URL = "https://sample.invalid/valve"


def _gateway(team: Team, net: FakeNet, conn: Connector,  # noqa: F811
             categories: frozenset[InformationCategory] = frozenset()) -> Gateway:  # fmt: skip
    return Gateway(
        clients=provider_clients(net),
        templates=dict(purtemplates.TEMPLATES),
        authority=DbRoleTable(),
        timeout_s=30,
        gate=Gate(categories, str(team.compliance.pk), conn, True),
        post_processors={"PUR-05": uncited_not_verified},
    )


@pytest.fixture
def ai(team: Team) -> Iterator[FakeNet]:  # noqa: F811
    conn, net = _connector().as_connector(), FakeNet()
    tasks.set_gateway_factory(lambda: _gateway(team, net, conn))
    yield net
    tasks.set_gateway_factory(None)


def _offer(item_id: str, slot: int, name: str, **more: object) -> dict[str, object]:
    """One PUR-05 row: an outside-list public price under Prioritize (fallback given)."""
    return {"item_id": item_id, "slot": slot, "rank": 1, "supplier_name": name,
            "evidence_type": "Publicly listed price", "fallback_reason": "Too few suppliers",
            "unit_price": {"value": "11.75"}, "currency": "USD", "selling_unit": "EA",
            "lead_time": {"value": "10"}, "source_url": URL, "contact": "SAMPLE sales desk",
            "ranking_reason": "SAMPLE in stock, meets the latest order date",
            "rfq_draft": "SAMPLE: please quote 4 EA SAMPLE-V100 for delivery to SAMPLE site.",
            **more}  # fmt: skip


def _run(net: FakeNet, bid: Bid, team: Team, offers: list[dict[str, object]]) -> list[AiReviewRow]:  # noqa: F811
    net.content = json.dumps({"offers": offers})
    start = tasks.start_task("PUR-05", bid, team.estimator)
    return list(AiReviewRow.objects.filter(start=start).order_by("row_no"))


def _sent(net: FakeNet) -> dict[str, Any]:
    """The Open items slot of the last request, as the model received it."""
    text = json.dumps(net.sent[-1].body)
    assert "Open items to research" in text
    return {"text": text}


def _more(bid: Bid) -> dict[str, int]:
    return _snapshot(bid) | {
        "quote_price": QuotePrice.objects.filter(bid=bid).count(),
        "recommended": PurchasingItem.objects.filter(bid=bid)
        .exclude(recommended_quote_id=None)
        .count(),
    }


def test_b46c1_template_passes_the_harness() -> None:
    """10.2a "Testing": TPL-PUR-05 fills from SAMPLE fixtures with every rule present."""
    fixtures: dict[str, object] = {
        "bid": {"bid_no": "SAMPLE-1"},
        "register": [{"doc_id": "D-001"}],
        "items": [{"item_id": "MP-0001", "description": "SAMPLE valve", "free_slots": [3]}],
        "search": {"search_mode": "Vendors list only", "vendors": []},
        "exceptions": [],
    }
    template = purtemplates.PUR_05
    assert Harness().check(template, fixtures, template.task_rules) == []
    assert purtasks.TASK_PUR05.allows_web_search  # the only PUR task with web search
    assert not any(t.allows_web_search for t in (purtasks.TASK_PUR01, purtasks.TASK_PUR04))


def test_b46c1_pur05_runs_only_under_search_mode(team: Team, ai: FakeNet) -> None:  # noqa: F811
    """9.1 / 9.2a: blank or invalid Search_Mode → no supplier search, the AT-P3 Exception."""
    bid, _ = _bid(team, "SAMPLE-B46C1-1")
    # A blank B2 kept from a re-upload (the CHECK allows only blank or the three values).
    PurchasingWorkbook.objects.filter(bid=bid).update(search_mode="")
    for _ in range(2):
        with pytest.raises(tasks.StartRefused, match=INVALID_MODE):
            tasks.start_task("PUR-05", bid, team.estimator)
    assert ai.sent == []  # no AI call, so no web search
    logged = PurchasingException.objects.filter(bid=bid, description=INVALID_MODE)
    assert logged.count() == 1  # one open Exception, existing research kept
    assert Quote.objects.filter(bid=bid).count() == 2


def test_b46c1_pur05_refuses_web_search_on_search_restricted(team: Team, ai: FakeNet) -> None:  # noqa: F811
    """5.5 / 9.1: a SearchRestricted item never goes into the web-search request; with none
    left the task is refused; a bid tagged CUI is refused web search by the gateway."""
    bid, item = _bid(team, "SAMPLE-B46C1-2")
    by = str(team.estimator.pk)
    secret = _item(bid, by, "SAMPLE restricted fitting")
    ItemRequirement.objects.create(bid=bid, item_id=secret, search_restricted=True,
                                   model_number="SAMPLE-SECRET-9",
                                   created_by=team.estimator)  # fmt: skip
    _run(ai, bid, team, [])
    text = _sent(ai)["text"]
    assert item in text and "free_slots" in text
    assert secret not in text and "SAMPLE-SECRET-9" not in text
    assert "SAMPLE Supply One" not in text and "12.50" not in text  # no quote of another supplier
    assert ai.sent[-1].body  # one request only

    ItemRequirement.objects.create(bid=bid, item_id=item, search_restricted=True,
                                   created_by=team.estimator)  # fmt: skip
    calls = len(ai.sent)
    with pytest.raises(tasks.StartRefused, match="SearchRestricted"):
        tasks.start_task("PUR-05", bid, team.estimator)
    assert len(ai.sent) == calls

    ItemRequirement.objects.filter(bid=bid).update(search_restricted=False)
    conn = _connector("SAMPLE CUI connector", cui_itar_mark=True,
                      cui_basis="SAMPLE basis", cui_confirmed_by=team.compliance,
                      is_default=False).as_connector()  # fmt: skip
    tasks.set_gateway_factory(
        lambda: _gateway(team, ai, conn, frozenset({InformationCategory.CUI}))
    )
    with pytest.raises(DataGateError, match="web search refused"):
        tasks.start_task("PUR-05", bid, team.estimator, connector=conn)
    assert len(ai.sent) == calls


def test_b46c1_pur05_changes_nothing_until_accepted(team: Team, ai: FakeNet) -> None:  # noqa: F811
    """PUR-05 rows are Not verified in review and change nothing; an accepted offer fills
    the free slot through the quote rules, with its public price and source URL."""
    bid, item = _bid(team, "SAMPLE-B46C1-3")
    by = str(team.estimator.pk)
    add_vendor(bid.bid_id, "SAMPLE Barred Inc", use_flag="Do not use", by=by)
    offers = [
        _offer(item, 3, "SAMPLE Supply Three"),
        _offer(item, 1, "SAMPLE Supply Four", rank=2),  # slot 1 is held
        _offer(item, 3, "SAMPLE Barred Inc", rank=3),  # Do not use
        _offer(item, 3, "SAMPLE Supply Five", rfq_draft="SAMPLE: beat SAMPLE Supply One"),
        _offer(item, 3, "SAMPLE Supply Six", evidence_type="Formal supplier quotation"),
    ]
    before = _more(bid)
    rows = _run(ai, bid, team, offers)
    assert [r.decision for r in rows] == [Decision.PENDING] * 5
    assert rows[0].proposed["unit_price"]["marker"] == Marker.NOT_VERIFIED.value  # no doc cited
    assert _more(bid) == before  # nothing until accepted

    for review, why in ((rows[2], "Do not use"), (rows[3], "another supplier"),
                        (rows[4], "evidence type")):  # fmt: skip
        with pytest.raises(tasks.DecisionRefused, match=why):
            tasks.decide(review, team.estimator, Decision.ACCEPTED)
    assert _more(bid) == before  # a refused decision writes nothing
    tasks.decide(rows[1], team.estimator, Decision.REJECTED)
    assert _more(bid) == before

    tasks.decide(rows[0], team.estimator, Decision.ACCEPTED)
    quote = Quote.objects.get(bid=bid, item_id=item, slot=3, is_current=True)
    assert (quote.supplier_name, quote.listed_status, quote.fallback_reason) == (
        "SAMPLE Supply Three", "Outside list – approval not established",
        "Too few suppliers")  # fmt: skip
    assert quote.evidence_type == "Publicly listed price" and quote.vendor_id is None
    assert quote.next_action.startswith("RFQ draft: SAMPLE: please quote")
    price = QuotePrice.objects.get(bid=bid, quote_id=quote.quote_id)
    unit: Tracked = getattr(price, "unit_price")  # noqa: B009
    assert (unit.value, unit.source_ref) == (Decimal("11.75"), URL)
    assert unit.marker is Marker.NOT_VERIFIED  # a web price has no document citation
    assert price.source_reference == URL and price.selling_unit == "EA"
    assert PurchasingItem.objects.get(bid=bid, item_id=item).recommended_quote_id == quote.quote_id
    baseline = {r.field: r.user_owned for r in FieldBaseline.objects.filter(
        bid=bid, sheet="quotes", record_id=quote.quote_id)}  # fmt: skip
    assert baseline["Ranking reason"] is False and "Next action" in baseline
    assert _changed(before, _more(bid)) == {"quote", "quote_price", "recommended", "baseline"}


def test_b46c1_locked_slots_and_records_become_proposed_updates(team: Team, ai: FakeNet) -> None:  # noqa: F811
    """9.2a Record control: a held slot or a Keep item is never changed by PUR-05; the
    finding becomes one proposed-update Exception linked to the quote or the item."""
    bid, item = _bid(team, "SAMPLE-B46C1-4")
    by = str(team.estimator.pk)
    kept = _item(bid, by, "SAMPLE kept fitting")
    PurchasingItem.objects.filter(bid=bid, item_id=kept).update(research_action="Keep")
    rows = _run(ai, bid, team, [_offer(item, 1, "SAMPLE Supply Four"),
                                _offer(kept, 1, "SAMPLE Supply Four")])  # fmt: skip
    assert kept not in _sent(ai)["text"]  # a Keep item is not researched
    held = Quote.objects.get(bid=bid, item_id=item, slot=1, is_current=True)
    before = _more(bid)
    for row in rows:
        tasks.decide(row, team.estimator, Decision.ACCEPTED)
    assert Quote.objects.get(bid=bid, item_id=item, slot=1, is_current=True) == held
    assert _changed(before, _more(bid)) == {"exception", "exception_link"}
    found = _proposed(bid)
    assert len(found) == 2 and all("PUR-05" in e.description for e in found)
    links = {(x.record_type, x.record_id) for x in ExceptionLink.objects.filter(bid=bid)
             if x.issue_id in {e.issue_id for e in found}}  # fmt: skip
    assert links == {("Quote", held.quote_id), ("Item", kept)}
    assert all(not e.hold for e in found)
