"""B31a: form library register seeding and SF 30 import / amendment acknowledgments
(design 7.10, 4C, 7.3; split of B31 under the standing approval 2026-12-07).

Done when (B31a): test_b31a_register_seeded_with_edition_source_and_status and
test_b31a_sf30_import_records_addendum_and_acknowledgment. AT-F1 (SF 1442 offer fill:
"every SF 30 acknowledged; signature left blank") is B31b's, built on these rows.
SF 30 files in tests are the shipped blank SF 30 filled with SAMPLE values. All data is SAMPLE.
"""

import hashlib
import json
import shutil
from collections.abc import Iterator
from datetime import date
from io import BytesIO
from pathlib import Path
from typing import Any

import pytest
from django.conf import settings
from openpyxl import load_workbook
from pypdf import PdfReader, PdfWriter
from test_b18a_steps import Team, _bid

from app.core.library import library_source
from app.core.models import BidFile, LibraryEntry, LibraryVersion, User
from app.estimating import steps
from app.estimating.contracts import BidType, FundingSource, RoutingAnswers
from app.estimating.models import Bid, ChangeTrigger
from app.forms.contracts import FILE_STATUSES, FormRefused, FormSeedError, FormStatus
from app.forms.models import AmendmentAck, FormChangeRefused, FormRecord
from app.forms.register import read_register, seed_forms
from app.forms.sf30 import acknowledge, import_sf30, read_sf30, unacknowledged
from app.rules.contracts import Marker
from app.rules.tracked import TrackedDate

pytestmark = pytest.mark.django_db
REPO = Path(__file__).resolve().parent.parent
FORMS = library_source() / "forms"
SF30 = FORMS / "Federal" / "SF_30_SF30-16c.pdf"
SF24 = FORMS / "Federal" / "SF_24_SF24-23a.pdf"
ROWS, FILE_ROWS = 141, 76  # register rows; Downloaded (56) + Original template (20)


@pytest.fixture
def team(settings: Any, tmp_path: Path) -> Iterator[Team]:
    settings.BIDSUITE_FILES_ROOT = str(tmp_path / "files")
    yield Team()


def _federal(team: Team, bid_no: str) -> Bid:
    """B18a's SAMPLE bid with Direct federal funding (bid type Federal)."""
    routing = RoutingAnswers(FundingSource.DIRECT_FEDERAL, defense_buyer=False, dfars_clauses=False)
    bid = _bid(team, bid_no, routing=routing)
    assert bid.bid_type == BidType.FEDERAL
    return bid


def _sf30(number: str, effective: str) -> bytes:
    """The shipped blank SF 30 with SAMPLE items 2, 3 and 9A."""
    writer = PdfWriter(clone_from=PdfReader(SF30))
    values = {"AmendmentNo[0]": number, "EffectiveDate[0]": effective,
              "AmendmentNo[1]": "SAMPLE-SOL-0001"}  # fmt: skip
    writer.update_page_form_field_values(writer.pages[0], values, auto_regenerate=False)
    out = BytesIO()
    writer.write(out)
    return out.getvalue()


def _stored(bid: Bid, name: str, data: bytes, by: User) -> BidFile:
    """A SAMPLE bid file stored where B13a stores uploads (<files root>/<bid>/<sha256>)."""
    sha = hashlib.sha256(data).hexdigest()
    folder = Path(str(settings.BIDSUITE_FILES_ROOT))
    (folder / str(bid.bid_id)).mkdir(parents=True, exist_ok=True)
    (folder / str(bid.bid_id) / sha).write_bytes(data)
    return BidFile.objects.create(bid_ref=str(bid.bid_id), name=name, revision=1, sha256=sha,
                                  size=len(data), uploaded_by=str(by.pk),
                                  path=f"{bid.bid_id}/{sha}")  # fmt: skip


# --- register and library ---------------------------------------------------------


def test_b31a_library_copy_matches_the_package() -> None:
    """library/forms is docs/form_library byte for byte, and the manifest lists exactly
    the register's file rows with the register's hashes."""
    package = REPO / "docs" / "form_library"
    ours = sorted(p.relative_to(FORMS) for p in FORMS.rglob("*") if p.is_file())
    theirs = sorted(p.relative_to(package) for p in package.rglob("*") if p.is_file())
    assert ours == theirs
    assert all((FORMS / p).read_bytes() == (package / p).read_bytes() for p in ours)
    manifest = json.loads((library_source() / "manifest.json").read_text(encoding="utf-8"))
    listed = {  # other blocks' masters (B38b takeoff blank) are not form library files
        (e["file"], e["sha256"]) for e in manifest["entries"] if e["file"].startswith("forms/")
    }
    rows = read_register()
    assert listed == {(f"forms/{r.file}", r.sha256) for r in rows if r.status in FILE_STATUSES}


