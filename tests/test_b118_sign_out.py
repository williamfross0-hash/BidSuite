"""B118: Sign out on every signed-in page (bsbugs BS-001; design 11.1). SAMPLE data only."""

import re

import pytest
from django.test import Client
from django.urls import reverse
from test_b11a_signin import _account, _full_sign_in, _password_step, _signed_in

from app.core import theme
from app.core.contracts import Role

pytestmark = pytest.mark.django_db
FORM = re.compile(
    r'<form id="sign-out" method="post" action="/accounts/logout/">'
    r'<input type="hidden" name="csrfmiddlewaretoken" value="(\w+)">'
)


def _one(html: str) -> str:
    """The page has exactly one Sign out form, before its content; returns the token."""
    found = FORM.findall(html)
    assert len(found) == 1 and html.count(">Sign out</button>") == 1
    assert "<main" not in html or html.index('id="sign-out"') < html.index("<main")
    return str(found[0])


def test_b118_every_kind_of_page_has_one_sign_out_for_both_roles() -> None:
    user, secret = _account("b118-user")
    client = Client()
    assert _full_sign_in(client, user, secret)
    for path in ("/", "/approvals/", "/bids/new/", "/help/", "/preferences/", "/search/?q=x"):
        page = client.get(path)
        assert page.status_code == 200, path
        _one(page.content.decode())
    refused = client.post(reverse("approvals"), {"item": "none"})
    assert refused.status_code == 400
    _one(refused.content.decode())
    for path, status in (("/administration/accounts/", 403), ("/no-such-page/", 404)):
        page = client.get(path)
        assert page.status_code == status, path
        _one(page.content.decode())

    admin, admin_secret = _account("b118-admin", role=Role.ADMINISTRATOR)
    office = Client()
    assert _full_sign_in(office, admin, admin_secret)
    for path in ("/administration/", "/administration/accounts/"):
        page = office.get(path)
        assert page.status_code == 200, path
        _one(page.content.decode())


def test_b118_the_button_signs_out_with_the_pages_own_token() -> None:
    user, secret = _account("b118-click")
    client = Client(enforce_csrf_checks=False)
    assert _full_sign_in(client, user, secret)
    token = _one(client.get("/").content.decode())
    client.handler.enforce_csrf_checks = True
    assert client.post(reverse("account_logout")).status_code == 403  # no token: refused
    assert _signed_in(client)
    done = client.post(reverse("account_logout"), {"csrfmiddlewaretoken": token})
    assert done.status_code == 302 and done["Location"] == reverse("account_login")
    assert not _signed_in(client)


def test_b118_sign_in_pages() -> None:
    """None before sign-in; exactly one while a new account sets up its authenticator."""
    client = Client()
    assert 'id="sign-out"' not in client.get(reverse("account_login")).content.decode()
    new, _ = _account("b118-new", totp=False)
    _password_step(client, new)
    page = client.get(reverse("mfa_activate_totp"))
    assert page.status_code == 200
    _one(page.content.decode())


def test_b118_the_bar_stays_in_view_and_is_not_printed() -> None:
    css = theme.stylesheet()
    rule = re.search(r"#top-bar \{([^}]*)\}", css)
    assert rule is not None and "position: sticky; top: 0" in rule.group(1)
    assert "#top-bar" in theme.PRINT_HIDDEN  # B126: the bar holds the button
    assert "#sign-out" in theme.PRINT_HIDDEN
