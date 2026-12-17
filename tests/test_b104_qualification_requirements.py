"""B104: the 9.7 company setting 'qualification requirements by package type', recorded on
new packages and on packages on hold, so release check 4 has needs to check. SAMPLE data."""

import uuid

import pytest
from django.urls import reverse
from test_b17b_wizard import _client
from test_b18a_steps import Team
from test_b20a_estimate import team as team
from test_b42a_purchasing import _takeoff
from test_b49c_handoff import _accepted

from app.purchasing import qualrequirements
from app.purchasing.initialbuild import start_purchasing
from app.purchasing.models import PackageQualification, QualificationRequirement
from app.purchasing.packages import add_package

pytestmark = pytest.mark.django_db

INSURANCE = "Insurance certificate or endorsement"
LICENCE = "Contractor licence"


def _needs(bid_id: uuid.UUID, package_id: str) -> set[str]:
    rows = PackageQualification.objects.filter(bid_id=bid_id, package_id=package_id)
    return set(rows.values_list("kind", flat=True))


def test_setting_page_and_new_packages(team: Team) -> None:  # noqa: F811
    url = reverse("purchasing_qualification_requirements")
    assert _client(team.estimator, team.estimator_secret).get(url).status_code in (302, 403)
    admin = _client(team.admin, team.admin_secret)
    assert url in admin.get(reverse("administration")).content.decode()
    assert 'id="requirements-form"' in admin.get(url).content.decode()
    no_reason = admin.post(url, {"need": [f"Subcontract|{INSURANCE}"], "reason": ""})
    assert no_reason.status_code == 400 and "reason" in no_reason.content.decode()
    bid, _version = _accepted(team, "SAMPLE-B104-1")
    _takeoff(bid, team)
    by = str(team.estimator.pk)
    start_purchasing(bid.bid_id, by=by)
    add_package(bid.bid_id, "SUB-SAMPLE-0", "Subcontract", by=by)
    assert _needs(bid.bid_id, "SUB-SAMPLE-0") == set()  # nothing ticked: nothing required
    saved = admin.post(url, {"need": [f"Subcontract|{INSURANCE}", f"Subcontract|{LICENCE}",
                                      f"PO|{INSURANCE}"], "reason": "SAMPLE policy"})  # fmt: skip
    assert saved.status_code == 302 and "3+changes" in saved["Location"]
    add_package(bid.bid_id, "SUB-SAMPLE-1", "Subcontract", by=by)
    add_package(bid.bid_id, "PO-SAMPLE-1", "PO", by=by)
    assert _needs(bid.bid_id, "SUB-SAMPLE-1") == {INSURANCE, LICENCE}
    assert _needs(bid.bid_id, "PO-SAMPLE-1") == {INSURANCE}
    row = PackageQualification.objects.filter(bid_id=bid.bid_id, package_id="PO-SAMPLE-1").get()
    assert row.basis == qualrequirements.BASIS
    # Unticking the PO need supersedes its row; recorded package needs are kept.
    admin.post(url, {"need": [f"Subcontract|{INSURANCE}", f"Subcontract|{LICENCE}"],
                     "reason": "SAMPLE change"})  # fmt: skip
    assert qualrequirements.required_kinds("PO") == []
    assert QualificationRequirement.objects.filter(kind=INSURANCE, package_kind="PO").count() == 2
    assert _needs(bid.bid_id, "PO-SAMPLE-1") == {INSURANCE}
    applied = admin.post(url, {"action": "apply"})
    assert applied.status_code == 302 and "2+needs+added" in applied["Location"]
    assert _needs(bid.bid_id, "SUB-SAMPLE-0") == {INSURANCE, LICENCE}
