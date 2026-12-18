"""B35b: the takeoff viewer page (design 8.1 step 6, 8.3a rows 1-3, 11.2a).

Done when: the viewer page opens for the bid team (refused to others) and serves the vendored
PDF.js files (test_viewer_opens_for_team_and_serves_pdfjs); a page test saves Count, Length and
Area through the same endpoint the page uses and the page lists them for re-highlighting
(test_page_saves_through_its_endpoint_and_lists_them); the package list starts blank unless
the bid has one package (test_package_list_starts_blank_unless_one); Length, Area and Volume
show as locked on a failed or not-to-scale sheet (test_scaled_tools_locked_on_failed_or_nts).
SAMPLE drawings are made by WeasyPrint (B34 helpers); nothing is real bid data.
"""

import json
import re
from typing import Any

import pytest
from django.test import Client
from django.urls import reverse
from test_b17b_wizard import _client
from test_b18a_steps import Team
from test_b34_takeoff import DETAIL, FAILING, team  # noqa: F401
from test_b35a_measure import PLAN, _register, _sheet

from app.takeoff import intake
from app.takeoff.models import Measurement, Sheet
from app.takeoff.pages import ASSETS, CHOOSE
from app.takeoff.register import record_scale_check

SQUARE = [[0, 0], [180, 0], [180, 180], [0, 180]]
OPENING = [[0, 0], [90, 0], [90, 90], [0, 90]]
VIEWER_CONFIG = r'<script id="viewer-config" type="application/json">(.*?)</script>'


def _package(people: Team, sheet: Sheet, prefix: str, scope: str) -> None:
    """A quote package from the takeoff intake (B67b: the viewer lists intake packages)."""
    try:
        intake.intake_of(sheet.bid)
    except intake.IntakeRefused:
        intake.open_intake(sheet.bid, units="Imperial", by=people.manager)
    intake.add_package(sheet.bid, prefix=prefix, scope_description=scope, by=people.manager)


def _page(people: Team, sheet: Sheet) -> Client:  # noqa: ARG001
    return _client(people.estimator, people.estimator_secret)


def _url(sheet: Sheet) -> str:
    return reverse("takeoff_sheet_viewer", args=[sheet.bid.bid_id, sheet.pk])


def _config(html: str) -> dict[str, Any]:
    found = re.search(VIEWER_CONFIG, html, re.S)
    assert found, "the page embeds its viewer settings"
    config: dict[str, Any] = json.loads(found.group(1))
    return config


def _tool_button(html: str, tool: str) -> str:
    found = re.search(rf'<button type="button" data-tool="{tool}"[^>]*>', html)
    assert found, tool
    return found.group(0)


def _options(html: str) -> list[tuple[str, bool]]:
    select = re.search(r'<select id="package">(.*?)</select>', html, re.S)
    assert select
    return [
        (value, bool(sel))
        for value, sel in re.findall(r'<option value="([^"]*)"( selected)?>', select.group(1))
    ]


@pytest.mark.django_db
def test_viewer_opens_for_team_and_serves_pdfjs(team: Team) -> None:  # noqa: F811
    sheet = _sheet(team)
    url = _url(sheet)
    client = _page(team, sheet)
    response = client.get(url)
    assert response.status_code == 200
    html = response.content.decode()
    config = _config(html)
    assert config["page"] == sheet.page
    assert config["pdf"] == reverse(
        "bid_file_download",
        kwargs={"bid_ref": sheet.bid_file.bid_ref, "file_id": sheet.bid_file.file_id},
    )
    for user, secret in ((team.outsider, team.outsider_secret), (team.admin, team.admin_secret)):
        assert _client(user, secret).get(url).status_code == 403  # page is GET only
    gone = Client().get(url)
    assert gone.status_code == 302 and "/accounts/login/" in gone["Location"]
    # The PDF.js build files, their LICENSE and the viewer script, served by BidSuite.
    for name in ("pdfjs/pdf.min.mjs", "pdfjs/pdf.worker.min.mjs", "pdfjs/LICENSE", "viewer.mjs"):
        asset = reverse("takeoff_asset", args=[name])
        assert asset in html or asset in (config["pdfjs"], config["worker"])
        answer = client.get(asset)
        assert answer.status_code == 200, name
        assert answer["Content-Type"] == ASSETS[name]
        body = b"".join(answer.streaming_content)  # type: ignore[attr-defined]
        assert body
        if name == "pdfjs/LICENSE":
            assert b"Apache License" in body
    assert client.get(reverse("takeoff_asset", args=["../measure.py"])).status_code == 404
    assert client.get(reverse("takeoff_asset", args=["pdfjs/pdf.mjs"])).status_code == 404
    signed_out = Client().get(reverse("takeoff_asset", args=["viewer.mjs"]))
    assert signed_out.status_code == 302 and "/accounts/login/" in signed_out["Location"]
    # The PDF itself goes through the checked B13b download the page names.
    assert client.get(config["pdf"]).status_code == 200


