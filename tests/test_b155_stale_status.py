"""B155 (BS-080): a bid read just before another person's write is never cached under the new
revision, and a refused save never keeps the next save from moving the revision. SAMPLE data."""

from collections.abc import Callable
from contextlib import AbstractContextManager
from typing import Any

import pytest
from django.core.cache import cache
from django.db import transaction
from test_b18a_steps import Team, _bid
from test_b18a_steps import team as team

from app.estimating import evaluation, revision
from app.estimating.models import Bid
from app.rules.status import BidStatus

pytestmark = pytest.mark.django_db
Commit = Callable[..., AbstractContextManager[Any]]


def test_b155_a_bid_read_before_a_submit_is_not_cached_as_on_hold(
    team: Team, django_capture_on_commit_callbacks: Commit
) -> None:
    cache.clear()
    with django_capture_on_commit_callbacks(execute=True):
        bid = _bid(team, "SAMPLE-B155-1")
    seen_by_another = Bid.objects.get(pk=bid.pk)  # another person's page has read the bid
    with django_capture_on_commit_callbacks(execute=True):
        bid.status = BidStatus.SUBMITTED.value  # then the Authorized Official submits it
        bid.save()
    evaluation.evaluation_for(seen_by_another)  # the other page now works out its results
    after = Bid.objects.get(pk=bid.pk)
    assert evaluation.evaluation_for(after).status == BidStatus.SUBMITTED.value


def test_b155_a_refused_save_does_not_hide_the_next_one(team: Team) -> None:
    """A rolled-back transaction leaves its mark behind with no commit callback waiting; the
    next one can carry the same block object (a function decorated with transaction.atomic)."""
    bid = _bid(team, "SAMPLE-B155-2")
    conn = transaction.get_connection()
    scope = revision._scope(conn)
    assert scope is not None
    conn.run_on_commit = []  # what a rollback does
    revision._bumps(conn)[bid.bid_id] = scope
    start = revision.current(bid.bid_id)
    bid.name = "SAMPLE two"
    bid.save()
    assert revision.current(bid.bid_id) == start + 1
    bid.save()  # still once per transaction
    assert revision.current(bid.bid_id) == start + 1
