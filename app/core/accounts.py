"""Administration -> Accounts: manage users (design 4A System rights "Manage users (create,
disable, reset password and MFA, grant designations)", 11.1 account controls; block B93).

create_local() makes a local account (only when the install's sign-in mode allows local
accounts); the person enrols an authenticator app at first sign-in (SignInPolicyMiddleware).
set_active() disables or enables an account (never deleted). reset_password() sets a new
password under the 11.1 rule; reset_mfa() removes the account's authenticator so the person
enrols again at next sign-in. Designations use access.grant_designation/revoke_designation,
unlocking signin.unlock_account. review() is the 11.1 account-review report (active accounts,
last sign-in, designations) with the "flagged after a set period without sign-in" mark; the
period is the install setting "Account flag days" (blank = not set, nothing flagged).

TODO(design): 11.1 gives no length for the period without sign-in; it is an install setting
an Administrator sets after install (no default).
TODO(design): 11.1 does not say whether a new or reset password must be changed at first
sign-in; the Administrator gives it to the person, who signs in with it and enrols MFA.
TODO(design): SSO accounts come and go with their groups (11.1); this page can disable one
but not enable it again (it is enabled again only through SSO, B11b). Break-glass accounts
are managed by the installer: the page refuses to disable them.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta

from allauth.mfa.models import Authenticator
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import transaction
from django.utils import timezone

from app.core import installsettings
from app.core.access import is_administrator, person_id
from app.core.audit import audit_context, record_event
from app.core.contracts import NotPermitted, Role
from app.core.models import (
    AccountKind,
    AuditKind,
    DesignationGrant,
    InstallSettingKey,
    User,
)

USERNAME_CHARS = frozenset("abcdefghijklmnopqrstuvwxyz0123456789.-_")


def _admin(by: User) -> None:
    if not is_administrator(by):
        raise NotPermitted("only an Administrator manages accounts")


def _event(by: User, account: User, change: str, **detail: str) -> None:
    record_event(
        AuditKind.ACCOUNT_CHANGE,
        f"{change}: person {account.pk} by person {by.pk}",
        person=by.pk,
        detail={"change": change, "account": str(account.pk), **detail},
    )


def _password(password: str, user: User) -> None:
    try:
        validate_password(password, user)
    except ValidationError as error:
        raise NotPermitted(" ".join(error.messages)) from None


def local_accounts_allowed() -> bool:
    from app.core.signin import policy  # noqa: PLC0415 (signin imports allauth adapters)

    return bool(policy().local_password_sign_in)


def create_local(
    by: User, *, username: str, name: str, email: str, role: str, password: str
) -> User:
    """A new local account with one 4A role. Designations are granted afterwards."""
    _admin(by)
    if not local_accounts_allowed():
        raise NotPermitted("the install's sign-in mode does not allow local accounts")
    username = username.strip().lower()
    if not username or not set(username) <= USERNAME_CHARS or len(username) > 150:
        raise NotPermitted("user name: letters, numbers, dots, dashes and underscores only")
    if username.startswith("sso-"):
        raise NotPermitted("user names starting with sso- are kept for SSO accounts")
    if User.objects.filter(username=username).exists():
        raise NotPermitted("an account with this user name already exists")
    if role not in (Role.USER.value, Role.ADMINISTRATOR.value):
        raise NotPermitted("choose the role User or Administrator")
    email = email.strip()
    if email:
        try:
            validate_email(email)
        except ValidationError:
            raise NotPermitted("enter a valid email address or leave it blank") from None
    user = User(username=username, email=email, role=role, account_kind=AccountKind.LOCAL)
    user.first_name, _, user.last_name = name.strip().partition(" ")
    _password(password, user)
    user.set_password(password)
    with transaction.atomic(), audit_context(person=person_id(by), reason="account created"):
        user.save()
        _event(by, user, "local account created", role=role)
    return user


def set_active(by: User, account: User, active: bool, reason: str) -> None:
    """Disable (never delete) or enable an account, with a reason."""
    _admin(by)
    reason = reason.strip()
    if not reason:
        raise NotPermitted("give a reason")
    if account.is_active == active:
        raise NotPermitted("the account is already " + ("enabled" if active else "disabled"))
    if not active:
        if account.pk == by.pk:
            raise NotPermitted("you cannot disable your own account")
        if account.break_glass:
            raise NotPermitted("break-glass accounts are managed by the installer")
        others = User.objects.filter(role=Role.ADMINISTRATOR.value, is_active=True)
        if account.role == Role.ADMINISTRATOR.value and others.exclude(pk=account.pk).count() < 1:
            raise NotPermitted("the last active Administrator cannot be disabled")
    elif account.account_kind == AccountKind.SSO:
        raise NotPermitted("an SSO account is enabled again through its SSO groups")
    account.is_active = active
    with transaction.atomic(), audit_context(person=person_id(by), reason=reason):
        account.save(update_fields=["is_active"])
        _event(by, account, "account enabled" if active else "account disabled", reason=reason)


def reset_password(by: User, account: User, password: str) -> None:
    _admin(by)
    if account.account_kind != AccountKind.LOCAL:
        raise NotPermitted("SSO accounts sign in through the provider; no password here")
    _password(password, account)
    account.set_password(password)
    with transaction.atomic(), audit_context(person=person_id(by), reason="password reset"):
        account.save(update_fields=["password"])
        _event(by, account, "password reset")


def reset_mfa(by: User, account: User) -> int:
    """Remove the account's authenticator app; it enrols again at next sign-in."""
    _admin(by)
    if account.account_kind != AccountKind.LOCAL:
        raise NotPermitted("SSO accounts use the provider's MFA")
    with transaction.atomic():
        removed, _ = Authenticator.objects.filter(user=account).delete()
        _event(by, account, "MFA reset", removed=str(removed))
    return int(removed)


def flag_days() -> int | None:
    """The install setting "Account flag days"; None when not set (nothing is flagged)."""
    value = installsettings.current(InstallSettingKey.ACCOUNT_FLAG_DAYS)
    return int(value) if value.isdigit() and int(value) > 0 else None


@dataclass(frozen=True)
class ReviewRow:
    account: User
    last_sign_in: datetime | None
    designations: tuple[str, ...]
    flagged: bool


def review(now: datetime | None = None) -> list[ReviewRow]:
    """Every account with last sign-in and designations; an active account is flagged when
    it has not signed in (since it was made, if never) for the set period."""
    now = now or timezone.now()
    days = flag_days()
    held: dict[int, list[str]] = {}
    for grant in DesignationGrant.objects.filter(revoked_at__isnull=True).order_by("designation"):
        held.setdefault(grant.user_id, []).append(grant.designation)
    rows = []
    for user in User.objects.order_by("username"):
        since = user.last_login or user.date_joined
        flagged = bool(days and user.is_active and since < now - timedelta(days=days))
        rows.append(ReviewRow(user, user.last_login, tuple(held.get(user.pk, ())), flagged))
    return rows
