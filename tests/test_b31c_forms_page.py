"""B31c: the bid's Forms page (design 7.10 form fill review, 11.2a; AT-F1 stays in B31b).

SAMPLE data only: B18a's SAMPLE team and bids, the shipped blank forms, a SAMPLE SF 30.
"""

from datetime import date
from decimal import Decimal

import pytest
from test_b17b_wizard import _client
from test_b18a_steps import Team, _bid
from test_b30c_est_tasks import _approve_price
from test_b31a_forms import _federal, _sf30, _stored
from test_b31a_forms import team as team  # noqa: F401 (fixture)

from app.core.models import BidFile
from app.estimating import steps
from app.estimating.models import ChangeTrigger
from app.forms.contracts import FormRefused
from app.forms.fills import store_fill
from app.forms.models import AmendmentAck, FormFill, OfferData
from app.forms.register import seed_forms
from app.rules.contracts import Marker
from app.rules.tracked import Tracked, TrackedDate

pytestmark = pytest.mark.django_db


def _url(bid: object) -> str:
    return f"/bids/{getattr(bid, 'bid_id')}/forms/"  # noqa: B009


def test_b31c_offer_data_saved_from_the_page(team: Team) -> None:
    bid = _federal(team, "SAMPLE-B31C-001")
    client = _client(team.estimator, team.estimator_secret)
    page = client.post(
        _url(bid),
        {
            "action": "offer",
            "acceptance_days": "60",
            "offer_date": "2026-12-15",
            "signer_title": "SAMPLE President",
        },
    )
    assert page.status_code == 200 and 'id="done"' in page.content.decode()
    row = OfferData.objects.get(bid=bid)
    days: Tracked = getattr(row, "acceptance_days")  # noqa: B009
    offered: TrackedDate = getattr(row, "offer_date")  # noqa: B009
    assert days.value == Decimal(60) and row.signer_title == "SAMPLE President"
    assert offered.value == date(2026, 12, 15)
    client.post(_url(bid), {"action": "offer", "acceptance_days": "", "offer_date": ""})
    row.refresh_from_db()
    days, offered = getattr(row, "acceptance_days"), getattr(row, "offer_date")  # noqa: B009
    assert days.marker is Marker.UNKNOWN and offered.marker is Marker.UNKNOWN
    for bad in (
        {"acceptance_days": "sixty"},
        {"acceptance_days": "60.5"},
        {"offer_date": "12/15/2026"},
    ):
        refused = client.post(_url(bid), {"action": "offer", **bad})
        assert refused.status_code == 400 and 'id="errors"' in refused.content.decode()


def test_b31c_sf30_import_and_hand_acknowledgment(team: Team) -> None:
    bid = _federal(team, "SAMPLE-B31C-002")
    sf30 = _stored(bid, "SAMPLE-SF30-0001.pdf", _sf30("SAMPLE-0001", "11/30/2026"), team.estimator)
    client = _client(team.estimator, team.estimator_secret)
    page = client.post(_url(bid), {"action": "import", "file_id": str(sf30.file_id)})
    assert page.status_code == 200 and "SAMPLE-0001" in page.content.decode()
    ack = AmendmentAck.objects.get(bid=bid)
    assert ack.amendment_no == "SAMPLE-0001" and ack.sf30_file_id == str(sf30.file_id)
    again = client.post(_url(bid), {"action": "import", "file_id": str(sf30.file_id)})
    assert again.status_code == 400 and "already acknowledged" in again.content.decode()

    hand = steps.record_change(
        bid.bid_id,
        ChangeTrigger.ADDENDUM.value,
        by=str(team.estimator.pk),
        detail="SAMPLE addendum 2",
    )
    assert "SAMPLE addendum 2" in client.get(_url(bid)).content.decode()
    page = client.post(
        _url(bid),
        {
            "action": "acknowledge",
            "change_id": str(hand.change_id),
            "amendment_no": "SAMPLE-0002",
            "amendment_date": "",
        },
    )
    assert page.status_code == 200
    row = AmendmentAck.objects.get(change=hand)
    on: TrackedDate = getattr(row, "amendment_date")  # noqa: B009
    assert row.amendment_no == "SAMPLE-0002" and on.marker is Marker.UNKNOWN
    refused = client.post(
        _url(bid),
        {"action": "acknowledge", "change_id": str(hand.change_id), "amendment_no": "SAMPLE-0003"},
    )
    assert refused.status_code == 400


