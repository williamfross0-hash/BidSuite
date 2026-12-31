"""B59c2: G-11 copy-forward of the remaining version-scoped tables (design 4D.6 versioning
rule, 4D.5 G-11, 7.4c T10/T11, 7.4f, 7.4g, 7.5b). SAMPLE data only.

Done when: a new bid version holds a copy of every version-scoped table's rows with
provenance (one test per table group), the latest-version readers (G-6, G-7, G-12, AT-S6,
T11, ROM) give the same results on the new version as on the old, and AT-C11 still passes
(tests/test_b59c_new_version.py).
"""

from typing import Any

import pytest
from django.utils import timezone
from test_b18a_steps import Team
from test_b18a_steps import _bid as _plain_bid
from test_b19a_grids import _file
from test_b21a_markups import _priced_bid
from test_b21a_markups import team as team  # noqa: PLC0414
from test_b21b_risks import _risk
from test_b24_reconcile import ROUNDING, _approval, _bid_with_estimate, _line
from test_b25b_package_withdraw import _save as _save_t11
from test_b25b_package_withdraw import _verify as _verify_edition
from test_b50_cost_proposal import _check, _cost_bid, _elements, _money
from test_b54b_scope_terms import _t1 as _scope_t1
from test_b55b_plug import _bid as _plug_bid
from test_b55b_plug import _cutoff, _past, _plug_rom, _use
from test_b58a_regulatory import _baseline, _t1, _verify
from test_b58b_release_inputs import COMPLETE, _cmmc_check, _defense
from test_b59a_pricing_inputs import _cases, _payment, _record
from test_b59c_new_version import _rows

from app.estimating import (
    costproposal,
    evaluation,
    pricingterms,
    reconcile,
    regulatory,
    release,
    releaseterms,
    romestimate,
    romplug,
    scope,
    scopeterms,
    typedsnapshots,
)
from app.estimating.models import (
    Bid,
    BidformLine,
    BidVersion,
    CostElement,
    CostIndirectRate,
    CostProposal,
    PackageItem,
    PackageRevision,
    PricingTerm,
    Qualification,
    RegulationBaseline,
    RegulatoryCheck,
    ReleaseTerms,
    RomEstimate,
    RomLine,
    RomPlug,
    RomPlugApproval,
    ScopeAssignment,
    TradePackage,
)
from app.estimating.versioncopy import COPIES
from app.estimating.versions import new_version

pytestmark = pytest.mark.django_db


def _latest(bid: Bid) -> BidVersion:
    version = release.latest_version(bid)
    assert version is not None
    return version


def _new(bid: Bid, team: Team) -> tuple[BidVersion, BidVersion, dict[str, int]]:
    old = _latest(bid)
    made = new_version(bid, "BAFO", by=team.estimator, detail="SAMPLE BAFO request")
    assert _latest(bid) == made.version
    return old, made.version, made.copied


def _timed(model: Any, version: BidVersion, *skip: str) -> list[dict[str, object]]:
    """_rows in creation order (new uuid keys do not keep the old order)."""
    leave = {"version_id", "updated_by_id", "updated_at", *skip}
    found = model.objects.filter(version=version).order_by("created_at")
    return [{k: v for k, v in vars(r).items() if k[0] != "_" and k not in leave} for r in found]


def _children(model: Any, version: BidVersion) -> list[dict[str, object]]:
    """Cost-proposal child rows (keyed by their own uuid and the proposal)."""
    leave = {"line_id", "rate_id", "proposal_id", "updated_by_id", "updated_at"}
    found = model.objects.filter(proposal__version=version).order_by("created_at")
    return [{k: v for k, v in vars(r).items() if k[0] != "_" and k not in leave} for r in found]


def _gate(bid: Bid, gate_id: str) -> tuple[str, tuple[str, ...]]:
    line = {g.check_id: g for g in evaluation.evaluate(Bid.objects.get(pk=bid.pk)).gates}[gate_id]
    return str(line.outcome), tuple(line.reasons)


def _provenance(model: Any, old: BidVersion, new: BidVersion, by: Team) -> None:
    for a, b in zip(
        model.objects.filter(version=old).order_by("created_at"),
        model.objects.filter(version=new).order_by("created_at"),
        strict=True,
    ):
        assert (b.created_by_id, b.created_at) == (a.created_by_id, a.created_at)
        assert b.updated_by == by.estimator


