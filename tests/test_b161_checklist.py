"""B161 (bsbugs BS-086): the easy-to-miss checklist answered in one save (design 8.4a.3). Every
answer keeps its own evidence rule; all are saved, or none. SAMPLE data only."""

import pytest
from test_b17b_wizard import _client
from test_b18a_steps import Team
from test_b34_takeoff import team  # noqa: F401
from test_b38a_workbook import _bid

from app.takeoff.models import EasyAnswer

pytestmark = pytest.mark.django_db


def test_b161_the_takeoff_checklist_at_once_is_all_or_none(team: Team) -> None:  # noqa: F811
    bid, _run, _hidden = _bid(team)
    package = "MECH"
    client = _client(team.estimator, team.estimator_secret)
    url = f"/bids/{bid.bid_id}/takeoff/qa/"
    post = {"action": "answer-all", f"answer|{package}|EM-01": "NotApplicable",
            f"detail|{package}|EM-01": "SAMPLE none", f"answer|{package}|EM-02": "OutOfScope",
            f"detail|{package}|EM-02": ""}  # fmt: skip
    refused = client.post(url, post)
    assert refused.status_code == 400 and "EM-02" in refused.content.decode()
    assert not EasyAnswer.objects.filter(bid=bid).exists()
    assert (
        client.post(url, post | {f"detail|{package}|EM-02": "SAMPLE by owner"}).status_code == 302
    )
    assert EasyAnswer.objects.filter(bid=bid).count() == 2
