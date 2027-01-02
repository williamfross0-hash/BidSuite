"""CS2d (design 7.15.3): the switch, one price everywhere, and who changes it. SAMPLE only."""

from dataclasses import replace
from datetime import date
from decimal import Decimal as D
from typing import Any

import pytest
from test_b17b_wizard import _client
from test_b18a_steps import Team, _bid
from test_b18a_steps import team as team
from test_b19a_grids import _file
from test_b20a_estimate import _calc, _item, _na
from test_b21a_markups import _row, _save
from test_b24_reconcile import _line
from test_b26b_live_formulas import Book, _check_all
from test_b59b_wage_decisions import _money
from test_cs2_page import FITTER, FORM, _company, _post, n

from app.estimating import (
    bidreports,
    costsummaryprice,
    estimate,
    evaluation,
    markups,
    pricetier,
    reconcile,
    reprice,
    repricing,
    steps,
    wagedecisions,
    workbook,
    workbooklive,
)
from app.estimating import costsummarybid as csb
from app.estimating.models import (
    ALLOC_METHODS,
    ApprovalAction,
    Bid,
    ChangeEvent,
    CostSummary,
    EstimateLine,
    StepApproval,
)
from app.rules.contracts import Marker
from app.rules.tracked import Tracked

pytestmark = pytest.mark.django_db
PRICE = D("2550424.63")  # the design's SAMPLE price, $2,550,425 to the dollar


def _two_lines(team: Team, no: str) -> Bid:
    """The design's SAMPLE scope on two bid lines: 7,500 and 2,500 fitter hours."""
    bid = _bid(team, no)
    for item, clin, hours, mat, sub, equip in (
        ("MP-EST-0001", "0001", "7500", "40", "200000", "1000"),
        ("MP-EST-0002", "0002", "2500", "80", "0", "0"),
    ):
        _item(bid, team, item)
        none = _na("SAMPLE none")
        inputs = _calc(
            hours, prod_rate=n("1"), mat_unit_cost=n(mat),
            sub_cost=n(sub) if sub != "0" else none, odc=n("25000") if sub != "0" else none,
            equip_hours=n(equip) if equip != "0" else none, equip_rate=n("75"),
            texts={"wage_class": FITTER, "bid_item": clin},
        )  # fmt: skip
        estimate.save_line(bid, item, inputs, by=team.estimator)
    _save(bid, team, _row("M-01", "Fee", "Fixed", "1000"))
    repricing.set_method(bid, ALLOC_METHODS[0], by=team.estimator)
    blank = Tracked.unknown("not entered")
    for clin in ("0001", "0002"):
        line = _line("1", "1", bid_item=clin, unit_rate_basis="LumpSumLine",
                     alloc_indirects=blank, alloc_markup=blank)  # fmt: skip
        reconcile.save_line(bid, clin, line, by=team.estimator)
    return bid


def _snapshot(bid: Bid) -> dict[str, Any]:
    """Everything a reader of the price sees."""
    ev = evaluation.evaluate(bid)
    lines = {
        ln.item_id: [csb.value(ln, c) for c in ("labor_cost", "direct_cost")]
        for ln in estimate.lines(bid)
    }
    return {
        "summary": markups.price_summary(bid), "lines": lines,
        "bidform": [reconcile.tracked(r, "extended") for r in reconcile.lines(bid)],
        "totals": [(t.label, t.text) for t in ev.totals],
        "qa": [(c.check_id, c.outcome, c.reasons) for c in ev.qa],
        "release": [(c.check_id, c.outcome, c.reasons) for c in ev.release_checks],
    }  # fmt: skip


def _start(team: Team, bid: Bid) -> tuple[Any, str]:
    client = _client(team.estimator, team.estimator_secret)
    url = f"/bids/{bid.bid_id}/cost-summary/"
    assert _post(client, url, "start", year="2026").status_code == 302
    assert _post(client, url, "save", revision="1", **FORM).status_code == 302
    return client, url


def _switch(client: Any, url: str, way: str) -> Any:
    page = _post(client, url, f"compare_{way}").content.decode()
    shown = page.split('name="shown" value="')[1].split('"')[0].replace("&gt;", ">")
    return _post(client, url, f"switch_{way}", shown=shown)


