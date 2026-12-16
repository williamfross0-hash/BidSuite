"""B82b1: practice bids, part 1 (design 11.2a "Practice bids", 6.3 bid.is_practice, 1A):
starting a practice bid from a SAMPLE bid, bid.is_practice never changed, and the PRACTICE
mark on pages and files. The refusals, the exclusions and AT-UI5 are B82b2.
SAMPLE accounts and bids only."""

import io

import pytest
from django.db import DatabaseError, transaction
from django.urls import reverse
from openpyxl import load_workbook
from test_b17b_wizard import _client
from test_b18a_steps import Team, _bid
from test_b18a_steps import team as team

from app.estimating import practice, rawdata
from app.estimating.contracts import BidType
from app.estimating.models import Bid, BidTeamMember
from app.rules.categories import InformationCategory

pytestmark = pytest.mark.django_db


def test_b82b1_start_a_practice_bid(team: Team) -> None:
    first = practice.start(team.estimator, "SAMPLE-1")
    assert first.is_practice and first.created_by == team.estimator
    assert first.bid_no == f"PRACTICE-{team.estimator.pk}-001"
    assert first.name.startswith("PRACTICE SAMPLE") and first.bid_type == BidType.COMMERCIAL
    assert set(BidTeamMember.objects.filter(bid=first).values_list("user", flat=True)) == {
        team.estimator.pk
    }  # the starter only: nobody else is on a practice bid
    federal = practice.start(team.estimator, "SAMPLE-3")
    assert federal.bid_no.endswith("-002") and federal.bid_type == BidType.FEDERAL
    assert [b.bid_no for b in practice.practice_bids(team.estimator)] == [
        federal.bid_no,
        first.bid_no,
    ]
    assert practice.practice_bids(team.reviewer) == []
    with pytest.raises(practice.PracticeRefused, match="not one of the SAMPLE bids"):
        practice.start(team.estimator, "WT-9")
    live = _bid(team, "SAMPLE-B82B1-LIVE")
    assert not live.is_practice


def test_b82b1_is_practice_never_changed(team: Team) -> None:
    """6.3: "set when a practice bid is created and never changed"."""
    bid = practice.start(team.estimator, "SAMPLE-2")
    live = _bid(team, "SAMPLE-B82B1-FIXED")
    for row, value in ((bid, False), (live, True)):
        with pytest.raises(DatabaseError), transaction.atomic():
            Bid.objects.filter(bid_id=row.bid_id).update(is_practice=value)
    bid.name = "PRACTICE SAMPLE renamed"
    bid.save()  # other columns still change
    assert Bid.objects.get(bid_id=bid.bid_id).is_practice


def test_b82b1_practice_page_and_page_banner(team: Team) -> None:
    client = _client(team.estimator, team.estimator_secret)
    page = client.get(reverse("practice_bids")).content.decode()
    assert 'id="empty"' in page and 'id="help"' in page
    assert all(s.name in page for s in practice.SAMPLES)
    assert client.post(reverse("practice_bids"), {"sample": "nope"}).status_code == 400
    started = client.post(reverse("practice_bids"), {"sample": "SAMPLE-1"})
    bid = Bid.objects.get(is_practice=True, created_by=team.estimator)
    assert started["Location"] == reverse("bid_page", args=[bid.bid_id])
    for name in ("bid_page", "bid_supplier_messages", "bid_reports"):
        body = client.get(reverse(name, args=[bid.bid_id])).content.decode()
        assert 'id="practice-banner"' in body, name
        assert body.index('id="practice-banner"') < body.index("<main"), name
    documents = client.get(f"/bids/{bid.bid_id}/documents/").content.decode()
    assert 'id="practice-banner"' in documents
    live = _bid(team, "SAMPLE-B82B1-PAGE")
    assert (
        'id="practice-banner"'
        not in client.get(reverse("bid_page", args=[live.bid_id])).content.decode()
    )
    home = client.get("/").content.decode()
    assert 'id="practice-link"' in home and 'class="practice-mark">PRACTICE' in home
    listing = client.get(reverse("practice_bids")).content.decode()
    assert f'id="practice-{bid.bid_no}"' in listing


def test_b82b1_practice_files_marked(team: Team) -> None:
    """Every generated file carries rawdata.banner(), which starts with PRACTICE."""
    bid = practice.start(team.estimator, "SAMPLE-1")
    assert rawdata.banner(bid) == "PRACTICE"
    wb = load_workbook(io.BytesIO(rawdata.export_raw_data(bid, team.estimator.username)))
    assert wb["Read Me"]["A2"].value == "Marking" and wb["Read Me"]["B2"].value == "PRACTICE"
    live = _bid(team, "SAMPLE-B82B1-FILE", categories=frozenset({InformationCategory.CUI}))
    assert rawdata.banner(live) == "CUI"  # live bids are unchanged
