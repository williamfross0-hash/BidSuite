"""B91c: pages for services that had none (SAMPLE data only):
- the bid's PO and subcontract packages and one package's 9.8 checks, ready and release
  (app.purchasing.release, app.purchasing.releasechecks; 5.3, gate G-15),
- the EST-14 checkpoint summary (7.8; app.ai.packagetasks.checkpoint),
- the Legends page: schedule and legend rows and the 8.3 cross-check (app.takeoff.schedule).
"""

from pathlib import Path

import pytest
from django.urls import reverse
from pytest_django.fixtures import Settings
from test_b17b_wizard import _client
from test_b18a_steps import Team, _bid
from test_b19a_grids import _file
from test_b20a_estimate import team as team  # noqa: PLC0414
from test_b35a_measure import PLAN, _register
from test_b52a_award import PKG
from test_b52b_release import _ready_package

from app.ai import packagetasks
from app.ai.schemas import CitationOut, MissingInput
from app.ai.schemas.estimating import CheckpointOut, CheckpointRow
from app.estimating.models import Bid
from app.purchasing.contracts import FlowdownApplies
from app.purchasing.flowdowns import set_applies
from app.purchasing.models import PoPackage, PoRelease
from app.rules.status import PoStatus
from app.takeoff.models import LegendRow, ScheduleRow

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def _files_root(settings: Settings, tmp_path: Path) -> None:
    """Stored SAMPLE files go to a temporary folder, never /srv/bidsuite (CI cannot write it)."""
    settings.BIDSUITE_FILES_ROOT = str(tmp_path)


def test_package_page_ready_and_release(team: Team) -> None:
    bid, by, fld = _ready_package(team, "SAMPLE-B91C-1")
    estimator = _client(team.estimator, team.estimator_secret)
    listing = reverse("bid_packages", args=[bid.bid_id])
    url = reverse("bid_package", args=[bid.bid_id, PKG])
    assert listing in estimator.get(reverse("bid_page", args=[bid.bid_id])).content.decode()
    html = estimator.get(listing).content.decode()
    assert url in html and "On hold until its checks pass" in html
    html = estimator.get(url).content.decode()
    assert 'data-check="5" data-result="Fail"' in html and "1 check still failing" in html
    refused = estimator.post(url, {"action": "ready"})
    assert refused.status_code == 400 and "SAMPLE-CLAUSE-1" in refused.content.decode()
    bad_mark = estimator.post(url, {"action": "mark", "check_no": "2",
                                    "how": "Not applicable", "reason": "SAMPLE"})  # fmt: skip
    assert bad_mark.status_code == 400 and "applies to every package" in bad_mark.content.decode()
    set_applies(bid.bid_id, fld, FlowdownApplies.YES, by=by, rationale="SAMPLE: applies",
                acceptance_evidence="SAMPLE-ACCEPTANCE-1")  # fmt: skip
    assert estimator.post(url, {"action": "ready"}).status_code == 302
    assert PoPackage.objects.get(bid=bid, package_id=PKG).status == PoStatus.READY.value
    assert estimator.post(url, {"action": "release"}).status_code == 400  # no evidence
    issued = _file(bid, "SAMPLE-PO-issued.pdf", team.estimator)
    response = estimator.post(url, {"action": "release", "evidence": str(issued.file_id)})
    assert response.status_code == 302
    assert PoPackage.objects.get(bid=bid, package_id=PKG).status == PoStatus.RELEASED.value
    assert PoRelease.objects.filter(bid=bid, package_id=PKG).count() == 1
    assert "Released" in estimator.get(url).content.decode()
    admin = _client(team.admin, team.admin_secret)
    assert admin.get(url).status_code == 403


def test_checkpoint_page(team: Team, monkeypatch: pytest.MonkeyPatch) -> None:
    bid = _bid(team, "SAMPLE-B91C-2")
    estimator = _client(team.estimator, team.estimator_secret)
    url = reverse("bid_checkpoint", args=[bid.bid_id])
    assert url in estimator.get(reverse("bid_page", args=[bid.bid_id])).content.decode()
    assert "No checkpoint report yet" in estimator.get(url).content.decode()
    report = CheckpointOut(
        summary=[
            CheckpointRow(section="Open items", item="SAMPLE: RFI 3 unanswered", owner="Estimator",
                          citations=[CitationOut(document_id="DOC-SAMPLE-2", page=4)]),
            CheckpointRow(section="Status", item="SAMPLE: step 5 of 12"),
        ],
        missing_inputs=[MissingInput(field_key="price", why_needed="SAMPLE: no price yet",
                                     step="7", document_hint="")],
    )  # fmt: skip

    def latest(b: Bid) -> CheckpointOut:
        assert b == bid
        return report

    monkeypatch.setattr(packagetasks, "checkpoint", latest)
    html = estimator.get(url).content.decode()
    assert "Not verified" in html and "DOC-SAMPLE-2 p.4" in html and "Owner: Estimator" in html
    assert (
        html.index("<h2>Open items</h2>")
        < html.index("SAMPLE: RFI 3")
        < html.index("<h2>Price and basis</h2>")
    )
    assert html.index("<h2>Status</h2>") < html.index("SAMPLE: step 5 of 12")
    assert "SAMPLE: no price yet" in html


def test_legends_page(team: Team) -> None:
    sheet = _register(team, PLAN)
    bid = sheet.bid
    url = reverse("takeoff_legends", args=[bid.bid_id])
    estimator = _client(team.estimator, team.estimator_secret)
    assert url in estimator.get(reverse("takeoff_page", args=[bid.bid_id])).content.decode()
    row = {"action": "schedule", "sheet": str(sheet.pk), "title": "SAMPLE FAN SCHEDULE",
           "tag": "SF-1", "quantity": "2"}  # fmt: skip
    assert estimator.post(url, row).status_code == 302
    assert estimator.post(url, {**row, "tag": "SF-2", "quantity": ""}).status_code == 302
    unknown = ScheduleRow.objects.get(bid=bid, tag="SF-2")
    assert getattr(unknown, "quantity").value is None  # noqa: B009 (blank is Unknown, never 0)
    html = estimator.get(url).content.decode()
    assert "SF-1: schedule 2, plan count 0: no RFI names the tag" in html
    fan = ScheduleRow.objects.get(bid=bid, tag="SF-1")
    no_reason = {"action": "disposition", "row": str(fan.pk), "disposition": "Out of scope"}
    refused = estimator.post(url, no_reason)
    assert refused.status_code == 400 and "needs a reason" in refused.content.decode()
    assert estimator.post(url, {**no_reason, "reason": "SAMPLE: by owner"}).status_code == 302
    assert "SF-1 (SAMPLE FAN SCHEDULE): not counted, SAMPLE: by owner" in (
        estimator.get(url).content.decode()
    )
    legend = {"action": "legend", "sheet": str(sheet.pk), "kind": "Keynote", "tag": "K1",
              "description": "SAMPLE keynote", "source": ""}  # fmt: skip
    assert estimator.post(url, legend).status_code == 302
    assert LegendRow.objects.get(bid=bid, tag="K1").source == "typed on the Legends page"
    assert estimator.post(url, {**legend, "sheet": "999999"}).status_code == 400
    admin = _client(team.admin, team.admin_secret)
    assert admin.get(url).status_code == 403
