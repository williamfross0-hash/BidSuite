"""B59c1: gate G-11, a new bid version with copy-forward (design 4D.5 G-11, 4D.6
versioning rule, 7.4 bid_version). SAMPLE data only.

Done when: test_at_c11_new_bid_version passes.
"""

from collections.abc import Iterator

import pytest
from django.db import models
from test_b18a_steps import Team, _accept, _active, _bid, _ok, _through
from test_b21a_markups import _priced_bid
from test_b21a_markups import team as team  # noqa: PLC0414
from test_b59a_pricing_inputs import _payment, _record
from test_b59b_wage_decisions import _decision

from app.estimating import (
    acceptance,
    capture,
    evaluation,
    pricingterms,
    reconcile,
    release,
    scope,
    steps,
    versions,
)
from app.estimating import wagedecisions as wd
from app.estimating.models import (
    Bid,
    BidCaptureValue,
    BidRate,
    BidStep,
    BidThresholdTier,
    BidVersion,
    PricingTerm,
    ReleaseCheck,
    StepApproval,
    StepState,
    WageDecision,
    WageRate,
)
from app.estimating.versions import VersionRefused, new_version

LUMP = "Lump sum / FFP"
INPUTS: list[tuple[str, dict[str, object]]] = [
    ("escalation.bearer", {"text": "Owner"}),
    ("escalation.basis", {"text": "SAMPLE clause H.7 escalation basis", "source_ref": "SAMPLE"}),
]


