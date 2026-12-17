"""B93: Administration -> Accounts (design 4A "Manage users", 11.1 account controls and the
account-review report, flagged after a set period without sign-in). SAMPLE data only."""

from datetime import timedelta

import pytest
from allauth.mfa.models import Authenticator
from django.test import Client
from django.urls import reverse
from django.utils import timezone
from test_b11a_signin import PASSWORD, _account
from test_b17b_wizard import _client

from app.core import accounts, installsettings
from app.core.contracts import NotPermitted, Role
from app.core.models import AuditEvent, DesignationGrant, DownloadLog, User

NEW = "Sample-NewAcct-Passw0rd!"  # noqa: S105  # pragma: allowlist secret (SAMPLE test password)


@pytest.mark.django_db
def test_b93_admin_creates_and_manages_an_account() -> None:
    admin, secret = _account("b93-admin", role=Role.ADMINISTRATOR)
    other_admin, _ = _account("b93-admin2", role=Role.ADMINISTRATOR)
    user, user_secret = _account("b93-user")
    assert Client().get(reverse("accounts")).status_code == 302
    assert _client(user, user_secret).get(reverse("accounts")).status_code == 403
    client = _client(admin, secret)
    page = client.get(reverse("accounts"))
    assert page.status_code == 200 and b"sample-b93-user" in page.content
    form = {"username": "sample-b93-new", "name": "SAMPLE Person", "email": "",
            "role": "User", "password": "short"}  # fmt: skip  # pragma: allowlist secret
    assert client.post(reverse("accounts"), form).status_code == 400
    made = client.post(reverse("accounts"), form | {"password": NEW})
    assert made.status_code == 302
    new = User.objects.get(username="sample-b93-new")
    assert (new.role, new.account_kind, new.first_name) == ("User", "Local", "SAMPLE")
    assert new.check_password(NEW)
    assert client.post(reverse("accounts"), form | {"password": NEW}).status_code == 400
    url = reverse("account_detail", args=[new.pk])
    assert client.post(url, {"action": "grant", "designation": "Bid Manager"}).status_code == 302
    grant = DesignationGrant.objects.get(user=new, revoked_at__isnull=True)
    assert grant.designation == "Bid Manager"
    assert client.post(url, {"action": "revoke", "grant": "x"}).status_code == 400
    assert client.post(url, {"action": "revoke", "grant": grant.pk}).status_code == 302
    assert not DesignationGrant.objects.filter(user=new, revoked_at__isnull=True).exists()
    weak = {"action": "password", "password": "weak", "reason": "x"}  # pragma: allowlist secret
    assert client.post(url, weak).status_code == 400
    reset = {"action": "password", "password": NEW + "x", "reason": "SAMPLE forgot"}
    assert client.post(url, reset).status_code == 302
    new.refresh_from_db()
    assert new.check_password(NEW + "x")
    assert client.post(url, {"action": "disable", "reason": ""}).status_code == 400
    assert client.post(url, {"action": "disable", "reason": "SAMPLE left"}).status_code == 302
    assert b"open sessions were ended" in client.get(url + "?done=disabled").content
    new.refresh_from_db()
    assert not new.is_active
    assert client.post(url, {"action": "enable", "reason": "SAMPLE back"}).status_code == 302
    own = reverse("account_detail", args=[admin.pk])
    assert b"cannot disable your own" in client.post(own, {"action": "disable",
                                                            "reason": "x"}).content  # fmt: skip
    # MFA reset removes the authenticator and ends the person's sessions.
    user_client = _client(user, user_secret)
    assert user_client.get(reverse("preferences")).status_code == 200
    assert Authenticator.objects.filter(user=user).exists()
    accounts.reset_mfa(admin, user, "SAMPLE lost phone")
    assert not Authenticator.objects.filter(user=user).exists()
    assert user_client.get(reverse("preferences")).status_code == 302  # signed out
    with pytest.raises(NotPermitted, match="own"):
        accounts.reset_mfa(admin, admin, "SAMPLE")
    glass, _ = _account("b93-glass", role=Role.ADMINISTRATOR, break_glass=True)
    with pytest.raises(NotPermitted, match="installer"):
        accounts.reset_password(admin, glass, NEW, "SAMPLE")
    with pytest.raises(NotPermitted, match="start with"):
        accounts.create_local(admin, username="-sample", name="", email="", role="User",
                              password=NEW)  # fmt: skip
    with pytest.raises(NotPermitted, match="already exists"):
        accounts.create_local(admin, username="SAMPLE-B93-NEW", name="", email="",
                              role="User", password=NEW)  # fmt: skip
    # Last active Administrator: other_admin can be disabled, then admin cannot be.
    accounts.set_active(admin, other_admin, False, "SAMPLE")
    User.objects.filter(pk=glass.pk).update(is_active=False)  # SAMPLE: no break-glass left
    other_admin.is_active = True
    with pytest.raises(NotPermitted, match="last active"):
        accounts.set_active(other_admin, admin, False, "SAMPLE")
    with pytest.raises(NotPermitted):
        accounts.create_local(user, username="sample-x", name="", email="", role="User",
                              password=NEW)  # fmt: skip
    changes = [e.detail for e in AuditEvent.objects.filter(kind="Account change")]
    assert {"local account created", "account disabled", "password reset", "MFA reset"} <= {
        d.get("change") for d in changes
    }
    assert NEW not in str(changes) and PASSWORD not in str(changes)


@pytest.mark.django_db
def test_b93_flagged_after_period_and_review_export() -> None:
    admin, secret = _account("b93-flag-admin", role=Role.ADMINISTRATOR)
    idle, _ = _account("b93-idle")
    recent, _ = _account("b93-recent")
    gone, _ = _account("b93-gone", active=False)
    now = timezone.now()
    User.objects.filter(pk__in=[idle.pk, gone.pk]).update(last_login=now - timedelta(days=40))
    User.objects.filter(pk__in=[recent.pk, admin.pk]).update(last_login=now - timedelta(days=2))
    assert not any(r.flagged for r in accounts.review())  # period not set: nothing flagged
    installsettings.save_account_flag(admin, "30", "SAMPLE SSP period")
    flagged = {r.account.username for r in accounts.review() if r.flagged}
    assert flagged == {"sample-b93-idle"}
    client = _client(admin, secret)
    response = client.get(reverse("account_review_csv"))
    assert response.status_code == 200
    text = response.content.decode()
    assert text.startswith("User name,Name,Kind,Role,Active,Locked,Last sign-in (UTC)")
    assert response["Cache-Control"] == "no-store"
    idle_line = next(line for line in text.splitlines() if line.startswith("sample-b93-idle,"))
    assert idle_line.endswith(",Yes")
    assert DownloadLog.objects.filter(file_ref="account-review", outcome="Allowed").exists()
    page = client.get(reverse("accounts")).content
    assert b"Flagged: no sign-in for 30 days" in page
    settings_page = client.post(reverse("install_settings"), {
        "section": "accounts", "flag_days": "0", "reason": "SAMPLE"})  # fmt: skip
    assert settings_page.status_code == 400
