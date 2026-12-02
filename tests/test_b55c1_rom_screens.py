"""B55c1: the ROM tab of the quotes page and the T7 ROM columns (design 7.4g §4, §5, §10;
11.2a). SAMPLE data only.

The SAMPLE bid is B54a's `_sample` (T5 MP-EST-0001: 120 LF, SAMPLE card 40 + 10 at 30 %
burden; packages PK-MECH and PK-SUB) with a 0 % SAMPLE Sub OH&P allowance approved before
bid start (B55a `_settle`).
"""

from __future__ import annotations

from typing import Any

import pytest
from django.db import connection
from django.test import Client
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from test_b17b_wizard import _client
from test_b18a_steps import Team
from test_b19a_grids import _csv, _file
from test_b20a_estimate import _item, _t
from test_b21a_markups import WAGE
from test_b21a_markups import team as team  # noqa: PLC0414
from test_b22_quotes import _quote
from test_b54a_scope import _sample
from test_b55a_rom import R1, R3, TRADE, _bid_input, _r3, _settle
from test_b55a_rom import takeoff as takeoff  # noqa: PLC0414

from app.core.models import ItemOrigin
from app.estimating import romestimate as r
from app.estimating.models import Bid, RomEstimate
from app.rules.tracked import Tracked

pytestmark = pytest.mark.django_db


def _form(**values: str) -> dict[str, str]:
    """The build form: an R1 ROM for PK-SUB with a rate-card labor line and a bid-time
    material line (as B55a's AT-ROM2 SAMPLE)."""
    data = {"package_id": "PK-SUB", "rom_class": R1, "purpose": "Pre-quote",
            "basis": "SAMPLE card and supplier call", "ohp_trade": TRADE,
            "l1-item_id": "MP-EST-0001", "l1-cost_kind": "Labor",
            "l1-quantity_source": "Calculated", "l1-qty": "120",
            "l1-qty_basis": "SAMPLE formula: 4 runs x 30 LF", "l1-unit": "LF",
            "l1-prod_rate": "2", "l1-rate_kind": "RateCard", "l1-wage_class": WAGE,
            "l2-item_id": "MP-EST-0001", "l2-cost_kind": "Material",
            "l2-quantity_source": "Calculated", "l2-qty": "120",
            "l2-qty_basis": "SAMPLE formula: 4 runs x 30 LF", "l2-unit": "LF",
            "l2-rate_kind": "BidInput", "l2-low": "11", "l2-likely": "12.5", "l2-high": "14",
            "l2-reference": "SAMPLE supplier budget call", "l2-as_of": "2026-11-20"}  # fmt: skip
    return data | values


def _tab(client: Client, bid: Bid) -> str:
    response = client.get(reverse("bid_rom", args=[bid.bid_id]))
    assert response.status_code == 200
    return response.content.decode()


def _rom(bid: Bid) -> RomEstimate:
    found = RomEstimate.objects.filter(bid=bid).order_by("-prepared_at", "-rom_id").first()
    assert found is not None
    return found


