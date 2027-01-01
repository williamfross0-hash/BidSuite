"""T16f (design 8.9.5): what other people save on an open sheet, and sheets assigned to
people. SAMPLE drawings only."""

import time
from pathlib import Path
from typing import Any

import pytest
from django.conf import settings
from django.test import Client
from django.urls import reverse
from test_b17b_wizard import _client
from test_b18a_steps import Team, _bid
from test_b34_takeoff import _stored
from test_b34_takeoff import team as team
from test_b35b_viewer import _config, _url
from test_t16e_replace_set import OLD

from app.takeoff import aids, liveview, markups
from app.takeoff.measuredline import save_measured_line
from app.takeoff.models import Sheet
from app.takeoff.register import register_file


def _sheets(team: Team, number: str) -> list[Sheet]:
    bid = _bid(team, number)
    row = _stored(bid, "SAMPLE_set.pdf", OLD, team, Path(settings.BIDSUITE_FILES_ROOT))
    return register_file(bid, row, team.manager)


def _count(sheet: Sheet, by: Any, **more: Any) -> str:
    row, _line = save_measured_line(
        sheet, tool="Count", geometry={"marks": [["100", "100"], ["200", "200"]]},
        package="HVAC", description="SAMPLE <b>diffuser</b>", confidence="High", by=by, **more,
    )  # fmt: skip
    return row.item_id


def _ask(client: Client, sheet: Sheet, version: str = "") -> Any:
    url = reverse("takeoff_sheet_live", args=[sheet.bid_id, sheet.pk])
    return client.get(url, {"version": version})


@pytest.mark.django_db
def test_t16f_another_persons_lines_arrive_and_nothing_else_is_sent(team: Team) -> None:
    sheet = _sheets(team, "SAMPLE-T16F")[0]
    client = _client(team.estimator, team.estimator_secret)
    version = _config(client.get(_url(sheet)).content.decode())["version"]
    assert _ask(client, sheet, version).json() == {"version": version}  # nothing new

    item = _count(sheet, team.manager)
    got = _ask(client, sheet, version).json()
    assert got["version"] != version
    assert [m["item_id"] for m in got["measurements"]] == [item]
    assert got["others"]["made"] == {item: liveview.person_name(team.manager)}
    assert f'data-item="{item}"' in got["rows"]["line"] and "Highlight" in got["rows"]["line"]
    assert "&lt;b&gt;diffuser" in got["rows"]["taken"]  # escaped by the template
    assert "<b>" not in got["rows"]["line"] + got["rows"]["taken"]
    assert _ask(client, sheet, got["version"]).json() == {"version": got["version"]}

    mine = _count(sheet, team.estimator)
    after = _ask(client, sheet, got["version"]).json()
    assert mine not in after["others"]["made"] and item in after["others"]["made"]

    newer = _count(sheet, team.manager, replaces=item)
    swapped = _ask(client, sheet, after["version"]).json()
    assert {m["item_id"] for m in swapped["measurements"]} == {mine, newer}
    assert item in swapped["others"]["gone"]

    note = markups.add(
        sheet, kind="Note", geometry={"points": [["50", "50"]]}, text="SAMPLE", by=team.manager
    )
    marked = _ask(client, sheet, swapped["version"]).json()
    assert str(note.pk) in marked["others"]["markups"]
    markups.remove(sheet, note.pk, team.manager)
    gone = _ask(client, sheet, marked["version"]).json()
    assert gone["version"] != marked["version"] and gone["markups"] == []


@pytest.mark.django_db
def test_t16f_asking_does_not_keep_a_session_open(team: Team) -> None:
    """11.1: the page asks by itself, so the idle time must run on."""
    sheet = _sheets(team, "SAMPLE-T16F2")[0]
    client = _client(team.estimator, team.estimator_secret)
    client.get(_url(sheet))
    session = client.session
    seen = int(time.time()) - 300
    session["bidsuite_last_seen"] = seen
    session.save()
    version = ""
    for _ in range(3):
        answer = _ask(client, sheet, version)
        assert answer.status_code == 200
        version = answer.json()["version"]
        assert client.session["bidsuite_last_seen"] == seen
    session["bidsuite_last_seen"] = (
        int(time.time()) - settings.BIDSUITE_SIGNIN.idle_minutes * 60 - 5
    )
    session.save()
    ended = _ask(client, sheet, version)
    assert ended.status_code == 302 and "login" in ended["Location"]
    assert _ask(client, sheet, version).status_code in (302, 403)  # signed out for good


@pytest.mark.django_db
def test_t16f_only_the_bid_team_may_ask(team: Team) -> None:
    sheet = _sheets(team, "SAMPLE-T16F3")[0]
    assert _ask(_client(team.outsider, team.outsider_secret), sheet).status_code in (403, 404)
    assert _ask(Client(), sheet).status_code in (302, 403)


@pytest.mark.django_db
def test_t16f_sheets_are_assigned_to_people(team: Team) -> None:
    sheets = _sheets(team, "SAMPLE-T16F4")
    client = _client(team.estimator, team.estimator_secret)
    url = reverse("takeoff_register", args=[sheets[0].bid_id])
    two = [str(s.pk) for s in sheets[:2]]
    form = {"action": "assign", "person": str(team.estimator.pk), "sheets": two}
    assert client.post(url, form).status_code == 302
    page = client.get(url).content.decode()
    name = liveview.person_name(team.estimator)
    assert f"{name} 2 · Nobody 2" in page and page.count(f"assigned to {name}") == 2
    takeoff = client.get(reverse("takeoff_page", args=[sheets[0].bid_id])).content.decode()
    assert takeoff.count("<strong>yours</strong>") == 2
    assert f"Assigned to: <strong>{name}</strong>" in client.get(_url(sheets[0])).content.decode()

    for bad in (
        form | {"person": str(team.outsider.pk)},
        form | {"person": ""},
        form | {"sheets": []},
        form | {"sheets": ["999999"]},
    ):
        assert client.post(url, bad).status_code == 400
    # It locks nobody out, and the revision of a sheet stays with the same person.
    assert _count(sheets[0], team.manager)
    aids.mark_revision(sheets[0], sheets[2], "1", by=team.manager)
    sheets[2].refresh_from_db()
    assert sheets[2].assigned_to == team.estimator
    replaced = _ask(client, sheets[0]).json()["replaced"]
    assert replaced["url"] == _url(sheets[2])
    assert client.post(url, form | {"person": "nobody", "sheets": two[1:]}).status_code == 302
    sheets[1].refresh_from_db()
    assert sheets[1].assigned_to is None
