"""B157 and B158: change-order and RFI letters, and pay applications (bsbugs
BS-087, BS-088; design 7.10, 7.12, 7.13, 5.6). Every expected figure is worked out by hand
in the comments. SAMPLE data only."""

from datetime import date
from io import BytesIO
from pathlib import Path
from typing import Any

import pytest
from django.test import Client
from openpyxl import load_workbook
from test_b17b_wizard import _client
from test_b18a_steps import Team
from test_b18a_steps import team as team
from test_b19a_grids import _file
from test_b22_quotes import _quote
from test_b49a_award import _awarded
from test_b49c_handoff import _money, _t10

from app.estimating import award, billing, contractchange, outputs, recordletters
from app.estimating.models import Bid, BidOutput, ContractChange, PayApplication, Rfi
from app.estimating.reconcile import tracked
from app.estimating.typed import EntryRefused
from app.forms import payfields
from app.forms.contracts import FormRefused

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def files_root(settings: Any, tmp_path: Path) -> None:
    settings.BIDSUITE_FILES_ROOT = tmp_path


def _contract(team: Team, no: str) -> Bid:
    """An awarded bid: lines 10,000.00 and 5,000.00, and an option that is not billed."""
    bid = _awarded(team, no)
    setup = award.setup_of(bid)
    assert setup is not None
    _t10(setup.version, "0001", _money("10000"), team.estimator)
    _t10(setup.version, "0002", _money("5000"), team.estimator)
    _t10(setup.version, "0003", _money("900"), team.estimator, kind="Option")
    return bid


def _change(bid: Bid, team: Team) -> ContractChange:
    return contractchange.record_change(
        bid, by=team.estimator, source="Modification", description="SAMPLE one more outlet",
        owner=team.estimator,
    )  # fmt: skip


def _estimator(team: Team) -> Client:
    return _client(team.estimator, team.estimator_secret)


def _figures(app: PayApplication, *names: str) -> list[str]:
    found = billing.sums(app)
    return [f"{getattr(found, n).to_cents().value}" for n in names]


def test_b158_two_applications_with_a_change_between(team: Team) -> None:
    bid = _contract(team, "SAMPLE-B158-1")
    client, url = _estimator(team), f"/bids/{bid.bid_id}/pay-applications/"
    assert client.post(url, {"period_to": "2027-01-31"}).status_code == 302
    one = PayApplication.objects.get(bid=bid)
    page = f"{url}{one.application_id}/"
    post = {"action": "issue", "period_to": "2027-01-31", "retainage_work": "10",
            "retainage_stored": "5", "this_1": "4,000", "stored_1": "1000",
            "this_2": "", "stored_2": "0"}  # fmt: skip
    blank = client.post(page, post)
    assert blank.status_code == 400  # a blank is Unknown, never zero
    assert "line 0002: the work this period is not confirmed" in blank.content.decode()
    over = client.post(page, post | {"this_2": "5000.01"})
    assert over.status_code == 400 and "more is billed than its value" in over.content.decode()
    assert client.post(page, post | {"this_2": "20%"}).status_code == 200
    # work 4,000 + 1,000 (20 % of 5,000); stored 1,000: 6,000 done. Kept back 10 % x 5,000 = 500
    # and 5 % x 1,000 = 50. Earned 5,450; nothing billed before; left 15,000 - 5,450 = 9,550.
    names = ("original", "changes", "to_date", "done", "retainage_work", "retainage_stored",
             "earned", "before", "due", "balance")  # fmt: skip
    one.refresh_from_db()
    assert _figures(one, *names) == ["15000.00", "0.00", "15000.00", "6000.00", "500.00", "50.00",
                                     "5450.00", "0.00", "5450.00", "9550.00"]  # fmt: skip
    assert client.post(page, post).status_code == 400  # issued: fixed
    assert client.post(page, {"action": "documents"}).status_code == 200
    kept = BidOutput.objects.filter(bid=bid, kind="pay-application")
    assert {o.file.name.rsplit(".", 1)[1] for o in kept} == {"pdf", "xlsx"}

    change = _change(bid, team)
    signed = _file(bid, "SAMPLE-signed.pdf", team.lead)
    with pytest.raises(EntryRefused, match="Contracts Lead"):
        recordletters.approve_amount(change, {"amount": "1200.50"}, signed, by=team.estimator)
    recordletters.approve_amount(change, {"amount": "1200.50"}, signed, by=team.lead)
    with pytest.raises(EntryRefused, match="must end after"):
        billing.start(bid, date(2027, 1, 31), by=team.estimator)
    two = billing.start(bid, date(2027, 2, 28), by=team.estimator)
    billing.save(two, {"period_to": "2027-02-28", "retainage_work": "10", "retainage_stored": "5",
                       "this_1": "70%", "stored_1": "0", "this_2": "500", "stored_2": "0",
                       "this_3": "1200.50", "stored_3": "0"}, by=team.estimator)  # fmt: skip
    billing.issue(two, by=team.estimator)
    # Line 1 to 70 % = 7,000; line 2 1,500; the change 1,200.50: 9,700.50 done. Kept back
    # 700 + 150 + 120.05 = 970.05. Earned 8,730.45, less 5,450 = 3,280.45 due.
    # Left 16,200.50 - 8,730.45 = 7,470.05.
    assert _figures(two, *names) == ["15000.00", "1200.50", "16200.50", "9700.50", "970.05",
                                     "0.00", "8730.45", "5450.00", "3280.45",
                                     "7470.05"]  # fmt: skip
    line = two.lines.get(key="0001")
    assert tracked(line, "this_period").value == 3000  # 7,000 to date less 4,000 before
    from app.estimating.billingpages import application_html, workbook

    html = application_html(two)
    assert "$3,280.45" in html and "CC-0001" in html and "DRAFT" not in html
    sheet = load_workbook(BytesIO(workbook(two)))["Lines"]
    assert [c.value for c in sheet[2]][:3] == ["0001", "SAMPLE work 0001", 10000]


