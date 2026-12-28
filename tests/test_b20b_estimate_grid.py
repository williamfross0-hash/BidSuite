"""B20b: the T5 estimate grid (design 7.4b T5, 7.6, 11.6 grids) on the B19a engine.
SAMPLE data only; no real rates or wage decisions.

Done when: test_b20b_estimate_grid_edit_and_export (T5 lines added and edited on the grid and
exported with the T5 headers in T5 order; formula columns cannot be typed, show the B20a
results and their formulas, and Unknown shows as Unknown, never 0), with the refusal, access
and paging tests after it.
"""

from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager
from decimal import Decimal
from typing import Any

import pytest
from django.db import connection
from django.test import Client
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone
from test_b11a_signin import _account
from test_b17b_wizard import _client
from test_b17c2b_typed_snapshots import _card
from test_b18a_steps import Team, _bid
from test_b19a_grids import _csv
from test_b20a_estimate import _no_wage_decision

from app.core.contracts import Role
from app.core.items import create_item, supersede
from app.core.models import ChangeLog, DownloadLog, Item, ItemOrigin
from app.estimating import estimate, grids
from app.estimating.estimate import LineInputs, save_line
from app.estimating.models import Bid, EstimateLine
from app.rules.contracts import Marker
from app.rules.tracked import Tracked

pytestmark = pytest.mark.django_db
Commit = Callable[..., AbstractContextManager[Any]]
WAGE = "SAMPLE Pipefitter"

# The Product 3 "T5 Estimate" sheet, row 1, A–AL (checked against the workbook, 2026-11-30).
T5_HEADERS = [
    "Item ID", "Takeoff Revision", "Business Unit", "Bid Item/CLIN", "Work Package",
    "Cost Code", "Description", "Quantity", "Unit", "Quantity Source", "Crew ID",
    "Production Rate (units per labor-hour)", "Production Basis (incl. season)",
    "Labor Hours", "Wage Classification", "Wage Decision ID/Mod", "Base Rate ($/hr)",
    "Fringe ($/hr)", "Burden %", "Labor Cost", "Material Unit Cost", "Material Quote ID",
    "Material As-Of", "Material Cost", "Equipment ID", "Owned/Rental",
    "Equipment Rate Includes", "Equipment Hours", "Equipment Rate ($/hr)", "Equipment Cost",
    "Subcontract Level ID", "Subcontract Cost", "Other Direct Cost", "Total Direct Cost",
    "Basis Notes", "Estimator", "Confidence", "Marker",
]  # fmt: skip
FORMULA_COLUMNS = [
    "qty", "unit", "labor_hours", "base_rate", "fringe", "burden_pct", "labor_cost",
    "mat_cost", "equip_cost", "direct_cost",
]  # fmt: skip


@pytest.fixture
def team() -> Team:
    t = Team()
    # SAMPLE company labor card: base 40, fringe 10, burden 30 % (copied at bid start).
    _card(t.admin, timezone.localdate(), [(WAGE, "40", "10", "30")], "SAMPLE card")
    return t


@pytest.fixture
def no_lookup() -> Iterator[None]:
    yield
    estimate.register_quantity_lookup(None)


def _item(bid: Bid, team: Team, item_id: str, origin: ItemOrigin = ItemOrigin.EST) -> Item:
    return create_item(
        bid_id=bid.bid_id,
        item_id=item_id,
        origin=origin,
        description=f"SAMPLE item {item_id}",
        current_rev="A",
        created_by=team.estimator,
    )


def _est_row(team: Team, **changes: str) -> dict[str, str]:
    """A SAMPLE -EST line as posted from the row form (Calculated quantity)."""
    return {
        "item_id": "MP-EST-0001",
        "business_unit": "SAMPLE-MECH",
        "description": "SAMPLE carbon steel pipe, welded",
        "quantity_source": "Calculated",
        "calc_qty": "120",
        "calc_unit": "LF",
        "calc_basis": "SAMPLE formula: 4 runs x 30 LF, sheet M-101",
        "prod_rate": "2",
        "wage_class": WAGE,
        "wage_decision": "SAMPLE-WD-1 Mod 0",
        "mat_unit_cost": "12.5",
        "equip_hours": "Not applicable: SAMPLE no equipment on this line",
        "sub_cost": "Known zero: SAMPLE no subcontract",
        "odc": "100",
        "estimator": str(team.estimator.pk),
        "confidence": "Medium",
    } | changes


