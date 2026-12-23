"""B121 (6.2, bsbugs BS-027): items of takeoff lines marked superseded before B121 stayed
Active. Mark them Superseded, as lineedit.supersede_item() now does, except where the item has
an estimate (T5) line. Nothing is deleted; there is no way back (reverse does nothing)."""

from typing import Any

from django.db import migrations


def supersede(apps: Any, schema_editor: Any) -> None:
    lines = apps.get_model("takeoff", "SupersededLine")
    estimate = apps.get_model("estimating", "EstimateLine")
    items = apps.get_model("core", "Item")
    for bid_id, item_id in lines.objects.values_list("line__bid_id", "line__item_id"):
        if not estimate.objects.filter(bid_id=bid_id, item_id=item_id).exists():
            items.objects.filter(bid_id=bid_id, item_id=item_id, status="Active").update(
                status="Superseded"
            )


class Migration(migrations.Migration):
    dependencies = [
        ("estimating", "0063_price_first_of_two"),
        ("takeoff", "0017_reasonableness_checks"),
    ]

    operations = [migrations.RunPython(supersede, migrations.RunPython.noop)]
