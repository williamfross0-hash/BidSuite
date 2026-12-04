"""B60b: activity schedule and T6 Per-Duration lines, release check 17 (AT-R4), and the
5.6 ethics guards (design 7.4e, 5.6). SAMPLE data only.

Done when: test_at_r3_per_duration_markup, test_at_r4_independent_price,
test_b60b_no_feature_shares_a_suppliers_price, test_b60b_competitor_names_flagged and
test_b60b_possible_conflict_routed_to_ethics_reviewer pass.
"""

from decimal import Decimal
from typing import Any

import pytest
from django.db import IntegrityError, transaction
from django.test import Client
from django.urls import reverse
from test_b11a_signin import _account
from test_b18a_steps import Team, _bid
from test_b19a_grids import _file
from test_b21a_markups import _priced_bid, _row, _save
from test_b21a_markups import team as team  # noqa: PLC0414
from test_b22_quotes import _adjust, _quote
from test_b25b_package_withdraw import _outcome

from app.core.access import grant_designation
from app.core.contracts import Designation
from app.core.models import User
from app.estimating import ethics, evaluation, grids, markups, quotes, release, schedule
from app.estimating.acceptance import Outcome
from app.estimating.bidrecords import RecordRefused
from app.estimating.models import (
    Activity,
    BidAction,
    Markup,
    QuoteConflict,
    QuoteLevel,
    ReleaseCheck,
)
from app.estimating.versions import new_version
from app.rules.contracts import Marker
from app.rules.tracked import Tracked

pytestmark = pytest.mark.django_db


def _n(v: str) -> Tracked:
    return Tracked(Decimal(v), Marker.NONE, "SAMPLE")


def _t(row: Any, name: str) -> Tracked:
    value: Tracked = getattr(row, name)
    return value


def _activity(bid: Any, team: Team, activity_id: str, qty: str, crew: str, **kw: Any) -> Activity:
    values: dict[str, Any] = {
        "quantity": _n(qty),
        "prod_rate": _n("2"),
        "crew_size": _n(crew),
        "hours_per_day": _n("10"),
        "start_offset": _n("0"),
    } | kw
    return schedule.save_activity(bid, activity_id, by=team.estimator, **values)


def _markup(bid: Any, markup_id: str) -> Markup:
    return Markup.objects.get(bid=bid, markup_id=markup_id)


def test_at_r3_per_duration_markup(team: Team) -> None:
    """AT-R3 (7.4e): a T6 Per-Duration line follows the activity-schedule duration and is
    Unknown when that duration is Unknown."""
    bid = _priced_bid(team, "SAMPLE-B60B-R3")
    a100 = _activity(bid, team, "A-100", "400", "4")  # 400 ÷ (2 × 4 × 10) = 5 days
    assert _t(a100, "duration").value == Decimal("5")
    _activity(bid, team, "A-200", "300", "3", start_offset=_n("5"))  # 5 days, days 5–10
    gc = _save(bid, team, _row("MK-010", "GC Time-Related", "Per Duration", "1200", duration="3"))
    assert _t(gc, "amount").value == Decimal("3600")  # the typed duration (B21a)

    schedule.link_markup(gc, "A-100", by=team.estimator)
    gc = _markup(bid, "MK-010")
    assert (_t(gc, "duration").value, _t(gc, "amount").value) == (Decimal("5"), Decimal("6000"))
    _activity(bid, team, "A-100", "400", "2")  # a smaller crew: 10 days
    gc = _markup(bid, "MK-010")
    assert (_t(gc, "duration").value, _t(gc, "amount").value) == (Decimal("10"), Decimal("12000"))

    schedule.link_markup(gc, schedule.TOTAL, by=team.estimator)  # max(0 + 10, 5 + 5) = 10
    assert _t(_markup(bid, "MK-010"), "amount").value == Decimal("12000")
    _activity(bid, team, "A-200", "300", "3", start_offset=_n("8"))  # finishes on day 13
    assert _t(_markup(bid, "MK-010"), "amount").value == Decimal("15600")

    # An Unknown duration gives an Unknown amount, counted, never zero.
    _activity(
        bid, team, "A-200", "300", "3", start_offset=_n("8"), prod_rate=Tracked.unknown("SAMPLE")
    )
    gc = _markup(bid, "MK-010")
    assert _t(gc, "duration").marker is Marker.UNKNOWN
    assert _t(gc, "amount").marker is Marker.UNKNOWN and _t(gc, "amount").value is None
    totals = {t.label: t.text for t in evaluation.evaluate(bid).totals}
    assert totals[markups.INDIRECT_LABEL] == "500.0000 known + 1 unpriced item"
    schedule.link_markup(gc, "A-999", by=team.estimator)  # not on the schedule
    assert _t(_markup(bid, "MK-010"), "amount").marker is Marker.UNKNOWN

    # Only a Per Duration line follows the schedule; only the bid team edits it.
    with pytest.raises(RecordRefused, match="Per Duration"):
        schedule.link_markup(_markup(bid, "MK-001"), "A-100", by=team.estimator)
    with pytest.raises(RecordRefused, match="bid team"):
        schedule.save_activity(
            bid, "A-300", by=team.outsider, quantity=_n("1"), prod_rate=_n("1"),
            crew_size=_n("1"), hours_per_day=_n("1"),
        )  # fmt: skip
    with pytest.raises(RecordRefused, match="TOTAL"):
        _activity(bid, team, "TOTAL", "1", "1")

    # The schedule is version-scoped: a new version carries it forward (G-11).
    made = new_version(bid, "BAFO", by=team.estimator, detail="SAMPLE BAFO")
    assert made.copied["activity"] == 2
    assert Activity.objects.filter(version=made.version).count() == 2


