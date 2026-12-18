"""B91a: pages for three services that had none (SAMPLE data only):
- the sheet change list of a revised sheet (8.3c; app.takeoff.changes),
- new files to register, the 7.8a upload checks (app.estimating.uploadchecks),
- the 9.6 submittal check matrix (app.purchasing.submittalcheck).
"""

from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from allauth.mfa.models import Authenticator
from allauth.mfa.totp.internal.auth import TOTP, generate_totp_secret
from django.test import Client
from django.urls import reverse
from test_b17b_wizard import _client
from test_b18a_steps import Team, _bid
from test_b20a_estimate import team as team  # noqa: PLC0414
from test_b34_takeoff import _pdf
from test_b35a_measure import _register
from test_b65_clients import FakeNet
from test_b80b_sheet_changes import NEW, OLD
from test_b80b_sheet_changes import ai as ai  # noqa: PLC0414
from test_b81a_program_checks import SPECS, _upload
from test_b81a_program_checks import _register as _register_doc
from test_b81c_pur08 import _setup

from app.core.models import User
from app.estimating.models import Document, UploadCheck
from app.purchasing.models import SubmittalCheck
from app.takeoff.aids import mark_revision
from app.takeoff.models import SheetChange

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def files_root(settings: Any, tmp_path: Path) -> Iterator[None]:
    settings.BIDSUITE_FILES_ROOT = str(tmp_path)
    yield


def _signed(user: User) -> Client:
    """A signed-in client for a team member whose authenticator secret the fixture kept."""
    Authenticator.objects.filter(user=user).delete()
    secret = generate_totp_secret()
    TOTP.activate(user, secret)
    return _client(user, secret)


def test_sheet_change_list_page(team: Team, ai: FakeNet) -> None:
    old, new = _register(team, OLD), _register(team, NEW)
    mark_revision(old, new, "SAMPLE-B", by=team.manager)
    bid = new.bid
    url = reverse("takeoff_sheet_changes", args=[bid.bid_id, new.pk])
    estimator = _client(team.estimator, team.estimator_secret)
    html = estimator.get(reverse("takeoff_page", args=[bid.bid_id])).content.decode()
    assert url in html and "What changed" in html  # linked from the Takeoff page
    html = estimator.get(url).content.decode()
    assert "<strong>3</strong> of 3 changes still to decide" in html and "Text comparison" in html
    assert "stays flagged for re-measure" in html
    rows = {r.text_after: r for r in SheetChange.objects.filter(new_sheet=new)}
    changed, added = rows["3"], rows["NOTE 5 INSULATION"]
    assert estimator.post(url, {"row": changed.pk, "action": "accept"}).status_code == 302
    edit = {"row": added.pk, "action": "edit", "kind": "Added", "text_before": "",
            "text_after": "NOTE 5 ALL PIPE", "location": "SAMPLE grid", "item_ids": ""}  # fmt: skip
    assert estimator.post(url, edit).status_code == 302
    assert (SheetChange.objects.get(pk=added.pk).edited or {}).get(
        "text_after"
    ) == "NOTE 5 ALL PIPE"
    assert SheetChange.objects.get(pk=changed.pk).status == "Accepted"
    html = estimator.get(url).content.decode()
    assert "<strong>1</strong> of 3 changes" in html and "Accepted" in html
    # refusals come back on the page; nothing is recorded twice
    again = estimator.post(url, {"row": changed.pk, "action": "dismiss"})
    assert again.status_code == 400 and "already Accepted" in again.content.decode()
    # Administrators do not open bids (11.6); the Estimator is any User on the bid team
    assert _client(team.admin, team.admin_secret).get(url).status_code == 403
    # a sheet that is no revision has no change list; outsiders and the signed-out are refused
    assert (
        estimator.get(reverse("takeoff_sheet_changes", args=[bid.bid_id, old.pk])).status_code
        == 404
    )
    assert _client(team.outsider, team.outsider_secret).get(url).status_code == 403
    assert Client().get(url).status_code == 302


