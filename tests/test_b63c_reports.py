"""Block B63c: report A2 win/loss with bid_result_competitor, bid-team reports B1 and B2 and
the bid Reports page (design 7.9b, 5.1; AT-RP7, AT-RP10). SAMPLE data only."""

import io
from datetime import UTC, datetime
from decimal import Decimal

import pytest
from django.db import IntegrityError, transaction
from django.urls import reverse
from openpyxl import load_workbook
from test_b17b_wizard import _client
from test_b18a_steps import Team, _bid
from test_b18a_steps import team as team
from test_b19a_grids import _file
from test_b62c_reports import _cui, _manager

from app.core.models import User
from app.estimating import bidreports, markups, reports, versions, winloss
from app.estimating.models import (
    Bid,
    BidformLine,
    BidResultCompetitor,
    BidVersion,
    CloseoutRecord,
    Exclusion,
    Lesson,
    Qualification,
    ReleaseCheck,
    ReportRun,
    Risk,
)
from app.estimating.reports import ReportRefused, money_text
from app.rules.contracts import Marker
from app.rules.status import BidStatus
from app.rules.tracked import Tracked

pytestmark = pytest.mark.django_db

NOW = datetime(2027, 6, 1, 12, tzinfo=UTC)


def _money(text: str) -> Tracked:
    return Tracked(Decimal(text), Marker.NONE)


def _released(bid: Bid, result: str | None, by: User, notes: str = "") -> None:
    """SAMPLE: the bid released (SUBMITTED) and, if given, its step 10 result record."""
    bid.status = result or BidStatus.SUBMITTED.value
    bid.save()
    if result:
        CloseoutRecord.objects.create(bid=bid, result=result, debrief_notes=notes, created_by=by)


def _line(version: BidVersion, line: str, qty: str, extended: Tracked, by: User) -> None:
    """SAMPLE T10 line (raw save; the grid's reconciliation is tested in B24a)."""
    row = BidformLine(bid_id=version.bid_id, version=version, bid_line=line,
                      description=f"SAMPLE line {line}", unit="EA",
                      unit_rate_basis="SellingPriceOverOwnerQty", line_type="Base",
                      in_evaluated_total=True, created_by=by)  # fmt: skip
    for name in ("internal_qty", "qty_variance", "unit_price", "cost_rollup", "alloc_indirects",
                 "alloc_markup", "selling_price", "evaluated_amount", "difference"):  # fmt: skip
        setattr(row, name, Tracked.unknown("SAMPLE"))
    setattr(row, "owner_qty", _money(qty))  # noqa: B010
    setattr(row, "extended", extended)  # noqa: B010
    row.save()


def _rows(table: reports.ReportTable, section: str) -> list[tuple[str, ...]]:
    return [r for r in table.rows if r[0] == section]


