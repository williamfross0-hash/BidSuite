"""B62c: report framework, Reports pages, reports A1 and A3 in Excel and PDF (design 7.9b,
11.2, 11.2a, 4.1, 5.1). SAMPLE bids, people and events only."""

import hashlib
import html as htmllib
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal

import pytest
from django.urls import reverse
from django.utils import timezone
from test_b11a_signin import _account
from test_b17b_wizard import _client
from test_b18a_steps import Team, _bid
from test_b18a_steps import team as team

from app.core.access import grant_designation
from app.core.contracts import Designation
from app.core.models import DownloadLog, User
from app.estimating import reportdata, reports, steps
from app.estimating.models import (
    Bid,
    BidformLine,
    BidTeamMember,
    BidVersion,
    CalendarEvent,
    ReportRun,
)
from app.exports.xlsx import read_workbook
from app.rules.categories import InformationCategory
from app.rules.contracts import Marker
from app.rules.status import BidStatus
from app.rules.tracked import Tracked, total

pytestmark = pytest.mark.django_db

NOW = datetime(2027, 2, 15, 15, 0, tzinfo=UTC)  # SAMPLE "today"; _bid is due 2027-04-01
PERIOD = {"from": "2027-03-01", "to": "2027-04-30"}


def _manager(team: Team, name: str = "b62c-manager") -> tuple[User, str | None]:
    """A SAMPLE Bid Manager who is on no bid team."""
    user, secret = _account(name)
    grant_designation(team.admin, user, Designation.BID_MANAGER)
    return user, secret


def _cui(team: Team, bid_no: str) -> Bid:
    return _bid(team, bid_no, categories=frozenset({InformationCategory.CUI}))


def _submitted(bid: Bid, *amounts: Tracked) -> None:
    """SAMPLE: the latest version marked SUBMITTED with T10 lines of these extended amounts."""
    version = BidVersion.objects.get(bid=bid, seq=1)
    version.status = bid.status = BidStatus.SUBMITTED.value
    version.save()
    bid.save()
    for n, amount in enumerate(amounts, start=1):
        line = BidformLine(
            bid=bid,
            version=version,
            bid_line=f"L{n}",
            unit_rate_basis="SellingPriceOverOwnerQty",
            line_type="Base",
            in_evaluated_total=True,
            created_by=bid.created_by,
        )
        for name in ("owner_qty", "internal_qty", "qty_variance", "unit_price", "cost_rollup",
                     "alloc_indirects", "alloc_markup", "selling_price", "evaluated_amount",
                     "difference"):  # fmt: skip
            setattr(line, name, Tracked.unknown("SAMPLE"))
        line.extended = amount  # type: ignore[assignment]
        line.save()


def _event(bid: Bid, event_id: str, due: date | None, owner: User | None) -> None:
    row = CalendarEvent(bid=bid, event_id=event_id, event="Questions Due", due_tz=bid.due_tz,
                        due_date=due, due_time=time(14, 0) if due else None, owner=owner,
                        created_by=bid.created_by)  # fmt: skip
    row.lead_days = Tracked(
        Decimal(3), Marker.NOT_VERIFIED, source_ref="SAMPLE", as_of=date(2027, 1, 4)
    )  # type: ignore[assignment]
    row.save()


def test_at_rp1_report_access(team: Team) -> None:
    """AT-RP1: without Bid Manager a management report cannot be opened; a Bid Manager can;
    every run is logged (report, user, filters, time, file hash)."""
    _bid(team, "SAMPLE-B62C-1")
    for user, secret in ((team.estimator, team.estimator_secret), (team.lead, team.lead_secret)):
        client = _client(user, secret)
        assert client.get(reverse("reports")).status_code == 403
        assert (
            client.get(reverse("reports"), {"report": "A1", "format": "xlsx", **PERIOD}).status_code
            == 403
        )
        assert 'id="reports-link"' not in client.get(reverse("home")).content.decode()
        with pytest.raises(reports.ReportRefused, match="Bid Manager"):
            reports.run(user, "A1", "xlsx", PERIOD, NOW)
    assert not ReportRun.objects.exists()

    manager, secret = _manager(team)
    client = _client(manager, secret)
    assert 'id="reports-link"' in client.get(reverse("home")).content.decode()
    page = client.get(reverse("reports"))
    assert page.status_code == 200 and 'section id="help"' in page.content.decode()
    r = client.get(reverse("reports"), {"report": "A1", "format": "xlsx", **PERIOD})
    assert r.status_code == 200 and r["Content-Type"].startswith("application/vnd.openxml")
    run = ReportRun.objects.get()
    assert (run.report, run.format, run.user_id, run.filters) == ("A1", "xlsx", manager.pk, PERIOD)
    assert run.file_sha256 == hashlib.sha256(r.content).hexdigest()
    assert DownloadLog.objects.filter(
        file_ref=f"report:A1:{run.run_id}", outcome="Allowed"
    ).exists()
    bad = client.get(reverse("reports"), {"report": "A3", "format": "xlsx"})  # no window
    assert bad.status_code == 400 and "30, 60 or 90" in bad.content.decode()
    assert ReportRun.objects.count() == 1


