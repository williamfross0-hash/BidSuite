"""B55c2: the "Use ROM as plug" dialog and the plug summary (design 7.4g §6 and §10, 4D.5
G-13, 11.2a). SAMPLE data only.

The SAMPLE bid is B55b's `_bid` (B54a's `_sample` with MP-EST-0001 in the sub's package
PK-SUB; SAMPLE threshold tiers: below 10 000 the Pricing Approver, from 10 000 the
Authorized Official) and its Plug ROM `_plug_rom` (likely 10 000, high 12 000: exposure
2 000). The Bid Manager, Pricing Approver and Authorized Official of B18a's Team keep no
authenticator secret, so `_signed` gives each a fresh SAMPLE one to sign in with.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from decimal import Decimal

import pytest
from allauth.mfa.models import Authenticator
from allauth.mfa.totp.internal.auth import TOTP, generate_totp_secret
from django.test import Client
from django.urls import reverse
from test_b17b_wizard import _client
from test_b18a_steps import Team
from test_b19a_grids import _file
from test_b21a_markups import team as team  # noqa: PLC0414
from test_b55b_plug import DEADLINE, _bid, _cutoff, _past, _plug_rom, _use

from app.core.models import User
from app.estimating import romestimate as r
from app.estimating import romplug
from app.estimating.acceptance import Outcome
from app.estimating.models import Bid, EstimateLine, RomEstimate, RomLine, RomPlug
from app.rules.tracked import Marker, Tracked

pytestmark = pytest.mark.django_db


def _signed(user: User) -> Client:
    """A signed-in client for a SAMPLE account whose authenticator secret was not kept."""
    Authenticator.objects.filter(user=user).delete()
    secret = generate_totp_secret()
    TOTP.activate(user, secret)
    return _client(user, secret)


def _url(rom: RomEstimate) -> str:
    return reverse("bid_rom_plug", args=[rom.bid.bid_id, rom.rom_id])


def _page(client: Client, rom: RomEstimate) -> str:
    response = client.get(_url(rom))
    assert response.status_code == 200
    return response.content.decode()


def _bid_page(client: Client, bid: Bid) -> str:
    response = client.get(reverse("bid_page", args=[bid.bid_id]))
    assert response.status_code == 200
    page = response.content.decode()
    holds = page.split('id="hold-reasons"', 1)[1].split("</section>", 1)[0]
    return holds  # the plug summary sits next to the HOLD reasons


def _use_form(team: Team, **values: str) -> dict[str, str]:
    data = {"action": "use", "item_id": "MP-EST-0001", "risk_id": "RK-PLUG-1",
            "risk_owner": str(team.estimator.pk), "open_item_owner": str(team.lead.pk),
            "deadline": DEADLINE.isoformat()}  # fmt: skip
    return data | values


def test_b55c2_dialog_refuses_before_cutoff_then_creates_plug(team: Team) -> None:
    """7.4g §6 1: before the quote cutoff (here Unknown: no T3 row) the dialog refuses the
    plug on the page until the Bid Manager allows it with an evidence file; then the
    estimator creates the plug (T9 row, open item, T5 sub_cost) from the page."""
    bid = _bid(team, "SAMPLE-B55C2-1")
    rom = _plug_rom(bid, team)
    estimator = _client(team.estimator, team.estimator_secret)

    assert "No plugs on this bid" in _bid_page(estimator, bid)
    tab = estimator.get(reverse("bid_rom", args=[bid.bid_id])).content.decode()
    assert f'href="{_url(rom)}">Use ROM as plug</a>' in tab

    page = _page(estimator, rom)
    assert '<dd id="cutoff"><strong>Unknown</strong>' in page
    assert "Allow this plug before the quote cutoff" in page
    assert "<fieldset disabled>" in page and "Bid Manager can allow a plug" in page
    assert "Download" not in page  # internal (AT-ROM8)

    refused = estimator.post(_url(rom), _use_form(team))  # straight to "use": refused
    assert refused.status_code == 400 and "a plug needs the Bid Manager" in refused.content.decode()
    assert not RomPlug.objects.filter(bid=bid).exists()
    file = _file(bid, "SAMPLE early plug approval.pdf", team.estimator)
    refused = estimator.post(_url(rom), {"action": "early", "file_id": str(file.pk)})
    assert refused.status_code == 400 and "only the bid" in refused.content.decode()

    # A T3 cutoff still in the future: "Not yet".
    _cutoff(bid, team, datetime.now() + timedelta(days=3))  # noqa: DTZ005
    assert "<strong>Not yet</strong>" in _page(estimator, rom)

    manager = _signed(team.manager)
    page = _page(manager, rom)
    assert "<fieldset>" in page and 'value="early"' in page
    no_file = manager.post(_url(rom), {"action": "early", "file_id": ""})
    assert no_file.status_code == 400 and "evidence file" in no_file.content.decode()
    done = manager.post(_url(rom), {"action": "early", "file_id": str(file.pk)})
    assert done.status_code == 302

    page = _page(estimator, rom)
    assert 'value="use"' in page and "Allowed before the quote cutoff" in page
    bad = estimator.post(_url(rom), _use_form(team, deadline="15/01/2027"))
    assert bad.status_code == 400 and "YYYY-MM-DD" in bad.content.decode()
    bad = estimator.post(_url(rom), _use_form(team, risk_owner=str(team.outsider.pk)))
    assert bad.status_code == 400 and "bid team" in bad.content.decode()
    assert estimator.post(_url(rom), _use_form(team)).status_code == 302

    plug = RomPlug.objects.get(bid=bid, rom_id=rom.rom_id)
    assert (plug.item_id, plug.risk_id, plug.open_item_owner) == (
        "MP-EST-0001",
        "RK-PLUG-1",
        team.lead,
    )
    sub: Tracked = getattr(EstimateLine.objects.get(bid=bid, item_id="MP-EST-0001"), "sub_cost")  # noqa: B009
    assert (sub.value, sub.marker) == (Decimal("10000"), Marker.NOT_VERIFIED)
    page = _page(estimator, rom)
    assert "no Pricing Approver approval record for its current figures" in page
    assert (
        "Approve the plug" in page and "waiting for: Authorized Official, Pricing Approver" in page
    )
    tab = estimator.get(reverse("bid_rom", args=[bid.bid_id])).content.decode()
    assert f'href="{_url(rom)}">Plug approvals</a>' in tab

    holds = _bid_page(estimator, bid)
    assert "1 plug · total plug exposure 2000" in holds and "1 still held by G-13" in holds
    assert "G-13 Plug approval" in holds  # its HOLD reason, beside the summary


def test_b55c2_approvals_recorded_on_the_page_until_g13_passes(team: Team) -> None:
    """7.4g §6 3, 5.4: the Pricing Approver and the tier's approver (10 000 → Authorized
    Official) record their approvals on the page; G-13 then passes and the bid page shows
    the plug count and exposure with nothing held."""
    bid = _bid(team, "SAMPLE-B55C2-2")
    _cutoff(bid, team, _past())
    rom = _plug_rom(bid, team)
    _use(rom, team)
    file = _file(bid, "SAMPLE plug approval.pdf", team.estimator)

    estimator = _client(team.estimator, team.estimator_secret)
    refused = estimator.post(_url(rom), {"action": "approve", "file_id": str(file.pk)})
    assert refused.status_code == 400 and "only the bid" in refused.content.decode()

    pricing = _signed(team.pricing)
    page = _page(pricing, rom)
    assert "Needed for the current figures: Authorized Official, Pricing Approver" in page
    assert "<fieldset>" in page and 'value="approve"' in page
    assert (
        pricing.post(_url(rom), {"action": "approve", "file_id": str(file.pk)}).status_code == 302
    )
    page = _page(pricing, rom)
    assert "Recorded for the current figures: Pricing Approver" in page
    assert "no Authorized Official approval record" in page
    assert "waiting for: Authorized Official" in page  # disabled for the Pricing Approver now
    again = pricing.post(_url(rom), {"action": "approve", "file_id": str(file.pk)})
    assert again.status_code == 400  # once per figure, shown on the page

    official = _signed(team.official)
    assert (
        official.post(_url(rom), {"action": "approve", "file_id": str(file.pk)}).status_code == 302
    )
    page = _page(official, rom)
    assert "Plug approved" in page and "G-13 Passed" in page
    assert romplug.gate(bid).outcome is Outcome.PASSED
    rom.refresh_from_db()
    assert rom.status == "Accepted"

    holds = _bid_page(estimator, bid)
    assert "1 plug · total plug exposure 2000" in holds and "still held" not in holds
    assert "G-13 Plug approval" not in holds


def test_b55c2_carry_new_figure_and_materiality_unknown(team: Team) -> None:
    """After a recompute the dialog's one action is "Carry the new figure"; the new figure
    then needs new approvals. A bid with no threshold tiers shows materiality Unknown."""
    other = _bid(team, "SAMPLE-B55C2-3b", tiers=False)  # started before any tiers exist
    bid = _bid(team, "SAMPLE-B55C2-3")
    _cutoff(bid, team, _past())
    rom = _plug_rom(bid, team, "5000", "6000")
    _use(rom, team)
    line = RomLine.objects.get(bid=bid, rom_id=rom.rom_id, line_no=1)
    setattr(line, "unit_cost_likely", Tracked(Decimal("5500"), Marker.NONE, "SAMPLE call 2"))  # noqa: B010
    line.save()
    r.recompute(rom, by=team.estimator)
    rom.refresh_from_db()
    assert getattr(rom, "total_likely").value == Decimal("5500")  # noqa: B009

    estimator = _client(team.estimator, team.estimator_secret)
    page = _page(estimator, rom)
    assert 'value="carry"' in page and "Carry the new figure into the estimate" in page
    assert estimator.post(_url(rom), {"action": "carry"}).status_code == 302
    sub: Tracked = getattr(EstimateLine.objects.get(bid=bid, item_id="MP-EST-0001"), "sub_cost")  # noqa: B009
    assert sub.value == Decimal("5500")
    assert 'value="approve"' in _page(estimator, rom)
    assert estimator.post(_url(rom), {"action": "nothing"}).status_code == 400

    _cutoff(other, team, _past())
    unknown = _plug_rom(other, team, "5000", "6000")
    _use(unknown, team, "RK-PLUG-2")
    page = _page(estimator, unknown)
    assert "materiality Unknown: no approval threshold tiers on the bid" in page
    summary = _bid_page(estimator, other)
    assert "1 plug · total plug exposure 1000" in summary
