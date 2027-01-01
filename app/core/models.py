"""Accounts and designation grants (design 4A); audit, change and download logs (6.1, 11.1);
bid files (4C, B13a); the Master Library (4C, B14)."""

import uuid
from datetime import time
from typing import Any, NoReturn

from django.contrib.auth.models import AbstractUser
from django.db import models
from django.db.models import Q
from django.db.models.functions import Lower
from django.utils import timezone

from app.core.contracts import Designation, Role
from app.rules.contracts import Marker
from app.rules.fields import TrackedDateField, TrackedField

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
    # B110: a password set by an Administrator or the installer is changed by the person at
    # first sign-in (Bill, 2026-12-18: "New accounts must change passwords").
    must_change_password = models.BooleanField(default=False)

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


class GrantSource(models.TextChoices):
    """B11b: who gave a grant. SSO accounts get designations only from their groups."""

    ADMINISTRATOR = "Administrator", "Administrator"
    SSO_GROUPS = "SSO groups", "SSO groups"


class DesignationGrant(models.Model):
    """One designation granted to one User account by an Administrator, or (B11b) from
    the account's SSO groups, synced at each SSO sign-in (granted_by/revoked_by empty).

    Revoking marks the grant revoked; grants are never deleted.
    """

    user = models.ForeignKey(User, on_delete=models.PROTECT, related_name="designation_grants")
    designation = models.CharField(max_length=40, choices=DESIGNATION_CHOICES)
    source = models.CharField(
        max_length=20, choices=GrantSource.choices, default=GrantSource.ADMINISTRATOR
    )
    granted_by = models.ForeignKey(
        User, on_delete=models.PROTECT, related_name="+", null=True, blank=True
    )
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
                condition=Q(source=GrantSource.ADMINISTRATOR, granted_by__isnull=False)
                | Q(source=GrantSource.SSO_GROUPS, granted_by__isnull=True),
                name="core_grant_source_granted_by",
            ),
            models.CheckConstraint(
                condition=Q(revoked_at__isnull=True, revoked_by__isnull=True)
                | Q(
                    source=GrantSource.ADMINISTRATOR,
                    revoked_at__isnull=False,
                    revoked_by__isnull=False,
                )
                | Q(
                    source=GrantSource.SSO_GROUPS, revoked_at__isnull=False, revoked_by__isnull=True
                ),
                name="core_grant_revoked_pair_by_source",
            ),
            models.UniqueConstraint(
                fields=["user", "designation"],
                condition=Q(revoked_at__isnull=True),
                name="core_grant_one_active",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.designation} for person {self.user_id}"


class LogRowChanged(Exception):
    """B12: log rows are append-only; changing or deleting one is refused (11.1)."""


class AppendOnly(models.Model):
    """Base for the three logs. Rows are only ever added: save() refuses an existing row
    and delete() always refuses. Database triggers (migration core 0004) refuse UPDATE,
    DELETE and TRUNCATE as well, so the rule also holds outside the app (11.1 "not
    deletable by Administrators"). Person IDs are plain strings, not foreign keys.
    """

    class Meta:
        abstract = True

    def save(self, *args: Any, **kwargs: Any) -> None:
        if not self._state.adding:
            raise LogRowChanged(f"{self._meta.label} rows are never changed")
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> NoReturn:
        raise LogRowChanged(f"{self._meta.label} rows are never deleted")


class ChangeLog(AppendOnly):
    """6.1 change_log: one row per changed field of a logged record.

    person is an accepted addition to the 6.1 columns (B12 plan Q2). A created record
    gets one row per field (old empty); a deleted one a single row with field "(deleted)".
    """

    change_id = models.BigAutoField(primary_key=True)
    timestamp = models.DateTimeField(default=timezone.now)
    person = models.CharField(max_length=20, blank=True)
    record = models.CharField(max_length=200)
    field = models.CharField(max_length=100)
    # NULL means "no value" (a created record's old, a deleted one's new), unlike "".
    old = models.TextField(null=True, blank=True)  # noqa: DJ001
    new = models.TextField(null=True, blank=True)  # noqa: DJ001
    reason = models.TextField(blank=True)
    source = models.CharField(max_length=40)
    bid_id = models.CharField(max_length=64, blank=True)
    record_type = models.CharField(max_length=100)
    # B47a fix: str(pk) of a composite primary key (bid, version, key) runs past 64
    # characters; PostgreSQL refused those change rows (SQLite never checks lengths).
    record_id = models.CharField(max_length=255)

    def __str__(self) -> str:
        return f"change {self.change_id}: {self.record_type} {self.record_id} {self.field}"


class AuditKind(models.TextChoices):
    """11.1 Evidence events and Administrator actions (kinds are a build choice, B12 Q3)."""

    SIGN_IN = "Sign-in", "Sign-in"
    SIGN_IN_FAILED = "Failed sign-in", "Failed sign-in"
    LOCKOUT = "Lockout", "Lockout"
    BREAK_GLASS = "Break-glass use", "Break-glass use"
    SESSION_END = "Session ended", "Session ended"
    SSO_REFUSED = "SSO sign-in refused", "SSO sign-in refused"
    ACCOUNT_CHANGE = "Account change", "Account change"
    ADMIN_ACTION = "Administrator action", "Administrator action"
    ADMIN_VIEW = "Administrator bid view", "Administrator bid view"
    UPLOAD_REFUSED = "Upload refused", "Upload refused"  # B13a (4C, AT-W4)


class Outcome(models.TextChoices):
    ALLOWED = "Allowed", "Allowed"
    REFUSED = "Refused", "Refused"


class AuditEvent(AppendOnly):
    """11.1 audit log: sign-in, failed sign-in, break-glass use, account changes,
    Administrator actions (columns accepted in B12 plan Q3)."""

    event_id = models.BigAutoField(primary_key=True)
    at = models.DateTimeField(default=timezone.now)
    kind = models.CharField(max_length=40, choices=AuditKind.choices)
    person = models.CharField(max_length=20, blank=True)
    outcome = models.CharField(max_length=10, choices=Outcome.choices, default=Outcome.ALLOWED)
    detail = models.JSONField(default=dict, blank=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(kind__in=AuditKind.values), name="core_auditevent_kind_valid"
            ),
            models.CheckConstraint(
                condition=Q(outcome__in=Outcome.values), name="core_auditevent_outcome_valid"
            ),
        ]

    def __str__(self) -> str:
        return f"event {self.event_id}: {self.kind} ({self.outcome})"


class DownloadLog(AppendOnly):
    """11.1 download log: every download, allowed or refused (columns: B12 plan Q3)."""

    download_id = models.BigAutoField(primary_key=True)
    at = models.DateTimeField(default=timezone.now)
    person = models.CharField(max_length=20, blank=True)
    bid_id = models.CharField(max_length=64, blank=True)
    file_ref = models.CharField(max_length=300)
    outcome = models.CharField(max_length=10, choices=Outcome.choices)
    detail = models.JSONField(default=dict, blank=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(outcome__in=Outcome.values), name="core_downloadlog_outcome_valid"
            ),
        ]

    def __str__(self) -> str:
        return f"download {self.download_id}: {self.file_ref} ({self.outcome})"


class FileDeleteRefused(Exception):
    """B13a: an uploaded file's register row is never deleted (4C "kept unchanged")."""


class BidFile(models.Model):
    """One revision of a file uploaded to a bid: the document register (4C, T2).

    The file itself is stored once, unchanged, at <BIDSUITE_FILES_ROOT>/<path>. A
    re-upload with the same name on the same bid is the next revision; the earlier one is
    marked superseded and kept (4C "re-uploads create a new revision, never an overwrite").
    categories is a sorted list of 5.5 InformationCategory values, empty when untagged
    (B13a plan Q5). bid_ref is the Bid block's identifier as a string (no Bid record yet).
    TODO(design): 4C "registered in the document register (T2)": this table is the
    register; the T2 workbook sheet is the exports block's.
    """

    file_id = models.BigAutoField(primary_key=True)
    bid_ref = models.CharField(max_length=64)
    name = models.CharField(max_length=255)
    revision = models.PositiveIntegerField()
    superseded = models.BooleanField(default=False)
    sha256 = models.CharField(max_length=64)
    size = models.BigIntegerField()
    categories = models.JSONField(default=list, blank=True)
    uploaded_by = models.CharField(max_length=20)
    uploaded_at = models.DateTimeField(default=timezone.now)
    path = models.CharField(max_length=200)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["bid_ref", "name", "revision"], name="core_bidfile_revision_unique"
            ),
            models.UniqueConstraint(
                fields=["bid_ref", "name"],
                condition=Q(superseded=False),
                name="core_bidfile_one_current",
            ),
            models.CheckConstraint(condition=Q(revision__gte=1), name="core_bidfile_revision_1"),
            models.CheckConstraint(condition=Q(size__gte=0), name="core_bidfile_size_valid"),
        ]

    def __str__(self) -> str:
        return f"file {self.file_id}: {self.bid_ref} {self.name} rev {self.revision}"

    @property
    def audit_bid_ref(self) -> str:
        """B12a: fills the change log's bid_id."""
        return self.bid_ref

    def delete(self, *args: Any, **kwargs: Any) -> NoReturn:
        raise FileDeleteRefused("uploaded files are superseded, never deleted")


# --- Master Library (design 4C, B14) --------------------------------------------


class LibraryFolder(models.TextChoices):
    """The nine Master Library folders of design 4C."""

    ESTIMATING = "Estimating templates"
    TAKEOFF = "Takeoff"
    PURCHASING = "Purchasing"
    SERVICE_QUOTES = "Service quotes"
    FEDERAL_FORMS = "Federal forms"
    STATE_FORMS = "State, industry and statutory forms"
    FORM_TEMPLATES = "Form templates"
    LICENSED_FORMS = "Licensed forms"
    REFERENCE = "Reference"


class LibraryChangeRefused(Exception):
    """B14: masters are read-only (4C); versions and copies are never edited or deleted."""


class LibraryEntry(models.Model):
    """One master document in a 4C folder. example marks the 1A example pack (EXAMPLE).

    TODO(design): 1A "a work type that is off hides ... its templates": no work-type
    setting exists yet (B14 plan Q9).
    """

    entry_id = models.BigAutoField(primary_key=True)
    folder = models.CharField(max_length=40, choices=LibraryFolder.choices)
    name = models.CharField(max_length=255)
    example = models.BooleanField(default=False)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["folder", "name"], name="core_libraryentry_unique"),
            models.CheckConstraint(
                condition=Q(folder__in=LibraryFolder.values), name="core_libraryentry_folder"
            ),
        ]

    def __str__(self) -> str:
        return f"library {self.folder} / {self.name}"

    def latest(self) -> LibraryVersion | None:
        return self.versions.order_by("-version").first()

    def delete(self, *args: Any, **kwargs: Any) -> NoReturn:
        raise LibraryChangeRefused("master library entries are never deleted")


class LibraryVersion(models.Model):
    """One published version of a master, stored read-only at <files root>/<path>.

    published_by is the Administrator's person ID, or "" for a file seeded at install.
    """

    version_id = models.BigAutoField(primary_key=True)
    entry = models.ForeignKey(LibraryEntry, on_delete=models.PROTECT, related_name="versions")
    version = models.PositiveIntegerField()
    sha256 = models.CharField(max_length=64)
    size = models.BigIntegerField()
    published_by = models.CharField(max_length=20, blank=True)
    published_at = models.DateTimeField(default=timezone.now)
    path = models.CharField(max_length=200)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["entry", "version"], name="core_libraryversion_unique"),
            models.CheckConstraint(condition=Q(version__gte=1), name="core_libraryversion_1"),
            models.CheckConstraint(condition=Q(size__gte=0), name="core_libraryversion_size"),
        ]

    def __str__(self) -> str:
        return f"{self.entry} v{self.version}"

    def save(self, *args: Any, **kwargs: Any) -> None:
        if not self._state.adding:
            raise LibraryChangeRefused("a published master version is never changed")
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> NoReturn:
        raise LibraryChangeRefused("published master versions are never deleted")


