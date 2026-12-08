"""B33c1: service-quote start path, stored pricing terms, T12-S release checklist, approvals
and quote letter, and the pages (design 7.11 step 6 and T12-S, 4D.3, 5.4, 11.2a). SAMPLE data
only: no real customer, part, specification, rate or price.

Done when (B33c1 part of B33c): test_at_sq1_service_quote_release (AT-SQ1: a service quote
above the threshold cannot generate its quote letter without a second review by someone
other than the preparer) and test_b33c1_pages (through Django's test client).
"""

from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from django.conf import settings
from django.urls import reverse
from test_b17b_wizard import _client
from test_b17c1_parties import _start
from test_b18a_steps import Team, _bid
from test_b19a_grids import _file
from test_b33a_service_lines import FULL, TEXTS, _t

from app.ai.esttasks import _save
from app.core import thresholds
from app.core.companysettings import switch_work_type
from app.core.models import BidFile, WorkType
from app.estimating.bids import start_bid, start_service_quote
from app.estimating.contracts import (
    BidRole,
    BidStartRefused,
    BidType,
    FundingSource,
    RoutingAnswers,
)
from app.estimating.models import Bid, BidTeamMember
from app.rules.tracked import Tracked
from app.servicequote import lines, release
from app.servicequote.contracts import (
    LineInputs,
    PricingTerms,
    QuoteIntake,
    QuoteRefused,
    QuoteStrategy,
)
from app.servicequote.models import QuoteRecord, RecordKind

pytestmark = pytest.mark.django_db
UNIT, PA = "SAMPLE-MECH", "Pricing Approver"


@pytest.fixture
def team(tmp_path: Path) -> Iterator[Team]:
    """B18a's SAMPLE team, a tmp files root and company tiers 0-1000 and 1000+ (both the
    Pricing Approver), approved before any quote starts so each quote snapshots them."""
    old = settings.BIDSUITE_FILES_ROOT
    settings.BIDSUITE_FILES_ROOT = str(tmp_path)
    people = Team()
    data = {"lower_1": "0", "upper_1": "1000", "approver_1": PA,
            "lower_2": "1000", "upper_2": "", "approver_2": PA}  # fmt: skip
    asked = thresholds.request_tiers(people.admin, UNIT, thresholds.tiers_from_form(data), "SAMPLE")
    thresholds.approve(people.compliance, asked.pk)
    yield people
    settings.BIDSUITE_FILES_ROOT = old


def _priced(team: Team, bid_no: str, hours: str = "40", **changes: Any) -> Bid:
    """A Lump sum SAMPLE quote with one line: 40 h x 50 = 2000 + 105 = 2105 (above tier 1);
    4 h gives 305 (within tier 1). One T1 row linked to the line; deliverables priced."""
    bid = _bid(team, bid_no, **changes)
    lines.open_quote(
        bid.bid_id,
        QuoteIntake("SAMPLE Customer", "SAMPLE-RFQ-1", "SAMPLE net 30", QuoteStrategy.LUMP_SUM),
        by=team.estimator,
    )
    values = {**FULL, "labor_hours": _t(hours)}
    item = lines.save_line(bid, None, LineInputs(TEXTS, values), by=team.estimator)
    release.save_terms(bid, PricingTerms(escalation_bearer="SAMPLE Buyer"), by=team.estimator)
    _save("compliance", bid, team.estimator, {"req_id": "R-001", "obligation": "SAMPLE CoC",
          "applicability": "Not verified", "item_links": item})  # fmt: skip
    return bid


def _evidence(bid: Bid, team: Team) -> str:
    return str(_file(bid, "SAMPLE-approval-evidence.pdf", team.estimator).file_id)


def _record(bid: Bid, kind: RecordKind, user: Any, **kw: str) -> QuoteRecord:
    return release.record(bid, kind, by=user, official_name=f"SAMPLE {user.username}", **kw)


def _ready_but_review(bid: Bid, team: Team) -> str:
    """Every T12-S record and both approvals, but no second review."""
    evidence = _evidence(bid, team)
    _record(bid, RecordKind.EXPORT_SCREEN, team.estimator, answer="No")
    _record(bid, RecordKind.FLOWDOWNS, team.lead)
    _record(bid, RecordKind.ESTIMATOR, team.estimator, evidence_file=evidence)
    _record(bid, RecordKind.PRICE, team.pricing, evidence_file=evidence)
    return evidence


