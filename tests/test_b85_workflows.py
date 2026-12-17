"""B85: end-to-end workflow tests AT-E29 and AT-E30 (design 11.3; 7.4h, 7.11, 7.12, 9.1,
9.4, 4D.4 A and E).

Each test walks its 11.3 text through BidSuite's own services on a SAMPLE bid, as B48 did
for AT-E1 to AT-E3. The amounts, rates, people, clauses and files are SAMPLE values only.

Stand-ins, each a TODO(design) listed in BLOCKNOTES (B85):
- B48's step_stand_ins: the step 4 scope-map probe and the step 6 reconciliation test are
  not built (D3-S4, AT-S6), so steps 4 and 6 accept on the D3 "not built yet" result.
- AT-E30: no service makes a PO or subcontract package (po_package rows come only from an
  at-risk request, 9.1), so the test makes package PO-01 the way B44b's tests do; and no
  service carries a T1 flowdown row into the Flowdowns sheet at Initial Build (4D.4 A
  "purchasing flowdown seeds" are not built, B44b), so a person adds each clause with
  flowdowns.add_flowdown citing its T1 row (9.2a §12, 9.6).

Done when (12.4 B85): test_at_e29_state_public_works_bid_to_initial_build and
test_at_e30_defense_subcontract_service_quote pass.
"""

from collections.abc import Iterator
from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from django.conf import settings
from django.utils import timezone
from test_b17c1_parties import _start
from test_b17c2b_typed_snapshots import _card, _tiers
from test_b18a_steps import Team, _accept, _ok
from test_b19a_grids import _file
from test_b20a_estimate import WAGE, _calc, _item
from test_b26a_workbook import _req
from test_b33a_service_lines import FULL, TEXTS, _t
from test_b48_workflows import step_stand_ins as step_stand_ins
from test_b49a_award import _award_doc
from test_b58a_regulatory import _baseline, _verify
from test_b58b_release_inputs import LEVEL, _cmmc_check
from test_b59b_wage_decisions import _labor, _money
from test_b61a_qualifications import TERMS, no_set_aside

from app.core import cmmc
from app.core.contracts import Designation
from app.core.models import BidFile
from app.estimating import (
    award,
    bidguarantee,
    evaluation,
    fascsa,
    participation,
    pricingterms,
    regulatory,
    release,
    releaseterms,
    scope,
    statelocal,
    steps,
    transitions,
)
from app.estimating import wagedecisions as wd
from app.estimating.acceptance import Outcome
from app.estimating.contracts import (
    BidRole,
    BidType,
    FundingSource,
    ProcurementPhase,
    RoutingAnswers,
    TeamAssignment,
)
from app.estimating.estimate import save_line
from app.estimating.models import AwardObligation, AwardObligationKind, Bid, Risk
from app.estimating.parties import PrimeEntry, start_parties
from app.purchasing.flowdowns import add_flowdown, flowdowns
from app.purchasing.initialbuild import start_purchasing
from app.purchasing.models import PoPackage, PurchasingWorkbook
from app.purchasing.workbooksheets import flowdowns_sheet
from app.rules.contracts import Marker
from app.rules.status import BidStatus
from app.rules.tracked import Tracked, TrackedDate
from app.servicequote import lines
from app.servicequote import release as quote_release
from app.servicequote.contracts import LineInputs, PricingTerms, QuoteIntake, QuoteStrategy
from app.servicequote.models import RecordKind

pytestmark = pytest.mark.django_db

LUMP_SUM = "Lump sum / FFP"
STATE_WAGE = "SAMPLE-ST-0001 / Mod 0"
STATE = RoutingAnswers(
    FundingSource.STATE_LOCAL, defense_buyer=False, dfars_clauses=False,
    q1_buyer="SAMPLE state agency; state prevailing wage act applies",
    q2_selection="Sealed bid", q3_delivery="Design-bid-build, stand-alone award",
    q4_payment=LUMP_SUM,
)  # fmt: skip
PRIME_RFQ = RoutingAnswers(
    FundingSource.FEDERAL_SUBCONTRACT, defense_buyer=False, dfars_clauses=True,
    q1_buyer="SAMPLE Defense Prime, subcontract under a DoD prime contract",
    q2_selection="SAMPLE prime's RFQ, best value", q3_delivery="SAMPLE shop service, one PO",
    q4_payment=LUMP_SUM,
)  # fmt: skip
PRIME_FLOWDOWNS = (
    ("R-FD1", "SAMPLE DFARS 252.204-7012"),
    ("R-FD2", "SAMPLE DFARS 252.204-7021"),
)