class LibraryCopy(models.Model):
    """The stamp on a working copy (4C "stamped with the bid ID and template version"):
    which master version a bid file was copied from, by whom and when (B14 plan Q4).
    """

    copy_id = models.BigAutoField(primary_key=True)
    bid_ref = models.CharField(max_length=64)
    bid_file = models.OneToOneField(BidFile, on_delete=models.PROTECT, related_name="library_copy")
    version = models.ForeignKey(LibraryVersion, on_delete=models.PROTECT, related_name="copies")
    copied_by = models.CharField(max_length=20)
    copied_at = models.DateTimeField(default=timezone.now)

    def __str__(self) -> str:
        return f"copy {self.copy_id}: {self.bid_ref} from {self.version}"

    def save(self, *args: Any, **kwargs: Any) -> None:
        if not self._state.adding:
            raise LibraryChangeRefused("a copy stamp is never changed")
        super().save(*args, **kwargs)

    @property
    def audit_bid_ref(self) -> str:
        """B12a: fills the change log's bid_id."""
        return self.bid_ref

    def delete(self, *args: Any, **kwargs: Any) -> NoReturn:
        raise LibraryChangeRefused("copy stamps are never deleted")


class DefaultKind(models.TextChoices):
    """Appendix B: the three kinds of default."""

    SETTING = "Setting"
    PROTECTED = "Protected setting"
    BUILD_RULE = "Build rule"


class DefaultChangeRefused(Exception):
    """B15a: default versions and change requests are never edited or deleted."""


class DefaultSetting(models.Model):
    """4D.3 default_setting: one row per version of an Appendix B default (B15a plan Q11).

    The version in effect at a moment is the highest version whose effective_from is not
    after it. changed_by "" = seeded from Appendix B. For a protected setting, changed_by
    asked and approved_by approved; effective_from is the approval time. A newer version
    marks the older one superseded_at; nothing else about a version ever changes.
    """

    setting_id = models.BigAutoField(primary_key=True)
    key = models.CharField(max_length=10)
    version = models.PositiveIntegerField()
    kind = models.CharField(max_length=20, choices=DefaultKind.choices)
    value = models.TextField()
    reset_value = models.TextField()
    source_ref = models.CharField(max_length=10)
    changeable_by = models.CharField(max_length=40)
    effective_from = models.DateTimeField(default=timezone.now)
    changed_by = models.CharField(max_length=20, blank=True)
    changed_at = models.DateTimeField(default=timezone.now)
    reason = models.TextField(blank=True)
    approved_by = models.CharField(max_length=20, blank=True)
    approved_at = models.DateTimeField(null=True, blank=True)
    superseded_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["key", "version"], name="core_defaultsetting_unique"),
            models.CheckConstraint(
                condition=Q(kind__in=DefaultKind.values), name="core_defaultsetting_kind"
            ),
            models.CheckConstraint(condition=Q(version__gte=1), name="core_defaultsetting_1"),
            # A change names its person and reason; build rules are never changed here.
            models.CheckConstraint(
                condition=Q(changed_by="") | (~Q(reason="") & ~Q(kind=DefaultKind.BUILD_RULE)),
                name="core_defaultsetting_change",
            ),
            # A protected change is approved by a second person; only protected ones are.
            models.CheckConstraint(
                condition=(
                    Q(changed_by="") & Q(approved_by="")
                    | Q(kind=DefaultKind.SETTING) & Q(approved_by="")
                    | Q(kind=DefaultKind.PROTECTED)
                    & ~Q(changed_by="")
                    & ~Q(approved_by="")
                    & ~Q(approved_by=models.F("changed_by"))
                    & Q(approved_at__isnull=False)
                ),
                name="core_defaultsetting_approval",
            ),
        ]

    def __str__(self) -> str:
        return f"default {self.key} v{self.version}"

    def save(self, *args: Any, **kwargs: Any) -> None:
        if not self._state.adding:
            old = DefaultSetting.objects.get(pk=self.pk)
            if old.superseded_at is not None or any(
                getattr(old, f.attname) != getattr(self, f.attname)
                for f in self._meta.concrete_fields
                if f.name != "superseded_at"
            ):
                raise DefaultChangeRefused("a default version is never changed")
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> NoReturn:
        raise DefaultChangeRefused("default versions are never deleted")


class RequestStatus(models.TextChoices):
    PENDING = "Pending"
    APPROVED = "Approved"
    DECLINED = "Declined"
    WITHDRAWN = "Withdrawn"


class DefaultChangeRequest(models.Model):
    """A requested change to a protected setting (Appendix B; B15a plan Q6).

    One pending request per default. The approver or decliner is never the requester;
    a decline or withdrawal keeps the row. Decided rows never change again.
    """

    request_id = models.BigAutoField(primary_key=True)
    key = models.CharField(max_length=10)
    value = models.TextField()
    reason = models.TextField()
    requested_by = models.CharField(max_length=20)
    requested_at = models.DateTimeField(default=timezone.now)
    status = models.CharField(
        max_length=10, choices=RequestStatus.choices, default=RequestStatus.PENDING
    )
    decided_by = models.CharField(max_length=20, blank=True)
    decided_at = models.DateTimeField(null=True, blank=True)
    decision_reason = models.TextField(blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["key"],
                condition=Q(status=RequestStatus.PENDING),
                name="core_defaultchangerequest_one_pending",
            ),
            models.CheckConstraint(
                condition=Q(status__in=RequestStatus.values),
                name="core_defaultchangerequest_status",
            ),
            models.CheckConstraint(
                condition=~Q(reason="") & ~Q(requested_by=""),
                name="core_defaultchangerequest_reason",
            ),
            models.CheckConstraint(
                condition=(
                    Q(status=RequestStatus.PENDING) & Q(decided_by="") & Q(decided_at__isnull=True)
                    | Q(status=RequestStatus.WITHDRAWN)
                    & Q(decided_by=models.F("requested_by"))
                    & Q(decided_at__isnull=False)
                    | Q(status__in=[RequestStatus.APPROVED, RequestStatus.DECLINED])
                    & ~Q(decided_by="")
                    & ~Q(decided_by=models.F("requested_by"))
                    & Q(decided_at__isnull=False)
                ),
                name="core_defaultchangerequest_decision",
            ),
        ]

    def __str__(self) -> str:
        return f"default change request {self.request_id}: {self.key} {self.status}"

    def save(self, *args: Any, **kwargs: Any) -> None:
        if not self._state.adding:
            old = DefaultChangeRequest.objects.get(pk=self.pk)
            if old.status != RequestStatus.PENDING:
                raise DefaultChangeRefused("a decided change request is never changed")
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> NoReturn:
        raise DefaultChangeRefused("change requests are never deleted")


# --- B15b: business units, locations, Item ID prefixes and work types (1A, 4B, 4D.3) ---


class CompanySettingChangeRefused(Exception):
    """B15b: a company setting version (or a business unit's code) is never changed or deleted."""


class SettingVersion(models.Model):
    """Base for B15b version rows (4D.3 "All company settings are versioned"; B15b plan).

    A change adds the next version and marks the older one superseded_at; nothing else about
    a version ever changes and versions are never deleted. No fields here, so the
    constraints stay on the concrete models.
    """

    class Meta:
        abstract = True

    def save(self, *args: Any, **kwargs: Any) -> None:
        if not self._state.adding:
            old = type(self)._default_manager.get(pk=self.pk)
            if getattr(old, "superseded_at") is not None or any(  # noqa: B009
                getattr(old, f.attname) != getattr(self, f.attname)
                for f in self._meta.concrete_fields
                if f.name != "superseded_at"
            ):
                raise CompanySettingChangeRefused(f"a {self._meta.label} version is never changed")
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> NoReturn:
        raise CompanySettingChangeRefused(f"{self._meta.label} versions are never deleted")


class BusinessUnit(models.Model):
    """The business_unit table (1A): one row per unit code, never changed or deleted.

    Later blocks' business_unit columns are ForeignKeys to this table, keyed on the code, so
    the column still holds the code as text (4D.6) and an unknown code is refused by the
    database (B15b plan Q2). Name, location, prefix and active live in BusinessUnitVersion.
    """

    code = models.CharField(primary_key=True, max_length=16)
    created_by = models.CharField(max_length=20)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=~Q(code="") & ~Q(created_by=""), name="core_businessunit_filled"
            ),
        ]

    def __str__(self) -> str:
        return f"business unit {self.code}"

    def save(self, *args: Any, **kwargs: Any) -> None:
        if not self._state.adding:
            raise CompanySettingChangeRefused("a business unit code is never changed")
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> NoReturn:
        raise CompanySettingChangeRefused("business units are never deleted; mark them inactive")


class BusinessUnitVersion(SettingVersion):
    """One version of a unit's name, location, Item ID prefix and active flag (4B, plan Q3-Q6)."""

    version_id = models.BigAutoField(primary_key=True)
    unit = models.ForeignKey(BusinessUnit, on_delete=models.PROTECT, related_name="versions")
    version = models.PositiveIntegerField()
    name = models.CharField(max_length=200)
    location = models.CharField(max_length=200)
    item_id_prefix = models.CharField(max_length=8)
    active = models.BooleanField(default=True)
    effective_from = models.DateTimeField(default=timezone.now)
    changed_by = models.CharField(max_length=20)
    reason = models.TextField()
    superseded_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["unit", "version"], name="core_buversion_unique"),
            models.CheckConstraint(condition=Q(version__gte=1), name="core_buversion_1"),
            models.CheckConstraint(
                condition=~Q(name="") & ~Q(item_id_prefix="") & ~Q(changed_by="") & ~Q(reason=""),
                name="core_buversion_filled",
            ),
        ]

    def __str__(self) -> str:
        return f"business unit {self.unit_id} v{self.version}"


class WorkType(models.TextChoices):
    """The two work types (1A, 4B)."""

    CONSTRUCTION = "Construction bids", "Construction bids"
    SERVICE = "Service quotes", "Service quotes"


class WorkTypeSetting(SettingVersion):
    """One version of a work type's on/off setting (1A, 4B). changed_by "" = seeded at install
    with both work types on (4B proposed default; migration core 0008)."""

    setting_id = models.BigAutoField(primary_key=True)
    work_type = models.CharField(max_length=20, choices=WorkType.choices)
    version = models.PositiveIntegerField()
    enabled = models.BooleanField()
    effective_from = models.DateTimeField(default=timezone.now)
    changed_by = models.CharField(max_length=20, blank=True)
    reason = models.TextField(blank=True)
    superseded_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["work_type", "version"], name="core_worktype_unique"),
            models.CheckConstraint(
                condition=Q(work_type__in=WorkType.values), name="core_worktype_kind"
            ),
            models.CheckConstraint(condition=Q(version__gte=1), name="core_worktype_1"),
            models.CheckConstraint(
                condition=Q(changed_by="", version=1) | ~Q(changed_by="") & ~Q(reason=""),
                name="core_worktype_change",
            ),
        ]

    def __str__(self) -> str:
        return f"work type {self.work_type} v{self.version}"


# --- B15e: cost-code system (4B, 4D.3, 6.2, 11.5 item 12) ---


class CostCodeSystem(models.TextChoices):
    """The two choices of 4D.3 "Cost-code system: CSI MasterFormat or an uploaded list"."""

    MASTERFORMAT = "CSI MasterFormat", "CSI MasterFormat"
    COMPANY = "Company list", "Company list"


class CostCodeList(models.Model):
    """One uploaded cost-code list (B15e plan Q2, Q3): scanned, hashed and kept read-only at
    <files root>/_costcodes/<sha256>; its rows are CostCode. Never changed or deleted."""

    list_id = models.BigAutoField(primary_key=True)
    system = models.CharField(max_length=20, choices=CostCodeSystem.choices)
    name = models.CharField(max_length=255)
    sha256 = models.CharField(max_length=64)
    size = models.PositiveIntegerField()
    code_count = models.PositiveIntegerField()
    licence_attested = models.BooleanField(default=False)  # 11.5 item 12 (MasterFormat only)
    uploaded_by = models.CharField(max_length=20)
    uploaded_at = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(system__in=CostCodeSystem.values), name="core_costcodelist_system"
            ),
            models.CheckConstraint(
                condition=~Q(name="") & ~Q(uploaded_by="") & Q(code_count__gte=1),
                name="core_costcodelist_filled",
            ),
            models.CheckConstraint(
                condition=~Q(system=CostCodeSystem.MASTERFORMAT) | Q(licence_attested=True),
                name="core_costcodelist_licence",
            ),
        ]

    def __str__(self) -> str:
        return f"cost-code list {self.list_id} ({self.name})"

    def save(self, *args: Any, **kwargs: Any) -> None:
        if not self._state.adding:
            raise CompanySettingChangeRefused("an uploaded cost-code list is never changed")
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> NoReturn:
        raise CompanySettingChangeRefused("uploaded cost-code lists are never deleted")


