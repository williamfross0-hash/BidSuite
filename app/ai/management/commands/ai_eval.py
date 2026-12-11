"""manage.py ai_eval: the AI evaluation kit (design 10.7; block B69b2).

  ai_eval --connector "<name>" --user "<username>" [--only S01,S05] [--no-tko04] [--no-chat]

An Administrator grades one connector on the SYNTHETIC SAMPLE drawings S01 to S10; the
graded Markdown and JSON report is stored in the Documents area of the kit's own SAMPLE
evaluation bid (app.ai.evalkit). The command refuses a User account and never opens another
bid. A full run makes about 42 billed calls (10.7 "about 43").
TODO(design): 10.7 names only --connector; --user says which Administrator runs it, because
a manage.py command has no signed-in person.
"""

from typing import Any

from django.core.management.base import BaseCommand, CommandError, CommandParser

from app.ai import evalkit
from app.exports.evalreport import summary


class Command(BaseCommand):
    help = "Grade an AI connector on the SAMPLE evaluation drawings (design 10.7)."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--connector", required=True, help="the connector's name")
        parser.add_argument("--user", required=True, help="an Administrator's username")
        parser.add_argument("--only", default="", help="samples to run, e.g. S01,S05")
        parser.add_argument("--no-tko04", action="store_true", help="leave TKO-04 out")
        parser.add_argument("--no-chat", action="store_true", help="leave Ask AI out")

    def handle(self, *args: Any, **options: Any) -> None:
        only = tuple(p.strip().upper() for p in options["only"].split(",") if p.strip())
        try:
            result = evalkit.run(
                options["connector"],
                options["user"],
                only=only,
                tko04=not options["no_tko04"],
                chat=not options["no_chat"],
            )
        except evalkit.KitRefused as error:
            raise CommandError(str(error)) from None
        report = result.report
        self.stdout.write(f"{report.calls} calls, {len(report.failures)} failed or not run")
        for group, (right, total) in summary(report).items():
            self.stdout.write(f"{group}: {right}/{total}")
        self.stdout.write(
            f"Report stored in the Documents of {evalkit.BID_NO}: "
            f"{result.markdown.name} and {result.json.name}"
        )
