"""B48: end-to-end workflow tests WT-1 to WT-3 (design 11.3 AT-E1 to AT-E3, Appendix D5).

Each test walks its D5 workflow through BidSuite's own services on a SAMPLE bid. D5 assumes
"no dollar figures, quantities or approvals"; the amounts, rates, people and files here are
SAMPLE values only. Steps D5 names that have no service yet are TODO(design) and listed in
BLOCKNOTES (B48); where one stops a test, the docstring says which step.

Done when (12.4 B48): test_at_e1_federal_unit_price_amended_wage_decision,
test_at_e2_two_phase_defense_design_build and test_at_e3_commercial_gmp_incomplete_design pass.
"""

from collections.abc import Iterator
from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal

import pytest
from django.test import override_settings
from test_b18a_steps import Team, _accept, _active, _bid, _ok, _price_approved, no_g4_guard
from test_b19a_grids import _file
from test_b20a_estimate import _item
from test_b27a_gateway import Gate, _connector
from test_b58a_regulatory import _baseline, _verify
from test_b58b_release_inputs import LEVEL, _cmmc_check
from test_b59b_wage_decisions import _decision, _labor, _line, _money
from test_b59b_wage_decisions import team as team
from test_b61a_qualifications import LEAD_NA, PASSED_CHECKS, TERMS, _claim, no_set_aside
from test_b65_clients import FakeNet

from app.ai import tasks
from app.ai.clients import provider_clients
from app.ai.contracts import AiInput, DataGateError
from app.ai.gateway import Gateway
from app.ai.models import AiReviewRow
from app.config.signin import SecurityProfile
from app.core import cmmc
from app.core.access import DbRoleTable
from app.core.signin import policy
from app.estimating import (
    acceptance,
    evaluation,
    grids,
    phases,
    pricing,
    pricingterms,
    qualifications,
    reconcile,
    regulatory,
    release,
    releaseterms,
    scope,
    steps,
    transitions,
)
from app.estimating import wagedecisions as wd
from app.estimating.acceptance import Outcome
from app.estimating.capture import latest_version
from app.estimating.contracts import BidType, FundingSource, ProcurementPhase, RoutingAnswers
from app.estimating.grids import GridInputError
from app.estimating.models import Bid, ChangeEvent, PackageItem
from app.rules.categories import InformationCategory
from app.rules.contracts import Marker
from app.rules.status import BidStatus
from app.rules.tracked import Tracked

pytestmark = pytest.mark.django_db
ENCLAVE = replace(policy(), profile=SecurityProfile.ENCLAVE)

# D5 routing (A2) for each workflow, in D5's words.
WT1 = RoutingAnswers(
    FundingSource.DIRECT_FEDERAL, defense_buyer=False, dfars_clauses=False,
    q1_buyer="Direct federal; federal construction rules and wage determination apply",
    q2_selection="Sealed bid", q3_delivery="Design-bid-build, stand-alone award",
    q4_payment="Unit price",
)  # fmt: skip
WT2 = RoutingAnswers(
    FundingSource.DIRECT_FEDERAL, defense_buyer=True, dfars_clauses=True,
    q1_buyer="Direct federal defense; DFARS and agency supplements apply",
    q2_selection="Two-phase design-build; price only in Phase 2", q3_delivery="Design-build",
    q4_payment="Lump sum / FFP",
)  # fmt: skip
WT3 = RoutingAnswers(
    FundingSource.PRIVATE, defense_buyer=False, dfars_clauses=False,
    q1_buyer="Privately funded commercial", q2_selection="Negotiated proposal",
    q3_delivery="GMP delivery with incomplete design", q4_payment="GMP",
)  # fmt: skip


def _holds(bid: Bid) -> list[str]:
    """Each HOLD reason with what clears it (a gate's own reasons, 11.2a)."""
    return [f"{h.text}: {h.clears}" for h in evaluation.evaluate(bid).hold_reasons]


def _gate(bid: Bid, gate_id: str) -> evaluation.CheckLine:
    return {g.check_id: g for g in evaluation.evaluate(bid).gates}[gate_id]