def test_b158_a_mapped_form_takes_the_lines_and_never_cuts_one(team: Team) -> None:
    bid = _contract(team, "SAMPLE-B158-2")
    assert payfields.values(bid) == {}  # nothing issued: nothing is offered
    app = billing.start(bid, date(2027, 1, 31), by=team.estimator)
    billing.save(app, {"period_to": "2027-01-31", "retainage_work": "10", "retainage_stored": "0",
                       "this_1": "2500", "stored_1": "0", "this_2": "0", "stored_2": "0"},
                 by=team.estimator)  # fmt: skip
    billing.issue(app, by=team.estimator)
    found = payfields.values(bid)
    assert found["Pay line 1: This period"].value == "2,500.00"
    assert found["Pay line 1: Percent complete"].value == "25.0%"
    assert found["Pay line 2: Balance to finish"].value == "5,000.00"
    assert found["Pay lines, total: Scheduled value"].value == "15,000.00"
    assert found["Pay application: payment due now"].value == "2,250.00"  # 2,500 less 10 %
    payfields.check_room(bid, ["Pay line 2: This period"])
    with pytest.raises(FormRefused, match="has 2 lines and this form is mapped for 1"):
        payfields.check_room(bid, ["Pay line 1: This period"])


def test_b157_the_change_request_and_the_rfi_letter(team: Team) -> None:
    bid = _contract(team, "SAMPLE-B157-1")
    change, client = _change(bid, team), _estimator(team)
    url = f"/bids/{bid.bid_id}/contract-changes/"
    ask = {"action": "request", "change": "CC-0001", "labor": "400", "material": "250.25",
           "equipment": "0", "subcontract": "0", "markup": "", "days": "2",
           "basis": "SAMPLE takeoff"}  # fmt: skip
    assert client.post(url, ask).status_code == 302
    html = recordletters.change_html(change)
    assert "DRAFT" in html and "Unknown" in html  # the markup is Unknown, so is the total
    assert client.post(url, ask | {"markup": "65.03"}).status_code == 302
    html = recordletters.change_html(change)
    assert "$715.28" in html and "DRAFT" not in html  # 400 + 250.25 + 65.03
    assert client.post(url, {"action": "letter", "change": "CC-0001"}).status_code == 302
    assert BidOutput.objects.filter(bid=bid, kind="change-request").count() == 1

    rfi = Rfi(bid=bid, rfi_id="RFI-1", origin="Estimating", question="SAMPLE which valve?",
              suggested_resolution="SAMPLE ball valve", created_by=team.estimator)  # fmt: skip
    setattr(rfi, "impact_price", _money("987.65"))  # noqa: B010
    rfi.save()
    text = recordletters.rfi_html(rfi)
    assert "SAMPLE which valve?" in text and "SAMPLE ball valve" in text
    assert "987.65" not in text and "Estimating" not in text  # internal, never sent
    page = f"/bids/{bid.bid_id}/outputs/"
    assert client.post(page, {"kind": "rfi-letter", "rfi": "RFI-1"}).status_code == 200

    file = _file(bid, "SAMPLE-quote.pdf", team.estimator)
    _quote(bid, team, "QL-1", file.file_id, bidder="SAMPLE Secret Supply")
    rfi.question = "SAMPLE Secret Supply asks which valve"
    rfi.save()
    with pytest.raises(outputs.OutputRefused, match="another supplier"):
        recordletters.make_rfi(bid, "RFI-1", by=team.estimator)