def test_b59c2_copiers_registered_after_b59c1() -> None:
    from app.estimating.versions import COPIERS

    names = list(COPIERS)
    # BS-112: the takeoff quantities catch up last, once the pricing rows are copied
    assert names[-len(COPIES) - 1 :] == [*(name for name, _fn in COPIES), "takeoff_quantity"]
    assert names.index("pricing_terms") < names.index(COPIES[0][0])  # JOC term remapped


def test_b59c2_regulatory_checks_follow_their_baseline(team: Team) -> None:
    """G-6 and the JOC book-edition input (G-4) read the same on the new version: baselines
    and checks get new IDs, each check points at the copied baseline and stays verified."""
    bid = _priced_bid(team, "SAMPLE-B59C2-REG")
    _payment(bid, "JOC")
    _record(bid, team, "JOC", _cases(team)["JOC"][1](bid))  # verified JOC check + baseline
    _baseline(bid, team, source_ref="SAMPLE amendment 0001 section I")  # newer baseline
    joc = RegulatoryCheck.objects.get(bid=bid, subject_type="FormEdition")
    _verify(joc, team, verified_value=_cases_edition(bid))  # re-verified on the new baseline
    pending = regulatory.add_check(bid, "Clause", "SAMPLE 52.000-9", by=team.lead)
    _t1(bid, team, "R-REG-1", "SAMPLE section H")
    RegulatoryCheck.objects.create(
        bid=bid, version=_latest(bid), subject_type=typedsnapshots.SIZE_STANDARD,
        citation="SAMPLE NAICS 000000", verified_value="SAMPLE 100 employees",
        created_by=team.lead,
    )  # fmt: skip
    before = (_gate(bid, regulatory.GATE_ID), pricingterms.problems(bid))
    states = {c.citation: regulatory.state(c) for c in RegulatoryCheck.objects.filter(bid=bid)}
    size = typedsnapshots.bid_size_standard(bid)
    assert before[0][0] != "Passed" and before[1] == []

    old, new, copied = _new(bid, team)

    assert copied["regulatory_check"] == 2 + 3
    skip = ("baseline_id", "check_id")
    for model in (RegulationBaseline, RegulatoryCheck):
        assert _timed(model, new, *skip) == _timed(model, old, *skip)
    _provenance(RegulationBaseline, old, new, team)
    _provenance(RegulatoryCheck, old, new, team)
    current = regulatory.current_baseline(bid)
    assert current is not None and current.version == new
    assert current.source_ref == "SAMPLE amendment 0001 section I"
    copied_joc = RegulatoryCheck.objects.get(version=new, subject_type="FormEdition")
    assert copied_joc.baseline == current and copied_joc.check_id != joc.check_id
    assert {c.citation: regulatory.state(c) for c in RegulatoryCheck.objects.filter(version=new)} \
        == states  # fmt: skip
    still = RegulatoryCheck.objects.get(version=new, citation=pending.citation)
    assert regulatory.state(still)[0] is not regulatory.state(copied_joc)[0]  # Not verified
    term = PricingTerm.objects.get(version=new, field_key="joc.book_edition_check")
    assert term.text_value == str(copied_joc.check_id)
    assert (_gate(bid, regulatory.GATE_ID), pricingterms.problems(bid)) == before
    found = typedsnapshots.bid_size_standard(bid)
    assert size is not None and found is not None and found.version == new
    assert found.verified_value == size.verified_value


def _cases_edition(bid: Bid) -> str:
    return PricingTerm.objects.get(version=_latest(bid), field_key="joc.book_edition").text_value


def test_b59c2_release_terms_keep_gate_g7(team: Team) -> None:
    bid = _defense(team, "SAMPLE-B59C2-REL")
    _cmmc_check(bid, team)
    releaseterms.record_terms(bid, by=team.estimator, **COMPLETE)
    before = _gate(bid, releaseterms.GATE_ID)
    old, new, copied = _new(bid, team)
    assert copied["release_terms"] == 1
    assert _rows(ReleaseTerms, new) == _rows(ReleaseTerms, old) != []
    _provenance(ReleaseTerms, old, new, team)
    assert _gate(bid, releaseterms.GATE_ID) == before == ("Passed", ())


