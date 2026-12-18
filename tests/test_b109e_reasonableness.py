"""B109e: 8.4 Reasonableness checks recorded on the QA page (ported from the standalone
takeoff app, 8.8).

Done when: with no check the row is a Warning; a check within 5% passes; over 5% without an
explanation fails until one is added; an Unknown line makes the variance Unknown and needs an
explanation; a refused check is not stored (test_reasonableness_rules); the QA page records,
lists and explains a check (test_qa_page_records_a_check).
SAMPLE drawings and values only; nothing is real bid data.
"""

from decimal import Decimal

import pytest
from django.urls import reverse
from test_b17b_wizard import _client
from test_b18a_steps import Team
from test_b34_takeoff import team  # noqa: F401
from test_b36_detail import _run

from app.rules.tracked import Tracked
from app.takeoff import qa
from app.takeoff.detail import change_line
from app.takeoff.models import ReasonablenessCheck
from app.takeoff.reasonableness import ReasonablenessRefused, evaluate, explain, record


def _result(bid: object) -> qa.CheckRow:
    return next(r for r in qa.run(bid).rows if r.name == qa.REASONABLE)  # type: ignore[arg-type]


@pytest.mark.django_db
def test_reasonableness_rules(team: Team) -> None:  # noqa: F811
    run = _run(team)  # 15 LF
    bid, by = run.bid, team.manager
    assert _result(bid).result is qa.Result.WARNING
    near = record(bid, "Wall area", [run.item_id], "15.5", basis="SAMPLE 15.5 LF on plan",
                  explanation="", by=by)  # fmt: skip
    assert evaluate(near).variance.value == Decimal("3.2258")
    assert _result(bid).result is qa.Result.PASS
    far = record(bid, "Wall area", [run.item_id], "12", basis="SAMPLE 12 LF", explanation="", by=by)
    assert evaluate(far).variance.value == Decimal(25)
    row = _result(bid)
    assert row.result is qa.Result.FAIL and "over 5%" in row.details[0]
    explain(far, "SAMPLE riser not on the plan view", by=by)
    assert _result(bid).result is qa.Result.PASS
    change_line(run, by=by, values={"raw_quantity": Tracked.unknown("SAMPLE awaiting RFI")})
    assert evaluate(near).value.value is None and "variance Unknown" in _result(bid).details[0]
    for kind, ids, ref, basis in (("Roof", [run.item_id], "1", "b"), ("Wall area", [], "1", "b"),
                                  ("Wall area", ["NOPE-1"], "1", "b"),
                                  ("Wall area", [run.item_id], "0", "b"),
                                  ("Wall area", [run.item_id], "1", " ")):  # fmt: skip
        with pytest.raises(ReasonablenessRefused):
            record(bid, kind, ids, ref, basis=basis, explanation="", by=by)
    assert ReasonablenessCheck.objects.filter(bid=bid).count() == 2


@pytest.mark.django_db
def test_qa_page_records_a_check(team: Team) -> None:  # noqa: F811
    run = _run(team)
    client = _client(team.estimator, team.estimator_secret)
    url = reverse("takeoff_qa", kwargs={"bid_id": run.bid.bid_id})
    assert 'id="no-checks"' in client.get(url).content.decode()
    body = {"action": "reasonable", "kind": "Concrete volume", "item_ids": run.item_id,
            "reference": "10", "basis": "SAMPLE footprint x thickness, LF"}  # fmt: skip
    assert client.post(url, body).status_code == 302
    check = ReasonablenessCheck.objects.get(bid=run.bid)
    page = client.get(url).content.decode()
    assert f'data-check="{check.pk}" data-passed="no"' in page and "50.0000%" in page
    refused = client.post(url, {**body, "reference": "x"})
    assert refused.status_code == 400 and "reference" in refused.content.decode()
    explained = client.post(url, {"action": "explain", "check": check.pk,
                                  "explanation": "SAMPLE slab edge thickened"})  # fmt: skip
    assert explained.status_code == 302
    assert f'data-check="{check.pk}" data-passed="yes"' in client.get(url).content.decode()
