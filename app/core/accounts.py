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
B110: a new or reset password must be changed by the person at the next sign-in, right
after authenticator enrolment (Bill's decision, 2026-12-18; 11.1 is silent on it). Until
then SignInPolicyMiddleware opens only the Change password page.
SSO accounts: an Administrator may disable and enable one here; at its next sign-in the
SSO groups, role and MFA claim are checked again (B11b), and leaving the groups disables it.
Break-glass accounts are managed by the installer: this page refuses to disable them or to
reset their password or authenticator. Self-service password and authenticator changes are
on the person's own MFA page, not here. Disabling an account or resetting its authenticator
ends its open sessions. AI second review (not a human review) findings fixed in B93.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta

from allauth.mfa.models import Authenticator
from django.contrib.auth.password_validation import validate_password
from django.contrib.sessions.models import Session
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import IntegrityError, transaction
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
FORMULA_START = ("=", "+", "-", "@", "\t", "\r")
MAX_NAME = 150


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


def _reason(reason: str) -> str:
    reason = reason.strip()
    if not reason:
        raise NotPermitted("give a reason")
    return reason


def _not_self_or_glass(by: User, account: User, what: str) -> None:
    if account.pk == by.pk:
        raise NotPermitted(f"change your own {what} on your own account page, not here")
    if account.break_glass:
        raise NotPermitted("break-glass accounts are managed by the installer")


def end_sessions(account: User) -> int:
    """Sign the account out everywhere (database sessions)."""
    ended = 0
    for session in Session.objects.filter(expire_date__gt=timezone.now()).iterator():
        if str(session.get_decoded().get("_auth_user_id", "")) == str(account.pk):
            session.delete()  # not change-logged: a session, not a record
            ended += 1
    return ended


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
    if username.startswith(FORMULA_START):
        raise NotPermitted("user name: start with a letter or a number")
    if username.startswith("sso-"):
        raise NotPermitted("user names starting with sso- are kept for SSO accounts")
    if User.objects.filter(username__iexact=username).exists():
        raise NotPermitted("an account with this user name already exists")
    if role not in (Role.USER.value, Role.ADMINISTRATOR.value):
        raise NotPermitted("choose the role User or Administrator")
    name = name.strip()
    if len(name) > 2 * MAX_NAME or name.startswith(FORMULA_START):
        raise NotPermitted(f"full name: up to {2 * MAX_NAME} characters, starting with a letter")
    email = email.strip()
    if email:
        try:
            validate_email(email)
        except ValidationError:
            raise NotPermitted("enter a valid email address or leave it blank") from None
    user = User(username=username, email=email, role=role, account_kind=AccountKind.LOCAL)
    user.first_name, _, user.last_name = name.partition(" ")
    if len(user.first_name) > MAX_NAME or len(user.last_name) > MAX_NAME:
        raise NotPermitted(f"full name: each part up to {MAX_NAME} characters")
    _password(password, user)
    user.set_password(password)
    user.must_change_password = True  # B110
    try:
        with transaction.atomic(), audit_context(person=person_id(by), reason="account created"):
            user.save()
            _event(by, user, "local account created", role=role,
                   credential="password set by an Administrator")  # fmt: skip
    except IntegrityError:
        raise NotPermitted("an account with this user name already exists") from None
    return user


def set_active(by: User, account: User, active: bool, reason: str) -> None:
    """Disable (never delete) or enable an account, with a reason."""
    _admin(by)
    reason = _reason(reason)
    if account.is_active == active:
        raise NotPermitted("the account is already " + ("enabled" if active else "disabled"))
    if not active:
        if account.pk == by.pk:
            raise NotPermitted("you cannot disable your own account")
        if account.break_glass:
            raise NotPermitted("break-glass accounts are managed by the installer")
    with transaction.atomic(), audit_context(person=person_id(by), reason=reason):
        if not active and account.role == Role.ADMINISTRATOR.value:
            # Lock the active Administrators so two cannot disable each other at once.
            admins = list(
                User.objects.select_for_update()
                .filter(role=Role.ADMINISTRATOR.value, is_active=True, locked_at__isnull=True)
                .exclude(pk=account.pk)
            )
            if not admins:
                raise NotPermitted("the last active Administrator cannot be disabled")
        account.is_active = active
        account.save(update_fields=["is_active"])
        _event(by, account, "account enabled" if active else "account disabled", reason=reason)
    if not active:
        end_sessions(account)


def reset_password(by: User, account: User, password: str, reason: str) -> None:
    _admin(by)
    reason = _reason(reason)
    if account.account_kind != AccountKind.LOCAL:
        raise NotPermitted("SSO accounts sign in through the provider; no password here")
    _not_self_or_glass(by, account, "password")
    _password(password, account)
    account.set_password(password)
    account.must_change_password = True  # B110
    with transaction.atomic(), audit_context(person=person_id(by), reason=reason):
        account.save(update_fields=["password", "must_change_password"])
        _event(by, account, "password reset", reason=reason,
               credential="password set by an Administrator")  # fmt: skip
    end_sessions(account)


def reset_mfa(by: User, account: User, reason: str) -> int:
    """Remove the account's authenticator app; it enrols again at next sign-in. Its open
    sessions end."""
    _admin(by)
    reason = _reason(reason)
    if account.account_kind != AccountKind.LOCAL:
        raise NotPermitted("SSO accounts use the provider's MFA")
    _not_self_or_glass(by, account, "authenticator app")
    with transaction.atomic(), audit_context(person=person_id(by), reason=reason):
        removed, _ = Authenticator.objects.filter(user=account).delete()  # not change-logged: audit
        _event(by, account, "MFA reset", reason=reason, removed=str(removed))
    end_sessions(account)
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
        designations = tuple(held.get(user.pk, ())) if user.is_active else ()
        rows.append(ReviewRow(user, user.last_login, designations, flagged))
    return rows
