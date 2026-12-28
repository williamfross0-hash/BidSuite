"""B151: a service quote's team and READY status (BS-074, BS-075)."""

import pytest

from app.estimating import evaluation
from app.servicequote.models import RecordKind
from app.servicequote.pages import TEAM_FIELDS, StartForm
from tests.test_b33c1_release import _priced, _ready_but_review, _record, team  # noqa: F401

pytestmark = pytest.mark.django_db


def test_b151_start_form_offers_every_team_role():
    fields = StartForm().fields
    assert all(name in fields for name, _ in TEAM_FIELDS)
    assert {"contracts_lead", "authorized_official"} <= set(fields)


def test_b151_quote_holds_are_quote_checks_not_construction_steps(team):  # noqa: F811
    bid = _priced(team, "SAMPLE-B151")
    evidence = _ready_but_review(bid, team)
    held = [h.text for h in evaluation.evaluate(bid).hold_reasons]
    assert any(t.startswith("Step 0") for t in held)
    assert not any(t.startswith(("Step 1", "Release check", "G-4")) for t in held)
    assert any("Second review" in t for t in held)
    _record(bid, RecordKind.SECOND_REVIEW, team.reviewer, evidence_file=evidence)
    assert not any("Second review" in h.text for h in evaluation.evaluate(bid).hold_reasons)
