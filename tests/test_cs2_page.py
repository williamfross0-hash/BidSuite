"""CS2b: the Cost Summary page of a bid (design 7.15.2, 7.15.3). SAMPLE data only."""

from datetime import timedelta
from decimal import Decimal as D
from typing import Any

import pytest
from django.test import Client
from django.utils import timezone
from test_b11a_signin import _account
from test_b17b_wizard import _client
from test_b18a_steps import Team, _bid
from test_b18a_steps import team as team
from test_b20a_estimate import _calc, _item

from app.core import yearrates as yr
from app.core.access import grant_designation
from app.core.contracts import Designation
from app.core.models import ChangeLog, User, WorkScope
from app.estimating import costsummarybid as csb
from app.estimating import estimate, markups
from app.estimating.models import Bid, BidTeamMember, CostSummary, CostSummaryRate
from app.rules.contracts import Marker
from app.rules.tracked import Tracked

pytestmark = pytest.mark.django_db
FITTER, FOREMAN, HELPER = "SAMPLE fitter", "SAMPLE foreman", "SAMPLE apprentice"


def n(value: str) -> Tracked:
    return Tracked(D(value), Marker.NONE)


def _company(team: Team, year: int = 2026, fitter: str = "70") -> None:
    lines = [yr.YearLine(FOREMAN, n("75"), n("26")), yr.YearLine(FITTER, n(fitter), n("24")),
             yr.YearLine(HELPER, n("50"), n("15"))]  # fmt: skip
    yr.save_set(team.admin, None, year, lines, "SAMPLE agreement", shown=0)


def _ready(team: Team, no: str) -> tuple[Bid, Client, str]:
    """The design's SAMPLE example: 10,000 fitter hours and the other costs on one line."""
    bid = _bid(team, no)
    _item(bid, team, "MP-EST-0001")
    inputs = _calc("10000", prod_rate=n("1"), mat_unit_cost=n("50"), equip_hours=n("1000"),
                   equip_rate=n("75"), sub_cost=n("200000"), odc=n("25000"),
                   texts={"wage_class": FITTER})  # fmt: skip
    estimate.save_line(bid, "MP-EST-0001", inputs, by=team.estimator)
    return bid, _client(team.estimator, team.estimator_secret), f"/bids/{bid.bid_id}/cost-summary/"


def _approver(team: Team, bid: Bid) -> tuple[User, str]:
    """A second Pricing Approver who can sign in."""
    user, secret = _account("cs2-pricing")
    assert secret
    grant_designation(team.admin, user, Designation.PRICING_APPROVER)
    BidTeamMember.objects.create(bid=bid, user=user, created_by=team.estimator,
                                 designation=Designation.PRICING_APPROVER.value)  # fmt: skip
    return user, secret


FORM = {
    "foreman_class": FOREMAN, "foreman_per": "5", "apprentice_class": HELPER,
    "apprentice_per": "5", "overtime_pct": "20", "second_shift_pct": "25",
    "second_shift_rate": "$4.00", "shop_pct": "10", "shop_rate": "6", "small_tools_pct": "5",
    "sales_tax_pct": "7", "overhead_pct": "20", "profit_pct": "5", "sub_markup_pct": "10",
    "equipment_markup_pct": "8", "share_2026": "100",
    "general_conditions": "$150,000", "bond_pct": "1",
}  # fmt: skip


def _post(client: Client, url: str, action: str, **form: str) -> Any:
    return client.post(url, {"action": action, **form})


def test_cs2b_the_sample_scope_comes_out_on_the_page(team: Team) -> None:
    """AT-CS2 and AT-CS3's price, typed on the page, previewed and then saved."""
    _company(team)
    bid, client, url = _ready(team, "SAMPLE-CS2B-1")
    before = markups.price_summary(bid)
    WorkScope.objects.create(name="SAMPLE HVAC", position=1)
    page = client.get(url).content.decode()
    assert "Start the Cost Summary" in page and "This is a trial." in page
    assert _post(client, url, "start", year="26").status_code == 400
    scope = str(WorkScope.objects.get().pk)
    assert _post(client, url, "start", year="2026", scope=scope).status_code == 302
    page = client.get(url).content.decode()
    assert "SAMPLE HVAC" in page and "10,000" in page and "missing</span>" in page

    shown = _post(client, url, "preview", revision="1", **FORM).content.decode()
    for figure in (
        "$2,375,172.90",
        "14,000",
        "$1,034,400.00",
        "$51,720.00",
        "$324,948.08",
        "$8,000.00",
    ):
        assert figure in shown, figure
    assert "<main>" not in shown and "missing" not in shown
    assert csb.value(CostSummary.objects.get(), "overtime_pct").value is None  # not saved

    assert _post(client, url, "save", revision="1", **FORM).status_code == 302
    page = client.get(url).content.decode()
    assert "$2,375,172.90" in page and 'value="75"' in page
    assert markups.price_summary(bid) == before  # a trial: the bid's own price is untouched

    dearer = _post(client, url, "preview", revision="2", **(FORM | {"overtime_pct": "30"}))
    assert "$2,593,594.67" in dearer.content.decode()  # the design's $2,593,595


