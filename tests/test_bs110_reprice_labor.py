"""BS-110: estimate lines that do not use the bid's current labor rates (design 4D.3 "Bid
labor rates", 7.6; owner's decision 2026-12-30). SAMPLE data only."""

from decimal import Decimal
from typing import Any

import pytest
from django.urls import reverse
from test_b18a_steps import Team, _bid
from test_b20a_estimate import WAGE, _calc, _item, _na, _no_wage_decision
from test_b20a_estimate import team as team
from test_b55c2_plug_dialog import _signed

from app.core.items import supersede
from app.core.models import ChangeLog, Item
from app.estimating import bidrates, estimate, reprice
from app.estimating.estimate import save_line
from app.estimating.models import Bid, BidVersion, EstimateLine
from app.rules.contracts import Marker
from app.rules.status import BidStatus
from app.rules.tracked import Tracked

pytestmark = pytest.mark.django_db
D = Decimal


def _value(line: EstimateLine, name: str) -> Decimal | None:
    found: Tracked = getattr(line, name)
    return found.value


def _change(bid: Bid, team: Team, base: str) -> None:
    bidrates.change_rate(
        bid,
        WAGE,
        by=team.estimator,
        reason="SAMPLE crew rate",
        base_rate=Tracked(D(base), Marker.NONE),
    )


def _priced(team: Team, name: str, *ids: str) -> Bid:
    bid = _bid(team, name)
    _no_wage_decision(bid, team)
    for item_id in ids:
        _item(bid, team, item_id)
        save_line(bid, item_id, _calc(texts={"wage_decision": ""}), by=team.estimator)
    return bid


def _get(bid: Bid, item_id: str) -> EstimateLine:
    return EstimateLine.objects.get(bid=bid, item_id=item_id)


def test_a_changed_rate_lists_the_lines_and_one_button_reprices_them(team: Team) -> None:
    bid = _priced(team, "SAMPLE-BS110-A", "MP-EST-0001", "MP-EST-0002")
    other = _priced(team, "SAMPLE-BS110-B", "MP-EST-0001")
    before = _get(bid, "MP-EST-0001")
    assert reprice.count(bid) == 0
    user = _signed(team.estimator)
    page, url = (reverse(n, args=[bid.bid_id]) for n in ("bid_page", "bid_reprice"))
    assert 'id="old-rates"' not in user.get(page).content.decode()
    assert 'id="none"' in user.get(url).content.decode()

    _change(bid, team, "50")
    assert reprice.count(bid) == 2 and reprice.count(other) == 0
    # nothing changes by itself; the bid, the rate and the estimate pages all say so
    assert _value(_get(bid, "MP-EST-0001"), "labor_cost") == _value(before, "labor_cost")
    rate_url = reverse("bid_rate", args=[bid.bid_id, WAGE])
    for address in (page, rate_url):
        html = user.get(address).content.decode()
        assert "2 estimate lines do not use" in html and url in html
    grid = user.get(reverse("bid_grid", args=[bid.bid_id, "estimate"])).content.decode()
    assert "2 estimate lines do not use" in grid and url in grid

    response = user.get(url)
    found = reprice.find(bid)
    assert [r["item_id"] for r in response.context["rows"]] == ["MP-EST-0001", "MP-EST-0002"]
    done = user.post(url, {"shown": response.context["shown"]})
    assert done.status_code == 302
    line = _get(bid, "MP-EST-0001")
    # hours x (base + fringe) x (1 + burden): (50 + 10) in place of (40 + 10)
    assert _value(line, "base_rate") == 50
    hours = _value(line, "labor_hours")
    assert hours is not None and _value(line, "labor_cost") == hours * 60 * D("1.3")
    for name in ("mat_cost", "equip_cost", "qty", "prod_rate"):
        assert _value(line, name) == _value(before, name)
    # what was shown is what was saved, line by line and in total
    for o in found.lines:
        now = _get(bid, o.line.item_id)
        assert {n: _value(now, n) for n in o.new} == {n: t.value for n, t in o.new.items()}
    assert estimate.direct_cost_total(bid).known_subtotal == found.after.known_subtotal
    assert found.after.known_subtotal > found.before.known_subtotal
    assert reprice.count(bid) == 0
    assert ChangeLog.objects.filter(reason=reprice.REASON, bid_id=str(bid.bid_id)).exists()
    assert "2 lines re-priced" in user.get(url).content.decode()
    assert _value(_get(other, "MP-EST-0001"), "base_rate") == 40


