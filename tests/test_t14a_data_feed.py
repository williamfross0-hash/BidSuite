"""T14a (design 8.9.4 Takeoff data feed; AT-T43). SAMPLE data only."""

import csv
import hashlib
import io
import re
from dataclasses import replace
from decimal import Decimal
from typing import Any

import pytest
from django.conf import settings
from django.test import Client, override_settings
from django.urls import reverse
from test_b17b_wizard import _client
from test_b18a_steps import Team
from test_b34_takeoff import team as team
from test_b38a_workbook import _bid

from app.config.signin import SecurityProfile
from app.core.models import ChangeLog, DownloadLog, Outcome
from app.estimating.models import Bid, BidCategory
from app.rules.categories import InformationCategory
from app.rules.contracts import Marker
from app.rules.tracked import Tracked
from app.takeoff import columnvalues, customcolumns, feed, takeoffexports
from app.takeoff.detail import current_lines, save_line
from app.takeoff.models import BidTakeoffColumns, FeedToken

pytestmark = pytest.mark.django_db


def _open(bid: Bid, *categories: InformationCategory, by: Any) -> None:
    BidCategory.objects.filter(bid=bid).delete()
    for c in categories:
        BidCategory.objects.create(bid=bid, category=c.value, created_by=by)


def _make(client: Any, bid: Bid, label: str = "SAMPLE sheet") -> str:
    made = client.post(reverse("takeoff_feeds", args=[bid.bid_id]), {"label": label})
    assert made.status_code == 200, made.content
    found = re.search(r'id="address" value="http://testserver([^"]+)"', made.content.decode())
    assert found
    return found[1]


def _rows(path: str) -> list[dict[str, str]]:
    got = Client().get(path)  # a spreadsheet program: not signed in
    assert got.status_code == 200, got.content
    return list(csv.DictReader(io.StringIO(got.content.decode("utf-8-sig"))))


def _logs() -> list[DownloadLog]:
    return list(DownloadLog.objects.filter(file_ref__startswith="takeoff-feed:").order_by("pk"))


def test_at_t43_a_valid_address_gives_the_lines(team: Team) -> None:
    bid, run, hidden = _bid(team)
    _open(bid, InformationCategory.PROPRIETARY_QUOTES, by=team.manager)
    save_line(bid, package="MECH", description="=HYPERLINK(1) SAMPLE", method="Counted", unit="EA",
              raw_quantity=Tracked(Decimal(3), Marker.NOT_VERIFIED), confidence="High",
              by=team.manager)  # fmt: skip
    columns = [{"name": "Offset", "kind": "Number"},
               {"name": "Twice", "kind": "Formula", "formula": "Quantity * 2"}]  # fmt: skip
    version = customcolumns.save_columns(team.admin, columns, reason="SAMPLE", base=0)
    BidTakeoffColumns.objects.update_or_create(
        bid=bid, defaults={"columns": columns, "company_version": version, "created_by": team.admin}
    )
    typed = [columnvalues.Typed(run.pk, "Offset", "", "-2.5")]
    assert columnvalues.save(bid, typed, by=team.estimator) == (1, {})
    client = _client(team.estimator, team.estimator_secret)
    path = _make(client, bid)
    rows = {r["item_id"]: r for r in _rows(path)}
    assert set(rows) == {ln.item_id for ln in current_lines(bid)}
    assert list(rows[run.item_id]) == [*(n for n, _ in takeoffexports.FIELDS), "Offset", "Twice"]
    assert (rows[run.item_id]["quantity"], rows[run.item_id]["Offset"]) == ("15", "-2.5")
    assert rows[run.item_id]["Twice"] == "30"
    assert rows[hidden.item_id]["quantity"] == rows[hidden.item_id]["Twice"] == "Unknown"
    unsafe = next(r for r in rows.values() if "HYPERLINK" in r["description"])
    assert unsafe["description"].startswith("'=")  # never run as a formula
    assert unsafe["quantity"] == "3 (Not verified)"
    # the token is kept only as a hash, shown once, and in no log
    token = path.split("/")[-2]
    row = FeedToken.objects.get()
    assert row.token_hash == hashlib.sha256(token.encode()).hexdigest()
    again = client.get(reverse("takeoff_feeds", args=[bid.bid_id])).content.decode()
    assert token not in again and "SAMPLE sheet" in again and "Never" not in again
    used = _logs()
    assert [(u.outcome, u.person, u.file_ref) for u in used] == [
        (Outcome.ALLOWED.value, str(team.estimator.pk), f"takeoff-feed:{row.pk}")
    ]
    assert token not in str(used[0].detail)
    assert not any(token in str(vars(c)) for c in ChangeLog.objects.all())
    # it only reads
    assert Client().post(path).status_code == 405