def test_cs2b_blank_is_unknown_and_zero_is_none_on_this_scope(team: Team) -> None:
    _company(team)
    _, client, url = _ready(team, "SAMPLE-CS2B-2")
    _post(client, url, "start", year="2026")
    blank = _post(client, url, "preview", **(FORM | {"overhead_pct": ""})).content.decode()
    assert "Unknown" in blank and "3 amounts missing" in blank  # and profit, bond
    none = FORM | {"foreman_per": "0", "apprentice_per": "0", "overtime_pct": "0",
                   "second_shift_pct": "0", "second_shift_rate": "", "shop_pct": "0",
                   "shop_rate": ""}  # fmt: skip
    shown = _post(client, url, "preview", **none).content.decode()
    assert "$700,000.00" in shown and "missing" not in shown and "premium" not in shown
    for bad in ({"overtime_pct": "120"}, {"profit_pct": "-5"}, {"shop_rate": "six"},
                {"apprentice_class": FOREMAN}):  # fmt: skip
        answer = _post(client, url, "save", revision="1", **(FORM | bad))
        page = answer.content.decode()
        assert answer.status_code == 400 and "Not saved" in page
        assert 'name="sales_tax_pct" inputmode="decimal" size="8" value="7"' in page  # kept
    assert CostSummary.objects.get().revision == 1


def test_cs2b_a_rate_changed_here_is_logged_and_leaves_the_company_alone(team: Team) -> None:
    _company(team)
    bid, client, url = _ready(team, "SAMPLE-CS2B-3")
    _post(client, url, "start", year="2026")
    _post(client, url, "save", revision="1", **FORM)
    approver, secret = _approver(team, bid)  # decided 2027-01-01: may change rates too
    pricing = _client(approver, secret)
    page = pricing.get(url).content.decode()
    at = page.split(f'value="{FITTER}">')[0].rsplit('name="class_', 1)[1].split('"')[0]
    form = FORM | {f"class_{at}": FITTER, f"regular_2026_{at}": "71.25",
                   f"premium_2026_{at}": "24"}  # fmt: skip
    assert _post(pricing, url, "save", revision="2", **form).status_code == 302
    row = CostSummaryRate.objects.get(labor_class=FITTER)
    regular, premium = csb.value(row, "regular"), csb.value(row, "ot_premium")
    assert (regular.value, regular.source_ref) == (D("71.25"), csb.ON_BID)
    assert "labor rates" in str(premium.source_ref)
    found = yr.rates_for(str(bid.business_unit_id), 2026)
    assert found and csb.value(found.lines.get(labor_class=FITTER), "regular").value == 70
    log = ChangeLog.objects.filter(
        record_type="estimating.CostSummaryRate", old__isnull=False, person=str(approver.pk)
    )
    assert {(x.old, x.new) for x in log} >= {("70.0000", "71.2500")}
    # The estimator's page is now old: nothing is overwritten unseen.
    late = _post(client, url, "save", revision="2", **FORM)
    assert late.status_code == 409 and "after you opened it" in late.content.decode()


def test_cs2b_two_years_use_their_own_rates(team: Team) -> None:
    _company(team)
    _company(team, 2027, "77")
    _, client, url = _ready(team, "SAMPLE-CS2B-4")
    _post(client, url, "start", year="2026")
    _post(client, url, "save", revision="1", **FORM)
    assert _post(client, url, "add_year", year="2027", revision="2").status_code == 302
    assert _post(client, url, "add_year", year="2027", revision="3").status_code == 400
    assert "$2,375,172.90" in client.get(url).content.decode()  # none of the hours yet
    short = _post(client, url, "save", revision="3", **(FORM | {"share_2027": "10"}))
    assert short.status_code == 400 and "add up to 100 %" in short.content.decode()
    both = FORM | {"share_2026": "60", "share_2027": "40"}
    shown = _post(client, url, "preview", **both).content.decode()
    assert "$420,000.00" in shown and "$308,000.00" in shown
    assert _post(client, url, "save", revision="3", **both).status_code == 302
    # A year the company has no rates for is Unknown, never another year's.
    assert _post(client, url, "add_year", year="2029", revision="4").status_code == 302
    late = _post(client, url, "preview", **(FORM | {"share_2026": "60", "share_2029": "40"}))
    assert "missing</span>" in late.content.decode()


def test_cs2b_only_the_bid_team_opens_or_changes_it(team: Team) -> None:
    _company(team)
    bid, client, url = _ready(team, "SAMPLE-CS2B-5")
    _post(client, url, "start", year="2026")
    assert _client(team.admin, team.admin_secret).get(url).status_code == 403
    approver, secret = _approver(team, bid)
    member = bid.team.filter(user=approver).first()
    assert member is not None
    member.removed_at, member.removed_by = timezone.now() - timedelta(1), team.admin
    member.removed_reason = "SAMPLE"
    member.save()
    gone = _client(approver, secret)
    assert _post(gone, url, "save", revision="1", **FORM).status_code == 403
    assert CostSummary.objects.get().revision == 1


def test_cs2c_a_blank_bond_is_missing_and_zero_is_no_bond(team: Team) -> None:
    _company(team)
    _, client, url = _ready(team, "SAMPLE-CS2C-1")
    _post(client, url, "start", year="2026")
    blank = _post(client, url, "preview", **(FORM | {"bond_pct": ""})).content.decode()
    assert "$2,525,172.90 known, 1 amount missing" in blank
    none = FORM | {"bond_pct": "0", "general_conditions": "0"}
    page = _post(client, url, "preview", **none).content.decode()
    assert "<strong>$2,375,172.90</strong>" in page and "missing" not in page
