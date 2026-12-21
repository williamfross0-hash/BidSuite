"""Local-account sign-in rules (design 4A sign-in security, 4B sign-in row, 11.1).

Built on django-allauth (account + mfa, authenticator app only). This module adds:
- PasswordRuleValidator: 11.1 password rule (minimum length from the install, never < 16).
- LocalAccountBackend: password sign-in only for local accounts the sign-in mode allows,
  never for locked accounts.
- AccountAdapter: no self sign-up; lockout counting; break-glass alert; counter reset.
- SignInPolicyMiddleware: only the sign-in pages BidSuite uses are reachable, idle and
  session-end timeouts, and authenticator-app enrolment before any other page.
- B113: first authenticator enrolment right after a password sign-in does not ask for the
  password a second time (the sign-in itself is the recent authentication).
- B110: a local account whose password an Administrator or the installer set
  (must_change_password) reaches only Change password after enrolment; ChangePasswordForm
  refuses the same password again; the change clears the flag and is an audit event.
"""

import time
from collections.abc import Callable
from typing import Any

from allauth.account import app_settings as account_settings
from allauth.account.adapter import DefaultAccountAdapter
from allauth.account.auth_backends import AuthenticationBackend
from allauth.account.authentication import get_authentication_records
from allauth.account.forms import ChangePasswordForm as AllauthChangePasswordForm
from allauth.account.signals import password_changed
from allauth.core import context as allauth_context
from allauth.mfa.models import Authenticator
from allauth.mfa.signals import authentication_failed as mfa_authentication_failed
from django.conf import settings
from django.contrib.auth import get_user_model, logout
from django.contrib.auth.base_user import AbstractBaseUser
from django.core.exceptions import ValidationError
from django.db.models import F
from django.dispatch import receiver
from django.http import Http404, HttpRequest, HttpResponse, HttpResponseRedirect
from django.urls import Resolver404, resolve, reverse
from django.utils import timezone

from app.config.signin import SecurityProfile, SignInMode, SignInPolicy
from app.core.access import is_administrator
from app.core.audit import audit_context, record_event
from app.core.models import AccountKind, AuditKind, Outcome

# allauth pages BidSuite uses. Every other allauth page (self sign-up, e-mail password
# reset, e-mail management, login by code, removing the authenticator) answers 404:
# 4A gives creating accounts and resetting passwords and MFA to Administrators.
ALLOWED_ACCOUNT_PAGES = frozenset(
    {
        "account_login",
        "account_logout",
        "account_inactive",
        "account_reauthenticate",
        "account_change_password",  # B110: local accounts only (see the middleware)
        "mfa_authenticate",
        "mfa_reauthenticate",
        "mfa_index",
        "mfa_activate_totp",
    }
)
# B11b: SSO pages, reachable only when the sign-in mode is sso or both. allauth's
# connections page (linking a provider to an existing account) stays 404: 11.1 "a person
# never has both kinds".
SSO_PAGES = frozenset(
    {
        "openid_connect_login",
        "openid_connect_callback",
        "socialaccount_login_error",
        "socialaccount_login_cancelled",
    }
)
# Pages a signed-in local account without an authenticator app may still open.
ENROLMENT_PAGES = frozenset(
    {"account_logout", "account_reauthenticate", "mfa_activate_totp", "mfa_index"}
)
# B110: pages a local account that must change its password may still open.
CHANGE_PASSWORD_PAGES = frozenset(
    {"account_logout", "account_reauthenticate", "account_change_password"}
)


def policy() -> SignInPolicy:
    value: SignInPolicy = settings.BIDSUITE_SIGNIN
    return value