class CostCode(models.Model):
    """One code of an uploaded list; codes are unique within their list (4D.3 validation)."""

    code_id = models.BigAutoField(primary_key=True)
    code_list = models.ForeignKey(CostCodeList, on_delete=models.PROTECT, related_name="codes")
    line = models.PositiveIntegerField()
    code = models.CharField(max_length=20)
    title = models.CharField(max_length=255)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["code_list", "code"], name="core_costcode_unique"),
            models.CheckConstraint(
                condition=~Q(code="") & ~Q(title=""), name="core_costcode_filled"
            ),
        ]

    def __str__(self) -> str:
        return f"cost code {self.code}"

    def save(self, *args: Any, **kwargs: Any) -> None:
        if not self._state.adding:
            raise CompanySettingChangeRefused("a cost code is never changed")
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> NoReturn:
        raise CompanySettingChangeRefused("cost codes are never deleted")


class CostCodeSystemVersion(SettingVersion):
    """One version of the company cost-code system (4D.3 "versioned (effective_from)").

    No row = nothing saved yet: the system reads "CSI divisions, marked assumed" with no code
    list (4D.3 default; plan Q6). A Company list version needs a list; a MasterFormat version
    may have none (no MasterFormat numbers or titles ship, 11.5 item 12; plan Q1)."""

    version_id = models.BigAutoField(primary_key=True)
    version = models.PositiveIntegerField(unique=True)
    system = models.CharField(max_length=20, choices=CostCodeSystem.choices)
    code_list = models.ForeignKey(
        CostCodeList, on_delete=models.PROTECT, null=True, blank=True, related_name="versions"
    )
    effective_from = models.DateTimeField(default=timezone.now)
    changed_by = models.CharField(max_length=20)
    reason = models.TextField()
    superseded_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=Q(version__gte=1), name="core_ccsystem_1"),
            models.CheckConstraint(
                condition=Q(system__in=CostCodeSystem.values), name="core_ccsystem_kind"
            ),
            models.CheckConstraint(
                condition=~Q(changed_by="") & ~Q(reason=""), name="core_ccsystem_filled"
            ),
            models.CheckConstraint(
                condition=~Q(system=CostCodeSystem.COMPANY) | Q(code_list__isnull=False),
                name="core_ccsystem_company_list",
            ),
        ]

    def __str__(self) -> str:
        return f"cost-code system v{self.version}"


# --- B15c1: approval threshold tiers and the production-mode switch (4D.3, 4D.6) ---


class ThresholdTierSet(models.Model):
    """One version of a business unit's approval threshold tiers (4D.3; 4D.6
    company_threshold_tier, whose effective_to is superseded_at here).

    Approval limits are a protected setting (Appendix B; B15c1 plan Q3): a set is asked for
    as Pending and takes effect only when the Compliance Officer or another Administrator
    approves it (effective_from = the approval time). One pending set per unit and one set
    in effect per unit. A Pending set may be decided once; an Approved set may only be
    superseded once; nothing is ever deleted.
    """

    set_id = models.BigAutoField(primary_key=True)
    unit = models.ForeignKey(BusinessUnit, on_delete=models.PROTECT, related_name="tier_sets")
    reason = models.TextField()
    requested_by = models.CharField(max_length=20)
    requested_at = models.DateTimeField(default=timezone.now)
    status = models.CharField(
        max_length=10, choices=RequestStatus.choices, default=RequestStatus.PENDING
    )
    decided_by = models.CharField(max_length=20, blank=True)
    decided_at = models.DateTimeField(null=True, blank=True)
    decision_reason = models.TextField(blank=True)
    effective_from = models.DateTimeField(null=True, blank=True)
    superseded_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["unit"],
                condition=Q(status=RequestStatus.PENDING),
                name="core_tierset_one_pending",
            ),
            models.UniqueConstraint(
                fields=["unit"],
                condition=Q(status=RequestStatus.APPROVED, superseded_at__isnull=True),
                name="core_tierset_one_current",
            ),
            models.CheckConstraint(
                condition=Q(status__in=RequestStatus.values), name="core_tierset_status"
            ),
            models.CheckConstraint(
                condition=~Q(reason="") & ~Q(requested_by=""), name="core_tierset_reason"
            ),
            models.CheckConstraint(
                condition=(
                    Q(status=RequestStatus.PENDING) & Q(decided_by="") & Q(decided_at__isnull=True)
                    | Q(status=RequestStatus.WITHDRAWN)
                    & Q(decided_by=models.F("requested_by"))
                    & Q(decided_at__isnull=False)
                    | Q(status__in=[RequestStatus.APPROVED, RequestStatus.DECLINED])
                    & ~Q(decided_by="")
                    & ~Q(decided_by=models.F("requested_by"))
                    & Q(decided_at__isnull=False)
                ),
                name="core_tierset_decided",
            ),
            models.CheckConstraint(
                condition=Q(status=RequestStatus.APPROVED, effective_from__isnull=False)
                | ~Q(status=RequestStatus.APPROVED)
                & Q(effective_from__isnull=True, superseded_at__isnull=True),
                name="core_tierset_effective",
            ),
        ]

    def __str__(self) -> str:
        return f"threshold tiers {self.unit_id} #{self.set_id} ({self.status})"

    def save(self, *args: Any, **kwargs: Any) -> None:
        if not self._state.adding:
            old = ThresholdTierSet.objects.get(pk=self.pk)
            if old.status == RequestStatus.PENDING:
                fixed = ["unit_id", "reason", "requested_by", "requested_at", "superseded_at"]
            elif old.status == RequestStatus.APPROVED and old.superseded_at is None:
                fixed = [f.attname for f in self._meta.concrete_fields if f.name != "superseded_at"]
            else:
                fixed = [f.attname for f in self._meta.concrete_fields]
            if any(getattr(old, a) != getattr(self, a) for a in fixed):
                raise CompanySettingChangeRefused("a threshold tier set is never changed")
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> NoReturn:
        raise CompanySettingChangeRefused("threshold tier sets are never deleted")


class ThresholdTier(models.Model):
    """One tier: lower and upper bound (Tracked money, 5.1) and the approver designation.

    Bounds hold values (B15c1 plan Q2): lower is a plain value or Known zero; upper is a
    plain value, or Not applicable ("no upper limit") on the last tier. Contiguity is checked
    over the whole set when it is asked for (app.core.thresholds). Never changed or deleted.
    """

    tier_id = models.BigAutoField(primary_key=True)
    tier_set = models.ForeignKey(ThresholdTierSet, on_delete=models.PROTECT, related_name="tiers")
    tier_no = models.PositiveIntegerField()
    lower_amount = TrackedField()
    upper_amount = TrackedField()
    approver_designation = models.CharField(max_length=40, choices=DESIGNATION_CHOICES)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["tier_set", "tier_no"], name="core_tier_unique"),
            models.CheckConstraint(condition=Q(tier_no__gte=1), name="core_tier_1"),
            models.CheckConstraint(
                condition=Q(approver_designation__in=[d.value for d in Designation]),
                name="core_tier_designation",
            ),
            models.CheckConstraint(
                condition=Q(lower_amount_m__in=[Marker.NONE, Marker.KNOWN_ZERO])
                & Q(lower_amount_value__gte=0)
                & (
                    Q(upper_amount_m=Marker.NOT_APPLICABLE)
                    | Q(upper_amount_m=Marker.NONE)
                    & Q(upper_amount_value__gt=models.F("lower_amount_value"))
                ),
                name="core_tier_bounds",
            ),
        ]

    def __str__(self) -> str:
        return f"tier {self.tier_no} of set {self.tier_set_id}"

    def save(self, *args: Any, **kwargs: Any) -> None:
        if not self._state.adding:
            raise CompanySettingChangeRefused("a threshold tier is never changed")
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> NoReturn:
        raise CompanySettingChangeRefused("threshold tiers are never deleted")


class InstanceModeKind(models.TextChoices):
    TEST = "Test", "Test"
    PRODUCTION = "Production", "Production"


class InstanceMode(SettingVersion):
    """One version of the instance mode (4D.3 "Before an instance is switched to production
    mode"; B15c1 plan Q1). Version 1 is seeded as Test (changed_by "", migration core 0010)."""

    mode_id = models.BigAutoField(primary_key=True)
    version = models.PositiveIntegerField(unique=True)
    mode = models.CharField(max_length=10, choices=InstanceModeKind.choices)
    effective_from = models.DateTimeField(default=timezone.now)
    changed_by = models.CharField(max_length=20)
    reason = models.TextField()
    superseded_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=Q(version__gte=1), name="core_mode_1"),
            models.CheckConstraint(
                condition=Q(mode__in=InstanceModeKind.values), name="core_mode_kind"
            ),
            models.CheckConstraint(
                condition=~Q(reason="") & (Q(version=1) | ~Q(changed_by="")),
                name="core_mode_filled",
            ),
        ]

    def __str__(self) -> str:
        return f"instance mode v{self.version} ({self.mode})"


# --- B15c2: labor and service process rate cards (4D.3, 4D.6 rate_card, rate_card_line) ---

RATE_UNITS = ("EA", "LF", "SF", "SY", "CY", "LB", "TON", "LS", "HR")  # 7.4b Lists "Unit" (Q3)


class RateCardKind(models.TextChoices):
    """4D.6 rate_card.kind. Equipment is in the CHECK but not built (B15c2 plan Q2)."""

    LABOR = "Labor", "Labor"
    SERVICE_PROCESS = "ServiceProcess", "Service process"
    EQUIPMENT = "Equipment", "Equipment"


class RateCard(models.Model):
    """One version of a company rate card (4D.6 rate_card; B15c2 plan Q4, Q5).

    unit is null for a card that applies to all units. A change is a whole new card with all
    its lines, a reason and an effective_from; effective dates of cards of one kind and one
    scope never overlap (checked in app.core.ratecards). A card is never edited or deleted,
    except that an open-ended card's effective_to is set once when the next version closes it.
    """

    card_id = models.BigAutoField(primary_key=True)
    unit = models.ForeignKey(
        BusinessUnit, on_delete=models.PROTECT, null=True, blank=True, related_name="rate_cards"
    )
    kind = models.CharField(max_length=16, choices=RateCardKind.choices)
    name = models.CharField(max_length=120)
    effective_from = models.DateField()
    effective_to = models.DateField(null=True, blank=True)
    source_ref = models.TextField(blank=True)
    reason = models.TextField()
    changed_by = models.CharField(max_length=20)
    changed_at = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(kind__in=RateCardKind.values), name="core_ratecard_kind"
            ),
            models.CheckConstraint(
                condition=~Q(name="") & ~Q(reason="") & ~Q(changed_by=""),
                name="core_ratecard_filled",
            ),
            models.CheckConstraint(
                condition=Q(effective_to__isnull=True)
                | Q(effective_to__gte=models.F("effective_from")),
                name="core_ratecard_dates",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.kind} rate card {self.name!r} #{self.card_id}"

    def save(self, *args: Any, **kwargs: Any) -> None:
        if not self._state.adding:
            old = RateCard.objects.get(pk=self.pk)
            fixed = [f.attname for f in self._meta.concrete_fields if f.name != "effective_to"]
            if any(getattr(old, a) != getattr(self, a) for a in fixed) or (
                old.effective_to is not None and old.effective_to != self.effective_to
            ):
                raise CompanySettingChangeRefused("a rate card is never changed")
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> NoReturn:
        raise CompanySettingChangeRefused("rate cards are never deleted")


class RateCardLine(models.Model):
    """One line of a rate card (4D.6 rate_card_line), values Tracked (5.1).

    Labor: key = the classification, unit HR, base rate and fringe in dollars per hour, burden
    a fraction 0 to 1 (0.35 = 35 %, plan Q1). Service process: key = "<process> | <test>"
    from the 7.4b Lists J and K, base_rate = the rate per unit, fringe and burden Not
    applicable (plan Q6). A blank value is Unknown, never zero. Never changed or deleted.
    """

    line_id = models.BigAutoField(primary_key=True)
    card = models.ForeignKey(RateCard, on_delete=models.PROTECT, related_name="lines")
    key = models.CharField(max_length=120)
    unit = models.CharField(max_length=4, choices=[(u, u) for u in RATE_UNITS])
    base_rate = TrackedField()
    fringe = TrackedField()
    burden_pct = TrackedField()
    as_of = models.DateField()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["card", "key"], name="core_rateline_unique"),
            models.CheckConstraint(
                condition=~Q(key="") & Q(unit__in=RATE_UNITS), name="core_rateline_key"
            ),
            models.CheckConstraint(
                condition=(Q(base_rate_value__isnull=True) | Q(base_rate_value__gte=0))
                & (Q(fringe_value__isnull=True) | Q(fringe_value__gte=0)),
                name="core_rateline_rates",
            ),
            models.CheckConstraint(
                condition=Q(burden_pct_value__isnull=True)
                | Q(burden_pct_value__gte=0, burden_pct_value__lte=1),
                name="core_rateline_burden",
            ),
        ]

    def __str__(self) -> str:
        return f"rate line {self.key!r} of card {self.card_id}"

    def save(self, *args: Any, **kwargs: Any) -> None:
        if not self._state.adding:
            raise CompanySettingChangeRefused("a rate card line is never changed")
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> NoReturn:
        raise CompanySettingChangeRefused("rate card lines are never deleted")