def test_at_cs4_one_price(team: Team) -> None:
    """AT-CS4: on a bid that uses the page, every reader shows its price; a bid that does not
    has the same price before and after the page is used, and after switching back."""
    _company(team)
    bid = _two_lines(team, "SAMPLE-CS4")
    before = _snapshot(bid)
    client, url = _start(team, bid)
    assert _snapshot(bid) == before  # a trial changes nothing

    page = _post(client, url, "compare_on").content.decode()
    assert "$2,550,424.63" in page and "1 row of Indirects and markups" in page
    assert _snapshot(bid) == before and not CostSummary.objects.get().in_use  # only looked
    assert _post(client, url, "switch_on", shown="1>2").status_code == 409
    assert _switch(client, url, "on").status_code == 302

    found = markups.price_summary(bid)
    assert found.price.to_cents().value == PRICE == pricetier.price_cents(bid)
    rows = reconcile.lines(bid)
    assert sum((csb.value(r, "extended").value or D(0) for r in rows), D(0)) == PRICE
    checked = reconcile.reconcile(bid)
    assert checked.failures == [] and checked.bid_lines.value == PRICE
    totals = dict(_snapshot(bid)["totals"])
    assert any(text.startswith("2550424.63") for text in totals.values()), totals
    report = bidreports.summary(team.estimator, bid, {})
    assert any("2550424.63" in str(c).replace(",", "") for row in report.rows for c in row)
    # The labor is shared back by hours and the lines still add up to it.
    labor = {ln.item_id: csb.value(ln, "labor_cost").value for ln in estimate.lines(bid)}
    assert labor == {"MP-EST-0001": D("775800"), "MP-EST-0002": D("258600")}
    assert reprice.count(bid) == 0  # no line is priced at its own rate any more
    grid = client.get(f"/bids/{bid.bid_id}/grids/markups/").content.decode()
    assert "the rows here are not in the price" in grid

    assert _switch(client, url, "off").status_code == 302
    after = _snapshot(bid)
    assert after["summary"] == before["summary"] and after["bidform"] == before["bidform"]
    assert after["lines"] == before["lines"] and after["qa"] == before["qa"]


def test_at_cs5_who_changes_it(team: Team) -> None:
    """AT-CS5: the Estimator and the Pricing Approver change a rate, which is logged and reopens
    the price approval; anyone else is refused; a missing rate gives Unknown, never zero."""
    from test_cs2_page import _approver

    from app.core.models import ChangeLog

    _company(team)
    bid = _two_lines(team, "SAMPLE-CS5")
    client, url = _start(team, bid)
    assert _switch(client, url, "on").status_code == 302
    user, secret = _approver(team, bid)
    for person, login in ((team.estimator, client), (user, _client(user, secret))):
        StepApproval.objects.create(
            bid=bid, step_id=steps.PRICE_STEP, action=ApprovalAction.PRICE_APPROVAL,
            person=team.pricing, designation="Pricing Approver", on=date(2026, 12, 1),
            official_name="SAMPLE Pricing", evidence_file="SAMPLE-evidence.pdf",
            created_by=team.pricing, price_seen=pricetier.price_cents(bid),
        )  # fmt: skip
        summary = CostSummary.objects.get()
        overtime = "21" if person == team.estimator else "22"
        form = FORM | {"overtime_pct": overtime}
        was = pricetier.price_cents(bid)
        assert _post(login, url, "save", revision=str(summary.revision), **form).status_code == 302
        assert (pricetier.price_cents(bid) or D(0)) > (was or D(0))
        assert not steps._active(bid, steps.PRICE_STEP, ApprovalAction.PRICE_APPROVAL).exists()
        assert ChangeEvent.objects.latest("pk").detail == "Cost Summary changed"
        assert ChangeLog.objects.filter(
            record_type="estimating.CostSummary", person=str(person.pk), new=f"{overtime}.0000"
        ).exists()
    outsider = _client(team.admin, team.admin_secret)
    assert _post(outsider, url, "save", revision="5", **FORM).status_code == 403

    revision = str(CostSummary.objects.get().revision)
    gap = FORM | {"class_0": "SAMPLE foreman", "regular_2026_0": "", "premium_2026_0": "26"}
    assert _post(client, url, "save", revision=revision, **gap).status_code == 302
    assert markups.price_summary(bid).price.marker is Marker.UNKNOWN
    line = EstimateLine.objects.get(bid=bid, item_id="MP-EST-0001")
    assert csb.value(line, "labor_cost").marker is Marker.UNKNOWN