class PasswordRuleValidator:
    """11.1: at least N characters (N from the install, never below 16), with at least one
    upper-case letter, one lower-case letter, one number and one special character.

    TODO(design): 11.1 does not define "special character"; here it is any character that is
    not a letter or a number.
    """

    def validate(self, password: str, user: AbstractBaseUser | None = None) -> None:
        problems: list[str] = []
        minimum = policy().password_min_length
        if len(password) < minimum:
            problems.append(f"at least {minimum} characters")
        if not any(c.isupper() for c in password):
            problems.append("an upper-case letter")
        if not any(c.islower() for c in password):
            problems.append("a lower-case letter")
        if not any(c.isdigit() for c in password):
            problems.append("a number")
        if all(c.isalnum() for c in password):
            problems.append("a special character")
        if problems:
            raise ValidationError(
                "The password needs " + ", ".join(problems) + ".", code="password_rule"
            )

    def get_help_text(self) -> str:
        return (
            f"At least {policy().password_min_length} characters, with an upper-case letter, "
            "a lower-case letter, a number and a special character."
        )


def password_sign_in_allowed(user: Any, rules: SignInPolicy) -> bool:
    """Whether this account may sign in with a password under the install's sign-in mode.

    Local accounts only (an SSO account never signs in with a local password), active,
    not locked. In SSO mode only break-glass accounts, and only on the Enclave profile.
    TODO(design): 11.1 Standard profile recommends "two local Administrator accounts" but
    does not say whether they may sign in when the mode is SSO only; here they may not.
    """
    if user.account_kind != AccountKind.LOCAL or not user.is_active:
        return False
    if user.locked_at is not None:
        return False
    if rules.local_password_sign_in:
        return True
    return (
        rules.mode is SignInMode.SSO
        and rules.profile is SecurityProfile.ENCLAVE
        and bool(user.break_glass)
    )


class LocalAccountBackend(AuthenticationBackend):  # type: ignore[misc]  # allauth is untyped
    """allauth's backend, refusing password sign-in that password_sign_in_allowed() refuses.

    A refused correct password looks like a wrong one and counts toward lockout.
    """

    def authenticate(self, request: HttpRequest | None, **credentials: Any) -> Any:
        user = super().authenticate(request, **credentials)
        if user is not None and not password_sign_in_allowed(user, policy()):
            return None
        return user


def _record_failure(user_ids: Any) -> None:
    """Add one failed sign-in; lock accounts that reach the install's lockout count.

    Unlocking is an Administrator action (unlock_account); there is no timed unlock.
    """
    users = get_user_model().objects.filter(pk__in=user_ids)
    users.update(failed_sign_ins=F("failed_sign_ins") + 1)
    limit = policy().lockout_failures
    for user in users.filter(failed_sign_ins__gte=limit, locked_at__isnull=True):
        user.locked_at = timezone.now()
        user.save(update_fields=["locked_at"])
        record_event(
            AuditKind.LOCKOUT,
            f"account locked after failed sign-ins: person {user.pk}",
            person=user.pk,
            outcome=Outcome.REFUSED,
            detail={"failures": limit},
            warning=True,
        )


def _first_enrolment_after_password(request: HttpRequest) -> bool:
    """A signed-in local account with no authenticator app yet, whose password sign-in in
    this session was within allauth's reauthentication timeout (B113)."""
    user = request.user
    if not user.is_authenticated or getattr(user, "account_kind", None) != AccountKind.LOCAL:
        return False
    if Authenticator.objects.filter(user=user, type=Authenticator.Type.TOTP).exists():
        return False
    signed_in = [
        record
        for record in get_authentication_records(request, user)
        if record.get("method") == "password"
    ]
    if not signed_in:
        return False
    age = time.time() - float(signed_in[-1]["at"])
    timeout: int = account_settings.REAUTHENTICATION_TIMEOUT
    return 0 <= age < timeout