def test_at_rp2_restricted_bids(team: Team) -> None:
    """AT-RP2: a CUI or export-controlled bid appears only for a person on its team; for
    anyone else only the restricted-bid count changes."""
    open_bid = _bid(team, "SAMPLE-B62C-OPEN")
    cui = _cui(team, "SAMPLE-B62C-CUI")
    export = _bid(
        team, "SAMPLE-B62C-EXP", categories=frozenset({InformationCategory.EXPORT_CONTROLLED})
    )
    _event(cui, "E-CUI", date(2027, 3, 1), team.estimator)
    outsider, _ = _manager(team)
    for key, filters in (("A1", PERIOD), ("A3", {"window": "30"})):
        table = reports.build(outsider, key, filters, NOW)
        text = repr(table.rows)
        assert table.restricted == 2
        assert cui.bid_no not in text and export.bid_no not in text and "E-CUI" not in text
    a1 = reports.build(outsider, "A1", PERIOD, NOW)
    assert [r[0] for r in a1.rows] == [open_bid.bid_no]

    # On the CUI bid's team: it appears, and the count drops by one.
    BidTeamMember.objects.create(bid=cui, user=outsider, created_by=team.estimator)
    a1 = reports.build(outsider, "A1", PERIOD, NOW)
    assert sorted(r[0] for r in a1.rows) == sorted([open_bid.bid_no, cui.bid_no])
    assert a1.restricted == 1
    assert "E-CUI" in repr(reports.build(outsider, "A3", {"window": "30"}, NOW).rows)


def test_at_rp3_report_markers(team: Team) -> None:
    """AT-RP3: Unknown and Not verified kept; a total with an Unknown shows the known subtotal
    and the Unknown count; nothing is filled in."""
    manager, _ = _manager(team)
    held = _bid(team, "SAMPLE-B62C-HOLD")  # not submitted: price Unknown, never 0
    sent = _bid(team, "SAMPLE-B62C-SENT")
    nv = Tracked(Decimal("250"), Marker.NOT_VERIFIED, source_ref="SAMPLE", as_of=date(2027, 1, 4))
    _submitted(sent, Tracked(Decimal("1000.005"), Marker.NONE), nv)
    partial = _bid(team, "SAMPLE-B62C-PART")
    _submitted(partial, Tracked(Decimal("40"), Marker.NONE), Tracked.unknown("SAMPLE"))
    a1 = reports.build(manager, "A1", PERIOD, NOW)
    price = {r[0]: r[11] for r in a1.rows}
    assert price[held.bid_no] == "Unknown"
    assert price[sent.bid_no] == "1250.01 (Not verified)"  # half-up to the cent, NV kept
    assert price[partial.bid_no] == "Unknown"
    assert a1.totals == (
        ("Total price as submitted", "Unknown – 1250.01 known + 2 Unknown (1 Not verified)"),
    )
    assert not any(c in ("0", "0.00") for row in a1.rows for c in row)

    _event(held, "E-NODATE", None, None)  # no date, no owner: Unknown, not dropped
    a3 = reports.build(manager, "A3", {"window": "30"}, NOW)
    row = next(r for r in a3.rows if "E-NODATE" in r[4])
    assert row[:2] == ("Unknown", "Unknown") and "lead days 3 (Not verified)" in row[4]
    assert reports.total_text(total([])) == "Unknown – nothing to total"


def test_at_rp5_excel_and_pdf(team: Team) -> None:
    """AT-RP5: every report downloads as Excel and as PDF with the same figures."""
    bid = _bid(team, "SAMPLE-B62C-5")
    now = timezone.now()  # the page runs the report at the real time
    _event(bid, "E-01", now.date() + timedelta(days=10), team.estimator)
    manager, secret = _manager(team)
    client = _client(manager, secret)
    for key, filters in (("A1", PERIOD), ("A3", {"window": "60"})):
        table = reports.build(manager, key, filters, now)
        assert table.rows
        xlsx = client.get(reverse("reports"), {"report": key, "format": "xlsx", **filters})
        book = read_workbook(xlsx.content)
        sheet = next(s for s in book.sheets if s.key == key)
        assert sheet.headers == table.headers and sheet.rows == table.rows
        totals = next(s for s in book.sheets if s.key == f"{key}-totals").rows
        assert ("Restricted bids", "0") in totals and all(t in totals for t in table.totals)

        pdf = client.get(reverse("reports"), {"report": key, "format": "pdf", **filters})
        assert pdf.status_code == 200 and pdf["Content-Type"] == "application/pdf"
        assert pdf.content.startswith(b"%PDF-")
        source = htmllib.unescape(reports.html(table, now))  # what the PDF is drawn from
        for cell in (
            *table.headers,
            *(c for row in table.rows for c in row),
            *(v for _, v in table.totals),
        ):
            assert f">{cell}<" in source
        hashes = set(ReportRun.objects.filter(report=key).values_list("file_sha256", flat=True))
        assert hashes == {
            hashlib.sha256(xlsx.content).hexdigest(),
            hashlib.sha256(pdf.content).hexdigest(),
        }


