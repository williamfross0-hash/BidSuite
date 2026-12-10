"""B14: the Master Library: seed, browse, Copy into this bid, versions, Administrator publish
(design 4C, 1A; plan approved by the design owner 2026-11-27, Q1-Q10).

Done when: test_at_w3_template_copy ("Copying into a bid leaves the master unchanged and
stamps the version") and the library part of AT-G4, test_at_g4_library_part ("Skipping the
pack leaves no example items; loading it adds ... each labelled EXAMPLE"). The full AT-G4
(catalog, assemblies, units, sample bids) is written by the block that builds the last of
them (Q1). Reuses B13a's SAMPLE clamd, SampleHook and sign-in helpers. All data is SAMPLE.
"""

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest
import test_b13a_upload as b13a
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.forms.models import model_to_dict
from django.test import Client
from test_b11a_signin import _account, _full_sign_in
from test_b13a_upload import BID, EICAR, _client

from app.core.contracts import Role
from app.core.library import (
    LibraryRefused,
    LibrarySeedError,
    copy_into_bid,
    publish_version,
    seed_library,
)
from app.core.models import (
    AuditEvent,
    AuditKind,
    BidFile,
    ChangeLog,
    LibraryChangeRefused,
    LibraryCopy,
    LibraryEntry,
    LibraryFolder,
    LibraryVersion,
    User,
)

pytestmark = pytest.mark.django_db
bid = b13a.bid  # B13a fixtures: SAMPLE clamd, SampleHook, a team member, files root
clamd = b13a.clamd
MASTER = b"SAMPLE T8 RFI log template bytes"
PUBLISH = "/administration/library/publish/"


def _source(tmp_path: Path, *items: tuple[str, bytes, int, bool]) -> Path:
    """A SAMPLE library folder: (name, bytes, version, example) per entry."""
    source = tmp_path / "sample_library"
    source.mkdir(exist_ok=True)
    entries = []
    for name, data, version, example in items:
        file = f"v{version}-{name}"
        (source / file).write_bytes(data)
        entries.append(
            {
                "folder": LibraryFolder.ESTIMATING.value,
                "name": name,
                "file": file,
                "version": version,
                "sha256": hashlib.sha256(data).hexdigest(),
                "example": example,
            }
        )
    (source / "manifest.json").write_text(json.dumps({"entries": entries}))
    return source


def _seed_master(tmp_path: Path) -> LibraryEntry:
    seed_library(example_pack=False, source=_source(tmp_path, ("SAMPLE-T8.xlsx", MASTER, 1, False)))
    return LibraryEntry.objects.get(name="SAMPLE-T8.xlsx")


def _signed_in(name: str, role: Role = Role.USER) -> tuple[User, Client]:
    user, secret = _account(name, role=role)
    client = Client()
    assert _full_sign_in(client, user, secret)
    return user, client


def _copy_url(entry: LibraryEntry) -> str:
    return f"/bids/{BID}/library/{entry.entry_id}/copy/"


def _publish(client: Client, name: str, data: bytes, **fields: Any) -> Any:
    form: dict[str, Any] = {
        "folder": LibraryFolder.ESTIMATING.value,
        "attest_unclassified": "yes",
        **fields,
    }
    form["file"] = SimpleUploadedFile(name, data)
    return client.post(PUBLISH, form)


# --- AT-W3 ----------------------------------------------------------------------


def test_at_w3_template_copy(bid: User, tmp_path: Path) -> None:
    entry = _seed_master(tmp_path)
    version = entry.versions.get()
    master = tmp_path / version.path
    before = model_to_dict(version), master.read_bytes(), master.stat().st_mode

    response = _client(bid).post(_copy_url(entry))

    assert response.status_code == 302 and response["Location"] == f"/bids/{BID}/documents/"
    version.refresh_from_db()
    assert (model_to_dict(version), master.read_bytes(), master.stat().st_mode) == before
    stamp = LibraryCopy.objects.get()
    assert (stamp.bid_ref, stamp.version, stamp.copied_by) == (BID, version, str(bid.pk))
    row = stamp.bid_file
    assert (row.bid_ref, row.name, row.revision, row.sha256) == (
        BID,
        "SAMPLE-T8.xlsx",
        1,
        version.sha256,
    )
    stored = tmp_path / row.path
    assert stored.parent == tmp_path / BID and stored.read_bytes() == MASTER
    assert stored != master
    logged = ChangeLog.objects.filter(record_type="core.LibraryCopy", bid_id=BID)
    assert logged.filter(field="version", new=str(version.pk)).exists()


