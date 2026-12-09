"""B67b: the takeoff intake pages (design 8.1 step 1, 8.3b, 4D.3, 11.2a).

Done when: AT-T11 passes through the pages (test_at_t11_intake_defaults_through_pages): the
company defaults page saves one default and the tolerance as a percentage; on the bid intake
page Complete intake is refused while a question is blank, Use defaults for the rest writes
the default to Assumptions, and a question with no default blocks completion until answered.
AT-T12 passes through the page (test_at_t12_waste_factors_through_page): the waste table is
entered in %, a new line takes the most specific row and Fill blank waste leaves a typed waste
unchanged. The viewer lists the intake quote packages, not the 7.4f trade packages
(test_viewer_lists_intake_quote_packages). The B67a tests still pass (test_b67a_intake.py).
SAMPLE data only.
"""

from decimal import Decimal

import pytest
from django.test import Client
from django.urls import reverse
from test_b17b_wizard import _client
from test_b18a_steps import Team, _bid
from test_b34_takeoff import team  # noqa: F401
from test_b35a_measure import PLAN, _register
from test_b67a_intake import _line, _n, _w

from app.core import costcodes, intakedefaults
from app.estimating import scope
from app.estimating.models import Bid
from app.rules.contracts import Marker
from app.rules.tracked import Tracked
from app.takeoff import intake
from app.takeoff.models import IntakeAnswer, QuotePackage, TakeoffAssumption, TakeoffIntake

DEFAULTS = "/administration/company/takeoff-intake-defaults/"


def _page(bid: Bid) -> str:
    return reverse("takeoff_intake", args=[bid.bid_id])


def _post(client: Client, bid: Bid, action: str, **form: str) -> tuple[int, str]:
    response = client.post(_page(bid), {"action": action, **form})
    return response.status_code, response.content.decode()


def _open(client: Client, bid: Bid, units: str = "Imperial") -> None:
    assert _post(client, bid, "open", units=units)[0] == 302


@pytest.mark.django_db
def test_defaults_page_is_for_administrators(team: Team) -> None:  # noqa: F811
    admin = _client(team.admin, team.admin_secret)
    page = admin.get(DEFAULTS).content.decode()
    assert "Takeoff intake defaults" in page and "No defaults saved yet" in page
    assert reverse("takeoff_intake_defaults") in admin.get("/administration/").content.decode()
    assert admin.post(DEFAULTS, {"q_scope": "SAMPLE all", "tolerance": "2"}).status_code == 400
    bad = admin.post(DEFAULTS, {"tolerance": "two", "reason": "SAMPLE"})
    assert bad.status_code == 400 and "must be a number" in bad.content.decode()
    user = _client(team.estimator, team.estimator_secret)
    assert user.get(DEFAULTS).status_code == 403
    assert user.post(DEFAULTS, {"tolerance": "2", "reason": "SAMPLE"}).status_code == 403
    assert intakedefaults.current() is None


@pytest.mark.django_db
def test_at_t11_intake_defaults_through_pages(team: Team) -> None:  # noqa: F811
    admin = _client(team.admin, team.admin_secret)
    saved = admin.post(
        DEFAULTS, {"q_scope": "SAMPLE all divisions shown", "tolerance": "2", "reason": "SAMPLE"}
    )
    assert saved.status_code == 302
    assert intakedefaults.answers() == {"scope": "SAMPLE all divisions shown"}
    assert intakedefaults.scale_tolerance().value == Decimal("0.02")
    assert 'value="2"' in admin.get(DEFAULTS).content.decode()

    bid = _bid(team, "SAMPLE-B67B-1")
    client = _client(team.estimator, team.estimator_secret)
    assert "Open the intake" in client.get(_page(bid)).content.decode()
    _open(client, bid)
    html = client.get(_page(bid)).content.decode()
    assert "Unanswered · 9" in html and "Complete intake" in html
    assert 'name="tolerance" value="2"' in html  # the bid starts from the company tolerance
    assert f">{bid.role}</textarea>" in html and "from the bid record" in html  # carried over
    assert not IntakeAnswer.objects.filter(bid=bid).exists()  # a suggestion until saved

    status, html = _post(client, bid, "complete")
    assert status == 400 and "unanswered: Scope" in html
    assert _post(client, bid, "defaults")[0] == 302
    scope_answer = IntakeAnswer.objects.get(bid=bid, question="scope")
    assert (scope_answer.answer, scope_answer.source) == (
        "SAMPLE all divisions shown",
        "company default",
    )
    written = TakeoffAssumption.objects.get(bid=bid)
    assert (written.topic, written.source) == ("Scope", "company default")
    assert "source: company default" in client.get(_page(bid)).content.decode()

    status, html = _post(client, bid, "complete")  # no default, no answer: still blocked
    assert status == 400 and "Bidding role" in html and "Detail level" in html
    answers = {f"q_{k}": f"SAMPLE {k}" for k in intake.KEYS if k not in ("scope", "role")}
    answers["q_role"] = bid.role  # the carried-over suggestion, kept by pressing Save
    assert _post(client, bid, "answers", **answers)[0] == 302
    assert IntakeAnswer.objects.get(bid=bid, question="role").source == "Bid"
    status, html = _post(client, bid, "complete")  # no cost-code system saved (4D.3)
    assert status == 400 and TakeoffIntake.objects.get(bid=bid).completed_at is None
    costcodes.choose_masterformat(team.admin, "SAMPLE choice")
    assert _post(client, bid, "complete")[0] == 302
    done = TakeoffIntake.objects.get(bid=bid)
    assert done.completed_at is not None and done.cost_code_version is not None
    assert "Complete" in client.get(_page(bid)).content.decode()


