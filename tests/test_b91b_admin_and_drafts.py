"""B91b: pages for three services that had none (SAMPLE data only):
- Administration -> Help topics, publishing new versions (6.3 help_topic; app.core.help),
- the bid's qualifications draft, the accepted EST-22 rows (7.8; app.ai.drafttasks),
- the Material/Spec Ref pick list on the manual takeoff line form (8.3d; app.takeoff.specs).
"""

from pathlib import Path
from typing import Any

import pytest
from django.urls import reverse
from pytest_django.fixtures import Settings
from test_b17b_wizard import _client
from test_b18a_steps import Team, _bid
from test_b20a_estimate import team as team  # noqa: PLC0414
from test_b35a_measure import PLAN, _register

from app.ai import drafttasks
from app.core.models import HelpTopic
from app.estimating.models import Bid
from app.takeoff.models import SpecSection

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def _files_root(settings: Settings, tmp_path: Path) -> None:
    """Stored SAMPLE files go to a temporary folder, never /srv/bidsuite (CI cannot write it)."""
    settings.BIDSUITE_FILES_ROOT = str(tmp_path)


def test_help_topics_admin_publishes_versions(team: Team) -> None:
    admin = _client(team.admin, team.admin_secret)
    listing = reverse("help_topics_admin")
    assert admin.get(listing).status_code == 200
    form = {"key": "sample-b91b", "title": "SAMPLE topic", "page": "bid_page", "body": "SAMPLE one"}
    response = admin.post(listing, form)
    one = reverse("help_topics_admin_one", args=["sample-b91b"])
    assert response.status_code == 302 and response["Location"] == one
    admin.post(listing, {**form, "body": "SAMPLE two"})
    versions = list(HelpTopic.objects.filter(key="sample-b91b").order_by("version"))
    assert [(t.version, t.body) for t in versions] == [(1, "SAMPLE one"), (2, "SAMPLE two")]
    html = admin.get(one).content.decode()
    assert ">SAMPLE two</textarea>" in html and "Publish version 3" in html
    assert "Version 2: SAMPLE topic" in html and "Version 1: SAMPLE topic" in html
    assert 'data-key="sample-b91b"' in admin.get(listing).content.decode()
    bad = admin.post(listing, {**form, "key": "Not A Key"})
    assert bad.status_code == 400 and "Not published" in bad.content.decode()
    assert admin.get(reverse("help_topics_admin_one", args=["no-such-key"])).status_code == 404
    estimator = _client(team.estimator, team.estimator_secret)
    assert estimator.get(listing).status_code == 403
    assert estimator.post(listing, {**form, "body": "SAMPLE three"}).status_code == 403
    assert HelpTopic.objects.filter(key="sample-b91b").count() == 2


def _rows() -> list[dict[str, Any]]:
    record = {"record": "Document", "record_id": "DOC-SAMPLE-1"}
    cite = {"document_id": "DOC-SAMPLE-1", "page": 3}
    return [
        {"kind": "Exclusion", "text": "SAMPLE: excludes painting", "records": [record]},
        {"kind": "Clarification", "text": "SAMPLE: one mobilisation", "records": [record],
         "citations": [cite]},
    ]  # fmt: skip


def test_qualifications_draft_page(team: Team, monkeypatch: pytest.MonkeyPatch) -> None:
    bid = _bid(team, "SAMPLE-B91B-1")
    seen: list[Bid] = []

    def draft(b: Bid) -> list[dict[str, Any]]:
        seen.append(b)
        return _rows()

    monkeypatch.setattr(drafttasks, "qualifications_draft", draft)
    url = reverse("bid_qualifications_draft", args=[bid.bid_id])
    estimator = _client(team.estimator, team.estimator_secret)
    assert url in estimator.get(reverse("bid_page", args=[bid.bid_id])).content.decode()
    html = estimator.get(url).content.decode()
    assert seen == [bid]
    clar, excl = html.index('id="clarifications"'), html.index('id="exclusions"')
    assert clar < html.index("SAMPLE: one mobilisation") < excl
    assert excl < html.index("SAMPLE: excludes painting")
    assert "DOC-SAMPLE-1 p.3" in html
    admin = _client(team.admin, team.admin_secret)
    assert admin.get(url).status_code == 403


def test_spec_reference_pick_list(team: Team) -> None:
    sheet = _register(team, PLAN)
    bid = sheet.bid
    url = reverse("takeoff_line_new", args=[bid.bid_id])
    estimator = _client(team.estimator, team.estimator_secret)
    assert 'id="spec-sections"' not in estimator.get(url).content.decode()
    SpecSection.objects.create(
        bid=bid, section_number="23 05 00", title="SAMPLE common results", doc_id="DOC-SAMPLE",
        pages=[1, 2], products=[], requirements=[], accepted_by=team.estimator, source="SAMPLE",
        created_by=team.estimator,
    )  # fmt: skip
    html = estimator.get(url).content.decode()
    assert '<datalist id="spec-sections">' in html and 'list="spec-sections"' in html
    assert 'value="23 05 00"' in html and "SAMPLE common results" in html
