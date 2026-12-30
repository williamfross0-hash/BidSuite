"""T12 (design 8.9.3 Quantity table; AT-T41). SAMPLE data only."""

from decimal import Decimal
from typing import Any

import pytest
from django.urls import reverse
from test_b17b_wizard import _client
from test_b18a_steps import Team
from test_b34_takeoff import team as team
from test_b35a_measure import _pts
from test_b35b_viewer import _config, _url
from test_b42b_purchasing import _sheet as _other_sheet
from test_b167_takeoff_tools import _post
from test_t4_segments_slope_split import ROOM, THREE, _line, _viewer

from app.rules.contracts import Marker
from app.rules.tracked import Tracked
from app.takeoff import bidtools, quantitytables, takeoffexports
from app.takeoff.detail import current_lines, save_line
from app.takeoff.models import DetailLine, Measurement, QuantityTable, SheetMarkup

pytestmark = pytest.mark.django_db
BODY: dict[str, Any] = {"package": "MECH", "confidence": "High"}


def _raw(line: DetailLine) -> Tracked:
    value: Tracked = getattr(line, "raw_quantity")  # noqa: B009
    return value


def _tables(sheet: Any) -> str:
    return reverse("takeoff_sheet_tables", args=[sheet.bid_id, sheet.pk])


def _place(client: Any, sheet: Any, **more: Any) -> dict[str, Any]:
    made = _post(client, _tables(sheet), {"place": ["50", "700"], "scope": "This sheet", **more})
    assert made.status_code == 201, made.content
    data = made.json()
    return next(t for t in data["tables"] if t["id"] == data["table"])


def _count(client: Any, url: str, n: int, name: str, **more: Any) -> str:
    marks = _pts(*[(100 + 10 * i, 100) for i in range(n)])
    geometry = {"marks": marks, "mark": {"shape": "square", "colour": "green"}}
    body = {**BODY, "tool": "Count", "geometry": geometry, "description": name, **more}
    made = _post(client, url, body)
    assert made.status_code == 201, made.content
    return str(made.json()["item_id"])


def _shown(table: dict[str, Any]) -> list[tuple[str, ...]]:
    return [(r["description"], *r["extra"], r["quantity"], r["unit"]) for r in table["rows"]]


def test_at_t41_the_rows_equal_the_grids_totals(team: Team) -> None:
    sheet, client, url = _viewer(team)
    _count(client, url, 3, "SAMPLE diffuser", tag="D-1")
    _count(client, url, 2, "SAMPLE diffuser", tag="D-2")
    slab = {**BODY, "tool": "Volume", "geometry": {"outline": ROOM}, "description": "SAMPLE pad"}
    _post(client, url, slab)  # no depth: Unknown
    _post(client, url, {**slab, "depth": "1"})
    save_line(sheet.bid, package="PIPE", description="SAMPLE valve", method="Counted", unit="EA",
              raw_quantity=Tracked(Decimal(4), Marker.NONE), confidence="High",
              by=team.manager)  # fmt: skip
    here, whole = _place(client, sheet), _place(client, sheet, scope="Whole bid")
    pads = [ln for ln in current_lines(sheet.bid) if ln.description == "SAMPLE pad"]
    known = next(v for ln in pads if (v := _raw(ln).value) is not None)
    volume, unit = f"{known.normalize():f} known + 1 Unknown", pads[0].unit
    assert _shown(here) == [("SAMPLE diffuser", "5", "EA"), ("SAMPLE pad", volume, unit)]
    assert _shown(whole) == [*_shown(here), ("SAMPLE valve", "4", "EA")]
    grid = takeoffexports.totals_by(current_lines(sheet.bid), lambda ln: ln.description)
    assert _shown(whole) == [(t.group, t.quantity, t.unit) for t in grid]
    # a sample of the mark; a line entered by hand has none
    assert whole["rows"][0]["sample"]["mark"] == {"shape": "square", "colour": "green"}
    assert whole["rows"][-1]["sample"] is None
    # worked out when shown: a line saved since is in it
    _count(client, url, 1, "SAMPLE diffuser")
    again = client.get(_tables(sheet)).json()["tables"][0]
    assert _shown(again)[0] == ("SAMPLE diffuser", "6", "EA")
    assert _config(client.get(_url(sheet)).content.decode())["tables"][0] == again


def test_extra_columns_scope_and_limits(team: Team) -> None:
    sheet, client, url = _viewer(team)
    fields = {"size": "12 in", "location": "SAMPLE Room 1"}
    _count(client, url, 3, "SAMPLE diffuser", tag="D-1", layer="Air", fields=fields)
    _count(client, url, 2, "SAMPLE diffuser", tag="D-2")
    save_line(sheet.bid, package="PIPE", description="SAMPLE valve", method="Counted", unit="EA",
              raw_quantity=Tracked(Decimal(4), Marker.NONE), confidence="High",
              by=team.manager)  # fmt: skip
    every = _place(client, sheet, columns=["Location", "Tag", "Size", "Package"])
    assert every["columns"] == ["Tag", "Package", "Size", "Location"]
    assert _shown(every) == [
        ("SAMPLE diffuser", "D-1", "MECH", "12 in", "SAMPLE Room 1", "3", "EA"),
        ("SAMPLE diffuser", "D-2", "MECH", "", "", "2", "EA"),
    ]
    whole = {"scope": "Whole bid"}
    air = _place(client, sheet, **whole, layers=["Air"])
    assert _shown(air) == [("SAMPLE diffuser", "3", "EA")]
    assert air["title"] == "Quantity table: whole bid · layers Air"
    pipe = _place(client, sheet, **whole, packages=["PIPE"])
    assert _shown(pipe) == [("SAMPLE valve", "4", "EA")]
    other = _other_sheet(sheet.bid, team, "SAMPLE other.pdf", 1, "M-999")
    chosen = {"scope": "Chosen sheets"}
    assert _shown(_place(client, sheet, **chosen, sheets=[other.pk])) == []
    both = _place(client, sheet, **chosen, sheets=[other.pk, sheet.pk])
    assert _shown(both) == [("SAMPLE diffuser", "5", "EA")]


