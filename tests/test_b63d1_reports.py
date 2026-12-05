"""Block B63d1: bid-team reports B3 quote coverage and outreach log and B8 bid record pack
(design 7.9b B3 and B8, 4C Downloads, 11.6, 5.1; AT-RP11, AT-RP14). SAMPLE data only."""

import csv
import hashlib
import io
import zipfile
from datetime import date
from pathlib import Path

import pytest
from django.urls import reverse
from django.utils import timezone
from openpyxl import load_workbook
from pytest_django.fixtures import Settings as SettingsWrapper
from test_b17b_wizard import _client
from test_b18a_steps import Team, _bid
from test_b18a_steps import team as team
from test_b19a_grids import _file
from test_b22_quotes import _quote
from test_b62a_home import _stored
from test_b62c_reports import _cui

from app.core.models import BidFile, DownloadLog, Outcome
from app.estimating import coverage, quotes, recordpack, reports
from app.estimating.models import Bid, ReportRun, SubInvitation
from app.estimating.reports import ReportRefused, money_text

pytestmark = pytest.mark.django_db


def _invite(bid: Bid, team: Team, inv_id: str, package: str, **kw: object) -> None:
    SubInvitation(bid=bid, invitation_id=inv_id, package=package, vendor=f"SAMPLE vendor {inv_id}",
                  invited_on=date(2027, 1, 5), created_by=team.estimator, **kw).save()  # fmt: skip


def _coverage_bid(team: Team, bid_no: str) -> Bid:
    """SAMPLE: two packages, four invitations (each response kind), one quote linked to an
    invitation and one T7 quote with no invitation."""
    bid = _bid(team, bid_no)
    _quote(bid, team, "LV-001", _file(bid, "SAMPLE q1.pdf", team.estimator).file_id,
           work_package="SAMPLE Piping")  # fmt: skip
    _quote(bid, team, "LV-002", _file(bid, "SAMPLE q2.pdf", team.estimator).file_id,
           work_package="SAMPLE Insulation", original_amount="")  # fmt: skip
    _invite(bid, team, "I-1", "SAMPLE Piping", method="Email", contact="SAMPLE estimator one",
            outreach_category="SAMPLE Small business (SBA)", response="Quoted",
            quote_id="LV-001")  # fmt: skip
    _invite(bid, team, "I-2", "SAMPLE Piping", method="Phone", outreach_category="SAMPLE WOSB",
            response="Declined", decline_reason="SAMPLE no capacity")  # fmt: skip
    _invite(bid, team, "I-3", "SAMPLE Valves", response="No response")
    _invite(bid, team, "I-4", "SAMPLE Valves", outreach_category="SAMPLE HUBZone")
    return bid


