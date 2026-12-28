"""B147: Medium findings of the validation harness (bsbugs BS-056, 057, 060, 061, 065, 069).
SAMPLE data only."""

import logging
import sys
from pathlib import Path

import pytest
from django.conf import settings
from django.urls import reverse
from test_b17b_wizard import BASICS, ROUTING, People, _client, _team
from test_b17b_wizard import people as people  # noqa: PLC0414
from test_b18a_steps import Team, _bid
from test_b21a_markups import _priced_bid
from test_b21a_markups import team as pricing_team  # noqa: F401, PLC0414
from test_b34_takeoff import _stored
from test_b34_takeoff import team as team  # noqa: PLC0414
from test_b59a_pricing_inputs import _joc_check, _payment

from app.config.logforward import ServerErrorFormatter
from app.estimating.bids import BID_NO_USED
from app.estimating.models import Bid
from app.estimating.wizard import SESSION_KEY
from app.takeoff.models import Sheet
from app.takeoff.register import RegisterRefused, register_file

pytestmark = pytest.mark.django_db


def _url(screen: str) -> str:
    return reverse("bid_start_screen", args=[screen])


def test_bs057_a_server_error_is_logged_with_its_type_and_place_but_no_message() -> None:
    logger = settings.LOGGING["loggers"]["django.request"]
    assert logger["handlers"] == ["server_errors"]
    try:
        raise ValueError("SAMPLE bid price 12345")
    except ValueError:
        record = logging.LogRecord(
            "django.request", logging.ERROR, __file__, 1, "Internal Server Error: %s",
            ("/bids/x/",), sys.exc_info(),
        )  # fmt: skip
    text = ServerErrorFormatter().format(record)
    assert "Internal Server Error: /bids/x/" in text and "ValueError" in text
    assert "test_b147" in text and "12345" not in text


def test_bs069_the_takeoff_grid_limit_allows_500_rows_of_24_fields() -> None:
    assert settings.DATA_UPLOAD_MAX_NUMBER_FIELDS > 500 * 24


def test_bs056_each_tab_keeps_its_own_answers_and_bs060_a_used_number_is_refused(
    people: People,
) -> None:
    client = _client(people.estimator, people.estimator_secret)

    def start(number: str) -> str:
        """Open a construction bid in a "tab"; returns the draft the basics form carries."""
        client.post(reverse("bid_new"), {"path": "construction"})
        draft = str(next(reversed(client.session[SESSION_KEY])))
        client.post(_url("basics"), BASICS | {"bid_no": number, "draft": draft})
        return draft

    tab_a, tab_b = start("SAMPLE-B147-A"), start("SAMPLE-B147-B")
    for draft in (tab_a, tab_b):
        client.post(_url("routing"), ROUTING | {"draft": draft})
        client.post(_url("categories"), {"categories": ["FCI"], "draft": draft})
    done = client.post(_url("team"), _team(people) | {"draft": tab_a})
    assert done.status_code == 302
    assert [b.bid_no for b in Bid.objects.all()] == ["SAMPLE-B147-A"]
    assert list(client.session[SESSION_KEY]) == [tab_b]

    client.post(reverse("bid_new"), {"path": "construction"})
    used = client.post(_url("basics"), BASICS | {"bid_no": " SAMPLE-B147-A "})
    assert used.status_code == 200 and BID_NO_USED in used.content.decode()


def test_bs065_a_damaged_pdf_is_refused_in_words(team: Team) -> None:
    bid = _bid(team, "SAMPLE-B147-PDF")
    row = _stored(bid, "SAMPLE_Damaged.pdf", b"%PDF-1.7 SAMPLE not a real file", team,
                  Path(settings.BIDSUITE_FILES_ROOT))  # fmt: skip
    with pytest.raises(RegisterRefused, match="cannot be read as a PDF"):
        register_file(bid, row, team.manager)
    assert not Sheet.objects.filter(bid=bid).exists()


def test_bs061_the_joc_check_is_chosen_from_a_list(pricing_team) -> None:  # type: ignore[no-untyped-def]  # noqa: F811
    bid = _priced_bid(pricing_team, "SAMPLE-B147-JOC")
    check_id = _joc_check(bid, pricing_team)
    _payment(bid, "JOC")
    client = _client(pricing_team.estimator, pricing_team.estimator_secret)
    page = client.get(reverse("bid_pricing_inputs", args=[bid.bid_id])).content.decode()
    assert f'<option value="{check_id}"' in page and "SAMPLE JOC book" in page