def test_b31c_each_fill_stored_as_a_bid_file_with_its_blank_list(team: Team) -> None:
    seed_forms()
    bid = _federal(team, "SAMPLE-B31C-003")
    sf30 = _stored(bid, "SAMPLE-SF30-0001.pdf", _sf30("SAMPLE-0001", "11/30/2026"), team.estimator)
    client = _client(team.estimator, team.estimator_secret)
    client.post(_url(bid), {"action": "import", "file_id": str(sf30.file_id)})
    client.post(
        _url(bid),
        {
            "action": "offer",
            "acceptance_days": "60",
            "offer_date": "2026-12-15",
            "signer_title": "SAMPLE President",
        },
    )
    _approve_price(bid, team)  # after the SF 30 import (record_change clears it)
    ack = AmendmentAck.objects.get(bid=bid)
    for post in ({"form": "FL-010"}, {"form": "FL-002"}, {"form": "FL-008", "ack": ack.change_id}):
        page = client.post(_url(bid), {"action": "fill", **post})
        assert page.status_code == 200, page.content.decode()
    fills = {f.form_id: f for f in FormFill.objects.filter(bid=bid)}
    assert set(fills) == {"FL-010", "FL-002", "FL-008"}
    names = {f.form_id: f.file.name for f in fills.values()}
    assert names["FL-010"].endswith("SAMPLE-B31C-003 filled.pdf")
    assert "SAMPLE-0001" in names["FL-008"]
    body = client.get(_url(bid)).content.decode()
    for fill in fills.values():
        assert fill.blanks and fill.file.categories is not None
        section = body[body.index(f'id="fill-{fill.fill_id}"') :]
        link = section.index(f"/bids/{bid.bid_id}/files/{fill.file_id}/")
        assert section.index(fill.blanks[0]["bid_field"]) < link  # listed before the download
        download = client.get(f"/bids/{bid.bid_id}/files/{fill.file_id}/")
        assert download.status_code == 200
        assert b"".join(download.streaming_content).startswith(b"%PDF")  # type: ignore[attr-defined]
    # A refill is the next revision of the same name; the earlier file is kept, superseded.
    client.post(_url(bid), {"action": "fill", "form": "FL-010"})
    files = BidFile.objects.filter(bid_ref=str(bid.bid_id), name=names["FL-010"])
    assert sorted((f.revision, f.superseded) for f in files) == [(1, True), (2, False)]
    assert f"{names['FL-010']}</a> <small>revision 2" in client.get(_url(bid)).content.decode()


def test_b31c_refusals_are_shown_as_messages(team: Team) -> None:
    seed_forms()
    bid = _federal(team, "SAMPLE-B31C-004")
    client = _client(team.estimator, team.estimator_secret)
    page = client.post(_url(bid), {"action": "fill", "form": "FL-010"})
    assert page.status_code == 400 and "price is not approved" in page.content.decode()
    assert client.post(_url(bid), {"action": "fill", "form": "FL-008"}).status_code == 400
    assert client.post(_url(bid), {"action": "fill", "form": "SAMPLE"}).status_code == 400
    assert client.post(_url(bid), {"action": "SAMPLE"}).status_code == 400
    assert not FormFill.objects.filter(bid=bid).exists()

    commercial = _bid(team, "SAMPLE-B31C-005")
    body = client.get(_url(commercial)).content.decode()
    assert 'id="not-applicable"' in body and 'id="fill-FL-010"' not in body
    refused = client.post(_url(commercial), {"action": "fill", "form": "FL-002"})
    assert refused.status_code == 400 and "Federal and Defense" in refused.content.decode()
    with pytest.raises(FormRefused, match="bid team"):
        store_fill(bid, "FL-002", by=team.outsider)


def test_b31c_signed_out_and_non_team_refused(team: Team) -> None:
    from django.test import Client

    bid = _federal(team, "SAMPLE-B31C-006")
    signed_out = Client().get(_url(bid))
    assert signed_out.status_code == 302 and "login" in signed_out["Location"]
    outsider = _client(team.outsider, team.outsider_secret)
    assert outsider.get(_url(bid)).status_code == 403
    assert outsider.post(_url(bid), {"action": "offer", "acceptance_days": "60"}).status_code == 403
    assert not OfferData.objects.filter(bid=bid).exists()
    bid_page = _client(team.estimator, team.estimator_secret).get(f"/bids/{bid.bid_id}/")
    assert _url(bid) in bid_page.content.decode()  # the bid page links the Forms page
