"""B26c2: Bid Raw Data export, remaining sheets (design 7.9a, 4D.3, 4D.4 C and D, 7.10, 7.12,
Appendix B; 11.3 AT-E17). SAMPLE data only.

Done when: AT-E17 passes: the export has every sheet listed in 7.9a with the bid's current
values and markers; Unknown is not zero; signature fields are blank; the download is
logged; CUI bids carry the banner.
"""

import io
from collections.abc import Callable
from contextlib import AbstractContextManager
from datetime import date
from typing import Any

import pytest
from django.urls import reverse
from openpyxl import load_workbook
from test_b17b_wizard import _client
from test_b18a_steps import Team, _bid
from test_b21a_markups import team as team  # noqa: PLC0414
from test_b26b_live_formulas import _sample
from test_b26c1_raw_data import FRONT, _banner, _rows

from app.core import defaults
from app.core.models import DefaultKind, DownloadLog
from app.estimating import rawdata, rawdataforms, rawdatarecords
from app.estimating.contracts import BidType, FundingSource, RoutingAnswers
from app.estimating.models import Bid, BidformLine, RegulatoryCheck
from app.estimating.rawdatacells import LEFT_BLANK
from app.estimating.reconcile import tracked
from app.estimating.release import latest_version
from app.estimating.typedsnapshots import say
from app.rules.categories import InformationCategory

pytestmark = pytest.mark.django_db
Commit = Callable[..., AbstractContextManager[Any]]
BACK = ["Labor Rates", "Wage Decision and Reg Checks", "Forms Register"]
TAIL = ["Post-Award Data", "Defaults", "Lists"]
FEDERAL_FORMS = [
    "SF 1442 Offer and Schedule",
    "SF 24 Bid Bond",
    "SF 30 Amendments",
    "Schedule of Values (T10)",
]
COMMERCIAL_FORMS = ["AIA A310 A312 Bond Data", "Schedule of Values (T10)"]
FEDERAL = RoutingAnswers(FundingSource.DIRECT_FEDERAL, defense_buyer=False, dfars_clauses=False)


def _book(bid: Bid, team: Team) -> Any:
    return load_workbook(io.BytesIO(rawdata.export_raw_data(bid, team.estimator.username)))


def _never_zero(ws: Any, value: int, marker: int) -> None:
    """Unknown is a word, never 0 or blank (5.1, 7.9a)."""
    for line in ws.iter_rows(min_row=2, values_only=True):
        if line[marker] == "Unknown":
            assert str(line[value]).startswith("Unknown"), (ws.title, line)
        assert line[value] not in (0, "0") or line[marker] == "Known zero", (ws.title, line)


def _signatures_blank(ws: Any) -> int:
    """Every signature, certification and bond-execution row has an empty Value cell."""
    found = 0
    for line in ws.iter_rows(min_row=2, values_only=True):
        if line[3] == LEFT_BLANK:
            assert line[1] is None and line[2] is None, (ws.title, line)
            found += 1
        elif any(w in str(line[0]).lower() for w in ("signature", "bond execution")):
            pytest.fail(f"{ws.title}: {line[0]} is not left blank")
    return found


def _setting_key() -> str:
    return next(r.entry.key for r in defaults.listing() if r.current.kind == DefaultKind.SETTING)