def test_at_rp7_win_loss(team: Team) -> None:
    """AT-RP7: the hit rate counts awarded against released bids; bids with no result are
    listed and left out of the rate; a competitor result cannot be saved without an attached
    public award document."""
    manager, _ = _manager(team, "b63c-manager")
    won, lost, waiting = _bid(team, "B63C-W"), _bid(team, "B63C-L"), _bid(team, "B63C-N")
    open_bid, cui = _bid(team, "B63C-H"), _cui(team, "B63C-CUI")
    _released(won, BidStatus.AWARDED.value, team.manager, "SAMPLE debrief: price rank 1")
    _released(lost, BidStatus.NOT_AWARDED.value, team.manager)
    _released(waiting, None, team.manager)
    _released(cui, BidStatus.AWARDED.value, team.manager)
    Lesson.objects.create(bid=lost, lesson_id="L-1", lesson="SAMPLE lesson", owner=team.lead,
                          created_by=team.manager)  # fmt: skip

    # A competitor result needs the result record and a public award document of the bid.
    tab, other = (
        _file(won, "SAMPLE_bid_tabulation.pdf", team.manager),
        _file(lost, "x.pdf", team.manager),
    )
    price = _money("1234.565")
    ok = {"name": "SAMPLE Rival Co", "price": price, "rank": 1, "by": team.manager}
    for bid, doc, why in (
        (won, "", "public award document"),
        (won, str(other.file_id), "public award document"),
        (waiting, str(tab.file_id), "result first"),
    ):
        with pytest.raises(winloss.CompetitorRefused, match=why):
            winloss.record_competitor(bid, document_file_id=doc, **ok)  # type: ignore[arg-type]
    with pytest.raises(winloss.CompetitorRefused, match="bid team"):
        winloss.record_competitor(won, document_file_id=str(tab.file_id),
                                  **{**ok, "by": team.outsider})  # type: ignore[arg-type]  # fmt: skip
    with pytest.raises(IntegrityError), transaction.atomic():  # no document: refused in the table
        BidResultCompetitor.objects.create(bid=won, name="SAMPLE", created_by=team.manager)
    assert not BidResultCompetitor.objects.exists()
    winloss.record_competitor(won, document_file_id=str(tab.file_id), **ok)  # type: ignore[arg-type]
    winloss.record_competitor(won, document_file_id=str(tab.file_id), name="SAMPLE Second Co",
                              price=Tracked.unknown("not published"), rank=None,
                              by=team.manager)  # fmt: skip

    with pytest.raises(ReportRefused, match="Bid Manager"):
        reports.build(team.estimator, "A2", {}, NOW)
    table = reports.build(manager, "A2", {}, NOW)
    by_no = {r[0]: r for r in table.rows}
    assert set(by_no) == {"B63C-W", "B63C-L", "B63C-N"}  # HOLD bid not released; CUI hidden
    assert open_bid.bid_no not in by_no and table.restricted == 1
    head = table.headers
    assert by_no["B63C-N"][head.index("Result")] == "No result recorded"
    assert by_no["B63C-W"][head.index("Result reason")] == "Unknown"
    assert by_no["B63C-W"][head.index("Service line")] == "Unknown"
    assert by_no["B63C-W"][head.index("Debrief notes")] == "SAMPLE debrief: price rank 1"
    assert "L-1: SAMPLE lesson" in by_no["B63C-L"][head.index("Lessons")]
    comps = by_no["B63C-W"][-1]
    assert "SAMPLE Rival Co: 1234.57, rank 1 (document SAMPLE_bid_tabulation.pdf)" in comps
    assert "SAMPLE Second Co: Unknown, rank Unknown" in comps  # Unknown kept, never 0
    totals = dict(table.totals)
    rate = "1 awarded of 2 with a result (50.00 %); 1 with no result yet (left out)"
    assert totals["Hit rate – All released bids"] == rate
    assert totals["Hit rate – Bid type: Commercial"] == rate
    assert totals["Hit rate – Service line: Unknown"] == rate

    # The CUI bid's team member sees it, and it counts in their rate.
    on_team = reports.build(team.manager, "A2", {}, NOW)
    assert dict(on_team.totals)["Hit rate – All released bids"].startswith("2 awarded of 3")
    assert winloss.hit_rate(0, 0, 2).startswith("Unknown")  # division by zero (5.1)

    for fmt in ("xlsx", "pdf"):
        row, data, _ = reports.run(manager, "A2", fmt, {})
        assert ReportRun.objects.filter(pk=row.pk, report="A2", user=manager).exists()
    sheet = load_workbook(io.BytesIO(reports.to_xlsx(table, manager, NOW)))["Totals"]
    assert ("Hit rate – All released bids", rate) in [
        tuple(r) for r in sheet.iter_rows(values_only=True)
    ]