@pytest.fixture
def team(tmp_path: Path) -> Iterator[Team]:
    """B18a's SAMPLE team, a tmp files root, a SAMPLE labor card for WAGE (40 + 10, burden
    30 %) and one company tier (0 and up, the Pricing Approver), set before any bid starts so
    each bid snapshots them (G-1)."""
    old = settings.BIDSUITE_FILES_ROOT
    settings.BIDSUITE_FILES_ROOT = str(tmp_path)
    people = Team()
    _card(people.admin, timezone.localdate(), [(WAGE, "40", "10", "30")], "SAMPLE card")
    _tiers(people.admin, people.compliance, [("0", "", "Pricing Approver")])
    yield people
    settings.BIDSUITE_FILES_ROOT = old


def _members(team: Team) -> tuple[TeamAssignment, ...]:
    return (
        TeamAssignment(str(team.reviewer.pk), Designation.SECOND_REVIEWER),
        TeamAssignment(str(team.pricing.pk), Designation.PRICING_APPROVER),
        TeamAssignment(str(team.official.pk), Designation.AUTHORIZED_OFFICIAL),
        *(TeamAssignment(str(u.pk)) for u in (team.lead, team.manager, team.compliance,
                                               team.coordinator)),
    )  # fmt: skip


def _start_bid(team: Team, bid_no: str, routing: RoutingAnswers, **changes: object) -> Bid:
    role = changes.pop("role", BidRole.PRIME)
    start = replace(_start(team, role, bid_no), team=_members(team), routing=routing, **changes)  # type: ignore[arg-type]
    primes = [PrimeEntry("SAMPLE Defense Prime", "SAMPLE oxygen cleaning")]
    made = start_parties(start, by=str(team.estimator.pk),
                         primes=primes if role is BidRole.SUBCONTRACTOR else ())  # fmt: skip
    return Bid.objects.get(bid_id=made)


def _escalation(bid: Bid, team: Team) -> None:
    """G-4 for the Lump sum branch: who bears escalation and on what basis."""
    for key, text in (("escalation.bearer", "Company"), ("escalation.basis", "SAMPLE firm")):
        pricingterms.record_term(bid, LUMP_SUM, key, by=team.estimator, text=text,
                                 source_ref="SAMPLE solicitation price section")  # fmt: skip


def _steps_to_eight(team: Team, bid: Bid) -> None:
    """Steps 0 to 6 accepted, step 7 second review and price approval, step 8 accepted."""
    for number in range(7):
        assert _accept(team, bid, number).ok, number
    by = str(team.estimator.pk)
    steps.start_step(bid.bid_id, 7, by=by)
    steps.record_review(bid.bid_id, _ok(team.reviewer, "Second Reviewer"))
    assert steps.approve_price(bid.bid_id, _ok(team.pricing, "Pricing Approver")).ok
    steps.start_step(bid.bid_id, 8, by=by)
    assert steps.try_accept(bid.bid_id, 8, _ok(team.coordinator, "Bid Coordinator")).ok


def _release(team: Team, bid: Bid, passed: tuple[str, ...], lead_na: dict[str, str]) -> BidFile:
    """The T12 rows: Pass with evidence, N/A with the Contracts Lead's reason, check 17 by
    the Authorized Official's record; then step 9."""
    evidence = _file(bid, "SAMPLE-release-evidence.pdf", team.estimator)
    for check_id in passed:
        release.record_check(bid, check_id, result="Pass", by=team.estimator, evidence=evidence)
    for check_id, reason in lead_na.items():
        release.record_check(bid, check_id, result="N/A", by=team.lead, na_reason=reason)
    release.record_independent_price(bid, str(evidence.file_id), by=team.official)
    steps.start_step(bid.bid_id, 9, by=str(team.estimator.pk))
    assert steps.try_accept(bid.bid_id, 9, _ok(team.official, "Authorized Official")).ok
    return evidence


