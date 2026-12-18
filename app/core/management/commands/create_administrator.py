"""manage.py create_administrator: the installer's local Administrator accounts (design 4.2
step 7, 11.1; B05b, approved exception B05 Q11).

  create_administrator --username U --name N [--email E] [--break-glass] --password-stdin
  create_administrator --check-break-glass U1 U2

The password is read from standard input (never an argument or environment variable) and
checked by the install's password rules. A rerun keeps a matching account unchanged.
MFA is enrolled at the account's first sign-in (11.1). B110: the first Administrator then
changes the install password; a break-glass account keeps its sealed password (11.1).
Change-log rows: source "system".
"""

import sys
from typing import Any

from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError, CommandParser

from app.core.audit import audit_context
from app.core.contracts import Role
from app.core.models import AccountKind, User


class Command(BaseCommand):
    help = "Create a local Administrator account (installer, design 4.2 step 7)."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--username")
        parser.add_argument("--name", default="")
        parser.add_argument("--email", default="")
        parser.add_argument("--break-glass", action="store_true", help="Enclave (11.1)")
        parser.add_argument("--password-stdin", action="store_true")
        parser.add_argument("--check-break-glass", nargs="+", metavar="USERNAME")

    def handle(self, *args: Any, **options: Any) -> None:
        if options["check_break_glass"]:
            self._check(options["check_break_glass"])
            return
        username, glass = options["username"], options["break_glass"]
        if not username or not options["password_stdin"]:
            raise CommandError("--username and --password-stdin are required")
        existing = User.objects.filter(username=username).first()
        if existing is not None:
            if not _matches(existing, glass):
                raise CommandError(f"{username} exists and is not a matching local Administrator")
            self.stdout.write(f"Kept the existing Administrator {username} (password unchanged).")
            return
        password = sys.stdin.read().rstrip("\r\n")
        user = User(
            username=username,
            email=options["email"],
            role=Role.ADMINISTRATOR.value,
            account_kind=AccountKind.LOCAL,
            break_glass=glass,
            must_change_password=not glass,  # B110
        )
        user.first_name, _, user.last_name = options["name"].partition(" ")
        try:
            validate_password(password, user)
        except ValidationError as error:
            raise CommandError(f"password refused: {' '.join(error.messages)}") from None
        user.set_password(password)
        kind = "break-glass Administrator" if glass else "first Administrator"
        with audit_context(source="system", reason=f"install: {kind}"):
            user.save()
        self.stdout.write(f"Created the {kind} {username} (local account; MFA at first sign-in).")

    def _check(self, usernames: list[str]) -> None:
        found = {u.username: u for u in User.objects.filter(username__in=usernames)}
        bad = [n for n in usernames if n not in found or not _matches(found[n], True)]
        if bad:
            raise CommandError(f"break-glass account missing or not usable: {', '.join(bad)}")
        self.stdout.write(f"Break-glass accounts present: {', '.join(usernames)}.")


def _matches(user: User, glass: bool) -> bool:
    return bool(
        user.is_active
        and user.role == Role.ADMINISTRATOR.value
        and user.account_kind == AccountKind.LOCAL
        and user.break_glass == glass
    )