def test_at_rp11_coverage_and_outreach(team: Team) -> None:
    """AT-RP11: every invitation recorded for a package appears with its response and any quote
    received; outreach categories are shown as recorded; Unknown is never zero (5.1)."""
    bid = _coverage_bid(team, "B63D1-C")
    table = coverage.coverage(team.estimator, bid, {})
    by_id = {r[1]: r for r in table.rows if r[1]}
    assert set(by_id) == {"I-1", "I-2", "I-3", "I-4"}
    head = coverage.HEADERS
    col = {h: i for i, h in enumerate(head)}
    q1 = quotes.leveled(bid.quote_levels.get(level_id="LV-001"))
    i1 = by_id["I-1"]
    assert (i1[col["Package"]], i1[col["Response"]], i1[col["Quote ID"]]) == (
        "SAMPLE Piping", "Quoted", "LV-001")  # fmt: skip
    assert i1[col["Original amount"]] == "10000.00"
    assert i1[col["Leveled amount"]] == money_text(q1)
    assert i1[col["Outreach category"]] == "SAMPLE Small business (SBA)"
    i2 = by_id["I-2"]
    assert (i2[col["Response"]], i2[col["Decline reason"]]) == ("Declined", "SAMPLE no capacity")
    assert i2[col["Contact"]] == "Unknown" and i2[col["Outreach category"]] == "SAMPLE WOSB"
    assert by_id["I-3"][col["Response"]] == "No response"
    assert by_id["I-4"][col["Response"]] == coverage.NO_RESPONSE_RECORDED
    assert by_id["I-4"][col["Outreach category"]] == "SAMPLE HUBZone"
    assert by_id["I-3"][col["Outreach category"]] == ""  # as recorded: blank, not mapped
    loose = [r for r in table.rows if r[col["Vendor"]] == coverage.NO_INVITATION]
    assert len(loose) == 1 and loose[0][col["Quote ID"]] == "LV-002"
    assert loose[0][col["Original amount"]] == "Unknown"  # never 0.00 (5.1)
    totals = dict(table.totals)
    assert totals["Package SAMPLE Piping"] == (
        "2 invited, 1 Quoted, 1 Declined, 0 No response, 0 Unknown"
    )
    assert totals["Package SAMPLE Valves"] == (
        "2 invited, 0 Quoted, 0 Declined, 1 No response, 1 Unknown"
    )
    assert totals["Outreach category: SAMPLE WOSB"] == "1"
    assert totals["Quotes with no invitation recorded"] == "1"

    _, data, name = reports.run_bid(team.estimator, bid, "B3", "xlsx", {})
    assert name.endswith(".xlsx")
    sheet = load_workbook(io.BytesIO(data))["Quote coverage and outreach"]
    cells = [
        tuple("" if v is None else str(v) for v in r) for r in sheet.iter_rows(values_only=True)
    ]
    assert cells[0] == head and by_id["I-1"] in cells and by_id["I-4"] in cells
    pdf_html = reports.html(table, timezone.now())
    assert "SAMPLE HUBZone" in pdf_html and coverage.NO_RESPONSE_RECORDED in pdf_html
    _, pdf, _ = reports.run_bid(team.estimator, bid, "B3", "pdf", {})
    assert pdf.startswith(b"%PDF")
    assert ReportRun.objects.filter(report="B3", user=team.estimator).count() == 2
    with pytest.raises(ReportRefused, match="open the bid"):
        reports.run_bid(team.outsider, bid, "B3", "xlsx", {})
    with pytest.raises(ReportRefused, match="downloads as Zip"):
        reports.run_bid(team.estimator, bid, "B8", "pdf", {})


def _manifest(data: bytes) -> tuple[list[str], list[dict[str, str]]]:
    rows = list(csv.reader(io.StringIO(data.decode("utf-8"))))
    at = rows.index(list(recordpack.MANIFEST_HEADERS))
    head = [r[0] for r in rows[:at]]
    return head, [dict(zip(recordpack.MANIFEST_HEADERS, r, strict=True)) for r in rows[at + 1 :]]


