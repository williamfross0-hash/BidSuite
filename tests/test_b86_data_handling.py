"""Block B86: the bid's data-approval record and the production data gate (design 5.5,
10.0, 4C; AT-W4 on a real bid, AT-AI2). SAMPLE data only.

Done when: test_b86_upload_to_a_real_bid_after_approval, test_b86_approval_goes_stale,
test_b86_only_the_compliance_officer_approves, test_b86_install_policy_by_profile and
test_b86_data_handling_page.
"""

from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from pytest_django.fixtures import Settings as SettingsWrapper
from test_b11a_signin import _account
from test_b13a_upload import EICAR, FakeClamd
from test_b17b_wizard import _client
from test_b18a_steps import Team, _bid
from test_b18a_steps import team as team  # noqa: F401 (fixture)
from test_b27a_gateway import _connector

from app.ai import dataapproval
from app.ai.dataapproval import DataApprovalRefused
from app.ai.models import BidDataApproval
from app.config.signin import SecurityProfile
from app.core.access import grant_designation
from app.core.contracts import Designation
from app.core.files import UploadRefused, store_upload
from app.estimating.bidfiles import EstimatingBidFiles
from app.estimating.models import Bid, BidCategory
from app.rules.categories import ComplianceStatement, InformationCategory
from app.rules.datagate import BlockReason

pytestmark = pytest.mark.django_db
C1_TO_C5 = {"C1", "C2", "C3", "C4", "C5"}


@pytest.fixture(scope="module")
def clamd() -> FakeClamd:
    return FakeClamd()


@pytest.fixture
def files(settings: SettingsWrapper, tmp_path: Path, clamd: FakeClamd) -> Iterator[None]:
    settings.BIDSUITE_FILES_ROOT = str(tmp_path)
    settings.BIDSUITE_SCAN_ADDRESS = f"127.0.0.1:{clamd.port}"
    settings.BIDSUITE_BID_FILES = "app.estimating.bidfiles.EstimatingBidFiles"
    yield


def _upload(team: Team, bid: Bid, name: str = "SAMPLE spec.pdf", data: bytes = b"SAMPLE") -> None:
    store_upload(team.estimator, str(bid.bid_id), SimpleUploadedFile(name, data), [], True)


def _approve(team: Team, bid: Bid, marks: set[str] = C1_TO_C5) -> BidDataApproval:
    dataapproval.save_ticks(team.estimator, bid, marks)
    return dataapproval.approve(team.compliance, bid)


def test_b86_upload_to_a_real_bid_after_approval(team: Team, files: None) -> None:  # noqa: F811
    """A real bid refuses uploads until its data handling is approved; then a clean file
    is stored and the EICAR test file is still refused (AT-W4)."""
    bid = _bid(team, "SAMPLE-B86-001")
    with pytest.raises(UploadRefused) as refused:
        _upload(team, bid)
    assert refused.value.reason == "data approval missing or stale"
    _approve(team, bid)
    hook = EstimatingBidFiles()
    assert hook.approval(str(bid.bid_id)) is not None
    _upload(team, bid)
    with pytest.raises(UploadRefused) as infected:
        _upload(team, bid, "SAMPLE infected.txt", EICAR)
    assert "malware" in infected.value.reason.lower() or infected.value.status == 422


def test_b86_approval_goes_stale(team: Team, files: None) -> None:  # noqa: F811
    """Changing the ticks, the connector or the categories makes the approval stale (5.5)."""
    bid = _bid(team, "SAMPLE-B86-002")
    _approve(team, bid)
    assert dataapproval.decision(bid).allowed
    dataapproval.choose_connector(team.estimator, bid, _connector("SAMPLE B86 connector"))
    reasons = dataapproval.decision(bid).reasons
    assert BlockReason.APPROVAL_STALE in reasons
    with pytest.raises(UploadRefused):
        _upload(team, bid)
    _approve(team, bid)
    assert dataapproval.decision(bid).allowed
    BidCategory.objects.create(
        bid=bid, category=InformationCategory.CUI.value, created_by=team.estimator
    )
    assert not dataapproval.decision(bid).allowed
    # CUI needs C6 as well: approval is refused until it is ticked.
    dataapproval.save_ticks(team.estimator, bid, C1_TO_C5)
    with pytest.raises(DataApprovalRefused, match="C6"):
        dataapproval.approve(team.compliance, bid)
    _approve(team, bid, C1_TO_C5 | {"C6"})
    assert dataapproval.decision(bid).allowed


def test_b86_only_the_compliance_officer_approves(team: Team) -> None:  # noqa: F811
    bid = _bid(team, "SAMPLE-B86-003")
    dataapproval.save_ticks(team.estimator, bid, C1_TO_C5)
    with pytest.raises(DataApprovalRefused, match="Compliance Officer"):
        dataapproval.approve(team.estimator, bid)
    with pytest.raises(DataApprovalRefused, match="bid team"):
        dataapproval.save_ticks(team.outsider, bid, C1_TO_C5)
    with pytest.raises(DataApprovalRefused, match="Unknown"):
        dataapproval.save_ticks(team.estimator, bid, {"C9"})
    disabled = _connector("SAMPLE disabled", enabled=False, is_default=False)
    with pytest.raises(DataApprovalRefused, match="not enabled"):
        dataapproval.choose_connector(team.estimator, bid, disabled)


def test_b86_install_policy_by_profile(settings: SettingsWrapper) -> None:
    standard = replace(settings.BIDSUITE_SIGNIN, profile=SecurityProfile.STANDARD)
    settings.BIDSUITE_SIGNIN = standard
    assert InformationCategory.CUI not in dataapproval.install_policy().ai_allowed
    assert InformationCategory.FCI in dataapproval.install_policy().ai_allowed
    settings.BIDSUITE_SIGNIN = replace(standard, profile=SecurityProfile.ENCLAVE)
    assert dataapproval.install_policy().ai_allowed == frozenset(InformationCategory)


def test_b86_data_handling_page(team: Team) -> None:  # noqa: F811
    """The page shows what is closed and why; the team ticks, the Compliance Officer
    approves, and the page then says uploads are open."""
    bid = _bid(team, "SAMPLE-B86-004")
    officer, secret = _account("b86-officer")
    grant_designation(team.admin, officer, Designation.COMPLIANCE_OFFICER)
    url = reverse("bid_data_handling", args=[bid.bid_id])
    member = _client(team.estimator, team.estimator_secret)
    page = member.get(url).content.decode()
    assert "File uploads: <strong>Closed</strong>" in page
    assert BlockReason.NO_DATA_APPROVAL.value in page
    assert member.post(url, {"action": "approve"}).status_code == 400  # not an officer
    r = member.post(url, {"action": "ticks", "tick": sorted(C1_TO_C5)})
    assert r.status_code == 302
    assert dataapproval.ticks(bid) == {ComplianceStatement(t) for t in C1_TO_C5}
    approver = _client(officer, secret)  # not on the bid team, still opens the page
    assert approver.post(url, {"action": "approve"}).status_code == 302
    page = member.get(url).content.decode()
    assert "File uploads: <strong>Open</strong>" in page
    outsider = _client(team.outsider, team.outsider_secret)
    assert outsider.get(url).status_code == 403
    bid_page = member.get(reverse("bid_page", args=[bid.bid_id])).content.decode()
    assert 'id="data-handling-link"' in bid_page