class AccountAdapter(DefaultAccountAdapter):  # type: ignore[misc]  # allauth is untyped
    def is_open_for_signup(self, request: HttpRequest) -> bool:
        return False  # 11.1: local accounts are created only by an Administrator.

    def authentication_failed(self, request: HttpRequest, **credentials: Any) -> None:
        username = credentials.get("username")
        person = ""
        if username:
            ids = get_user_model().objects.filter(username__iexact=username).values("pk")
            person = ",".join(str(row["pk"]) for row in ids)
            _record_failure(ids)
        record_event(
            AuditKind.SIGN_IN_FAILED,
            f"failed password sign-in for {username!r}",
            person=person,
            outcome=Outcome.REFUSED,
            detail={"method": "password", "username": username or ""},
        )

    def is_reauthentication_required(self, *, app: str, **kwargs: Any) -> bool:
        """B113: allauth counts only an explicit re-entry of the password as recent, so a
        local account sent to authenticator enrolment by SignInPolicyMiddleware was asked
        for the password it had just typed. Enrolment of the first authenticator app within
        allauth's reauthentication window of the password sign-in needs no re-entry; every
        other sensitive page keeps allauth's rule."""
        request = allauth_context.request
        if (
            app == "allauth.mfa"
            and request is not None
            and _first_enrolment_after_password(request)
        ):
            return False
        return bool(super().is_reauthentication_required(app=app, **kwargs))

    def get_password_change_redirect_url(self, request: HttpRequest) -> str:
        return reverse(settings.LOGIN_REDIRECT_URL)  # B110: on to My Bids after the change

    def login(self, request: HttpRequest, user: AbstractBaseUser) -> None:
        super().login(request, user)
        get_user_model().objects.filter(pk=user.pk).update(failed_sign_ins=0)
        now = int(time.time())
        request.session["bidsuite_signed_in_at"] = now
        request.session["bidsuite_last_seen"] = now
        kind = str(getattr(user, "account_kind", ""))
        if getattr(user, "break_glass", False):
            # TODO(design): 11.1 "every use raises an alert and an audit entry": the audit
            # entry is written; the alert channel is not designed (WARNING log line only).
            record_event(
                AuditKind.BREAK_GLASS,
                f"BREAK-GLASS sign-in: person {user.pk}",
                person=user.pk,
                warning=True,
            )
        record_event(
            AuditKind.SIGN_IN, f"sign-in: person {user.pk}", person=user.pk, detail={"kind": kind}
        )


class ChangePasswordForm(AllauthChangePasswordForm):  # type: ignore[misc]  # allauth is untyped
    """B110: the new password must differ from the current one (the 11.1 rule applies)."""

    def clean_oldpassword(self) -> str:
        """A wrong current password counts toward the 11.1 lockout, as at sign-in."""
        try:
            return str(super().clean_oldpassword())
        except ValidationError:
            _record_failure([self.user.pk])
            record_event(
                AuditKind.SIGN_IN_FAILED,
                f"wrong current password on Change password: person {self.user.pk}",
                person=self.user.pk,
                outcome=Outcome.REFUSED,
                detail={"method": "change password"},
            )
            raise

    def clean(self) -> Any:
        data = super().clean()
        old, new = self.cleaned_data.get("oldpassword"), self.cleaned_data.get("password1")
        if old and new and old == new:
            given = getattr(self.user, "must_change_password", False)
            self.add_error(
                "password1",
                "Choose a new password, not the one you were given."
                if given
                else "Choose a password different from your current one.",
            )
        return data


@receiver(password_changed, dispatch_uid="bidsuite_b110_password_changed")
def _password_changed(sender: Any, request: HttpRequest, user: Any, **kwargs: Any) -> None:
    """B110: the person changed their own password; the first-sign-in flag is cleared."""
    forced = bool(getattr(user, "must_change_password", False))
    if forced:
        user.must_change_password = False
        user.save(update_fields=["must_change_password"])
    record_event(
        AuditKind.ACCOUNT_CHANGE,
        f"password changed by the account holder: person {user.pk}",
        person=user.pk,
        detail={"change": "password changed", "account": str(user.pk),
                "first sign-in change": "yes" if forced else "no"},
    )  # fmt: skip