def test_at_rp14_bid_record_pack(team: Team, tmp_path: Path, settings: SettingsWrapper) -> None:
    """AT-RP14: the manifest lists every file of the bid with a hash that matches the file and
    its retention end date; the download is permission-checked and logged (4C)."""
    settings.BIDSUITE_FILES_ROOT = str(tmp_path)
    bid = _cui(team, "B63D1-P")
    first = _stored(bid, tmp_path, "SAMPLE drawing.pdf", b"SAMPLE rev 1", team.estimator, "CUI")
    first.superseded = True
    first.save()
    second = BidFile.objects.create(
        bid_ref=str(bid.bid_id), name="SAMPLE drawing.pdf", revision=2,
        sha256=hashlib.sha256(b"SAMPLE rev 2").hexdigest(), size=12,
        uploaded_by=str(team.estimator.pk), path=f"{bid.bid_id}/rev2", categories=["CUI"],
    )  # fmt: skip
    (tmp_path / str(bid.bid_id) / "rev2").write_bytes(b"SAMPLE rev 2")
    _stored(bid, tmp_path, "SAMPLE notes.txt", b"SAMPLE notes", team.estimator)

    run, handle, name = recordpack.run_pack(team.estimator, bid)
    with handle:
        data = handle.read()
    assert name.endswith(".zip") and run.format == "zip"
    assert run.file_sha256 == hashlib.sha256(data).hexdigest()
    archive = zipfile.ZipFile(io.BytesIO(data))
    head, lines = _manifest(archive.read("MANIFEST.csv"))
    assert head[0] == "Marking: CUI" and "CUI" in archive.read("MARKING.txt").decode()
    registered = list(BidFile.objects.filter(bid_ref=str(bid.bid_id)))
    assert len(registered) == 3 and len(lines) == 4  # three file revisions + the records
    for line in lines:
        member = archive.read(line["File"])
        assert hashlib.sha256(member).hexdigest() == line["SHA-256"]
        assert line["Retention end date"].startswith("Unknown – the retention clock has not")
    for row in registered:
        match = [x for x in lines if x["SHA-256"] == row.sha256]
        assert len(match) == 1 and f"revision {row.revision}" in match[0]["Version"]
    assert {x["Marking"] for x in lines if "drawing" in x["File"]} == {"CUI"}
    assert any(x["File"].startswith("records/Bid_Raw_Data_") for x in lines)
    assert any("(Superseded)" in x["Version"] for x in lines) and second.revision == 2
    log = DownloadLog.objects.get(file_ref=f"report:B8:{run.run_id}")
    assert log.outcome == Outcome.ALLOWED and log.bid_id == str(bid.bid_id)
    assert {f["file_id"] for f in log.detail["files"]} == {r.file_id for r in registered}

    with pytest.raises(ReportRefused, match="not on the bid team"):
        recordpack.run_pack(team.outsider, bid)
    refused = DownloadLog.objects.get(file_ref=f"report:B8:{bid.bid_id}")
    assert refused.outcome == Outcome.REFUSED
    (tmp_path / str(bid.bid_id) / "rev2").write_bytes(b"SAMPLE changed")
    with pytest.raises(ReportRefused, match="does not match its hash"):
        recordpack.run_pack(team.estimator, bid)
    assert ReportRun.objects.filter(report="B8").count() == 1


def test_b63d1_bid_reports_page(team: Team, tmp_path: Path, settings: SettingsWrapper) -> None:
    """The bid Reports page runs B3 (Excel, PDF) and B8 (zip) for the bid team; outsiders 403."""
    settings.BIDSUITE_FILES_ROOT = str(tmp_path)
    bid = _coverage_bid(team, "B63D1-G")
    url = reverse("bid_reports", args=[bid.bid_id])
    client = _client(team.estimator, team.estimator_secret)
    page = client.get(url).content.decode()
    assert "Quote coverage and outreach log" in page and "Bid record pack" in page
    assert "Addenda impact" in page and 'value="zip"' in page
    got = client.get(url, {"report": "B3", "format": "xlsx"})
    assert got.status_code == 200 and got["Content-Disposition"].endswith('.xlsx"')
    bad = client.get(url, {"report": "B8", "format": "pdf"})
    assert bad.status_code == 400 and "downloads as Zip" in bad.content.decode()
    missing = client.get(url, {"report": "B8", "format": "zip"})  # SAMPLE quote files not on disk
    assert missing.status_code == 400 and "does not match its hash" in missing.content.decode()
    bid2 = _bid(team, "B63D1-G2")
    _stored(bid2, tmp_path, "SAMPLE spec.pdf", b"SAMPLE spec", team.estimator)
    url2 = reverse("bid_reports", args=[bid2.bid_id])
    pack = client.get(url2, {"report": "B8", "format": "zip"})
    assert pack.status_code == 200 and pack["Content-Type"] == "application/zip"
    body = b"".join(pack.streaming_content)  # type: ignore[attr-defined]
    assert "MANIFEST.csv" in zipfile.ZipFile(io.BytesIO(body)).namelist()
    assert _client(team.outsider, team.outsider_secret).get(url2).status_code == 403
