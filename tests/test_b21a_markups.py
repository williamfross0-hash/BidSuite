"""B21a: T6 indirects and markups and the 7.6 price checks (design 7.4 markup, 7.4b T6,
7.6). SAMPLE data only; no real rates, markups or quotes.

Done when (B21 "Markup vs margin and double-recovery checks tested"):
test_b21a_markup_vs_margin and test_b21a_double_recovery_check, with the T6 formula, grid,
access and paging tests after them.
"""

from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager
from decimal import Decimal
from typing import Any

import pytest
from django.db import connection
from django.test import Client
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone
from test_b11a_signin import _account
from test_b17b_wizard import _client
from test_b17c2b_typed_snapshots import _card
from test_b18a_steps import Team, _bid
from test_b19a_grids import _csv
from test_b20a_estimate import _calc, _item, _na, _no_wage_decision

from app.core.contracts import Role
from app.core.models import ChangeLog, DownloadLog
from app.estimating import estimate, evaluation, grids, markups
from app.estimating.acceptance import Outcome
from app.estimating.estimate import save_line
from app.estimating.models import Bid, Markup
from app.rules.contracts import Marker
from app.rules.tracked import Tracked

pytestmark = pytest.mark.django_db
Commit = Callable[..., AbstractContextManager[Any]]
WAGE = "SAMPLE Pipefitter"

# The Product 3 "T6 Indirects and Markups" sheet, row 1, A–N (checked against the workbook,
# 2026-11-30).
T6_HEADERS = [
    "Markup ID", "Category", "Basis", "Applies To", "Rate or Amount",
    "Base Amount (for % of Cost)", "Duration (for Per Duration)", "Duration Unit",
    "Calculated Amount", "Markup on Cost or Margin on Revenue", "Source/Approval",
    "OCIP/CCIP Enrolled (Y/N)", "Contingency Owner", "Approver",
]  # fmt: skip


@pytest.fixture
def team() -> Team:
    t = Team()
    # SAMPLE company labor card: base 40, fringe 10, burden 30 % (copied at bid start).
    _card(t.admin, timezone.localdate(), [(WAGE, "40", "10", "30")], "SAMPLE card")
    return t


@pytest.fixture
def probes() -> Iterator[None]:
    """Since B22 the app registers the T7 Quote place itself: put back what was there."""
    saved = dict(markups._PRICED_IN)
    yield
    for place in ("Quote", "Labor burden"):
        markups.register_priced_in(place, saved.get(place))


def _amount(row: Markup) -> Tracked:
    t: Tracked = getattr(row, "amount")  # noqa: B009 (TrackedField property)
    return t


def _n(v: str) -> Tracked:
    return Tracked(Decimal(v), Marker.NONE)


def _row(markup_id: str, category: str, basis: str, rate: str, **kw: str) -> dict[str, str]:
    return {
        "markup_id": markup_id,
        "category": category,
        "basis": basis,
        "rate": rate,
        "on_cost_or_margin": "Markup on Cost",
    } | kw


def _save(bid: Bid, team: Team, data: dict[str, str], row: Markup | None = None) -> Markup:
    saved: Markup = grids.save_row(grids.GRIDS["markups"], bid, team.estimator, data, row)
    return saved


def _priced_bid(team: Team, bid_no: str) -> Bid:
    """A SAMPLE bid: one T5 line of 5500 (3900 labor + 1500 material + N/A equipment + 0 sub
    + 100 ODC), a GC Fixed indirect of 500 and a 25 % Fee on the 6000 cost."""
    bid = _bid(team, bid_no)
    _no_wage_decision(bid, team)
    _item(bid, team, "MP-EST-0001")
    save_line(bid, "MP-EST-0001", _calc(equip_hours=_na("SAMPLE no equipment")), by=team.estimator)
    _save(bid, team, _row("MK-001", "GC Fixed", "Fixed", "500", applies_to="SAMPLE trailer"))
    _save(bid, team, _row("MK-002", "Fee", "% of Cost", "0.25", base_amount="6000"))
    return bid