@pytest.fixture
def stand_ins(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Walk steps 0–7: scope-map probe, no AT-S6 (no T10 lines), no G-12 (no scope
    assignment); G-4 stays registered, so step 6 and 7 need the pricing inputs."""
    monkeypatch.setitem(steps.OUTPUT_PROBES, "scope_map", lambda bid: True)
    acceptance.unregister(reconcile.TEST_ID)
    acceptance.register_guard(6, scope.GATE_ID, None)
    yield
    acceptance.register_guard(6, scope.GATE_ID, scope.problems)
    reconcile.load()


def _approve_price(team: Team, bid: Bid) -> bool:
    assert _accept(team, bid, 6).ok
    steps.start_step(bid.bid_id, 7, by=str(team.estimator.pk))
    steps.record_review(bid.bid_id, _ok(team.reviewer, "Second Reviewer"))
    return steps.approve_price(bid.bid_id, _ok(team.pricing, "Pricing Approver")).ok


def _rows(model: type[models.Model], version: BidVersion, *skip: str) -> list[dict[str, object]]:
    leave = {"version_id", "updated_by_id", "updated_at", *skip}
    return [
        {k: v for k, v in vars(r).items() if not k.startswith("_") and k not in leave}
        for r in model._default_manager.filter(version=version).order_by("pk")
    ]


@pytest.mark.django_db
def test_at_c11_new_bid_version(team: Team, stand_ins: None) -> None:
    """AT-C11: a new version inherits pricing inputs but requires a new price approval."""
    bid = _priced_bid(team, "SAMPLE-B59C-C11")
    _payment(bid, LUMP)
    _record(bid, team, LUMP, INPUTS)
    _through(team, bid, 5)
    assert _approve_price(team, bid)
    old = release.latest_version(bid)
    assert old is not None
    priced = _active(bid, 7)

    made = new_version(bid, "BAFO", by=team.estimator, detail="SAMPLE BAFO request")
    new = made.version
    assert (new.seq, new.parent_version_id, new.reason) == (2, old.pk, "BAFO")
    assert new.price_approval_id == "" and new.status == "HOLD"
    # Pricing inputs are inherited with their source (no G-4 reason on the new version).
    assert _rows(PricingTerm, new) == _rows(PricingTerm, old)
    assert sorted(t.text_value for t in pricingterms.terms(bid, LUMP)) == [
        "Owner",
        "SAMPLE clause H.7 escalation basis",
    ]
    assert pricingterms.problems(bid) == []
    # Approvals are not copied: the price approval is cleared (kept, never deleted) and
    # steps 6 and 7 are reopened.
    assert _active(bid, 7) == []
    for a in StepApproval.objects.filter(pk__in=[p.pk for p in priced]):
        assert a.cleared_at is not None and a.cleared_by_change == made.change
    states = dict(BidStep.objects.filter(bid=bid).values_list("step_id", "state"))
    assert states[6] == states[7] == StepState.REOPENED
    assert "New bid version 2 (BAFO)" in made.change.detail
    # The new version needs (and can get) a new price approval.
    assert _approve_price(team, bid)
    assert len(_active(bid, 7)) == len(priced)


@pytest.mark.django_db
def test_b59c_capture_values_tiers_and_rates_keep_provenance(team: Team) -> None:
    bid = _bid(team, "SAMPLE-B59C-PROV")
    old = release.latest_version(bid)
    assert old is not None
    row = BidCaptureValue.objects.filter(version=old).order_by("field").first()
    assert row is not None
    row.approval_id = "SAMPLE-APPROVAL-1"
    row.save()
    before = capture.resolve(bid, "company_defaults")
    made = new_version(bid, "NegotiatedRevision", by=team.estimator, detail="SAMPLE revision")
    new = made.version
    skip = ("approval_id",)
    assert _rows(BidCaptureValue, new, *skip) == _rows(BidCaptureValue, old, *skip)
    assert _rows(BidThresholdTier, new) == _rows(BidThresholdTier, old)
    assert _rows(BidRate, new) == _rows(BidRate, old) != []
    copied = BidCaptureValue.objects.get(version=new, field=row.field)
    assert copied.approval_id == "" and copied.provenance == row.provenance
    assert copied.created_by_id == row.created_by_id and copied.updated_by == team.estimator
    found = capture.resolve(bid, "company_defaults")
    assert (found.value, found.provenance, found.source_ref, found.as_of, found.level) == (
        before.value,
        before.provenance,
        before.source_ref,
        before.as_of,
        before.level,
    )
    counts = made.copied
    assert counts["bid_capture_value"] == BidCaptureValue.objects.filter(version=old).count()
    assert counts["bid_rate"] == BidRate.objects.filter(version=old).count()
    # The old version's rows are untouched.
    assert BidCaptureValue.objects.get(version=old, field=row.field).approval_id


@pytest.mark.django_db
def test_b59c_wage_decisions_arrive_proposed(team: Team) -> None:
    """The Contracts Lead determination is an approval: a copied Governing decision is
    Proposed, G-5 holds until the lead determines it again; rates and the chain follow."""
    bid = _bid(team, "SAMPLE-B59C-WAGE")
    first = _decision(bid, team)
    second = wd.receive_modification(first, by=team.estimator, modification_no="1")
    held = wd.problems(bid)
    new = new_version(bid, "NegotiatedRevision", by=team.estimator, detail="SAMPLE").version
    copies = {wd.label(d): d for d in WageDecision.objects.filter(version=new)}
    assert set(copies) == {wd.label(first), wd.label(second)}
    a, b = copies[wd.label(first)], copies[wd.label(second)]
    assert (a.status, a.governs_id) == ("Proposed", None)
    assert b.status == "Proposed" and b.supersedes_id == a.wd_id
    assert a.checked_by_id == first.checked_by_id and a.wd_id != first.wd_id
    assert [r.classification for r in WageRate.objects.filter(decision=a)] == [
        r.classification for r in WageRate.objects.filter(decision=first)
    ]
    first.refresh_from_db()
    assert first.status == "Governing" and first.governs_id is not None
    assert {d.wd_id for d in wd.decisions(bid)} == {a.wd_id, b.wd_id}
    assert len(wd.problems(bid)) > len(held)  # Mod 0 is no longer governing either


@pytest.mark.django_db
def test_b59c_release_reseed_hooks_gate_and_refusals(team: Team) -> None:
    bid = _bid(team, "SAMPLE-B59C-REFUSE")
    old = release.latest_version(bid)
    assert old is not None
    row = ReleaseCheck.objects.get(version=old, check_id="01")
    row.result = "Fail"
    row.save()
    calls: list[tuple[int, int]] = []

    def sample(o: BidVersion, n: BidVersion, by: object) -> int:
        calls.append((o.seq, n.seq))
        return 0

    for who, reason, detail, words in (
        (team.outsider, "BAFO", "SAMPLE", "only the bid team"),
        (team.estimator, "Initial", "SAMPLE", "other than Initial"),
        (team.estimator, "SAMPLE reason", "SAMPLE", "other than Initial"),
        (team.estimator, "BAFO", "  ", "describe why"),
    ):
        with pytest.raises(VersionRefused, match=words):
            new_version(bid, reason, by=who, detail=detail)
    assert bid.versions.count() == 1
    versions.register_copy("sample", sample)
    try:
        made = new_version(bid, "BAFO", by=team.estimator, detail="SAMPLE BAFO")
    finally:
        versions.register_copy("sample", None)
    assert calls == [(1, 2)] and made.copied["sample"] == 0
    seeded = ReleaseCheck.objects.filter(version=made.version)
    assert seeded.count() == len(release.CHECK_IDS)
    assert seeded.get(check_id="01").result == ""
    assert [r.check_id for r in release.rows(bid)] == list(release.CHECK_IDS)
    third = new_version(bid, "PostClosingCorrection", by=team.estimator, detail="SAMPLE")
    assert third.version.seq == 3 and third.version.parent_version == made.version
    gates = {g.check_id: g for g in evaluation.evaluate(bid).gates}
    assert gates["G-11"].outcome != evaluation.NOT_BUILT
    assert "sample" not in versions.COPIERS
