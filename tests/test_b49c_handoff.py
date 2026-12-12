"""B49c: B7 Award handoff pack and the 7.12 schedule of values (design 7.9b B7, 7.12, 5.1,
4C marking; AT-RP13).

Done when: AT-RP13 (the pack is made only from an accepted award-setup record and matches
its scope, budget, quotes, risks and deliverables); the pack is refused while the setup is
not accepted; the schedule of values comes from the awarded version's T10 lines with the
program doing every total (Unknown stays Unknown); every generated page carries the bid's
CUI banner top and bottom. SAMPLE data only.
"""

import io
from dataclasses import replace
from datetime import UTC, date, datetime
from decimal import Decimal

import pytest
from django.urls import reverse
from openpyxl import load_workbook
from test_b17b_wizard import _client
from test_b18a_steps import Team, _bid
from test_b18a_steps import team as team
from test_b19a_grids import _file
from test_b22_quotes import _quote
from test_b26a_workbook import _req
from test_b49a_award import _award_doc, _awarded

from app.core.models import User
from app.estimating import award, handoff, reports, sov
from app.estimating.models import (
    AwardArea,
    AwardObligationKind,
    Bid,
    BidCategory,
    BidformLine,
    BidVersion,
    EstimateLine,
    Exclusion,
    QuoteLevel,
    ReportRun,
    Risk,
    ScopeAssignment,
)
from app.estimating.rawdata import banner
from app.estimating.reconcile import tracked
from app.estimating.reports import ReportRefused, money_text, total_text
from app.rules.contracts import Marker
from app.rules.tracked import Tracked, TrackedDate, total

pytestmark = pytest.mark.django_db


def _money(text: str) -> Tracked:
    return Tracked(Decimal(text), Marker.NONE)


def _t10(version: BidVersion, line: str, extended: Tracked, by: User, kind: str = "Base") -> None:
    """SAMPLE T10 line of the awarded version (raw save; reconciliation is B24a's)."""
    row = BidformLine(bid_id=version.bid_id, version=version, bid_line=line, bid_item=line,
                      description=f"SAMPLE work {line}", unit="LS",
                      unit_rate_basis="SellingPriceOverOwnerQty", line_type=kind,
                      in_evaluated_total=kind == "Base", created_by=by)  # fmt: skip
    for name in ("internal_qty", "qty_variance", "cost_rollup", "alloc_indirects",
                 "alloc_markup", "selling_price", "evaluated_amount", "difference"):  # fmt: skip
        setattr(row, name, Tracked.unknown("SAMPLE"))
    setattr(row, "owner_qty", _money("1"))  # noqa: B010
    setattr(row, "unit_price", extended)  # noqa: B010
    setattr(row, "extended", extended)  # noqa: B010
    row.save()


def _records(bid: Bid, team: Team) -> BidVersion:
    """SAMPLE scope, exclusion, risk, selected quote, Performance deliverable and T10 lines
    on the awarded bid; returns the awarded version."""
    setup = award.setup_of(bid)
    assert setup is not None
    version, est = setup.version, team.estimator
    ScopeAssignment(bid=bid, version=version, item_id="MP-EST-0001", performer="Self-perform",
                    basis="SAMPLE scope basis", created_by=est).save()  # fmt: skip
    Exclusion.objects.create(bid=bid, exclusion_id="EX-49C", description="SAMPLE exclusion",
                             reason="SAMPLE reason", owner="SAMPLE owner",
                             created_by=est)  # fmt: skip
    risk = Risk(bid=bid, risk_id="R-49C", description="SAMPLE award risk", basis="SAMPLE",
                treatment="Contingency", owner=est, created_by=est)  # fmt: skip
    unknown = Tracked.unknown("SAMPLE")
    for name, value in (("low", _money("10")), ("likely", _money("20.505")),
                        ("high", unknown), ("carried", _money("20"))):  # fmt: skip
        setattr(risk, name, value)
    risk.save()
    quote_file = _file(bid, "SAMPLE-quote.pdf", est)
    _quote(bid, team, "QL-49C", quote_file.file_id, selected="Y", quote_ref="SAMPLE-Q-1",
           selection_reason="SAMPLE lowest compliant")  # fmt: skip
    _quote(bid, team, "QL-49D", quote_file.file_id, bidder="SAMPLE Other Supply")
    _req(bid, team, "R-PERF-1", due_phase="Performance", proof_required="SAMPLE O&M manuals")
    _req(bid, team, "R-OFFER-1", due_phase="With Offer")
    _t10(version, "0001", _money("1000.005"), est)
    _t10(version, "0002", _money("250"), est)
    _t10(version, "0003", Tracked.unknown("SAMPLE not priced"), est)
    _t10(version, "0004", _money("75"), est, kind="Option")
    return version


