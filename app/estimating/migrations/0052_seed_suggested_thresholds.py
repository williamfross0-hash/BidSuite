"""B73a: seed the 4D.4 D example thresholds as suggested rows, Not verified.

4D.4 D: "Rows are seeded as suggested and Not verified. The design review checked these on
2026-11-26 as examples to re-check on each bid". Only what 4D.4 D states is seeded. A date
rule the design does not state is left blank (Unknown, never picked) until an Administrator
checks the row. TODO(design): 4D.4 D gives no citation for the FAR 1 October 2025
adjustments, no date rule for them, and no date for the bond threshold.
"""

from datetime import date
from decimal import Decimal
from typing import Any

from django.db import migrations

CODIFIED = "Codified FAR and DFARS"
NOTE = "Suggested by design 4D.4 D (design review example, 2026-11-26); re-check on each bid"
AWARDED = "Contracts awarded on or after"

# key, amount, date rule, effective from, citation (all from 4D.4 D)
ROWS = (
    ("Simplified acquisition", "350000", "", date(2025, 10, 1), ""),
    ("Micro-purchase", "15000", "", date(2025, 10, 1), ""),
    ("Subcontracting plan", "900000", "", date(2025, 10, 1), ""),
    ("Subcontracting plan (construction)", "2000000", "", date(2025, 10, 1), ""),
    ("Performance and payment bonds", "150000", "", None, "FAR 28.102-1"),
    (
        "Certified cost or pricing data",
        "10000000",
        AWARDED,
        date(2026, 7, 1),
        "10 U.S.C. 3702; FY2026 NDAA section 1804(c)",
    ),
)


def seed(apps: Any, schema_editor: Any) -> None:
    Row = apps.get_model("estimating", "RegulatoryThreshold")
    for key, amount, rule, start, citation in ROWS:
        if Row.objects.filter(key=key, suggested=True).exists():
            continue
        Row.objects.create(
            key=key,
            amount_value=Decimal(amount),
            amount_m="Not verified",
            amount_source=NOTE,
            baseline_basis=CODIFIED,
            date_rule=rule,
            effective_from=start,
            citation=citation,
            suggested=True,
        )


class Migration(migrations.Migration):
    dependencies = [("estimating", "0051_threshold_table_award_date")]

    operations = [migrations.RunPython(seed, migrations.RunPython.noop)]
