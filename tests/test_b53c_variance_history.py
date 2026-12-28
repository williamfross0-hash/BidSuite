"""B53c: management reports A6 Estimate, award and buyout variance and A7 Cost history, and the
7.4e historical_cost store (design 7.9b A6/A7, 7.4e, 9.3, 5.1).

Done when: test_at_rp9_variance_and_cost_history (AT-RP9: variance by cost code matches each
job's buyout-versus-estimate variance; cost history uses only the company's own
historical_cost records, with source and date) passes. Also: test_b53c_archive_bid_rules and
test_b53c_management_report_banner. SAMPLE data only.
"""

import io
from collections import defaultdict
from collections.abc import Callable
from contextlib import AbstractContextManager
from dataclasses import replace
from datetime import date, timedelta
from typing import Any

import pytest
from django.utils import timezone
from openpyxl import load_workbook
from test_b18a_steps import Team, _bid
from test_b20a_estimate import (
    _calc,
    _no_wage_decision,
    team,  # noqa: F401
)
from test_b20a_estimate import _item as _est_item
from test_b43_vendors_quotes import _item, _started
from test_b45b_costrules import _d, _edit, _priced
from test_b62c_reports import _cui, _manager

from app.estimating import reports
from app.estimating.costhistory import ArchiveRefused, archive_bid, cost_history
from app.estimating.estimate import save_line
from app.estimating.models import Bid, EstimateLine, HistoricalCost, HistoricalCostKind
from app.estimating.reconcile import tracked
from app.estimating.reports import total_text
from app.purchasing.buyout import variance
from app.purchasing.selection import select_quote
from app.purchasing.variancereport import NO_CODE, variance_report
from app.rules.contracts import Marker
from app.rules.status import BidStatus
from app.rules.tracked import Tracked, total

pytestmark = pytest.mark.django_db
Commit = Callable[..., AbstractContextManager[list[Callable[[], Any]]]]
CC = "SAMPLE-CC-22"


def _code(bid: Bid, item_id: str, code: str, team: Team) -> None:  # noqa: F811
    """A SAMPLE T5 line giving the item its cost code (Owner quantity: cost Unknown)."""
    inputs = _calc(quantity_source="Owner", qty=None, unit="", texts={"cost_code": code})
    save_line(bid, item_id, inputs, by=team.estimator)


def _job(team: Team, no: str, lines: list[tuple[str, str, str | None]]) -> Bid:  # noqa: F811
    """An awarded SAMPLE job with Purchasing started: (basis, Selected price, cost code) per
    item; the first item is the takeoff item, the rest are -PUR items."""
    bid, first, by = _started(team, no)
    for n, (basis, price, code) in enumerate(lines):
        item_id = first if n == 0 else _item(bid, by, f"SAMPLE item {n}")
        _edit(
            bid,
            item_id,
            by,
            include_in_estimate=True,
            work_package="SAMPLE WP-1",
            documented_qty=_d("1", "SAMPLE spec"),
            basis_amount=_d(basis, "SAMPLE T5"),
        )
        select_quote(bid.bid_id, item_id, _priced(bid, item_id, by, price), by=by)
        if code:
            _code(bid, item_id, code, team)
    return bid


def _period(*bids: Bid) -> dict[str, str]:
    days = [b.due_utc.date() for b in bids]
    return {"from": str(min(days)), "to": str(max(days))}


