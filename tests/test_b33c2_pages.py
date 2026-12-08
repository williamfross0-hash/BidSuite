"""B33c2: service-quote working pages: T5-S lines, catalog steps, cleaning trials and
deliverables, and the bid wizard's service-quote choice (design 7.11 steps 1 and 3 to 5,
7.4b T5-S, 4D.3, 5.1, 11.2a). SAMPLE data only: no real customer, part, rate or price.

Done when: test_b33c2_lines_page (create and change a line, Unknown kept),
test_b33c2_catalog_pick_and_card_rate (Process and Test filled, card rate offered),
test_b33c2_trials_and_deliverables (trial recorded and linked, deliverables listed) and
test_b33c2_wizard_service_choice, through Django's test client.
"""

from datetime import timedelta
from decimal import Decimal
from typing import Any

import pytest
from django.test import Client
from django.urls import reverse
from django.utils import timezone
from test_b17b_wizard import _client
from test_b18a_steps import Team, _bid
from test_b33a_service_lines import FULL, TEXTS, _quote

from app.core import ratecards as rc
from app.core.companysettings import switch_work_type
from app.core.models import WorkType
from app.estimating.models import Bid
from app.rules.contracts import Marker
from app.rules.tracked import Tracked
from app.servicequote import catalog, lines
from app.servicequote.contracts import TEXT_COLUMNS, TRACKED_INPUTS, LineInputs
from app.servicequote.models import ServiceLine
from app.servicequote.workpages import parse_tracked

pytestmark = pytest.mark.django_db


@pytest.fixture
def team() -> Team:
    return Team()


def _url(name: str, bid: Bid, *args: str) -> str:
    return reverse(name, args=[bid.bid_id, *args])


def _form(**changes: str) -> dict[str, str]:
    """A whole line form: every text blank and every Tracked input blank (Unknown)."""
    data = {n: "" for n in TEXT_COLUMNS}
    for n in TRACKED_INPUTS:
        data |= {n: "", f"{n}_m": "", f"{n}_reason": ""}
    return data | changes


def _get(line: ServiceLine, name: str) -> Tracked:
    return lines.tracked(line, name)


def _line(bid: Bid, item_id: str) -> ServiceLine:
    return ServiceLine.objects.get(bid=bid, item_id=item_id)


def _card(team: Team, rows: list[tuple[str, str, str, str]]) -> None:
    """A SAMPLE all-units service process rate card in effect today."""
    data: dict[str, str] = {}
    for n, (process, test, unit, base) in enumerate(rows, 1):
        data |= {f"process_{n}": process, f"test_{n}": test, f"unit_{n}": unit, f"base_{n}": base}
    card = rc.lines_from_form("ServiceProcess", data, "SAMPLE")
    day = timezone.localdate() - timedelta(days=1)
    rc.save_card(
        team.admin, "ServiceProcess", None, "SAMPLE service card", day, None, card, "SAMPLE card"
    )


