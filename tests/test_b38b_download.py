"""B38b: Download takeoff workbook (design 8.5 file name and logged hash, 8.7, 4C, 6.1, 5.3).

Done when: a bid team member downloads the workbook from the Takeoff page, the download is
logged with its hash, and the file name follows 8.5
(test_done_when_download_logged_with_hash). SAMPLE bids only (B38a/B37 helpers).
"""

import hashlib
import io
import json
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest
from django.test import Client
from django.urls import reverse
from django.utils import timezone
from openpyxl import load_workbook
from test_b17b_wizard import _client
from test_b18a_steps import Team
from test_b34_takeoff import team  # noqa: F401
from test_b37_qa import later_checks  # noqa: F401
from test_b38a_workbook import SHEETS, _bid

from app.core.library import library_source, seed_library
from app.core.models import DownloadLog, LibraryEntry, LibraryFolder
from app.estimating.models import Bid
from app.exports.xlsx import read_workbook
from app.rules.status import TakeoffStatus
from app.takeoff import download, workbook
from app.takeoff.models import TakeoffWorkbookStatus

BLANK = "takeoff/Takeoff_Workbook_Blank.xlsx"


def _url(bid: Bid) -> str:
    return reverse("takeoff_workbook_download", args=[bid.bid_id])


def _logs(bid: Bid) -> list[DownloadLog]:
    return list(DownloadLog.objects.filter(bid_id=str(bid.bid_id)).order_by("download_id"))


@pytest.mark.django_db
@pytest.mark.usefixtures("later_checks")
def test_done_when_download_logged_with_hash(team: Team) -> None:  # noqa: F811
    bid, _run, _hidden = _bid(team)
    page = _client(team.estimator, team.estimator_secret).get(
        reverse("takeoff_page", args=[bid.bid_id])
    )
    assert f'href="{_url(bid)}"' in page.content.decode()  # the Takeoff page's action
    assert "Download takeoff workbook" in page.content.decode()

    response = _client(team.estimator, team.estimator_secret).get(_url(bid))
    assert response.status_code == 200
    data = response.content
    day = timezone.localdate().isoformat()
    name = download.file_name(bid)
    assert name == f"Takeoff_{bid.name}_{day}.xlsx".replace(" ", "_")
    assert response["Content-Disposition"] == f'attachment; filename="{name}"'
    assert load_workbook(io.BytesIO(data)).sheetnames == SHEETS

    sha256 = hashlib.sha256(data).hexdigest()
    log = _logs(bid)[-1]
    assert (log.outcome, log.person, log.file_ref) == (
        "Allowed",
        str(team.estimator.pk),
        f"workbook:takeoff:{bid.bid_id}",
    )
    assert log.detail["sha256"] == sha256 and log.detail["name"] == name
    assert log.detail["label"] == "READY FOR QUOTING" and log.detail["status_stored"] is True
    assert log.detail["template_version"] == workbook.TEMPLATE_VERSION

    # 5.3: a READY export stores READY FOR QUOTING, with the hash of that file.
    stored = TakeoffWorkbookStatus.objects.get(bid=bid)
    assert (stored.status, stored.ready_sha256) == (TakeoffStatus.READY.value, sha256)
    assert download.stored_status(bid) is TakeoffStatus.READY

    again = _client(team.estimator, team.estimator_secret).get(_url(bid))
    assert _logs(bid)[-1].detail["status_stored"] is False  # already READY: no second row
    assert _logs(bid)[-1].detail["sha256"] == hashlib.sha256(again.content).hexdigest()
    assert TakeoffWorkbookStatus.objects.filter(bid=bid).count() == 1


@pytest.mark.django_db
def test_draft_export_stores_nothing_and_refusals_are_logged(team: Team) -> None:  # noqa: F811
    """Without the later checks the label is DRAFT: nothing is stored. Signed-out visitors
    and Administrators are refused, and each refusal is logged (11.1)."""
    bid, _run, _hidden = _bid(team)
    response = _client(team.estimator, team.estimator_secret).get(_url(bid))
    assert response.status_code == 200
    assert _logs(bid)[-1].detail["label"] == "DRAFT, NOT READY FOR QUOTING"
    assert not TakeoffWorkbookStatus.objects.filter(bid=bid).exists()
    assert download.stored_status(bid) is TakeoffStatus.DRAFT

    assert Client().get(_url(bid)).status_code == 302
    assert _client(team.admin, team.admin_secret).get(_url(bid)).status_code == 403
    assert _client(team.estimator, team.estimator_secret).post(_url(bid)).status_code == 405
    refused = [log.detail["reason"] for log in _logs(bid) if log.outcome == "Refused"]
    assert refused == ["signed out", "not on the bid team"]


def test_file_name_follows_8_5() -> None:
    day = date(2026, 12, 9)

    def named(text: str) -> str:
        return download.file_name(cast(Bid, SimpleNamespace(name=text)), day)

    assert named("SAMPLE Pump Station") == "Takeoff_SAMPLE_Pump_Station_2026-12-09.xlsx"
    assert named("SAMPLE Bid 2026-12-09") == "Takeoff_SAMPLE_Bid_2026-12-09.xlsx"  # no repeat
    assert named('SAMPLE A/B: "x"') == "Takeoff_SAMPLE_A_B___x__2026-12-09.xlsx"


def _structure(data: bytes) -> list[tuple[str, tuple[str, ...]]]:
    book = read_workbook(data)
    return [(s.name, s.headers) for s in book.sheets]


@pytest.mark.django_db
def test_blank_copy_in_master_library(settings: Any, tmp_path: Path) -> None:
    """4C/8.7: the blank sits in the Master Library's Takeoff folder; it is the current
    template (same sheets and headers as blank_workbook()) and names no bid."""
    manifest = json.loads((library_source() / "manifest.json").read_text(encoding="utf-8"))
    entry = next(e for e in manifest["entries"] if e["file"] == BLANK)
    assert entry["folder"] == LibraryFolder.TAKEOFF.value and not entry["example"]
    shipped = (library_source() / BLANK).read_bytes()
    assert _structure(shipped) == _structure(workbook.blank_workbook())
    book = read_workbook(shipped)
    assert book.meta["kind"] == workbook.KIND and book.meta["bid_ref"] == ""
    assert book.meta["template_version"] == workbook.TEMPLATE_VERSION
    raw = load_workbook(io.BytesIO(shipped))
    assert raw.sheetnames == SHEETS
    assert raw["Takeoff Detail"]["S2"].value == workbook.S_FORMULA.format(r=2)
    assert raw["Summary"]["B7"].value == "DRAFT, NOT READY FOR QUOTING"

    settings.BIDSUITE_FILES_ROOT = str(tmp_path)
    seed_library(example_pack=False)
    seeded = LibraryEntry.objects.get(folder=LibraryFolder.TAKEOFF, name=entry["name"])
    latest = seeded.latest()
    assert latest is not None and latest.sha256 == entry["sha256"]