# --- AT-E1: WT-1 federal sealed unit-price bid, amended wage decision -----------------


@pytest.fixture
def step_stand_ins(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """B18a's stand-ins: a SAMPLE scope map exists, and steps 6 and 7 are walked without
    T10 lines (AT-S6) or Unit price inputs (G-4); G-5 stays registered."""
    monkeypatch.setitem(steps.OUTPUT_PROBES, "scope_map", lambda bid: True)
    acceptance.unregister(reconcile.TEST_ID)
    with no_g4_guard():
        yield
    reconcile.load()


def test_at_e1_federal_unit_price_amended_wage_decision(team: Team, step_stand_ins: None) -> None:
    """AT-E1 (D5 WT-1): the wage modification reopens steps 3 and 6 (and 2) and clears the
    Pricing Approver approval; every line on the superseded decision is flagged; HOLD stays
    until the Contracts Lead's determination and the re-approval are recorded; the affected
    lines are re-priced from the modified decision."""
    bid = _bid(team, "SAMPLE-B48-E1", procurement_phase=ProcurementPhase.SEALED_BID, routing=WT1)
    assert bid.bid_type == BidType.FEDERAL.value
    lines = ("MP-EST-0001", "MP-EST-0002")
    for item_id in lines:
        _item(bid, team, item_id)
        scope.assign(bid, item_id, "Self-perform", by=team.estimator, basis="SAMPLE")
    old = _decision(bid, team)  # SAMPLE-WD-0001 / Mod 0, Governing
    for item_id in lines:
        assert _labor(_line(bid, team, item_id, "SAMPLE-WD-0001 / Mod 0")).value == Decimal("4134")
    _price_approved(team, bid)
    assert _active(bid, 7)

    # The SF 30 posts the modified wage decision; the Estimator records it.
    sf30 = _file(bid, "SAMPLE-SF30-A0001-wage-modification.pdf", team.estimator)
    new = wd.receive_modification(old, by=team.estimator, modification_no="1",
                                  source_doc_id=str(sf30.file_id))  # fmt: skip
    change = ChangeEvent.objects.get(bid=bid, trigger="Wage change")
    assert change.steps_reopened == [2, 3, 6]  # Q8 "Steps 3 and 6, plus 2"
    state = steps.states(bid)
    assert [state[n] for n in (2, 3, 6, 7)] == ["reopened"] * 4
    assert [state[n] for n in (0, 1, 4, 5)] == ["accepted"] * 4
    for number in (2, 3, 6, 7):  # their approvals and the Pricing Approver's are cleared
        assert _active(bid, number) == []
    assert all(len(_active(bid, n)) == 1 for n in (0, 1, 4, 5))
    assert wd.reprice_lines(bid) == list(lines)  # every line on Mod 0 is flagged
    reasons = wd.problems(bid)
    for item_id in lines:
        assert f"T5 {item_id}: {wd.REPRICE} (SAMPLE-WD-0001 / Mod 0)" in reasons
    held = _holds(bid)
    assert evaluation.evaluate(bid).status == BidStatus.HOLD.value
    assert any("Mod 1: modification awaits the Contracts Lead determination" in h for h in held)
    with pytest.raises(steps.StepRefused, match="price approval waits for"):
        steps.approve_price(bid.bid_id, _ok(team.pricing, "Pricing Approver"))

    # The Contracts Lead's determination, with a verified timing check (Not verified until
    # then: D5 "check the FAR wage-determination rules on Acquisition.gov").
    _baseline(bid, team)
    timing = regulatory.add_check(bid, "WageDecision", "SAMPLE FAR 22.404-6", by=team.lead)
    _verify(timing, team, verified_value="SAMPLE-WD-0001 / Mod 1")
    timing.refresh_from_db()
    wd.determine(new, by=team.lead, authority="SAMPLE: published before bid opening",
                 file_id=str(sf30.file_id), timing_check=timing)  # fmt: skip
    old.refresh_from_db()
    new.refresh_from_db()
    assert (old.status, new.status) == ("Superseded", "Governing")
    assert evaluation.evaluate(bid).status == BidStatus.HOLD.value  # lines not re-priced yet
    assert wd.reprice_lines(bid) == list(lines)

    # The Estimator re-prices the affected lines from the modified decision.
    wd.add_rate(new, "SAMPLE Pipefitter", by=team.estimator, base_rate=_money("43"),
                fringe=_money("11"))  # fmt: skip
    wd.record_check(new, by=team.lead)
    for item_id in lines:  # 60 h x (43 + 11) x 1.30
        assert _labor(_line(bid, team, item_id, "SAMPLE-WD-0001 / Mod 1")).value == Decimal("4212")
    assert wd.reprice_lines(bid) == [] and wd.problems(bid) == []
    assert _gate(bid, wd.GATE_ID).outcome == Outcome.PASSED.value
    held = _holds(bid)  # the determination alone does not clear HOLD: re-approval needed
    assert any(h.startswith("Step 7 ") for h in held)
    assert evaluation.evaluate(bid).status == BidStatus.HOLD.value

    for number in (2, 3, 6):
        assert _accept(team, bid, number).ok
    steps.start_step(bid.bid_id, 7, by=str(team.estimator.pk))
    steps.record_review(bid.bid_id, _ok(team.reviewer, "Second Reviewer"))
    assert steps.approve_price(bid.bid_id, _ok(team.pricing, "Pricing Approver")).ok
    held = _holds(bid)
    assert not [h for h in held if h[:7] in {f"Step {n} " for n in range(8)}]
    assert not [h for h in held if h.startswith(wd.GATE_ID)]


# --- AT-E2: WT-2 two-phase defense design-build ---------------------------------------

PHASE1_REQ = "R-PH1"


def _package_row(bid: Bid, team: Team, pkg_item_id: str, volume: str, price: bool) -> None:
    data = {"pkg_item_id": pkg_item_id, "item": f"SAMPLE {volume} item", "volume": volume,
            "is_price_item": "Y" if price else "N"}  # fmt: skip
    grids.save_row(grids.GRIDS["package"], bid, team.estimator, data)


def _phase1_ready(team: Team, bid: Bid) -> None:
    """B61a's AT-Q1 walk on the defense bid, plus the defense release inputs (B58b) for
    checks 7 to 9 (on a Defense bid they cannot be N/A)."""
    req = {"req_id": PHASE1_REQ, "applicability": "Applicable", "reviewer": str(team.lead.pk),
           "obligation": "SAMPLE: Phase 1 asks for qualifications and technical approach only",
           "review_date": "2026-11-20"}  # fmt: skip
    grids.save_row(grids.GRIDS["compliance"], bid, team.estimator, req)
    no_set_aside(bid, team)
    evidence = _file(bid, "SAMPLE-past-performance-evidence.pdf", team.estimator)
    for number in (0, 1):
        assert _accept(team, bid, number).ok
    qualifications.confirm_price_required(bid, required=False, req_id=PHASE1_REQ,
                                          by=team.coordinator)  # fmt: skip
    for number in (2, 3):
        assert _accept(team, bid, number).ok
    _package_row(bid, team, "P1-T-01", "SAMPLE Phase 1 qualifications and technical", False)
    with pytest.raises(GridInputError) as refused:  # the price-item flag on T11
        _package_row(bid, team, "P1-P-01", "SAMPLE price schedule", True)
    assert "does not require a price" in refused.value.errors["is_price_item"]
    qualifications.add_factor(bid, "F-1", "SAMPLE Factor 1: technical approach",
                              by=team.estimator, source_req_id=PHASE1_REQ)  # fmt: skip
    _claim(bid, team, "C-1", evidence)
    steps.start_step(bid.bid_id, 7, by=str(team.estimator.pk))
    qualifications.qualifications_review(bid, _ok(team.reviewer, "Second Reviewer"))
    steps.start_step(bid.bid_id, 8, by=str(team.estimator.pk))
    assert steps.try_accept(bid.bid_id, 8, _ok(team.coordinator, "Bid Coordinator")).ok
    releaseterms.record_terms(
        bid, by=team.estimator, **TERMS, reps_certs_current="Yes",
        reps_certs_checked_date=date.today(), cmmc_required=LEVEL,
        flowdowns_confirmed="SAMPLE DFARS flowdowns confirmed against the solicitation",
    )  # fmt: skip
    _cmmc_check(bid, team)
    today = date.today()
    cmmc.save_cmmc(
        team.admin, bid.business_unit_id, today, "Final", LEVEL, "SAMPLE-CMMC-UID-1",
        (today - timedelta(days=30)).isoformat(), (today + timedelta(days=300)).isoformat(),
        (today - timedelta(days=10)).isoformat(), "", "SAMPLE setup",
        interval="365", interval_citation="SAMPLE affirmation citation", applies="Yes",
    )  # fmt: skip
    for check_id in (*PASSED_CHECKS, "07", "08", "09"):
        release.record_check(bid, check_id, result="Pass", by=team.estimator, evidence=evidence)
    release.record_check(bid, "06", result="N/A", by=team.estimator,
                         na_reason="SAMPLE: Phase 1 requires no bid security")  # fmt: skip
    for check_id in (c for c in LEAD_NA if c not in ("07", "08", "09")):
        release.record_check(bid, check_id, result="N/A", by=team.lead,
                             na_reason="SAMPLE: not evaluated in Phase 1")  # fmt: skip


def _ai_sweep(team: Team, bid: Bid) -> None:
    """Every registered bid AI task, with a data-approval record and an enabled connector
    that has no CUI/ITAR mark, is refused by the gateway's data gate; nothing is sent."""
    conn = _connector(
        f"SAMPLE unmarked {bid.versions.count()}", image_input=True, is_default=False
    ).as_connector()
    assert not conn.cui_itar_mark
    found = bid.categories.values_list("category", flat=True)
    tags = frozenset(InformationCategory(c) for c in found)
    gate = Gate(tags, str(team.compliance.pk), conn, approved=True)
    assert gate.record(bid) is not None  # the data-approval record exists
    net = FakeNet()

    def gateway(require_start: bool = True) -> Gateway:
        return Gateway(clients=provider_clients(net), templates={}, authority=DbRoleTable(),
                       timeout_s=30, gate=gate, require_start=require_start)  # fmt: skip

    bid_tasks = sorted((s for s in tasks.TASKS.values() if s.task.needs_bid),
                       key=lambda s: s.task.task_id)  # fmt: skip
    assert bid_tasks
    for spec in bid_tasks:  # the gateway itself, for every task
        with pytest.raises(DataGateError, match="CUI/ITAR mark"):
            gateway(False).run(spec.task, bid, AiInput(slots={}), team.estimator, conn)
    people = (team.estimator, team.lead, team.manager, team.coordinator, team.compliance,
              team.pricing, team.reviewer, team.official)  # fmt: skip
    tasks.set_gateway_factory(gateway)
    started = 0
    try:  # and each task's own start button, where its start inputs exist on this bid
        for spec in bid_tasks:
            who = next((u for u in people if tasks.may_work(bid, u, spec)), None)
            if who is None:
                continue
            try:
                tasks.start_task(spec.task.task_id, bid, who, connector=conn)
            except DataGateError as refused:
                assert "CUI/ITAR mark" in str(refused)
                started += 1
            except tasks.StartRefused:
                pass  # e.g. PUR tasks before purchasing starts: no call either
            except Exception as other:  # noqa: BLE001 (any other start refusal)
                assert "Refused" in type(other).__name__, other
    finally:
        tasks.set_gateway_factory(None)
    assert started >= 1
    assert net.sent == []
    assert not AiReviewRow.objects.filter(bid=bid).exists()


def test_at_e2_two_phase_defense_design_build(team: Team) -> None:
    """AT-E2 (D5 WT-2): Phase 1 and Phase 2 are separate bid versions; the Phase 1 package
    index has no price item; Phase 2 technical and price volumes are separate; with the bid
    tagged CUI and no CUI/ITAR-marked connector, every AI task is disabled even when a
    data-approval record exists."""
    with override_settings(BIDSUITE_SIGNIN=ENCLAVE):  # D5: CUI only on an Enclave install
        bid = _bid(team, "SAMPLE-B48-E2", procurement_phase=ProcurementPhase.PHASE1,
                   routing=WT2, categories=frozenset({InformationCategory.CUI}))  # fmt: skip
        assert bid.bid_type == BidType.DEFENSE.value
        _ai_sweep(team, bid)

        _phase1_ready(team, bid)
        phase1 = latest_version(bid)
        assert phase1 is not None and phase1.price_required is False
        assert evaluation.evaluate(bid).status == BidStatus.READY.value
        assert not PackageItem.objects.filter(version=phase1, is_price_item=True).exists()

        receipt = _file(bid, "SAMPLE-phase1-receipt.pdf", team.estimator)
        transitions.submit(bid, str(receipt.file_id), by=team.official)
        notice = _file(bid, "SAMPLE-shortlist-notice.pdf", team.estimator)
        phases.record_phase_outcome(bid, "Shortlisted", notice_file_id=str(notice.file_id),
                                    by=team.manager)  # fmt: skip
        made = phases.start_next_phase(bid, by=team.manager, detail="SAMPLE: invited to Phase 2")
        phase2 = made.version
        assert bid.versions.count() == 2 and phase2.pk != phase1.pk
        assert (phase2.seq, phase2.procurement_phase, phase2.price_required) == (2, "Phase2", True)
        phase1.refresh_from_db()
        assert phase1.status == BidStatus.SUBMITTED.value  # Phase 1 stays as submitted

        _package_row(bid, team, "P2-T-01", "SAMPLE Phase 2 technical volume", False)
        _package_row(bid, team, "P2-P-01", "SAMPLE Phase 2 price volume", True)
        rows = list(PackageItem.objects.filter(version=phase2))
        price = {r.volume for r in rows if r.is_price_item}
        technical = {r.volume for r in rows if not r.is_price_item}
        assert price == {"SAMPLE Phase 2 price volume"} and technical
        assert price.isdisjoint(technical)
        assert not PackageItem.objects.filter(version=phase1, is_price_item=True).exists()
        assert evaluation.evaluate(bid).status == BidStatus.HOLD.value  # Phase 2 not priced

        bid.refresh_from_db()
        _ai_sweep(team, bid)  # still disabled on Phase 2


# --- AT-E3: WT-3 commercial GMP, incomplete design --------------------------------------


def _amount(v: str) -> Tracked:
    return Tracked(Decimal(v), Marker.NONE, source_ref="SAMPLE GMP breakdown")


def _term(bid: Bid, team: Team, key: str, **kw: object) -> None:
    pricingterms.record_term(bid, "GMP", key, by=team.estimator, **kw)  # type: ignore[arg-type]


def _g4(bid: Bid) -> tuple[str, ...]:
    line = _gate(bid, pricingterms.GATE_ID)
    return () if line.outcome == Outcome.PASSED.value else line.reasons


def _held_by(bid: Bid, finding: str) -> None:
    assert any(finding in r for r in _g4(bid)), _g4(bid)
    assert any(h.startswith(pricingterms.GATE_ID) for h in _holds(bid))
    assert evaluation.evaluate(bid).status == BidStatus.HOLD.value


def test_at_e3_commercial_gmp_incomplete_design(team: Team) -> None:
    """AT-E3 (D5 WT-3): GMP = sum of five components; any Unknown component, unresolved
    scope without owner or allowance/exclusion, allowance total not equal to the GMP
    Allowances line, unstated contingency owner or missing design basis keeps HOLD."""
    bid = _bid(team, "SAMPLE-B48-E3", routing=WT3)
    assert bid.bid_type == BidType.COMMERCIAL.value
    components = {"gmp.cost_of_work": "6000", "gmp.general_conditions": "500",
                  "gmp.fee": "1500", "gmp.contingency": "300"}  # fmt: skip
    for key, value in components.items():
        _term(bid, team, key, value=_amount(value))
    _term(bid, team, "gmp.allowances", value=Tracked.known_zero("SAMPLE: no allowance carried"))
    _term(bid, team, "gmp.contingency_owner", text="Owner")
    _term(bid, team, "design_basis.drawing_set", text="SAMPLE set M-100 to M-140")
    _term(bid, team, "design_basis.revision", text="SAMPLE Rev 2")
    _term(bid, team, "design_basis.maturity", text="SAMPLE design development")
    # The one undesigned item gets a written exclusion with a named owner.
    scope.add_exclusion(bid, "EX-001", "SAMPLE process tie-ins not designed",
                        "SAMPLE: owner's request allows exclusions", "SAMPLE Estimator",
                        by=team.estimator)  # fmt: skip
    scope.add_unresolved(bid, "US-001", "SAMPLE process tie-ins", by=team.estimator,
                         treatment="Exclusion", owner="SAMPLE Estimator",
                         exclusion_id="EX-001")  # fmt: skip

    result, _findings = pricing.price_bid(pricingterms.context(bid))
    assert result.price.value == Decimal("8300")  # 6000 + 500 + 1500 + 0 + 300
    assert _g4(bid) == ()

    # Any Unknown component keeps HOLD (and the GMP itself is Unknown).
    _term(bid, team, "gmp.fee", value=Tracked.unknown("SAMPLE fee not set"))
    assert pricing.price_bid(pricingterms.context(bid))[0].price.marker is Marker.UNKNOWN
    _held_by(bid, "GMP component Fee Unknown")
    _term(bid, team, "gmp.fee", value=_amount("1500"))
    assert _g4(bid) == ()

    # Unresolved scope with no owner, or with no allowance or exclusion, keeps HOLD.
    scope.add_unresolved(bid, "US-002", "SAMPLE clean-room exhaust not designed",
                         by=team.estimator)  # fmt: skip
    _held_by(bid, "Unresolved scope US-002: no owner or treatment")
    scope.add_unresolved(bid, "US-002", "SAMPLE clean-room exhaust not designed",
                         by=team.estimator, owner="SAMPLE Estimator")  # fmt: skip
    _held_by(bid, "Unresolved scope US-002: no owner or treatment")
    scope.add_exclusion(bid, "EX-002", "SAMPLE clean-room exhaust",
                        "SAMPLE: owner's request allows exclusions", "SAMPLE Estimator",
                        by=team.estimator)  # fmt: skip
    scope.add_unresolved(bid, "US-002", "SAMPLE clean-room exhaust not designed",
                         by=team.estimator, treatment="Exclusion", owner="SAMPLE Estimator",
                         exclusion_id="EX-002")  # fmt: skip
    assert _g4(bid) == ()

    # The allowance total not equal to the GMP Allowances line keeps HOLD.
    _term(bid, team, "gmp.allowances", value=_amount("250"))
    _held_by(bid, "Allowance total not reconciled to GMP breakdown")
    scope.add_allowance(bid, "AL-001", "SAMPLE controls allowance", "SAMPLE basis: owner's RFP",
                        "SAMPLE Estimator", _amount("250"), by=team.estimator)  # fmt: skip
    # TODO(design): no service or grid sets an allowance's in_gmp (B54c), so a recorded
    # allowance is never counted in the GMP and a non-zero Allowances line stays unreconciled.
    _held_by(bid, "Allowance total not reconciled to GMP breakdown")
    _term(bid, team, "gmp.allowances", value=Tracked.known_zero("SAMPLE: no allowance carried"))
    assert _g4(bid) == ()

    # Contingency ownership not stated keeps HOLD.
    _term(bid, team, "gmp.contingency_owner", text="Unknown")
    _held_by(bid, "Contingency ownership not stated")
    _term(bid, team, "gmp.contingency_owner", text="Company")
    assert _g4(bid) == ()

    # A missing design basis keeps HOLD.
    _term(bid, team, "design_basis.drawing_set", text="Unknown")
    _held_by(bid, "design_basis.drawing_set")
    _term(bid, team, "design_basis.drawing_set", text="SAMPLE set M-100 to M-140")
    assert _g4(bid) == ()
    assert pricing.price_bid(pricingterms.context(bid))[0].price.value == Decimal("8300")
