"""B109c: the text-layer tag count page (design 8.3a; AT-T22 page; Linux takeoff port).

Done when: the bid team searches a tag on the sheet page, ticks one match and leaves out the
note mention, and saving gives one Count measurement with the tag and its Takeoff Detail line
(test_tag_count_page_search_decide_apply); saving is refused while a match is pending or with
a bad confidence, and others cannot open the page (test_tag_count_page_refusals).
SAMPLE drawings only; nothing is real bid data.
"""

import pytest
from django.urls import reverse
from test_b17b_wizard import _client
from test_b18a_steps import Team
from test_b34_takeoff import team  # noqa: F401
from test_b35a_measure import PLAN, _sheet
from test_b35b_viewer import _package, _url
from test_b68b_checks import TAGGED

from app.takeoff.models import DetailLine, Sheet, TagMatch, TagSearch


def _page(sheet: Sheet) -> str:
    return reverse("takeoff_tag_count", args=[sheet.bid.bid_id, sheet.pk])


@pytest.mark.django_db
def test_tag_count_page_search_decide_apply(team: Team) -> None:  # noqa: F811
    sheet = _sheet(team, f"{PLAN}\n{TAGGED}")
    _package(team, sheet, "MECH", "SAMPLE mechanical")
    client = _client(team.estimator, team.estimator_secret)
    viewer = client.get(_url(sheet)).content.decode()
    assert f'href="{_page(sheet)}" id="tag-count-link"' in viewer
    found = client.post(_page(sheet), {"action": "search", "tag": "V1"})
    assert found.status_code == 302 and "2+match" in found["Location"]
    search = TagSearch.objects.get(sheet=sheet)
    first, second = search.matches.order_by("row_no")
    page = client.get(found["Location"]).content.decode()
    assert page.count('name="accept" value="yes"') == 2 and "SAMPLE BALL VALVE" in page
    for match, accept in ((first, "yes"), (second, "no")):
        done = client.post(_page(sheet), {"action": "decide", "match": match.pk, "accept": accept})
        assert done.status_code == 302
    saved = client.post(_page(sheet), {"action": "apply", "search": search.pk, "package": "MECH",
                                       "description": "SAMPLE ball valve",
                                       "confidence": "High"})  # fmt: skip
    assert saved.status_code == 302, saved.content.decode()[:400]
    search.refresh_from_db()
    m = search.measurement
    assert m is not None and m.tag == "V1" and len(m.geometry["marks"]) == 1
    line = DetailLine.objects.get(measurement=m)
    assert (line.item_id, line.method, line.confidence) == (m.item_id, "Counted", "High")
    page = client.get(_page(sheet)).content.decode()
    assert f"Counted as {m.item_id}" in page and 'class="apply"' not in page
    again = client.post(_page(sheet), {"action": "apply", "search": search.pk, "package": "MECH",
                                       "description": "SAMPLE", "confidence": "High"})  # fmt: skip
    assert again.status_code == 400 and "already applied" in again.content.decode()


@pytest.mark.django_db
def test_tag_count_page_refusals(team: Team) -> None:  # noqa: F811
    sheet = _sheet(team, f"{PLAN}\n{TAGGED}")
    _package(team, sheet, "MECH", "SAMPLE mechanical")
    client = _client(team.estimator, team.estimator_secret)
    client.post(_page(sheet), {"action": "search", "tag": "V1"})
    search = TagSearch.objects.get(sheet=sheet)
    body = {"action": "apply", "search": search.pk, "package": "MECH",
            "description": "SAMPLE", "confidence": "High"}  # fmt: skip
    pending = client.post(_page(sheet), body)
    assert pending.status_code == 400 and "decide every match" in pending.content.decode()
    bad = client.post(_page(sheet), {**body, "confidence": "Sure"})
    assert bad.status_code == 400 and "confidence must be" in bad.content.decode()
    blank = client.post(_page(sheet), {"action": "search", "tag": " "})
    assert blank.status_code == 400 and "give the tag" in blank.content.decode()
    wrong = client.post(_page(sheet), {"action": "decide", "match": "0", "accept": "yes"})
    assert wrong.status_code == 400
    assert TagMatch.objects.filter(search=search, decision="Pending").count() == 2
    assert search.measurement_id is None and not DetailLine.objects.filter(bid=sheet.bid).exists()
    outsider = _client(team.outsider, team.outsider_secret)
    assert outsider.get(_page(sheet)).status_code == 403
