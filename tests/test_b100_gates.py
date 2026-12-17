"""B100: gates G-8, G-9, G-14 and G-15 on the bid's gate list (design 4D.5).

Before B100 the list showed all four as "check not built yet" though each is enforced where
it blocks (G-8 also in AT-C8, tests/test_b63a_closeout.py). None of them holds the bid's own
READY. SAMPLE data only.
"""

import pytest
from test_b18a_steps import Team, _bid
from test_b18a_steps import team as team
from test_b49a_award import _awarded

from app.estimating import evaluation, postgates
from app.estimating.acceptance import Outcome

pytestmark = pytest.mark.django_db


def _gates(bid: object) -> dict[str, evaluation.CheckLine]:
    return {g.check_id: g for g in evaluation.evaluate(bid).gates}  # type: ignore[arg-type]


def test_gates_before_award_pass_and_hold_nothing(team: Team) -> None:
    bid = _bid(team, "SAMPLE-B100-1")
    gates = _gates(bid)
    for gate_id in ("G-8", "G-9", "G-14", "G-15"):
        assert gates[gate_id].outcome == Outcome.PASSED.value, gate_id
    assert "applies once the result is recorded" in gates["G-8"].reasons[0]
    assert "redacted file is refused" in gates["G-9"].reasons[0]
    assert "applies after award" in gates["G-14"].reasons[0]
    assert "no PO or subcontract packages" in gates["G-15"].reasons[0]
    holds = [h.text for h in evaluation.evaluate(bid).hold_reasons]
    assert not [h for h in holds if h.startswith(("G-8", "G-9", "G-14", "G-15"))]


def test_open_award_setup_fails_g14(team: Team) -> None:
    bid = _awarded(team, "SAMPLE-B100-2")
    result = postgates.g14(bid)
    assert result.outcome is Outcome.FAILED
    assert "Award setup not accepted by the Bid Manager" in result.reasons
    assert "Award document not linked (T2)" in result.reasons
