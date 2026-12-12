"""Block B63d2: bid-team reports B4 addenda impact, B5 labor hours and B6 long-lead and
owner-furnished items (design 7.9b B4–B6, 7.3, 7.4b, 7.4d, 7.4f, 5.1; AT-RP12). SAMPLE data
only."""

from decimal import Decimal
from io import BytesIO

import pytest
from django.urls import reverse
from openpyxl import load_workbook
from test_b17b_wizard import _client
from test_b18a_steps import Team, _bid
from test_b18a_steps import team as team
from test_b19a_grids import _file
from test_b20a_estimate import _item
from test_b22_quotes import _quote
from test_b63c_reports import _line

from app.core.models import User
from app.estimating import (
    addendareport,
    laborreport,
    reconcile,
    reports,
    schedule,
    steps,
    versions,
)
from app.estimating.models import (
    Bid,
    BidformLine,
    BidVersion,
    ChangeTrigger,
    EstimateLine,
    ReportRun,
    ScopeAssignment,
)
from app.rules.contracts import Marker
from app.rules.tracked import Tracked, total

pytestmark = pytest.mark.django_db

TRACKED_T5 = ("qty", "prod_rate", "labor_hours", "base_rate", "fringe", "burden_pct",
              "labor_cost", "mat_unit_cost", "mat_cost", "equip_hours", "equip_rate",
              "equip_cost", "sub_cost", "odc", "direct_cost")  # fmt: skip


def _n(text: str) -> Tracked:
    return Tracked(Decimal(text), Marker.NONE, source_ref="SAMPLE")


def _t5(bid: Bid, team: Team, item_id: str, hours: Tracked, cost: Tracked, **texts: str) -> None:
    """SAMPLE T5 line (raw save; the T5 math is tested in B20a)."""
    _item(bid, team, item_id)
    row = EstimateLine(bid=bid, item_id=item_id, quantity_source="Calculated",
                       created_by=team.estimator, **texts)  # fmt: skip
    for name in TRACKED_T5:
        setattr(row, name, Tracked.unknown("SAMPLE"))
    setattr(row, "labor_hours", hours)  # noqa: B010
    setattr(row, "labor_cost", cost)  # noqa: B010
    row.save()


def _rows(table: reports.ReportTable, section: str) -> list[tuple[str, ...]]:
    return [r for r in table.rows if r[0] == section]


def _addenda_bid(team: Team) -> Bid:
    """SAMPLE: version 1 with T10 line L-1; addendum 1; version 2 changes L-1's quantity and
    price; addendum 2 with no later version."""
    bid = _bid(team, "B63D2-A")
    v1 = BidVersion.objects.get(bid=bid, seq=1)
    _line(v1, "L-1", "10", _n("1000"), team.estimator)
    steps.record_change(bid.bid_id, ChangeTrigger.ADDENDUM, by=str(team.estimator.pk),
                        detail="SAMPLE SF 30 A0001")  # fmt: skip
    v2 = versions.new_version(bid, "NegotiatedRevision", by=team.estimator,
                              detail="SAMPLE rework after A0001").version  # fmt: skip
    row = BidformLine.objects.get(bid=bid, version=v2, bid_line="L-1")
    setattr(row, "owner_qty", _n("12"))  # noqa: B010
    setattr(row, "extended", _n("1250"))  # noqa: B010
    row.save()
    steps.record_change(bid.bid_id, ChangeTrigger.ADDENDUM, by=str(team.estimator.pk),
                        detail="SAMPLE addendum 2")  # fmt: skip
    return bid


def _labor_bid(team: Team) -> Bid:
    """SAMPLE T5 lines: two Pipefitter lines (one with Unknown hours), one Laborer line, one
    line with no classification; an activity driving item MP-EST-0001."""
    bid = _bid(team, "B63D2-L")
    _t5(bid, team, "MP-EST-0001", _n("40"), _n("2000"), work_package="SAMPLE Piping",
        wage_class="SAMPLE Pipefitter", wage_decision="SAMPLE-WD / Mod 0")  # fmt: skip
    _t5(bid, team, "MP-EST-0002", Tracked.unknown("SAMPLE no rate"),
        Tracked.unknown("SAMPLE no rate"), work_package="SAMPLE Piping",
        wage_class="SAMPLE Pipefitter")  # fmt: skip
    nv_cost = Tracked(Decimal("500.125"), Marker.NOT_VERIFIED, source_ref="SAMPLE")
    _t5(bid, team, "MP-EST-0003", _n("12.5"), nv_cost, work_package="SAMPLE Insulation",
        wage_class="SAMPLE Laborer")  # fmt: skip
    _t5(bid, team, "MP-EST-0004", _n("8"), _n("320"))
    schedule.save_activity(bid, "A-10", by=team.estimator, quantity=_n("80"), prod_rate=_n("2"),
                           crew_size=_n("2"), hours_per_day=_n("10"), start_offset=_n("5"),
                           work_package="SAMPLE Piping", driving_item_id="MP-EST-0001")  # fmt: skip
    return bid