class CompanyRole(models.TextChoices):
    """The five 4D.3 "Role defaults" (B15c3a)."""

    CONTRACTS_LEAD = "Contracts Lead", "Contracts Lead"
    ETHICS_REVIEWER = "Ethics Reviewer", "Ethics Reviewer"
    BID_COORDINATOR = "Bid Coordinator group", "Bid Coordinator group"
    SECOND_REVIEWER = "Second Reviewer pool", "Second Reviewer pool"
    AUTHORIZED_OFFICIAL = "Authorized Officials", "Authorized Officials"


class RoleDefault(models.Model):
    """One version of a role default (4D.6 role_default; B15c3a plan Q1, Q2).

    unit is null for the all-units row. The members are RoleDefaultMember rows (4D.6
    user_or_group); a version with none is "unassigned" (Unknown). On a day, the latest
    version starting on or before it is in effect. Never edited or deleted.
    """

    role_default_id = models.BigAutoField(primary_key=True)
    role = models.CharField(max_length=24, choices=CompanyRole.choices)
    unit = models.ForeignKey(
        BusinessUnit, on_delete=models.PROTECT, null=True, blank=True, related_name="role_defaults"
    )
    effective_from = models.DateField()
    reason = models.TextField()
    changed_by = models.CharField(max_length=20)
    changed_at = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(role__in=CompanyRole.values), name="core_roledefault_role"
            ),
            models.CheckConstraint(
                condition=~Q(reason="") & ~Q(changed_by=""), name="core_roledefault_filled"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.role} for {self.unit_id or 'all units'} from {self.effective_from}"

    def save(self, *args: Any, **kwargs: Any) -> None:
        if not self._state.adding:
            raise CompanySettingChangeRefused("a role default version is never changed")
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> NoReturn:
        raise CompanySettingChangeRefused("role default versions are never deleted")


class RoleDefaultMember(models.Model):
    """One User account named in a role default version. Never changed or deleted."""

    member_id = models.BigAutoField(primary_key=True)
    role_default = models.ForeignKey(RoleDefault, on_delete=models.PROTECT, related_name="members")
    user = models.ForeignKey(User, on_delete=models.PROTECT, related_name="role_defaults")

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["role_default", "user"], name="core_roledefaultmember_unique"
            ),
        ]

    def __str__(self) -> str:
        return f"account {self.user_id} in role default {self.role_default_id}"

    def save(self, *args: Any, **kwargs: Any) -> None:
        if not self._state.adding:
            raise CompanySettingChangeRefused("a role default member is never changed")
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> NoReturn:
        raise CompanySettingChangeRefused("role default members are never deleted")


# --- B15c3b: standard markup bases and bonding (4D.3; 4D.6 has no table for either) ---


class MarkupCategory(models.TextChoices):
    """The 4D.3 "Standard markup bases", named as in the 7.4b Lists column L (plan Q2)."""

    OVERHEAD = "Overhead", "Overhead"
    FEE = "Fee", "Fee"
    INSURANCE = "Insurance", "Insurance"


class MarkupBasis(models.TextChoices):
    """The 7.4b Lists column M "Basis" (T6), exactly as in Product 3 (plan Q3)."""

    FIXED = "Fixed", "Fixed"
    PERCENT_OF_COST = "% of Cost", "% of Cost"
    PER_DURATION = "Per Duration", "Per Duration"


class MarkupBase(models.Model):
    """One version of a standard markup base (4D.3; B15c3b plan Q1, Q4, Q5, Q8).

    unit is null for the all-units row. basis blank = Unknown (and then the rate is Unknown
    too); rate is a fraction 0 to 1 for "% of Cost" and dollars for Fixed and Per Duration.
    On a day, the latest version starting on or before it is in effect. Never edited or
    deleted.
    """

    markup_id = models.BigAutoField(primary_key=True)
    unit = models.ForeignKey(
        BusinessUnit, on_delete=models.PROTECT, null=True, blank=True, related_name="markup_bases"
    )
    category = models.CharField(max_length=12, choices=MarkupCategory.choices)
    basis = models.CharField(max_length=12, choices=MarkupBasis.choices, blank=True)
    rate = TrackedField()
    effective_from = models.DateField()
    reason = models.TextField()
    changed_by = models.CharField(max_length=20)
    changed_at = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(category__in=MarkupCategory.values), name="core_markup_category"
            ),
            models.CheckConstraint(
                condition=Q(basis="") | Q(basis__in=MarkupBasis.values), name="core_markup_basis"
            ),
            models.CheckConstraint(
                condition=~Q(reason="") & ~Q(changed_by=""), name="core_markup_filled"
            ),
            models.CheckConstraint(
                condition=Q(rate_value__isnull=True) | Q(rate_value__gte=0),
                name="core_markup_rate",
            ),
            models.CheckConstraint(
                condition=~Q(basis=MarkupBasis.PERCENT_OF_COST)
                | Q(rate_value__isnull=True)
                | Q(rate_value__lte=1),
                name="core_markup_fraction",
            ),
            models.CheckConstraint(
                condition=~Q(basis="") | Q(rate_m=Marker.UNKNOWN), name="core_markup_needs_basis"
            ),
        ]

    def __str__(self) -> str:
        scope = self.unit_id or "all units"
        return f"{self.category} markup for {scope} from {self.effective_from}"

    def save(self, *args: Any, **kwargs: Any) -> None:
        if not self._state.adding:
            raise CompanySettingChangeRefused("a markup base version is never changed")
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> NoReturn:
        raise CompanySettingChangeRefused("markup base versions are never deleted")


class BondingVersion(models.Model):
    """One version of the company's bonding (4D.3 "Bonding"; B15c3b plan Q7, Q8).

    Company-wide. Single and aggregate capacity are Tracked money, never negative; a blank
    value is Unknown, never zero (Appendix B B.3). surety_contact blank = Unknown. Never
    edited or deleted.
    """

    bonding_id = models.BigAutoField(primary_key=True)
    single_capacity = TrackedField()
    aggregate_capacity = TrackedField()
    surety_contact = models.TextField(blank=True)
    effective_from = models.DateField()
    reason = models.TextField()
    changed_by = models.CharField(max_length=20)
    changed_at = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=~Q(reason="") & ~Q(changed_by=""), name="core_bonding_filled"
            ),
            models.CheckConstraint(
                condition=(Q(single_capacity_value__isnull=True) | Q(single_capacity_value__gte=0))
                & (Q(aggregate_capacity_value__isnull=True) | Q(aggregate_capacity_value__gte=0)),
                name="core_bonding_capacity",
            ),
        ]

    def __str__(self) -> str:
        return f"bonding from {self.effective_from} #{self.bonding_id}"

    def save(self, *args: Any, **kwargs: Any) -> None:
        if not self._state.adding:
            raise CompanySettingChangeRefused("a bonding version is never changed")
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> NoReturn:
        raise CompanySettingChangeRefused("bonding versions are never deleted")


class CompanyLicense(models.Model):
    """One state licence record (4D.6 company_license, license_id uuid; B15c4a plan Q1, Q3).

    Company-wide (4D.6 has no business_unit column). The record holds only its permanent id;
    what it says lives in LicenseVersion rows. Never changed or deleted.
    """

    license_id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    created_by = models.CharField(max_length=20)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=~Q(created_by=""), name="core_companylicense_filled")
        ]

    def __str__(self) -> str:
        return f"licence {self.license_id}"

    def save(self, *args: Any, **kwargs: Any) -> None:
        if not self._state.adding:
            raise CompanySettingChangeRefused("a licence record is never changed")
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> NoReturn:
        raise CompanySettingChangeRefused("licence records are never deleted")


class LicenseVersion(models.Model):
    """One version of a licence (4D.3 "Licenses: state, type, number, holder entity, expiry").

    Text left blank reads Unknown; expires is a TrackedDate (blank = Unknown, not expired;
    plan Q4). The latest effective_from on or before a day is in effect (plan Q3). Never
    edited or deleted.
    """

    version_id = models.BigAutoField(primary_key=True)
    license = models.ForeignKey(CompanyLicense, on_delete=models.PROTECT, related_name="versions")
    state = models.CharField(max_length=100, blank=True)
    license_type = models.CharField(max_length=200, blank=True)
    number = models.CharField(max_length=100, blank=True)
    holder = models.CharField(max_length=200, blank=True)
    expires = TrackedDateField()
    effective_from = models.DateField()
    reason = models.TextField()
    changed_by = models.CharField(max_length=20)
    changed_at = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=~Q(reason="") & ~Q(changed_by=""), name="core_licenseversion_filled"
            ),
            models.CheckConstraint(
                condition=~Q(state="", license_type="", number="", holder="", expires_m="Unknown"),
                name="core_licenseversion_something",
            ),
        ]

    def __str__(self) -> str:
        return f"licence {self.license_id} from {self.effective_from} #{self.version_id}"

    def save(self, *args: Any, **kwargs: Any) -> None:
        if not self._state.adding:
            raise CompanySettingChangeRefused("a licence version is never changed")
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> NoReturn:
        raise CompanySettingChangeRefused("licence versions are never deleted")


class RegistrationVersion(models.Model):
    """One version of a unit's registration (4D.6 company_registration; B15c4a plan Q5).

    One row set per business unit (4D.6 primary key business_unit). Legal name, UEI and CAGE
    are text, blank = Unknown; sam_expires and last_checked are TrackedDates (blank =
    Unknown). Never edited or deleted.
    """

    registration_id = models.BigAutoField(primary_key=True)
    unit = models.ForeignKey(BusinessUnit, on_delete=models.PROTECT, related_name="registrations")
    legal_name = models.CharField(max_length=300, blank=True)
    uei = models.CharField(max_length=40, blank=True)
    cage = models.CharField(max_length=40, blank=True)
    # B156 (BS-085): the business address and contact printed on letters and forms.
    street = models.CharField(max_length=200, blank=True)
    city = models.CharField(max_length=100, blank=True)
    state = models.CharField(max_length=40, blank=True)
    zip_code = models.CharField(max_length=20, blank=True)
    phone = models.CharField(max_length=40, blank=True)
    email = models.CharField(max_length=200, blank=True)
    sam_expires = TrackedDateField()
    last_checked = TrackedDateField()
    effective_from = models.DateField()
    reason = models.TextField()
    changed_by = models.CharField(max_length=20)
    changed_at = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=~Q(reason="") & ~Q(changed_by=""), name="core_registration_filled"
            ),
        ]

    def __str__(self) -> str:
        return f"registration {self.unit_id} from {self.effective_from} #{self.registration_id}"

    def save(self, *args: Any, **kwargs: Any) -> None:
        if not self._state.adding:
            raise CompanySettingChangeRefused("a registration version is never changed")
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> NoReturn:
        raise CompanySettingChangeRefused("registration versions are never deleted")


class SizeStatus(models.TextChoices):
    """The company's size status for a NAICS code (4D.3 group (1)); blank = Unknown."""

    SMALL = "Small"
    OTHER_THAN_SMALL = "Other than small"
    UNKNOWN = "Unknown"


class Applies(models.TextChoices):
    """4D.6 regulatory_check.applies."""

    YES = "Yes"
    NO = "No"
    NOT_VERIFIED = "Not verified"