def test_one_tool_set(team: Team) -> None:
    sheet, client, url = _viewer(team)
    first = _line(sheet, _count(client, url, 1, "SAMPLE diffuser"))
    tool = bidtools.save_as_tool(sheet.bid, first, "SAMPLE tool", by=team.estimator)
    used = {"set": bidtools.OWN, "name": tool["name"]}
    made = _count(client, url, 4, "SAMPLE diffuser", saved_tool=used)
    m = Measurement.objects.get(item_id=made)
    assert (m.tool_set, m.saved_tool) == (bidtools.OWN, "SAMPLE tool")
    limited = _place(client, sheet, tool_set=bidtools.OWN)
    assert _shown(limited) == [("SAMPLE diffuser", "4", "EA")]
    # measuring it again keeps the tool; another line's tool is not taken on trust
    again = _count(client, url, 5, "SAMPLE diffuser", replaces=made)
    assert Measurement.objects.get(item_id=again).tool_set == bidtools.OWN
    assert _shown(client.get(_tables(sheet)).json()["tables"][0])[0][1] == "5"
    marks = {"marks": _pts((1, 1))}
    body = {**BODY, "tool": "Count", "geometry": marks, "description": "SAMPLE"}
    wrong = _post(client, url, {**body, "saved_tool": {"set": "SAMPLE none", "name": "x"}})
    assert wrong.status_code == 400 and "not one of this bid's" in wrong.json()["error"]
    # a split run is the same thing; so is its copy
    run = {**BODY, "tool": "Length", "geometry": {"points": THREE}, "description": "SAMPLE run",
           "saved_tool": used}  # fmt: skip
    item = _post(client, url, run).json()["item_id"]
    for part in _post(client, url, {"split": item, "at": "1"}).json()["split"]:
        assert Measurement.objects.get(item_id=part["item_id"]).tool_set == bidtools.OWN


def test_at_t41_a_frozen_copy_does_not_change(team: Team) -> None:
    sheet, client, url = _viewer(team)
    _count(client, url, 3, "SAMPLE diffuser")
    table = _place(client, sheet)
    frozen = _post(client, _tables(sheet), {"freeze": table["id"]})
    assert frozen.status_code == 201
    copy = frozen.json()["markup"]
    assert copy["kind"] == "Table" and " · frozen 20" in copy["text"]
    kept = copy["geometry"]["table"]
    assert _shown(kept) == [("SAMPLE diffuser", "3", "EA")]
    _count(client, url, 2, "SAMPLE diffuser")
    config = _config(client.get(_url(sheet)).content.decode())
    assert _shown(config["tables"][0]) == [("SAMPLE diffuser", "5", "EA")]
    assert config["markups"][0]["geometry"]["table"] == kept
    # the live table is removed, never deleted, and the copy stays
    assert _post(client, _tables(sheet), {"remove": table["id"]}).json()["tables"] == []
    row = QuantityTable.objects.get(pk=table["id"])
    assert row.removed_by == team.estimator and SheetMarkup.objects.get().removed_at is None
    assert _post(client, _tables(sheet), {"freeze": table["id"]}).status_code == 400
    # a Table markup is only made by freezing
    url2 = reverse("takeoff_sheet_markups", args=[sheet.bid_id, sheet.pk])
    fake = {"kind": "Table", "geometry": {"points": _pts((1, 1))}, "text": "x"}
    assert _post(client, url2, fake).status_code == 400


def test_what_is_refused(team: Team) -> None:
    sheet, client, _measure = _viewer(team)
    good: dict[str, Any] = {"place": ["1", "1"], "scope": "This sheet"}
    for change, says in (
        ({"place": None}, "a quantity table"),
        ({"scope": "Everything"}, "choose this sheet"),
        ({"columns": ["Price"]}, "the extra columns are"),
        ({"scope": "Chosen sheets", "sheets": []}, "at least one sheet"),
        ({"scope": "Chosen sheets", "sheets": ["999999"]}, "not on this bid"),
        ({"tool_set": "SAMPLE none"}, "not a tool set"),
        ({"layers": "Air"}, "layers is a list"),
        ({"packages": [1]}, "packages is a list"),
        ({"freeze": "999999"}, "no such quantity table"),
    ):
        bad = _post(client, _tables(sheet), {**good, **change})
        assert bad.status_code == 400 and says in bad.json()["error"], (change, bad.content)
    assert not QuantityTable.objects.exists()
    outsider = _client(team.admin, team.admin_secret)
    assert outsider.get(_tables(sheet)).status_code == 403
    assert _post(outsider, _tables(sheet), good).status_code == 403
    assert quantitytables.shown(sheet) == []
