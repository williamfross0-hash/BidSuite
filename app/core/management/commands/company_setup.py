"""manage.py company_setup: the install answers for work types and business units
(design 1A, 4B; B115, issue 7 from the v1.0.0 test).

  company_setup --as USERNAME --work-types both|construction|service [--units TEXT]

TEXT is the answers file's business_units value: `CODE | Name | Location | Item ID prefix`
entries separated by `;` (installer/answers.py business_units() checks the same rules first).
The changes are made as the named active Administrator, with the reason "set at install", so
each has the usual change-log rows and audit entries. A rerun keeps units that already exist
and work types already in the asked state.
"""

from typing import Any

from django.core.management.base import BaseCommand, CommandError, CommandParser

from app.core import companysettings as cs
from app.core.access import is_administrator
from app.core.models import User, WorkType

REASON = "set at install (install answers)"
WANTED = {
    "both": {WorkType.CONSTRUCTION: True, WorkType.SERVICE: True},
    "construction": {WorkType.CONSTRUCTION: True, WorkType.SERVICE: False},
    "service": {WorkType.CONSTRUCTION: False, WorkType.SERVICE: True},
}


def parse_units(text: str) -> list[tuple[str, str, str, str]]:
    """(code, name, location, prefix) for each entry; refuses what answers.py refuses."""
    units: list[tuple[str, str, str, str]] = []
    for entry in (e.strip() for e in text.split(";")):
        if not entry:
            continue
        parts = [part.strip() for part in entry.split("|")]
        if not 2 <= len(parts) <= 4:
            raise CommandError(
                f"business unit entry {entry!r}: use CODE | Name | Location | Prefix"
            )
        code, name, location, prefix = (parts + ["", ""])[:4]
        if any(code == unit[0] for unit in units):
            raise CommandError(f"business unit {code} is listed twice")
        units.append((code, name, location, prefix))
    return units


class Command(BaseCommand):
    help = "Apply the install answers for work types and business units (design 1A, 4B)."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--as", dest="username", required=True)
        parser.add_argument("--work-types", choices=sorted(WANTED), default="both")
        parser.add_argument("--units", default="")

    def handle(self, *args: Any, **options: Any) -> None:
        admin = User.objects.filter(username=options["username"], is_active=True).first()
        if admin is None or not is_administrator(admin):
            raise CommandError(f"{options['username']} is not an active Administrator")
        wanted = WANTED[options["work_types"]]
        current = cs.work_types()
        # Turn on before off: the last work type on cannot be switched off (B15b Q7).
        for work_type, enabled in sorted(wanted.items(), key=lambda item: not item[1]):
            row = current.get(work_type)
            if row is not None and row.enabled == enabled:
                continue
            try:
                cs.switch_work_type(admin, work_type, enabled, REASON)
            except cs.SettingRefused as exc:
                raise CommandError(f"{work_type}: {exc.reason}") from exc
            self.stdout.write(f"Work type {work_type}: {'on' if enabled else 'off'}")
        existing = {unit.unit_id for unit in cs.business_units(include_inactive=True)}
        for code, name, location, prefix in parse_units(options["units"]):
            if code in existing:
                self.stdout.write(f"Kept the existing business unit {code}.")
                continue
            try:
                cs.add_unit(admin, code, name, location, prefix, REASON)
            except cs.SettingRefused as exc:
                raise CommandError(f"business unit {code}: {exc.reason}") from exc
            self.stdout.write(f"Added business unit {code} ({name}).")