def _accepted(team: Team, bid_no: str, cui: bool = False) -> tuple[Bid, BidVersion]:
    bid = _awarded(team, bid_no)
    if cui:
        BidCategory.objects.create(bid=bid, category="CUI", created_by=team.estimator)
    version = _records(bid, team)
    award.link_award_document(bid, _award_doc(bid, team), by=team.estimator)
    award.set_contract(bid, by=team.lead, contract_number="SAMPLE-C-49C",
                       contract_type="SAMPLE firm fixed",
                       dates={"notice_to_proceed": TrackedDate(date(2027, 1, 4), Marker.NONE,
                                                               "D-900 p.2")})  # fmt: skip
    diff = award.add_difference(bid, by=team.estimator, area=AwardArea.SCOPE, submitted="SAMPLE a",
                                awarded="SAMPLE b", owner=team.estimator,
                                price_differs=False)  # fmt: skip
    award.add_obligation(bid, by=team.estimator, kind=AwardObligationKind.PERFORMANCE_BOND,
                         form="SAMPLE bond form",
                         due=TrackedDate(date(2027, 1, 10), Marker.NONE))  # fmt: skip
    award.accept_terms(bid, by=team.lead)
    with pytest.raises(ReportRefused, match="accepted award setup"):  # still open
        reports.run_bid(team.estimator, bid, "B7", "xlsx", {})
    award.approve_difference(bid, diff.diff_no, by=team.manager, designation="Bid Manager")
    award.accept(bid, by=team.manager)
    return bid, version


def _section(table: reports.ReportTable, name: str) -> list[tuple[str, ...]]:
    return [r for r in table.rows if r[0] == name]


def test_at_rp13_award_handoff_pack(team: Team) -> None:
    """AT-RP13: the handoff pack is made only from an accepted award-setup record and matches
    its scope, budget, quotes, risks and deliverables."""
    bid = _awarded(team, "SAMPLE-B49C-RP13")
    with pytest.raises(ReportRefused, match="Award document not linked"):
        handoff.pack(team.estimator, bid, {})
    assert not ReportRun.objects.filter(report="B7").exists()  # a refusal makes no file

    bid, version = _accepted(team, "SAMPLE-B49C-RP13B")
    table = handoff.pack(team.estimator, bid, {})
    scope = _section(table, "Scope")
    assert [(r[1], r[3]) for r in scope] == [
        (a.item_id, a.performer) for a in ScopeAssignment.objects.filter(bid=bid, version=version)
    ]
    assert [r[1] for r in _section(table, "Exclusion")] == ["EX-49C"]
    lines = list(EstimateLine.objects.filter(bid=bid))
    budget = {r[1]: r[4] for r in _section(table, "Budget (T5)")}
    assert set(budget) == {ln.cost_code or "Unknown" for ln in lines}
    every = total(tracked(ln, "direct_cost") for ln in lines)
    assert dict(table.totals)["Budget, T5 direct cost"] == total_text(every)
    quotes = _section(table, "Quote carried (T7)")
    carried = QuoteLevel.objects.get(bid=bid, level_id="QL-49C")
    assert [q[1] for q in quotes] == ["QL-49C"]  # only the selected quote
    assert quotes[0][4] == money_text(tracked(carried, "leveled_amount"))
    (risk,) = _section(table, "Risk (T9)")
    assert risk[1] == "R-49C" and "likely 20.51" in risk[4] and "carried 20.00" in risk[4]
    assert [r[1] for r in _section(table, "Deliverable (T1)")] == ["R-PERF-1"]
    contract = {r[1]: r[2] for r in _section(table, "Contract (7.12)")}
    assert (
        contract["Contract number"] == "SAMPLE-C-49C" and contract["Award document (T2)"] == "D-900"
    )
    dates = {r[1]: r[4] for r in _section(table, "Key dates (7.12)")}
    assert dates["Notice to proceed"] == "2027-01-04" and dates["Contract start"] == "Unknown"
    assert [r[4] for r in _section(table, "Award difference")] == ["Manual"]
    (bond,) = _section(table, "Bonds and insurance")
    assert bond[4] == "Open" and "no evidence file" in bond[5]  # open ones listed
    assert dict(table.totals)["Bonds and insurance open"] == "1 of 1"
    assert len(_section(table, "Schedule of values")) == 4

    # One workbook and one PDF, each logged with the bid (7.9b).
    for fmt in ("xlsx", "pdf"):
        row, data, name = reports.run_bid(team.estimator, bid, "B7", fmt, {})
        assert name.endswith(f".{fmt}") and data
        assert ReportRun.objects.filter(pk=row.pk, report="B7", filters__bid=str(bid.bid_id))
    with pytest.raises(ReportRefused, match="open the bid"):
        reports.run_bid(team.outsider, bid, "B7", "pdf", {})