def test_b33c2_lines_page(team: Team) -> None:
    bid = _quote(team, "SAMPLE-B33C2-L")
    client = _client(team.estimator, team.estimator_secret)
    url = _url("service_quote_lines", bid)
    assert client.get(url).status_code == 200
    new = _form(
        part="SAMPLE manifold",
        process="Oxygen Clean",
        shop_field="Shop",
        quantity="12",
        labor_hours="3",
        labor_rate="40",
        mobilization_cost_m="Known zero",
        mobilization_cost_reason="SAMPLE shop job",
        crew_days_m="Not applicable",
        crew_days_reason="SAMPLE shop job",
    )
    response = client.post(url, new)
    assert response.status_code == 302, response.content
    line = _line(bid, "SVC-0001")
    assert _get(line, "labor_cost").value == Decimal("120")
    assert _get(line, "quantity").source_ref == "T5-S lines page"
    assert _get(line, "consumables_cost").marker is Marker.UNKNOWN  # blank kept Unknown
    assert _get(line, "line_total").marker is Marker.UNKNOWN  # Unknown spreads into AB
    assert _get(line, "mobilization_cost").marker is Marker.KNOWN_ZERO
    assert _get(line, "crew_days").marker is Marker.NOT_APPLICABLE
    page = client.get(url).content.decode()
    assert "SVC-0001" in page and "120" in page
    assert "Required Specification, Cleanliness Requirement, Test Pressure, Test Medium" in page

    # 5.1 refusals: no reason, a value on Not applicable, a plain 0, Not verified blank, text.
    edit = _url("service_quote_line", bid, "SVC-0001")
    for bad in (
        {"crew_days_m": "Not applicable", "crew_days_reason": ""},
        {"crew_days": "2", "crew_days_m": "Not applicable", "crew_days_reason": "SAMPLE"},
        {"packaging_cost": "0"},
        {"packaging_cost_m": "Not verified"},
        {"packaging_cost": "a lot"},
        {"process": "SAMPLE Dip"},
    ):
        refused = client.post(edit, new | bad)
        assert refused.status_code == 400 and b'id="errors"' in refused.content, bad
    assert client.get(edit).status_code == 200

    # Change: every value saved through save_line; Unknown stays Unknown; Not verified kept.
    changed = new | {
        "customer_spec": "SAMPLE-SPEC-2",
        "packaging_cost": "7.5",
        "packaging_cost_m": "Not verified",
        "packaging_cost_reason": "SAMPLE",
    }
    assert client.post(edit, changed).status_code == 302
    line = _line(bid, "SVC-0001")
    assert line.customer_spec == "SAMPLE-SPEC-2" and line.part == "SAMPLE manifold"
    assert _get(line, "packaging_cost").marker is Marker.NOT_VERIFIED
    assert _get(line, "consumables_cost").marker is Marker.UNKNOWN
    assert ServiceLine.objects.filter(bid=bid).count() == 1
    assert client.get(_url("service_quote_line", bid, "SVC-0404")).status_code == 404
    outsider = _client(team.outsider, team.outsider_secret)
    assert outsider.get(url).status_code == 403
    plain = _bid(team, "SAMPLE-B33C2-NOTSQ")  # a bid without a service-quote header
    assert client.get(_url("service_quote_lines", plain)).status_code == 404


def test_b33c2_parse_keeps_an_unchanged_source() -> None:
    card = Tracked(Decimal("95"), Marker.NONE, source_ref="Company rate card")
    assert parse_tracked({"labor_rate": "95"}, "labor_rate", card) is card
    typed = parse_tracked({"labor_rate": "96"}, "labor_rate", card)
    assert (typed.value, typed.source_ref) == (Decimal("96"), "T5-S lines page")
    assert parse_tracked({}, "labor_rate", card).marker is Marker.UNKNOWN


def test_b33c2_catalog_pick_and_card_rate(team: Team) -> None:
    catalog.seed_catalog(example_pack=True)
    bid = _quote(team, "SAMPLE-B33C2-C")
    item = lines.save_line(bid, None, LineInputs({"part": "SAMPLE tube"}, {}), by=team.estimator)
    client = _client(team.estimator, team.estimator_secret)
    url = _url("service_quote_catalog", bid)
    page = client.get(url).content.decode()
    assert "Oxygen cleaning" in page and "Hydrostatic testing" in page
    for step in ("Oxygen cleaning", "Hydrostatic testing"):
        response = client.post(url, {"action": "pick", "item_id": item, "step": step})
        assert response.status_code == 302 and response["Location"].endswith(f"?line={item}")
    line = _line(bid, item)
    assert (line.process, line.test_type, line.part) == (
        "Oxygen Clean",
        "Hydrostatic",
        "SAMPLE tube",
    )

    # No card row: the offer is Unknown and cannot be used.
    offer = client.get(f"{url}?line={item}").content.decode()
    assert (
        'id="offered-rate">Unknown' in offer
        and "has no row for Oxygen Clean | Hydrostatic" in offer
    )
    assert client.post(url, {"action": "use_rate", "item_id": item}).status_code == 400

    _card(team, [("Oxygen Clean", "Hydrostatic", "HR", "95"), ("Welding", "None", "EA", "10")])
    offer = client.get(f"{url}?line={item}").content.decode()
    assert 'id="offered-rate">95' in offer and "Company rate card: SAMPLE service card" in offer
    assert client.post(url, {"action": "use_rate", "item_id": item}).status_code == 302
    rate = _get(_line(bid, item), "labor_rate")
    assert (rate.value, rate.source_ref) == (Decimal("95"), "Company rate card")
    # Saving the line page unchanged keeps the card's source.
    edit = client.get(_url("service_quote_line", bid, item)).context
    form = _form(**{f["name"]: f["value"] for f in edit["texts"]})
    form |= {f["name"]: str(f["value"]) for f in edit["values"]}
    form |= {f"{f['name']}_m": f["marker"] for f in edit["values"]}
    form |= {f"{f['name']}_reason": f["reason"] for f in edit["values"]}
    assert client.post(_url("service_quote_line", bid, item), form).status_code == 302
    assert _get(_line(bid, item), "labor_rate").source_ref == "Company rate card"

    # A card row per EA is not a $/hr rate: Unknown with the reason.
    client.post(url, {"action": "pick", "item_id": item, "step": "Welding"})
    lines.save_line(
        bid, item, LineInputs({"process": "Welding", "test_type": "None"}, {}), by=team.estimator
    )
    assert "per EA, not per hour" in client.get(f"{url}?line={item}").content.decode()
    assert (
        client.post(url, {"action": "pick", "item_id": item, "step": "SAMPLE"}).status_code == 400
    )


