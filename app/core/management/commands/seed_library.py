"""manage.py seed_library [--example-pack] [--source DIR]: seed the Master Library at
install (design 4C, 1A example pack; B14). The installer (B05) calls it. B82a: it also adds
the shipped Help topics and glossary (6.3 help_topic) that are missing. B99: with --example-pack
it also adds the EXAMPLE service catalog steps (7.11, servicequote.catalog.seed_catalog),
which nothing called before."""

from pathlib import Path
from typing import Any

from django.core.management.base import BaseCommand, CommandError, CommandParser

from app.core.audit import audit_context
from app.core.help import seed_help
from app.core.library import LibrarySeedError, seed_library


class Command(BaseCommand):
    help = "Seed the Master Library from library/manifest.json."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument(
            "--example-pack", action="store_true", help="also load EXAMPLE entries (1A)"
        )
        parser.add_argument("--source", type=Path, help="library folder (default: library/)")

    def handle(self, *args: Any, **options: Any) -> None:
        try:
            with audit_context(source="system", reason="seed Master Library"):
                added = seed_library(example_pack=options["example_pack"], source=options["source"])
        except LibrarySeedError as error:
            raise CommandError(str(error)) from None
        self.stdout.write(f"Master Library: {added} version(s) added.")
        with audit_context(source="system", reason="seed Help topics"):
            topics = seed_help()
        self.stdout.write(f"Help: {topics} topic(s) added.")
        from app.servicequote.catalog import seed_catalog  # the app registry is ready here

        steps = seed_catalog(example_pack=options["example_pack"])
        self.stdout.write(f"Service catalog: {steps} example step(s) added.")
