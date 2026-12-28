"""Block B84c: start a new bid from a past bid, third part – the pages (design 7.3c, 4D.2,
11.2a): "Copy from a past bid", the version picker with group ticks, the wizard pre-filled
from copyfrom.copy_answers and confirmed screen by screen, Start bid through
copyfrom.start_copy, "copied from" / "copied to" and confirming copied values.
SAMPLE data only."""

from typing import Any

import pytest
from django.test import Client
from django.urls import reverse
from test_b17b_wizard import _client
from test_b18a_steps import Team, _bid
from test_b20a_estimate import team as team
from test_b60a_bid_records import _sub_bid
from test_b61b_phases import _submitted
from test_b84a_copy import CUI_FCI, _footprint, _latest
from test_b84b_groups import _source

from app.estimating import copygroups, steps
from app.estimating.copyfrom import DEFAULT_GROUPS
from app.estimating.models import (
    Bid,
    BidCopy,
    BidStep,
    CopiedRow,
    EstimateLine,
    Risk,
    StepApproval,
)
from app.rules.status import BidStatus

pytestmark = pytest.mark.django_db

NEW = {  # what 7.3c never copies: asked anew on the Bid basics screen (SAMPLE)
    "project_id": "SAMPLE-P84C",
    "name": "SAMPLE copied bid",
    "procurement_phase": "RFP",
    "price_required": "default",
    "due_date": "2027-06-01",
    "due_time": "14:00",
    "due_tz": "America/New_York",
}


def _post_data(initial: dict[str, Any]) -> dict[str, Any]:
    """The shown starting values as the browser would post them back."""
    data: dict[str, Any] = {}
    for key, value in initial.items():
        if value is True:
            data[key] = "on"
        elif value not in (False, None):
            data[key] = value
    return data


def _walk(
    client: Client, source: Bid, bid_no: str, groups: Any = None, categories: Any = None
) -> Any:
    """Copy from the past bid through the pages, confirming each pre-filled screen."""
    picker = client.get(reverse("bid_copy"))
    assert picker.status_code == 200
    version = _latest(source)
    assert str(version.version_id) in picker.content.decode()
    chosen = list(DEFAULT_GROUPS if groups is None else groups)
    answer = client.post(
        reverse("bid_copy"), {"version": str(version.version_id), "groups": chosen}
    )
    assert answer["Location"].split("?")[0].endswith("/bids/new/basics/")  # BS-056: ?draft=

    screen = "basics"
    while True:
        page = client.get(reverse("bid_start_screen", args=[screen]))
        assert page.status_code == 200 and 'id="copying"' in page.content.decode()
        form = page.context["form"]
        if screen == "parties":  # the formset's starting rows, as the browser posts them
            rows = form.rows.forms
            data: dict[str, Any] = {"row-TOTAL_FORMS": len(rows), "row-INITIAL_FORMS": len(rows)}
            for n, row in enumerate(rows):
                data |= {f"row-{n}-{k}": v for k, v in _post_data(row.initial).items()}
        else:
            data = _post_data(dict(form.initial))
        if screen == "basics":
            assert data["owner_agency"] == source.owner_agency  # pre-filled from the past bid
            data |= NEW | {"bid_no": bid_no}
        if screen == "categories" and categories is not None:
            data = {"categories": categories} if categories else {"none_apply": "on"}
        response = client.post(reverse("bid_start_screen", args=[screen]), data)
        if screen == "team" or response.status_code != 302:
            return response
        screen = response["Location"].split("?")[0].rstrip("/").rsplit("/", 1)[-1]


def test_at_e14_copy_resets_progress_through_the_pages(team: Team) -> None:
    """AT-E14 through the pages: a bid copied from a SUBMITTED bid starts at step 0, HOLD,
    with no approvals; both bid pages show the copy; the past bid is unchanged."""
    source, _ = _submitted(team, "SAMPLE-B84C-S1")
    assert source.status == "SUBMITTED"
    before = _footprint(source)
    client = _client(team.estimator, team.estimator_secret)

    response = _walk(client, source, "SAMPLE-B84C-N1")
    new = Bid.objects.get(bid_no="SAMPLE-B84C-N1")
    assert response["Location"].endswith(f"/bids/{new.bid_id}/")
    assert new.status == BidStatus.HOLD.value
    assert set(steps.states(new).values()) == {"not_started"}
    assert not BidStep.objects.filter(bid=new).exists()
    assert not StepApproval.objects.filter(bid=new).exists()
    assert BidCopy.objects.get(new_bid=new).groups == list(DEFAULT_GROUPS)
    assert _footprint(source) == before

    new_page = client.get(reverse("bid_page", args=[new.bid_id])).content.decode()
    assert 'id="copied-from"' in new_page and "SAMPLE-B84C-S1" in new_page
    old_page = client.get(reverse("bid_page", args=[source.bid_id])).content.decode()
    assert 'class="copied-to"' in old_page and "SAMPLE-B84C-N1" in old_page
    assert _footprint(source) == before  # opening the pages changes nothing either