class SizeStatusVersion(models.Model):
    """One version of the size status for one NAICS code (4D.3 group (1); B15c4b).

    The size standard is text as the SBA table states it, never a number, held with the 4D.6
    regulatory_check columns inline (plan Q1-Q3): the Bid block copies them into the bid's
    own regulatory_check row at bid start. applies defaults to Not verified. The SAM.gov
    representation evidence file is optional (plan Q8). Never edited or deleted.
    """

    version_id = models.BigAutoField(primary_key=True)
    naics_code = models.CharField(max_length=20)
    status = models.CharField(max_length=16, choices=SizeStatus.choices)
    as_of = TrackedDateField()
    size_standard = models.TextField(blank=True)  # regulatory_check.verified_value
    citation = models.TextField(blank=True)
    official_source = models.TextField(blank=True)
    section = models.TextField(blank=True)
    url = models.TextField(blank=True)
    applies = models.CharField(max_length=12, choices=Applies.choices, default=Applies.NOT_VERIFIED)
    rationale = models.TextField(blank=True)
    checked_by = models.CharField(max_length=20, blank=True)
    checked_date = models.DateField(null=True, blank=True)
    evidence_name = models.CharField(max_length=255, blank=True)
    evidence_sha256 = models.CharField(max_length=64, blank=True)
    evidence_size = models.PositiveBigIntegerField(null=True, blank=True)
    effective_from = models.DateField()
    reason = models.TextField()
    changed_by = models.CharField(max_length=20)
    changed_at = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=~Q(reason="") & ~Q(changed_by="") & ~Q(naics_code=""),
                name="core_sizestatus_filled",
            ),
            models.CheckConstraint(
                condition=Q(status__in=SizeStatus.values), name="core_sizestatus_status"
            ),
            models.CheckConstraint(
                condition=Q(applies__in=Applies.values), name="core_sizestatus_applies"
            ),
            models.CheckConstraint(
                condition=Q(size_standard="") | ~Q(citation=""), name="core_sizestatus_citation"
            ),
            models.CheckConstraint(
                condition=Q(applies=Applies.NOT_VERIFIED)
                | (~Q(checked_by="") & Q(checked_date__isnull=False)),
                name="core_sizestatus_checked",
            ),
            models.CheckConstraint(
                condition=Q(evidence_name="", evidence_sha256="", evidence_size__isnull=True)
                | (~Q(evidence_name="") & ~Q(evidence_sha256="") & Q(evidence_size__isnull=False)),
                name="core_sizestatus_evidence",
            ),
        ]

    def __str__(self) -> str:
        return f"size status {self.naics_code} from {self.effective_from} #{self.version_id}"

    def save(self, *args: Any, **kwargs: Any) -> None:
        if not self._state.adding:
            raise CompanySettingChangeRefused("a size status version is never changed")
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> NoReturn:
        raise CompanySettingChangeRefused("size status versions are never deleted")


class CertificationType(models.TextChoices):
    """4D.3 group (2) certification types (B15c5a plan Q3); blank = Unknown.

    "State or local" covers 4D.3 "a state or local certification such as DBE, MBE or WBE";
    its name (DBE, MBE, WBE, ...) is the version's type_name, as is the name of "Other".
    """

    EIGHT_A = "8(a)"
    HUBZONE = "HUBZone"
    SDVOSB = "SDVOSB"
    WOSB = "WOSB"
    EDWOSB = "EDWOSB"
    STATE_OR_LOCAL = "State or local"
    OTHER = "Other"
    UNKNOWN = "Unknown"


class CompanyCertification(models.Model):
    """One socioeconomic certification record (4D.3 group (2); B15c5a plan Q1-Q2).

    4D.6 has no certification table; this is the smallest company table, on the B15c4a
    licence pattern. Company-wide (plan Q2). The record holds only its permanent id; what it
    says lives in CertificationVersion rows. Never changed or deleted.
    """

    certification_id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    created_by = models.CharField(max_length=20)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=~Q(created_by=""), name="core_companycertification_filled"
            )
        ]

    def __str__(self) -> str:
        return f"certification {self.certification_id}"

    def save(self, *args: Any, **kwargs: Any) -> None:
        if not self._state.adding:
            raise CompanySettingChangeRefused("a certification record is never changed")
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> NoReturn:
        raise CompanySettingChangeRefused("certification records are never deleted")


class CertificationVersion(models.Model):
    """One version of a certification (4D.3 "type, certifying body, number, issue and expiry
    dates and an evidence file; an expired certification fails").

    Text left blank reads Unknown; issued and expires are TrackedDates (blank = Unknown). The
    evidence file is optional (plan Q7). The latest effective_from on or before a day is in
    effect. Never edited or deleted.
    """

    version_id = models.BigAutoField(primary_key=True)
    certification = models.ForeignKey(
        CompanyCertification, on_delete=models.PROTECT, related_name="versions"
    )
    cert_type = models.CharField(max_length=16, choices=CertificationType.choices)
    type_name = models.CharField(max_length=200, blank=True)
    certifying_body = models.CharField(max_length=300, blank=True)
    number = models.CharField(max_length=100, blank=True)
    issued = TrackedDateField()
    expires = TrackedDateField()
    evidence_name = models.CharField(max_length=255, blank=True)
    evidence_sha256 = models.CharField(max_length=64, blank=True)
    evidence_size = models.PositiveBigIntegerField(null=True, blank=True)
    effective_from = models.DateField()
    reason = models.TextField()
    changed_by = models.CharField(max_length=20)
    changed_at = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=~Q(reason="") & ~Q(changed_by=""), name="core_certversion_filled"
            ),
            models.CheckConstraint(
                condition=Q(cert_type__in=CertificationType.values), name="core_certversion_type"
            ),
            models.CheckConstraint(
                condition=~Q(
                    cert_type=CertificationType.UNKNOWN,
                    type_name="",
                    certifying_body="",
                    number="",
                    issued_m="Unknown",
                    expires_m="Unknown",
                    evidence_sha256="",
                ),
                name="core_certversion_something",
            ),
            models.CheckConstraint(
                condition=Q(evidence_name="", evidence_sha256="", evidence_size__isnull=True)
                | (~Q(evidence_name="") & ~Q(evidence_sha256="") & Q(evidence_size__isnull=False)),
                name="core_certversion_evidence",
            ),
        ]

    def __str__(self) -> str:
        return (
            f"certification {self.certification_id} from {self.effective_from} #{self.version_id}"
        )

    def save(self, *args: Any, **kwargs: Any) -> None:
        if not self._state.adding:
            raise CompanySettingChangeRefused("a certification version is never changed")
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> NoReturn:
        raise CompanySettingChangeRefused("certification versions are never deleted")


class CmmcStatusKind(models.TextChoices):
    """4D.4 E CMMC status type for a business unit (B15c5b plan Q2); blank = Unknown."""

    CONDITIONAL = "Conditional"
    FINAL = "Final"
    UNKNOWN = "Unknown"


class CmmcLevel(models.TextChoices):
    """4D.4 E level and assessor type, spelled as cmmc_required lists them (plan Q2)."""

    LEVEL_1_SELF = "Level 1 (Self)"
    LEVEL_2_SELF = "Level 2 (Self)"
    LEVEL_2_C3PAO = "Level 2 (C3PAO)"
    LEVEL_3_DIBCAC = "Level 3 (DIBCAC)"
    UNKNOWN = "Unknown"


class CmmcVersion(models.Model):
    """One version of a business unit's CMMC detail (4D.3 group (3), 4D.4 E; B15c5b).

    4D.6 has no CMMC table; this is the smallest company table (plan Q1): one row set per
    business unit, a new version per save, the latest effective_from on or before a day in
    effect. Identifiers are text, one per line (plan Q3). The four dates are TrackedDates,
    blank = Unknown; on a Final status the open-items close date is Not applicable (plan Q4).
    The affirmation interval is a 4D.6 regulatory_check held inline, text with its citation,
    applies = Not verified until a person records Yes or No (plan Q5). Never edited or deleted.
    """

    version_id = models.BigAutoField(primary_key=True)
    unit = models.ForeignKey(BusinessUnit, on_delete=models.PROTECT, related_name="cmmc_versions")
    status_kind = models.CharField(max_length=12, choices=CmmcStatusKind.choices)
    level = models.CharField(max_length=20, choices=CmmcLevel.choices)
    identifiers = models.TextField(blank=True)  # CMMC unique identifiers, one per line
    status_date = TrackedDateField()
    expires = TrackedDateField()
    last_affirmed = TrackedDateField()
    close_by = TrackedDateField()  # conditional status: date its open items must be closed
    interval = models.TextField(blank=True)  # regulatory_check.verified_value
    interval_citation = models.TextField(blank=True)
    official_source = models.TextField(blank=True)
    section = models.TextField(blank=True)
    url = models.TextField(blank=True)
    applies = models.CharField(max_length=12, choices=Applies.choices, default=Applies.NOT_VERIFIED)
    rationale = models.TextField(blank=True)
    checked_by = models.CharField(max_length=20, blank=True)
    checked_date = models.DateField(null=True, blank=True)
    effective_from = models.DateField()
    reason = models.TextField()
    changed_by = models.CharField(max_length=20)
    changed_at = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=~Q(reason="") & ~Q(changed_by=""), name="core_cmmc_filled"
            ),
            models.CheckConstraint(
                condition=Q(status_kind__in=CmmcStatusKind.values), name="core_cmmc_kind"
            ),
            models.CheckConstraint(condition=Q(level__in=CmmcLevel.values), name="core_cmmc_level"),
            models.CheckConstraint(
                condition=Q(applies__in=Applies.values), name="core_cmmc_applies"
            ),
            models.CheckConstraint(
                condition=Q(interval="") | ~Q(interval_citation=""), name="core_cmmc_citation"
            ),
            models.CheckConstraint(
                condition=Q(applies=Applies.NOT_VERIFIED)
                | (~Q(interval="") & ~Q(checked_by="") & Q(checked_date__isnull=False)),
                name="core_cmmc_checked",
            ),
            models.CheckConstraint(
                condition=(Q(status_kind=CmmcStatusKind.FINAL) & Q(close_by_m="Not applicable"))
                | (~Q(status_kind=CmmcStatusKind.FINAL) & ~Q(close_by_m="Not applicable")),
                name="core_cmmc_close_by",
            ),
            models.CheckConstraint(
                condition=~Q(
                    status_kind=CmmcStatusKind.UNKNOWN,
                    level=CmmcLevel.UNKNOWN,
                    identifiers="",
                    status_date_m="Unknown",
                    expires_m="Unknown",
                    last_affirmed_m="Unknown",
                    close_by_m="Unknown",
                    interval="",
                ),
                name="core_cmmc_something",
            ),
        ]

    def __str__(self) -> str:
        return f"CMMC {self.unit_id} from {self.effective_from} #{self.version_id}"

    def save(self, *args: Any, **kwargs: Any) -> None:
        if not self._state.adding:
            raise CompanySettingChangeRefused("a CMMC version is never changed")
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> NoReturn:
        raise CompanySettingChangeRefused("CMMC versions are never deleted")


class TimingKey(models.TextChoices):
    """The two timing settings 4D.3 and 7.3 name; not Appendix B rows (B15a Q9, B15c6a Q1)."""

    SAM_RECHECK = "SAM.gov re-check window", "SAM.gov re-check window"  # days, 9.8 check 3
    LATE_CHANGE = "Late-change window", "Late-change window"  # hours before the deadline, 7.3
    # B76b: 9.10 "the company threshold (Unknown until set)", a whole percent; not an
    # Appendix B row. TODO(design): kept with the timing settings (smallest versioned store).
    SUPPLIER_RATING = "Supplier rating threshold", "Supplier rating threshold"


class TimingSetting(models.Model):
    """One version of a company timing setting (4D.3 group (4), 7.3; B15c6a plan Q1-Q4).

    value is a Tracked whole number (days for the re-check window, hours for the late-change
    window): plain, or Known zero with the reason. No row = Unknown (the re-check window has no
    default, 9.8 check 3). changed_by "" = the 0018 seed (one per key). Never edited or deleted.
    """

    setting_id = models.BigAutoField(primary_key=True)
    key = models.CharField(max_length=40, choices=TimingKey.choices)
    value = TrackedField()
    effective_from = models.DateField()
    reason = models.TextField()
    changed_by = models.CharField(max_length=20, blank=True)
    changed_at = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=Q(key__in=TimingKey.values), name="core_timing_key"),
            models.CheckConstraint(condition=~Q(reason=""), name="core_timing_reason"),
            models.CheckConstraint(
                condition=Q(value_value__isnull=False) & Q(value_value__gte=0),
                name="core_timing_value",
            ),
            models.UniqueConstraint(
                fields=["key"], condition=Q(changed_by=""), name="core_timing_one_seed"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.key} from {self.effective_from} #{self.setting_id}"

    def save(self, *args: Any, **kwargs: Any) -> None:
        if not self._state.adding:
            raise CompanySettingChangeRefused("a timing setting version is never changed")
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> NoReturn:
        raise CompanySettingChangeRefused("timing setting versions are never deleted")


# --- B15c6b: ROM settings (4D.3 "ROM settings", 7.4g, Appendix B PD-11) ---