def _passed(bid: Bid) -> list[bool | None]:
    return [c.passed for c in release.release_checklist(bid)]


def test_at_sq1_service_quote_release(team: Team) -> None:
    bid = _priced(team, "SAMPLE-B33C-SQ1")
    assert release.quote_price(bid).price.value == 2105
    assert release.second_review_needed(bid)[0]
    evidence = _ready_but_review(bid, team)
    assert _passed(bid) == [True, True, True, True, False, True]
    with pytest.raises(QuoteRefused, match="Second review"):
        release.generate_quote_letter(bid, by=team.estimator)
    # The preparer cannot be the second reviewer, even holding the designation on the bid.
    BidTeamMember.objects.create(
        bid=bid, user=team.estimator, designation="Second Reviewer", created_by=team.estimator
    )
    with pytest.raises(QuoteRefused, match="cannot be the preparer"):
        _record(bid, RecordKind.SECOND_REVIEW, team.estimator, evidence_file=evidence)
    with pytest.raises(QuoteRefused, match="Second review"):
        release.generate_quote_letter(bid, by=team.estimator)
    _record(bid, RecordKind.SECOND_REVIEW, team.reviewer, evidence_file=evidence)
    assert all(_passed(bid))
    file_id = release.generate_quote_letter(bid, by=team.estimator)
    stored = BidFile.objects.get(file_id=int(file_id))
    assert stored.name == "Quote_Letter_SAMPLE-B33C-SQ1.pdf"
    assert (Path(settings.BIDSUITE_FILES_ROOT) / str(bid.bid_id) / stored.sha256).read_bytes()[
        :5
    ] == b"%PDF-"
    html = release.letter_html(bid, by=team.estimator)
    assert "2,105.00" in html and "SVC-0001" in html and "SAMPLE Customer" in html
    # A price change makes the approvals and the review stale: no letter at the new price.
    line = lines.lines(bid)[0]
    lines.save_line(
        bid, line.item_id, LineInputs(TEXTS, {**FULL, "labor_hours": _t("41")}), by=team.estimator
    )
    assert release.current(bid, RecordKind.SECOND_REVIEW) is None
    with pytest.raises(QuoteRefused, match="Second review"):
        release.generate_quote_letter(bid, by=team.estimator)


def test_b33c1_below_threshold_needs_no_second_review(team: Team) -> None:
    bid = _priced(team, "SAMPLE-B33C-LOW", hours="4")
    assert release.quote_price(bid).price.value == 305
    _ready_but_review(bid, team)
    assert release.release_checklist(bid)[4].passed is True
    assert release.generate_quote_letter(bid, by=team.estimator)


def test_b33c1_checks_and_refusals(team: Team) -> None:
    bid = _priced(team, "SAMPLE-B33C-CHK")
    _save("compliance", bid, team.estimator, {"req_id": "R-002", "obligation": "SAMPLE FAI",
          "applicability": "Not verified"})  # fmt: skip
    checks = release.release_checklist(bid)
    assert [c.passed for c in checks] == [False, True, None, None, False, True]
    assert "R-002" in checks[0].detail and not checks[5].applies  # Commercial: no CMMC item
    evidence = _evidence(bid, team)
    _record(bid, RecordKind.EXCEPTION, team.estimator, req_id="R-002", reason="SAMPLE no FAI")
    assert release.release_checklist(bid)[0].passed is True
    # Deliverables listed but documentation cost Unknown: not priced.
    line = lines.lines(bid)[0]
    values = {**FULL, "labor_hours": _t("40"), "documentation_cost": Tracked.unknown("x")}
    lines.save_line(bid, line.item_id, LineInputs(TEXTS, values), by=team.estimator)
    assert release.release_checklist(bid)[1].passed is False
    # Export-controlled data found on a bid not marked Export-controlled fails the screen.
    _record(bid, RecordKind.EXPORT_SCREEN, team.estimator, answer="Yes")
    assert release.release_checklist(bid)[2].passed is False
    with pytest.raises(QuoteRefused, match="Contracts Lead"):
        _record(bid, RecordKind.FLOWDOWNS, team.estimator)
    with pytest.raises(QuoteRefused, match="Unknown"):  # price Unknown: no approval
        _record(bid, RecordKind.ESTIMATOR, team.estimator, evidence_file=evidence)
    lines.save_line(bid, line.item_id, LineInputs(TEXTS, {**FULL, "labor_hours": _t("40")}),
                    by=team.estimator)  # fmt: skip
    with pytest.raises(QuoteRefused, match="evidence"):
        _record(bid, RecordKind.ESTIMATOR, team.estimator, evidence_file="999999")
    with pytest.raises(QuoteRefused, match="estimator"):
        _record(bid, RecordKind.PRICE, team.pricing, evidence_file=evidence)
    with pytest.raises(QuoteRefused, match="Pricing Approver"):
        _record(bid, RecordKind.PRICE, team.estimator, evidence_file=evidence)
    # Defense quote: the CMMC item applies and is not passed until recorded (AT-E30 part).
    routing = RoutingAnswers(FundingSource.FEDERAL_SUBCONTRACT, False, True, q1_buyer="SAMPLE")
    defense = _priced(team, "SAMPLE-B33C-DEF", routing=routing)
    assert defense.bid_type == BidType.DEFENSE.value
    cmmc = release.release_checklist(defense)[5]
    assert cmmc.applies and cmmc.passed is False and "CMMC" in cmmc.detail


