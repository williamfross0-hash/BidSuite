"""B163: the items fixed before merging (BS-063 to BS-070, BS-081, BS-090). SAMPLE data only."""

from typing import Any

import pytest
from django.core.management import CommandError
from django.test import Client
from django.urls import reverse
from test_b13a_upload import _client as _uploader
from test_b13a_upload import _post
from test_b13a_upload import bid as bid
from test_b13a_upload import clamd as clamd
from test_b17b_wizard import BASICS, People, _client
from test_b17b_wizard import people as people
from test_b18a_steps import Team, _bid
from test_b34_takeoff import team as team
from test_b69b2_ai_eval import FakeClient, _eval
from test_b69b2_ai_eval import kit as kit
from test_b109b_line_page import _measured

from app.ai import dataapproval, tasks
from app.ai.gateway import Gateway
from app.core.access import DbRoleTable
from app.core.models import BidFile, User
from app.estimating.evaluation import _shown_total
from app.estimating.models import BidTeamMember
from app.rules.tracked import total
from app.takeoff import qa, takeoffpage

pytestmark = pytest.mark.django_db


@pytest.mark.parametrize(
    ("name", "data", "why"),
    [
        ("SAMPLE.pdf", b"", b"the file is empty"),
        ("SAMPLE.exe", b"SAMPLE", b"a program, not a document"),
        ("SAMPLE renamed.pdf", b"MZ SAMPLE", b"a program, not a document"),
    ],
)
def test_b163_empty_files_and_programs_are_refused(
    bid: User, clamd: Any, name: str, data: bytes, why: bytes
) -> None:
    response = _post(_uploader(bid), name, data)
    assert response.status_code == 400 and why in response.content
    assert not BidFile.objects.exists()


def test_b163_a_due_date_in_the_past_needs_a_tick(people: People) -> None:
    client = _client(people.estimator, people.estimator_secret)
    url = reverse("bid_start_screen", args=["basics"])
    past = BASICS | {"due_date": "2020-01-02"}
    client.post(reverse("bid_new"), {"kind": "bid"})
    refused = client.post(url, past)
    page = refused.content.decode()
    assert "already passed" in page and 'type="checkbox" name="past_due_ok"' in page
    assert client.post(url, past | {"past_due_ok": "on"}).status_code == 302
    clean = client.get(url).content.decode()
    assert "Start this bid anyway" not in client.post(url, BASICS).content.decode()
    assert "past_due_ok" in clean


def test_b163_no_indirect_rows_is_not_a_missing_price() -> None:
    assert _shown_total("Indirects (T6)", total([])) == "0.00 – none entered"
    assert "Unknown" in _shown_total("Direct cost (T5)", total([]))


def test_b163_no_lines_is_never_ready_and_lines_are_read_once(
    team: Team, django_assert_max_num_queries: Any
) -> None:
    line = _measured(team)
    assert qa.NO_LINES not in qa.run(line.bid).blockers
    empty = _bid(team, "SAMPLE-B163-EMPTY")
    report = qa.run(empty)
    assert not report.ready and qa.NO_LINES in report.blockers
    assert qa._RUN_LINES.get() is None  # nothing is kept after a run


def test_b163_the_takeoff_list_comes_in_pages(team: Team, monkeypatch: Any) -> None:
    line = _measured(team)
    monkeypatch.setattr(takeoffpage, "PAGE_LINES", 1)
    client = _client(team.estimator, team.estimator_secret)
    url = reverse("takeoff_page", args=[line.bid.bid_id])
    page = client.get(url).content.decode()
    assert f'data-item="{line.item_id}"' in page and "1 of 1 line" in page
    assert 'id="line-pages"' not in page
    assert "1 of 1 line" in client.get(url, {"package": line.package}).content.decode()


def test_b163_plain_error_pages() -> None:
    from django.template.loader import render_to_string

    assert "try again" in render_to_string("500.html")
    page = Client().get("/no-such-page/")
    assert page.status_code in (302, 404)


def test_b163_the_ai_kit_says_who_must_approve(team: Team, kit: FakeClient) -> None:
    """BS-090: with the real data gate the kit stops before any call, and the Compliance
    Officer can open the kit's bid, tick, approve and so unlock it."""
    conn = _connector_row()
    client: Any = kit
    tasks.set_gateway_factory(
        lambda: Gateway(
            clients={conn.service: client},
            templates={},
            authority=DbRoleTable(),
            timeout_s=30,
            gate=dataapproval.DbDataGate(),
        )  # fmt: skip
    )
    with pytest.raises(CommandError, match="A Compliance Officer first opens /bids/"):
        _eval("--only", "S01", user=team.admin.username)
    assert not kit.calls
    member = BidTeamMember.objects.get(user=team.compliance)
    officer, its_bid = team.compliance, member.bid
    dataapproval.choose_connector(officer, its_bid, conn)
    needed = {s.value for s in dataapproval.missing_statements(its_bid)}
    dataapproval.save_ticks(officer, its_bid, needed)
    dataapproval.approve(officer, its_bid)
    from app.ai import evalkit

    assert evalkit.approval_needed(its_bid, conn.as_connector(), team.admin) == ""


def _connector_row() -> Any:
    from app.ai.models import AiConnector

    return AiConnector.objects.get(name="SAMPLE connector")