def _line(bid: Bid, check_id: str) -> evaluation.CheckLine:
    return {c.check_id: c for c in evaluation.evaluate(bid).release_checks}[check_id]


def _award(team: Team, bid: Bid, notice: str) -> None:
    """READY -> SUBMITTED (receipt) -> AWARDED (notice) through 5.3; AWARDED opens 7.12."""
    assert evaluation.evaluate(bid).status == BidStatus.READY.value, evaluation.evaluate(bid)
    receipt = _file(bid, "SAMPLE-submission-receipt.pdf", team.estimator)
    transitions.submit(bid, str(receipt.file_id), by=team.official)
    award_file = _file(bid, notice, team.estimator)
    transitions.record_outcome(bid, awarded=True, notice_file_id=str(award_file.file_id),
                               by=team.manager)  # fmt: skip
    bid.refresh_from_db()
    assert bid.status == BidStatus.AWARDED.value and award.setup_of(bid) is not None
    award.link_award_document(bid, _award_doc(bid, team), by=team.estimator)


# --- AT-E29: state public works bid --------------------------------------------------


def _state_wage(team: Team, bid: Bid) -> None:
    """A state wage determination, checked, governing, and its applicability verified."""
    d = wd.add_decision(bid, by=team.estimator, identifier="SAMPLE-ST-0001",
                        modification_no="0", locality="SAMPLE County",
                        construction_type="Building", issuing_authority="State",
                        authority_ref="SAMPLE state labor department determination")  # fmt: skip
    wd.add_rate(d, WAGE, by=team.estimator, base_rate=_money("44"), fringe=_money("12"))
    wd.record_check(d, by=team.lead)
    determination = _file(bid, "SAMPLE-state-determination.pdf", team.lead)
    wd.determine(d, by=team.lead, authority="SAMPLE state prevailing wage act",
                 file_id=str(determination.file_id))  # fmt: skip
    _baseline(bid, team)
    check = regulatory.add_check(bid, "WageDecision", "SAMPLE state prevailing wage act",
                                 by=team.lead, material="Y")  # fmt: skip
    wd.link_applicability(d, check, by=team.estimator)
    _verify(check, team, applies="Yes", verified_value="SAMPLE: applies to this bid")


def _bid_security(bid: Bid, team: Team, penal: str) -> None:
    """The owner's bid-bond form (T1 R-BB) and the release inputs (4D.4 E)."""
    terms = {
        **TERMS, "security_required": "Yes", "bid_security_type": "SAMPLE owner bid-bond form",
        "surety": "SAMPLE Surety Co", "guarantee_req_id": "R-BB",
        "penal_sum": Tracked(Decimal(penal), Marker.NONE, source_ref="SAMPLE bond form"),
        "guarantee_rule": "Fixed sum",
        "guarantee_sum": Tracked(Decimal("500"), Marker.NONE, source_ref="SAMPLE IFB 7.2"),
    }  # fmt: skip
    releaseterms.record_terms(bid, by=team.estimator, **terms)


