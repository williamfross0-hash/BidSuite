"""B141: the owner's answers of 2026-12-27 (bsbugs BS-029, BS-037, BS-038; design 7.3b, 7.7,
7.9, 7.10). SAMPLE data only."""

from datetime import date
from decimal import Decimal
from io import BytesIO
from pathlib import Path
from typing import Any

import pytest
from django.urls import reverse
from pypdf import PdfReader
from test_b17b_wizard import _client
from test_b18a_steps import Team, _bid
from test_b18a_steps import team as team
from test_b24_reconcile import _line, _t
from test_b30c_est_tasks import _approve_price
from test_b31a_forms import _federal, _sf30, _stored
from test_b31b_fill import _fields
from test_b136_pricing import _priced

from app.core.licences import save_registration
from app.estimating import bidguarantee, outputs, priceschedule, reconcile, releaseterms, steps
from app.estimating.models import Bid, ReleaseTerms, StepState
from app.forms.fill import P2, S0
from app.forms.offer import fill_sf24, fill_sf1442
from app.forms.sf30 import import_sf30
from app.rules.contracts import Marker
from app.rules.tracked import Tracked

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def files_root(settings: Any, tmp_path: Path) -> None:
    settings.BIDSUITE_FILES_ROOT = tmp_path


def _name(team: Team, bid: Bid) -> None:
    save_registration(team.admin, bid.business_unit_id, date(2026, 1, 1), "SAMPLE Mechanical LLC",
                      "", "", "", "", "SAMPLE")  # fmt: skip


def _bid_lines(bid: Bid, team: Team) -> None:
    """Two lump lines with no estimate behind them, their prices set for the form alone."""
    for line, kind in (("0001", "Base"), ("0002", "Option")):
        given = _line("1", "1", unit_rate_basis="LumpSumLine", line_type=kind)
        reconcile.save_line(bid, line, given, by=team.estimator)
    for row in reconcile.lines(bid):
        setattr(row, "extended", _t("1234.5"))  # noqa: B010
        row.save()


def test_b141_step_5_waits_for_the_bid_decision(
    team: Team, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setitem(steps.OUTPUT_PROBES, "scope_map", lambda bid: True)
    bid = _bid(team, "SAMPLE-B141-1")
    me = str(team.estimator.pk)
    assert "with the decision Bid" in steps.start_offers(bid, me)[5]
    with pytest.raises(steps.StepRefused, match="decision:bid"):
        steps.start_step(bid.bid_id, 5, by=me)
    monkeypatch.setattr(steps, "_accepted", lambda b, n: n == 1)
    monkeypatch.setattr(steps, "_met", lambda b, e: True)
    assert steps.start_step(bid.bid_id, 5, by=me).state == StepState.IN_PROGRESS


def _terms(bid: Bid, team: Team, **values: Any) -> None:
    row = ReleaseTerms(bid=bid, version=releaseterms.latest_version(bid), created_by=team.lead,
                       security_required="Yes", guarantee_rule=bidguarantee.CAPPED)  # fmt: skip
    for name in ("penal_sum", "penal_pct", "bid_validity_days", "guarantee_pct", "guarantee_sum",
                 "guarantee_cap"):  # fmt: skip
        setattr(row, name, values.get(name, Tracked.unknown("not entered")))
    row.save()


def test_b141_forms_take_what_the_bid_holds(team: Team) -> None:
    from app.forms.register import seed_forms

    seed_forms()
    bid = _federal(team, "SAMPLE-B141-2")
    _name(team, bid)
    file = _stored(bid, "SAMPLE-SF30.pdf", _sf30("SAMPLE-0001", "12/01/2026"), team.estimator)
    import_sf30(bid, str(file.file_id), by=team.estimator)
    _terms(bid, team, penal_pct=_t("0.2"), guarantee_cap=_t("3000000"))
    _bid_lines(bid, team)
    _approve_price(bid, team)

    bond = {n: v for n, (_, v) in _fields(fill_sf24(bid, by=team.estimator).pdf).items() if v}
    assert bond[S0 + "PERCENTBID[0]"] == "20"
    limit = [bond[S0 + f"{n}[0]"] for n in ("MILLIONS", "THOUSANDS", "HUNDERDS", "CENTS")]
    assert limit == ["3", "000", "000", "00"]
    offer = {n: v for n, (_, v) in _fields(fill_sf1442(bid, by=team.estimator).pdf).items() if v}
    assert offer[P2 + "NameofOfferor[0]"] == "SAMPLE Mechanical LLC"
    assert offer[P2 + "Amounts[0]"] == "0001: $1,234.50; 0002: $1,234.50"

    # a value that is not confirmed is never put on a form
    ReleaseTerms.objects.filter(bid=bid).delete()
    unsure = Tracked(Decimal("0.2"), Marker.NOT_VERIFIED, reason="SAMPLE")
    _terms(bid, team, penal_pct=unsure, guarantee_cap=_t("3000000"))
    row = reconcile.lines(bid)[0]
    setattr(row, "extended", Tracked.unknown("SAMPLE"))  # noqa: B010
    row.save()
    bond = {n: v for n, (_, v) in _fields(fill_sf24(bid, by=team.estimator).pdf).items() if v}
    assert not {S0 + "PERCENTBID[0]", S0 + "MILLIONS[0]", S0 + "CENTS[0]"} & set(bond)
    blank = {b.pdf_field for b in fill_sf1442(bid, by=team.estimator).blanks}
    assert P2 + "Amounts[0]" in blank


def test_b141_the_priced_bid_schedule(team: Team) -> None:
    """Every line to the cent, a total per kind, no cost, DRAFT until the price is approved."""
    bid = _priced(team, "SAMPLE-B141-3")
    _name(team, bid)
    client = _client(team.estimator, team.estimator_secret)
    url = reverse("bid_outputs", args=[bid.bid_id])
    refused = client.post(url, {"kind": priceschedule.KIND})
    assert refused.status_code == 400 and "0001, 0002 is Unknown" in refused.content.decode()
    post = reverse("bid_price_tools", args=[bid.bid_id])
    client.post(post, {"action": "spread", "method": "In proportion to Estimate Cost Rollup"})
    made = outputs.generate(bid, priceschedule.KIND, by=team.estimator)
    assert made.file.name.startswith("Priced_Bid_Schedule_")
    ctx = outputs.Context(bid, made.version, team.estimator, made.created_at, "")
    html = priceschedule.schedule_html(ctx)
    assert "$1,116.50" in html and "$2,233.00" in html and "$3,349.50" in html
    assert "SAMPLE Mechanical LLC" in html and "DRAFT, do not submit" in html
    assert "1,000" not in html and "304.5" not in html  # no cost and no markup
    pdf = PdfReader(BytesIO(priceschedule.schedule(ctx)))
    assert "DRAFT" in pdf.pages[0].extract_text()
    assert "DRAFT" in pdf.pages[0].extract_text()
    _approve_price(bid, team)
    assert "DRAFT" not in priceschedule.schedule_html(ctx)