def test_at_rp6_bid_log_and_workload(team: Team, monkeypatch: pytest.MonkeyPatch) -> None:
    """AT-RP6: the bid log lists every bid in the period with status and result; the workload
    calendar lists every T3 event and pending approval in the window by owner."""
    manager, _ = _manager(team)
    held = _bid(team, "SAMPLE-B62C-A")
    won = _bid(team, "SAMPLE-B62C-B")
    late = _bid(team, "SAMPLE-B62C-C", due_utc=datetime(2027, 6, 1, 19, 0, tzinfo=UTC))
    version = BidVersion.objects.get(bid=won, seq=1)
    version.status = won.status = BidStatus.AWARDED.value
    version.save()
    won.save()
    a1 = reports.build(manager, "A1", PERIOD, NOW)
    rows = {r[0]: r for r in a1.rows}
    assert set(rows) == {held.bid_no, won.bid_no}  # the June bid is outside the period
    assert rows[held.bid_no][7].startswith("On hold") and "(HOLD)" in rows[held.bid_no][7]
    assert rows[held.bid_no][8]  # HOLD reasons listed
    assert rows[held.bid_no][13] == "No result yet" and rows[won.bid_no][13] == "Awarded"
    assert rows[held.bid_no][9] == "Step 0" and rows[held.bid_no][10] == "Unknown"
    assert rows[held.bid_no][2:6] == (
        "Commercial",
        held.business_unit_id,
        held.owner_agency,
        "Prime",
    )
    with pytest.raises(reports.ReportRefused, match="date"):
        reports.build(manager, "A1", {"from": "", "to": "2027-04-30"}, NOW)

    _event(held, "E-01", date(2027, 3, 1), team.estimator)  # 14 days ahead
    _event(held, "E-02", date(2027, 4, 30), team.lead)  # 74 days ahead
    _event(late, "E-03", date(2027, 2, 10), team.estimator)  # already past
    steps.start_step(held.bid_id, 0, by=str(team.estimator.pk))  # waits for Compliance Officer
    a3 = reports.build(manager, "A3", {"window": "30"}, NOW)
    found = [(r[0], r[2], r[3], r[4].split(" ·")[0]) for r in a3.rows]
    assert (
        team.estimator.username,
        held.bid_no,
        "Calendar event (T3)",
        "Questions Due (E-01)",
    ) in found
    assert not any("E-02" in r[3] or "E-03" in r[3] for r in found)
    pending = [r for r in a3.rows if r[3] == "Pending approval"]
    assert [(r[0], r[1], r[2]) for r in pending] == [
        (team.compliance.username, "Unknown", held.bid_no)
    ]
    assert pending[0][4].startswith("Accept step 0")
    counts = dict(a3.totals)
    assert counts[f"Open items: {team.estimator.username}"] == "1"
    assert counts[f"Open items: {team.compliance.username}"] == "1"
    a3_90 = reports.build(manager, "A3", {"window": "90"}, NOW)
    assert any("E-02" in r[4] and r[0] == team.lead.username for r in a3_90.rows)
    assert reportdata.WINDOWS == ("30", "60", "90")


def test_b62c_bid_reports_page_and_runs_never_deleted(team: Team) -> None:
    """11.2 Bid "Reports": open to the bid team, refused to others; report_run kept."""
    bid = _bid(team, "SAMPLE-B62C-PAGE")
    page = _client(team.estimator, team.estimator_secret).get(
        reverse("bid_reports", args=[bid.bid_id])
    )
    body = page.content.decode()
    assert page.status_code == 200 and "Bid summary" in body and 'section id="help"' in body
    other = _client(team.outsider, team.outsider_secret).get(
        reverse("bid_reports", args=[bid.bid_id])
    )
    assert other.status_code == 403
    manager, _ = _manager(team)
    run, _, name = reports.run(manager, "A3", "xlsx", {"window": "90"}, NOW)
    assert name == "A3_20270215_1500.xlsx"
    with pytest.raises(Exception, match="never deleted"):
        run.delete()