@pytest.mark.django_db
def test_page_saves_through_its_endpoint_and_lists_them(team: Team) -> None:  # noqa: F811
    sheet = _sheet(team)
    _package(team, sheet, "MECH", "SAMPLE mechanical")
    client = _page(team, sheet)
    config = _config(client.get(_url(sheet)).content.decode())
    assert config["measurements"] == []
    assert config["scale"] == {"per_point": config["scale"]["per_point"], "unit": "LF"}
    endpoint = config["measurements_url"]
    bodies = [
        {"tool": "Count", "geometry": {"marks": [[10, 10], [40, 10]]}, "tag": "V1",
         "description": "SAMPLE valve"},
        {"tool": "Length", "geometry": {"points": [[0, 0], [180, 0]]}},
        {"tool": "Area", "geometry": {"outline": SQUARE, "deductions": [OPENING]}},
    ]  # fmt: skip
    for body in bodies:
        body["package"] = "MECH"
        body["confidence"] = "Medium"
        saved = client.post(endpoint, json.dumps(body), content_type="application/json")
        assert saved.status_code == 201, saved.content
    html = client.get(_url(sheet)).content.decode()
    listed = _config(html)["measurements"]
    assert [m["tool"] for m in listed] == ["Count", "Length", "Area"]
    assert listed[0]["geometry"] == {"marks": [["10", "10"], ["40", "10"]]}
    assert listed[0]["tag"] == "V1"
    assert listed[1]["quantity"]["value"].startswith("10")  # 180 pt at 1/4" = 1'-0" is 10 LF
    assert listed[2]["geometry"]["deductions"] == [[[str(x), str(y)] for x, y in OPENING]]
    assert listed[2]["quantity"]["value"].startswith("75")  # 100 SF gross − 25 SF opening
    for m in listed:
        assert f'data-item="{m["item_id"]}"' in html
    assert Measurement.objects.filter(sheet=sheet).count() == 3


@pytest.mark.django_db
def test_package_list_starts_blank_unless_one(team: Team) -> None:  # noqa: F811
    sheet = _sheet(team)
    client = _page(team, sheet)
    assert _options(client.get(_url(sheet)).content.decode()) == [("", False)]
    _package(team, sheet, "MECH", "SAMPLE mechanical")
    html = client.get(_url(sheet)).content.decode()
    assert CHOOSE in html
    assert _options(html) == [("", False), ("MECH", True)]  # one package: chosen
    _package(team, sheet, "PLMB", "SAMPLE plumbing")
    assert _options(client.get(_url(sheet)).content.decode()) == [
        ("", False), ("MECH", False), ("PLMB", False)
    ]  # fmt: skip


@pytest.mark.django_db
def test_scaled_tools_locked_on_failed_or_nts(team: Team) -> None:  # noqa: F811
    open_sheet = _sheet(team)
    failed = _register(team, PLAN)
    record_scale_check(failed, FAILING, team.manager)
    nts = _register(team, DETAIL)
    assert nts.not_to_scale
    client = _page(team, open_sheet)
    html = client.get(_url(open_sheet)).content.decode()
    for tool in ("Count", "Length", "Area", "Volume"):
        assert "disabled" not in _tool_button(html, tool)
    for sheet, why in ((failed, "the scale check failed"), (nts, "not to scale")):
        html = client.get(_url(sheet)).content.decode()
        assert "disabled" not in _tool_button(html, "Count")
        for tool in ("Length", "Area", "Volume"):
            assert "disabled" in _tool_button(html, tool), (sheet, tool)
            assert f"locked: {why}" in html
        config = _config(html)
        assert config["locked_because"].startswith(why)
        assert config["scale"] == {"per_point": "", "unit": ""}
