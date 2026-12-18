"""B103: the CUI designation indicator (4C marking) on the Data handling page, Bid Raw Data
and the takeoff workbook. SAMPLE data only."""

import io

import pytest
from django.urls import reverse
from openpyxl import load_workbook
from test_b17b_wizard import _client
from test_b18a_steps import Team, _bid
from test_b18a_steps import team as team

from app.estimating import cuidesignation, rawdata
from app.estimating.models import CuiDesignation
from app.rules.categories import InformationCategory
from app.takeoff import workbook

pytestmark = pytest.mark.django_db

VALUES = {
    "controlled_by": "SAMPLE Agency",
    "controlled_by_office": "SAMPLE Contracts Office",
    "categories": "SAMPLE CTI",
    "dissemination": "SAMPLE FEDCON",
    "poc": "SAMPLE contracting officer",
}


def _cells(ws: object) -> set[str]:
    return {str(c.value) for row in ws.iter_rows() for c in row if c.value}  # type: ignore[attr-defined]


def test_designation_recorded_on_the_page_and_superseded(team: Team) -> None:  # noqa: F811
    plain = _bid(team, "SAMPLE-B103-1")
    assert cuidesignation.lines(plain) == []
    with pytest.raises(cuidesignation.DesignationRefused, match="holds no CUI"):
        cuidesignation.record(team.estimator, plain, source="SAMPLE DD 254", **VALUES)
    bid = _bid(team, "SAMPLE-B103-2", categories=frozenset({InformationCategory.CUI}))
    assert dict(cuidesignation.lines(bid))["Controlled by"] == "Unknown"
    url = reverse("bid_data_handling", args=[bid.bid_id])
    client = _client(team.estimator, team.estimator_secret)
    page = client.get(url).content.decode()
    assert 'id="cui-designation"' in page and 'id="designation-missing"' in page
    refused = client.post(url, {"action": "designation", **VALUES, "source": " "})
    assert (
        refused.status_code == 400 and "Name where the values came from" in refused.content.decode()
    )
    assert (
        client.post(url, {"action": "designation", **VALUES, "source": "SAMPLE DD 254"}).status_code
        == 302
    )
    first = cuidesignation.current(bid)
    assert first is not None and first.poc == "SAMPLE contracting officer"
    client.post(url, {"action": "designation", **VALUES, "poc": "", "source": "SAMPLE mod 1"})
    second = cuidesignation.current(bid)
    assert second is not None and second.pk != first.pk
    first.refresh_from_db()
    assert (
        first.superseded_by_id == second.pk and CuiDesignation.objects.filter(bid=bid).count() == 2
    )
    assert dict(cuidesignation.lines(bid))["POC"] == "Unknown"
    assert "SAMPLE mod 1" in client.get(url).content.decode()


def test_designation_printed_on_exports(team: Team) -> None:  # noqa: F811
    bid = _bid(team, "SAMPLE-B103-3", categories=frozenset({InformationCategory.CUI}))
    cuidesignation.record(team.estimator, bid, source="SAMPLE DD 254", **VALUES)
    raw = load_workbook(io.BytesIO(rawdata.export_raw_data(bid, team.estimator.username)))
    read_me = raw["Read Me"]
    assert read_me["A2"].value == "Marking" and read_me["A3"].value == "Controlled by"
    assert read_me["B3"].value == "SAMPLE Agency" and "SAMPLE FEDCON" in _cells(read_me)
    book = load_workbook(io.BytesIO(workbook.export_workbook(bid, team.manager.username)))
    assert {"Controlled by", "SAMPLE CTI", "POC"} <= _cells(book["Instructions"])
    plain = _bid(team, "SAMPLE-B103-4")
    book = load_workbook(io.BytesIO(workbook.export_workbook(plain, team.manager.username)))
    assert "Controlled by" not in _cells(book["Instructions"])
