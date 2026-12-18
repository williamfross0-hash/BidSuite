"""B105: 11.6 timed notices (24 hours, 1 hour) before step 10 closeout deadlines, made by
send_deadline_notifications. SAMPLE data only."""

from datetime import timedelta

import pytest
from test_b18a_steps import Team
from test_b18a_steps import team as team
from test_b61b_phases import _submitted
from test_b63a_closeout import DUE, _dates

from app.estimating import closeout
from app.estimating.models import DeadlineNotice

pytestmark = pytest.mark.django_db


def test_closeout_deadline_timed_notices(team: Team) -> None:  # noqa: F811
    bid, notice = _submitted(team, "SAMPLE-B105-1")
    closeout.record_result(bid, "NOT AWARDED", notice_file_id=str(notice.file_id),
                           by=team.manager, dates=_dates(team.estimator))  # fmt: skip
    timed = DeadlineNotice.objects.filter(bid=bid).exclude(point="not verified")
    assert closeout.run(DUE - timedelta(hours=30)) == [] and not timed.exists()
    day = closeout.run(DUE - timedelta(hours=23))
    assert {n.event_id for n in day} == {f"closeout:{k}" for k in closeout.REQUIRED_KINDS}
    assert all(n.point == "24 hours" and n.recipient_id == team.estimator.pk for n in day)
    assert "24 hours left: Protest deadline" in " ".join(n.text for n in day)
    assert closeout.run(DUE - timedelta(hours=22)) == []  # once only
    hour = closeout.run(DUE - timedelta(minutes=30))
    assert {n.point for n in hour} == {"1 hour"} and len(hour) == len(day)
    assert closeout.run(DUE + timedelta(minutes=1)) == []  # passed: nothing more
