"""Navigation query regressions using the SAMPLE bid and Django's real templates."""

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from test_b17b_wizard import _client
from test_b18a_steps import Team, _bid

from app.core import timing
from app.core.companysettings import add_unit
from app.estimating import evaluation, release

pytestmark = pytest.mark.django_db


def test_confirm_type_skips_summary_and_release_reads_checklist_once() -> None:
    team = Team()
    bid = _bid(team, "SAMPLE-NAV-TYPE")
    client = _client(team.estimator, team.estimator_secret)
    with CaptureQueriesContext(connection) as queries:
        response = client.get(reverse("bid_type", args=[bid.pk]))
    assert response.status_code == 200 and b"Confirm the bid type" in response.content
    assert not any('FROM "capture_field"' in q["sql"] for q in queries)
    with CaptureQueriesContext(connection) as checks:
        results = evaluation.evaluate(bid).release_checks
    assert {line.check_id for line in results} == set(release.CHECK_IDS)
    assert len([q for q in checks if 'FROM "release_check"' in q["sql"]]) == 1


def test_company_panel_queries_stay_flat_as_units_are_added() -> None:
    team = Team()
    with CaptureQueriesContext(connection) as before:
        timing.missing_inputs()
        timing.rates_state()
    for code in ("SAMPLE-NAV-A", "SAMPLE-NAV-B"):
        add_unit(team.admin, code, "SAMPLE unit", "SAMPLE town", "SM", "SAMPLE setup")
    with CaptureQueriesContext(connection) as after:
        missing = timing.missing_inputs()
        rates = timing.rates_state()
    assert any("SAMPLE-NAV-A" in item.text for item in missing)
    assert "SAMPLE-NAV-B" in rates
    assert len(after) == len(before)