def test_at_e15_what_is_copied_through_the_pages(team: Team) -> None:
    """AT-E15 through the pages: risk prompts are not ticked by default; copied values
    are Not verified until a person on the bid team confirms them."""
    source = _source(team, "SAMPLE-B84C-S2")
    before = _footprint(source)
    client = _client(team.estimator, team.estimator_secret)
    picker = client.get(reverse("bid_copy")).content.decode()
    assert 'value="risk">' in picker and 'value="risk" checked' not in picker
    assert 'value="estimate" checked' in picker

    assert _walk(client, source, "SAMPLE-B84C-N2").status_code == 302
    new = Bid.objects.get(bid_no="SAMPLE-B84C-N2")
    assert not Risk.objects.filter(bid=new).exists()  # unticked by default
    line = EstimateLine.objects.get(bid=new)
    assert line.marker == "Not verified"
    assert getattr(line, "qty").marker.value == "Unknown"  # noqa: B009
    assert _footprint(source) == before

    waiting = copygroups.unconfirmed(new)
    assert waiting and all(r.provenance == "CopiedFromBid" for r in waiting)
    page = client.get(reverse("bid_copied", args=[new.bid_id]))
    assert page.status_code == 200
    assert f"Copied values to confirm ({len(waiting)})" in page.content.decode()
    first = waiting[0]
    assert client.post(reverse("bid_copied", args=[new.bid_id]), {"row": str(first.row_id)})[
        "Location"
    ].endswith(f"/bids/{new.bid_id}/copied/")
    first.refresh_from_db()
    assert first.confirmed_by == team.estimator and first.confirmed_at is not None
    assert len(copygroups.unconfirmed(new)) == len(waiting) - 1
    again = client.post(reverse("bid_copied", args=[new.bid_id]), {"row": str(first.row_id)})
    assert again.status_code == 400  # already confirmed
    assert CopiedRow.objects.filter(bid=new).count() >= len(waiting)  # never deleted

    outsider = _client(team.outsider, team.outsider_secret)
    assert outsider.get(reverse("bid_copied", args=[new.bid_id])).status_code == 403
    assert outsider.post(reverse("bid_copied", args=[new.bid_id]), {"row": "x"}).status_code == 403


def test_at_e16_copy_keeps_markings_through_the_pages(team: Team) -> None:
    """AT-E16 through the pages: the copy needs access to the past bid and cannot set the
    new bid's information categories below the past bid's markings."""
    source = _bid(team, "SAMPLE-B84C-S3", categories=CUI_FCI)
    version = _latest(source)

    outsider = _client(team.outsider, team.outsider_secret)
    assert str(version.version_id) not in outsider.get(reverse("bid_copy")).content.decode()
    refused = outsider.post(
        reverse("bid_copy"), {"version": str(version.version_id), "groups": ["basics"]}
    )
    assert refused.status_code == 403

    client = _client(team.estimator, team.estimator_secret)
    lowered = _walk(client, source, "SAMPLE-B84C-N3", categories=["CUI"])
    assert lowered.status_code == 400
    assert "cannot be lower" in lowered.content.decode()
    assert not Bid.objects.filter(bid_no="SAMPLE-B84C-N3").exists()

    kept = _walk(client, source, "SAMPLE-B84C-N4")  # the copied categories, confirmed
    assert kept.status_code == 302
    new = Bid.objects.get(bid_no="SAMPLE-B84C-N4")
    assert set(new.categories.values_list("category", flat=True)) == {c.value for c in CUI_FCI}


def test_b84c_primes_pre_filled_and_confirmed(team: Team) -> None:
    """7.3c bid basics "the primes or partners": the parties screen starts from the past
    bid's primes, and the new bid gets them once the screen is confirmed."""
    source = _sub_bid(team, "SAMPLE-B84C-S5")
    client = _client(team.estimator, team.estimator_secret)
    assert _walk(client, source, "SAMPLE-B84C-N5", groups=["basics"]).status_code == 302
    new = Bid.objects.get(bid_no="SAMPLE-B84C-N5")
    assert set(new.primes.values_list("prime_name", "scope_offered")) == set(
        source.primes.values_list("prime_name", "scope_offered")
    )
    assert BidCopy.objects.get(new_bid=new).groups == ["basics"]