def test_at_r4_independent_price(team: Team) -> None:
    """AT-R4 (5.6, release check 17): check 17 fails without the Authorized Official's
    record that the price was arrived at independently; with it, it passes."""
    bid = _bid(team, "SAMPLE-B60B-R4")
    assert _outcome(bid, "17") != "Passed"
    proof = _file(bid, "SAMPLE-independent-price.pdf", team.estimator)
    with pytest.raises(grids.GridInputError, match="Authorized Official"):
        release.record_check(bid, "17", result="Pass", evidence=proof, by=team.estimator)
    with pytest.raises(grids.GridInputError, match="only the bid's Authorized Official"):
        release.record_independent_price(bid, str(proof.file_id), by=team.estimator)
    row = ReleaseCheck.objects.get(bid=bid, check_id="17")
    row.result, row.evidence, row.checked_by = "Pass", proof, team.estimator  # no record
    row.save()
    assert _outcome(bid, "17") == "Failed"
    record = release.record_independent_price(bid, str(proof.file_id), by=team.official)
    assert record.action == BidAction.INDEPENDENT_PRICE
    assert record.person == team.official and record.evidence == proof
    assert _outcome(bid, "17") == "Passed"


def _two_quotes(team: Team, bid_no: str) -> tuple[Any, QuoteLevel, QuoteLevel]:
    bid = _bid(team, bid_no)
    f1 = _file(bid, "SAMPLE-quote-alpha.pdf", team.estimator)
    f2 = _file(bid, "SAMPLE-quote-bravo.pdf", team.estimator)
    alpha = _quote(bid, team, "Q-001", f1.file_id, bidder="SAMPLE Alpha Supply",
                   quote_ref="SAMPLE-AQ-17", original_amount="12345.67")  # fmt: skip
    bravo = _quote(bid, team, "Q-002", f2.file_id, bidder="SAMPLE Bravo Supply",
                   quote_ref="SAMPLE-BQ-88", original_amount="9800")  # fmt: skip
    return bid, alpha, bravo


def _edit(bid: Any, team: Team, row: QuoteLevel, **kw: str) -> QuoteLevel:
    """Save a T7 row through the grid with its required columns as _quote made them."""
    amount = f"{_t(row, 'original_amount').value}"
    data = {"as_of": row.as_of.isoformat(), "original_amount": amount,
            "original_attachment": str(row.original_attachment_id), "tax": "500",
            "freight": "Known zero: SAMPLE FOB jobsite",
            "bond": "Not applicable: SAMPLE no bond required"} | kw  # fmt: skip
    saved: QuoteLevel = grids.save_row(grids.GRIDS["quotes"], bid, team.estimator, data, row)
    return saved


def test_b60b_no_feature_shares_a_suppliers_price(team: Team) -> None:
    """5.6: nothing gives one supplier another's price. Text meant for a supplier is
    checked for other suppliers' names, quote numbers and prices; T7 stays bid-team only."""
    bid, _alpha, _bravo = _two_quotes(team, "SAMPLE-B60B-SHARE")
    to_bravo = "SAMPLE: please confirm your quote SAMPLE-BQ-88 of 9,800.00 and lead time."
    assert ethics.foreign_supplier_content(to_bravo, bid, "SAMPLE Bravo Supply") == []
    for leak, what in (
        ("SAMPLE Alpha Supply came in lower", "name"),
        ("can you match quote SAMPLE-AQ-17?", "quote number"),
        ("beat 12,345.67 and the job is yours", "price"),
        ("beat 12345.67", "price"),
    ):
        found = ethics.foreign_supplier_content(leak, bid, "SAMPLE Bravo Supply")
        assert found == [f"another supplier's {what} (Q-001)"], leak
    assert ethics.foreign_supplier_content("SAMPLE 112,345.67 total", bid, "x") == []
    # The quote grid and its export stay inside the bid team (B22).
    client = Client()
    client.force_login(team.outsider)
    bid_id = str(bid.bid_id)
    for name in ("bid_grid", "bid_grid_export"):
        url = reverse(name, args=[bid_id, "quotes"])
        assert client.get(url).status_code == 403, name