def test_b55c1_rom_tab_and_totals(team: Team) -> None:
    """7.4g §10 ROM tab: a ROM built on the page with a rate source per line shows its
    lines, the low / likely / high totals, the mapped class and status in words, and is
    accepted and recomputed there."""
    _settle(team, pct="0")
    bid = _sample(team, "SAMPLE-B55C-1")
    client = _client(team.estimator, team.estimator_secret)
    page = _tab(client, bid)
    assert "No ROM yet" in page and 'id="pkg-PK-SUB"' in page
    assert "Download" not in page  # internal: nothing on this page is released (AT-ROM8)
    assert client.get(reverse("bid_rom_new", args=[bid.bid_id])).status_code == 200

    response = client.post(reverse("bid_rom_new", args=[bid.bid_id]), _form())
    rom = _rom(bid)
    assert response.status_code == 302 and response["Location"].endswith(f"#rom-{rom.rom_id}")
    page = _tab(client, bid)
    assert f'id="rom-{rom.rom_id}"' in page
    assert "Draft – not yet accepted" in page and "Calculation" not in page  # bid input: Judgment
    assert "Judgment" in page and R1 in page
    assert '<dd class="mapped-class">Unknown</dd>' in page  # no mapping set (AT-ROM10)
    assert "Rate card" in page and "Bid-time input" in page
    assert "SAMPLE supplier budget call" in page
    for figure in ("5220", "5400", "5580"):  # T5 formulas: 3900 labor + 1320/1500/1680
        assert figure in page
    assert "Sub OH&amp;P" in page

    response = client.post(reverse("bid_rom", args=[bid.bid_id]),
                           {"action": "accept", "rom_id": rom.rom_id})  # fmt: skip
    assert response.status_code == 302
    assert "Accepted – used to check quotes" in _tab(client, bid)
    rom.refresh_from_db()
    assert rom.status == "Accepted"
    response = client.post(reverse("bid_rom", args=[bid.bid_id]),
                           {"action": "recompute", "rom_id": rom.rom_id})  # fmt: skip
    assert response.status_code == 302
    rom.refresh_from_db()
    assert rom.status == "Draft"

    # R3 and R2 on the same form: line 1's bid-time input; history records with ";".
    budget = _form(rom_class=R3, purpose="Benchmark", **{"l1-rate_kind": "BidInput",
                   "l1-low": "9000", "l1-likely": "10000", "l1-high": "12000",
                   "l1-reference": "SAMPLE budget", "l1-as_of": "2026-11-20"})  # fmt: skip
    assert client.post(reverse("bid_rom_new", args=[bid.bid_id]), budget).status_code == 302
    assert [_v(_rom(bid), f"total_{n}").value for n in ("low", "high")] == [9000, 12000]
    hist = _form(rom_class="R2 Unit-cost from history", **{"l1-cost_kind": "Other",
                 "l1-rate_kind": "History", "l1-records": "18; 22",
                 "l1-reference": "SAMPLE history H-7, H-8", "l1-as_of": "2026-11-20"})  # fmt: skip
    assert client.post(reverse("bid_rom_new", args=[bid.bid_id]), hist).status_code == 302
    assert "2 records" in _tab(client, bid)


def test_b55c1_stale_rom_shown(team: Team, takeoff: dict[str, Tracked]) -> None:
    """A ROM whose takeoff quantity changed reads "Out of date" with the reason (AT-ROM7)."""
    _settle(team, pct="0")
    bid = _sample(team, "SAMPLE-B55C-2")
    _item(bid, team, "MP-0001", ItemOrigin.TAKEOFF)
    takeoff["MP-0001"] = _t("100", src="SAMPLE T4")
    hist = r.history([_t("10"), _t("12")], "SAMPLE history H-1, H-2", None)
    rom = r.build_r1(bid, "PK-SUB", [r.LineSpec("Material", hist, "MP-0001", "Takeoff")],
                     purpose="Pre-quote", basis="SAMPLE takeoff", by=team.estimator,
                     ohp_trade=TRADE)  # fmt: skip
    takeoff["MP-0001"] = _t("150", src="SAMPLE T4 rev B")
    client = _client(team.estimator, team.estimator_secret)
    page = _tab(client, bid)
    assert "Out of date – recompute before use" in page
    assert "takeoff quantity of MP-0001 changed" in page
    response = client.post(reverse("bid_rom", args=[bid.bid_id]),
                           {"action": "accept", "rom_id": rom.rom_id})  # fmt: skip
    assert response.status_code == 400 and "only a current Draft ROM" in response.content.decode()


