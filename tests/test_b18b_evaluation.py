"""B18b: the bid revision counter, the per-bid evaluation service and its cache, and the
steps panel on the bid page (design 11.6 Evaluation and caching and Performance, 11.3
AT-X4, 7.3 compute_status, 5.3, 4D.5, 11.2a). SAMPLE data only.

Writes are wrapped in django_capture_on_commit_callbacks(execute=True): the test's own
transaction never commits, and the evaluation service caches only results whose revision
is committed (an uncommitted bump is "pending").
"""

import time
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager
from decimal import Decimal
from typing import Any

import pytest
from django.db import connection, transaction
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from test_b17b_wizard import _client
from test_b18a_steps import Team, _bid, _through, no_g4_guard

from app.core.items import create_item
from app.core.models import Item, ItemOrigin
from app.estimating import acceptance, evaluation, reconcile, release, revision, scope, steps
from app.estimating.acceptance import TestResult
from app.estimating.evaluation import GATES, Kind
from app.estimating.models import Bid, BidRevision, ChangeTrigger
from app.rules.contracts import Marker
from app.rules.status import BidStatus
from app.rules.tracked import Tracked, total

pytestmark = pytest.mark.django_db
Commit = Callable[..., AbstractContextManager[Any]]


@pytest.fixture(autouse=True)
def step6_stand_in() -> Iterator[None]:
    """Since B24a the app registers AT-S6 (bid-form reconciliation); these step-engine
    tests walk step 6 without T10 lines, so they use the Not built yet stand-in."""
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


def _items(bid: Bid) -> int:
    return Item.objects.filter(bid_id=bid.bid_id).count()  # one set-based query


@pytest.fixture
def sample_checks() -> Iterator[None]:
    """SAMPLE checks of every kind, each one set-based query on the bid's items."""
    evaluation.register(
        Kind.GATE,
        "G-12",
        lambda bid: TestResult.passed() if _items(bid) else TestResult.failed(["SAMPLE: no items"]),
        name="Scope coverage",
        holds=True,
        owner="Estimator",
    )
    evaluation.register(
        Kind.RELEASE,
        "RC-SAMPLE",
        lambda bid: TestResult.passed() if _items(bid) >= 2 else TestResult.failed(["SAMPLE: <2"]),
        name="SAMPLE release check",
        holds=True,
    )
    evaluation.register(
        Kind.QA,
        "QA-SAMPLE",
        lambda bid: TestResult.failed([f"SAMPLE QA items={_items(bid)}"]),
        name="SAMPLE QA",
        holds=False,
    )
    evaluation.register_total(
        "SAMPLE total",
        lambda bid: total([Tracked(Decimal(_items(bid)), Marker.NONE, source_ref="SAMPLE")]),
    )
    yield
    for kind, check_id in (
        (Kind.GATE, "G-12"),
        (Kind.RELEASE, "RC-SAMPLE"),
        (Kind.QA, "QA-SAMPLE"),
    ):
        evaluation.unregister(kind, check_id)
    evaluation.unregister(None, "SAMPLE total")
    scope.load()  # since B54a the app registers the real G-12: put it back


def _add_item(team: Team, bid: Bid, item_id: str) -> None:
    create_item(
        bid_id=bid.bid_id,
        item_id=item_id,
        origin=ItemOrigin.TAKEOFF,
        description="SAMPLE item",
        current_rev="0",
        created_by=team.estimator,
    )


def test_at_x4_fresh_results(
    team: Team, sample_checks: None, django_capture_on_commit_callbacks: Commit
) -> None:
    with django_capture_on_commit_callbacks(execute=True):
        bid = _bid(team, "SAMPLE-B18B-X4")
    client = _client(team.estimator, team.estimator_secret)
    url = reverse("bid_page", args=[bid.bid_id])

    page = client.get(url).content.decode()
    before = revision.current(bid.bid_id)
    assert f"revision {before}" in page
    assert "SAMPLE: no items" in page and "G-12 Scope coverage" in page  # gate, HOLD reason
    assert "SAMPLE release check" in page and "SAMPLE QA items=0" in page
    assert "Items on this bid</dt><dd>0" in page and "<dd>0 known</dd>" in page

    calls: list[int] = []
    real = evaluation.evaluate

    def counted(*args: Any) -> evaluation.BidEvaluation:
        calls.append(1)
        return real(*args)

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(evaluation, "evaluate", counted)
        client.get(url)
        assert calls == []  # read from the cache under (bid, revision)

        for n, expected in ((1, "SAMPLE QA items=1"), (2, "SAMPLE QA items=2")):
            with django_capture_on_commit_callbacks(execute=True):
                _add_item(team, bid, f"SAMPLE-{n:04d}")
            page = client.get(url).content.decode()  # the first read after the write
            assert len(calls) == n
            assert f"revision {before + n}" in page
            assert expected in page and f"<dd>{n} known</dd>" in page  # QA, totals
            assert f"Items on this bid</dt><dd>{n}" in page
            assert "SAMPLE: no items" not in page  # the gate passes after the write
        assert "Release check RC-SAMPLE" not in page  # passes with two items
        assert "Release checklist (T12)" not in page

    # A 5,000-line SAMPLE bid meets the 11.6 page target (p95 under 2 s), every view the
    # first read after a write.
    Item.objects.bulk_create(  # SAMPLE fixture only (app code never bulk-writes, B12a)
        Item(
            bid_id=bid.bid_id,
            item_id=f"SAMPLE-L{n:05d}",
            origin=ItemOrigin.TAKEOFF,
            description="SAMPLE line",
            current_rev="0",
            created_by=team.estimator,
        )
        for n in range(4998)
    )
    timings = []
    for n in range(20):
        with django_capture_on_commit_callbacks(execute=True):
            _add_item(team, bid, f"SAMPLE-P{n:03d}")
        started = time.perf_counter()
        page = client.get(url).content.decode()
        timings.append(time.perf_counter() - started)
        assert f"Items on this bid</dt><dd>{5001 + n}" in page
    p95 = sorted(timings)[18]
    print(f"AT-X4 SAMPLE 5,000-line bid page p95 {p95:.3f} s")
    assert p95 < 2.0


