"""B26c1: Bid Raw Data export, first part (design 7.9a, 4C, 5.1). SAMPLE data only.

Done when (this part): the front sheets (Read Me, Bid Header, Company and Registration, Bid
Team, Approvals, Gates) come first, then the B26a/B26b T1–T12 sheets with their live
formulas, the T6 Price Check and the Lists; values keep their markers (Unknown is a word,
never 0); the file is export only; a CUI or FCI bid carries the marking banner on every
sheet; the download is logged, allowed or refused. AT-E17 is completed by B26c2.
"""

import io
from collections.abc import Callable
from contextlib import AbstractContextManager
from typing import Any

import pytest
from django.urls import reverse
from openpyxl import load_workbook
from test_b17b_wizard import _client
from test_b18a_steps import Team, _bid
from test_b21a_markups import team as team  # noqa: PLC0414
from test_b26b_live_formulas import Book, _sample

from app.core.models import DownloadLog
from app.estimating import rawdata
from app.estimating.markups import price_summary
from app.estimating.typedsnapshots import say
from app.estimating.workbook import ImportRefused, apply_book
from app.exports.xlsx import read_workbook
from app.rules.categories import InformationCategory

pytestmark = pytest.mark.django_db
Commit = Callable[..., AbstractContextManager[Any]]
FRONT = ["Read Me", "Bid Header", "Company and Registration", "Bid Team, Approvals, Gates"]


def _rows(ws: Any) -> dict[str, tuple[Any, ...]]:
    """Item → the row's cells (first column as key; later duplicates are kept apart)."""
    found: dict[str, tuple[Any, ...]] = {}
    for line in ws.iter_rows(min_row=2, values_only=True):
        key = str(line[0])
        while key in found:
            key += "+"
        found[key] = line
    return found


def _banner(ws: Any) -> tuple[str | None, str | None]:
    """The centre header and footer text of a sheet (the print marking banner)."""
    return ws.oddHeader.center.text, ws.oddFooter.center.text


def test_b26c1_sheets_in_order_with_markers(team: Team) -> None:
    bid = _sample(team, "SAMPLE-B26C1-1")
    data = rawdata.export_raw_data(bid, team.estimator.username)
    wb = load_workbook(io.BytesIO(data))
    names = wb.sheetnames
    assert names[:4] == FRONT
    assert names.index("T1 Compliance matrix") == 4
    assert names.index("T5 Estimate") < names.index("T6 Price Check") < names.index("Lists")
    assert wb["_bidsuite"].sheet_state == "hidden"

    header = _rows(wb["Bid Header"])
    assert header["Bid number"][1] == "SAMPLE-B26C1-1"
    assert header["Bid version"][1] == "1"
    lim = header["Limitations-on-subcontracting category and cap"]
    assert lim[1:4] == ("Unknown", "Unknown", rawdata.NOT_HELD)
    assert header["Evaluated price rule"][1] == "Unknown"  # blank routing value, never ""
    price = price_summary(bid).price
    assert header["Selling price (offer total)"][1] == say(price.rounded())
    for sheet in ("Bid Header", "Company and Registration"):
        for line in _rows(wb[sheet]).values():
            if line[2] == "Unknown":
                assert line[1] == "Unknown" or str(line[1]).startswith("Unknown"), line
            assert line[1] not in (None, "", 0, "0"), line  # never blank, never zero
    assert header["Selling price (offer total)"][4] == "calculated"
    company = _rows(wb["Company and Registration"])
    assert company["UEI"][1] == "Unknown"  # no registration recorded for the SAMPLE unit
    assert company["Record retention (Q33)"][1] != "Unknown"
    team_rows = _rows(wb["Bid Team, Approvals, Gates"])
    assert any(k.startswith("Gate") and "G-1 " in str(v[1]) for k, v in team_rows.items())
    assert any(k.startswith("Release check (T12)") for k in team_rows)
    assert "Bid status" in team_rows

    # T1–T12 exactly as the estimate workbook: live formulas and the T6 Price Check.
    t5 = wb["T5 Estimate"]
    assert any(str(c.value).startswith("=") for row in t5.iter_rows(min_row=2) for c in row)
    book = Book(data)  # the selling-price line, worked out from the T5 and T6 sheets
    assert book.value("T6 Price Check", 9, 4) == "Matches"


def test_b26c1_export_only(team: Team) -> None:
    """The 7.9 import refuses a Bid Raw Data file (7.9a: not an import path)."""
    bid = _sample(team, "SAMPLE-B26C1-2")
    book = read_workbook(rawdata.export_raw_data(bid, team.estimator.username))
    assert book.meta["kind"] == rawdata.KIND
    with pytest.raises(ImportRefused):
        apply_book(bid, book, team.estimator)


def test_b26c1_marking_banner_on_every_sheet(team: Team) -> None:
    marked = _bid(
        team,
        "SAMPLE-B26C1-3",
        categories=frozenset({InformationCategory.CUI, InformationCategory.FCI}),
    )
    wb = load_workbook(io.BytesIO(rawdata.export_raw_data(marked, team.estimator.username)))
    for ws in wb.worksheets:
        assert _banner(ws) == ("CUI / FCI", "CUI / FCI"), ws.title
    assert wb["Read Me"]["A2"].value == "Marking" and wb["Read Me"]["B2"].value == "CUI / FCI"

    plain = _bid(team, "SAMPLE-B26C1-4")
    wb = load_workbook(io.BytesIO(rawdata.export_raw_data(plain, team.estimator.username)))
    assert all(_banner(ws) == (None, None) for ws in wb.worksheets)
    assert wb["Read Me"]["A2"].value == "What this file is"


def test_b26c1_download_logged(team: Team, django_capture_on_commit_callbacks: Commit) -> None:
    bid = _bid(team, "SAMPLE-B26C1-5")
    url = reverse("bid_raw_data_download", args=[bid.bid_id])
    client = _client(team.estimator, team.estimator_secret)
    assert url in client.get(reverse("bid_page", args=[bid.bid_id])).content.decode()
    with django_capture_on_commit_callbacks(execute=True):
        r = client.get(url)
    assert r.status_code == 200 and r["Content-Type"].startswith("application/vnd.openxml")
    assert 'filename="Bid_Raw_Data_SAMPLE-B26C1-5_' in r["Content-Disposition"]
    assert r["Content-Disposition"].endswith('_v1.xlsx"')
    ref = f"rawdata:{bid.bid_id}"
    assert DownloadLog.objects.filter(file_ref=ref, outcome="Allowed").count() == 1

    outsider = _client(team.outsider, team.outsider_secret)
    with django_capture_on_commit_callbacks(execute=True):
        assert outsider.get(url).status_code == 403
    assert DownloadLog.objects.filter(file_ref=ref, outcome="Refused").count() == 1


def test_b26c1_file_name(team: Team) -> None:
    bid = _bid(team, "SAMPLE B26C1/6")
    name = rawdata.file_name(bid)
    assert name.startswith("Bid_Raw_Data_SAMPLE_B26C1_6_") and name.endswith("_v1.xlsx")
