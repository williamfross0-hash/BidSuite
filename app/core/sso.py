"""SSO sign-in through OpenID Connect (design 11.1 Sign-in and Lifecycle, 4A, 4B sign-in row).

Built on allauth's openid_connect provider, configured from the install values
(app.config.signin.SsoSettings). SocialAccountAdapter.pre_social_login() runs after the
provider has returned a valid ID token and before anyone is signed in. It refuses:
- any SSO sign-in when the install's sign-in mode is local;
- an ID token whose issuer is not the install's issuer;
- a token without the MFA claim value, when the install names one (11.1, mechanism
  Not verified);
- an account that is local (11.1: a person never has both kinds) or disabled;
- a person in no BidSuite group (an existing account is disabled, never deleted), or in
  the Administrators group and a department group (accepted proposals, B11b Q4, Q5).
Otherwise it sets the role from the groups and syncs designations from the groups
(grants marked revoked, never deleted). Events go to the audit log (B12), writes carry the
change-log source "SSO groups".

TODO(design): 11.1 "disabling a user in Entra ID ends their BidSuite access at next
sign-in": groups are read only at sign-in; a session already open runs until its idle or
end time (no background sync with the provider, accepted proposal B11b Q8).
TODO(design): 11.1 "flagged after a set period without sign-in": not built (later block).
"""

import hashlib
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from allauth.core.exceptions import ImmediateHttpResponse
from allauth.socialaccount.adapter import DefaultSocialAccountAdapter
from django.conf import settings
from django.contrib import messages
from django.db import transaction
from django.http import HttpRequest, HttpResponseRedirect
from django.urls import reverse
from django.utils import timezone

from app.config.signin import SsoSettings
from app.core.audit import audit_context, record_event
from app.core.contracts import Designation, Role
from app.core.models import AccountKind, AuditKind, DesignationGrant, GrantSource, Outcome, User
from app.core.signin import policy

SSO_SOURCE = "SSO groups"


def sso_settings() -> SsoSettings | None:
    value: SsoSettings | None = settings.BIDSUITE_SSO
    return value


@dataclass(frozen=True)
class GroupAccess:
    """What a person's SSO groups give: a role and designations, or a refusal reason."""

    role: Role | None
    designations: frozenset[Designation]
    refusal: str | None = None


def _claim_values(claims: Mapping[str, Any], name: str) -> frozenset[str]:
    value = claims.get(name)
    if isinstance(value, str):
        return frozenset({value})
    if isinstance(value, list):
        return frozenset(v for v in value if isinstance(v, str))
    return frozenset()


def access_from_groups(sso: SsoSettings, groups: Iterable[str]) -> GroupAccess:
    """Map group values from the token to a 4A role and designations (4A, 11.1)."""
    held = frozenset(groups)
    departments = [d for d, g in sso.department_groups.items() if g in held]
    if sso.admin_group in held and departments:
        return GroupAccess(None, frozenset(), "in the Administrators group and a department group")
    if sso.admin_group in held:
        return GroupAccess(Role.ADMINISTRATOR, frozenset())
    if not departments:
        return GroupAccess(None, frozenset(), "in no BidSuite group")
    designations: frozenset[Designation] = frozenset().union(
        *(sso.department_designations.get(d, frozenset()) for d in departments)
    )
    return GroupAccess(Role.USER, designations)


def mfa_claim_present(sso: SsoSettings, claims: Mapping[str, Any]) -> bool:
    """11.1: "checks the sign-in token for MFA where the tenant supplies that claim".

    With no MFA claim named at install, nothing is checked (accepted proposal, B11b Q7).
    The claim may hold one value or a list (for example "amr"); Not verified per tenant.
    """
    if sso.mfa_claim is None:
        return True
    return sso.mfa_value in _claim_values(claims, sso.mfa_claim)


def sync_designations(user: User, wanted: frozenset[Designation]) -> None:
    """Make the account's active SSO-group grants equal wanted; never delete a grant."""
    now = timezone.now()
    active = DesignationGrant.objects.filter(
        user=user, source=GrantSource.SSO_GROUPS, revoked_at__isnull=True
    )
    for grant in active:
        if Designation(grant.designation) not in wanted:
            grant.revoked_at = now
            with audit_context(source=SSO_SOURCE):
                grant.save(update_fields=["revoked_at"])
            _account_change(user, f"designation {grant.designation} removed by SSO groups")
    have = {Designation(g.designation) for g in active.all()}
    for designation in sorted(wanted - have):
        with audit_context(source=SSO_SOURCE):
            DesignationGrant.objects.create(
                user=user,
                designation=designation.value,
                source=GrantSource.SSO_GROUPS,
                granted_at=now,
            )
        _account_change(user, f"designation {designation.value} from SSO groups")