def test_at_x4_bid_page_shows_reopened_steps_straight_after_an_addendum(
    team: Team, scope_map: None, django_capture_on_commit_callbacks: Commit
) -> None:
    with django_capture_on_commit_callbacks(execute=True):
        bid = _bid(team, "SAMPLE-B18B-ADD")
        _through(team, bid, 6)
    client = _client(team.estimator, team.estimator_secret)
    url = reverse("bid_page", args=[bid.bid_id])
    page = client.get(url).content.decode()
    for n in range(7):
        assert f'id="step-{n}" data-state="accepted"' in page
    assert "On hold" in page and ">HOLD<" in page  # status in words, official name small

    with django_capture_on_commit_callbacks(execute=True):
        steps.record_change(
            bid.bid_id, ChangeTrigger.ADDENDUM, by=str(team.estimator.pk), detail="SAMPLE A0002"
        )
    page = client.get(url).content.decode()
    for n in (2, 3, 4, 5, 6):
        assert f'id="step-{n}" data-state="reopened"' in page
        assert f'<a href="#step-{n}">' in page  # HOLD reason links where it is cleared
    assert 'id="step-1" data-state="accepted"' in page
    assert "Step 2 " in page and "Reopened" in page


def test_b18b_revision_bumps_in_the_same_transaction(team: Team) -> None:
    bid = _bid(team, "SAMPLE-B18B-REV")
    start = revision.current(bid.bid_id)
    assert start >= 1

    with pytest.raises(RuntimeError), transaction.atomic():
        _add_item(team, bid, "SAMPLE-R1")
        _add_item(team, bid, "SAMPLE-R2")
        assert revision.current(bid.bid_id) == start + 2  # each service call commits a savepoint
        raise RuntimeError("SAMPLE rollback")
    assert revision.current(bid.bid_id) == start  # rolled back with the writes

    with transaction.atomic():  # one transaction, several writes: one increment
        item = Item.objects.create(
            bid_id=bid.bid_id,
            item_id="SAMPLE-R3",
            origin=ItemOrigin.TAKEOFF,
            description="SAMPLE",
            current_rev="0",
            created_by=team.estimator,
        )
        item.description = "SAMPLE changed"
        item.save(update_fields=["description"])
        assert revision.current(bid.bid_id) == start + 1
        assert revision.pending(bid.bid_id)
        try:  # a savepoint rolled back after the bump does not undo it
            with transaction.atomic():
                item.description = "SAMPLE again"
                item.save(update_fields=["description"])
                raise RuntimeError
        except RuntimeError:
            pass
        assert revision.current(bid.bid_id) == start + 1

    with transaction.atomic():  # a bump inside a savepoint that rolls back is redone
        try:
            with transaction.atomic():
                Item.objects.get(bid_id=bid.bid_id, item_id="SAMPLE-R3").save()
                assert revision.current(bid.bid_id) == start + 2
                raise RuntimeError
        except RuntimeError:
            pass
        assert revision.current(bid.bid_id) == start + 1
        Item.objects.get(bid_id=bid.bid_id, item_id="SAMPLE-R3").save()
        assert revision.current(bid.bid_id) == start + 2

    team.outsider.first_name = "SAMPLE"  # not a bid record: no bump
    team.outsider.save()
    assert revision.current(bid.bid_id) == start + 2
    assert BidRevision.objects.filter(bid=bid).count() == 1


def test_b18b_evaluation_is_set_based_and_unknown_never_passes(
    team: Team, sample_checks: None
) -> None:
    bid = _bid(team, "SAMPLE-B18B-SET")
    counts = []
    for upto in (3, 300):
        while _items(bid) < upto:
            _add_item(team, bid, f"SAMPLE-S{_items(bid):04d}")
        with CaptureQueriesContext(connection) as queries:
            result = evaluation.evaluate(bid)
        counts.append(len(queries))
        assert result.item_count == upto
    assert counts[0] == counts[1]  # never one query per row

    result = evaluation.evaluate(bid)
    gates = {g.check_id: g for g in result.gates}
    assert [g for g, _ in GATES] == list(gates)  # every 4D.5 gate is listed
    assert gates["G-12"].outcome == "Passed"
    assert gates["G-8"].outcome == "Not verified: check not built yet"  # G-5 built in B59b
    assert result.status == BidStatus.HOLD.value  # steps not accepted: HOLD (7.3, 5.3)
    assert evaluation.compute_status(bid) is BidStatus.HOLD
    assert any(h.text.startswith("Step 0 ") for h in result.hold_reasons)

    evaluation.unregister(Kind.RELEASE, "RC-SAMPLE")
    for check_id in release.CHECK_IDS:  # since B25a the app registers the 21 T12 checks
        evaluation.unregister(Kind.RELEASE, check_id)
    try:
        result = evaluation.evaluate(bid)  # no release checks built: the checklist cannot pass
    finally:
        release.load()
    assert any(h.text.startswith("Release checklist (T12)") for h in result.hold_reasons)