@pytest.mark.django_db
def test_intake_settings_and_packages_through_page(team: Team) -> None:  # noqa: F811
    bid = _bid(team, "SAMPLE-B67B-2")
    client = _client(team.estimator, team.estimator_secret)
    _open(client, bid, "Metric")
    form = {"units": "Metric", "scope_included": "SAMPLE piping", "scope_excluded": "SAMPLE ducts"}
    assert _post(client, bid, "settings", tolerance="1.5", **form)[0] == 302
    row = TakeoffIntake.objects.get(bid=bid)
    tolerance: Tracked = getattr(row, "tolerance")  # noqa: B009
    assert tolerance.value == Decimal("0.015") and row.scope_excluded == "SAMPLE ducts"
    status, html = _post(client, bid, "settings", tolerance="150", **form)
    assert status == 400 and "below 100%" in html
    package = {"prefix": "mech", "scope_description": "SAMPLE mechanical", "inclusions": "SAMPLE"}
    assert _post(client, bid, "package", **package)[0] == 302
    assert QuotePackage.objects.get(bid=bid).prefix == "MECH"
    status, html = _post(client, bid, "package", **package)
    assert status == 400 and "unique on the bid" in html
    html = client.get(_page(bid)).content.decode()
    assert "MECH-" in html and "SAMPLE mechanical" in html and "marked assumed" in html
    outsider = _client(team.outsider, team.outsider_secret)
    assert outsider.get(_page(bid)).status_code == 403
    assert outsider.post(_page(bid), {"action": "fill"}).status_code == 403


@pytest.mark.django_db
def test_at_t12_waste_factors_through_page(team: Team) -> None:  # noqa: F811
    bid = _bid(team, "SAMPLE-B67B-3")
    client = _client(team.estimator, team.estimator_secret)
    _open(client, bid)
    for prefix in ("MECH", "PLMB"):
        _post(client, bid, "package", prefix=prefix, scope_description=f"SAMPLE {prefix}")
    blank = _line(bid, team, "PLMB", "EA")  # before the table: stays blank
    typed = _line(bid, team, "PLMB", "EA", waste=_n("0.10"))
    assert _w(blank).marker is Marker.UNKNOWN and _w(blank).value is None
    for package, unit, pct in (
        ("", "", "3"),
        ("MECH", "", "5"),
        ("MECH", "LF", "7"),
        ("", "EA", "4"),
    ):
        assert _post(client, bid, "waste", package=package, unit=unit, waste=pct)[0] == 302
    status, html = _post(client, bid, "waste", package="NONE", unit="", waste="2")
    assert status == 400 and "not a quote package" in html
    assert _w(_line(bid, team, "MECH", "LF")).value == Decimal("0.07")  # package and unit
    assert _w(_line(bid, team, "MECH", "EA")).value == Decimal("0.05")  # package
    assert _w(_line(bid, team, "PLMB", "EA")).value == Decimal("0.04")  # unit
    assert _w(_line(bid, team, "PLMB", "LF")).value == Decimal("0.03")  # all
    html = client.get(_page(bid)).content.decode()
    assert "<td>MECH</td><td>LF</td><td>7</td>" in html
    assert _post(client, bid, "fill")[0] == 302
    blank.refresh_from_db()
    typed.refresh_from_db()
    assert _w(blank).value == Decimal("0.04") and "Waste-factor table" in str(_w(blank).source_ref)
    assert _w(typed).value == Decimal("0.10")  # a typed waste is never changed


@pytest.mark.django_db
def test_viewer_lists_intake_quote_packages(team: Team) -> None:  # noqa: F811
    sheet = _register(team, PLAN)
    scope.add_package(sheet.bid, "TRADE", "SAMPLE 7.4f trade package", by=team.manager)
    client = _client(team.estimator, team.estimator_secret)
    _open(client, sheet.bid)
    _post(client, sheet.bid, "package", prefix="MECH", scope_description="SAMPLE mechanical")
    html = client.get(reverse("takeoff_sheet_viewer", args=[sheet.bid.bid_id, sheet.pk]))
    text = html.content.decode()
    assert '<option value="MECH" selected>SAMPLE mechanical (MECH)</option>' in text
    assert "TRADE" not in text