# --- AT-G4, library part ----------------------------------------------------------


def test_at_g4_library_part(bid: User, tmp_path: Path) -> None:
    source = _source(
        tmp_path,
        ("SAMPLE-T5.xlsx", b"SAMPLE T5", 1, False),
        ("SAMPLE-catalog.xlsx", b"SAMPLE example catalog", 1, True),
    )
    assert seed_library(example_pack=False, source=source) == 1
    assert not LibraryEntry.objects.filter(example=True).exists()
    page = _client(bid).get("/library/")
    assert b"SAMPLE-T5.xlsx" in page.content and b"EXAMPLE" not in page.content

    assert seed_library(example_pack=True, source=source) == 1
    example = LibraryEntry.objects.get(example=True)
    assert example.name == "SAMPLE-catalog.xlsx"
    page = _client(bid).get("/library/")
    assert b'class="example-label">EXAMPLE</span> SAMPLE-catalog.xlsx' in page.content


# --- seeding ----------------------------------------------------------------------


def test_seeding_again_adds_nothing(bid: User, tmp_path: Path) -> None:
    source = _source(tmp_path, ("SAMPLE-T1.xlsx", b"SAMPLE T1 v1", 1, False))
    assert seed_library(example_pack=False, source=source) == 1
    assert seed_library(example_pack=False, source=source) == 0
    assert LibraryVersion.objects.count() == 1


def test_seed_adds_later_versions_in_order(bid: User, tmp_path: Path) -> None:
    seed_library(example_pack=False, source=_source(tmp_path, ("SAMPLE-T2.xlsx", b"v1", 1, False)))
    source = _source(
        tmp_path, ("SAMPLE-T2.xlsx", b"v1", 1, False), ("SAMPLE-T2.xlsx", b"v2", 2, False)
    )
    assert seed_library(example_pack=False, source=source) == 1
    assert list(LibraryVersion.objects.order_by("version").values_list("version", flat=True)) == [
        1,
        2,
    ]


@pytest.mark.parametrize("fault", ["hash", "missing", "order", "outside", "folder"])
def test_seed_refuses_a_bad_manifest_and_seeds_nothing(
    bid: User, tmp_path: Path, fault: str
) -> None:
    source = _source(tmp_path, ("SAMPLE-T3.xlsx", b"SAMPLE T3", 1, False))
    manifest = json.loads((source / "manifest.json").read_text())
    row = manifest["entries"][0]
    if fault == "hash":
        row["sha256"] = "0" * 64
    elif fault == "missing":
        (source / row["file"]).unlink()
    elif fault == "order":
        row["version"] = 2
    elif fault == "outside":
        (tmp_path / "outside.xlsx").write_bytes(b"SAMPLE T3")
        row["file"] = "../outside.xlsx"
    else:
        row["folder"] = "SAMPLE unknown folder"
    (source / "manifest.json").write_text(json.dumps(manifest))
    with pytest.raises(LibrarySeedError):
        seed_library(example_pack=False, source=source)
    assert not LibraryEntry.objects.exists()


def test_seed_command(bid: User, tmp_path: Path) -> None:
    source = _source(tmp_path, ("SAMPLE-T9.xlsx", b"SAMPLE T9", 1, False))
    call_command("seed_library", "--source", str(source), "--example-pack")
    row = ChangeLog.objects.filter(record_type="core.LibraryVersion").first()
    assert row is not None and (row.source, row.reason) == ("system", "seed Master Library")


def test_shipped_manifest_loads(settings: Any, tmp_path: Path) -> None:
    """Q3: entries come from the owning blocks; B31a added the 76 form library files and
    B38b the blank takeoff workbook (B64c: its version 2, with the QA Checks answer rows)."""
    settings.BIDSUITE_FILES_ROOT = str(tmp_path)
    assert seed_library(example_pack=True) == 78
    assert seed_library(example_pack=True) == 0


# --- publish and newer versions --------------------------------------------------


def test_publish_adds_a_version_and_bids_are_offered_it(bid: User, tmp_path: Path) -> None:
    entry = _seed_master(tmp_path)
    member = _client(bid)
    member.post(_copy_url(entry))
    _, admin = _signed_in("b14-admin", Role.ADMINISTRATOR)

    response = _publish(admin, "SAMPLE-T8.xlsx", b"SAMPLE T8 version 2")

    assert response.status_code == 201
    assert list(entry.versions.order_by("version").values_list("version", flat=True)) == [1, 2]
    first = LibraryCopy.objects.get()
    assert first.version.version == 1  # the bid keeps the version it copied
    page = member.get(f"/bids/{BID}/documents/")
    assert b"this bid has template\n    version 1; version 2 is available" in page.content

    member.post(_copy_url(entry))
    files = list(BidFile.objects.order_by("revision"))
    assert [(f.revision, f.superseded) for f in files] == [(1, True), (2, False)]
    assert LibraryCopy.objects.get(bid_file=files[1]).version.version == 2
    assert b"is available" not in member.get(f"/bids/{BID}/documents/").content