def test_b21a_markup_vs_margin(
    team: Team, probes: None, django_capture_on_commit_callbacks: Commit
) -> None:
    """B21 Done when (7.6): markup on cost and margin on revenue are separate fields and
    both are shown: selling price = cost x (1 + markup), margin = (price - cost) / price.
    Cost 6000 with a 1500 markup: markup 25 %, price 7500, margin 20 % (not 25 %)."""
    with django_capture_on_commit_callbacks(execute=True):
        bid = _priced_bid(team, "SAMPLE-B21A-1")
    s = markups.price_summary(bid)
    assert (s.direct.known_subtotal, s.indirects.known_subtotal) == (Decimal(5500), Decimal(500))
    assert s.cost.value == Decimal(6000) and s.markups.known_subtotal == Decimal(1500)
    assert s.markup.value == Decimal("0.25")
    assert s.price.value == Decimal(7500)
    assert s.margin.value == Decimal("0.2")
    assert s.markup.value != s.margin.value  # 7.6: separate fields, never confused

    result = markups.markup_vs_margin(bid)
    assert result.outcome is Outcome.PASSED
    assert result.reasons == (
        "cost 6000.00", "markup on cost 25.00%", "selling price 7500.00",
        "margin on revenue 20.00%",
    )  # fmt: skip
    ev = evaluation.evaluate(bid)
    totals = {t.label: t.text for t in ev.totals}
    assert totals[markups.PRICE_LABEL] == "7500.0000 known"
    assert (totals[markups.INDIRECT_LABEL], totals[markups.MARKUP_LABEL]) == (
        "500.0000 known", "1500.0000 known",
    )  # fmt: skip
    qa = {c.check_id: c for c in ev.qa}
    assert qa[markups.CHECK_MARGIN].outcome == "Passed"
    client = _client(team.estimator, team.estimator_secret)
    page = client.get(reverse("bid_page", args=[bid.bid_id])).content.decode()
    assert "markup on cost 25.00%" in page and "margin on revenue 20.00%" in page
    assert "Indirects and markups" in page  # the T6 link

    # Unknown never becomes zero: an Unknown rate makes the markup, price and margin Unknown,
    # and the price total shows the known subtotal plus one unpriced item.
    with django_capture_on_commit_callbacks(execute=True):
        _save(bid, team, _row("MK-003", "Overhead", "% of Cost", "", base_amount="6000"))
    s = markups.price_summary(bid)
    assert s.markup.marker is Marker.UNKNOWN and s.price.value is None
    assert s.margin.value is None
    assert markups.markup_vs_margin(bid).outcome is Outcome.NOT_VERIFIED
    totals = {t.label: t.text for t in evaluation.evaluate(bid).totals}
    assert totals[markups.PRICE_LABEL] == "7500.0000 known + 1 unpriced item"

    # No cost yet: division by zero is Unknown, not an error and not 0 %.
    empty = _bid(team, "SAMPLE-B21A-1B")
    s = markups.price_summary(empty)
    assert s.markup.value is None and s.margin.value is None


