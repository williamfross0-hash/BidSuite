"""B132: several files at once, uploads that say when they are closed, and registering files in
one step (design 4C, 7.4c T2, 7.8a; bsbugs BS-014, BS-UI-1 phase UI-3). SAMPLE data only."""

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from pytest_django.fixtures import Settings as SettingsWrapper
from test_b13a_upload import EICAR, URL, FakeClamd, _refusals
from test_b13a_upload import _client as _file_client
from test_b13a_upload import bid as bid
from test_b13a_upload import clamd as clamd
from test_b17b_wizard import _client
from test_b18a_steps import Team, _bid
from test_b18a_steps import team as team
from test_b34_takeoff import _pdf
from test_b81a_program_checks import _upload

from app.core.models import BidFile, User
from app.estimating import uploadchecks
from app.estimating.models import Document

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def files_root(settings: SettingsWrapper, tmp_path: Path) -> None:
    """Stored SAMPLE files go to a temporary folder, never /srv/bidsuite (CI cannot write it)."""
    settings.BIDSUITE_FILES_ROOT = str(tmp_path)


def _sample(name: str, content: bytes = b"SAMPLE") -> SimpleUploadedFile:
    return SimpleUploadedFile(name, content)


def test_b132_one_refused_file_does_not_stop_the_others(bid: User, clamd: FakeClamd) -> None:
    files = [_sample("SAMPLE-1.txt", b"one"), _sample("SAMPLE-bad.txt", EICAR),
             _sample("SAMPLE-2.txt", b"two")]  # fmt: skip
    answer = _file_client(bid).post(
        URL, {"file": files, "category": ["FCI"], "attest_unclassified": "yes"}
    )
    page = answer.content.decode()
    assert answer.status_code == 201
    assert "Uploaded (2)" in page and "Not uploaded (1)" in page
    assert "SAMPLE-bad.txt: Upload refused: malware found" in page
    assert set(BidFile.objects.values_list("name", flat=True)) == {"SAMPLE-1.txt", "SAMPLE-2.txt"}
    assert all(f.categories == ["FCI"] for f in BidFile.objects.all())
    assert len(_refusals()) == 1  # each refusal is logged by itself (4C)
    without = _file_client(bid).post(URL, {"file": [_sample("SAMPLE-3.txt")]})
    assert without.status_code == 400 and BidFile.objects.count() == 2  # no attestation
    assert _file_client(bid).post(URL, {}).status_code == 400


def test_b132_uploads_say_when_they_are_closed(team: Team) -> None:
    """BS-014: before step 0's data approval the form is off and says who opens it."""
    sample = _bid(team, "SAMPLE-B132-CLOSED")
    client = _client(team.estimator, team.estimator_secret)
    for name in ("bid_file_upload", "bid_documents"):
        page = client.get(reverse(name, kwargs={"bid_ref": sample.bid_id})).content.decode()
        assert 'id="uploads-closed"' in page and "Compliance Officer" in page
        assert "<fieldset disabled><legend>Add files" in page
    refused = client.post(
        reverse("bid_file_upload", kwargs={"bid_ref": sample.bid_id}),
        {"file": [_sample("SAMPLE.txt")], "attest_unclassified": "yes"},
    )
    assert refused.status_code == 403  # the server checks it as before
    assert not BidFile.objects.filter(bid_ref=str(sample.bid_id)).exists()


def test_b132_files_are_registered_together(
    team: Team, django_capture_on_commit_callbacks: Callable[..., Any]
) -> None:
    capture = django_capture_on_commit_callbacks
    sample = _bid(team, "SAMPLE-B132-REG")
    first = _upload(sample, "SAMPLE Specs.pdf", _pdf(["SAMPLE specs"]), team, capture)
    second = _upload(sample, "SAMPLE Plans.pdf", _pdf(["SAMPLE plans"]), team, capture)
    third = _upload(sample, "SAMPLE Photo.pdf", _pdf(["SAMPLE photo"]), team, capture)
    _upload(sample, "SAMPLE Addendum 1.pdf", _pdf(["SAMPLE add"]), team, capture)
    url = reverse("bid_upload_checks", args=[sample.bid_id])
    client = _client(team.estimator, team.estimator_secret)
    plain, _used = uploadchecks.unregistered(sample)
    assert {f.file_id for f in plain} == {first.file_id, second.file_id, third.file_id}

    data = {
        "action": "register",
        f"doc_id-{first.file_id}": "SPEC-01",
        f"marking-{first.file_id}": "None",
        f"document_type-{first.file_id}": "Specification",
        f"revision-{first.file_id}": "0",
        f"doc_id-{second.file_id}": "DWG-01",  # no marking: refused, the first still added
    }
    partly = client.post(url, data)
    page = partly.content.decode()
    assert partly.status_code == 400 and f'id="line-{second.file_id}-error"' in page
    assert 'value="DWG-01"' in page and "1 file added" in page  # what was typed stays
    doc = Document.objects.get(bid=sample, doc_id="SPEC-01")
    assert (doc.attachment_id, doc.sha256, doc.marking) == (first.file_id, first.sha256, "None")
    assert doc.document_type == "Specification" and doc.created_by == team.estimator

    data[f"marking-{second.file_id}"] = "CUI"
    assert client.post(url, data).status_code == 302
    assert Document.objects.get(bid=sample, doc_id="DWG-01").marking == "CUI"
    assert [f.file_id for f in uploadchecks.unregistered(sample)[0]] == [third.file_id]
    assert client.post(url, {"action": "register"}).status_code == 400  # nothing typed
    outsider = _client(team.outsider, team.outsider_secret)
    assert outsider.post(url, data).status_code == 403