class RomClass(models.TextChoices):
    """The three ROM classes of 7.4g (its rom_estimate.rom_class CHECK, word for word)."""

    R1 = "R1 Quantity-based", "R1 Quantity-based"
    R2 = "R2 Unit-cost from history", "R2 Unit-cost from history"
    R3 = "R3 Budget allowance", "R3 Budget allowance"


class RomScope(models.TextChoices):
    """4D.3 "ROM required for all non-self-performed packages or only above a dollar value"."""

    ALL = "All packages", "All packages"
    ABOVE = "Above a dollar value", "Above a dollar value"


def _rom_change_constraints() -> list[models.BaseConstraint]:
    """The request-and-version rules every ROM setting row shares (B15c1 pattern, plan Q5)."""
    pending, approved = RequestStatus.PENDING, RequestStatus.APPROVED
    return [
        models.CheckConstraint(
            condition=Q(status__in=RequestStatus.values), name="%(app_label)s_%(class)s_status"
        ),
        models.CheckConstraint(
            condition=~Q(reason="") & ~Q(requested_by=""), name="%(app_label)s_%(class)s_reason"
        ),
        models.CheckConstraint(
            condition=(
                Q(status=pending) & Q(decided_by="") & Q(decided_at__isnull=True)
                | Q(status=RequestStatus.WITHDRAWN)
                & Q(decided_by=models.F("requested_by"))
                & Q(decided_at__isnull=False)
                | Q(status__in=[approved, RequestStatus.DECLINED])
                & ~Q(decided_by="")
                & ~Q(decided_by=models.F("requested_by"))
                & Q(decided_at__isnull=False)
            ),
            name="%(app_label)s_%(class)s_decided",
        ),
        models.CheckConstraint(
            condition=Q(status=approved, effective_from__isnull=False)
            | ~Q(status=approved) & Q(effective_from__isnull=True, superseded_at__isnull=True),
            name="%(app_label)s_%(class)s_effective",
        ),
    ]


class RomChange(models.Model):
    """One asked-for change of a ROM setting; once approved, it is that setting's version.

    PD-11 is a protected setting (Appendix B): a change takes effect only when the Compliance
    Officer or an Administrator other than the asker approves it (effective_from = approval
    time; the older version gets superseded_at). A pending row is decided once, an approved
    row superseded once; nothing is ever edited or deleted. No approved row = Unknown.
    """

    reason = models.TextField()
    requested_by = models.CharField(max_length=20)
    requested_at = models.DateTimeField(default=timezone.now)
    status = models.CharField(
        max_length=10, choices=RequestStatus.choices, default=RequestStatus.PENDING
    )
    decided_by = models.CharField(max_length=20, blank=True)
    decided_at = models.DateTimeField(null=True, blank=True)
    decision_reason = models.TextField(blank=True)
    effective_from = models.DateTimeField(null=True, blank=True)
    superseded_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        abstract = True

    def save(self, *args: Any, **kwargs: Any) -> None:
        if not self._state.adding:
            old = type(self).objects.get(pk=self.pk)  # type: ignore[attr-defined]
            if old.status == RequestStatus.PENDING:
                keep = {"status", "decided_by", "decided_at", "decision_reason", "effective_from"}
            elif old.status == RequestStatus.APPROVED and old.superseded_at is None:
                keep = {"superseded_at"}
            else:
                keep = set()
            fixed = [f.attname for f in self._meta.concrete_fields if f.name not in keep]
            if any(getattr(old, a) != getattr(self, a) for a in fixed):
                raise CompanySettingChangeRefused("a ROM setting change is never edited")
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> NoReturn:
        raise CompanySettingChangeRefused("ROM setting changes are never deleted")


def _one_pending_one_current(*keys: Any) -> list[models.BaseConstraint]:
    pending = Q(status=RequestStatus.PENDING)
    current = Q(status=RequestStatus.APPROVED, superseded_at__isnull=True)
    return [
        models.UniqueConstraint(*keys, condition=pending, name="%(app_label)s_%(class)s_pending"),
        models.UniqueConstraint(*keys, condition=current, name="%(app_label)s_%(class)s_current"),
    ]


class RomBand(RomChange):
    """Default accuracy band of one ROM class, in percent, and its mapped class (7.4g, 4D.3).

    Both bounds entered (low <= 0 <= high, 4D.3) or both Unknown; mapped_class "" = Unknown
    (AT-ROM10). Company-wide: 4D.3 names no business unit for this row (plan Q2).
    """

    change_id = models.BigAutoField(primary_key=True)
    rom_class = models.CharField(max_length=30, choices=RomClass.choices)
    mapped_class = models.CharField(max_length=80, blank=True)
    low_pct = TrackedField()
    high_pct = TrackedField()

    class Meta:
        constraints = [
            *_rom_change_constraints(),
            *_one_pending_one_current(models.F("rom_class")),
            models.CheckConstraint(
                condition=Q(rom_class__in=RomClass.values), name="core_romband_class"
            ),
            models.CheckConstraint(
                condition=Q(low_pct_value__isnull=True, high_pct_value__isnull=True)
                | Q(low_pct_value__isnull=False, high_pct_value__isnull=False)
                & Q(low_pct_value__lte=0, high_pct_value__gte=0),
                name="core_romband_bounds",
            ),
        ]

    def __str__(self) -> str:
        return f"ROM band {self.rom_class} #{self.change_id} ({self.status})"


class RomOhpAllowance(RomChange):
    """Sub overhead and profit allowance of one trade, in percent (7.4g input table, 4D.3).

    TODO(design): no trade list is named in 7.4g or the 7.4b Lists; trade is free text (Q3).
    """

    change_id = models.BigAutoField(primary_key=True)
    trade = models.CharField(max_length=80)
    allowance_pct = TrackedField()

    class Meta:
        constraints = [
            *_rom_change_constraints(),
            *_one_pending_one_current(Lower("trade")),
            models.CheckConstraint(condition=~Q(trade=""), name="core_romohp_trade"),
            models.CheckConstraint(
                condition=Q(allowance_pct_value__isnull=False, allowance_pct_value__gte=0),
                name="core_romohp_value",
            ),
        ]

    def __str__(self) -> str:
        return f"Sub OH&P {self.trade} #{self.change_id} ({self.status})"


class RomRequirement(RomChange):
    """Whether a ROM is required for every non-self-performed package or only above a value.

    No approved row = "All packages" (4D.3 default). "Above a dollar value" holds an amount
    above 0; "All packages" holds Not applicable.
    """

    change_id = models.BigAutoField(primary_key=True)
    scope = models.CharField(max_length=24, choices=RomScope.choices)
    above_amount = TrackedField()

    class Meta:
        constraints = [
            *_rom_change_constraints(),
            *_one_pending_one_current(models.F("status")),  # one row of its kind
            models.CheckConstraint(
                condition=Q(scope=RomScope.ALL, above_amount_m=Marker.NOT_APPLICABLE)
                | Q(scope=RomScope.ABOVE, above_amount_m=Marker.NONE, above_amount_value__gt=0),
                name="core_romrequired_scope",
            ),
        ]

    def __str__(self) -> str:
        return f"ROM required {self.scope} #{self.change_id} ({self.status})"


# --- B15d2: install settings stored in the app (4B, 4.4, 7.9c) ---


class InstallSettingKey(models.TextChoices):
    """The 4B install answers kept in the app (B15d2 plan). Host answers stay in /etc/bidsuite."""

    ERP_FORMAT = "ERP export format", "ERP export format"
    SMTP_SERVER = "SMTP server", "SMTP server"  # blank = No email (4B default, plan Q2)
    SMTP_PORT = "SMTP port", "SMTP port"
    OUTBOUND_ADDRESS = "Outbound address", "Outbound address"  # 7.9c Administration -> Email
    SMTP_SECURITY = "SMTP security", "SMTP security"  # B89; blank = None (plain SMTP)
    SMTP_USERNAME = "SMTP user name", "SMTP user name"  # B89; blank = no sign-in
    # B89: SMTP password: ciphertext only (app.core.secretbox).
    SMTP_PASSWORD = "SMTP password", "SMTP password"  # pragma: allowlist secret
    BACKUP_SCHEDULE = "Backup schedule", "Backup schedule"
    BACKUP_LOCATION = "Second backup location", "Second backup location"  # 4.4; blank = none
    BACKUP_TIME = "Backup time", "Backup time"  # B89; HH:MM, company time zone; blank = 02:00
    # B93 (11.1 "flagged after a set period without sign-in"); whole days; blank = not set.
    ACCOUNT_FLAG_DAYS = "Account flag days", "Account flag days"
    # B116: "On" = local accounts skip authenticator-app enrolment, honoured only while the
    # instance mode is Test (owner request 2026-12-21; TODO(design): 11.1 requires MFA).
    TEST_MFA_WAIVER = "Test-mode 2FA waiver", "Test-mode 2FA waiver"


class ErpFormat(models.TextChoices):
    """4B "ERP export format: generic accounting export (the company's accounting-system import
    template, uploaded), or generic CSV" (design revision 30)."""

    GENERIC_CSV = "Generic CSV", "Generic CSV"
    ACCOUNTING = "Generic accounting export", "Generic accounting export"


class BackupSchedule(models.TextChoices):
    """4B names one schedule, "nightly". B89 adds Weekly and Off so the schedule can be set
    after install (TODO(design): 4B names no other frequency; B89 plan Q4)."""

    NIGHTLY = "Nightly", "Nightly"
    WEEKLY = "Weekly (Sunday)", "Weekly (Sunday)"
    OFF = (
        "Off (backups only when an Administrator runs one)",
        ("Off (backups only when an Administrator runs one)"),
    )


class SmtpSecurity(models.TextChoices):
    """B89: how the connection to the SMTP server is protected (TODO(design): 4B and 7.9c
    name no TLS mode; plan Q2)."""

    STARTTLS = "STARTTLS", "STARTTLS (usually port 587)"
    SSL = "SSL/TLS", "SSL/TLS (usually port 465)"
    NONE = "None", "None (plain SMTP, usually port 25)"


class InstallSetting(models.Model):
    """One version of one 4B install answer stored in the app (B15d2 plan Q1-Q6).

    value is text; "" = not set (No email, no second location). changed_by "" = the 0020 seed.
    The latest version on or before a day is in effect. Never edited or deleted.
    """

    setting_id = models.BigAutoField(primary_key=True)
    key = models.CharField(max_length=40, choices=InstallSettingKey.choices)
    value = models.CharField(max_length=255, blank=True)
    effective_from = models.DateField()
    reason = models.TextField()
    changed_by = models.CharField(max_length=20, blank=True)
    changed_at = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(key__in=InstallSettingKey.values), name="core_install_key"
            ),
            models.CheckConstraint(condition=~Q(reason=""), name="core_install_reason"),
            models.CheckConstraint(
                condition=~Q(key=InstallSettingKey.ERP_FORMAT) | Q(value__in=ErpFormat.values),
                name="core_install_erp",
            ),
            models.CheckConstraint(
                condition=~Q(key=InstallSettingKey.BACKUP_SCHEDULE)
                | Q(value__in=BackupSchedule.values),
                name="core_install_schedule",
            ),
            models.CheckConstraint(
                condition=~Q(key=InstallSettingKey.SMTP_SECURITY)
                | Q(value__in=["", *SmtpSecurity.values]),
                name="core_install_smtp_security",
            ),
            models.CheckConstraint(
                condition=~Q(key=InstallSettingKey.TEST_MFA_WAIVER) | Q(value__in=["", "On"]),
                name="core_install_mfa_waiver",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.key} from {self.effective_from} #{self.setting_id}"

    def save(self, *args: Any, **kwargs: Any) -> None:
        if not self._state.adding:
            raise CompanySettingChangeRefused("an install setting version is never changed")
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> NoReturn:
        raise CompanySettingChangeRefused("install setting versions are never deleted")


# --- Items (design 6.2, B16) -----------------------------------------------------


class ItemChangeRefused(Exception):
    """B16 (6.2): Item IDs are permanent and items are never deleted."""


class ItemOrigin(models.TextChoices):
    TAKEOFF = "TAKEOFF"
    EST = "EST"
    PUR = "PUR"
    SVC = "SVC"


class ItemStatus(models.TextChoices):
    ACTIVE = "Active"
    SUPERSEDED = "Superseded"


