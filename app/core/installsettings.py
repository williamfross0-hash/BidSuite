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

import logging
import re
from dataclasses import dataclass
from datetime import date, time

from django.conf import settings as django_settings
from django.core.exceptions import ValidationError
from django.core.mail import EmailMessage
from django.core.mail.backends.base import BaseEmailBackend
from django.core.mail.backends.smtp import EmailBackend as SmtpBackend
from django.core.validators import validate_email
from django.db import transaction
from django.utils import timezone
from django.utils.module_loading import import_string

from app.core.access import is_administrator
from app.core.audit import audit_context, record_event
from app.core.companysettings import AnyUser, SettingRefused
from app.core.models import (
    AuditKind,
    BackupSchedule,
    ErpFormat,
    InstallSetting,
    InstallSettingKey,
    SmtpSecurity,
)
from app.core.secretbox import SecretUnavailable, seal, unseal

log = logging.getLogger(__name__)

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
MAX_USERNAME = 254
MAX_PASSWORD = 100  # the sealed text must fit the 255-character value column
TIME_RE = re.compile(r"([01][0-9]|2[0-3]):[0-5][0-9]\Z")
DEFAULT_BACKUP_TIME = "02:00"
SMTP_TIMEOUT_S = 30
SECRET_KEYS = frozenset({InstallSettingKey.SMTP_PASSWORD})


@dataclass(frozen=True)
class EmailSettings:
    """What the 7.9c sending and notification blocks read. enabled False = No email: Send is
    disabled and the text can be copied instead (7.9c, AT-E36)."""

    server: str
    port: int | None
    outbound_address: str
    security: str = ""  # B89: a SmtpSecurity value; "" = None
    username: str = ""
    password_sealed: str = ""  # ciphertext; never shown

    @property
    def enabled(self) -> bool:
        return bool(self.server)

    @property
    def security_word(self) -> str:
        return self.security or SmtpSecurity.NONE

    @property
    def password_set(self) -> bool:
        return bool(self.password_sealed)

    def describe(self) -> str:
        if not self.enabled:
            return NO_EMAIL
        sign_in = f", signing in as {self.username}" if self.username else ", no sign-in"
        return (
            f"{self.server}:{self.port} ({self.security_word}{sign_in}), "
            f"from {self.outbound_address}"
        )


@dataclass(frozen=True)
class BackupSettings:
    """The schedule, second location and time of day as stored. B89: the host's backup timer
    asks the app every hour whether a backup is due (app.core.backupschedule)."""

    schedule: str
    location: str
    at: str = DEFAULT_BACKUP_TIME  # HH:MM in the company time zone (settings.TIME_ZONE)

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
        current(K.SMTP_SERVER, day),
        int(port) if port else None,
        current(K.OUTBOUND_ADDRESS, day),
        current(K.SMTP_SECURITY, day),
        current(K.SMTP_USERNAME, day),
        current(K.SMTP_PASSWORD, day),
    )


def backup_settings(day: date | None = None) -> BackupSettings:
    return BackupSettings(
        current(K.BACKUP_SCHEDULE, day) or BackupSchedule.NIGHTLY,
        current(K.BACKUP_LOCATION, day),
        current(K.BACKUP_TIME, day) or DEFAULT_BACKUP_TIME,
    )


def backup_time(day: date | None = None) -> time:
    hour, minute = backup_settings(day).at.split(":")
    return time(int(hour), int(minute))


def mail_backend(alias: str, smtp: EmailSettings | None = None) -> BaseEmailBackend:
    """The configured mail backend (B89). SMTP gets the install's server, port, security,
    user name and password; test and console backends are made with the alias only, as
    Django 6.1 mailers are. Raises SecretUnavailable when the password cannot be read."""
    backend = import_string(django_settings.EMAIL_BACKEND)
    if not issubclass(backend, SmtpBackend):
        made: BaseEmailBackend = backend(alias=alias)
        return made
    smtp = smtp or email_settings()
    return SmtpBackend(
        host=smtp.server,
        port=smtp.port,
        username=smtp.username or None,
        password=unseal(smtp.password_sealed) or None,
        use_tls=smtp.security == SmtpSecurity.STARTTLS,
        use_ssl=smtp.security == SmtpSecurity.SSL,
        timeout=SMTP_TIMEOUT_S,
        alias=alias,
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
                "changed": {
                    str(key): ("(set)" if value else "") if key in SECRET_KEYS else value
                    for key, value in changed.items()
                },
                "setting_ids": [row.setting_id for row in saved],
                "reason": reason,
            },
        )
    return saved


def save_account_flag(user: AnyUser, days: str, reason: str) -> list[InstallSetting]:
    """B93: days without sign-in before an account is flagged (11.1); blank = not set."""
    days = days.strip()
    if days and (not days.isdigit() or not 1 <= int(days) <= 3650):
        raise SettingRefused("enter whole days from 1 to 3650, or leave it blank")
    value = str(int(days)) if days else ""
    return _save(user, reason, "account flag period saved", {K.ACCOUNT_FLAG_DAYS: value})


def mfa_waived() -> bool:
    """B116: True only when the Test-mode 2FA waiver is On and the instance is in Test mode.

    Switching the instance to Production ends the waiver at once: the next page a local
    account without an authenticator app opens sends it to enrolment (11.1).
    """
    from app.core.models import InstanceModeKind
    from app.core.thresholds import instance_mode

    if current(K.TEST_MFA_WAIVER) != "On":
        return False
    try:
        return instance_mode().mode == InstanceModeKind.TEST
    except SettingRefused:
        return False


