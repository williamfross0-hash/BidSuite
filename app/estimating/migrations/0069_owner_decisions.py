# B141, owner decisions of 2026-12-27: step 5 also waits for the bid decision (BS-029), and the
# priced bid schedule is a kind of output (BS-038).

from typing import Any

from django.conf import settings
from django.db import migrations, models

STEP5 = ["output:scope_map|output:preliminary_scope_map"]


def _wait_for_the_decision(apps: Any, schema_editor: Any) -> None:
    apps.get_model("estimating", "StepDefinition").objects.filter(number=5).update(
        start_after=["decision:bid", *STEP5]
    )


def _back(apps: Any, schema_editor: Any) -> None:
    apps.get_model("estimating", "StepDefinition").objects.filter(number=5).update(
        start_after=STEP5
    )


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0038_install_mfa_waiver"),
        ("estimating", "0068_internal_quote"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.RemoveConstraint(
            model_name="bidoutput",
            name="bid_output_kind",
        ),
        migrations.AddConstraint(
            model_name="bidoutput",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    (
                        "kind__in",
                        (
                            "estimate-boe",
                            "compliance-xref",
                            "release-record",
                            "price-schedule",
                            "scope-letter",
                            "flowdown-review",
                            "price-cut-record",
                            "jv-split",
                            "gmp-breakdown",
                        ),
                    )
                ),
                name="bid_output_kind",
            ),
        ),
        migrations.RunPython(_wait_for_the_decision, _back),
    ]