@receiver(mfa_authentication_failed)
def _mfa_code_failed(sender: Any, user: AbstractBaseUser, **kwargs: Any) -> None:
    """A wrong authenticator-app code is a failed sign-in (11.1 lockout)."""
    _record_failure([user.pk])
    record_event(
        AuditKind.SIGN_IN_FAILED,
        f"failed authenticator code: person {user.pk}",
        person=user.pk,
        outcome=Outcome.REFUSED,
        detail={"method": "authenticator code"},
    )


def unlock_account(admin: Any, user: Any) -> None:
    """An active Administrator clears a lockout (accepted proposal, B11 question 8)."""
    from app.core.contracts import NotPermitted

    if not is_administrator(admin):
        raise NotPermitted("only an active Administrator unlocks an account")
    with audit_context(person=str(admin.pk)):
        user.locked_at = None
        user.failed_sign_ins = 0
        user.save(update_fields=["locked_at", "failed_sign_ins"])
        record_event(
            AuditKind.ADMIN_ACTION,
            f"account unlocked: person {user.pk} by person {admin.pk}",
            person=admin.pk,
            detail={"action": "unlock account", "account": str(user.pk)},
        )


def signin_context(request: HttpRequest) -> dict[str, Any]:
    """Template context: the install's sign-in policy (which sign-in choices to show)."""
    from app.core.installsettings import mfa_waived

    return {"bidsuite_signin": policy(), "bidsuite_mfa_waived": mfa_waived()}


def _page_name(request: HttpRequest) -> str | None:
    try:
        return resolve(request.path_info).url_name
    except Resolver404:
        return None


class SignInPolicyMiddleware:
    """Runs after AuthenticationMiddleware and allauth's AccountMiddleware.

    TODO(design): 11.1 "idle session lock": treated as session end (sign in again with
    password and authenticator code), accepted proposal, B11 question 4.
    TODO(design): 4A/11.1 do not say how a local account first enrols its authenticator
    app; here the first password sign-in reaches only the enrolment page.
    """

    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        name = _page_name(request)
        accounts_prefix = request.path_info.startswith("/accounts/")
        allowed = name in ALLOWED_ACCOUNT_PAGES or (name in SSO_PAGES and policy().sso_sign_in)
        if accounts_prefix and not allowed:
            raise Http404
        user = request.user
        if (
            name == "account_change_password"
            and user.is_authenticated
            and (
                getattr(user, "account_kind", None) != AccountKind.LOCAL
                or getattr(user, "break_glass", False)
            )
        ):
            # SSO accounts change passwords with their provider; break-glass passwords stay
            # sealed under the emergency-access procedure (11.1).
            raise Http404
        if user.is_authenticated:
            rules = policy()
            now = int(time.time())
            started = int(request.session.get("bidsuite_signed_in_at", now))
            last = int(request.session.get("bidsuite_last_seen", now))
            if (
                now - last > rules.idle_minutes * 60
                or now - started > rules.session_end_minutes * 60
            ):
                who = user.pk
                logout(request)
                record_event(
                    AuditKind.SESSION_END,
                    f"session ended by timeout: person {who}",
                    person=who,
                    detail={"reason": "idle or end time"},
                )
                return HttpResponseRedirect(f"{reverse('account_login')}?next={request.path}")
            request.session["bidsuite_signed_in_at"] = started
            request.session["bidsuite_last_seen"] = now
            from app.core.installsettings import mfa_waived

            needs_enrolment = (
                getattr(user, "account_kind", None) == AccountKind.LOCAL
                and not mfa_waived()  # B116: Test mode only
                and not Authenticator.objects.filter(
                    user=user, type=Authenticator.Type.TOTP
                ).exists()
            )
            if needs_enrolment and name not in ENROLMENT_PAGES:
                return HttpResponseRedirect(reverse("mfa_activate_totp"))
            if (
                not needs_enrolment
                and getattr(user, "must_change_password", False)
                and name not in CHANGE_PASSWORD_PAGES
            ):
                return HttpResponseRedirect(reverse("account_change_password"))
        return self.get_response(request)