def test_b33c2_trials_and_deliverables(team: Team) -> None:
    bid = _quote(team, "SAMPLE-B33C2-T")
    item = lines.save_line(bid, None, LineInputs(TEXTS, FULL), by=team.estimator)
    client = _client(team.estimator, team.estimator_secret)
    url = _url("service_quote_trials", bid)
    assert client.post(url, {"action": "record", "parts": ""}).status_code == 400
    done = client.post(url, {"action": "record", "parts": "SAMPLE 3 valve bodies"})
    assert done.status_code == 200 and b"TR-0001 recorded." in done.content
    trial: Any = catalog.trials(bid)[0]
    assert (trial.results, trial.process_proven) == ("", "")  # Unknown until recorded
    results = {
        "action": "results",
        "trial_id": "TR-0001",
        "results": "SAMPLE passed",
        "process_proven": "SAMPLE oxygen clean, 2 passes",
    }
    assert client.post(url, results).status_code == 200
    trial = catalog.trials(bid)[0]
    assert trial.process_proven == "SAMPLE oxygen clean, 2 passes"
    assert client.post(url, results | {"trial_id": "TR-0099"}).status_code == 400
    link = client.post(url, {"action": "link", "item_id": item, "trial_id": "TR-0001"})
    assert link.status_code == 200
    line = _line(bid, item)
    assert line.trial_id == "TR-0001" and line.documentation == "CoC; FAI"  # rest kept
    assert _get(line, "line_total").value == Decimal("305")
    assert (
        client.post(url, {"action": "link", "item_id": item, "trial_id": "TR-0099"}).status_code
        == 400
    )
    page = client.get(url).content.decode()
    assert "SAMPLE passed" in page and item in page

    deliverables = client.get(_url("service_quote_deliverables", bid))
    text = deliverables.content.decode()
    assert deliverables.status_code == 200 and "CoC; FAI" in text and "15" in text
    quote_page = client.get(_url("service_quote", bid)).content.decode()
    for name in ("service_quote_lines", "service_quote_catalog", "service_quote_trials"):
        assert _url(name, bid) in quote_page
    assert (
        _url("service_quote_deliverables", bid)
        in client.get(_url("service_quote_release", bid)).content.decode()
    )


def test_b33c2_wizard_service_choice(team: Team) -> None:
    client: Client = _client(team.estimator, team.estimator_secret)
    response = client.post(reverse("bid_new"), {"path": "service"})
    assert response.status_code == 302 and response["Location"] == reverse("service_quote_new")
    assert client.get(response["Location"]).status_code == 200
    switch_work_type(team.admin, WorkType.SERVICE, False, "SAMPLE construction only")
    assert client.post(reverse("bid_new"), {"path": "service"}).status_code == 200