def test_at_e29_state_public_works_bid_to_initial_build(team: Team, step_stand_ins: None) -> None:
    """AT-E29: a SAMPLE state public works bid with a state wage determination, a state
    certification, a participation goal and an owner bid-bond form runs from intake to
    release, AWARDED, award setup with the contract's bond forms, and Initial Build; release
    checks 6 and 18 and the contract-terms checklist are evaluated; checks 7 to 9 show N/A
    with reasons."""
    bid = _start_bid(team, "SAMPLE-B85-E29", STATE,
                     procurement_phase=ProcurementPhase.SEALED_BID)  # fmt: skip
    assert bid.bid_type == BidType.STATE_LOCAL.value
    no_set_aside(bid, team)
    _escalation(bid, team)
    _state_wage(team, bid)
    for item_id in ("MP-EST-0001", "MP-EST-0002"):
        _item(bid, team, item_id)
        scope.assign(bid, item_id, "Self-perform", by=team.estimator, basis="SAMPLE")
        texts = {"wage_decision": STATE_WAGE, "bid_item": "0001"}
        line = save_line(bid, item_id, _calc(texts=texts), by=team.estimator)
        # 60 h at the state rate 44 + 12, burden 30 % from the company card: 4368
        assert _labor(line).value == Decimal("4368.0000")

    # The 7.4h contract-terms checklist: seeded at bid start, evaluated at step 3.
    terms = statelocal.terms(bid)
    assert len(terms) == len(statelocal.ITEMS)
    for t in terms:
        statelocal.answer(bid, t.seq, by=team.estimator, answer=f"SAMPLE answer {t.seq}",
                          citation=f"SAMPLE general conditions art. {t.seq}",
                          material="Y" if t.seq == 1 else "N")  # fmt: skip
    assert statelocal.unanswered_material(bid) == []
    assert Risk.objects.filter(bid=bid, risk_id=f"{statelocal.RISK_PREFIX}01").exists()

    # State certification and participation goal (check 18).
    signed = _file(bid, "SAMPLE-signed-state-affidavit.pdf", team.estimator)
    participation.record_certification(bid, by=team.estimator,
                                       cert_type="SAMPLE state non-collusion affidavit",
                                       statute_citation="SAMPLE state code 2",
                                       signer="SAMPLE Signer", evidence_id=signed.pk)  # fmt: skip
    goal = participation.record_goal(bid, by=team.estimator, program="SAMPLE DBE",
                                     goal=Tracked(Decimal("1000"), Marker.NONE,
                                                  source_ref="SAMPLE IFB 9"),
                                     goal_text="SAMPLE participation goal")  # fmt: skip
    assert participation.check18(bid).outcome is not Outcome.PASSED  # goal not yet met
    cert = _file(bid, "SAMPLE-DBE-certificate.pdf", team.estimator)
    participation.list_firm(bid, goal.pk, by=team.estimator, firm_name="SAMPLE Firm A",
                            evidence_id=cert.pk,
                            committed=Tracked(Decimal("1000"), Marker.NONE,
                                              source_ref="SAMPLE commitment letter"))  # fmt: skip
    assert participation.check18(bid).outcome is Outcome.PASSED

    # Owner bid-bond form (check 6): below the fixed sum fails, at or above passes.
    _req(
        bid,
        team,
        "R-BB",
        obligation="SAMPLE owner bid-bond form, fixed sum",
        applicability="Applicable",
        reviewer=str(team.lead.pk),
        review_date="2026-11-20",
    )
    _bid_security(bid, team, "400")
    assert bidguarantee.check(bid).outcome is Outcome.FAILED
    _bid_security(bid, team, "1000")
    assert bidguarantee.check(bid).outcome is Outcome.PASSED

    _steps_to_eight(team, bid)
    seeded = {r.check_id: r for r in release.rows(bid) if r.check_id in release.FEDERAL_ONLY}
    for check_id, row in seeded.items():  # seeded N/A, not passed until the lead confirms
        assert row.result == "N/A" and "State and local" in row.na_reason
        assert _line(bid, check_id).outcome == Outcome.NOT_VERIFIED.value
    passed = ("01", "02", "03", "04", "05", "06", "10", "11", "12", "13", "14", "15", "16",
              "18")  # fmt: skip
    no_federal = "SAMPLE: the state solicitation has no set-aside, plan or FASCSA provision"
    lead_na = {c: r.na_reason for c, r in seeded.items()} | dict.fromkeys(
        ("19", "20", "21"), no_federal
    )
    _release(team, bid, passed, lead_na)
    for check_id in ("06", "18"):
        assert _line(bid, check_id).outcome == Outcome.PASSED.value
    for check_id in ("07", "08", "09"):
        row = next(r for r in release.rows(bid) if r.check_id == check_id)
        assert (row.result, row.checked_by) == ("N/A", team.lead) and row.na_reason
        assert _line(bid, check_id).outcome == Outcome.PASSED.value

    _award(team, bid, "SAMPLE-notice-of-award.pdf")
    award.set_contract(bid, by=team.lead, contract_number="SAMPLE-SC-29",
                       contract_type="SAMPLE lump sum",
                       dates={"notice_to_proceed": TrackedDate(date(2027, 5, 3), Marker.NONE,
                                                               "D-900 p.1")})  # fmt: skip
    bonds = ((AwardObligationKind.PERFORMANCE_BOND, "SAMPLE owner performance bond form"),
             (AwardObligationKind.PAYMENT_BOND, "SAMPLE owner payment bond form"))  # fmt: skip
    for kind, form in bonds:
        due = TrackedDate(date(2027, 5, 10), Marker.NONE, "D-900 p.3")
        award.add_obligation(bid, by=team.estimator, kind=kind, form=form, due=due)
    award.accept_terms(bid, by=team.lead)
    award.accept(bid, by=team.manager)
    assert award.state(bid).accepted
    made = AwardObligation.objects.filter(bid=bid).values_list("kind", "form")
    assert set(made) == {(k.value, f) for k, f in bonds}

    built = start_purchasing(bid.bid_id, by=str(team.estimator.pk))
    assert [m.item_id for m in built.added] == ["MP-EST-0001", "MP-EST-0002"]
    assert PurchasingWorkbook.objects.get(bid=bid).bid_type == BidType.STATE_LOCAL.value


