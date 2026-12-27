"""B133: the item page, and grids that are easier to read: item links, number format, totals and
ready-made column sets (design 11.2a, 5.1; bsbugs BS-UI-1 phases UI-4 and UI-5).
SAMPLE data only."""

import re
from decimal import Decimal

import pytest
from django.urls import reverse
from test_b17b_wizard import _client
from test_b18a_steps import Team
from test_b21a_markups import team as team  # noqa: PLC0414
from test_b24_reconcile import _bid_with_estimate

from app.estimating import grids, gridshow
from app.estimating.gridshow import number_text, tracked_shown
from app.estimating.models import EstimateLine
from app.rules.contracts import Marker
from app.rules.tracked import Tracked

pytestmark = pytest.mark.django_db
ITEM = "MP-EST-0001"


def test_b133_numbers_are_readable_and_never_rounded() -> None:
    assert number_text(Decimal("1234567.5")) == "1,234,567.5"
    assert number_text(Decimal("1234567.5000"), money=True) == "1,234,567.50"
    assert number_text(Decimal("0.0375"), money=True) == "0.0375"
    assert number_text(Decimal("-1500"), money=True) == "-1,500.00"
    assert tracked_shown(Tracked.unknown("SAMPLE"), money=True) == "Unknown"  # never zero (5.1)
    assert tracked_shown(Tracked.known_zero("SAMPLE"), money=True) == "0.00 (Known zero)"
    shown = tracked_shown(Tracked(Decimal(2500), Marker.NOT_VERIFIED), money=True)
    assert shown == "2,500.00 (Not verified)"


def test_b133_the_item_page_gathers_the_items_records(team: Team) -> None:
    bid = _bid_with_estimate(team, "SAMPLE-B133-ITEM")
    client = _client(team.estimator, team.estimator_secret)
    rfi = reverse("bid_grid_new", args=[bid.bid_id, "rfi"])
    data = {"rfi_id": "RFI-01", "origin": "Estimating", "question": "SAMPLE which valve?",
            "item_links": ITEM, "status": "Open"}  # fmt: skip
    assert client.post(rfi, data).status_code == 302
    url = reverse("bid_item", args=[bid.bid_id, ITEM])
    page = client.get(url).content.decode()
    assert 'id="part-estimate"' in page and 'id="part-rfi"' in page
    assert "SAMPLE which valve?" in page
    for key, row in (("estimate", ITEM), ("rfi", "RFI-01")):
        assert f'href="{reverse("bid_grid_row", args=[bid.bid_id, key, row])}"' in page
    assert 'id="part-compliance"' not in page  # a part with nothing in it is left out

    # the item is one click away: from a grid and from Find
    for key in ("estimate", "rfi"):
        grid = client.get(reverse("bid_grid", args=[bid.bid_id, key])).content.decode()
        assert f'<a href="{url}">{ITEM}</a>' in grid
    assert url in client.get(reverse("search"), {"q": ITEM}).content.decode()

    missing = reverse("bid_item", args=[bid.bid_id, "MP-EST-9999"])
    assert client.get(missing).status_code == 404
    outsider = _client(team.outsider, team.outsider_secret)
    assert outsider.get(url).status_code == 403


def test_b133_totals_count_unknown_and_follow_the_filter(team: Team) -> None:
    bid = _bid_with_estimate(team, "SAMPLE-B133-TOTAL")
    grid = grids.GRIDS["estimate"]
    cols = [c for c in grid.columns if c.name in ("item_id", "direct_cost", "mat_unit_cost")]
    found = dict(zip((c.name for c in cols), gridshow.totals(grid, bid, {}, cols), strict=True))
    line = EstimateLine.objects.get(bid=bid)
    cost: Tracked = getattr(line, "direct_cost")  # noqa: B009
    total = found["direct_cost"]
    assert total is not None
    if cost.value is None:
        assert (total.text, total.unknown) == ("0.00", 1)
    else:
        assert (total.text, total.unknown) == (number_text(cost.value, money=True), 0)
    assert found["mat_unit_cost"] is None  # prices per unit do not add up
    assert gridshow.totals(grid, bid, {"f_item_id": "NOTHING"}, cols) == []
    client = _client(team.estimator, team.estimator_secret)
    page = client.get(reverse("bid_grid", args=[bid.bid_id, "estimate"])).content.decode()
    assert 'id="grid-totals"' in page and "1 row" in page
    calendar = client.get(reverse("bid_grid", args=[bid.bid_id, "calendar"])).content.decode()
    assert 'id="grid-totals"' not in calendar


def test_b133_column_sets_name_real_columns_and_keep_the_filter(team: Team) -> None:
    for key, sets in gridshow.SETS.items():
        listed = {c.name for c in grids.GRIDS[key].columns if c.listed}
        for name, wanted in sets:
            assert set(wanted) <= listed, f"{key}: {name}"
    for key, names in gridshow.ADDS.items():
        assert set(names) <= {c.name for c in grids.GRIDS[key].columns}
    bid = _bid_with_estimate(team, "SAMPLE-B133-SETS")
    client = _client(team.estimator, team.estimator_secret)
    url = reverse("bid_grid", args=[bid.bid_id, "estimate"])
    page = client.get(url, {"f_item_id": "MP"}).content.decode()
    link = re.search(r'<a href="(\?[^"]*)">Prices</a>', page)
    assert link is not None and "f_item_id=MP" in link.group(1)
    chosen = client.get(url + link.group(1).replace("&amp;", "&")).content.decode()
    assert "<strong>Prices</strong>" in chosen and ">Every column</a>" in chosen
    assert "Crew ID</a>" not in chosen and "Total Direct Cost</a>" in chosen


def test_b133_the_export_keeps_plain_numbers(team: Team) -> None:
    bid = _bid_with_estimate(team, "SAMPLE-B133-CSV")
    client = _client(team.estimator, team.estimator_secret)
    line = EstimateLine.objects.get(bid=bid)
    qty: Tracked = getattr(line, "qty")  # noqa: B009
    answer = client.get(reverse("bid_grid_export", args=[bid.bid_id, "estimate"]))
    text = b"".join(answer.streaming_content).decode()  # type: ignore[attr-defined]
    assert qty.value is not None and f"{qty.value.normalize():f}" in text
