"""B123: the bid guarantee rule on the release inputs page (Appendix A check 6, AT-F2;
bsbugs BS-039). SAMPLE data only; the rule itself is tested in B73b."""

from decimal import Decimal

import pytest
from django.urls import reverse
from test_b18a_steps import Team
from test_b19a_grids import _file
from test_b21a_markups import team as team  # noqa: PLC0414
from test_b26a_workbook import _req
from test_b49c_handoff import _t10
from test_b55c2_plug_dialog import _signed
from test_b58a_regulatory import _baseline
from test_b58b_release_inputs import _defense
from test_b58c_reg_pages import _form
from test_b73b_cmmc_guarantee import _amount, _line, _threshold

from app.estimating import release, releaseterms
from app.estimating.acceptance import Outcome

pytestmark = pytest.mark.django_db
RULE = {
    "guarantee_rule": "Capped percentage",
    "guarantee_req_id": "R-BG",
    "guarantee_pct": "20",
    "guarantee_pct_source": "SAMPLE block 13c",
    "guarantee_cap": "3,000,000",
    "guarantee_cap_source": "SAMPLE block 13c",
}


def _part(html: str) -> str:
    return html.split('id="guarantee"', 1)[1].split("</fieldset>", 1)[0]


def test_b123_check_6_passes_through_the_page(team: Team) -> None:
    bid = _defense(team, "SAMPLE-B123-1")
    _req(bid, team, "R-BG", obligation="SAMPLE bid guarantee (SF 24)")
    _baseline(bid, team)
    version = releaseterms.latest_version(bid)
    assert version is not None
    _t10(version, "0001", _amount("1299996.59"), team.estimator)
    client, url = _signed(team.estimator), reverse("bid_release_inputs", args=[bid.bid_id])
    assert "Complete the bid security inputs above first" in _part(client.get(url).content.decode())

    assert client.post(url, _form()).status_code == 302  # security inputs, no rule yet
    assert "bid guarantee rule Unknown" in _part(client.get(url).content.decode())

    assert client.post(url, _form(**RULE)).status_code == 302
    row = releaseterms.terms(bid)
    assert row is not None and row.guarantee_rule == "Capped percentage"
    assert getattr(row, "guarantee_pct").value == Decimal("0.2")  # noqa: B009 (TrackedField)
    assert getattr(row, "guarantee_cap").value == Decimal(3000000)  # noqa: B009
    shown = _part(client.get(url).content.decode())
    assert "Not verified: no verified Threshold" in shown and "stored: 20 %" in shown
    _threshold(bid, team, "20%")
    _threshold(bid, team, "$3,000,000")
    assert "<strong>Complete</strong>" in _part(client.get(url).content.decode())

    keep = _form(guarantee_rule="Capped percentage", guarantee_req_id="R-BG")  # blanks keep
    assert client.post(url, keep).status_code == 302
    assert _line(bid, releaseterms.SECURITY).outcome == Outcome.PASSED
    release.record_check(bid, releaseterms.SECURITY, result="Pass", by=team.estimator,
                         evidence=_file(bid, "SAMPLE-bond.pdf", team.estimator))  # fmt: skip


def test_b123_refusals_save_nothing(team: Team) -> None:
    bid = _defense(team, "SAMPLE-B123-2")
    client, url = _signed(team.estimator), reverse("bid_release_inputs", args=[bid.bid_id])
    for bad, words in (
        ({"guarantee_rule": "Half the price"}, "guarantee rule"),
        ({"guarantee_req_id": "R-NONE"}, "not a T1 row of this bid"),
        ({"guarantee_pct": "150"}, "percent from 0 to 100"),
        ({"guarantee_cap": "SAMPLE"}, "enter a number"),
    ):
        refused = client.post(url, _form(**bad))
        assert refused.status_code == 400 and words in refused.content.decode(), bad
    assert releaseterms.terms(bid) is None
