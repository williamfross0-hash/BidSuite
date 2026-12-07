"""manage.py seed_forms [--source DIR]: seed the form library register and its files into
the Master Library at install (design 7.10, 4C; B31a)."""

from pathlib import Path
from typing import Any

from django.core.management.base import BaseCommand, CommandError, CommandParser

from app.core.audit import audit_context
from app.forms.contracts import FormSeedError
from app.forms.register import seed_forms


class Command(BaseCommand):
    help = "Seed the form library register from library/forms/."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--source", type=Path, help="library folder (default: library/)")

    def handle(self, *args: Any, **options: Any) -> None:
        try:
            with audit_context(source="system", reason="seed form library"):
                added = seed_forms(source=options["source"])
        except FormSeedError as error:
            raise CommandError(str(error)) from None
        self.stdout.write(f"Form library: {added} register row(s) added.")