def save_mfa_waiver(user: AnyUser, on: bool, reason: str) -> list[InstallSetting]:
    """B116: turn the Test-mode 2FA waiver on or off (Administrator, with a reason, logged)."""
    from app.core.models import InstanceModeKind
    from app.core.thresholds import instance_mode

    if on and instance_mode().mode != InstanceModeKind.TEST:
        raise SettingRefused(
            "the 2FA waiver can be turned on only while the instance is in Test mode"
        )
    action = "test-mode 2FA waiver turned on" if on else "test-mode 2FA waiver turned off"
    return _save(user, reason, action, {K.TEST_MFA_WAIVER: "On" if on else ""})


def save_erp(user: AnyUser, choice: str, reason: str) -> list[InstallSetting]:
    if choice not in ErpFormat.values:
        raise SettingRefused("choose Generic CSV or Generic accounting export")
    return _save(user, reason, "ERP export format saved", {K.ERP_FORMAT: choice})


def save_email(
    user: AnyUser,
    server: str,
    port: str,
    address: str,
    reason: str,
    *,
    security: str = "",
    username: str = "",
    password: str = "",
    clear_password: bool = False,
) -> list[InstallSetting]:
    """Server blank = No email: everything else is cleared with it (plan Q2). With a server,
    the port (1-65535) and the outbound address are required (7.9c). B89: security, user
    name and password are optional. A blank password keeps the one stored; the password is
    sealed (app.core.secretbox) and never shown again; no user name = no password."""
    server, port, address = server.strip(), port.strip(), address.strip()
    security, username = security.strip(), username.strip()
    sealed = current(K.SMTP_PASSWORD)
    if not server:
        port = address = security = username = sealed = ""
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
        if security and security not in SmtpSecurity.values:
            raise SettingRefused("choose the SMTP security: STARTTLS, SSL/TLS or None")
        if len(username) > MAX_USERNAME or CONTROL_RE.search(username):
            raise SettingRefused(f"enter the user name in {MAX_USERNAME} characters or fewer")
        if len(password) > MAX_PASSWORD or CONTROL_RE.search(password):
            raise SettingRefused(f"enter the password in {MAX_PASSWORD} characters or fewer")
        if not username:
            if password:
                raise SettingRefused("enter the user name that goes with the password")
            sealed = ""
        elif password:
            try:
                sealed = seal(password)
            except SecretUnavailable as missing:
                raise SettingRefused(str(missing)) from None
        elif clear_password:
            sealed = ""
    values: dict[str, str] = {
        K.SMTP_SERVER: server,
        K.SMTP_PORT: port,
        K.OUTBOUND_ADDRESS: address,
        K.SMTP_SECURITY: security,
        K.SMTP_USERNAME: username,
        K.SMTP_PASSWORD: sealed,
    }
    return _save(user, reason, "email settings saved", values)


def send_test_email(user: AnyUser, to: str) -> str:
    """B89 "Send test email": one short message through the settings in effect, to an
    address the Administrator types. Returns what happened; the attempt is logged."""
    if not is_administrator(user):
        raise SettingRefused("only an Administrator sends a test email", 403)
    to = to.strip()
    try:
        validate_email(to)
    except ValidationError:
        raise SettingRefused("enter the address to send the test email to") from None
    smtp = email_settings()
    if not smtp.enabled:
        raise SettingRefused("save an SMTP server first: email is off (No email)")
    message = EmailMessage(
        "BidSuite test email",
        "This is a test email from BidSuite. The email settings in effect delivered it.",
        smtp.outbound_address,
        [to],
    )
    try:
        mail_backend("install-settings-test", smtp).send_messages([message])
    except SecretUnavailable as missing:
        result = f"not sent: {missing}"
    except (OSError, ValueError) as error:  # smtplib errors are OSErrors
        log.warning("test email failed: %s", type(error).__name__)
        result = f"not sent: {type(error).__name__}: {str(error)[:200]}"
    else:
        result = f"sent to {to}"
    record_event(
        AuditKind.ADMIN_ACTION,
        "test email",
        person=str(user.pk),
        detail={"action": "test email", "to": to, "result": result},
    )
    return result


def save_backup(
    user: AnyUser, schedule: str, location: str, reason: str, *, at: str = ""
) -> list[InstallSetting]:
    """TODO(design): 4.4 "optionally to a second location set at install" does not say whether
    it is a path, a network share or another kind; stored as entered (plan Q5).
    B89: at is the time of day, HH:MM in the company time zone; blank keeps the one stored."""
    if schedule not in BackupSchedule.values:
        raise SettingRefused("choose a backup schedule: " + ", ".join(BackupSchedule.values))
    at = at.strip() or backup_settings().at
    if not TIME_RE.match(at):
        raise SettingRefused("enter the backup time as HH:MM, for example 02:00")
    location = location.strip()
    if len(location) > MAX_LOCATION or CONTROL_RE.search(location):
        raise SettingRefused(f"enter the second location in {MAX_LOCATION} characters or fewer")
    if CREDENTIALS_RE.search(location):
        raise SettingRefused(
            "the second location must not carry a user name and password: secrets are kept "
            "out of the database and backups (11.1)"
        )
    values: dict[str, str] = {
        K.BACKUP_SCHEDULE: schedule,
        K.BACKUP_LOCATION: location,
        K.BACKUP_TIME: "" if at == DEFAULT_BACKUP_TIME and not current(K.BACKUP_TIME) else at,
    }
    return _save(user, reason, "backup settings saved", values)