def _account_change(user: User, change: str, *, warning: bool = False) -> None:
    record_event(
        AuditKind.ACCOUNT_CHANGE,
        f"{change}: person {user.pk}",
        person=user.pk,
        detail={"change": change, "source": SSO_SOURCE},
        warning=warning,
    )


def disable_account(user: User, reason: str) -> None:
    """11.1: disabled, never deleted, when the person leaves the groups."""
    user.is_active = False
    with audit_context(source=SSO_SOURCE, reason=reason):
        user.save(update_fields=["is_active"])
    sync_designations(user, frozenset())
    _account_change(user, f"SSO account disabled ({reason})", warning=True)


def sso_username(uid: str) -> str:
    """Build choice: a username from the provider's subject ID, unlike any local name."""
    return "sso-" + hashlib.sha256(uid.encode()).hexdigest()[:32]


def _refuse(request: HttpRequest, reason: str, uid: str = "") -> ImmediateHttpResponse:
    subject = sso_username(uid)
    record_event(
        AuditKind.SSO_REFUSED,
        f"SSO sign-in refused ({reason}) for subject hash {subject}",
        outcome=Outcome.REFUSED,
        detail={"reason": reason, "subject_hash": subject},
        warning=True,
    )
    messages.error(
        request, "Single sign-on was refused: " + reason + ". Ask a BidSuite Administrator."
    )
    return ImmediateHttpResponse(HttpResponseRedirect(reverse("account_login")))


class SocialAccountAdapter(DefaultSocialAccountAdapter):  # type: ignore[misc]  # allauth is untyped
    def is_open_for_signup(self, request: HttpRequest, sociallogin: Any) -> bool:
        return policy().sso_sign_in  # 11.1: created on first sign-in from group membership

    def populate_user(self, request: HttpRequest, sociallogin: Any, data: Any) -> Any:
        user = super().populate_user(request, sociallogin, data)
        user.username = sso_username(sociallogin.account.uid)
        user.email = ""  # build choice: e-mail is not used to identify or sign in anyone
        user.account_kind = AccountKind.SSO
        return user

    def pre_social_login(self, request: HttpRequest, sociallogin: Any) -> None:
        sso = sso_settings()
        uid = str(sociallogin.account.uid)
        if not policy().sso_sign_in or sso is None:
            raise _refuse(request, "single sign-on is not on for this install", uid)
        claims = sociallogin.account.extra_data.get("id_token")
        if not isinstance(claims, dict):
            raise _refuse(request, "no ID token", uid)
        if claims.get("iss") != sso.issuer:
            raise _refuse(request, "the token is not from this install's provider", uid)
        if not mfa_claim_present(sso, claims):
            raise _refuse(request, "the sign-in token does not show multi-factor sign-in", uid)
        access = access_from_groups(sso, _claim_values(claims, sso.groups_claim))
        sociallogin.email_addresses = []
        if not sociallogin.is_existing:
            if access.role is None:
                raise _refuse(request, f"the account is {access.refusal}", uid)
            sociallogin.user.role = access.role.value
            sociallogin.state["bidsuite_designations"] = sorted(
                d.value for d in access.designations
            )
            return
        user: User = sociallogin.user
        if user.account_kind != AccountKind.SSO:
            raise _refuse(request, "a local account cannot sign in through single sign-on", uid)
        if not user.is_active:
            raise _refuse(request, "the account is disabled", uid)
        if access.role is None:
            with transaction.atomic():
                disable_account(user, f"{access.refusal}")
            raise _refuse(request, f"the account is {access.refusal}", uid)
        with transaction.atomic():
            if user.role != access.role.value:
                user.role = access.role.value
                with audit_context(source=SSO_SOURCE):
                    user.save(update_fields=["role"])
                _account_change(user, f"role {access.role.value} from SSO groups")
            sync_designations(user, access.designations)

    def save_user(self, request: HttpRequest, sociallogin: Any, form: Any = None) -> Any:
        """First SSO sign-in: the account is created, then given its group designations."""
        with transaction.atomic(), audit_context(source=SSO_SOURCE):
            user = super().save_user(request, sociallogin, form)
            wanted = frozenset(
                Designation(v) for v in sociallogin.state.get("bidsuite_designations", [])
            )
            sync_designations(user, wanted)
            _account_change(user, f"SSO account created with role {user.role}")
        return user
