"""Accounts and designation grants (design 4A)."""

from django.contrib.auth.models import AbstractUser
from django.db import models
from django.db.models import Q

from app.core.contracts import Designation, Role

ROLE_CHOICES = [(r.value, r.value) for r in Role]
DESIGNATION_CHOICES = [(d.value, d.value) for d in Designation]


class AccountKind(models.TextChoices):
    """11.1: each account is local or SSO, set when it is created; never both."""

    LOCAL = "Local", "Local"
    SSO = "SSO", "SSO"


class User(AbstractUser):
    """A BidSuite account with exactly one of the two 4A roles.

    Django's is_staff and is_superuser flags are not used for BidSuite access;
    only role is. Disabling an account sets is_active to False.
    """

    role = models.CharField(max_length=20, choices=ROLE_CHOICES, default=Role.USER.value)
    # B11a (11.1 sign-in, account controls).
    account_kind = models.CharField(
        max_length=10, choices=AccountKind.choices, default=AccountKind.LOCAL
    )
    break_glass = models.BooleanField(
        default=False, help_text="Enclave break-glass account (local Administrator only)."
    )
    failed_sign_ins = models.PositiveIntegerField(default=0)
    locked_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(role__in=[r.value for r in Role]), name="core_user_role_valid"
            ),
            models.CheckConstraint(
                condition=Q(account_kind__in=AccountKind.values), name="core_user_kind_valid"
            ),
            models.CheckConstraint(
                condition=Q(break_glass=False)
                | Q(role=Role.ADMINISTRATOR.value, account_kind=AccountKind.LOCAL),
                name="core_user_break_glass_local_admin",
            ),
        ]


class DesignationGrant(models.Model):
    """One designation granted to one User account by an Administrator.

    Revoking marks the grant revoked; grants are never deleted.
    """

    user = models.ForeignKey(User, on_delete=models.PROTECT, related_name="designation_grants")
    designation = models.CharField(max_length=40, choices=DESIGNATION_CHOICES)
    granted_by = models.ForeignKey(User, on_delete=models.PROTECT, related_name="+")
    granted_at = models.DateTimeField()
    revoked_by = models.ForeignKey(
        User, on_delete=models.PROTECT, related_name="+", null=True, blank=True
    )
    revoked_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(designation__in=[d.value for d in Designation]),
                name="core_grant_designation_valid",
            ),
            models.CheckConstraint(
                condition=Q(revoked_at__isnull=True, revoked_by__isnull=True)
                | Q(revoked_at__isnull=False, revoked_by__isnull=False),
                name="core_grant_revoked_pair",
            ),
            models.UniqueConstraint(
                fields=["user", "designation"],
                condition=Q(revoked_at__isnull=True),
                name="core_grant_one_active",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.designation} for person {self.user_id}"