def _t(line: EstimateLine, name: str) -> Tracked:
    t: Tracked = getattr(line, name)
    return t


def test_b20b_estimate_grid_edit_and_export(
    team: Team, no_lookup: None, django_capture_on_commit_callbacks: Commit
) -> None:
    """B20b Done when: T5 lines are added and edited on the grid and exported with the T5
    headers in T5 order; the formula columns are not typed, show the B20a results and their
    formulas; Unknown shows as Unknown, never 0."""
    with django_capture_on_commit_callbacks(execute=True):
        bid = _bid(team, "SAMPLE-B20B-1")
    _item(bid, team, "MP-EST-0001")
    _item(bid, team, "MP-0002", ItemOrigin.TAKEOFF)
    client = _client(team.estimator, team.estimator_secret)
    grid_url = reverse("bid_grid", args=[bid.bid_id, "estimate"])
    new_url = reverse("bid_grid_new", args=[bid.bid_id, "estimate"])
    assert "Estimate" in client.get(reverse("bid_page", args=[bid.bid_id])).content.decode()

    form = client.get(new_url).content.decode()
    assert 'name="labor_cost"' not in form and "worked out when the row is saved" in form
    with django_capture_on_commit_callbacks(execute=True):
        # A typed Labor Cost or Total Direct Cost is ignored: the formulas work them out.
        r = client.post(new_url, _est_row(team, labor_cost="999", direct_cost="1"))
        assert r.status_code == 302 and r["Location"] == grid_url
        r = client.post(new_url, {"item_id": "MP-0002", "quantity_source": "Takeoff",
                                  "prod_rate": "2", "wage_class": WAGE})  # fmt: skip
        assert r.status_code == 302
    line = EstimateLine.objects.get(bid=bid, item_id="MP-EST-0001")
    assert [_t(line, n).value for n in ("qty", "labor_hours", "labor_cost", "mat_cost")] == [
        Decimal("120"),
        Decimal("60"),
        Decimal("3900"),
        Decimal("1500"),
    ]  # fmt: skip  (120 LF / 2 per labor-hour; 60 h x (40 + 10) x 1.30; 120 x 12.50)
    assert _t(line, "equip_cost").marker is Marker.NOT_APPLICABLE
    assert _t(line, "direct_cost").value == Decimal("5500")  # 3900 + 1500 + N/A + 0 + 100
    assert _t(line, "qty").source_ref == "SAMPLE formula: 4 runs x 30 LF, sheet M-101"
    takeoff = EstimateLine.objects.get(bid=bid, item_id="MP-0002")
    assert _t(takeoff, "qty").value is None and _t(takeoff, "direct_cost").value is None

    # B148 (BS-058): typed text does not make the rate usable; the Contracts Lead's record does.
    assert (
        '<td class="marker-nv num">40.00 (Not verified)</td>'
        in client.get(grid_url).content.decode()
    )
    with django_capture_on_commit_callbacks(execute=True):
        _no_wage_decision(bid, team)
    page = client.get(grid_url).content.decode()
    assert "T = IF(COUNT(N,Q,R,S)=4, N*(Q+R)*(1+S), &quot;Unknown&quot;)" in page
    assert "Formula, not typed" in page and '<td class="num">3,900.00</td>' in page
    assert '<td class="num">5,500.00</td>' in page  # B133: money with separators
    # B83c: a Not verified cell also carries the dotted-outline class (11.2), words kept.
    assert "<td>Not applicable</td>" in page
    assert "<td>0</td>" not in page  # Unknown never shows as 0

    edit_url = reverse("bid_grid_row", args=[bid.bid_id, "estimate", "MP-EST-0001"])
    edit = client.get(edit_url).content.decode()
    assert 'value="Not applicable: SAMPLE no equipment on this line"' in edit
    assert 'value="SAMPLE formula: 4 runs x 30 LF, sheet M-101"' in edit
    assert "Company rate card – SAMPLE card; as of" in edit  # 7.6: which rate applies
    with django_capture_on_commit_callbacks(execute=True):
        r = client.post(edit_url, _est_row(team, item_id="CHANGED", prod_rate="4"))
        assert r.status_code == 302
    line.refresh_from_db()
    assert _t(line, "labor_hours").value == Decimal("30")  # recomputed on every save
    assert _t(line, "labor_cost").value == Decimal("1950")
    assert _t(line, "direct_cost").value == Decimal("3550")
    assert line.updated_by == team.estimator
    assert not EstimateLine.objects.filter(bid=bid, item_id="CHANGED").exists()
    assert ChangeLog.objects.filter(
        bid_id=str(bid.bid_id), record_type="estimating.EstimateLine", field="labor_cost_value",
    ).exists()  # fmt: skip

    export = client.get(reverse("bid_grid_export", args=[bid.bid_id, "estimate"]))
    rows = _csv(export)
    assert rows[0] == T5_HEADERS and len(rows[0]) == 38
    est = dict(zip(T5_HEADERS, rows[2], strict=True))  # sorted by Item ID
    assert (est["Item ID"], est["Quantity"], est["Unit"], est["Labor Hours"]) == (
        "MP-EST-0001", "120", "LF", "30",
    )  # fmt: skip
    assert (est["Base Rate ($/hr)"], est["Burden %"], est["Labor Cost"]) == ("40", "0.3", "1950")
    assert (est["Equipment Cost"], est["Subcontract Cost"]) == ("Not applicable", "0 (Known zero)")
    assert (est["Total Direct Cost"], est["Business Unit"]) == ("3550", "SAMPLE-MECH")
    assert est["Estimator"] == team.estimator.username
    take = dict(zip(T5_HEADERS, rows[1], strict=True))
    assert (take["Quantity"], take["Unit"], take["Total Direct Cost"]) == (
        "Unknown", "Unknown", "Unknown",
    )  # fmt: skip
    assert take["Base Rate ($/hr)"] == "40"  # none applies, recorded above
    assert DownloadLog.objects.filter(file_ref=f"grid:T5:{bid.bid_id}", outcome="Allowed")