def test_upload_checks_page(
    team: Team, django_capture_on_commit_callbacks: Callable[..., Any]
) -> None:
    capture = django_capture_on_commit_callbacks
    bid = _bid(team, "SAMPLE-B91A-UP")
    base = _upload(bid, "SAMPLE-Specs.pdf", SPECS, team, capture)
    _register_doc(bid, "SPEC-01", base, team)
    _upload(bid, "SAMPLE-again.pdf", SPECS, team, capture)
    _upload(bid, "SAMPLE Amendment 2.pdf", _pdf(["SAMPLE"]), team, capture)
    _upload(bid, "SAMPLE Addendum 3.pdf", _pdf(["SAMPLE three"]), team, capture)
    url = reverse("bid_upload_checks", args=[bid.bid_id])
    estimator = _client(team.estimator, team.estimator_secret)
    assert url in estimator.get(reverse("bid_page", args=[bid.bid_id])).content.decode()
    html = estimator.get(url).content.decode()
    assert "<strong>2</strong> proposals waiting" in html and "Not registered (duplicate)" in html
    amend = UploadCheck.objects.get(bid=bid, file__name="SAMPLE Amendment 2.pdf")
    addendum = UploadCheck.objects.get(bid=bid, file__name="SAMPLE Addendum 3.pdf")
    refused = estimator.post(url, {"check": amend.pk, "action": "confirm", "doc_id": "ADD-02",
                                   "marking": "None"})  # fmt: skip
    assert refused.status_code == 400 and "Bid Coordinator" in refused.content.decode()
    coordinator = _signed(team.coordinator)
    done = coordinator.post(url, {"check": amend.pk, "action": "confirm", "doc_id": "ADD-02",
                                  "marking": "None"})  # fmt: skip
    assert done.status_code == 302 and Document.objects.filter(bid=bid, doc_id="ADD-02").exists()
    no_reason = coordinator.post(url, {"check": addendum.pk, "action": "dismiss", "reason": " "})
    assert no_reason.status_code == 400 and "reason" in no_reason.content.decode()
    coordinator.post(url, {"check": addendum.pk, "action": "dismiss", "reason": "SAMPLE brochure"})
    html = coordinator.get(url).content.decode()
    assert "Registered as ADD-02" in html and "Dismissed: SAMPLE brochure" in html
    assert "<strong>0</strong> proposals waiting" in html
    assert _client(team.outsider, team.outsider_secret).get(url).status_code == 403


def test_submittal_checks_page(team: Team) -> None:
    bid, valve, _pump, by, valve_file, _pump_file = _setup(team)
    url = reverse("bid_submittal_checks", args=[bid.bid_id])
    estimator = _client(team.estimator, team.estimator_secret)
    assert url in estimator.get(reverse("bid_page", args=[bid.bid_id])).content.decode()
    html = estimator.get(url).content.decode()
    assert "SUB-23-01" in html and "SUB-23-02" in html and "No check has been accepted" in html
    SubmittalCheck.objects.create(
        bid=bid, submittal_id="SUB-23-01", revision="0", file_id=valve_file.file_id,
        supplier="SAMPLE Valve Supply", requirement_id=f"{valve}/manufacturer", item_id=valve,
        requirement="SAMPLE Maker Co", requirement_citation="SPEC p.2", answer="Met",
        submittal_pages=[1], ai_call_log_id=1, ai_review_row_id=1, created_by_id=by,
    )  # fmt: skip
    html = estimator.get(url).content.decode()
    assert 'data-answer="Met"' in html and "1 met, 0 not met, of 1" in html and "SPEC p.2" in html
    assert estimator.post(url).status_code == 405  # read-only: no status changes here
    assert _client(team.outsider, team.outsider_secret).get(url).status_code == 403
