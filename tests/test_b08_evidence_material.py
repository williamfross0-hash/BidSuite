"""B08: evidence classes (5.2), Conditional flag (5.3), material test (5.4). SAMPLE only."""

from decimal import Decimal

import pytest

from app.rules.evidence import ConditionalFlag, EvidenceClass, EvidenceTag, accept, ai_output
from app.rules.material import MaterialFactor, MaterialResult, is_material
from app.rules.tracked import Marker, NotApplicableFactor, Tracked


def test_evidence_classes_match_5_2() -> None:
    assert [c.value for c in EvidenceClass] == [
        "VerifiedSource",
        "Calculation",
        "Judgment",
        "OpenItem",
        "NotVerified",
    ]


def test_judgment_requires_basis_owner_approver() -> None:
    EvidenceTag(EvidenceClass.JUDGMENT, basis="SAMPLE basis", owner="sample-a", approver="sample-b")
    for missing in ("basis", "owner", "approver"):
        fields = {
            "basis": "SAMPLE basis",
            "owner": "sample-a",
            "approver": "sample-b",
            missing: " ",
        }
        with pytest.raises(ValueError, match=missing):
            EvidenceTag(EvidenceClass.JUDGMENT, **fields)


def test_ai_output_enters_not_verified_and_needs_person_and_source() -> None:
    tag = ai_output("SAMPLE spec p.3")
    assert tag.evidence_class is EvidenceClass.NOT_VERIFIED
    done = accept(tag, person="sample-est", cited_source="SAMPLE spec p.3")
    assert done.evidence_class is EvidenceClass.VERIFIED_SOURCE and done.accepted_by == "sample-est"
    with pytest.raises(ValueError):
        accept(tag, person="", cited_source="SAMPLE spec p.3")
    with pytest.raises(ValueError):
        accept(tag, person="sample-est", cited_source=" ")
    with pytest.raises(ValueError):
        accept(done, person="sample-est", cited_source="SAMPLE spec p.3")
    with pytest.raises(ValueError):
        accept(tag, person="sample-est", cited_source="x", as_class=EvidenceClass.NOT_VERIFIED)
    with pytest.raises(ValueError):  # accepted as Judgment still needs its three fields
        accept(tag, person="sample-est", cited_source="x", as_class=EvidenceClass.JUDGMENT)


def test_conditional_flag_lists_missing_evidence() -> None:
    assert ConditionalFlag(("SAMPLE bond letter",)).missing_evidence == ("SAMPLE bond letter",)
    with pytest.raises(ValueError):
        ConditionalFlag(())
    with pytest.raises(ValueError):
        ConditionalFlag(("",))


def t(v: str) -> Tracked:
    return Tracked(Decimal(v), Marker.NONE, source_ref="SAMPLE")


ZERO = Tracked.known_zero("SAMPLE no impact")
COST_TH, SCHED_TH = t("1000"), t("5")


def m(
    factors: list[MaterialFactor],
    cost: Tracked = ZERO,
    sched: Tracked = ZERO,
    cost_th: Tracked | None = COST_TH,
    sched_th: Tracked | None = SCHED_TH,
    post_award: bool = False,
) -> MaterialResult:
    return is_material(
        factors,
        cost_impact=cost,
        schedule_impact=sched,
        cost_threshold=cost_th,
        schedule_threshold=sched_th,
        post_award=post_award,
    )


def test_material_factors_make_an_item_material() -> None:
    assert m([MaterialFactor.ELIGIBILITY]).material is True
    # a factor is material even with no threshold set
    r = m([MaterialFactor.BID_SECURITY], cost_th=None, sched_th=None)
    assert r.material is True and r.threshold_needed == ("cost", "schedule")
    assert m([]).material is False


def test_beyond_threshold_is_strictly_greater() -> None:
    assert m([], cost=t("1000")).material is False
    assert m([], cost=t("1000.0001")).material is True
    assert m([], sched=t("5")).material is False
    assert m([], sched=t("6")).material is True


def test_no_threshold_or_unknown_impact_is_unknown_never_not_material() -> None:
    r = m([], cost_th=None)
    assert r.material is None and r.threshold_needed == ("cost",)
    r = m([], cost_th=Tracked.unknown("SAMPLE not set"))
    assert r.material is None and r.threshold_needed == ("cost",)
    r = m([], cost=Tracked.unknown("SAMPLE unpriced"))
    assert r.material is None and r.threshold_needed == ()
    # Unknown cost but a schedule beyond the threshold: material
    assert m([], cost=Tracked.unknown("SAMPLE"), sched=t("9")).material is True


def test_not_applicable_cannot_be_compared() -> None:
    na = Tracked.not_applicable("SAMPLE")
    with pytest.raises(NotApplicableFactor):
        m([], cost=na)
    with pytest.raises(NotApplicableFactor):
        m([], cost_th=na)


def test_post_award_contract_compliance_replaces_responsiveness_and_bid_security() -> None:
    for f in (MaterialFactor.RESPONSIVENESS, MaterialFactor.BID_SECURITY):
        assert m([f]).material is True
        with pytest.raises(ValueError):
            m([f], post_award=True)
    with pytest.raises(ValueError):
        m([MaterialFactor.CONTRACT_COMPLIANCE])
    assert m([MaterialFactor.CONTRACT_COMPLIANCE], post_award=True).material is True
