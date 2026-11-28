"""B13b: the bid's Documents page, checked downloads and the zip (design 4C "Downloads").

Done when: test_at_w2_download_control ("A user outside a bid team receives 403 on that
bid's files; the attempt is logged"), for a single file and for the zip. Reuses B13a's
SAMPLE clamd, SampleHook and sign-in helpers. Accounts, bids and files are SAMPLE.
"""

import io
import zipfile
from pathlib import Path

import pytest
import test_b13a_upload as b13a
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client
from test_b11a_signin import _account, _full_sign_in
from test_b13a_upload import BID, _client

from app.core.access import person_id
from app.core.contracts import Role
from app.core.files import store_upload
from app.core.models import BidFile, DownloadLog, Outcome, User

pytestmark = pytest.mark.django_db
bid = b13a.bid  # B13a fixtures: SAMPLE clamd, SampleHook, a signed-in-able team member
clamd = b13a.clamd
PAGE = f"/bids/{BID}/documents/"
ZIP = f"/bids/{BID}/documents/zip/"


def _file_url(row: BidFile) -> str:
    return f"/bids/{BID}/files/{row.file_id}/"


def _store(member: User, name: str, data: bytes, *categories: str) -> BidFile:
    return store_upload(member, BID, SimpleUploadedFile(name, data), categories, True)


def _signed_in(name: str, role: Role = Role.USER) -> tuple[User, Client]:
    user, secret = _account(name, role=role)
    client = Client()
    assert _full_sign_in(client, user, secret)
    return user, client


def _rows() -> list[DownloadLog]:
    return list(DownloadLog.objects.order_by("download_id"))


def _body(response: object) -> bytes:
    return b"".join(response.streaming_content)  # type: ignore[attr-defined]


# --- AT-W2 ----------------------------------------------------------------------


def test_at_w2_download_control(bid: User) -> None:
    row = _store(bid, "SAMPLE-spec.pdf", b"SAMPLE specification bytes")
    outsider, client = _signed_in("b13b-outsider")

    single = client.get(_file_url(row))
    whole = client.get(ZIP)

    assert single.status_code == 403 and whole.status_code == 403
    assert b"SAMPLE specification" not in single.content + whole.content
    logged = _rows()
    assert [(r.file_ref, r.outcome) for r in logged] == [
        (f"bid-file:{row.file_id}", Outcome.REFUSED),
        (f"bid-zip:{BID}", Outcome.REFUSED),
    ]
    for r in logged:
        assert r.person == person_id(outsider)
        assert r.bid_id == BID
        assert r.detail["reason"] == "not on the bid team"
    assert client.get(PAGE).status_code == 403


# --- allowed downloads --------------------------------------------------------


def test_team_member_downloads_a_file_unchanged_and_it_is_logged(bid: User) -> None:
    data = b"SAMPLE drawing \x00\xff bytes"
    row = _store(bid, "SAMPLE-drawing.pdf", data, "CUI")
    response = _client(bid).get(_file_url(row))

    assert response.status_code == 200
    assert _body(response) == data
    assert response["Content-Type"] == "application/octet-stream"
    assert response["Content-Disposition"].startswith("attachment")
    assert "SAMPLE-drawing.pdf" in response["Content-Disposition"]
    assert response["X-Content-Type-Options"] == "nosniff"
    (logged,) = _rows()
    assert logged.outcome == Outcome.ALLOWED and logged.person == person_id(bid)
    assert logged.detail == {
        "file_id": row.file_id,
        "name": "SAMPLE-drawing.pdf",
        "revision": 1,
        "sha256": row.sha256,
        "categories": ["CUI"],
    }


def test_earlier_revision_downloads_singly(bid: User) -> None:
    first = _store(bid, "SAMPLE-addendum.txt", b"SAMPLE addendum rev 1")
    _store(bid, "SAMPLE-addendum.txt", b"SAMPLE addendum rev 2")
    response = _client(bid).get(_file_url(first))
    assert response.status_code == 200 and _body(response) == b"SAMPLE addendum rev 1"


def test_zip_holds_the_current_revisions_and_is_one_row(bid: User) -> None:
    _store(bid, "SAMPLE-a.txt", b"SAMPLE a rev 1")
    second = _store(bid, "SAMPLE-a.txt", b"SAMPLE a rev 2")
    other = _store(bid, "SAMPLE-b.txt", b"SAMPLE b", "FCI")

    response = _client(bid).get(ZIP)

    assert response.status_code == 200
    assert response["Content-Type"] == "application/zip"
    assert f"{BID}_documents.zip" in response["Content-Disposition"]
    with zipfile.ZipFile(io.BytesIO(_body(response))) as archive:
        assert archive.namelist() == ["SAMPLE-a.txt", "SAMPLE-b.txt"]
        assert archive.read("SAMPLE-a.txt") == b"SAMPLE a rev 2"
        assert archive.read("SAMPLE-b.txt") == b"SAMPLE b"
        assert {i.compress_type for i in archive.infolist()} == {zipfile.ZIP_STORED}
    (logged,) = _rows()
    assert logged.file_ref == f"bid-zip:{BID}" and logged.outcome == Outcome.ALLOWED
    assert [(f["file_id"], f["revision"]) for f in logged.detail["files"]] == [
        (second.file_id, 2),
        (other.file_id, 1),
    ]