class Item(models.Model):
    """One item of a bid (6.2): key (bid_id, item_id), unique within the bid and permanent.

    The database refuses a changed Item ID or bid (trigger item_id_immutable), any delete
    (trigger item_no_delete) and a parent from another bid (composite FOREIGN KEY), all
    added by migration 0021. Every reference to an item is a ForeignObject on
    (bid, item_id) with the composite FOREIGN KEY added by app.core.items.item_reference().
    A composite-key model cannot be registered in the Django admin (6.2).
    bid is the 6.2 ForeignKey to estimating.Bid (B17a, migration core 0022; the column is
    still bid_id, with the 6.2 REFERENCES bid(bid_id) constraint).
    """

    pk = models.CompositePrimaryKey("bid_id", "item_id")
    bid = models.ForeignKey("estimating.Bid", on_delete=models.PROTECT, related_name="items")
    item_id = models.TextField()  # immutable; unique within the bid
    origin = models.TextField(choices=ItemOrigin.choices)
    parent_item_id = models.TextField(null=True, blank=True)  # noqa: DJ001 (6.2: same bid as the child)
    parent = models.ForeignObject(
        "self",
        on_delete=models.PROTECT,
        null=True,
        related_name="children",
        from_fields=("bid", "parent_item_id"),
        to_fields=("bid", "item_id"),
    )
    work_package = models.TextField(null=True, blank=True)  # noqa: DJ001 (6.2 DDL)
    cost_code = models.TextField(null=True, blank=True)  # noqa: DJ001 (6.2 DDL)
    description = models.TextField()
    status = models.TextField(choices=ItemStatus.choices, default=ItemStatus.ACTIVE)
    current_rev = models.TextField()
    created_at = models.DateTimeField(default=timezone.now)
    created_by = models.ForeignKey(
        "core.User", on_delete=models.PROTECT, related_name="items_created"
    )

    class Meta:
        db_table = "item"
        constraints = [
            models.CheckConstraint(
                condition=Q(origin__in=ItemOrigin.values), name="item_origin_valid"
            ),
            models.CheckConstraint(
                condition=Q(status__in=ItemStatus.values), name="item_status_valid"
            ),
        ]

    _loaded_key: tuple[str, str] | None = None

    def __str__(self) -> str:
        return f"item {self.bid_id} {self.item_id}"

    def save(self, *args: Any, **kwargs: Any) -> None:
        # Django saves a composite-key row by its current key: a changed key would INSERT
        # a second item instead of renumbering, so refuse it here as the trigger does.
        if self._loaded_key is not None and self._loaded_key != self._key():
            raise ItemChangeRefused("Item IDs are permanent")
        super().save(*args, **kwargs)
        self._loaded_key = self._key()

    def delete(self, *args: Any, **kwargs: Any) -> NoReturn:
        raise ItemChangeRefused("Items are never deleted; set status = Superseded")

    @classmethod
    def from_db(
        cls, db: str | None, field_names: Any, values: Any, *, fetch_mode: Any = None
    ) -> Item:
        row = super().from_db(db, field_names, values, fetch_mode=fetch_mode)
        row._loaded_key = row._key()
        return row

    @property
    def audit_bid_ref(self) -> str:
        """B12a: fills the change log's bid_id."""
        return str(self.bid_id)

    def _key(self) -> tuple[str, str]:
        return (str(self.bid_id), str(self.item_id))


# --- B67a: company takeoff intake defaults (8.1 step 1, 8.3b) ---


class IntakeDefaultVersion(SettingVersion):
    """One version of the company Takeoff intake defaults (8.3b; Administrator → Company
    settings → Takeoff intake defaults). answers maps an intake question key (8.1 step 1,
    app.takeoff.intake.QUESTIONS) to the company's answer; a key left out is a blank default
    and makes that question mandatory on every bid. scale_tolerance is the company
    scale-check tolerance as a fraction of the written value (8.3b: Unknown until set).
    No row = no defaults at all."""

    version_id = models.BigAutoField(primary_key=True)
    version = models.PositiveIntegerField(unique=True)
    answers = models.JSONField(default=dict, blank=True)
    scale_tolerance = TrackedField()
    effective_from = models.DateTimeField(default=timezone.now)
    changed_by = models.CharField(max_length=20)
    reason = models.TextField()
    superseded_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=Q(version__gte=1), name="core_intakedef_1"),
            models.CheckConstraint(
                condition=~Q(changed_by="") & ~Q(reason=""), name="core_intakedef_filled"
            ),
            models.CheckConstraint(
                condition=Q(scale_tolerance_value__isnull=True)
                | Q(scale_tolerance_value__gt=0) & Q(scale_tolerance_value__lt=1),
                name="core_intakedef_tolerance",
            ),
        ]

    def __str__(self) -> str:
        return f"takeoff intake defaults v{self.version}"


# --- B74a: retention clock and legal hold (11.6 Retention and purge) ---

CLOCK_KINDS = ("FinalPayment", "Archive")  # 11.6: final payment (7.12a) or archive (no contract)


class RetentionClock(models.Model):
    """11.6: the retention clock of one bid (bid_ref as BidFile). The clock starts on the
    final-payment date (kind FinalPayment) or at archive for a bid with no contract (kind
    Archive). regulatory_years is the period recorded as a regulatory_check against the
    contract's regulation baseline; NULL = Unknown (never guessed). Never deleted."""

    bid_ref = models.CharField(max_length=64, primary_key=True)
    kind = models.CharField(max_length=20)
    starts_on = models.DateField()
    regulatory_years = models.PositiveIntegerField(null=True, blank=True)
    regulatory_check = models.CharField(max_length=64, blank=True, default="")
    set_by = models.CharField(max_length=20)
    set_at = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=Q(kind__in=CLOCK_KINDS), name="core_retclock_kind"),
            models.CheckConstraint(
                condition=Q(kind="FinalPayment") | Q(regulatory_years__isnull=True),
                name="core_retclock_archive_no_period",
            ),
        ]

    def __str__(self) -> str:
        return f"bid {self.bid_ref} retention clock from {self.starts_on}"

    def delete(self, *args: object, **kwargs: object) -> NoReturn:
        raise ValueError("a retention clock is never deleted")


class LegalHold(models.Model):
    """11.6: a protest, claim, dispute, audit, investigation or a Contracts Lead hold stops
    every clock of the bid until released with a reason. Kept after release, never deleted."""

    hold_id = models.BigAutoField(primary_key=True)
    bid_ref = models.CharField(max_length=64, db_index=True)
    reason = models.TextField()
    source = models.CharField(max_length=80, blank=True, default="")  # e.g. contract_change:CC-0001
    set_by = models.CharField(max_length=20)
    set_at = models.DateTimeField(default=timezone.now)
    released_by = models.CharField(max_length=20, blank=True, default="")
    released_at = models.DateTimeField(null=True, blank=True)
    release_reason = models.TextField(blank=True, default="")

    class Meta:
        constraints = [
            models.CheckConstraint(condition=~Q(reason=""), name="core_legalhold_reason"),
            models.CheckConstraint(
                condition=(Q(released_at__isnull=True) & Q(released_by="") & Q(release_reason=""))
                | (Q(released_at__isnull=False) & ~Q(released_by="") & ~Q(release_reason="")),
                name="core_legalhold_release",
            ),
            models.UniqueConstraint(
                fields=["bid_ref", "source"],
                condition=Q(released_at__isnull=True) & ~Q(source=""),
                name="core_legalhold_one_open_per_source",
            ),
        ]

    def __str__(self) -> str:
        return f"bid {self.bid_ref} legal hold {self.hold_id}"

    def delete(self, *args: object, **kwargs: object) -> NoReturn:
        raise ValueError("a legal hold is never deleted")


class PurgeRecord(models.Model):
    """11.6 purge of one stored file (block B74c, carried over from PR #153): "an
    Administrator action, a reason and an audit entry". The register row (BidFile) stays and
    its download is then refused as "stored file missing" (B13b); the stored bytes are
    removed. Never changed, never deleted."""

    purge_id = models.BigAutoField(primary_key=True)
    file = models.OneToOneField(BidFile, on_delete=models.PROTECT, related_name="+")
    purged_by = models.CharField(max_length=20)
    purged_at = models.DateTimeField(default=timezone.now)
    reason = models.TextField()

    class Meta:
        constraints = [
            models.CheckConstraint(condition=~Q(reason=""), name="core_purgerecord_reason"),
        ]

    def __str__(self) -> str:
        return f"purge of file {self.file_id}"

    def save(self, *args: Any, **kwargs: Any) -> None:
        if not self._state.adding:
            raise ValueError("a purge record is never changed")
        super().save(*args, **kwargs)

    def delete(self, *args: object, **kwargs: object) -> NoReturn:
        raise ValueError("a purge record is never deleted")

    @property
    def audit_bid_ref(self) -> str:
        return self.file.bid_ref


class HelpTopicRefused(Exception):
    """help_topic rows are never changed or deleted; a change is a new version."""