def test_b20b_formula_columns_cannot_be_typed(team: Team, no_lookup: None) -> None:
    """7.6: formula columns are never inputs: the forms have no field for them, a posted
    value is never read, and a refused form shows the saved result, not the posted text."""
    bid = _bid(team, "SAMPLE-B20B-2")
    _item(bid, team, "MP-EST-0001")
    t5 = grids.GRIDS["estimate"]
    assert [c.name for c in t5.columns if c.kind == "formula"] == FORMULA_COLUMNS
    assert all(c.formula for c in t5.columns if c.kind == "formula")
    client = _client(team.estimator, team.estimator_secret)
    new_url = reverse("bid_grid_new", args=[bid.bid_id, "estimate"])
    assert client.post(new_url, _est_row(team)).status_code == 302
    edit_url = reverse("bid_grid_row", args=[bid.bid_id, "estimate", "MP-EST-0001"])
    form = client.get(edit_url).content.decode()
    assert not any(f'name="{n}"' in form for n in FORMULA_COLUMNS)
    r = client.post(edit_url, _est_row(team, prod_rate="0", labor_hours="777"))
    assert r.status_code == 400
    body = r.content.decode()
    assert (
        ">777<" not in body and 'value="777"' not in body and "Known zero: &lt;reason&gt;" in body
    )
    line = EstimateLine.objects.get(bid=bid, item_id="MP-EST-0001")
    assert _t(line, "labor_hours").value == Decimal("60")  # unchanged by the refused post


