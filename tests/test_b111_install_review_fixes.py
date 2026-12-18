"""B111: fixes from the v1.0.0 install review (2026-12-18). No page links a person to a page
their role cannot open (4A): Help shows Walkthroughs only to Users (walkthroughs run on
practice bids, which Administrators cannot open); the Defaults page and a bid's missing company
inputs link Administrator-only settings pages for Administrators only. The accounts page says a
new person chooses their own password (B110). SAMPLE accounts only."""

import pytest
from django.urls import reverse
from test_b17b_wizard import _client
from test_b18a_steps import Team, _bid
from test_b18a_steps import team as team  # noqa: F401 (fixture)

from app.core import help as helptopics
from app.core.access import grant_designation
from app.core.contracts import Designation

pytestmark = pytest.mark.django_db


def test_b111_help_hides_walkthroughs_from_administrators(team: Team) -> None:
    helptopics.seed_help()
    admin = _client(team.admin, team.admin_secret)
    page = admin.get(reverse("help")).content.decode()
    assert 'id="walkthroughs-link"' not in page
    assert "only Users can open" in page
    assert admin.get(reverse("walkthroughs")).status_code == 403  # unchanged rule (4A)

    user = _client(team.estimator, team.estimator_secret)
    page = user.get(reverse("help")).content.decode()
    assert 'id="walkthroughs-link"' in page and reverse("walkthroughs") in page
    assert user.get(reverse("walkthroughs")).status_code == 200


def test_b111_accounts_page_mentions_own_password(team: Team) -> None:
    admin = _client(team.admin, team.admin_secret)
    page = admin.get(reverse("accounts")).content.decode()
    assert "then chooses their own password" in page


ADMIN_ONLY = ("cost_codes", "thresholds", "timing", "role_defaults")


def test_b111_users_get_no_admin_only_links(team: Team) -> None:
    # A Compliance Officer may view the Defaults page and the thresholds (B15c6a plan Q5), not
    # the cost-code, timing, bonding, licence or rate-card pages, which are Administrator-only.
    grant_designation(team.admin, team.estimator, Designation.COMPLIANCE_OFFICER)
    user = _client(team.estimator, team.estimator_secret)
    page = user.get(reverse("defaults")).content.decode()
    assert "Cost-code system" in page and "Timing settings" in page
    for name in ("cost_codes", "timing", "bonding", "licences"):
        assert f'href="{reverse(name)}"' not in page, name
        assert user.get(reverse(name)).status_code == 403  # the rule itself is unchanged
    assert f'href="{reverse("thresholds")}"' in page  # Compliance Officers may open it

    admin = _client(team.admin, team.admin_secret)
    page = admin.get(reverse("defaults")).content.decode()
    for name in ("cost_codes", "thresholds", "timing", "bonding", "licences"):
        assert f'href="{reverse(name)}"' in page, name

    bid = _bid(team, "SAMPLE-B111")
    page = user.get(reverse("bid_page", args=[bid.bid_id])).content.decode()
    section = page.split('id="missing-inputs"', 1)[1].split("</section>", 1)[0]
    assert "Administrator" in section  # company inputs are listed, owned by an Administrator
    for name in ADMIN_ONLY:
        assert f'href="{reverse(name)}"' not in section, name
