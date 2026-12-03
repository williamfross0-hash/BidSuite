"""B58c: entry pages for the regulation baseline, regulatory checks and release inputs
(design 4D.4 D, 4D.4 E, 4D.5 G-6 and G-7, 11.2a). SAMPLE data only."""

from datetime import date, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest
from django.urls import reverse
from test_b18a_steps import Team, _bid
from test_b21a_markups import team as team  # noqa: PLC0414
from test_b55c2_plug_dialog import _signed
from test_b57d_entry_pages import _errors
from test_b58a_regulatory import ECFR
from test_b58b_release_inputs import LEVEL, _cmmc_check, _defense
from test_b58b_release_inputs import _gate as _g7

from app.estimating import evaluation, regulatory, releaseterms
from app.estimating.acceptance import Outcome
from app.estimating.models import RegulationBaseline, RegulatoryCheck
from app.rules.contracts import Marker

pytestmark = pytest.mark.django_db
CITATION = "SAMPLE DFARS 252.204-7021"


def _g6(bid: object) -> evaluation.CheckLine:
    return {g.check_id: g for g in evaluation.evaluate(bid).gates}[regulatory.GATE_ID]  # type: ignore[arg-type]


def test_b58c_baseline_and_regulatory_check_pages(team: Team) -> None:
    bid = _defense(team, "SAMPLE-B58C-REG")
    pages = [
        reverse(name, args=[bid.bid_id])
        for name in ("bid_regulation_baseline", "bid_regulatory_checks", "bid_release_inputs")
    ]
    outsider = _signed(team.outsider)
    assert all(outsider.get(url).status_code == 403 for url in pages)  # bid team only
    lead = _signed(team.lead)
    bid_page = lead.get(reverse("bid_page", args=[bid.bid_id])).content.decode()
    links = bid_page.split('id="verification-links"', 1)[1].split("</p>", 1)[0]
    assert all(url in links for url in pages)

    baseline_url, checks_url, _ = pages
    refused = lead.post(checks_url, {"subject_type": "CMMCLevel", "citation": " "})
    assert refused.status_code == 400 and "citation: required" in _errors(refused.content.decode())
    added = lead.post(checks_url, {"subject_type": "CMMCLevel", "citation": CITATION,
                                   "material": "Y"})  # fmt: skip
    assert added.status_code == 302
    check = RegulatoryCheck.objects.get(bid=bid, citation=CITATION)
    assert added["Location"] == reverse("bid_regulatory_check", args=[bid.bid_id, check.pk])
    assert any(CITATION in r for r in _g6(bid).reasons)  # G-6 holds the new check
    assert outsider.get(added["Location"]).status_code == 403

    verify_url = added["Location"]
    shown = lead.get(verify_url).content.decode()
    assert "<fieldset disabled>" in shown and "no regulation baseline recorded" in shown
    answers = {
        "official_source": "eCFR", "section": "SAMPLE 252.204-7021(b)", "url": ECFR,
        "applies": "Yes", "rationale": "SAMPLE: incorporated", "verified_value": LEVEL,
    }  # fmt: skip
    no_base = lead.post(verify_url, answers)
    assert no_base.status_code == 400 and "baseline" in _errors(no_base.content.decode())

    deviation = lead.post(baseline_url, {"basis": "Agency class deviation", "source_ref": "SAMPLE"})
    assert deviation.status_code == 400 and "deviation" in _errors(deviation.content.decode())
    assert not RegulationBaseline.objects.filter(bid=bid).exists()
    recorded = lead.post(baseline_url, {"basis": "Codified FAR and DFARS",
                                        "source_ref": "SAMPLE section I"})  # fmt: skip
    assert recorded.status_code == 302
    assert regulatory.current_baseline(bid) is not None
    assert "<strong>current</strong>" in lead.get(baseline_url).content.decode()

    assert "<fieldset>" in lead.get(verify_url).content.decode()  # enabled now
    off_list = lead.post(verify_url, answers | {"url": "https://sample.invalid/SAMPLE"})
    assert off_list.status_code == 400 and "alternate reason" in _errors(off_list.content.decode())
    future = lead.post(verify_url, answers | {"checked_date": "2999-01-01"})
    assert future.status_code == 400 and "not after today" in _errors(future.content.decode())
    assert lead.post(verify_url, answers).status_code == 302
    check.refresh_from_db()
    assert regulatory.state(check) == (Marker.NONE, "")
    assert (check.checked_by, check.checked_date) == (team.lead.username, date.today())
    assert _g6(bid).outcome == Outcome.PASSED.value  # the G-6 reason cleared
    listed = lead.get(checks_url).content.decode().split('id="checks"', 1)[1]
    assert "<strong>Verified</strong>" in listed