def test_b31a_register_seeded_with_edition_source_and_status(team: Team) -> None:
    assert seed_forms() == ROWS
    assert seed_forms() == 0  # seeding again adds nothing
    assert FormRecord.objects.count() == ROWS
    sf1442 = FormRecord.objects.get(form_no="SF 1442")
    assert (sf1442.form_id, sf1442.edition, sf1442.edition_m, sf1442.status) == (
        "FL-010",
        "STANDARD FORM 1442 (REV. 12/2022)",
        "Not verified",
        "Downloaded",
    )
    assert sf1442.source_url.startswith("https://www.gsa.gov/")
    assert sf1442.library_entry is not None
    version = sf1442.library_entry.latest()
    assert version is not None and version.sha256 == sf1442.sha256
    assert (sf1442.library_entry.folder, sf1442.library_entry.name) == (
        "Federal forms",
        "SF_1442_SF1442-22.pdf",
    )
    filed = FormRecord.objects.exclude(library_entry=None)
    assert filed.count() == FILE_ROWS
    assert set(filed.values_list("status", flat=True)) == {"Downloaded", "Original template"}
    for row in FormRecord.objects.filter(library_entry=None):  # records with no file
        assert row.status in (FormStatus.LINK_ONLY, FormStatus.LICENCE_REQUIRED)
        assert (row.file, row.sha256) == ("", "")
    template = FormRecord.objects.get(form_id="FL-122")
    assert template.library_entry is not None
    assert template.library_entry.folder == "Form templates"
    assert set(FormRecord.objects.values_list("edition_m", flat=True)) == {"Not verified"}


def test_b31a_seed_refuses_a_changed_file_and_seeds_nothing(team: Team, tmp_path: Path) -> None:
    source = tmp_path / "library"
    shutil.copytree(library_source(), source)
    target = source / "forms" / "Federal" / "SF_24_SF24-23a.pdf"
    target.write_bytes(target.read_bytes() + b"\n% SAMPLE change")
    with pytest.raises(FormSeedError, match="FL-002: SHA-256 does not match the register"):
        seed_forms(source=source)
    assert (FormRecord.objects.count(), LibraryEntry.objects.count()) == (0, 0)


def test_b31a_seed_refuses_a_register_row_without_its_file(team: Team, tmp_path: Path) -> None:
    source = tmp_path / "library"
    shutil.copytree(library_source(), source)
    book = load_workbook(source / "forms" / "00_Form_Library_Register.xlsx")
    sheet = book["Register"]
    sheet["N2"] = None  # FL-001 "File in package" emptied, status still Downloaded
    book.save(source / "forms" / "00_Form_Library_Register.xlsx")
    with pytest.raises(FormSeedError, match="FL-001"):
        seed_forms(source=source)
    assert FormRecord.objects.count() == 0


def test_b31a_register_rows_are_never_changed(team: Team) -> None:
    seed_forms()
    row = FormRecord.objects.get(form_id="FL-010")
    row.edition = "SAMPLE edition"
    with pytest.raises(FormChangeRefused):
        row.save()
    with pytest.raises(FormChangeRefused):
        row.delete()
    assert LibraryVersion.objects.filter(sha256=row.sha256).count() == 1


# --- SF 30 import and acknowledgments ----------------------------------------------


def test_b31a_read_sf30_items() -> None:
    fields = read_sf30(_sf30("SAMPLE-0001", "11/30/2026"))
    assert (fields.amendment_no, fields.effective_date, fields.solicitation_no) == (
        "SAMPLE-0001",
        date(2026, 11, 30),
        "SAMPLE-SOL-0001",
    )
    assert read_sf30(_sf30("SAMPLE-0002", "not a date")).effective_date is None
    with pytest.raises(FormRefused, match="not an SF 30"):
        read_sf30(SF24.read_bytes())
    with pytest.raises(FormRefused, match="not a readable PDF"):
        read_sf30(b"SAMPLE not a PDF")