def test_cs2d_the_estimate_goes_on_feeding_the_price(team: Team) -> None:
    """A line changed on the Estimate moves the hours, the price and the bid form with it."""
    _company(team)
    bid = _two_lines(team, "SAMPLE-CS2D-1")
    client, url = _start(team, bid)
    _switch(client, url, "on")
    line = EstimateLine.objects.get(bid=bid, item_id="MP-EST-0002")
    inputs = replace(estimate.inputs_of(line), prod_rate=n("0.5"))  # twice the hours
    estimate.save_line(bid, "MP-EST-0002", inputs, by=team.estimator)
    summary = CostSummary.objects.get()
    made = csb.result(csb.read(summary), csb.costs(bid))
    assert made.labor.man_hours.known_subtotal == 17500
    assert markups.price_summary(bid).price.to_cents().value == made.final.known_subtotal
    assert reconcile.reconcile(bid).failures == []
    labor = sum((csb.value(x, "labor_cost").value or D(0) for x in estimate.lines(bid)), D(0))
    assert labor == made.labor.cost.known_subtotal


def test_cs2d_an_unfinished_page_or_a_closed_bid_is_not_switched(team: Team) -> None:
    _company(team)
    bid = _two_lines(team, "SAMPLE-CS2D-2")
    client, url = _start(team, bid)
    _post(client, url, "save", revision="2", **(FORM | {"bond_pct": ""}))
    refused = _post(client, url, "compare_on")
    assert refused.status_code == 400 and "fill in what is missing" in refused.content.decode()
    _post(client, url, "save", revision="3", **FORM)
    assert _switch(client, url, "on").status_code == 302
    version = bid.versions.order_by("-seq").first()
    assert version is not None
    type(version).objects.filter(pk=version.pk).update(status="SUBMITTED")
    kept = markups.price_summary(bid).price
    dearer = FORM | {"revision": "5", "profit_pct": "9"}
    for action, extra in (("compare_off", {}), ("save", dearer)):
        assert _post(client, url, action, **extra).status_code == 400, action
    assert markups.price_summary(bid).price == kept
    assert costsummaryprice.in_use(bid)


def test_cs2d_the_workbook_shows_the_same_price(team: Team) -> None:
    """7.9: the live formulas of a switched bid give BidSuite's own figures."""
    _company(team)
    bid = _two_lines(team, "SAMPLE-CS2D-3")
    client, url = _start(team, bid)
    _switch(client, url, "on")
    book = Book(workbook.export_workbook(bid, team.estimator.username))
    assert _check_all(book, bid) > 0
    price = book.value(workbooklive.PRICE_CHECK, 8, 2)
    assert price == float(PRICE)


def test_cs2d_rates_are_checked_against_the_wage_decision(team: Team) -> None:
    """7.15.3, 7.4d: a class rate below the decision's base and fringe, or a class it does not
    list, is a G-5 reason."""
    _company(team)
    bid = _two_lines(team, "SAMPLE-CS2D-4")
    client, url = _start(team, bid)
    d = wagedecisions.add_decision(
        bid, by=team.estimator, identifier="SAMPLE-WD-0001", modification_no="0",
        locality="SAMPLE County", construction_type="Building",
        source_url="https://sam.gov/SAMPLE",
    )  # fmt: skip
    for name, base in ((FITTER, "60"), ("SAMPLE foreman", "50")):
        wagedecisions.add_rate(
            d, name, by=team.estimator, base_rate=_money(base), fringe=_money("11")
        )
    wagedecisions.record_check(d, by=team.lead)
    file = _file(bid, "SAMPLE-determination.pdf", team.lead)
    wagedecisions.determine(d, by=team.lead, authority="SAMPLE", file_id=str(file.pk))
    assert not [p for p in wagedecisions.problems(bid) if p.startswith("Cost Summary")]
    _switch(client, url, "on")
    found = [p for p in wagedecisions.problems(bid) if p.startswith("Cost Summary")]
    assert len(found) == 2
    assert any("SAMPLE fitter in 2026 is 70.00 an hour, below the 71.00" in p for p in found)
    assert any("SAMPLE apprentice not in" in p for p in found)