def test_figures_that_changed_since_the_page_was_opened_are_refused(team: Team) -> None:
    bid = _priced(team, "SAMPLE-BS110-C", "MP-EST-0001")
    _change(bid, team, "50")
    user, url = _signed(team.estimator), reverse("bid_reprice", args=[bid.bid_id])
    shown = user.get(url).context["shown"]
    _change(bid, team, "55")
    refused = user.post(url, {"shown": shown})
    assert refused.status_code == 400 and "changed since this page" in refused.content.decode()
    assert _value(_get(bid, "MP-EST-0001"), "base_rate") == 40
    assert user.post(url, {"shown": refused.context["shown"]}).status_code == 302
    assert _value(_get(bid, "MP-EST-0001"), "base_rate") == 55
    again = user.post(url, {"shown": ""})
    assert again.status_code == 400 and "uses the current rates already" in again.content.decode()
    outsider = _signed(team.outsider)
    assert outsider.get(url).status_code == outsider.post(url).status_code == 403


def test_unknown_not_applicable_and_superseded_lines(team: Team) -> None:
    bid = _priced(team, "SAMPLE-BS110-D", "MP-EST-0001", "MP-EST-0002", "MP-EST-0003")
    none: dict[str, Any] = {"prod_rate": _na("SAMPLE no labor")}
    save_line(bid, "MP-EST-0002", _calc(**none), by=team.estimator)
    _change(bid, team, "50")
    assert [o.line.item_id for o in reprice.find(bid).lines] == ["MP-EST-0001", "MP-EST-0003"]
    # a rate that becomes Unknown makes the labor cost Unknown, never zero
    unknown = Tracked.unknown("SAMPLE not agreed yet")
    bidrates.change_rate(bid, WAGE, by=team.estimator, reason="SAMPLE", base_rate=unknown)
    found = reprice.find(bid)
    assert found.after.unknown_count == 2
    reprice.reprice(bid, by=team.estimator, shown=reprice.seen(found))
    line = _get(bid, "MP-EST-0001")
    assert reprice.value(line, "labor_cost").value is None
    assert reprice.value(line, "labor_cost").marker is Marker.UNKNOWN
    assert reprice.count(bid) == 0
    # an item no longer Active cannot be re-priced: it is named, the others go on
    _change(bid, team, "60")
    supersede(Item.objects.get(bid=bid, item_id="MP-EST-0003"))
    found = reprice.find(bid)
    assert {o.line.item_id: o.problem for o in found.lines} == {
        "MP-EST-0001": "", "MP-EST-0003": "its item is no longer Active"}  # fmt: skip
    done = reprice.reprice(bid, by=team.estimator, shown=reprice.seen(found))
    assert [ln.item_id for ln in done] == ["MP-EST-0001"]
    page = _signed(team.estimator).get(reverse("bid_reprice", args=[bid.bid_id]))
    assert 'id="stuck"' in page.content.decode()


def test_a_submitted_bid_keeps_its_figures(team: Team) -> None:
    bid = _priced(team, "SAMPLE-BS110-F", "MP-EST-0001")
    _change(bid, team, "50")
    shown = reprice.seen(reprice.find(bid))
    BidVersion.objects.filter(bid=bid).update(status=BidStatus.SUBMITTED.value)
    assert reprice.count(bid) == 0 and reprice.find(bid).lines == []
    with pytest.raises(reprice.RepriceRefused, match="submitted"):
        reprice.reprice(bid, by=team.estimator, shown=shown)
    assert _value(_get(bid, "MP-EST-0001"), "base_rate") == 40


def test_a_rate_only_verified_since_is_not_a_price_change(team: Team) -> None:
    bid = _bid(team, "SAMPLE-BS110-E")
    _item(bid, team, "MP-EST-0001")
    save_line(bid, "MP-EST-0001", _calc(texts={"wage_decision": ""}), by=team.estimator)
    assert reprice.count(bid) == 0
    _no_wage_decision(bid, team)  # the same numbers, now without the Not verified mark
    assert reprice.count(bid) == 0