def test_b21a_double_recovery_check(
    team: Team, probes: None, django_capture_on_commit_callbacks: Commit
) -> None:
    """B21 Done when (7.6): the check flags any cost category priced in more than one of
    quote, labor burden, indirect and markup. Not applicable and Known zero rows do not
    price a category; places with nothing recorded are Not verified, never Passed."""
    bid = _bid(team, "SAMPLE-B21A-2")
    _save(bid, team, _row("MK-001", "Tax", "Fixed", "250"))
    _save(bid, team, _row("MK-002", "Bond", "Fixed", "Known zero: SAMPLE bond in the quote"))
    _save(bid, team, _row("MK-003", "Insurance", "Fixed", "Not applicable: SAMPLE OCIP"))
    _save(bid, team, _row("MK-004", "Fee", "Fixed", "1000"))

    result = markups.double_recovery(bid)
    assert result.outcome is Outcome.NOT_VERIFIED  # labor burden not recorded yet
    assert "Labor burden: Not verified" in result.reasons[0]
    assert "Quote" not in result.reasons[0]  # T7 (B22) records it: no quote selected here

    # SAMPLE probes in place of T7 (B22) and a burden record: the quote prices tax and
    # bond, labor burden prices insurance.
    markups.register_priced_in("Quote", lambda b: {"Tax", "Bond"})
    markups.register_priced_in("Labor burden", lambda b: {"Insurance"})
    result = markups.double_recovery(bid)
    assert result.outcome is Outcome.FAILED
    assert result.reasons == ("Tax: priced in Quote, Indirect",)  # Bond 0, Insurance N/A
    qa = {c.check_id: c for c in evaluation.evaluate(bid).qa}
    assert qa[markups.CHECK_RECOVERY].outcome == "Failed"
    holds = evaluation.evaluate(bid).hold_reasons
    assert all("Double-recovery" not in h.text for h in holds)  # QA: it does not hold the bid

    # Pricing insurance on T6 as well as in burden is flagged too.
    _save(bid, team, _row("MK-005", "Insurance", "Fixed", "75"))
    assert markups.double_recovery(bid).reasons == (
        "Insurance: priced in Labor burden, Indirect",
        "Tax: priced in Quote, Indirect",
    )
    # Removing the doubles (Known zero, with a reason) passes the check.
    for markup_id, category in (("MK-001", "Tax"), ("MK-005", "Insurance")):
        row = Markup.objects.get(bid=bid, markup_id=markup_id)
        _save(bid, team, _row(markup_id, category, "Fixed", "Known zero: SAMPLE removed"), row)
    assert markups.double_recovery(bid).outcome is Outcome.PASSED
    with pytest.raises(ValueError):
        markups.register_priced_in("Indirect", lambda b: set())  # T6 supplies it itself


def test_b21a_t6_formula() -> None:
    """Product 3 T6 I: Fixed -> E; % of Cost -> E x F; Per Duration -> E x G; any missing
    input -> Unknown; Not applicable as a factor is refused (5.1)."""
    unk = Tracked.unknown("SAMPLE not entered")
    assert markups.amount("Fixed", _n("500"), unk, unk).value == Decimal(500)
    assert markups.amount("% of Cost", _n("0.1"), _n("6000"), unk).value == Decimal(600)
    assert markups.amount("Per Duration", _n("1200"), unk, _n("12")).value == Decimal(14400)
    assert markups.amount("Per Duration", _n("1200"), _n("1"), unk).marker is Marker.UNKNOWN
    assert markups.amount("% of Cost", unk, _n("6000"), unk).value is None
    verified = markups.amount("Fixed", Tracked(Decimal(5), Marker.NOT_VERIFIED), unk, unk)
    assert verified.marker is Marker.NOT_VERIFIED and verified.source_ref == markups.SOURCE
    na = Tracked.not_applicable("SAMPLE no permit")
    assert markups.amount("Fixed", na, unk, unk).marker is Marker.NOT_APPLICABLE
    with pytest.raises(grids.GridInputError) as exc:
        markups.amount("% of Cost", _n("0.1"), na, unk)
    assert "base_amount" in exc.value.errors