def test_at_rp9_variance_and_cost_history(
    team: Team,  # noqa: F811
    django_capture_on_commit_callbacks: Commit,
) -> None:
    """AT-RP9: A6 variance by cost code matches each job's buyout-versus-estimate variance;
    A7 uses only the company's own historical_cost records, each with its source and date."""
    manager, _ = _manager(team, "b53c-manager")
    one = _job(team, "SAMPLE-B53C-1", [("40.00", "50.00", CC), ("100.00", "98.00", None)])
    two = _job(team, "SAMPLE-B53C-2", [("30.00", "35.00", CC)])
    hidden = _cui(team, "SAMPLE-B53C-CUI")
    hidden.status = BidStatus.AWARDED.value
    hidden.save()
    period = _period(one, two, hidden)

    table = variance_report(manager, period, timezone.now())
    expected: dict[str, list[Tracked]] = defaultdict(list)
    for bid in (one, two):  # each job's own 9.3 variance, by its T5 cost code
        codes = {ln.item_id: ln.cost_code for ln in EstimateLine.objects.filter(bid=bid)}
        for row in variance(bid.bid_id).items:
            expected[codes.get(row.key) or NO_CODE].append(row.variance)
    by_code = {r[1]: r[6] for r in table.rows if r[0] == "Cost code"}
    assert by_code == {code: total_text(total(v)) for code, v in expected.items()}
    assert by_code == {CC: "15.00", NO_CODE: "-2.00"}  # (50 − 40) + (35 − 30); 98 − 100
    jobs = {r[1]: r for r in table.rows if r[0] == "Job"}
    assert set(jobs) == {one.bid_no, two.bid_no}  # the CUI bid is only counted
    assert table.restricted == 1
    assert jobs[one.bid_no][6] == total_text(total(v.variance for v in variance(one.bid_id).items))
    assert (jobs[one.bid_no][4], jobs[one.bid_no][5]) == ("140.00", "148.00")
    assert jobs[one.bid_no][9].startswith("Unknown")  # award value has no T10 lines: never 0
    assert dict(table.totals)["Total buyout variance"] == "13.00"

    # A7: archive a SAMPLE awarded bid (one known line, one Unknown), add other records.
    with django_capture_on_commit_callbacks(execute=True):
        past = _bid(team, "SAMPLE-B53C-H")
    _no_wage_decision(past, team)
    for item_id in ("MP-EST-0001", "MP-EST-0002"):
        _est_item(past, team, item_id)
    known = save_line(past, "MP-EST-0001", _calc(texts={"cost_code": CC}), by=team.estimator)
    save_line(
        past,
        "MP-EST-0002",
        _calc(qty=Tracked.unknown("SAMPLE: not measured"), texts={"cost_code": CC}),
        by=team.estimator,
    )
    past.status = BidStatus.AWARDED.value
    past.save()
    copied = archive_bid(past, by=team.estimator)
    assert len(copied) == 2
    actual = HistoricalCost(
        source_kind=HistoricalCostKind.JOB_ACTUAL,
        cost_code=CC,
        description="SAMPLE job actual",
        unit="LF",
        as_of=date(2026, 6, 30),
        created_by=team.admin,
    )
    setattr(actual, "unit_cost", _d("9.75", "SAMPLE job cost ledger 2026-06"))  # noqa: B010
    actual.save()
    for kind, note in (
        (HistoricalCostKind.AWARD_TABULATION, None),
        (HistoricalCostKind.LAWFUL_COMPETITOR_PRICING, "SAMPLE public notice"),
    ):
        other = HistoricalCost(
            source_kind=kind,
            cost_code=CC,
            description=f"SAMPLE {kind}",
            as_of=date(2026, 5, 1),
            lawful_source_note=note,
            created_by=team.admin,
        )
        setattr(other, "unit_cost", _d("1.00", "SAMPLE other firm"))  # noqa: B010
        other.save()
    secret = HistoricalCost(
        source_bid=hidden,
        source_kind=HistoricalCostKind.BID_ESTIMATE,
        cost_code=CC,
        as_of=date(2026, 4, 1),
        created_by=team.admin,
    )
    setattr(secret, "unit_cost", _d("7.00", "SAMPLE CUI bid T5"))  # noqa: B010
    secret.save()

    history = cost_history(manager, {"cost_code": CC}, timezone.now())
    assert history.restricted == 1  # the CUI bid's record: counted, nothing shown
    assert len(history.rows) == 3  # two archived lines + the job actual; no purchased data
    sources = [r[4] for r in history.rows]
    assert all(s.startswith(("BidEstimate", "JobActual")) for s in sources)
    unit = tracked(known, "direct_cost") / tracked(known, "qty")
    rows = {(r[5], r[3]) for r in history.rows}
    assert (past.bid_no, f"{unit.rounded().to_cents().value:.2f}") in rows
    assert (past.bid_no, "Unknown") in rows  # Unknown quantity: never zero
    assert ("None", "9.75") in rows
    dates = {r[6] for r in history.rows}
    assert dates == {past.due_utc.date().isoformat(), "2026-06-30"}
    assert "SAMPLE job cost ledger 2026-06" in " ".join(sources)


def test_b53c_archive_bid_rules(team: Team, django_capture_on_commit_callbacks: Commit) -> None:  # noqa: F811
    """7.4e closeout: only the bid team, only once the bid has a result, only once."""
    with django_capture_on_commit_callbacks(execute=True):
        bid = _bid(team, "SAMPLE-B53C-R")
    _est_item(bid, team, "MP-EST-0001")
    save_line(bid, "MP-EST-0001", _calc(texts={"cost_code": CC}), by=team.estimator)
    with pytest.raises(ArchiveRefused, match="result"):
        archive_bid(bid, by=team.estimator)
    bid.status = BidStatus.NOT_AWARDED.value
    bid.save()
    outsider, _ = _manager(team, "b53c-outsider")
    with pytest.raises(ArchiveRefused, match="bid team"):
        archive_bid(bid, by=outsider)
    (row,) = archive_bid(bid, by=team.estimator)
    cost = tracked(row, "unit_cost")
    assert (row.source_kind, row.cost_code, row.as_of) == (
        HistoricalCostKind.BID_ESTIMATE,
        CC,
        bid.due_utc.date(),
    )
    assert cost.marker in (Marker.NONE, Marker.NOT_VERIFIED) and cost.value is not None
    assert bid.bid_no in (cost.source_ref or "")
    with pytest.raises(ArchiveRefused, match="already"):
        archive_bid(bid, by=team.estimator)


def test_b53c_management_report_banner(team: Team) -> None:  # noqa: F811
    """CUI marking guide: a management report holding a CUI bid (the person is on its team)
    carries the CUI banner in bold capitals top and bottom of every sheet; without one, none."""
    member = team.manager  # on every SAMPLE bid's team, holds Bid Manager
    bid = _cui(team, "SAMPLE-B53C-BN")
    bid.status = BidStatus.AWARDED.value
    bid.save()
    filters = {"from": str(bid.due_utc.date()), "to": str(bid.due_utc.date() + timedelta(1))}
    _, data, _ = reports.run(member, "A6", "xlsx", filters)
    for ws in load_workbook(io.BytesIO(data)).worksheets:
        for edge in (ws.oddHeader, ws.oddFooter):
            assert edge is not None
            assert edge.center.text == "CUI", ws.title
            assert edge.center.font == "-,Bold"
    table = variance_report(member, filters, timezone.now())
    page = reports.html(replace(table, marking=reports.marking_of(table.bids)), timezone.now())
    assert '@top-center { content: "CUI"' in page and '@bottom-center { content: "CUI"' in page
    outsider, _ = _manager(team, "b53c-other")  # not on the team: bid left out, no banner
    _, plain, _ = reports.run(outsider, "A6", "xlsx", filters)
    first = load_workbook(io.BytesIO(plain)).worksheets[0]
    assert first.oddHeader is None or first.oddHeader.center.text in (None, "")
