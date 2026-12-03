"""B59d2: wage decision entry pages (design 4D.4 C, 7.4d, 4D.5 G-5, 11.2a). SAMPLE data only.

Each action saves only through app.estimating.wagedecisions (B59b); refusals are listed in
id="errors" with status 400; the determination is the bid's Contracts Lead's alone.
"""

from decimal import Decimal

import pytest
from django.test import Client
from django.urls import reverse
from test_b17b_wizard import _client
from test_b18a_steps import Team, _active, _bid, _price_approved
from test_b19a_grids import _file
from test_b20a_estimate import WAGE, _item
from test_b57d_entry_pages import _errors
from test_b58a_regulatory import _baseline, _verify
from test_b59b_wage_decisions import _decision, _line
from test_b59b_wage_decisions import scope_map as scope_map  # noqa: PLC0414
from test_b59b_wage_decisions import step6_stand_in as step6_stand_in  # noqa: PLC0414
from test_b59b_wage_decisions import team as team  # noqa: PLC0414

from app.estimating import regulatory
from app.estimating import wagedecisions as wd
from app.estimating.models import BidStep, StepState, WageDecision, WageRate
from app.rules.contracts import Marker

pytestmark = pytest.mark.django_db


def _list(bid_id: object) -> str:
    return reverse("bid_wage_decisions", args=[bid_id])


def _page(d: WageDecision) -> str:
    return reverse("bid_wage_decision", args=[d.bid_id, d.wd_id])


def _est(team: Team) -> Client:
    return _client(team.estimator, team.estimator_secret)


def test_b59d2_list_adds_a_decision(team: Team) -> None:
    bid = _bid(team, "SAMPLE-B59D2-LIST")
    url = _list(bid.bid_id)
    est = _est(team)
    page = est.get(url).content.decode()
    assert "Add a wage decision" in page and "No wage decision is recorded" in page

    refused = est.post(url, {"identifier": "SAMPLE-WD-0002", "modification_no": "0"})
    assert refused.status_code == 400
    errors = _errors(refused.content.decode())
    assert "locality: required (4D.4 C)" in errors and "construction type" in errors
    assert "SAMPLE-WD-0002" in refused.content.decode()  # typed values kept
    bad_date = est.post(url, {"identifier": "X", "published_date": "3 May"})
    assert "enter a date as YYYY-MM-DD" in _errors(bad_date.content.decode())
    assert not WageDecision.objects.filter(bid=bid).exists()

    saved = est.post(url, {
        "identifier": "SAMPLE-WD-0002", "modification_no": "0", "locality": "SAMPLE County",
        "construction_type": "Heavy", "applies_to": "SAMPLE heavy portion",
        "published_date": "2026-11-01",
    })  # fmt: skip
    d = WageDecision.objects.get(bid=bid)
    assert saved.status_code == 302 and saved["Location"] == _page(d)
    assert (d.status, d.construction_type, str(d.published_date)) == ("Proposed", "Heavy",
                                                                     "2026-11-01")  # fmt: skip
    page = est.get(url).content.decode()
    assert "SAMPLE-WD-0002 / Mod 0" in page and "Proposed, not yet governing" in page
    assert "<small>Proposed</small>" in page and "Not verified" in page
    assert "SAMPLE heavy portion" in page and 'id="hold-reasons"' in page
    assert "no Governing wage decision for SAMPLE heavy portion" in page  # G-5 at the top
    duplicate = est.post(url, {"identifier": "SAMPLE-WD-0002", "modification_no": "0",
                               "locality": "SAMPLE", "construction_type": "Heavy"})  # fmt: skip
    assert "already recorded" in _errors(duplicate.content.decode())

    outsider = _client(team.outsider, team.outsider_secret)
    assert outsider.get(url).status_code == 403
    assert outsider.post(url, {"identifier": "SAMPLE-WD-9"}).status_code == 403
    assert outsider.get(_page(d)).status_code == 403
    assert 'id="wage-links"' in est.get(reverse("bid_page", args=[bid.bid_id])).content.decode()


