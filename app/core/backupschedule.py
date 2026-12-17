"""When a scheduled backup is due, for the host's backup timer (design 4.4, 4B; block B89).

The backup itself runs on the host (`bidsuite backup`, B06a), because it stops the web and
worker containers and is encrypted to a key the containers never see (11.1). The host's
bidsuite-backup.timer runs `bidsuite scheduled-backup` every hour; that asks this module,
through `manage.py backup_due`, whether a backup is due, passing the time of the newest
backup file. After the run it reports the result back (`backup_due --record`), and
Administration -> Backups lists the last results.

TODO(design): 4.4 says "the worker ... scheduled backups"; the worker cannot stop itself or
read the backup key, so the host timer runs them on the schedule set in the app (plan Q4).
"""

from dataclasses import dataclass
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from django.conf import settings

from app.core import installsettings
from app.core.audit import record_event
from app.core.models import AuditEvent, AuditKind, BackupSchedule

RECORD_MESSAGE = "scheduled backup"
MAX_RESULT = 300
RETRY_AFTER = timedelta(hours=1)  # a failed run is retried no sooner (each try stops the app)


@dataclass(frozen=True)
class Decision:
    due: bool
    why: str
    location: str


def last_slot(now: datetime) -> datetime | None:
    """The newest scheduled moment at or before now; None when backups are Off."""
    stored = installsettings.backup_settings()
    if stored.schedule == BackupSchedule.OFF:
        return None
    local = now.astimezone(ZoneInfo(settings.TIME_ZONE))
    at = installsettings.backup_time()
    slot = local.replace(hour=at.hour, minute=at.minute, second=0, microsecond=0)
    if slot > local:
        slot -= timedelta(days=1)
    if stored.schedule == BackupSchedule.WEEKLY:
        slot -= timedelta(days=(slot.weekday() - 6) % 7)  # back to Sunday (weekday 6)
    return slot


def decide(now: datetime, newest: datetime | None) -> Decision:
    """Due when a scheduled moment has passed since the newest backup (or there is none)."""
    location = installsettings.backup_settings().location
    slot = last_slot(now)
    if slot is None:
        return Decision(False, "scheduled backups are Off", location)
    if newest is not None and newest >= slot:
        return Decision(False, f"the newest backup is after {slot.isoformat()}", location)
    last = recent(1)
    if last and last[0][1].startswith("failed") and now - last[0][0] < RETRY_AFTER:
        return Decision(False, "the last scheduled backup failed; retrying an hour later", location)
    return Decision(True, f"scheduled for {slot.isoformat()}", location)


def record(result: str) -> None:
    """Keep what the host's timer reported (an Administrator action by the system)."""
    record_event(
        AuditKind.ADMIN_ACTION,
        RECORD_MESSAGE,
        detail={"action": RECORD_MESSAGE, "result": result.strip()[:MAX_RESULT]},
        warning=not result.startswith("ok"),
    )


def recent(limit: int = 5) -> list[tuple[datetime, str]]:
    """The last results the host's timer reported, newest first."""
    rows = AuditEvent.objects.filter(
        kind=AuditKind.ADMIN_ACTION, detail__action=RECORD_MESSAGE
    ).order_by("-event_id")[:limit]
    return [(row.at, str(row.detail.get("result", ""))) for row in rows]