def test_b59c2_t10_lines_keep_ats6_and_lose_approvals(team: Team) -> None:
    """AT-S6 gives the same result on a zero-difference line; an approved difference keeps
    its explanation text but needs the Pricing Approver again (approvals are not copied)."""
    bid = _bid_with_estimate(team, "SAMPLE-B59C2-T10")
    reconcile.save_line(bid, "0001", _line(), by=team.estimator)
    assert reconcile.reconcile(bid).failures == []
    old, new, copied = _new(bid, team)
    assert copied["bidform_line"] == 1
    assert _rows(BidformLine, new) == _rows(BidformLine, old)
    _provenance(BidformLine, old, new, team)
    assert reconcile.reconcile(bid).failures == []

    other = _bid_with_estimate(team, "SAMPLE-B59C2-T10B")
    _risk(other, team, "R-QTY-1", description="SAMPLE owner 7 EA vs takeoff 3 EA")
    reconcile.save_line(other, "0001", _line("7", qty_variance_risk_id="R-QTY-1"),
                        by=team.estimator)  # fmt: skip
    reconcile.approve_difference(other.bid_id, "0001", ROUNDING, "SAMPLE buyer rounds",
                                 _approval(team.pricing))  # fmt: skip
    assert reconcile.reconcile(other).failures == []
    old, new, _copied = _new(other, team)
    skip = ("explanation_approval_id", "difference_category")
    assert _rows(BidformLine, new, *skip) == _rows(BidformLine, old, *skip)
    line = BidformLine.objects.get(version=new, bid_line="0001")
    assert line.explanation == "SAMPLE buyer rounds"
    assert line.explanation_approval_id is None and line.difference_category is None
    assert reconcile.reconcile(other).failures == [
        "Line 0001: difference 0.0100 has no allowed category"
    ]
    reconcile.approve_difference(other.bid_id, "0001", ROUNDING, "SAMPLE buyer rounds",
                                 _approval(team.pricing))  # fmt: skip
    assert reconcile.reconcile(other).failures == []


def test_b59c2_t11_rows_keep_form_edition_check(team: Team) -> None:
    bid = _plain_bid(team, "SAMPLE-B59C2-T11")
    row = {"pkg_item_id": "PI-1", "item": "SAMPLE bid form", "prepared_by": team.lead.pk,
           "form_edition_required": "SAMPLE-ED-1", "form_edition_used": "SAMPLE-ED-1",
           "signature_required": "Y",
           "signer": team.official.pk}  # fmt: skip
    _save_t11(bid, team.estimator, {**row, "checked_by": team.estimator.pk})
    _verify_edition(bid, "PI-1", "SAMPLE-ED-1", team.lead)
    before = release.edition_problems(bid)
    assert before == []
    old, new, copied = _new(bid, team)
    assert copied["package_item"] == 1
    assert _rows(PackageItem, new) == _rows(PackageItem, old)
    _provenance(PackageItem, old, new, team)
    assert release.edition_problems(bid) == before
    edition = PackageItem.objects.get(version=new, pkg_item_id="PI-1")
    assert edition.checked_by == team.estimator  # a check, not an approval: kept


def test_b59c2_scope_tables_keep_gate_g12(team: Team, monkeypatch: pytest.MonkeyPatch) -> None:
    from test_b54c_scope_grids import _scope_bid

    bid = _scope_bid(team, "SAMPLE-B59C2-SC", monkeypatch)
    scopeterms.add_qualification(bid, "Q-001", "Assumption", "SAMPLE working hours 7-3",
                                 by=team.estimator)  # fmt: skip
    _scope_t1(bid, team.estimator, "R-002", "SAMPLE other obligation")
    package = TradePackage.objects.get(bid=bid, package_id="PK-SUB")
    package.make_or_buy_approval_id = "SAMPLE-APPROVAL-1"
    package.save()
    before = (scope.problems(bid), scopeterms.revision_flags(bid))
    old, new, copied = _new(bid, team)
    tables = (TradePackage, ScopeAssignment, Qualification, PackageRevision)
    assert copied["scope"] == sum(m.objects.filter(version=old).count() for m in tables)
    skip = ("make_or_buy_approval_id",)
    assert _rows(TradePackage, new, *skip) == _rows(TradePackage, old, *skip)
    for model in tables[1:]:
        assert _rows(model, new) == _rows(model, old) != []
        _provenance(model, old, new, team)
    copied_package = TradePackage.objects.get(version=new, package_id="PK-SUB")
    assert copied_package.make_or_buy_approval_id is None
    assert scopeterms.current_revision(copied_package) is not None
    assert (scope.problems(bid), scopeterms.revision_flags(bid)) == before