def test_b33c1_service_start_with_construction_off(team: Team) -> None:
    switch_work_type(team.admin, WorkType.CONSTRUCTION, False, "SAMPLE service-only company")
    start = replace(_start(team, BidRole.PRIME, "SAMPLE-B33C-SVC"))
    with pytest.raises(BidStartRefused, match="construction"):
        start_bid(start, by=str(team.estimator.pk))
    assert start_service_quote(start, by=str(team.estimator.pk))
    switch_work_type(team.admin, WorkType.CONSTRUCTION, True, "SAMPLE on")
    switch_work_type(team.admin, WorkType.SERVICE, False, "SAMPLE off")
    with pytest.raises(BidStartRefused, match="service quotes"):
        start_service_quote(replace(start, bid_no="SAMPLE-B33C-SVC2"), by=str(team.estimator.pk))


def test_b33c1_pages(team: Team) -> None:
    switch_work_type(team.admin, WorkType.CONSTRUCTION, False, "SAMPLE service-only company")
    client = _client(team.estimator, team.estimator_secret)
    assert client.get(reverse("service_quote_new")).status_code == 200
    form = {
        "bid_no": "SAMPLE-B33C-PG", "name": "SAMPLE oxygen clean", "customer": "SAMPLE Customer",
        "rfq_po_ref": "SAMPLE-RFQ-9", "business_unit": UNIT, "funding_source": "Private",
        "due": "2027-01-15 14:00", "due_tz": "America/New_York",
        "second_reviewer": str(team.reviewer.pk), "pricing_approver": str(team.pricing.pk),
        "strategy": QuoteStrategy.LUMP_SUM.value,
    }  # fmt: skip
    response = client.post(reverse("service_quote_new"), form)
    assert response.status_code == 302, response.content
    bid = Bid.objects.get(bid_no="SAMPLE-B33C-PG")
    assert response["Location"] == reverse("service_quote", args=[bid.bid_id])
    assert lines.quote_of(bid).customer == "SAMPLE Customer"
    page = client.get(response["Location"])
    assert page.status_code == 200 and b"pricing strategy not chosen" not in page.content
    terms = {"action": "terms", "escalation_bearer": "SAMPLE Buyer", "rounding": "x"}
    assert client.post(response["Location"], terms).status_code == 400
    terms["rounding"] = ""
    assert client.post(response["Location"], terms).status_code == 302
    assert release.stored_terms(bid).escalation_bearer == "SAMPLE Buyer"
    lines.save_line(bid, None, LineInputs(TEXTS, FULL), by=team.estimator)
    assert b"305" in client.get(response["Location"]).content
    url = reverse("service_quote_release", args=[bid.bid_id])
    page = client.get(url)
    assert page.status_code == 200 and b"Export-control screen recorded." in page.content
    assert b"Not applicable to this bid" in page.content  # the CMMC item on a Commercial quote
    assert client.post(url, {"action": "letter"}).status_code == 400
    done = client.post(url, {"action": "export_screen", "answer": "No", "official_name": "SAMPLE"})
    assert done.status_code == 200 and b"Export-control screen recorded." in done.content
    assert QuoteRecord.objects.filter(quote__bid=bid, kind=RecordKind.EXPORT_SCREEN).count() == 1
    outsider = _client(team.outsider, team.outsider_secret)
    assert outsider.get(url).status_code == 403
