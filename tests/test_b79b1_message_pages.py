"""B79b1: the Quotes page's Supplier messages tab and the bid's Sent messages page
(design 7.9c, 5.6, 11.2a). SAMPLE bids, suppliers, addresses and files only; email goes to
Django's locmem outbox.

Done when: Send is disabled without SMTP (text kept to copy), a send through the page is
stored and listed on Sent messages, a reminder is listed until it goes, refusals in words.
"""

import html
from datetime import timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from django.core import mail
from django.utils import timezone
from test_b17b_wizard import _client
from test_b18a_steps import Team
from test_b18a_steps import team as team  # noqa: PLC0414
from test_b79a_supplier_messages import PACKAGE, _setup, _smtp_on, _stored

from app.estimating import suppliermail
from app.estimating.models import BidCategory, BidMessage

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def files(settings: Any, tmp_path: Path) -> Path:
    settings.BIDSUITE_FILES_ROOT = str(tmp_path)
    return tmp_path


def _url(bid_id: object) -> str:
    return f"/bids/{bid_id}/supplier-messages/?package={PACKAGE.replace(' ', '+')}"


def _form(**kw: Any) -> dict[str, Any]:
    return {
        "invitation": "INV-002",
        "kind": "Invitation",
        "to": "bids@bravo.example.test",
        "subject": "SAMPLE invitation to bid",
        "body": "SAMPLE: please quote package 23 HVAC by 2027-02-01.",
    } | kw


def test_b79b1_send_disabled_without_smtp(team: Team) -> None:
    bid, _alpha, _bravo = _setup(team, "SAMPLE-B79B1-OFF")
    client = _client(team.estimator, team.estimator_secret)
    chooser = client.get(f"/bids/{bid.bid_id}/supplier-messages/").content.decode()
    assert PACKAGE in chooser and 'id="help"' in chooser
    page = client.get(_url(bid.bid_id)).content.decode()
    assert suppliermail.NO_EMAIL.split(":")[0] in page
    assert '<button type="submit" disabled>Send</button>' in page
    assert "SAMPLE Alpha Supply" in page and "SAMPLE Bravo Supply" in page
    refused = client.post(_url(bid.bid_id), _form())
    text = refused.content.decode()
    assert refused.status_code == 400 and "Send is disabled" in text
    assert "please quote package 23 HVAC" in text  # the text stays to copy
    assert BidMessage.objects.count() == 0 and mail.outbox == []


def test_b79b1_send_listed_on_sent_messages(team: Team) -> None:
    bid, _alpha, bravo = _setup(team, "SAMPLE-B79B1-SEND")
    drawing = _stored(bid, "SAMPLE-M-101.pdf", team.estimator)
    _smtp_on()
    client = _client(team.estimator, team.estimator_secret)
    page = client.get(_url(bid.bid_id)).content.decode()
    assert '<button type="submit">Send</button>' in page and "SAMPLE-M-101.pdf" in page
    sent = client.post(_url(bid.bid_id), _form(attach=[str(drawing.file_id)]))
    assert sent.status_code == 200 and "Sent to bids@bravo.example.test" in sent.content.decode()
    assert len(mail.outbox) == 1 and mail.outbox[0].to == ["bids@bravo.example.test"]
    bravo.refresh_from_db()
    assert bravo.method == "Email"
    listed = client.get(f"/bids/{bid.bid_id}/sent-messages/").content.decode()
    for shown in (PACKAGE, "SAMPLE Bravo Supply", "please quote package 23 HVAC", "Sent",
                  "SAMPLE-M-101.pdf", drawing.sha256, "bids@bravo.example.test"):  # fmt: skip
        assert shown in listed


def test_b79b1_reminder_listed_until_it_goes(team: Team) -> None:
    bid, _alpha, _bravo = _setup(team, "SAMPLE-B79B1-REMIND")
    _smtp_on()
    client = _client(team.estimator, team.estimator_secret)
    at = timezone.now().astimezone(ZoneInfo(bid.due_tz)) + timedelta(days=2)
    form = _form(kind="Reminder", subject="SAMPLE reminder", body="SAMPLE: quotes due soon",
                 send_at=at.strftime("%Y-%m-%dT%H:%M"))  # fmt: skip
    scheduled = client.post(_url(bid.bid_id), form)
    assert scheduled.status_code == 200 and "scheduled" in scheduled.content.decode()
    assert mail.outbox == []
    listed = client.get(f"/bids/{bid.bid_id}/sent-messages/").content.decode()
    assert "Scheduled, not sent yet" in listed and "SAMPLE: quotes due soon" in listed
    suppliermail.send_due(at + timedelta(minutes=5))
    assert len(mail.outbox) == 1
    listed = client.get(f"/bids/{bid.bid_id}/sent-messages/").content.decode()
    assert "Scheduled, not sent yet" not in listed and "<strong>Sent</strong>" in listed


def test_b79b1_refusals_in_words(team: Team) -> None:
    bid, _alpha, _bravo = _setup(team, "SAMPLE-B79B1-REFUSE")
    _smtp_on()
    client = _client(team.estimator, team.estimator_secret)
    leak = client.post(_url(bid.bid_id), _form(body="SAMPLE Alpha Supply came in lower"))
    assert leak.status_code == 400 and "refused (5.6)" in leak.content.decode()
    assert "SAMPLE Alpha Supply came in lower" in leak.content.decode()

    cui = _stored(bid, "SAMPLE-cui.pdf", team.estimator, "CUI")
    page = client.get(_url(bid.bid_id)).content.decode()
    assert f'value="{cui.file_id}" disabled' in page and "never attached" in page
    forced = client.post(_url(bid.bid_id), _form(attach=[str(cui.file_id)]))
    assert forced.status_code == 400 and "never attached" in forced.content.decode()

    fci = _stored(bid, "SAMPLE-fci.pdf", team.estimator, "FCI")
    no_fci = client.post(_url(bid.bid_id), _form(attach=[str(fci.file_id)]))
    assert "Contracts Lead must allow FCI" in no_fci.content.decode()
    denied = client.post(_url(bid.bid_id), {"form": "fci", "reason": "SAMPLE"})
    assert denied.status_code == 403
    assert "only the bid's Contracts Lead" in html.unescape(denied.content.decode())
    lead = _client(team.lead, team.lead_secret)
    allowed = lead.post(_url(bid.bid_id), {"form": "fci", "reason": "SAMPLE: needed to quote"})
    assert allowed.status_code == 200 and "SAMPLE: needed to quote" in allowed.content.decode()

    BidCategory.objects.create(bid=bid, category="CUI", created_by=team.estimator)
    untick = client.post(_url(bid.bid_id), _form())
    assert untick.status_code == 400 and "holds no CUI" in untick.content.decode()
    ticked = client.post(_url(bid.bid_id), _form(no_cui="yes"))
    assert ticked.status_code == 200 and len(mail.outbox) == 1

    outsider = _client(team.outsider, team.outsider_secret)
    assert outsider.get(_url(bid.bid_id)).status_code == 403
    assert outsider.get(f"/bids/{bid.bid_id}/sent-messages/").status_code == 403