def test_b49c_schedule_of_values_totals(team: Team) -> None:
    """7.12: the schedule of values comes from the awarded version's T10 lines; the program
    does every total, an Unknown line keeps the contract sum Unknown (5.1)."""
    bid, version = _accepted(team, "SAMPLE-B49C-SOV")
    s = sov.schedule(bid)
    assert s.version.pk == version.pk
    assert [ln.bid_line for ln in s.lines] == ["0001", "0002", "0003", "0004"]
    assert s.lines[0].value.value == Decimal("1000.01")  # cents, half-up (5.1)
    assert total_text(s.contract_sum) == "Unknown – 1250.01 known + 1 Unknown"
    assert total_text(s.other) == "75.00"
    rows = sov.rows(s)
    assert rows[2][6] == "Unknown" and "0" not in rows[2][6]  # never shown as zero
    table = sov.build(team.estimator, bid, {})
    assert dict(table.totals)["Contract sum (Base lines)"] == total_text(s.contract_sum)
    # No award, no schedule.
    with pytest.raises(ReportRefused, match="no award setup"):
        sov.schedule(_bid(team, "SAMPLE-B49C-NONE"))


def test_b49c_cui_banner_every_page(team: Team) -> None:
    """Every page of the generated files carries the bid's banner at the top and bottom:
    each sheet's print header and footer (bold capitals) and the PDF page margins."""
    bid, _ = _accepted(team, "SAMPLE-B49C-CUI", cui=True)
    _, data, _ = reports.run_bid(team.estimator, bid, "B7", "xlsx", {})
    book = load_workbook(io.BytesIO(data))
    for ws in book.worksheets:
        for edge in (ws.oddHeader, ws.oddFooter):
            assert edge is not None
            assert edge.center.text == "CUI", ws.title
            assert edge.center.font == "-,Bold"
    table = handoff.pack(team.estimator, bid, {})
    page = reports.html(replace(table, marking=banner(bid)), datetime.now(UTC))
    assert '@top-center { content: "CUI"' in page and '@bottom-center { content: "CUI"' in page
    _, pdf, _ = reports.run_bid(team.estimator, bid, "SOV", "pdf", {})
    assert pdf.startswith(b"%PDF")

    client = _client(team.estimator, team.estimator_secret)
    url = reverse("bid_reports", args=[bid.bid_id])
    page_html = client.get(url).content.decode()
    later = page_html.split('id="bid-reports-later"')[1].split("</ul>")[0]
    assert "Award handoff pack" not in later and "Schedule of values" in page_html
    response = client.get(url, {"report": "B7", "format": "pdf"})
    assert response.status_code == 200 and response.getvalue().startswith(b"%PDF")
