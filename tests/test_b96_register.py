"""B96: the Sheet Register page and the viewer's scale check (design 8.1 steps 3 and 4, 8.3).

Before B96 no page registered drawings or recorded a scale check, so Length, Area and Volume
stayed locked everywhere. SAMPLE drawings are made by WeasyPrint (B34 helpers); nothing is
real bid data.
"""

import json
from decimal import Decimal
from pathlib import Path

import pytest
from django.conf import settings
from django.urls import reverse
from test_b17b_wizard import _client
from test_b18a_steps import Team, _bid
from test_b34_takeoff import DETAIL, _pdf, _stored, team  # noqa: F401
from test_b51c_pages import _refused_to_others

from app.estimating.models import Bid
from app.rules.contracts import Marker
from app.rules.tracked import Tracked
from app.takeoff import intake, register
from app.takeoff.models import Sheet
from app.takeoff.registerpages import unregistered

PLAN = 'FIRST FLOOR PLAN SCALE: 1/4" = 1\'-0"'


def _bid_with_drawing(people: Team, pages: list[str]) -> tuple[Bid, int]:
    bid = _bid(people, "SAMPLE-B96")
    root = Path(settings.BIDSUITE_FILES_ROOT)
    row = _stored(bid, "SAMPLE_Mech_Plans.pdf", _pdf(pages), people, root)
    return bid, row.file_id


@pytest.mark.django_db
def test_register_page_adds_edits_and_revises(team: Team) -> None:  # noqa: F811
    bid, file_id = _bid_with_drawing(team, [PLAN, DETAIL])
    url = reverse("takeoff_register", args=[bid.bid_id])
    client = _client(team.estimator, team.estimator_secret)
    page = client.get(url).content.decode()
    assert "SAMPLE_Mech_Plans.pdf" in page and 'id="main-action"' in page
    # the takeoff page links to the register
    takeoff = client.get(reverse("takeoff_page", args=[bid.bid_id])).content.decode()
    assert 'id="register-link"' in takeoff and url in takeoff
    # Add: one sheet per page; the file leaves the "not on the register" list
    added = client.post(url, {"action": "add", "file": str(file_id)})
    assert added.status_code == 302 and "2+sheet" in added["Location"]
    sheets = list(Sheet.objects.filter(bid=bid).order_by("page"))
    assert [s.page for s in sheets] == [1, 2] and not unregistered(bid).exists()
    again = client.post(url, {"action": "add", "file": str(file_id)})
    assert again.status_code == 400 and "not on the register yet" in again.content.decode()
    # Edit: fields saved; a bad date is refused beside the sheet; blank date is Unknown
    plan = sheets[0]
    fields = {"action": "edit", "sheet": str(plan.pk), "sheet_number": "M-101", "revision": "0",
              "title": "SAMPLE First Floor Plan", "discipline": "Mechanical"}  # fmt: skip
    bad = client.post(url, {**fields, "sheet_date": "12/01/2026"})
    assert bad.status_code == 400 and "YYYY-MM-DD" in bad.content.decode()
    assert client.post(url, {**fields, "sheet_date": "2026-12-01"}).status_code == 302
    plan.refresh_from_db()
    assert (plan.sheet_number, plan.title, str(plan)) == (
        "M-101", "SAMPLE First Floor Plan", "M-101"
    )  # fmt: skip
    assert getattr(plan, "sheet_date").value.isoformat() == "2026-12-01"  # noqa: B009
    assert client.post(url, {**fields, "sheet_date": ""}).status_code == 302
    plan.refresh_from_db()
    assert getattr(plan, "sheet_date").marker is Marker.UNKNOWN  # noqa: B009
    # Revision: the detail sheet replaces the plan and the plan leaves the register
    no_tag = client.post(url, {"action": "revision", "sheet": str(sheets[1].pk),
                               "replaces": str(plan.pk), "revision_tag": ""})  # fmt: skip
    assert no_tag.status_code == 400 and "revision tag" in no_tag.content.decode()
    revised = client.post(url, {"action": "revision", "sheet": str(sheets[1].pk),
                                "replaces": str(plan.pk), "revision_tag": "1"})  # fmt: skip
    assert revised.status_code == 302
    plan.refresh_from_db()
    assert plan.replaced_by_id == sheets[1].pk
    assert f'id="sheet-{plan.pk}"' not in client.get(url).content.decode()
    # unknown actions and other bids' sheets are refused
    assert client.post(url, {"action": "nope", "sheet": str(sheets[1].pk)}).status_code == 400
    assert client.post(url, {"action": "edit", "sheet": "999999"}).status_code == 400
    _refused_to_others(team, url, {"action": "add", "file": str(file_id)})


@pytest.mark.django_db
def test_viewer_scale_check_opens_the_scaled_tools(team: Team) -> None:  # noqa: F811
    bid, file_id = _bid_with_drawing(team, [PLAN])
    client = _client(team.estimator, team.estimator_secret)
    url = reverse("takeoff_register", args=[bid.bid_id])
    client.post(url, {"action": "add", "file": str(file_id)})
    sheet = Sheet.objects.get(bid=bid)
    assert register.lock_reason(sheet) != ""
    check = reverse("takeoff_scale_check", args=[bid.bid_id, sheet.pk])
    viewer = client.get(reverse("takeoff_sheet_viewer", args=[bid.bid_id, sheet.pk]))
    assert 'id="scale-check"' in viewer.content.decode() and check in viewer.content.decode()

    def post(body: object) -> tuple[int, dict[str, object]]:
        answer = client.post(check, json.dumps(body), content_type="application/json")
        return answer.status_code, answer.json()

    # 180 pt at 1/4" = 1'-0" is 10'-0"; 200 pt is 11'-1 1/3", outside the 2 % tolerance
    good = {"first": [100, 100], "second": [280, 100],
            "stated_scale": '1/4" = 1\'-0"', "written_value": "10'-0\""}  # fmt: skip
    status, body = post(good)
    assert status == 400 and "intake" in str(body["error"])  # no intake yet
    intake.open_intake(bid, units="Imperial", by=team.manager)
    status, body = post(good)
    assert status == 400 and "tolerance" in str(body["error"])  # tolerance Unknown
    tol = Tracked(Decimal("0.02"), Marker.NONE, source_ref="SAMPLE intake")
    intake.change_intake(bid, tolerance=tol, by=team.manager)
    status, body = post({**good, "second": [300, 100]})
    assert status == 201 and body["result"] == "Fail" and body["scaled_tools_open"] is False
    for bad in ({**good, "first": [1]}, {**good, "second": ["x", 1]}, [1, 2]):
        status, body = post(bad)
        assert status == 400 and body["error"]
    status, body = post(good)
    assert status == 201 and body == {
        "result": "Pass", "scaled_tools_open": True, "locked_because": ""
    }  # fmt: skip
    assert register.lock_reason(sheet) == ""
    outsider = _client(team.outsider, team.outsider_secret)
    refused = outsider.post(check, json.dumps(good), content_type="application/json")
    assert refused.status_code == 403
