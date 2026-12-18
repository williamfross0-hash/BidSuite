"""B95: the step 4 scope map and the step 2 preliminary scope map exist in production, so
step 5 can start once either exists (7.3b, AT-E5) and trade package revisions can be
released (7.3b P1/R1). Before B95 only tests registered these outputs. SAMPLE data only."""

from __future__ import annotations

import pytest
from test_b18a_steps import Team, _through
from test_b21a_markups import team as team  # noqa: PLC0414
from test_b24_reconcile import _bid_with_estimate

from app.estimating import scope, scopeterms, steps
from app.estimating.grids import GridInputError
from app.estimating.steps import StepRefused

pytestmark = pytest.mark.django_db


def test_b95_scope_map_outputs(team: Team) -> None:
    scope.load()  # other tests may have replaced the probes
    bid = _bid_with_estimate(team, "SAMPLE-B95-1")
    me = str(team.estimator.pk)
    assert steps.OUTPUT_PROBES["scope_map"] is scope.has_scope_map
    assert not scope.has_scope_map(bid) and not scope.has_preliminary_scope_map(bid)
    _through(team, bid, 1)
    with pytest.raises(StepRefused, match="scope_map"):
        steps.start_step(bid.bid_id, 5, by=me)
    scope.add_package(bid, "PK-MECH", "SAMPLE mechanical", by=team.estimator)
    with pytest.raises(GridInputError, match="no scope map"):  # a title alone (AT-E12)
        scopeterms.issue_revision(bid, "PK-MECH", by=team.estimator)

    # Step 2: a package's scope written from the specification sections and the bid form.
    scope.add_package(bid, "PK-MECH", "SAMPLE mechanical", by=team.estimator,
                      scope_description="SAMPLE Division 22 piping, spec 22 11 16")  # fmt: skip
    assert scope.has_preliminary_scope_map(bid) and not scope.has_scope_map(bid)
    assert scopeterms.issue_revision(bid, "PK-MECH", by=team.estimator) == "P1"
    assert steps.start_step(bid.bid_id, 5, by=me).state == "in_progress"

    # Step 4: a scope assignment with a performer is the scope map.
    scope.assign(bid, "MP-EST-0001", "Unknown", by=team.estimator, package_id="PK-MECH")
    assert not scope.has_scope_map(bid)
    scope.assign(bid, "MP-EST-0001", "Self-perform", by=team.estimator, package_id="PK-MECH")
    assert scope.has_scope_map(bid)
    assert scopeterms.issue_revision(bid, "PK-MECH", by=team.estimator) == "R2"