def test_at_rp12_addenda_labor_and_long_lead(team: Team) -> None:
    """AT-RP12: each addendum shows its acknowledgment, reopened steps and later changes; labor
    hours total to the estimate by classification; lead-time gaps are Unknown where dates are
    missing (5.1: Unknown is never zero)."""
    # B4
    bid = _addenda_bid(team)
    b4 = addendareport.addenda_impact(team.estimator, bid, {})
    first = {r[1]: r for r in b4.rows if r[0] == "Addendum 1"}
    assert first["Detail"][3] == "SAMPLE SF 30 A0001"
    assert first["Acknowledgment"][3] == addendareport.ACK_UNKNOWN
    assert first["Steps reopened (7.3)"][3] == "2, 3, 4, 5, 6"
    assert first["Version at the time"][3] == "Version 1"
    assert first["T12 check 1 (addenda acknowledged)"][3] == "Version 1: not checked yet"
    assert first["Late-change decision"][3].startswith("None")
    changed = {r[3]: r[4:] for r in b4.rows if r[0] == "Addendum 1" and r[2] == "L-1"}
    assert changed == {"Changed: owner_qty": ("10", "12"),
                       "Changed: extended": ("1000.00", "1250.00")}  # fmt: skip
    total_row = first["Version 2 (NegotiatedRevision): change in total (T10)"]
    assert total_row[3] == "250.00"
    second = {r[1]: r for r in b4.rows if r[0] == "Addendum 2"}
    assert second["Version at the time"][3] == "Version 2"
    assert second["Later versions"][3] == addendareport.NO_LATER
    assert dict(b4.totals)["Addenda and SF 30 amendments recorded"] == "2"

    # B5
    lab = _labor_bid(team)
    b5 = laborreport.labor_hours(team.estimator, lab, {})
    by_class = {r[2]: r for r in _rows(b5, "By classification")}
    pipefitter = ("2", "Unknown – 40 known + 1 Unknown", "Unknown – 2000.00 known + 1 Unknown")
    assert by_class["SAMPLE Pipefitter"][4:7] == pipefitter
    assert by_class["SAMPLE Laborer"][5:7] == ("12.5", "500.13 (Not verified)")
    assert by_class["Unknown"][5] == "8"  # no classification recorded: Unknown, not dropped
    lines = list(EstimateLine.objects.filter(bid=lab))
    estimate = total(reconcile.tracked(x, "labor_hours") for x in lines)
    assert (estimate.known_subtotal, estimate.unknown_count) == (Decimal("60.5"), 1)
    # every T5 line is in exactly one classification: 40 + 12.5 + 8 known, 1 Unknown = estimate
    assert sum(int(r[4]) for r in by_class.values()) == len(lines) == 4
    assert (
        dict(b5.totals)["Labor hours, all T5 lines (estimate)"]
        == "Unknown – 60.5 known + 1 Unknown"
    )
    trade = [r for r in _rows(b5, "Hours by trade") if r[3].startswith("SAMPLE-WD")]
    recorded = "SAMPLE-WD / Mod 0 (as recorded; names no wage decision of this bid)"
    assert trade[0][1:4] == ("SAMPLE Piping", "SAMPLE Pipefitter", recorded)
    crew = _rows(b5, "Crew loading by week")[0]
    assert crew[5] == "Unknown" and crew[7] == laborreport.NO_DATES
    assert _rows(b5, "Schedule activity (version 1)")[0][4] == "A-10"

    # B6
    version = BidVersion.objects.get(bid=lab, seq=1)
    ScopeAssignment(bid=lab, version=version, item_id="MP-EST-0001", performer="Owner-furnished",
                    created_by=team.estimator).save()  # fmt: skip
    file_id = _file(lab, "SAMPLE q.pdf", team.estimator).file_id
    _quote(lab, team, "LV-001", file_id, item_id="MP-EST-0003", lead_time="SAMPLE 10 weeks ARO")
    _quote(lab, team, "LV-002", file_id, item_id="MP-EST-0004")  # no lead time: not listed
    b6 = laborreport.long_lead(team.estimator, lab, {})
    by_item = {r[0]: r for r in b6.rows}
    assert set(by_item) == {"MP-EST-0001", "MP-EST-0003"}
    owner = by_item["MP-EST-0001"]
    assert owner[2].startswith("Owner-furnished") and owner[5] == "Unknown"
    assert owner[6] == laborreport.NO_DATES and owner[7] == "Unknown"
    assert owner[8] == "Activity A-10 starts at day offset 5"
    quoted = by_item["MP-EST-0003"]
    assert quoted[3:6] == ("LV-001", "SAMPLE Mech Supply", "SAMPLE 10 weeks ARO")
    assert quoted[7] == "Unknown" and "0" not in quoted[7]
    assert dict(b6.totals)["Gaps known"] == "None of 2: need-by dates are Unknown"


def test_b63d2_bid_reports_page(team: Team) -> None:
    """The bid's Reports page runs B4, B5 and B6 as Excel and PDF for anyone who can open the
    bid (7.9b), each run logged; an outsider gets 403; nothing is listed as not built (B7 since
    B49c)."""
    bid = _labor_bid(team)
    client = _client(team.estimator, team.estimator_secret)
    url = reverse("bid_reports", args=[bid.bid_id])
    page = client.get(url).content.decode()
    assert "Addenda impact" in page and "Award handoff pack" in page
    later = page.split('id="bid-reports-later"')[1].split("</ul>")[0]
    assert "Award handoff pack" not in later and "Labor hours" not in later  # B7: B49c
    for key in ("B4", "B5", "B6"):
        for fmt in ("xlsx", "pdf"):
            response = client.get(url, {"report": key, "format": fmt})
            assert response.status_code == 200, (key, fmt)
            assert ReportRun.objects.filter(report=key, format=fmt,
                                            filters__bid=str(bid.bid_id)).exists()  # fmt: skip
    data = client.get(url, {"report": "B5", "format": "xlsx"}).getvalue()
    cells = [c for row in load_workbook(BytesIO(data)).worksheets[0].iter_rows(values_only=True)
             for c in row if c is not None]  # fmt: skip
    assert "Unknown – 40 known + 1 Unknown" in cells
    assert client.get(url, {"report": "B6", "format": "zip"}).status_code == 400
    outsider: User = team.outsider
    assert _client(outsider, team.outsider_secret).get(url).status_code == 403
