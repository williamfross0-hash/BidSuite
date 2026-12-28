"""B164: what the live AI run of 2026-12-28 found (BS-094 to BS-096). SAMPLE data only."""

from typing import Any

import pytest
from django.urls import reverse
from test_b17b_wizard import _client
from test_b18a_steps import Team, _bid
from test_b18a_steps import team as team
from test_b27a_gateway import _connector
from test_b86_data_handling import _approve

from app.ai import dataapproval, packagetasks
from app.ai.contracts import AiInput, DataGateError
from app.ai.dataapproval import DataApprovalRefused
from app.ai.gateway import Gateway
from app.ai.midtasks import TASK_08
from app.ai.models import CURRENT_START, AiOffer, AiTaskStart, StartedBy
from app.core.access import DbRoleTable
from app.core.models import BidFile
from app.estimating.models import UploadCheck
from app.rules.categories import InformationCategory

pytestmark = pytest.mark.django_db


def test_b164_a_category_can_be_added_and_reopens_the_approval(team: Team) -> None:
    """BS-095: before, a bid started without quotes, CUI or FCI could never record them."""
    conn = _connector()
    conn.is_default = True
    conn.save()
    bid = _bid(team, "SAMPLE-B164-CAT")
    bid.categories.all().delete()
    _approve(team, bid)
    assert dataapproval.decision(bid).allowed
    client = _client(team.estimator, team.estimator_secret)
    url = reverse("bid_data_handling", args=[bid.bid_id])
    assert 'id="category-form"' in client.get(url).content.decode()
    posted = client.post(url, {"action": "categories", "category": "Proprietary quotes"})
    assert posted.status_code == 302
    assert dataapproval.categories(bid) == {InformationCategory.PROPRIETARY_QUOTES}
    assert not dataapproval.decision(bid).allowed  # stale until approved again
    _approve(team, bid)
    assert dataapproval.decision(bid).allowed
    with pytest.raises(DataApprovalRefused, match="does not have yet"):
        dataapproval.add_categories(team.estimator, bid, ["Proprietary quotes"])
    with pytest.raises(DataApprovalRefused, match="Only the bid team"):
        dataapproval.add_categories(team.admin, bid, ["CUI"])


def test_b164_the_gate_names_the_kind_of_information(team: Team) -> None:
    """BS-094: the refusal says which category is missing and what to do."""
    conn = _connector()
    conn.is_default = True
    conn.save()
    bid = _bid(team, "SAMPLE-B164-GATE")
    bid.categories.all().delete()
    _approve(team, bid)
    gateway = Gateway(
        clients={}, templates={}, authority=DbRoleTable(), timeout_s=5,
        gate=dataapproval.DbDataGate(),
    )  # fmt: skip
    quote = AiInput(slots={}, categories=frozenset({InformationCategory.PROPRIETARY_QUOTES}))
    with pytest.raises(DataGateError, match="sends: Proprietary quotes. Tick it"):
        gateway._check(TASK_08, bid, quote, conn.as_connector())


def test_b164_the_offer_made_on_upload_can_run(team: Team, monkeypatch: Any) -> None:
    """BS-096: the offer after uploading an addendum failed with "Unknown gate input"."""
    bid = _bid(team, "SAMPLE-B164-ADD")
    file = BidFile.objects.create(
        bid_ref=str(bid.bid_id), name="SAMPLE_Addendum_2.pdf", revision=1, sha256="0" * 64,
        size=1, categories=[], uploaded_by=str(team.estimator.pk), path="SAMPLE",
    )  # fmt: skip
    check = UploadCheck.objects.create(
        bid=bid, file=file, kind="Addendum", found="the file name names an addendum",
        status="Proposed",
    )  # fmt: skip
    offer = AiOffer.objects.get(source=f"upload_check:{check.pk}")
    start = AiTaskStart.objects.create(
        task_id="EST-13", bid=bid, user=team.estimator, how=StartedBy.OFFER, offer=offer
    )
    monkeypatch.setattr("app.ai.doctext.file_text", lambda row: "SAMPLE add one box")
    token = CURRENT_START.set(start.pk)
    try:
        found: Any = packagetasks.input_13(bid).slots["addendum"]
    finally:
        CURRENT_START.reset(token)
    assert found["text"] == [{"doc_id": "SAMPLE_Addendum_2.pdf", "text": "SAMPLE add one box"}]
    assert "not confirmed yet" in found["detail"]
    assert packagetasks.input_13(bid).slots["addendum"] is None  # no offer: the slot stops it
