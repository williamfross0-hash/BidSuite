"""B92b: an easy-to-miss "Out of scope" answer appears on the bid's exclusion list
(design 7.4f F-8, 8.4a; AT-SC5). SAMPLE data only."""

import pytest
from test_b18a_steps import Team
from test_b34_takeoff import team  # noqa: F401
from test_b38a_workbook import _bid

from app.estimating.models import Exclusion
from app.takeoff import checklist


@pytest.mark.django_db
def test_at_sc5_out_of_scope_disclosed(team: Team) -> None:  # noqa: F811
    bid, _run, _hidden = _bid(team)
    checklist.answer(bid, "MECH", "EM-03", "OutOfScope", by=team.estimator,
                     reason="SAMPLE firestopping by others")  # fmt: skip
    row = Exclusion.objects.get(bid=bid, exclusion_id="EM-MECH-EM-03")
    assert row.reason == "SAMPLE firestopping by others"
    assert row.disclosed_in_package is True
    assert "(MECH)" in row.description
    # A second answer updates the same exclusion; other answers add none.
    checklist.answer(bid, "MECH", "EM-03", "OutOfScope", by=team.estimator,
                     reason="SAMPLE by the owner")  # fmt: skip
    checklist.answer(bid, "MECH", "EM-05", "NotApplicable", by=team.estimator,
                     reason="SAMPLE none")  # fmt: skip
    assert list(Exclusion.objects.filter(bid=bid).values_list("exclusion_id", "reason")) == [
        ("EM-MECH-EM-03", "SAMPLE by the owner")
    ]