def test_b20b_refusals_by_column(team: Team, no_lookup: None) -> None:
    """Refusals come back per column (B19a GridInputError), from the engine's parsing and
    from estimate.save_line(); nothing is saved."""
    bid = _bid(team, "SAMPLE-B20B-3")
    _item(bid, team, "MP-EST-0001")
    supersede(_item(bid, team, "MP-EST-0009"))
    t5 = grids.GRIDS["estimate"]

    def refused(**changes: str) -> dict[str, str]:
        with pytest.raises(grids.GridInputError) as exc:
            grids.save_row(t5, bid, team.estimator, _est_row(team, **changes))
        return exc.value.errors

    assert "Known zero" in refused(prod_rate="0")["prod_rate"]
    assert "reason" in refused(odc="Not applicable:")["odc"]
    assert "4 decimal places" in refused(mat_unit_cost="1.23456")["mat_unit_cost"]
    assert "listed values" in refused(calc_unit="FT")["calc_unit"]
    assert "formula and source" in refused(calc_basis="")["calc_basis"]
    no_calc = {"calc_qty": "", "calc_unit": "", "calc_basis": ""}
    assert "Calculated" in refused(quantity_source="Takeoff", **no_calc)["quantity_source"]
    owner = refused(quantity_source="Owner")
    assert set(owner) == {"calc_qty", "calc_unit", "calc_basis"}  # only for Calculated
    assert (
        "a quantity cannot be Not applicable" in refused(calc_qty="Not applicable: x")["calc_qty"]
    )
    assert "not an Active item" in refused(item_id="MP-EST-0009")["item_id"]
    assert "not an Active item" in refused(item_id="MP-NOPE")["item_id"]
    assert "Equipment Rate" not in refused(confidence="Sure")  # one message per column
    assert not EstimateLine.objects.filter(bid=bid).exists()
    grids.save_row(t5, bid, team.estimator, _est_row(team))
    assert "already used" in refused()["item_id"]  # adding twice is refused, not an edit
    with pytest.raises(grids.GridInputError) as exc:  # only the bid team (save_line)
        outsider, _ = _account("b20b-outsider")
        grids.save_row(t5, bid, outsider, _est_row(team, item_id="MP-EST-0002"))
    assert "bid team" in exc.value.errors[""]


@pytest.mark.parametrize("who", ["outsider", "admin", "signed_out"])
def test_b20b_only_the_bid_team_opens_the_estimate(team: Team, who: str) -> None:
    bid = _bid(team, f"SAMPLE-B20B-{who}")
    if who == "outsider":
        user, secret = _account("b20b-outsider2")
        client = _client(user, secret)
    elif who == "admin":
        user, secret = _account("b20b-admin2", role=Role.ADMINISTRATOR)
        client = _client(user, secret)
    else:
        client = Client()
    for name in ("bid_grid", "bid_grid_new", "bid_grid_export"):
        r = client.get(reverse(name, args=[bid.bid_id, "estimate"]))
        assert r.status_code == (302 if who == "signed_out" else 403)
    assert DownloadLog.objects.get(file_ref=f"grid:T5:{bid.bid_id}").outcome == "Refused"


def test_b20b_paging_sorting_filtering_in_the_database(team: Team, no_lookup: None) -> None:
    """11.6: the T5 grid pages, sorts (also on formula columns) and filters in the database
    with a fixed number of queries; form-only and derived columns are never sort or filter
    fields."""
    bid = _bid(team, "SAMPLE-B20B-5")
    for n in range(1, 61):
        item_id = f"MP-EST-{n:04d}"
        _item(bid, team, item_id)
        save_line(
            bid,
            item_id,
            LineInputs(
                quantity_source="Calculated",
                qty=Tracked(Decimal(n), Marker.NONE, source_ref="SAMPLE count"),
                unit="EA",
                prod_rate=Tracked(Decimal(1), Marker.NONE),
                texts={"wage_class": WAGE, "description": "pump" if n % 2 else "valve"},
                estimator=team.estimator,
            ),
            by=team.estimator,
        )
    t5 = grids.GRIDS["estimate"]
    with CaptureQueriesContext(connection) as small:
        list(grids.page(t5, bid, {"page": "1"}))
    with CaptureQueriesContext(connection) as large:
        p = grids.page(t5, bid, {"page": "1", "sort": "-labor_hours", "f_description": "PUMP"})
        got = [row.item_id for row in p]
    assert len(large.captured_queries) == len(small.captured_queries) <= 3
    assert p.paginator.count == 30
    assert got[:3] == ["MP-EST-0059", "MP-EST-0057", "MP-EST-0055"]  # 59 h, 57 h, 55 h
    for odd in ({"sort": "calc_qty", "f_calc_basis": "x"}, {"sort": "unit"},
                {"sort": "-equip_owned", "f_equip_owned": "Owned"}):  # fmt: skip
        assert grids.page(t5, bid, odd).paginator.count == 60
    assert len(list(grids.export_lines(t5, bid, {"f_description": "valve"}))) == 31