def test_b60b_competitor_names_flagged(team: Team) -> None:
    """5.6: quote-leveling notes naming a competitor are flagged (QA 5.6-CN)."""
    bid, alpha, _bravo = _two_quotes(team, "SAMPLE-B60B-COMP")
    assert ethics.competitor_flags(bid).outcome is Outcome.PASSED  # no competitors listed
    with pytest.raises(RecordRefused, match="bid team"):
        ethics.add_competitor(bid, "SAMPLE Rival Mechanical", by=team.outsider)
    ethics.add_competitor(bid, "SAMPLE Rival Mechanical", by=team.estimator)
    assert ethics.competitor_flags(bid).outcome is Outcome.PASSED
    _edit(bid, team, alpha, gap_note="SAMPLE: matches what sample rival mechanical carried")
    _adjust(bid, team, "ADJ-1", "Q-002", "100", basis="SAMPLE Rival Mechanical's freight")
    _adjust(bid, team, "ADJ-2", "Q-002", "50", basis="SAMPLE Rival Mechanicals freight")
    result = ethics.competitor_flags(bid)
    assert result.outcome is Outcome.FAILED
    assert result.reasons == (
        "T7 Q-001 gap_note: names competitor 'SAMPLE Rival Mechanical'",
        "T7 Q-002 adjustment ADJ-1: names competitor 'SAMPLE Rival Mechanical'",
    )  # whole word only: "Mechanicals" is not flagged
    qa = {c.check_id: c for c in evaluation.evaluate(bid).qa}[ethics.CHECK_COMPETITOR]
    assert qa.outcome == Outcome.FAILED


def _ethics_reviewer(team: Team) -> User:
    reviewer, _ = _account("b60b-ethics")
    grant_designation(team.admin, reviewer, Designation.ETHICS_REVIEWER)
    return reviewer


def test_b60b_possible_conflict_routed_to_ethics_reviewer(team: Team) -> None:
    """5.6: a quote tagged "possible conflict / improperly received" goes to the Ethics
    Reviewer and cannot be used in pricing until cleared, with a reason."""
    reviewer = _ethics_reviewer(team)
    bid, alpha, bravo = _two_quotes(team, "SAMPLE-B60B-ETH")
    select = {"selected": "Y", "selection_reason": "SAMPLE lowest complete"}
    alpha = _edit(bid, team, alpha, **select)
    assert quotes.priced_in(bid) == {"Tax"}

    with pytest.raises(RecordRefused, match="why"):
        ethics.tag_conflict(alpha, " ", by=team.estimator)
    with pytest.raises(RecordRefused, match="bid team"):
        ethics.tag_conflict(alpha, "SAMPLE", by=team.outsider)
    ethics.tag_conflict(alpha, "SAMPLE: received with a rival's bid sheet", by=team.estimator)
    alpha.refresh_from_db()
    assert alpha.selected is None and quotes.priced_in(bid) == set()
    assert [t.level_id for t in ethics.ethics_queue(reviewer)] == ["Q-001"]
    assert ethics.ethics_queue(team.estimator) == []  # only the Ethics Reviewer sees it
    with pytest.raises(grids.GridInputError) as refused:
        _edit(bid, team, alpha, **select)
    assert "Ethics Reviewer" in refused.value.errors["selected"]
    # Even a write below the grid leaves it out of pricing.
    QuoteLevel.objects.filter(pk=alpha.pk).update(selected=True)
    assert quotes.priced_in(bid) == set()

    for who in (team.estimator, team.official):
        with pytest.raises(RecordRefused, match="only the Ethics Reviewer"):
            ethics.clear_conflict(alpha, "SAMPLE", by=who)
    with pytest.raises(RecordRefused, match="reason"):
        ethics.clear_conflict(alpha, "", by=reviewer)
    tag = ethics.clear_conflict(alpha, "SAMPLE: bid sheet returned unread", by=reviewer)
    assert tag.cleared_by == reviewer and tag.created_by == team.estimator
    assert ethics.ethics_queue(reviewer) == []
    _edit(bid, team, alpha, **select)
    assert quotes.priced_in(bid) == {"Tax"}

    # The database refuses a tag without a reason, a clearance without one, and a tag on
    # a quote the bid does not have.
    with pytest.raises(IntegrityError), transaction.atomic():
        QuoteConflict.objects.filter(pk=tag.pk).update(clear_reason="")
    for bad in ({"level_id": "Q-002", "reason": ""}, {"level_id": "Q-404", "reason": "SAMPLE"}):
        with pytest.raises(IntegrityError), transaction.atomic():
            QuoteConflict.objects.create(bid=bid, created_by=team.estimator, **bad)
    assert bravo.level_id == "Q-002"