# --- refusals -----------------------------------------------------------------


def test_administrator_gets_403_and_it_is_logged(bid: User) -> None:
    row = _store(bid, "SAMPLE-quote.pdf", b"SAMPLE quote")
    admin, client = _signed_in("b13b-admin", Role.ADMINISTRATOR)
    assert client.get(_file_url(row)).status_code == 403
    assert client.get(ZIP).status_code == 403
    assert client.get(PAGE).status_code == 403
    logged = _rows()
    assert len(logged) == 2
    assert all(r.outcome == Outcome.REFUSED and r.person == person_id(admin) for r in logged)
    assert all("Administrators" in r.detail["reason"] for r in logged)


def test_signed_out_goes_to_sign_in_and_is_logged(bid: User) -> None:
    row = _store(bid, "SAMPLE-wage.pdf", b"SAMPLE wage decision")
    client = Client()
    for url in (_file_url(row), ZIP, PAGE):
        response = client.get(url)
        assert response.status_code == 302 and "/accounts/login/" in response["Location"]
    logged = _rows()
    assert [r.file_ref for r in logged] == [f"bid-file:{row.file_id}", f"bid-zip:{BID}"]
    assert all(r.person == "" and r.detail["reason"] == "signed out" for r in logged)


def test_unknown_file_and_empty_zip_are_404_and_logged(bid: User) -> None:
    client = _client(bid)
    assert client.get(f"/bids/{BID}/files/999999/").status_code == 404
    assert client.get(ZIP).status_code == 404
    assert [r.detail["reason"] for r in _rows()] == ["no such file on this bid", "no files"]
    assert all(r.outcome == Outcome.REFUSED for r in _rows())


def test_file_of_another_bid_is_not_sent(bid: User) -> None:
    row = _store(bid, "SAMPLE-x.txt", b"SAMPLE x")
    response = _client(bid).get(f"/bids/SAMPLE-OTHER-BID/files/{row.file_id}/")
    assert response.status_code == 403  # not on that bid's team
    assert _rows()[0].bid_id == "SAMPLE-OTHER-BID"


@pytest.mark.parametrize("damage", ["changed", "missing"])
def test_changed_or_missing_stored_file_is_refused(bid: User, tmp_path: Path, damage: str) -> None:
    row = _store(bid, "SAMPLE-evidence.txt", b"SAMPLE evidence")
    stored = tmp_path / row.path
    if damage == "changed":
        stored.chmod(0o640)
        stored.write_bytes(b"SAMPLE tampered")
    else:
        stored.unlink()
    client = _client(bid)
    assert client.get(_file_url(row)).status_code == 500
    assert client.get(ZIP).status_code == 500
    single, whole = _rows()
    assert single.outcome == whole.outcome == Outcome.REFUSED
    assert whole.detail["failed"] == [row.file_id]


# --- Documents page -----------------------------------------------------------


def test_documents_page_lists_every_revision_with_date_and_banner(bid: User) -> None:
    _store(bid, "SAMPLE-plan.pdf", b"SAMPLE plan 1", "CUI")
    _store(bid, "SAMPLE-plan.pdf", b"SAMPLE plan 2", "CUI")
    _store(bid, "SAMPLE-forms.pdf", b"SAMPLE forms", "FCI")
    _store(bid, "SAMPLE-export.pdf", b"SAMPLE export", "Export-controlled")

    response = _client(bid).get(PAGE)

    assert response.status_code == 200
    html = response.content.decode()
    assert html.count("Revision 2") == 1 and html.count("Revision 1") == 3
    assert "Superseded" in html and "Current" in html
    assert html.count('class="marking-banner" data-category="CUI"') == 3  # page + 2 rows
    assert html.count('class="marking-banner" data-category="FCI"') == 2  # page + 1 row
    assert 'data-category="Export-controlled"' not in html
    assert "Download all as one zip" in html
    assert not _rows()  # opening the page is not a download (Q8)


def test_documents_page_without_files(bid: User) -> None:
    html = _client(bid).get(PAGE).content.decode()
    assert "no files yet" in html and "Download all as one zip" not in html