def test_b59c2_rom_and_plug_need_new_approvals(team: Team) -> None:
    """ROM rows and the plug record are copied; the plug's approvals are not, so the copied
    Plug ROM is Draft again and G-13 holds until the Pricing Approver approves again."""
    bid = _plug_bid(team, "SAMPLE-B59C2-ROM")
    _cutoff(bid, team, _past())
    plug = _use(_plug_rom(bid, team, "5000", "6000"), team)
    evidence = _file(bid, "SAMPLE plug approval.pdf", team.pricing)
    romplug.approve(plug, by=team.pricing, file_id=str(evidence.pk))
    rom = RomEstimate.objects.get(bid=bid, rom_id=plug.rom_id)
    assert rom.status == "Accepted" and rom.approval_id and romplug.problems(bid) == []
    stale = romestimate.stale_reasons(rom)

    old, new, copied = _new(bid, team)
    assert copied["rom_estimate"] == 1 + RomLine.objects.filter(version=old).count() + 1
    skip = ("status", "approval_id")
    assert _rows(RomEstimate, new, *skip) == _rows(RomEstimate, old, *skip)
    assert _rows(RomLine, new) == _rows(RomLine, old) != []
    assert _rows(RomPlug, new) == _rows(RomPlug, old)
    _provenance(RomLine, old, new, team)
    copied_rom = RomEstimate.objects.get(version=new, rom_id=plug.rom_id)
    assert (copied_rom.status, copied_rom.approval_id) == ("Draft", None)
    assert romestimate.stale_reasons(copied_rom) == stale
    assert not RomPlugApproval.objects.filter(version=new).exists()
    assert romplug.problems(bid) == [
        f"plug {plug.rom_id}: no Pricing Approver approval record for its current figures"
    ]
    again = RomPlug.objects.get(version=new, rom_id=plug.rom_id)
    romplug.approve(again, by=team.pricing, file_id=str(evidence.pk))
    assert romplug.problems(bid) == []
    assert RomEstimate.objects.get(version=new, rom_id=plug.rom_id).status == "Accepted"


def test_b59c2_cost_proposal_keeps_inputs_not_certificate(team: Team) -> None:
    bid = _cost_bid(team, "SAMPLE-B59C2-CP")
    _elements(bid, team, rate=_money("0.15", "SAMPLE forward-pricing basis"))
    check = _check(bid, team, "Yes")
    costproposal.decide_data_requirement(bid, "Certified", str(check.check_id), by=team.lead)
    costproposal.record_data_currency_date(bid, timezone.localdate(), by=team.lead)
    evidence = _file(bid, "SAMPLE certificate.pdf", team.official)
    costproposal.record_certificate(bid, str(evidence.pk), by=team.official)
    inputs = costproposal.input_problems(bid)
    assert inputs == [] and "Certificate" not in " ".join(costproposal.gate(bid).reasons)

    old, new, copied = _new(bid, team)
    count = 1 + CostElement.objects.filter(proposal__version=old).count() + 1
    assert copied["cost_proposal"] == count
    proposal = CostProposal.objects.get(version=new)
    assert proposal.data_check is not None and proposal.data_check.version == new
    assert proposal.data_check.citation == check.citation
    assert (proposal.data_requirement, proposal.data_currency_date) == (
        "Certified", timezone.localdate()
    )  # fmt: skip
    for model in (CostElement, CostIndirectRate):
        assert _children(model, new) == _children(model, old) != []
    assert costproposal.input_problems(bid) == inputs
    assert (
        "Certificate of current cost or pricing data not recorded" in costproposal.gate(bid).reasons
    )