def test_at_e17_bid_raw_data_export(team: Team, django_capture_on_commit_callbacks: Commit) -> None:
    # A Commercial SAMPLE bid with T5, T6 and T10 lines, and a company default changed later.
    commercial = _sample(team, "SAMPLE-B26C2-1")
    key = _setting_key()
    started_with = defaults.value(key)
    defaults.change(team.admin, key, "SAMPLE changed value", "SAMPLE change after bid start")

    wb = _book(commercial, team)
    names = [n for n in wb.sheetnames if n != "_bidsuite"]  # the hidden 7.9 sheet
    assert names[:4] == FRONT and names.index("T1 Compliance matrix") == 4
    after = names.index("T6 Price Check") + 1
    assert names[after:] == BACK + COMMERCIAL_FORMS + TAIL

    # Labor Rates: the bid and company values side by side, wage decision Unknown, never 0.
    rates = wb["Labor Rates"]
    assert rates["A1"].value == "Classification" and rates.max_row >= 4
    base = next(r for r in rates.iter_rows(min_row=2, values_only=True) if r[2] == "Base rate")
    assert base[3] == base[4] == "40" and base[6] == "Company rate card"
    assert base[9] == "Not applicable" and base[10] == base[11] == "Unknown"
    _never_zero(rates, 10, 11)

    # Wage decision fields and the regulation baseline are Unknown with a reason.
    checks = _rows(wb["Wage Decision and Reg Checks"])
    assert checks["Wage decision"][4:6] == ("Unknown", "Unknown")
    assert checks["Regulation baseline"][4] == "Unknown"

    # Forms Register: every 7.10 form, editions Not verified, use and data sheet named.
    forms = _rows(wb["Forms Register"])
    assert len(forms) == len(rawdataforms.FORMS)
    assert all(
        f[3] == "Not verified" and str(f[2]).startswith("Not verified") for f in forms.values()
    )
    assert forms["AIA A310 / A312"][7:9] == ("Yes", "AIA A310 A312 Bond Data")
    assert forms["SF 1442"][7] == "Unknown" and forms["SF 1449"][7] == "Not applicable"

    # Form data sheets: current values with markers; signatures always blank.
    assert _signatures_blank(wb["AIA A310 A312 Bond Data"]) == 2
    sov = _rows(wb["Schedule of Values (T10)"])
    lines = BidformLine.objects.filter(bid=commercial, version=latest_version(commercial))
    assert lines.count() == 3
    for line in lines:
        amount = sov[f"Schedule of values line {line.bid_line} amount"]
        assert amount[1] == say(tracked(line, "extended").rounded())
    for name in COMMERCIAL_FORMS:
        _never_zero(wb[name], 1, 2)

    # Post-Award Data: Not applicable with a reason until the bid is awarded.
    post = _rows(wb["Post-Award Data"])
    assert post["Award setup (7.12)"][1:3] == ("Not applicable", "Not applicable")
    assert "not awarded" in post["Award setup (7.12)"][3]
    assert all(line[3] for line in post.values())  # every item has its reason

    # Defaults: every Appendix B default; the bid keeps its bid-start value.
    rows = _rows(wb["Defaults"])
    assert len(rows) == len(defaults.listing())
    changed = rows[key]
    assert changed[3] == started_with and changed[4] == "SAMPLE changed value"
    assert changed[6] == "Yes"
    assert rows["Q33"][6] == "No"
    _never_zero(wb["Defaults"], 3, 3)

    # A Federal CUI bid: SF 1442, SF 24 and SF 30 sheets, the regulatory check, the banner
    # on every sheet, and the logged download.
    marked = _bid(
        team,
        "SAMPLE-B26C2-2",
        routing=FEDERAL,
        categories=frozenset({InformationCategory.CUI}),
    )
    assert marked.bid_type == BidType.FEDERAL
    RegulatoryCheck.objects.create(
        bid=marked,
        version=latest_version(marked),
        subject_type="FormEdition",
        citation="SAMPLE SF 24 edition",
        official_source="SAMPLE source",
        applies="Yes",
        verified_value="SAMPLE REV",
        checked_by=team.lead.username,
        checked_date=date.today(),
        created_by=team.lead,
    )
    url = reverse("bid_raw_data_download", args=[marked.bid_id])
    client = _client(team.estimator, team.estimator_secret)
    with django_capture_on_commit_callbacks(execute=True):
        r = client.get(url)
    assert r.status_code == 200
    assert (
        DownloadLog.objects.filter(file_ref=f"rawdata:{marked.bid_id}", outcome="Allowed").count()
        == 1
    )
    wb = load_workbook(io.BytesIO(r.content))
    names = [n for n in wb.sheetnames if n != "_bidsuite"]
    assert names[names.index("T6 Price Check") + 1 :] == BACK + FEDERAL_FORMS + TAIL
    for ws in wb.worksheets:
        assert _banner(ws) == ("CUI", "CUI"), ws.title

    sf1442 = _rows(wb["SF 1442 Offer and Schedule"])
    assert sf1442["Signature (20b)"][1] is None
    assert sf1442["Name of signer (20a)"][1] not in (None, "Unknown")
    assert sf1442["Acceptance period"][1:3] == ("Unknown", "Unknown")
    assert _signatures_blank(wb["SF 1442 Offer and Schedule"]) == 1
    assert _signatures_blank(wb["SF 24 Bid Bond"]) == 2
    assert _signatures_blank(wb["SF 30 Amendments"]) == 1
    for name in FEDERAL_FORMS:
        _never_zero(wb[name], 1, 2)
    assert _rows(wb["Forms Register"])["AIA A310 / A312"][7] == "Unknown"

    check = _rows(wb["Wage Decision and Reg Checks"])["Regulatory check"]
    assert check[1:5] == ("FormEdition", "SAMPLE SF 24 edition", "Yes", "SAMPLE REV")
    assert check[5] == "Not verified" and "baseline" in check[6]  # 4D.4 D


def test_b26c2_post_award_after_award(team: Team) -> None:
    """Once AWARDED, post-award items are Unknown until the bid holds them (7.9a)."""
    bid = _bid(team, "SAMPLE-B26C2-3")
    bid.status = "AWARDED"
    bid.save()
    post = _rows(_book(bid, team)["Post-Award Data"])
    assert post["Award setup (7.12)"][1:3] == ("Unknown", "Unknown")
    assert post["Retention clock (11.6)"][1] == "Not applicable"
    assert post["Cost proposal (7.5b)"][1] == "Not applicable"


def test_b26c2_no_rates_are_unknown(team: Team, monkeypatch: pytest.MonkeyPatch) -> None:
    """A bid with no labor rates shows one Unknown row with the reason, never 0 (4D.3)."""
    bid = _bid(team, "SAMPLE-B26C2-4")
    monkeypatch.setattr(rawdatarecords, "bid_rates", lambda bid: [])
    sheet = rawdatarecords.labor_rates(bid)
    assert len(sheet.rows) == 1 and sheet.rows[0][0] == "Unknown"
    assert "rates Unknown" in sheet.rows[0][-1]
