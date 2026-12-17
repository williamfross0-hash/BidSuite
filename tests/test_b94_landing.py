"""B94: where people land after sign-in (found in the demo run, 2026-12-17). SAMPLE data only."""

from __future__ import annotations

import pytest
from django.conf import settings
from django.urls import reverse
from test_b11a_signin import _account
from test_b17b_wizard import _client

from app.core.contracts import Role

pytestmark = pytest.mark.django_db


def test_b94_sign_in_lands_on_my_bids() -> None:
    assert reverse(settings.LOGIN_REDIRECT_URL) == reverse("home")
    client = _client(*_account("b94-user"))
    assert client.get(reverse("home")).status_code == 200


def test_b94_administrator_is_sent_to_administration() -> None:
    client = _client(*_account("b94-admin", role=Role.ADMINISTRATOR))
    response = client.get(reverse("home"))
    assert response.status_code == 302
    assert response["Location"] == reverse("administration")


def test_b94_signed_out_home_still_asks_for_sign_in(client: object) -> None:
    from django.test import Client

    response = Client().get(reverse("home"))
    assert response.status_code == 302
    assert reverse("account_login") in response["Location"]
