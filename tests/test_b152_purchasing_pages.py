"""B152: the Purchasing work pages (BS-055). SAMPLE data only."""

import pytest
from allauth.mfa.models import Authenticator
from allauth.mfa.totp.internal.auth import TOTP, generate_totp_secret
from django.test import Client
from django.urls import reverse
from test_b18a_steps import Team
from test_b19a_grids import _file
from test_b20a_estimate import team  # noqa: F401
from test_b52a_award import PKG
from test_b52b_release import today
from test_b53a_release_plan import _ready

from app.purchasing import sections
from app.purchasing.models import LienWaiver, PoPackage, PurchasingItem, Vendor
from app.purchasing.release import release
from app.rules.status import PoStatus

pytestmark = pytest.mark.django_db


def _client(user) -> Client:
    if not Authenticator.objects.filter(user=user).exists():  # a made-up SAMPLE account
        TOTP.activate(user, generate_totp_secret())
    client = Client()
    client.force_login(user)
    return client


def _url(bid, section: str) -> str:
    return reverse("bid_purchasing_work", args=[bid.bid_id, section])


def test_b152_every_page_opens_and_refusals_answer_400(team: Team) -> None:  # noqa: F811
    bid, _by = _ready(team, "SAMPLE-B152-OPEN")
    client: Client = _client(team.estimator)
    for section in sections.SECTIONS:
        assert client.get(_url(bid, section)).status_code == 200, section
    assert client.get(reverse("bid_buyout_download", args=[bid.bid_id])).status_code == 200
    bad = client.post(_url(bid, "closeout"), {"action": "close", "package_id": PKG})
    assert bad.status_code == 400 and b'id="errors"' in bad.content
    added = client.post(
        _url(bid, "suppliers"),
        {"action": "vendor", "legal_name": "SAMPLE Supply Co", "use_flag": "Use"},
    )
    assert added.status_code == 302
    assert Vendor.objects.filter(bid=bid, legal_name="SAMPLE Supply Co").exists()


def test_b152_a_released_package_closes_from_the_pages(team: Team) -> None:  # noqa: F811
    bid, by = _ready(team, "SAMPLE-B152-CLOSE")
    issued = _file(bid, "SAMPLE-PO-issued.pdf", team.estimator)
    release(bid.bid_id, PKG, by=by, evidence_file_id=str(issued.file_id), today=today())
    item = PurchasingItem.objects.get(bid=bid, package_id=PKG).item_id
    doc = str(_file(bid, "SAMPLE-acceptance.pdf", team.manager).file_id)
    client = _client(team.manager)
    url = _url(bid, "closeout")
    posts = [
        {"action": "receipt", "package_id": PKG, "item_id": item,
         "kind": "Acceptance evidence", "evidence_file_id": doc},
        {"action": "need", "package_id": PKG, "need": "Final lien waiver or release",
         "required": "1", "basis": "SAMPLE clause 12"},
        {"action": "need", "package_id": PKG, "need": "Final certified payroll",
         "basis": "SAMPLE supply only"},
        {"action": "waiver", "package_id": PKG, "kind": "Lien waiver",
         "evidence_file_id": doc, "final": "1"},
        {"action": "close", "package_id": PKG},
    ]  # fmt: skip
    for post in posts:
        response = client.post(url, post)
        assert response.status_code == 302, (post["action"], response.content.decode()[:600])
    assert LienWaiver.objects.filter(bid=bid).count() == 1
    assert PoPackage.objects.get(bid=bid, package_id=PKG).status == PoStatus.CLOSED.value
