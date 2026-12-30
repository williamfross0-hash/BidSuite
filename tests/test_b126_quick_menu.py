"""B126, B128: the quick menu, the top bar and hold links (design 11.2a; bsbugs BS-005, BS-013).
SAMPLE data only."""

import re
from datetime import UTC, datetime, timedelta

import pytest
from django.test import Client
from django.urls import URLPattern, URLResolver, get_resolver, reverse
from test_b17b_wizard import _client
from test_b18a_steps import Team, _accept, _bid
from test_b18a_steps import team as team

from app.estimating import grids, navigation, steps
from app.estimating.evaluation import evaluation_for
from app.estimating.models import Bid

pytestmark = pytest.mark.django_db
_MENU = re.compile(r'<nav id="quick-menu".*?</nav>', re.DOTALL)
_LINK = re.compile(r'<a href="([^"]+)"')

# Addresses that are not pages to choose from a menu: downloads, data for scripts, actions of
# a page's own buttons, and the pages every page already links (search, top bar).
NOT_PAGES = {
    "healthz", "stylesheet", "audit_export", "search", "tip_dismiss", "undo", "account_review_csv",
    "bid_file_download", "bid_documents_zip", "bid_library_copy", "bid_grid_new", "bid_grid_row",
    "bid_grid_export", "bid_grid_cell", "bid_grid_draft", "bid_grid_views", "bid_start_step",
    "bid_workbook_download", "bid_raw_data_download", "bid_cost_workbook",
    "bid_buyout_download", "bid_buyout_upload",
    "default_request_action", "threshold_action",
    "rom_action", "takeoff_sheet_measurements", "takeoff_workbook_download",
    "takeoff_export_xml", "takeoff_export_summary", "takeoff_feed_csv",
    "takeoff_tool_set_export", "takeoff_asset",
    "bid_price_tools",
}  # fmt: skip


def _menu(client: Client, url: str, status: int = 200) -> str:
    page = client.get(url)
    assert page.status_code == status, url
    html = page.content.decode()
    found = _MENU.findall(html)
    assert len(found) == 1, url
    assert html.index('id="top-bar"') < html.index('id="quick-menu"')
    return str(found[0])


def _links(menu: str) -> list[str]:
    return [u for u in _LINK.findall(menu) if not u.startswith("#")]


def _own_names() -> set[str]:
    """Every BidSuite URL name (allauth's sign-in pages left out)."""
    found: set[str] = set()

    def walk(patterns: list[URLPattern | URLResolver]) -> None:
        for p in patterns:
            if isinstance(p, URLResolver):
                if str(p.pattern) != "accounts/":
                    walk(p.url_patterns)
            elif p.name:
                found.add(p.name)

    walk(get_resolver().url_patterns)
    return found


def test_b126_every_page_has_a_place_in_the_menu() -> None:
    """A page added without a menu entry (or a parent page) fails here."""
    placed = {"home", "approvals", "notifications", "administration", "bid_page", "bid_new",
              "bid_copy", "service_quote_new", "practice_bids", "library", "reports",
              "report_schedules", "help", "preferences", "usability", "ask_ai",
              "walkthroughs"}  # fmt: skip
    for group in (*navigation.BID, navigation.SERVICE, *navigation.SETTINGS):
        placed |= {p.name.partition(":")[0] for p in group.pages}
    placed |= set(navigation.PARENTS)
    assert _own_names() - placed - NOT_PAGES == set()
    registers = {p.grid for g in navigation.BID for p in g.pages if p.grid}
    assert registers == set(grids.GRIDS)  # every register grid too
    assert set(navigation.PARENTS.values()) <= placed


def test_b126_every_link_opens_for_each_role(team: Team) -> None:
    """The menu offers no page the person is refused: each link answers 200."""
    bid = _bid(team, "SAMPLE-B126-A")
    people = [
        (team.estimator, team.estimator_secret),
        (team.lead, team.lead_secret),
        (team.admin, team.admin_secret),
    ]
    for user, secret in people:
        client = _client(user, secret)
        start = "administration" if user == team.admin else "home"
        menu = _menu(client, reverse(start))
        links = _links(menu)
        assert len(links) == len(set(links)), "a page is listed twice"
        for url in links:
            assert client.get(url).status_code == 200, (user.username, url)
    assert str(bid.bid_id) not in menu  # Administrators open no bid (4A)