# --- AT-E30: defense subcontract service quote ---------------------------------------


def _quote_released(team: Team, bid: Bid) -> None:
    """T12-S (7.11): the four records; the quote letter is generated once every item passes."""
    evidence = str(_file(bid, "SAMPLE-quote-approvals.pdf", team.estimator).file_id)
    for kind, who, extra in (
        (RecordKind.EXPORT_SCREEN, team.estimator, {"answer": "No"}),
        (RecordKind.FLOWDOWNS, team.lead, {}),
        (RecordKind.ESTIMATOR, team.estimator, {"evidence_file": evidence}),
        (RecordKind.PRICE, team.pricing, {"evidence_file": evidence}),
    ):
        quote_release.record(bid, kind, by=who, official_name=f"SAMPLE {who.username}", **extra)
    assert all(c.passed for c in quote_release.release_checklist(bid))
    assert quote_release.generate_quote_letter(bid, by=team.estimator)


def _defense_inputs(team: Team, bid: Bid) -> None:
    """The CMMC release inputs (4D.4 E) and the other T12 inputs the Defense quote needs."""
    today = timezone.localdate()
    releaseterms.record_terms(bid, by=team.estimator, **TERMS, reps_certs_current="Yes",
                              reps_certs_checked_date=today, cmmc_required=LEVEL,
                              flowdowns_confirmed="SAMPLE: the prime's DFARS flowdowns "
                              "confirmed against its RFQ")  # fmt: skip
    _cmmc_check(bid, team)
    cmmc.save_cmmc(
        team.admin, bid.business_unit_id, today, "Final", LEVEL, "SAMPLE-CMMC-UID-1",
        (today - timedelta(days=30)).isoformat(), (today + timedelta(days=300)).isoformat(),
        (today - timedelta(days=10)).isoformat(), "", "SAMPLE setup",
        interval="365", interval_citation="SAMPLE affirmation citation", applies="Yes",
    )  # fmt: skip
    for check in fascsa.seed_checks(bid, by=team.lead):  # the RFQ has no FASCSA provision
        value = "90" if check.subject_type == "DayCount" else ""
        _verify(check, team, applies="No", verified_value=value,
                rationale="SAMPLE: the prime's RFQ does not include the provision")  # fmt: skip