class HelpTopic(models.Model):
    """help_topic (6.3; block B82a): one version of one Help topic or glossary term.

    Shipped from the in-program Help and glossary (app/core/help_topics.json, seeded by
    seed_library at install) and published by Administrators as a new version, like other
    library items (4C). The Help page and the Help assistant (10.6a) read only these rows,
    each key at its newest version. published_by is the Administrator's person ID, or "" for
    a shipped topic (as LibraryVersion).
    """

    topic_id = models.BigAutoField(primary_key=True)
    key = models.SlugField(max_length=80)
    version = models.PositiveIntegerField()
    page = models.CharField(max_length=80, blank=True)  # URL name of the page; "" = none
    title = models.CharField(max_length=200)
    body = models.TextField()
    glossary = models.BooleanField(default=False)
    published_by = models.CharField(max_length=20, blank=True)
    published_at = models.DateTimeField(default=timezone.now)

    class Meta:
        db_table = "help_topic"
        constraints = [
            models.UniqueConstraint(fields=["key", "version"], name="help_topic_key_version"),
            models.CheckConstraint(condition=Q(version__gte=1), name="help_topic_version_1"),
            models.CheckConstraint(
                condition=~Q(title="") & ~Q(body=""), name="help_topic_title_body"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.key} v{self.version}"

    def save(self, *args: Any, **kwargs: Any) -> None:
        if not self._state.adding:
            raise HelpTopicRefused("a published Help topic is never changed")
        super().save(*args, **kwargs)

    def delete(self, *args: object, **kwargs: object) -> NoReturn:
        raise HelpTopicRefused("published Help topics are never deleted")


class UserPreference(models.Model):
    """user_preference (6.3; block B82c1): one row per user.

    B82c1 builds only "first-time tips dismissed" (11.2a "tips are remembered per person"):
    tips = {page URL name: {"opens": n, "dismissed": true or false}}. B83c adds theme (Light or
    Dark, 11.2a "Visual system"); grid spacing and notification mode, digest time and time
    zone are added by B83d.

    TODO(design): 6.3 names "first-time tips dismissed" only; the open count that stops a tip
    after the third visit (11.2a) is kept beside it in the same field.
    """

    user = models.OneToOneField(
        User, on_delete=models.PROTECT, primary_key=True, related_name="preference"
    )
    tips = models.JSONField(default=dict, blank=True)
    # B83c: TODO(design): 6.3 gives no default theme; a person who never chose one sees Light.
    theme = models.CharField(max_length=5, default="Light")
    # B83d1 (6.3, 11.2a): grid spacing, notification mode, digest time and time zone.
    # TODO(design): 6.3 gives no default spacing (Comfortable), digest time (07:00) or digest
    # time zone (UTC, the install's TIME_ZONE; no company time zone is designed).
    grid_spacing = models.CharField(max_length=11, default="Comfortable")
    notify_mode = models.CharField(max_length=12, default="Daily digest")  # 11.2a default
    digest_time = models.TimeField(default=time(7, 0))
    digest_tz = models.CharField(max_length=64, default="UTC")
    updated = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "user_preference"
        constraints = [
            models.CheckConstraint(
                condition=Q(theme__in=("Light", "Dark")), name="user_preference_theme"
            ),
            models.CheckConstraint(
                condition=Q(grid_spacing__in=("Compact", "Comfortable")),
                name="user_preference_grid_spacing",
            ),
            models.CheckConstraint(
                condition=Q(notify_mode__in=("At once", "Daily digest")),
                name="user_preference_notify_mode",
            ),
            models.CheckConstraint(condition=~Q(digest_tz=""), name="user_preference_digest_tz"),
        ]

    def __str__(self) -> str:
        return f"preferences of {self.user_id}"


NOTIFICATION_KINDS = ("Ordinary", "Waiting on you")


class Notification(models.Model):
    """One in-app notification to one person (block B83d1; design 11.2a "Notifications",
    6.3 user_preference). An Ordinary notification arrives at once or in the person's daily
    digest, as they chose; one for an item waiting on the person arrives at once whatever the
    mode. Deadline notices (11.6) stay deadline_notice rows and always arrive at once.

    delivered_at is empty until the notification arrives; digest is the local date of the
    daily digest that brought it (empty when it arrived at once). key (when given) makes a
    notification once per person, so a rerun never sends twice. Never deleted.

    TODO(design): 6.3 names no table for ordinary notifications; this is the smallest one.
    """

    notification_id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    recipient = models.ForeignKey(User, on_delete=models.PROTECT, related_name="+")
    kind = models.CharField(max_length=14)
    key = models.TextField(default="", blank=True)
    text = models.TextField()
    link = models.TextField(default="", blank=True)  # a same-site path, or ""
    bid_id = models.UUIDField(null=True, blank=True)
    created_at = models.DateTimeField(default=timezone.now)
    delivered_at = models.DateTimeField(null=True, blank=True)
    digest = models.DateField(null=True, blank=True)
    email = models.TextField(default="", blank=True)  # "sent", "No email", "no address", ...
    read_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "notification"
        constraints = [
            models.CheckConstraint(
                condition=Q(kind__in=NOTIFICATION_KINDS), name="notification_kind"
            ),
            models.CheckConstraint(condition=~Q(text=""), name="notification_text"),
            models.UniqueConstraint(
                fields=["recipient", "key"], condition=~Q(key=""), name="notification_once"
            ),
        ]
        indexes = [models.Index(fields=["recipient", "delivered_at"], name="notification_user_idx")]

    def __str__(self) -> str:
        return f"{self.kind} notification to {self.recipient_id}"

    def delete(self, *args: object, **kwargs: object) -> NoReturn:
        raise NotificationRefused("notifications are never deleted")


class NotificationRefused(Exception):
    """notification rows are never deleted."""


class UsabilityRefused(Exception):
    """usability_response rows are never changed or deleted."""


class UsabilityResponse(models.Model):
    """One participant's System Usability Scale answers for one release (11.2a "Usability
    measure"; block B82c2), kept after the bid-team task test (AT-UI4).

    TODO(design): 6.3 names no table for it: one row per participant and release, with the
    ten answers (1 to 5) as given; the design gives neither the statements nor the scoring,
    so no score is stored. release is the BidSuite release as the participant reads it from
    the host (`sudo bidsuite versions`), because the app cannot see its own release (B15d1).
    """

    response_id = models.BigAutoField(primary_key=True)
    release = models.CharField(max_length=60)
    participant = models.ForeignKey(User, on_delete=models.PROTECT, related_name="+")
    answers = models.JSONField()
    recorded_at = models.DateTimeField(default=timezone.now)

    class Meta:
        db_table = "usability_response"
        constraints = [
            models.UniqueConstraint(
                fields=["release", "participant"], name="usability_one_per_release"
            ),
            models.CheckConstraint(condition=~Q(release=""), name="usability_release_named"),
        ]

    def __str__(self) -> str:
        return f"usability {self.release} {self.participant_id}"

    def save(self, *args: Any, **kwargs: Any) -> None:
        if not self._state.adding:
            raise UsabilityRefused("usability answers are never changed")
        super().save(*args, **kwargs)

    def delete(self, *args: object, **kwargs: object) -> NoReturn:
        raise UsabilityRefused("usability answers are never deleted")


class UserDraft(models.Model):
    """user_draft (6.3; block B83b): a form kept while the person types (11.2a "Autosave and
    undo"). One draft per person and record. record_key is the record's ID within its type
    (blank for a record not yet added); base_row_version is the record's row version when the
    draft began (drafts.row_version), so a draft of a record changed since opens the conflict
    screen. A draft changes no record, gate, status or log: it is not change-logged
    (audit.UNLOGGED) and is deleted when the person saves or discards it.
    """

    draft_id = models.BigAutoField(primary_key=True)
    user = models.ForeignKey(User, on_delete=models.PROTECT, related_name="+")
    record_type = models.CharField(max_length=100)
    record_key = models.CharField(max_length=200, blank=True)
    bid_id = models.CharField(max_length=64, blank=True)
    base_row_version = models.CharField(max_length=32, blank=True)
    field_values = models.JSONField(default=dict, blank=True)
    created = models.DateTimeField(default=timezone.now)
    last_saved = models.DateTimeField(default=timezone.now)

    class Meta:
        db_table = "user_draft"
        constraints = [
            models.UniqueConstraint(
                fields=["user", "record_type", "record_key", "bid_id"], name="user_draft_one"
            ),
        ]

    def __str__(self) -> str:
        return f"draft of {self.user_id}: {self.record_type} {self.record_key}"


class GridViewRefused(Exception):
    """grid_view rows are never deleted."""


class GridView(models.Model):
    """grid_view (6.3; block B83d2a): a saved view of one register grid (11.2a "Grids"):
    the columns shown, the f_<column> filters and the sort. A view belongs to its owner, or
    is shared by an Administrator with every holder of one designation; a shared view is
    read-only for others, and anyone can save a copy as their own (6.3).

    page is the register grid's key (app.estimating.grids.GRIDS). Saving again under the
    same name changes the view (a logged change); views are never deleted.
    TODO(design): 6.3 names no delete; a person's views are kept, as other records.
    """

    view_id = models.BigAutoField(primary_key=True)
    page = models.CharField(max_length=40)
    name = models.CharField(max_length=80)
    owner = models.ForeignKey(
        User, on_delete=models.PROTECT, related_name="+", null=True, blank=True
    )
    shared_designation = models.CharField(
        max_length=40, choices=DESIGNATION_CHOICES, default="", blank=True
    )
    columns = models.JSONField(default=list, blank=True)  # column names, [] = every column
    filters = models.JSONField(default=dict, blank=True)  # {column name: filter text}
    sort = models.CharField(max_length=80, default="", blank=True)  # <column> or -<column>
    created_by = models.ForeignKey(User, on_delete=models.PROTECT, related_name="+")
    shared_by = models.ForeignKey(
        User, on_delete=models.PROTECT, related_name="+", null=True, blank=True
    )
    created = models.DateTimeField(default=timezone.now)

    class Meta:
        db_table = "grid_view"
        constraints = [
            models.CheckConstraint(
                condition=Q(owner__isnull=False, shared_designation="", shared_by__isnull=True)
                | Q(
                    owner__isnull=True,
                    shared_designation__in=[d.value for d in Designation],
                    shared_by__isnull=False,
                ),
                name="grid_view_owner_or_shared",
            ),
            models.CheckConstraint(condition=~Q(name=""), name="grid_view_name"),
            models.UniqueConstraint(
                fields=["owner", "page", "name"],
                condition=Q(owner__isnull=False),
                name="grid_view_owner_name",
            ),
            models.UniqueConstraint(
                fields=["shared_designation", "page", "name"],
                condition=Q(owner__isnull=True),
                name="grid_view_shared_name",
            ),
        ]

    def __str__(self) -> str:
        return f"grid view {self.view_id}: {self.page} {self.name}"

    def delete(self, *args: object, **kwargs: object) -> NoReturn:
        raise GridViewRefused("grid views are never deleted")


class ProductionRate(models.Model):
    """One of the company's own production rates (B160): how much of a task one labor-hour does.
    A change is a new row that names the one it replaces; a retired rate is no longer offered.
    Never deleted.
    TODO(design): 7.6 takes the rate and its basis typed on each T5 line and 7.4e keeps unit
    costs only; no company list is defined (owner request 2026-12-28)."""

    rate_id = models.BigAutoField(primary_key=True)
    task = models.CharField(max_length=200)
    unit = models.CharField(max_length=4, choices=[(u, u) for u in RATE_UNITS])
    per_hour = models.DecimalField(max_digits=18, decimal_places=4)
    wage_class = models.CharField(max_length=120, blank=True)
    conditions = models.CharField(max_length=300, blank=True)
    source = models.TextField()
    as_of = models.DateField()
    replaces = models.OneToOneField(
        "self", on_delete=models.PROTECT, null=True, blank=True, related_name="replaced_by"
    )
    retired_at = models.DateTimeField(null=True, blank=True)
    retired_by = models.CharField(max_length=20, blank=True)
    created_by = models.CharField(max_length=20)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=~Q(task="") & ~Q(source="") & Q(unit__in=RATE_UNITS),
                name="core_productionrate_filled",
            ),
            models.CheckConstraint(
                condition=Q(per_hour__gt=0), name="core_productionrate_positive"
            ),
        ]

    def __str__(self) -> str:
        return f"PR-{self.rate_id:04d}"

    def save(self, *args: Any, **kwargs: Any) -> None:
        if not self._state.adding:
            stored = ProductionRate.objects.get(pk=self.pk)
            if stored.retired_at is not None or self.retired_at is None:
                raise CompanySettingChangeRefused("a production rate is replaced, never changed")
            kwargs["update_fields"] = ["retired_at", "retired_by"]
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> NoReturn:
        raise CompanySettingChangeRefused("production rates are never deleted")


class YearRateSet(models.Model):
    """One version of the labor rates of a calendar year (7.15.1; CS1), for one business unit
    or, with unit null, all units. A change is the next version with all its lines; a version is
    never changed or deleted."""

    set_id = models.BigAutoField(primary_key=True)
    unit = models.ForeignKey(
        BusinessUnit, on_delete=models.PROTECT, null=True, blank=True, related_name="year_rates"
    )
    year = models.PositiveSmallIntegerField()
    version = models.PositiveIntegerField()
    source_ref = models.TextField(blank=True)
    reason = models.TextField()
    changed_by = models.CharField(max_length=20)
    changed_at = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["unit", "year", "version"], name="core_yearrate_version"
            ),
            models.UniqueConstraint(
                fields=["year", "version"], name="core_yearrate_all_units",
                condition=Q(unit__isnull=True),
            ),
            models.CheckConstraint(
                condition=~Q(reason="") & ~Q(changed_by="") & Q(year__gte=2000, year__lte=2100),
                name="core_yearrate_filled",
            ),
        ]  # fmt: skip

    def __str__(self) -> str:
        return f"{self.year} labor rates, {self.unit_id or 'all units'}, version {self.version}"

    def save(self, *args: Any, **kwargs: Any) -> None:
        if not self._state.adding:
            raise CompanySettingChangeRefused("labor rates by year are replaced, never changed")
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> NoReturn:
        raise CompanySettingChangeRefused("labor rates by year are never deleted")


class YearRateLine(models.Model):
    """One labor class of a YearRateSet (7.15.1), dollars per hour. regular is the full cost of
    an hour; ot_premium only the extra cost of an overtime hour. Blank is Unknown, never 0."""

    line_id = models.BigAutoField(primary_key=True)
    rates = models.ForeignKey(YearRateSet, on_delete=models.PROTECT, related_name="lines")
    labor_class = models.CharField(max_length=120)
    regular = TrackedField()
    ot_premium = TrackedField()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["rates", "labor_class"], name="core_yearline_unique"),
            models.CheckConstraint(
                condition=~Q(labor_class="")
                & (Q(regular_value__isnull=True) | Q(regular_value__gte=0))
                & (Q(ot_premium_value__isnull=True) | Q(ot_premium_value__gte=0)),
                name="core_yearline_rates",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.labor_class} ({self.rates_id})"

    def save(self, *args: Any, **kwargs: Any) -> None:
        if not self._state.adding:
            raise CompanySettingChangeRefused("a labor rate by year is never changed")
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> NoReturn:
        raise CompanySettingChangeRefused("labor rates by year are never deleted")


class WorkScope(models.Model):
    """A scope the company offers as a tab of the Cost Summary (7.15.1; CS1), in this order.
    Never deleted or renamed: one no longer wanted is not offered."""

    scope_id = models.BigAutoField(primary_key=True)
    name = models.CharField(max_length=80, unique=True)
    position = models.PositiveIntegerField()
    active = models.BooleanField(default=True)

    class Meta:
        ordering = ("position", "scope_id")
        constraints = [
            models.CheckConstraint(condition=~Q(name=""), name="core_workscope_named"),
        ]

    def __str__(self) -> str:
        return self.name

    def save(self, *args: Any, **kwargs: Any) -> None:
        if not self._state.adding and WorkScope.objects.get(pk=self.pk).name != self.name:
            raise CompanySettingChangeRefused("a scope keeps its name; add a new one instead")
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> NoReturn:
        raise CompanySettingChangeRefused("a scope is never deleted: stop offering it")