def test_b21a_t6_grid_edit_and_export(
    team: Team, django_capture_on_commit_callbacks: Commit
) -> None:
    """T6 rows are added and edited on the grid and exported with the 14 Product 3 headers
    in order; Calculated Amount is never typed, shows its formula and is worked out again
    on every save; lists, Y/N and the approver (bid team) are checked."""
    with django_capture_on_commit_callbacks(execute=True):
        bid = _bid(team, "SAMPLE-B21A-3")
    client = _client(team.estimator, team.estimator_secret)
    grid_url = reverse("bid_grid", args=[bid.bid_id, "markups"])
    new_url = reverse("bid_grid_new", args=[bid.bid_id, "markups"])
    form = client.get(new_url).content.decode()
    assert 'name="amount"' not in form
    data = _row("MK-001", "GC Time-Related", "Per Duration", "1200", duration="12",
                duration_unit="weeks", amount="1", ocip_enrolled="N",
                approver=str(team.estimator.pk))  # fmt: skip
    with django_capture_on_commit_callbacks(execute=True):
        r = client.post(new_url, data)
        assert r.status_code == 302 and r["Location"] == grid_url
    row = Markup.objects.get(bid=bid, markup_id="MK-001")
    assert _amount(row).value == Decimal(14400) and row.ocip_enrolled is False
    page = client.get(grid_url).content.decode()
    assert "IF(C=&quot;Per Duration&quot;" in page and '<td class="num">14,400.00</td>' in page

    edit_url = reverse("bid_grid_row", args=[bid.bid_id, "markups", "MK-001"])
    with django_capture_on_commit_callbacks(execute=True):
        r = client.post(edit_url, data | {"duration": "", "ocip_enrolled": "Y"})
        assert r.status_code == 302
    row.refresh_from_db()
    assert _amount(row).marker is Marker.UNKNOWN and row.ocip_enrolled is True
    assert ChangeLog.objects.filter(
        bid_id=str(bid.bid_id), record_type="estimating.Markup", field="amount_m"
    ).exists()

    t6 = grids.GRIDS["markups"]

    def refused(**changes: str) -> dict[str, str]:
        with pytest.raises(grids.GridInputError) as exc:
            grids.save_row(t6, bid, team.estimator, data | {"markup_id": "MK-009"} | changes)
        return exc.value.errors

    assert "listed values" in refused(category="Profit")["category"]
    assert "listed values" in refused(basis="Per Unit")["basis"]
    assert "listed values" in refused(on_cost_or_margin="MarkupOnCost")["on_cost_or_margin"]
    assert "listed values" in refused(ocip_enrolled="Yes")["ocip_enrolled"]
    assert "required" in refused(basis="")["basis"]
    outsider, _ = _account("b21a-outsider")
    assert "bid team" in refused(approver=str(outsider.pk))["approver"]
    assert "Known zero" in refused(rate="0")["rate"]
    assert "duration" in refused(duration="Not applicable: SAMPLE")
    assert "already used" in refused(markup_id="MK-001")["markup_id"]

    export = client.get(reverse("bid_grid_export", args=[bid.bid_id, "markups"]))
    rows = _csv(export)
    assert rows[0] == T6_HEADERS and len(rows) == 2
    got = dict(zip(T6_HEADERS, rows[1], strict=True))
    assert (got["Calculated Amount"], got["Duration (for Per Duration)"]) == ("Unknown", "Unknown")
    assert (got["OCIP/CCIP Enrolled (Y/N)"], got["Approver"]) == ("Y", team.estimator.username)
    assert DownloadLog.objects.filter(file_ref=f"grid:T6:{bid.bid_id}", outcome="Allowed")


@pytest.mark.parametrize("who", ["outsider", "admin", "signed_out"])
def test_b21a_only_the_bid_team_opens_t6(team: Team, who: str) -> None:
    bid = _bid(team, f"SAMPLE-B21A-{who}")
    if who == "outsider":
        user, secret = _account("b21a-outsider2")
        client = _client(user, secret)
    elif who == "admin":
        user, secret = _account("b21a-admin2", role=Role.ADMINISTRATOR)
        client = _client(user, secret)
    else:
        client = Client()
    for name in ("bid_grid", "bid_grid_new", "bid_grid_export"):
        r = client.get(reverse(name, args=[bid.bid_id, "markups"]))
        assert r.status_code == (302 if who == "signed_out" else 403)


def test_b21a_checks_use_a_fixed_number_of_queries(team: Team, probes: None) -> None:
    """AT-X4 / 11.6: the price summary and the double-recovery check read T5 and T6 with set
    queries, never one query per row."""
    bid = _priced_bid(team, "SAMPLE-B21A-4")
    with CaptureQueriesContext(connection) as small:
        markups.price_summary(bid)
        markups.double_recovery(bid)
    for n in range(3, 40):
        _save(bid, team, _row(f"MK-{n:03d}", "Permit", "Fixed", str(n)))
    with CaptureQueriesContext(connection) as large:
        s = markups.price_summary(bid)
        markups.double_recovery(bid)
    assert len(large.captured_queries) == len(small.captured_queries) <= 4
    assert s.indirects.component_count == 38
    assert estimate.direct_cost_total(bid).known_subtotal == Decimal(5500)