def test_at_e30_defense_subcontract_service_quote(team: Team, step_stand_ins: None) -> None:
    """AT-E30: a SAMPLE service quote to a defense prime (funding_source FederalSubcontract,
    DFARS clauses in the prime's RFQ) gets bid type Defense; the CMMC release inputs and the
    T12-S CMMC item apply; the prime's flowdowns become T1 rows and, at award, reach the
    Flowdowns sheet in Purchasing. 7.11 step 6: the quote's status follows 5.3, so it is
    submitted and awarded through the bid's own READY (T12) path."""
    bid = _start_bid(team, "SAMPLE-B85-E30", PRIME_RFQ, role=BidRole.SUBCONTRACTOR,
                     name="SAMPLE oxygen cleaning for a defense prime")  # fmt: skip
    assert bid.bid_type == BidType.DEFENSE.value
    intake = QuoteIntake("SAMPLE Defense Prime", "SAMPLE-PRIME-RFQ-7", "SAMPLE net 30",
                         QuoteStrategy.LUMP_SUM)  # fmt: skip
    lines.open_quote(bid.bid_id, intake, by=team.estimator)
    item = lines.save_line(bid, None, LineInputs(TEXTS, {**FULL, "labor_hours": _t("4")}),
                           by=team.estimator)  # fmt: skip
    quote_release.save_terms(bid, PricingTerms(escalation_bearer="SAMPLE Buyer"),
                             by=team.estimator)  # fmt: skip
    for req_id, clause in PRIME_FLOWDOWNS:  # the prime's flowdowns become T1 rows
        _req(bid, team, req_id, obligation=f"Prime flowdown {clause} (SAMPLE RFQ att. 2)",
             applicability="Applicable", item_links=item, reviewer=str(team.lead.pk),
             review_date="2026-11-20")  # fmt: skip

    cmmc_item = quote_release.release_checklist(bid)[5]
    assert cmmc_item.applies and cmmc_item.passed is False
    assert "CMMC required level Unknown" in cmmc_item.detail
    assert "DFARS flowdowns confirmed Unknown" in cmmc_item.detail
    _defense_inputs(team, bid)
    assert quote_release.release_checklist(bid)[5].passed is True
    _quote_released(team, bid)

    no_set_aside(bid, team)
    _escalation(bid, team)
    _steps_to_eight(team, bid)
    passed = ("01", "02", "03", "04", "05", "07", "08", "09", "10", "11", "12", "13", "14",
              "15", "16")  # fmt: skip
    lead_na = {
        "06": "SAMPLE: the prime's RFQ requires no bid security",
        "18": "SAMPLE: no state or local certification or participation goal",
        "19": "SAMPLE: no set-aside", "20": "SAMPLE: no subcontracting plan required",
        "21": "SAMPLE: the prime's RFQ has no FASCSA provision",
    }  # fmt: skip
    _release(team, bid, passed, lead_na)
    assert _line(bid, "09").outcome == Outcome.PASSED.value  # the CMMC release check

    _award(team, bid, "SAMPLE-prime-purchase-order.pdf")
    award.accept_terms(bid, by=team.lead)
    award.accept(bid, by=team.manager)
    start_purchasing(bid.bid_id, by=str(team.estimator.pk))
    by = str(team.estimator.pk)
    # TODO(design): no service makes a PO package; made as B44b's tests make one.
    PoPackage.objects.create(bid=bid, package_id="PO-01", kind="PO", created_by=team.estimator)
    for req_id, clause in PRIME_FLOWDOWNS:
        add_flowdown(bid.bid_id, "PO-01", clause, by=by, source_req_id=req_id,
                     clause_title=f"Prime flowdown {req_id}")  # fmt: skip
    rows = flowdowns(bid.bid_id)
    assert [(r.clause_number, r.source, r.applies) for r in rows] == [
        (clause, req_id, "Not verified") for req_id, clause in PRIME_FLOWDOWNS
    ]
    sheet = flowdowns_sheet(bid.bid_id).sheet
    assert sheet.name == "Flowdowns" and len(sheet.rows) == len(PRIME_FLOWDOWNS)
