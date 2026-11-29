"""B17a: Item.bid becomes the 6.2 ForeignKey to estimating.Bid (B16 TODO(design)).

The column stays item.bid_id (uuid), so the database part only adds what 6.2 states:
"bid_id uuid NOT NULL REFERENCES bid(bid_id)". On PostgreSQL that is the FOREIGN KEY
constraint item_bid_fk and the index Django keeps for a ForeignKey. SQLite (test
database) cannot add a constraint to an existing table and a table rebuild would drop
B16's triggers, so it gets insert/update triggers that refuse the same rows.
"""

from typing import Any

import django.db.models.deletion
from django.db import migrations, models

PG_FORWARD = (
    "ALTER TABLE item ADD CONSTRAINT item_bid_fk FOREIGN KEY (bid_id) REFERENCES bid (bid_id)",
    "CREATE INDEX item_bid_id_idx ON item (bid_id)",
)
PG_REVERSE = (
    "DROP INDEX IF EXISTS item_bid_id_idx",
    "ALTER TABLE item DROP CONSTRAINT item_bid_fk",
)
SQLITE_TRIGGER = (
    "CREATE TRIGGER item_bid_fk_{action} BEFORE {upper} ON item "
    "WHEN NOT EXISTS (SELECT 1 FROM bid WHERE bid_id = NEW.bid_id) "
    "BEGIN SELECT RAISE(ABORT, 'FOREIGN KEY constraint failed: item_bid_fk'); END"
)


def _forward(apps: Any, schema_editor: Any) -> None:
    vendor = schema_editor.connection.vendor
    if vendor == "postgresql":
        for sql in PG_FORWARD:
            schema_editor.execute(sql)
    elif vendor == "sqlite":
        for action in ("insert", "update"):
            schema_editor.execute(SQLITE_TRIGGER.format(action=action, upper=action.upper()))
    else:
        raise RuntimeError(f"no item bid reference for database vendor {vendor}")


def _reverse(apps: Any, schema_editor: Any) -> None:
    if schema_editor.connection.vendor == "postgresql":
        for sql in PG_REVERSE:
            schema_editor.execute(sql)
    else:
        for action in ("insert", "update"):
            schema_editor.execute(f"DROP TRIGGER IF EXISTS item_bid_fk_{action}")


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0021_item"),
        ("estimating", "0001_initial"),
    ]

    operations = [
        migrations.SeparateDatabaseAndState(
            state_operations=[
                migrations.RemoveField(model_name="item", name="bid_id"),
                migrations.AddField(
                    model_name="item",
                    name="bid",
                    field=models.ForeignKey(
                        default=None,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="items",
                        to="estimating.bid",
                    ),
                    preserve_default=False,
                ),
                migrations.AlterField(
                    model_name="item",
                    name="parent",
                    field=models.ForeignObject(
                        from_fields=("bid", "parent_item_id"),
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="children",
                        to="core.item",
                        to_fields=("bid", "item_id"),
                    ),
                ),
            ],
            database_operations=[migrations.RunPython(_forward, _reverse)],
        ),
    ]