def _form(**changes: str) -> dict[str, str]:
    values = {
        "security_required": "Yes", "bid_security_type": "SAMPLE bid bond",
        "surety": "SAMPLE Surety Co", "penal_pct": "20", "penal_pct_source": "SAMPLE L.9",
        "bid_validity_days": "90", "bid_validity_days_source": "SAMPLE section L.7",
        "delivery_method": "SAMPLE portal", "delivery_address": "https://portal.sample.invalid",
        "deadline_date": "2027-04-01", "deadline_time": "14:00",
        "deadline_tz": "America/New_York", "reps_certs_current": "Yes",
        "reps_certs_checked_date": date.today().isoformat(), "cmmc_required": LEVEL,
        "flowdowns_confirmed": "SAMPLE flowdown confirmed",
    }  # fmt: skip
    return values | changes


def test_b58c_release_inputs_page(team: Team) -> None:
    bid = _defense(team, "SAMPLE-B58C-RELEASE")
    _cmmc_check(bid, team)
    url = reverse("bid_release_inputs", args=[bid.bid_id])
    estimator = _signed(team.estimator)
    shown = estimator.get(url).content.decode()
    assert "bid validity days Unknown" in shown.split('id="validity"', 1)[1].split("</fieldset>")[0]
    assert 'id="not-applicable"' not in shown  # every part applies to a Defense bid

    for bad, words in (
        ({"penal_pct": "150"}, "percent from 0 to 100"),
        ({"bid_validity_days": "90.5"}, "whole number"),
        ({"deadline_tz": ""}, "time zone mandatory"),
        ({"cmmc_required": "Level 9"}, "cmmc required"),
        ({"reps_certs_checked_date": "2999-01-01"}, "cannot be in the future"),
    ):
        refused = estimator.post(url, _form(**bad))
        assert refused.status_code == 400 and words in _errors(refused.content.decode()), bad
    assert releaseterms.terms(bid) is None  # nothing saved
    assert _g7(bid).outcome != Outcome.PASSED.value

    assert estimator.post(url, _form()).status_code == 302
    row = releaseterms.terms(bid)
    assert row is not None
    assert getattr(row, "penal_pct").value == Decimal("0.2")  # noqa: B009 (TrackedField)
    days = getattr(row, "bid_validity_days")  # noqa: B009
    assert (days.value, days.source_ref) == (Decimal(90), "SAMPLE section L.7")
    when = datetime(2027, 4, 1, 14, 0, tzinfo=ZoneInfo("America/New_York"))
    assert row.deadline == when and row.deadline_tz == "America/New_York"
    assert _g7(bid).outcome == Outcome.PASSED.value  # every G-7 reason cleared

    again = estimator.get(url).content.decode()  # stored values shown, kept on a re-save
    assert 'value="14:00"' in again and "stored: 20 %" in again
    assert estimator.post(url, _form(penal_pct="", bid_validity_days="Unknown")).status_code == 302
    assert getattr(releaseterms.terms(bid), "penal_pct").value == Decimal("0.2")  # noqa: B009
    assert "bid validity days Unknown" in releaseterms.problems(bid)
    assert _signed(team.outsider).post(url, _form()).status_code == 403


def test_b58c_release_inputs_not_applicable_group(team: Team) -> None:
    bid = _bid(team, "SAMPLE-B58C-COMMERCIAL")  # private funding: Commercial, no DFARS
    shown = _signed(team.estimator).get(reverse("bid_release_inputs", args=[bid.bid_id]))
    body = shown.content.decode()
    group = body.split('id="not-applicable"', 1)[1].split("</details>", 1)[0]
    assert "Not applicable to this bid (2)" in group
    assert 'id="reps"' in group and 'id="cmmc"' in group
    assert 'id="security"' not in group