def test_b126_the_bid_stays_in_the_menu_and_marks_the_page(team: Team) -> None:
    bid = _bid(team, "SAMPLE-B126-B")
    client = _client(team.estimator, team.estimator_secret)
    page = reverse("bid_page", args=[bid.bid_id])
    client.get(page)
    assert "Last bid you worked on" in _menu(client, reverse("library"))
    url = reverse("bid_grid", args=[bid.bid_id, "estimate"])
    menu = _menu(client, url)
    assert "This bid" in menu and f'<a href="{url}" aria-current="page">' in menu
    assert menu.count('aria-current="page"') == 1
    group = re.search(r'<details class="menu-group"( open)? data-group="estimate"', menu)
    assert group is not None and group.group(1)
    one_row = _menu(client, reverse("bid_grid_new", args=[bid.bid_id, "estimate"]))
    assert f'<a href="{url}" aria-current="page">' in one_row
    takeoff = re.search(r'data-group="takeoff".*?</summary>', menu, re.DOTALL)
    assert takeoff is not None and "Your role" in takeoff.group(0)  # step 4: the Estimator
    release = re.search(r'data-group="release".*?</summary>', menu, re.DOTALL)
    assert release is not None and "Your role" not in release.group(0)


def test_b126_refused_pages_have_a_way_on_and_show_nothing_of_the_bid(team: Team) -> None:
    bid = _bid(team, "SAMPLE-B126-SECRET")
    outsider = _client(team.outsider, team.outsider_secret)
    page = reverse("bid_page", args=[bid.bid_id])
    menu = _menu(outsider, page, 403)
    assert "SAMPLE-B126-SECRET" not in menu and str(bid.bid_id) not in menu
    assert f'href="{reverse("home")}"' in menu
    assert 'id="quick-menu"' in outsider.get("/no-such-page/").content.decode()
    assert 'id="quick-menu"' not in Client().get(reverse("account_login")).content.decode()


def test_b126_documents_and_upload_name_the_bid(team: Team) -> None:
    """BS-013: the pages named the bid by its UUID and had no link back."""
    bid = _bid(team, "SAMPLE-B126-DOC")
    client = _client(team.estimator, team.estimator_secret)
    for name in ("bid_documents", "bid_file_upload"):
        main = client.get(navigation.bid_url(bid, name)).content.decode().split("<main", 1)[1]
        assert f'<a href="{reverse("bid_page", args=[bid.bid_id])}">{bid.name}</a>' in main
        assert f"Bid {bid.bid_id}" not in main


def test_b128_holds_link_to_the_page_that_clears_them(team: Team) -> None:
    """BS-013: a gate's "Go to" link opens the page that clears it, not the gate table; holds
    of later steps are folded."""
    bid = _bid(team, "SAMPLE-B126-HOLD", due_utc=datetime.now(UTC) + timedelta(days=30))
    holds = {h.text.split(" ", 1)[0]: h for h in evaluation_for(bid).hold_reasons}
    for gate, target in navigation.GATE_PAGES.items():
        if gate in holds:
            if gate == "G-4" and navigation.payment_unknown(bid):
                target = navigation.FACTS_PAGE  # B134: the payment type itself is missing
            assert navigation.hold_place(bid, holds[gate]).url == navigation.bid_url(bid, target)
    client = _client(team.estimator, team.estimator_secret)
    page = client.get(reverse("bid_page", args=[bid.bid_id])).content.decode()
    now, later = page.split('id="holds-later"', 1)
    assert "Step 0 " in now.split('id="hold-reasons"', 1)[1]
    release = navigation.bid_url(bid, "bid_grid:release")
    assert f'<a href="{release}">Go to Release checklist</a>' in later.split("</details>", 1)[0]
    assert f'href="{reverse("takeoff_page", args=[bid.bid_id])}">Takeoff</a>' in page
    for ref in re.findall(r'href="(/bids/[^"#]+)"', later.split("</details>", 1)[0]):
        assert client.get(ref).status_code == 200, ref


def test_b128_the_current_step_is_marked(team: Team) -> None:
    bid = _bid(team, "SAMPLE-B126-STEP")
    assert _accept(team, bid, 0).ok
    steps.start_step(bid.bid_id, 1, by=str(team.estimator.pk))
    client = _client(team.estimator, team.estimator_secret)
    page = client.get(reverse("bid_page", args=[bid.bid_id])).content.decode()
    assert re.search(r'<li id="step-1" data-state="in_progress" class="is-current">', page)
    assert page.count('class="is-current"') == 1
    assert Bid.objects.get(pk=bid.pk).status == bid.status  # a page view changes nothing
