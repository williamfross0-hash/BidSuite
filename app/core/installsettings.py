"""Administration -> Install settings: the 4B install answers kept in the app (design 4B, 4.4,
4A, 7.9c, 11.1; block B15d2, plan Q1-Q7).

4B: "Every install-time answer can be changed later by an Administrator; every change is
logged." The answers kept here are the ERP export format, the SMTP server (with its port and
the 7.9c outbound address), the backup schedule and the optional second backup location (4.4).
Host answers (site, TLS, profile, sign-in, SSO, session, log forwarding) stay in /etc/bidsuite
(B15d1). Retention (Q33/PD-06) stays on the Defaults page.

Each answer is a plain Setting (plan Q1): Administrators change it with a reason, it applies
when saved, every save writes B12a change-log rows and an "Administrator action" event, and
earlier versions are kept.
"""

import re
from dataclasses import dataclass
from datetime import date

from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import transaction
from django.utils import timezone

from app.core.access import is_administrator
from app.core.audit import audit_context, record_event
from app.core.companysettings import AnyUser, SettingRefused
from app.core.models import (
    AuditKind,
    BackupSchedule,
    ErpFormat,
    InstallSetting,
    InstallSettingKey,
)

K = InstallSettingKey
NO_EMAIL = "No email"
NO_SECOND_LOCATION = "None (backups stay in /srv/bidsuite/backups on the host)"
# A host name, an IPv4 address or a bracketed IPv6 address.
HOST_RE = re.compile(r"(?:[A-Za-z0-9](?:[A-Za-z0-9.-]{0,251}[A-Za-z0-9])?|\[[0-9A-Fa-f:.]+\])\Z")
PORT_RE = re.compile(r"[0-9]{1,5}\Z")
# A location carrying a user name and password before an @ (11.1).
CREDENTIALS_RE = re.compile(r"://[^/@\s]*:[^/@\s]*@")
CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]")
MAX_LOCATION = 255


@dataclass(frozen=True)
class EmailSettings:
    """What the 7.9c sending and notification blocks read. enabled False = No email: Send is
    disabled and the text can be copied instead (7.9c, AT-E36)."""

    server: str
    port: int | None
    outbound_address: str

    @property
    def enabled(self) -> bool:
        return bool(self.server)

    def describe(self) -> str:
        if not self.enabled:
            return NO_EMAIL
        return f"{self.server}:{self.port}, from {self.outbound_address}"


@dataclass(frozen=True)
class BackupSettings:
    """The schedule and second location as stored. Scheduled backups do not run yet (B15d Q4)."""

    schedule: str
    location: str

    def describe_location(self) -> str:
        return self.location or NO_SECOND_LOCATION


def version(key: str, day: date | None = None) -> InstallSetting | None:
    """The version of an install setting in effect on a day (today by default)."""
    return (
        InstallSetting.objects.filter(key=key, effective_from__lte=day or timezone.localdate())
        .order_by("-effective_from", "-setting_id")
        .first()
    )


def current(key: str, day: date | None = None) -> str:
    """The value in effect on a day; "" when not set."""
    found = version(key, day)
    return found.value if found is not None else ""


def history(key: str) -> list[InstallSetting]:
    return list(InstallSetting.objects.filter(key=key).order_by("-setting_id"))


def erp_format(day: date | None = None) -> str:
    """For the ERP export block: "Generic CSV" or "Generic accounting export". Uploading the
    accounting-system import template is the ERP export block's (plan Q6)."""
    return current(K.ERP_FORMAT, day) or ErpFormat.GENERIC_CSV


def email_settings(day: date | None = None) -> EmailSettings:
    port = current(K.SMTP_PORT, day)
    return EmailSettings(
        current(K.SMTP_SERVER, day), int(port) if port else None, current(K.OUTBOUND_ADDRESS, day)
    )


def backup_settings(day: date | None = None) -> BackupSettings:
    return BackupSettings(
        current(K.BACKUP_SCHEDULE, day) or BackupSchedule.NIGHTLY, current(K.BACKUP_LOCATION, day)
    )


def _save(user: AnyUser, reason: str, action: str, values: dict[str, str]) -> list[InstallSetting]:
    """One new version for each answer whose value changed, in effect from today."""
    if not is_administrator(user):
        raise SettingRefused("only an Administrator changes install settings", 403)
    reason = reason.strip()
    if not reason:
        raise SettingRefused("give a reason for the change")
    changed = {key: value for key, value in values.items() if current(key) != value}
    if not changed:
        raise SettingRefused("nothing changed: the values entered are already in effect")
    me = str(user.pk)
    saved = []
    with transaction.atomic(), audit_context(person=me, reason=reason):
        for key, value in changed.items():
            row = InstallSetting(
                key=key,
                value=value,
                effective_from=timezone.localdate(),
                reason=reason,
                changed_by=me,
            )
            row.save()
            saved.append(row)
        record_event(
            AuditKind.ADMIN_ACTION,
            action,
            person=me,
            detail={
                "action": action,
                "changed": {str(key): value for key, value in changed.items()},
                "setting_ids": [row.setting_id for row in saved],
                "reason": reason,
            },
        )
    return saved


def save_erp(user: AnyUser, choice: str, reason: str) -> list[InstallSetting]:
    if choice not in ErpFormat.values:
        raise SettingRefused("choose Generic CSV or Generic accounting export")
    return _save(user, reason, "ERP export format saved", {K.ERP_FORMAT: choice})


def save_email(
    user: AnyUser, server: str, port: str, address: str, reason: str
) -> list[InstallSetting]:
    """Server blank = No email: the port and outbound address are cleared with it (plan Q2).
    With a server, the port (1-65535) and the outbound address are required (7.9c). No
    password is stored (11.1, plan Q3). TODO(design): 4B and 7.9c state no TLS mode."""
    server, port, address = server.strip(), port.strip(), address.strip()
    if not server:
        port = address = ""
    else:
        if not HOST_RE.match(server):
            raise SettingRefused("enter the SMTP server as a host name or IP address")
        if not PORT_RE.match(port) or not 1 <= int(port) <= 65535:
            raise SettingRefused("enter the SMTP port, a whole number from 1 to 65535")
        port = str(int(port))
        try:
            validate_email(address)
        except ValidationError:
            raise SettingRefused(
                "enter the outbound address, for example bids@example.test"
            ) from None
    values: dict[str, str] = {K.SMTP_SERVER: server, K.SMTP_PORT: port, K.OUTBOUND_ADDRESS: address}
    return _save(user, reason, "email settings saved", values)


def save_backup(user: AnyUser, schedule: str, location: str, reason: str) -> list[InstallSetting]:
    """TODO(design): 4.4 "optionally to a second location set at install" does not say whether
    it is a path, a network share or another kind; stored as entered (plan Q5)."""
    if schedule not in BackupSchedule.values:
        raise SettingRefused("choose a backup schedule: Nightly")
    location = location.strip()
    if len(location) > MAX_LOCATION or CONTROL_RE.search(location):
        raise SettingRefused(f"enter the second location in {MAX_LOCATION} characters or fewer")
    if CREDENTIALS_RE.search(location):
        raise SettingRefused(
            "the second location must not carry a user name and password: secrets are kept "
            "out of the database and backups (11.1)"
        )
    values: dict[str, str] = {K.BACKUP_SCHEDULE: schedule, K.BACKUP_LOCATION: location}
    return _save(user, reason, "backup settings saved", values)