def test_at_rp10_bid_summary_and_versions(team: Team) -> None:
    """AT-RP10: the bid summary matches the bid version's estimate, T9 and T12; the version
    comparison lists every added, removed and changed line with old and new values."""
    bid = _bid(team, "B63C-V")
    v1 = BidVersion.objects.get(bid=bid, seq=1)
    _line(v1, "L1", "10", _money("1000.005"), team.estimator)
    _line(v1, "L2", "2", _money("50"), team.estimator)
    est = team.estimator
    Qualification.objects.create(bid=bid, version=v1, qual_id="Q-1", kind="Qualification",
                                 text="SAMPLE qualification", created_by=est)  # fmt: skip
    Exclusion.objects.create(bid=bid, exclusion_id="EX-1", description="SAMPLE exclusion",
                             reason="SAMPLE reason", owner="SAMPLE owner",
                             created_by=team.estimator)  # fmt: skip
    risk = Risk(bid=bid, risk_id="R-1", description="SAMPLE risk", basis="SAMPLE basis",
                treatment="Contingency", owner=est, created_by=est)  # fmt: skip
    unknown = Tracked.unknown("SAMPLE")
    for name, value in (("low", _money("10")), ("likely", _money("20.505")),
                        ("high", unknown), ("carried", _money("20"))):  # fmt: skip
        setattr(risk, name, value)
    risk.save()

    summary = bidreports.summary(team.estimator, bid, {"version": "1"})
    ps = markups.price_summary(bid)
    price = {r[2]: r[4] for r in _rows(summary, "Price")}
    assert price["Price"] == money_text(ps.price)  # the estimate (T5 + T6), marker kept
    assert price["Margin on revenue"] == bidreports.percent(ps.margin)
    assert price["Bid form total (this version)"] == "1050.01"
    (r1,) = _rows(summary, "Risk (T9)")
    assert r1[1] == "R-1" and "likely 20.51" in r1[4] and "Treatment Contingency" in r1[5]
    cont = {r[2]: r[4] for r in _rows(summary, "Contingency")}
    assert cont["Risk carried as contingency"] == "20.00"
    checks = ReleaseCheck.objects.filter(bid=bid, version=v1)
    t12 = _rows(summary, "Release check (T12)")
    assert checks.count() > 0 and [r[1] for r in t12] == sorted(c.check_id for c in checks)
    for row in t12:
        check = checks.get(check_id=row[1])
        assert row[4] == (check.result or "Not checked")
        if check.result == "N/A":
            assert row[5] == f"N/A: {check.na_reason}"
    assert [r[1] for r in _rows(summary, "Exclusion")] == ["EX-1"]
    assert [r[1] for r in _rows(summary, "Qualification")] == ["Q-1"]

    # Version 2: L1 changed, L2 removed, L3 added with an Unknown price, Q-1 reworded.
    v2 = versions.new_version(bid, "NegotiatedRevision", by=team.manager,
                              detail="SAMPLE revision").version  # fmt: skip
    l1 = BidformLine.objects.get(bid=bid, version=v2, bid_line="L1")
    setattr(l1, "extended", _money("900"))  # noqa: B010
    l1.save()
    gone = BidformLine.objects.filter(bid=bid, version=v2, bid_line="L2")
    gone._raw_delete(gone.db)  # SAMPLE: a line dropped from the revised bid form
    _line(v2, "L3", "1", Tracked.unknown("SAMPLE not priced"), team.estimator)
    q = Qualification.objects.get(bid=bid, version=v2, qual_id="Q-1")
    q.text = "SAMPLE qualification, revised"
    q.save()

    with pytest.raises(ReportRefused, match="two different"):
        bidreports.comparison(team.estimator, bid, {"from": "2", "to": "2"})
    diff = bidreports.comparison(team.estimator, bid, {"from": "1", "to": "2"})
    lines = {(r[1], r[2], r[3]): (r[4], r[5]) for r in diff.rows}
    assert lines[("L1", "Changed", "extended")] == ("1000.01", "900.00")
    assert lines[("L2", "Removed", "extended")] == ("50.00", "Not in version 2")
    assert lines[("L2", "Removed", "owner_qty")] == ("2", "Not in version 2")
    assert lines[("L3", "Added", "extended")] == ("Not in version 1", "Unknown")
    assert lines[("Q-1", "Changed", "text")] == (
        "SAMPLE qualification",
        "SAMPLE qualification, revised",
    )
    assert ("L1", "Changed", "owner_qty") not in lines  # unchanged fields are not listed
    totals = dict(diff.totals)
    assert totals["Total, version 1"] == "1050.01"
    assert totals["Total, version 2"] == "Unknown – 900.00 known + 1 Unknown"
    assert totals["Change in total"] == "Unknown"  # never a number while a line is Unknown


def test_b63c_bid_reports_page(team: Team) -> None:
    """The bid Reports page runs B1 and B2 for the bid team (not only Bid Managers), logged,
    with the marking banner; outsiders get 403; competitor results go on the closeout page."""
    bid = _cui(team, "B63C-P")
    url = reverse("bid_reports", args=[bid.bid_id])
    client = _client(team.estimator, team.estimator_secret)
    page = client.get(url)
    assert page.status_code == 200 and "Bid summary" in page.content.decode()
    got = client.get(url, {"report": "B1", "format": "xlsx", "version": ""})
    assert got.status_code == 200 and got["Content-Disposition"].endswith('.xlsx"')
    totals = load_workbook(io.BytesIO(got.content))["Totals"]
    assert ("Marking", "CUI") in [tuple(r) for r in totals.iter_rows(values_only=True)]
    run = ReportRun.objects.get(report="B1", user=team.estimator)
    assert run.filters["bid"] == str(bid.bid_id)
    pdf = client.get(url, {"report": "B1", "format": "pdf"})
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
    bad = client.get(url, {"report": "B2", "format": "pdf", "from": "", "to": ""})
    assert bad.status_code == 400 and "earlier version" in bad.content.decode()
    with pytest.raises(ReportRefused, match="open the bid"):
        reports.run_bid(team.outsider, bid, "B1", "pdf", {})
    assert _client(team.outsider, team.outsider_secret).get(url).status_code == 403

    _released(bid, BidStatus.AWARDED.value, team.manager)
    doc = _file(bid, "SAMPLE_award_notice.pdf", team.manager)
    closeout = reverse("bid_closeout", args=[bid.bid_id])
    post = {"form": "competitor", "name": "SAMPLE Rival Co", "price": "", "rank": ""}
    refused = client.post(closeout, {**post, "document": ""})
    assert refused.status_code == 400 and "public award document" in refused.content.decode()
    saved = client.post(closeout, {**post, "document": str(doc.file_id)})
    assert saved.status_code == 200 and "SAMPLE Rival Co: Unknown" in saved.content.decode()
