"""B135: the takeoff lines work like the other grids (bsbugs BS-UI-1, BS-016, BS-022; design
8.2, 8.7, 11.2a). SAMPLE data only."""

import re

import pytest
from django.urls import reverse
from test_b17b_wizard import _client
from test_b18a_steps import Team
from test_b34_takeoff import team as team
from test_b109b_line_page import _measured

from app.takeoff import qa, takeoffpage
from app.takeoff.lineedit import mark_superseded

pytestmark = pytest.mark.django_db


def test_b135_every_line_opens_in_the_panel(team: Team) -> None:
    """Before, only a line typed by hand had a link, though every line can be changed (B109b)."""
    line = _measured(team)
    client = _client(team.estimator, team.estimator_secret)
    url = reverse("takeoff_page", args=[line.bid.bid_id])
    page = client.get(url).content.decode()
    row = page.split(f'<tr data-item="{line.item_id}">')[1].split("</tr>")[0]
    edit = reverse("takeoff_line", args=[line.bid.bid_id, line.item_id])
    item = reverse("bid_item", args=[line.bid.bid_id, line.item_id])
    assert f'<a href="{edit}" data-panel' in row and f'<a href="{item}">{line.item_id}</a>' in row
    assert '<dialog id="row-panel"' in page and "'line-form'" in page
    assert "Nothing is saved until you press a button" in page  # the line page keeps no draft
    # what the panel relies on: the line page's forms, and where a save leads
    form = client.get(edit).content.decode()
    assert all(f'id="{i}"' in form for i in ("line-form", "typical-form", "supersede-form"))
    data = {"description": "SAMPLE pipe", "confidence": "High"}
    assert client.post(edit, data)["Location"].endswith("?saved=1")


def test_b135_saved_choices_are_shown(team: Team) -> None:
    """BS-016: the line form opens with what was saved."""
    line = _measured(team)
    edit = reverse("takeoff_line", args=[line.bid.bid_id, line.item_id])
    page = _client(team.estimator, team.estimator_secret).get(edit).content.decode()
    for name, value in (("package", line.package), ("method", line.method), ("unit", line.unit),
                        ("confidence", line.confidence)):  # fmt: skip
        select = re.search(rf'<select name="{name}".*?</select>', page, re.S)
        assert select is not None
        chosen = re.findall(r"<option[^>]* selected[^>]*>([^<]*)", select.group(0))
        assert len(chosen) == 1 and chosen[0].startswith(value), name


def test_b135_the_list_can_be_searched(team: Team) -> None:
    line = _measured(team)
    client = _client(team.estimator, team.estimator_secret)
    url = reverse("takeoff_page", args=[line.bid.bid_id])
    found = client.get(url, {"q": "sample PIPE", "package": line.package}).content.decode()
    assert f'data-item="{line.item_id}"' in found and "1 of 1 line" in found
    none = client.get(url, {"q": "nothing like it"}).content.decode()
    assert 'id="no-match"' in none and "Show all" in none and 'data-item="' not in none
    rows = takeoffpage.listed(line.bid.bid_id)
    assert takeoffpage.matching(rows, "", "NOPE") == []


def test_b135_long_lists_of_open_points_are_folded(team: Team) -> None:
    """BS-022: 99 checklist points stood in one paragraph."""
    line = _measured(team)
    report = qa.run(line.bid)
    long = [r for r in report.blocking if len(r.details) > 3]
    assert long  # the SAMPLE package has no checklist answer yet
    page = _client(team.estimator, team.estimator_secret).get(
        reverse("takeoff_page", args=[line.bid.bid_id])
    )
    html = page.content.decode()
    assert f"<summary>{len(long[0].details)} open points</summary>" in html
    assert "; Easy-to-miss" not in html


def test_b135_a_new_revision_counts_current_lines_only(team: Team) -> None:
    """BS-016: superseded lines were counted as lines to measure again."""
    from test_b35a_measure import _sheet

    line = _measured(team)
    old = line.sheet
    assert old is not None
    mark_superseded(line, reason="SAMPLE duplicate", by=team.estimator)
    new = _sheet(team)
    new.bid = old.bid
    new.save()
    answer = _client(team.estimator, team.estimator_secret).post(
        reverse("takeoff_register", args=[old.bid.bid_id]),
        {"action": "revision", "sheet": str(new.pk), "replaces": str(old.pk), "revision_tag": "1"},
        follow=True,
    )
    assert "0 line(s) moved" in answer.content.decode()