def test_b59d2_rates_check_and_determination(team: Team) -> None:
    bid = _bid(team, "SAMPLE-B59D2-RATES")
    d = wd.add_decision(bid, by=team.estimator, identifier="SAMPLE-WD-0003", modification_no="0",
                        locality="SAMPLE County", construction_type="Building")  # fmt: skip
    url = _page(d)
    est = _est(team)
    page = est.get(url).content.decode()
    assert "Add a classification rate" in page and 'id="lead-blocked"' in page
    assert "Contracts Lead records the determination (7.4d rule 2)" in page

    refused = est.post(url, {"classification": WAGE, "base_rate": "-3", "fringe": "11"})
    assert refused.status_code == 400
    assert "Base rate: enter a number above 0" in _errors(refused.content.decode())
    new_blank = est.post(url, {"classification": WAGE, "base_rate": "42"})
    assert "Fringe: enter a number, &quot;Unknown&quot;" in _errors(new_blank.content.decode())
    assert not WageRate.objects.filter(decision=d).exists()

    saved = est.post(url, {"classification": WAGE, "base_rate": "42", "fringe": "Unknown",
                           "base_rate_source": "SAMPLE WD text p. 2"})  # fmt: skip
    assert saved.status_code == 302
    rate = WageRate.objects.get(decision=d, classification=WAGE)
    base = getattr(rate, "base_rate")  # noqa: B009 (TrackedField property)
    assert (base.value, base.source_ref) == (Decimal("42"), "SAMPLE WD text p. 2")
    assert getattr(rate, "fringe").marker is Marker.UNKNOWN  # noqa: B009
    est.post(url, {"classification": WAGE, "fringe": "11"})  # blank base rate keeps 42
    rate.refresh_from_db()
    assert getattr(rate, "base_rate").value == Decimal("42")  # noqa: B009
    assert getattr(rate, "fringe").value == Decimal("11")  # noqa: B009

    future = est.post(url, {"action": "check", "checked_date": "2999-01-01"})
    assert "checked date: not in the future" in _errors(future.content.decode())
    assert est.post(url, {"action": "check"}).status_code == 302
    d.refresh_from_db()
    assert d.checked_by == team.estimator and d.checked_date is not None

    # The determination: disabled for the estimator and refused on POST; the Contracts Lead's.
    file = _file(bid, "SAMPLE-determination.pdf", team.lead)
    post = {"action": "determine", "authority": "SAMPLE authority", "file_id": str(file.pk)}
    by_estimator = est.post(url, post)
    assert by_estimator.status_code == 400
    assert "Contracts Lead records the determination" in _errors(by_estimator.content.decode())
    lead = _client(team.lead, team.lead_secret)
    page = lead.get(url).content.decode()
    assert 'id="lead-blocked"' not in page and "SAMPLE-determination.pdf" in page
    missing = lead.post(url, {"action": "determine", "file_id": ""})
    assert "authority: state the authority" in _errors(missing.content.decode())
    assert lead.post(url, post).status_code == 302
    d.refresh_from_db()
    assert d.status == "Governing" and d.governs is not None and d.governs.person == team.lead
    assert "Governs this bid" in est.get(_list(bid.bid_id)).content.decode()
    assert wd.problems(bid) == []


def test_b59d2_modification_from_the_page_reopens_steps(team: Team, scope_map: None) -> None:
    bid = _bid(team, "SAMPLE-B59D2-MOD")
    _price_approved(team, bid)
    assert _active(bid, 7)
    _item(bid, team, "MP-EST-0001")
    old = _decision(bid, team)
    _line(bid, team, "MP-EST-0001", "SAMPLE-WD-0001 / Mod 0")
    est = _est(team)

    refused = est.post(_page(old), {"action": "modification", "modification_no": "0"})
    assert "already recorded" in _errors(refused.content.decode())
    received = est.post(_page(old), {"action": "modification", "modification_no": "1",
                                     "source_doc_id": "SAMPLE-SF30"})  # fmt: skip
    assert received.status_code == 200
    body = received.content.decode()
    new = WageDecision.objects.get(bid=bid, supersedes=old)
    assert (new.status, new.source_doc_id) == ("Proposed", "SAMPLE-SF30")
    assert "Modification SAMPLE-WD-0001 / Mod 1 received" in body
    reopened = body.split('id="reopened">')[1].split("<small>")[0]
    assert "3" in reopened and "6" in reopened
    assert "MP-EST-0001" in body.split('id="flagged">')[1].split("</p>")[0]
    assert BidStep.objects.get(bid=bid, step_id=6).state == StepState.REOPENED
    assert not _active(bid, 7)  # the Pricing Approver's approval is cleared
    listing = est.get(_list(bid.bid_id)).content.decode()
    assert "Replaces" in listing and "modification awaits the Contracts Lead" in listing

    # A modification governs only with a verified timing check, chosen on the page.
    lead = _client(team.lead, team.lead_secret)
    file = _file(bid, "SAMPLE-SF30.pdf", team.lead)
    post = {"action": "determine", "authority": "SAMPLE: published before bid opening",
            "file_id": str(file.pk)}  # fmt: skip
    no_check = lead.post(_page(new), post)
    assert "timing check: a modification governs only" in _errors(no_check.content.decode())
    _baseline(bid, team)
    check = regulatory.add_check(bid, "WageDecision", "SAMPLE 29 CFR 1.6(c)", by=team.lead)
    _verify(check, team, verified_value="SAMPLE-WD-0001 / Mod 1")
    assert "SAMPLE 29 CFR 1.6(c)" in lead.get(_page(new)).content.decode()
    assert lead.post(_page(new), {**post, "timing_check": str(check.pk)}).status_code == 302
    old.refresh_from_db()
    new.refresh_from_db()
    assert (old.status, new.status) == ("Superseded", "Governing")
    page = est.get(_page(old)).content.decode()
    assert "Replaced <small>Superseded</small>" in page
    assert "Replaced by SAMPLE-WD-0001 / Mod 1" in page