def test_b31a_sf30_import_records_addendum_and_acknowledgment(team: Team) -> None:
    bid = _federal(team, "SAMPLE-B31-001")
    file = _stored(bid, "SAMPLE-SF30-0001.pdf", _sf30("SAMPLE-0001", "11/30/2026"), team.estimator)

    change = import_sf30(bid, str(file.file_id), by=team.estimator)

    assert change.trigger == ChangeTrigger.ADDENDUM.value
    assert bid.changes.filter(trigger=ChangeTrigger.ADDENDUM.value).count() == 1
    assert "SAMPLE-0001" in change.detail and str(file.file_id) in change.detail
    ack = AmendmentAck.objects.get(change=change)
    on: TrackedDate = getattr(ack, "amendment_date")  # noqa: B009
    assert (ack.amendment_no, on.value, on.marker, ack.sf30_file_id) == (
        "SAMPLE-0001",
        date(2026, 11, 30),
        Marker.NONE,
        str(file.file_id),
    )
    assert unacknowledged(bid) == []
    with pytest.raises(FormRefused, match="already acknowledged"):
        import_sf30(bid, str(file.file_id), by=team.estimator)
    with pytest.raises(FormChangeRefused):
        ack.delete()


def test_b31a_sf30_import_refusals(team: Team) -> None:
    bid = _federal(team, "SAMPLE-B31-002")
    sf24 = _stored(bid, "SAMPLE-SF24.pdf", SF24.read_bytes(), team.estimator)
    blank = _stored(bid, "SAMPLE-SF30-blank.pdf", _sf30("", ""), team.estimator)
    good = _stored(bid, "SAMPLE-SF30-0003.pdf", _sf30("SAMPLE-0003", ""), team.estimator)
    with pytest.raises(FormRefused, match="not an SF 30"):
        import_sf30(bid, str(sf24.file_id), by=team.estimator)
    with pytest.raises(FormRefused, match="no amendment number"):
        import_sf30(bid, str(blank.file_id), by=team.estimator)
    with pytest.raises(FormRefused, match="current file of this bid"):
        import_sf30(bid, "999999", by=team.estimator)
    with pytest.raises(FormRefused, match="bid team"):
        import_sf30(bid, str(good.file_id), by=team.outsider)
    commercial = _bid(team, "SAMPLE-B31-004")  # B18a: Private funding, Commercial
    other = _stored(commercial, "SAMPLE-SF30-0004.pdf", _sf30("SAMPLE-0004", ""), team.estimator)
    with pytest.raises(FormRefused, match="Federal and Defense"):
        import_sf30(commercial, str(other.file_id), by=team.estimator)
    assert not AmendmentAck.objects.exists()
    assert not bid.changes.filter(trigger=ChangeTrigger.ADDENDUM.value).exists()


def test_b31a_hand_recorded_addendum_is_acknowledged(team: Team) -> None:
    bid = _federal(team, "SAMPLE-B31-003")
    change = steps.record_change(bid.bid_id, ChangeTrigger.ADDENDUM.value,
                                 by=str(team.estimator.pk), detail="SAMPLE addendum 1")  # fmt: skip
    assert unacknowledged(bid) == [change]
    with pytest.raises(FormRefused, match="bid team"):
        acknowledge(change, "SAMPLE-A1", None, by=team.outsider)
    with pytest.raises(FormRefused, match="amendment number"):
        acknowledge(change, "  ", None, by=team.estimator)

    acknowledge(change, "SAMPLE-A1", None, by=team.estimator)

    ack = AmendmentAck.objects.get(change=change)
    on: TrackedDate = getattr(ack, "amendment_date")  # noqa: B009
    assert (ack.amendment_no, on.marker, on.value, ack.sf30_file_id) == (
        "SAMPLE-A1",
        Marker.UNKNOWN,
        None,
        "",
    )
    assert unacknowledged(bid) == []
    with pytest.raises(FormRefused, match="already acknowledged"):
        acknowledge(change, "SAMPLE-A2", date(2026, 12, 1), by=team.estimator)
    ack.amendment_no = "SAMPLE-A9"
    with pytest.raises(FormChangeRefused):
        ack.save()
    wage = steps.record_change(bid.bid_id, ChangeTrigger.WAGE_CHANGE.value,
                               by=str(team.estimator.pk), detail="SAMPLE wage change")  # fmt: skip
    with pytest.raises(FormRefused, match="only an addendum"):
        acknowledge(wage, "SAMPLE-W1", None, by=team.estimator)