def test_publish_a_new_master(bid: User) -> None:
    _, admin = _signed_in("b14-admin", Role.ADMINISTRATOR)
    response = _publish(
        admin, "SAMPLE-licensed.pdf", b"SAMPLE", folder=LibraryFolder.LICENSED_FORMS
    )
    assert response.status_code == 201
    version = LibraryVersion.objects.get()
    assert (version.entry.folder, version.version, version.published_by) == (
        LibraryFolder.LICENSED_FORMS,
        1,
        str(User.objects.get(username="sample-b14-admin").pk),
    )


@pytest.mark.parametrize(
    ("fields", "data", "status"),
    [
        ({"attest_unclassified": ""}, b"SAMPLE", 400),
        ({"folder": "SAMPLE unknown folder"}, b"SAMPLE", 400),
        ({}, EICAR, 400),
    ],
)
def test_publish_refusals_are_logged(
    bid: User, fields: dict[str, str], data: bytes, status: int
) -> None:
    _, admin = _signed_in("b14-admin", Role.ADMINISTRATOR)
    assert _publish(admin, "SAMPLE-T10.xlsx", data, **fields).status_code == status
    assert not LibraryVersion.objects.exists()
    event = AuditEvent.objects.get(kind=AuditKind.UPLOAD_REFUSED)
    assert event.detail["library"] is True


def test_only_administrators_publish(bid: User) -> None:
    assert _publish(_client(bid), "SAMPLE-T10.xlsx", b"SAMPLE").status_code == 403
    with pytest.raises(LibraryRefused) as refused:
        publish_version(
            bid, LibraryFolder.ESTIMATING, SimpleUploadedFile("SAMPLE.xlsx", b"S"), True
        )
    assert refused.value.status == 403
    assert not LibraryVersion.objects.exists()


# --- copy refusals and read-only masters ------------------------------------------


def test_copy_refusals(bid: User, tmp_path: Path) -> None:
    entry = _seed_master(tmp_path)
    _, outsider = _signed_in("b14-outsider")
    assert outsider.post(_copy_url(entry)).status_code == 403
    _, admin = _signed_in("b14-admin", Role.ADMINISTRATOR)
    assert admin.post(_copy_url(entry)).status_code == 403
    signed_out = Client().post(_copy_url(entry))
    assert signed_out.status_code == 302 and "/accounts/login/" in signed_out["Location"]
    member = _client(bid)
    assert member.post(f"/bids/{BID}/library/999999/copy/").status_code == 404

    master = tmp_path / entry.versions.get().path
    master.chmod(0o640)
    master.write_bytes(b"SAMPLE tampered")
    assert member.post(_copy_url(entry)).status_code == 500
    master.unlink()
    assert member.post(_copy_url(entry)).status_code == 500
    assert not BidFile.objects.exists() and not LibraryCopy.objects.exists()


def test_masters_versions_and_stamps_are_never_changed(bid: User, tmp_path: Path) -> None:
    entry = _seed_master(tmp_path)
    version = entry.versions.get()
    assert (tmp_path / version.path).stat().st_mode & 0o777 == 0o440
    stamp = copy_into_bid(bid, BID, entry.entry_id)
    for row in (version, stamp):
        with pytest.raises(LibraryChangeRefused):
            row.save()
        with pytest.raises(LibraryChangeRefused):
            row.delete()
    with pytest.raises(LibraryChangeRefused):
        entry.delete()


def test_browse_needs_sign_in_and_offers_no_master_download(bid: User, tmp_path: Path) -> None:
    _seed_master(tmp_path)
    response = Client().get("/library/")
    assert response.status_code == 302 and "/accounts/login/" in response["Location"]
    page = _client(bid).get("/library/")
    assert page.status_code == 200
    for folder in LibraryFolder.values:
        assert folder.encode() in page.content
    assert b"Copy into this bid" not in page.content and b"_library" not in page.content
    bid_page = _client(bid).get(f"/bids/{BID}/library/")
    assert b"Copy into this bid" in bid_page.content
    _, outsider = _signed_in("b14-outsider")
    assert outsider.get(f"/bids/{BID}/library/").status_code == 403
