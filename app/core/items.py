"""Item ID service (design 6.2, B16).

Item IDs have the form <PKG>-<NNNN> (for example 03-0012); an Item ID is unique within
its bid and permanent. Items are never deleted: supersede() sets status = Superseded.

item_reference() is the migration operation every table that refers to an item uses
for the composite FOREIGN KEY that a ForeignObject does not create (6.2):

    migrations.CreateModel(name="EstimateLine", ...),   # bid, item_id, item ForeignObject
    item_reference("estimate_line", "estimate_line_item_fk"),

On PostgreSQL it runs the 6.2 ALTER TABLE ... ADD CONSTRAINT ... FOREIGN KEY exactly. On
SQLite (the test database), which cannot add a constraint to an existing table, it adds
triggers that refuse the same rows.

TODO(design): 6.2 "Items created in estimating with no takeoff line get the suffix -EST;
items created in purchasing get -PUR": the rest of such an ID is not stated, so
create_item() accepts any non-empty Item ID. next_suffixed_id() builds <PKG>-<NNNN>-EST or
-PUR, numbered after every <PKG>-<NNNN> of the bid, with or without a suffix (B138).
TODO(design): 6.2 "Revisions add an item_revision row": item_revision's columns are not
stated; not built. The first current_rev value is not stated; the caller gives it.
TODO(design): 6.2 <NNNN> after 9999: Unknown; next_item_id() refuses.
"""

import re
import uuid
from typing import Any

from django.db import migrations, transaction

from app.core.models import Item, ItemOrigin, ItemStatus, User

NUMBER_DIGITS = 4
_PREFIX = re.compile(r"^[A-Za-z0-9]+$")
_IDENT = re.compile(r"^[a-z_][a-z0-9_]{0,62}$")
_SQLITE_TRIGGER = (
    "CREATE TRIGGER {name} BEFORE {action} ON {table} WHEN NEW.{item} IS NOT NULL AND "
    "NOT EXISTS (SELECT 1 FROM item WHERE bid_id = NEW.{bid} AND item_id = NEW.{item}) "
    "BEGIN SELECT RAISE(ABORT, 'FOREIGN KEY constraint failed: {constraint}'); END"
)


def next_item_id(bid_id: uuid.UUID, prefix: str) -> str:
    """The next <PKG>-<NNNN> on this bid: one more than the highest number in use.

    Superseded items keep their numbers (6.2 "never renumber"). Two people taking the
    same number at once: the second create_item() is refused by the primary key.
    """
    if not _PREFIX.match(prefix):
        raise ValueError(f"package prefix {prefix!r} must be letters and digits only")
    pattern = re.compile(rf"^{re.escape(prefix)}-(\d{{{NUMBER_DIGITS}}})$")
    used = Item.objects.filter(bid_id=bid_id, item_id__startswith=f"{prefix}-")
    numbers = [int(m.group(1)) for i in used.values_list("item_id", flat=True)
               if (m := pattern.match(i))]  # fmt: skip
    nxt = max(numbers, default=0) + 1
    if nxt >= 10**NUMBER_DIGITS:
        raise ValueError(f"no {prefix}-<NNNN> number left on this bid (Unknown, 6.2)")
    return f"{prefix}-{nxt:0{NUMBER_DIGITS}d}"


def next_suffixed_id(bid_id: uuid.UUID, prefix: str, suffix: str) -> str:
    """<PKG>-<NNNN><suffix> ("-EST" or "-PUR"), one more than any number the prefix has."""
    if not _PREFIX.match(prefix):
        raise ValueError(f"package prefix {prefix!r} must be letters and digits only")
    pattern = re.compile(rf"^{re.escape(prefix)}-(\d{{{NUMBER_DIGITS}}})(?:-EST|-PUR)?$")
    used = Item.objects.filter(bid_id=bid_id, item_id__startswith=f"{prefix}-")
    numbers = [int(m.group(1)) for i in used.values_list("item_id", flat=True)
               if (m := pattern.match(i))]  # fmt: skip
    nxt = max(numbers, default=0) + 1
    if nxt >= 10**NUMBER_DIGITS:
        raise ValueError(f"no {prefix}-<NNNN>{suffix} number left on this bid (Unknown, 6.2)")
    return f"{prefix}-{nxt:0{NUMBER_DIGITS}d}{suffix}"


def create_item(
    *,
    bid_id: uuid.UUID,
    item_id: str,
    origin: ItemOrigin,
    description: str,
    current_rev: str,
    created_by: User,
    parent_item_id: str | None = None,
    work_package: str | None = None,
    cost_code: str | None = None,
) -> Item:
    """Add one item. A duplicate Item ID on the bid, or a parent that is not an item of
    the same bid, is refused by the database (IntegrityError)."""
    if not item_id.strip():
        raise ValueError("an Item ID is required")
    with transaction.atomic():
        return Item.objects.create(
            bid_id=bid_id,
            item_id=item_id,
            origin=origin,
            description=description,
            current_rev=current_rev,
            created_by=created_by,
            parent_item_id=parent_item_id,
            work_package=work_package,
            cost_code=cost_code,
        )


def supersede(item: Item) -> Item:
    """6.2 "deletes are replaced by status = Superseded". Already superseded: unchanged."""
    if item.status != ItemStatus.SUPERSEDED:
        item.status = ItemStatus.SUPERSEDED
        item.save(update_fields=["status"])
    return item


def item_reference(
    table: str, constraint: str, columns: tuple[str, str] = ("bid_id", "item_id")
) -> migrations.RunPython:
    """The composite FOREIGN KEY (bid_id, item_id) REFERENCES item (bid_id, item_id) for
    a table whose ForeignObject points at core.Item (6.2). Use it in the same migration
    that creates the table."""
    for name in (table, constraint, *columns):
        if not _IDENT.match(name):
            raise ValueError(f"not a plain SQL name: {name!r}")
    bid_col, item_col = columns

    def forward(apps: Any, schema_editor: Any) -> None:
        vendor = schema_editor.connection.vendor
        if vendor == "postgresql":
            schema_editor.execute(
                f"ALTER TABLE {table} ADD CONSTRAINT {constraint} "
                f"FOREIGN KEY ({bid_col}, {item_col}) REFERENCES item (bid_id, item_id)"
            )
        elif vendor == "sqlite":
            for action in ("INSERT", "UPDATE"):
                name = f"{constraint}_{action.lower()}"
                schema_editor.execute(
                    _SQLITE_TRIGGER.format(  # names checked against _IDENT above
                        name=name,
                        action=action,
                        table=table,
                        bid=bid_col,
                        item=item_col,
                        constraint=constraint,
                    )
                )
        else:
            raise RuntimeError(f"no item reference for database vendor {vendor}")

    def reverse(apps: Any, schema_editor: Any) -> None:
        if schema_editor.connection.vendor == "postgresql":
            schema_editor.execute(f"ALTER TABLE {table} DROP CONSTRAINT {constraint}")
        else:
            for action in ("insert", "update"):
                schema_editor.execute(f"DROP TRIGGER IF EXISTS {constraint}_{action}")

    return migrations.RunPython(forward, reverse)