def test_b55c1_refusals_show_on_the_page(team: Team) -> None:
    """Input mistakes and the services' refusals are shown on the page (400), never as
    errors; only the bid team opens the pages."""
    _settle(team, pct="0")
    bid = _sample(team, "SAMPLE-B55C-3")
    client = _client(team.estimator, team.estimator_secret)
    new = reverse("bid_rom_new", args=[bid.bid_id])
    cases: list[tuple[dict[str, str], str]] = [
        (_form(**{"l2-likely": "abc"}), "line 2: a number above 0"),
        (_form(**{"l1-wage_class": ""}), "line 1: choose the wage class"),
        (_form(**{"l2-as_of": "20/11/2026"}), "line 2: write the as-of date as YYYY-MM-DD"),
        (_form(basis=""), "write the basis"),
        (_form(rom_class=""), "choose how the ROM is built"),
        (_form(rom_class="R2 Unit-cost from history"), "an R2 ROM is history records"),
        (_form(**{"l1-item_id": "MP-NONE"}), "no item MP-NONE"),
        (_form(package_id="PK-NONE"), "PK-NONE"),
    ]
    for data, message in cases:
        response = client.post(new, data)
        body = response.content.decode()
        assert response.status_code == 400 and message in body, message
        assert 'id="errors"' in body
    assert not RomEstimate.objects.filter(bid=bid).exists()

    plug = r.build_r3(bid, "PK-SUB", _bid_input("9000", "10000", "12000"), purpose="Plug",
                      basis="SAMPLE plug", by=team.estimator, ohp_trade=TRADE)  # fmt: skip
    page = _tab(client, bid)
    assert "accepted only by the Pricing Approver" in page
    response = client.post(reverse("bid_rom", args=[bid.bid_id]),
                           {"action": "accept", "rom_id": plug.rom_id})  # fmt: skip
    assert response.status_code == 400 and "Pricing Approver" in response.content.decode()
    response = client.post(reverse("bid_rom", args=[bid.bid_id]), {"action": "x", "rom_id": "?"})
    assert response.status_code == 400

    outsider = _client(team.outsider, team.outsider_secret)
    assert outsider.get(reverse("bid_rom", args=[bid.bid_id])).status_code == 403
    assert outsider.post(new, _form()).status_code == 403


def _quotes_page(client: Client, bid: Bid) -> str:
    response = client.get(reverse("bid_grid", args=[bid.bid_id, "quotes"]))
    assert response.status_code == 200
    return response.content.decode()


def _queries(client: Client, bid: Bid) -> int:
    with CaptureQueriesContext(connection) as ctx:
        _quotes_page(client, bid)
    return len(ctx.captured_queries)


def test_b55c1_leveling_rom_columns_and_flag(team: Team) -> None:
    """7.4g §5 / §10: T7 shows ROM likely, ROM range and Variance with the flag; the
    columns are internal (not in the T7 export) and read once per package on a page."""
    _settle(team, pct="0")
    bid = _sample(team, "SAMPLE-B55C-4")
    quote_file = _file(bid, "SAMPLE quote LV-001.pdf", team.estimator)
    _quote(bid, team, "LV-001", quote_file.pk, work_package="PK-SUB")  # leveled 10500
    client = _client(team.estimator, team.estimator_secret)
    page = _quotes_page(client, bid)
    for header in ("ROM likely", "ROM range", "Variance"):
        assert f">{header}</a>" in page
    assert "No ROM accepted" in page and "No check possible: no check possible" in page
    assert reverse("bid_rom", args=[bid.bid_id]) in page  # the ROM tab of the quotes page

    rom = _r3(bid, team, "12000", "14000", "16000")
    r.accept(rom, by=team.estimator)
    page = _quotes_page(client, bid)
    assert f"14000 ({rom.rom_id})" in page and "12000 to 16000" in page
    assert "-25.0 % – Below ROM low: possible missing scope – check exclusions" in page
    row_page = client.get(reverse("bid_grid_row", args=[bid.bid_id, "quotes", "LV-001"]))
    assert "possible missing scope" in row_page.content.decode()

    lines = _csv(client.get(reverse("bid_grid_export", args=[bid.bid_id, "quotes"])))
    assert not {"ROM likely", "ROM range", "Variance"} & set(lines[0])  # internal (7.4g §4)
    assert not any(rom.rom_id in cell for line in lines for cell in line)

    one = _queries(client, bid)
    for level_id, amount in (("LV-002", "13500"), ("LV-003", "20000")):
        _quote(bid, team, level_id, quote_file.pk, work_package="PK-SUB", original_amount=amount)
    assert _queries(client, bid) == one  # per package, not per row
    page = _quotes_page(client, bid)
    assert "Within range: within the ROM range" in page
    assert "Above ROM high: check scope or premium" in page


def _v(row: Any, name: str) -> Tracked:
    t: Tracked = getattr(row, name)
    return t
