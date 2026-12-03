"""B57c: the Missing Inputs panel and the late-addendum escalation (design 4D.2 5, 7.3,
AT-E13). SAMPLE data only."""

from collections.abc import Iterator
from datetime import timedelta

import pytest
from django.urls import reverse
from django.utils import timezone
from test_b18a_steps import Team, _accept, _active, _bid, _ok, _price_approved, no_g4_guard
from test_b55c2_plug_dialog import _signed

from app.estimating import acceptance, latechange, reconcile, steps
from app.estimating.latechange import DecisionRefused
from app.estimating.missing import missing_inputs
from app.estimating.models import Bid, BidCaptureValue, ChangeTrigger, LateChangeDecision
from app.rules.contracts import Marker

pytestmark = pytest.mark.django_db

REWORK = "Rework and re-approve"
CL = "Contracts Lead"
ROWS = ("T5 MP-EST-0001", "T1 R-001")


@pytest.fixture(autouse=True)
def step6_stand_in() -> Iterator[None]:
    """As B18a: walk step 6 without T10 lines (AT-S6 Not built yet stand-in)."""
    acceptance.unregister(reconcile.TEST_ID)
    with no_g4_guard():  # B59a: the SAMPLE bid has no Q4 payment type
        yield
    reconcile.load()


@pytest.fixture
def team() -> Team:
    return Team()


@pytest.fixture
def scope_map(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setitem(steps.OUTPUT_PROBES, "scope_map", lambda bid: True)
    yield


def _due_in(team: Team, bid_no: str, hours: int) -> Bid:
    return _bid(team, bid_no, due_utc=timezone.now() + timedelta(hours=hours))


def _addendum(team: Team, bid: Bid, detail: str, rows: tuple[str, ...] = ROWS) -> None:
    steps.record_change(
        bid.bid_id, ChangeTrigger.ADDENDUM, by=str(team.estimator.pk), detail=detail, rows=rows
    )


def test_at_e13_late_addendum_escalation(team: Team, scope_map: None) -> None:
    bid = _due_in(team, "SAMPLE-B57C-E13", 24)  # deadline inside the 72-hour window
    _price_approved(team, bid)
    assert latechange.review_scope(bid).changes == 0

    _addendum(team, bid, "SAMPLE SF 30 A0002")
    decision = LateChangeDecision.objects.get(bid=bid)
    assert decision.choice == "" and decision.window_hours == "72"
    assert decision.change.steps_reopened == [2, 3, 4, 5, 6]  # the 7.3 rework still happens
    assert _active(bid, 7) == []  # the Pricing Approver re-approves the price
    assert list(latechange.open_decisions(bid)) == [decision]

    scope = latechange.review_scope(bid)  # the re-review covers only the reopened rows
    assert not scope.full and scope.rows == ROWS

    with pytest.raises(DecisionRefused, match="only the Bid Manager"):
        latechange.decide(decision, REWORK, by=team.estimator)
    with pytest.raises(DecisionRefused, match="choose one of"):
        latechange.decide(decision, "SAMPLE other", by=team.manager)
    latechange.decide(decision, REWORK, by=team.manager, note="SAMPLE rework today")
    assert decision.choice == REWORK and decision.chosen_by == team.manager
    assert decision.chosen_at is not None  # the decision records who chose
    with pytest.raises(DecisionRefused, match="already decided"):
        latechange.decide(decision, "No-bid or withdraw", by=team.manager)
    assert not latechange.open_decisions(bid).exists()

    # The second review is recorded again: the next one starts from nothing reopened.
    for number in range(2, 7):
        assert _accept(team, bid, number).ok
    steps.start_step(bid.bid_id, 7, by=str(team.estimator.pk))
    steps.record_review(bid.bid_id, _ok(team.reviewer, "Second Reviewer"))
    assert latechange.review_scope(bid).changes == 0
    _addendum(team, bid, "SAMPLE SF 30 A0003", rows=())  # no rows listed: a full review
    assert latechange.review_scope(bid).full


def test_b57c_addendum_outside_the_window_or_unknown_window(team: Team) -> None:
    early = _due_in(team, "SAMPLE-B57C-EARLY", 24 * 30)
    _addendum(team, early, "SAMPLE addendum 1")
    assert not LateChangeDecision.objects.filter(bid=early).exists()
    steps.record_change(early.bid_id, ChangeTrigger.LATE_QUOTE, by=str(team.estimator.pk),
                        detail="SAMPLE late quote")  # fmt: skip
    assert not LateChangeDecision.objects.filter(bid=early).exists()  # addenda only

    unknown = _due_in(team, "SAMPLE-B57C-UNKNOWN", 24 * 30)
    row = BidCaptureValue.objects.get(bid=unknown, field_id=latechange.WINDOW_KEY)
    row.value_json = {**row.value_json, "value": None, "marker": Marker.UNKNOWN.value}
    row.marker = Marker.UNKNOWN.value
    row.save()
    _addendum(team, unknown, "SAMPLE addendum 2")
    decision = LateChangeDecision.objects.get(bid=unknown)  # Unknown is never "not late"
    assert decision.window_hours == "" and decision.window_marker == "Unknown"


def test_b57c_missing_inputs_panel_and_decision_page(team: Team) -> None:
    bid = _due_in(team, "SAMPLE-B57C-PANEL", 24)
    entries = missing_inputs(bid)
    first = entries[0]  # blocks the current (0) or next (1) step: the unconfirmed bid type
    assert (first.field_key, first.marker, first.owner) == ("bid_type", "Not verified", CL)
    assert first.blocks_now and first.step == 1 and first.cite
    keys = [e.field_key for e in entries]
    assert {"host_country", "responsiveness_criteria"} <= set(keys)
    responsiveness = next(e for e in entries if e.field_key == "responsiveness_criteria")
    assert responsiveness.marker == "Unknown" and responsiveness.step == 8
    assert responsiveness.effect == "Blocks a later step" and responsiveness.due is None
    assert "procurement_phase" not in keys  # known values are not listed

    _addendum(team, bid, "SAMPLE SF 30 A0004")
    decision = LateChangeDecision.objects.get(bid=bid)
    estimator = _signed(team.estimator)
    page = estimator.get(reverse("bid_page", args=[bid.bid_id])).content.decode()
    panel = page.split('id="missing-inputs"', 1)[1].split("</section>", 1)[0]
    assert "Bid type" in panel and "Contracts Lead" in panel and "Responsiveness criteria" in panel
    assert "Waiting for the Bid Manager" in page.split('id="late-decisions"', 1)[1]

    url = reverse("bid_late_change", args=[bid.bid_id, decision.change_id])
    shown = estimator.get(url).content.decode()
    assert "<fieldset disabled>" in shown and "Only the Bid Manager" in shown
    assert estimator.post(url, {"choice": REWORK}).status_code == 400

    manager = _signed(team.manager)
    assert "<fieldset>" in manager.get(url).content.decode()
    done = manager.post(url, {"choice": "Ask the buyer for an extension", "note": "SAMPLE"})
    assert done.status_code == 200 and "RFI log (T8)" in done.content.decode()
    decision.refresh_from_db()
    assert decision.choice == "Ask the buyer for an extension"
    assert decision.chosen_by == team.manager