def test_at_t43_what_is_refused(team: Team) -> None:
    bid, _run, _hidden = _bid(team)
    _open(bid, InformationCategory.PROPRIETARY_QUOTES, by=team.manager)
    client = _client(team.estimator, team.estimator_secret)
    path = _make(client, bid)
    other = Bid.objects.exclude(pk=bid.pk).first()
    wrong = [path.replace(path.split("/")[-2], "x" * 43),
             path.replace(str(bid.bid_id), "00000000-0000-4000-8000-000000000001")]  # fmt: skip
    if other is not None:
        wrong.append(path.replace(str(bid.bid_id), str(other.bid_id)))
    for bad in wrong:
        got = Client().get(bad)
        assert (got.status_code, got.content) == (403, b"This address does not work.")
    assert {u.outcome for u in _logs()} == {Outcome.REFUSED.value} and len(_logs()) == len(wrong)
    # each of these stops an address that worked, and stops a new one being made
    make = reverse("takeoff_feeds", args=[bid.bid_id])
    for categories, says in (
        ((InformationCategory.FCI, InformationCategory.CUI), "CUI"),
        ((InformationCategory.EXPORT_CONTROLLED,), "Export-controlled"),
    ):
        _open(bid, by=team.manager)  # none recorded: an ordinary bid
        assert _rows(path)
        _open(bid, *categories, by=team.manager)
        assert Client().get(path).status_code == 403
        refused = client.post(make, {"label": "SAMPLE"})
        assert refused.status_code == 400 and says in refused.content.decode()
    _open(bid, InformationCategory.PROPRIETARY_QUOTES, by=team.manager)
    assert _rows(path)
    team.estimator.is_active = False
    team.estimator.save()
    assert Client().get(path).status_code == 403
    team.estimator.is_active = True
    team.estimator.save()
    # a member who leaves the team can no longer use an address of theirs
    _row, token = feed.create(bid, "SAMPLE lead", by=team.lead)
    theirs = reverse("takeoff_feed_csv", args=[bid.bid_id, token])
    assert _rows(theirs)
    bid.team.filter(user=team.lead).delete()
    assert Client().get(theirs).status_code == 403
    # any member revokes an address
    client = _client(team.estimator, team.estimator_secret)
    row = FeedToken.objects.get(created_by=team.estimator)
    assert client.post(make, {"action": "revoke", "address": row.pk}).status_code == 302
    assert Client().get(path).status_code == 403
    assert "Revoked" in client.get(make).content.decode()
    assert client.post(make, {"action": "revoke", "address": row.pk}).status_code == 400
    assert _logs()[-1].detail == {"reason": "revoked"}
    assert _client(team.admin, team.admin_secret).get(make).status_code == 403


def test_at_t43_the_company_setting(team: Team) -> None:
    bid, _run, _hidden = _bid(team)
    _open(bid, InformationCategory.PROPRIETARY_QUOTES, by=team.manager)
    client = _client(team.estimator, team.estimator_secret)
    path = _make(client, bid)
    page = reverse("takeoff_feed_setting")
    admin = _client(team.admin, team.admin_secret)
    enclave = replace(settings.BIDSUITE_SIGNIN, profile=SecurityProfile.ENCLAVE)
    with override_settings(BIDSUITE_SIGNIN=enclave):  # starts off
        assert Client().get(path).status_code == 403
    assert "is <strong>on</strong>" in admin.get(page).content.decode()  # Standard starts on
    assert admin.post(page, {"on": "no", "reason": " "}).status_code == 400
    assert admin.post(page, {"on": "no", "reason": "SAMPLE"}).status_code == 302
    assert Client().get(path).status_code == 403
    assert (
        "turned off for the company"
        in client.get(reverse("takeoff_feeds", args=[bid.bid_id])).content.decode()
    )
    assert admin.post(page, {"on": "no", "reason": "SAMPLE"}).status_code == 400
    assert admin.post(page, {"on": "yes", "reason": "SAMPLE"}).status_code == 302
    assert _rows(path)
    assert client.get(page).status_code == 403
    assert "turned off" in admin.get(page).content.decode()
