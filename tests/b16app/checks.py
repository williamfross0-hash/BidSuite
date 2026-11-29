"""AT-X1 and AT-X3 checks (B16), run in-process on SQLite and by `manage.py shell` on
PostgreSQL 18. Each check is True when the database or the model behaved as 6.2 says.
SAMPLE data only."""

import json
import uuid
from collections.abc import Callable
from typing import Any

from django.db import DatabaseError, connection, transaction
from django.utils import timezone

from app.core.items import create_item, next_item_id, supersede
from app.core.models import BusinessUnit, Item, ItemChangeRefused, ItemOrigin, ItemStatus, User
from app.estimating.models import Bid
from b16app.models import SampleItemLine

BID_A = uuid.UUID("00000000-0000-4000-8000-00000000000a")  # SAMPLE bids
BID_B = uuid.UUID("00000000-0000-4000-8000-00000000000b")
UNKNOWN_BID = uuid.UUID("00000000-0000-4000-8000-0000000000ff")  # SAMPLE: no bid row


def sample_bid(person: User, bid_id: uuid.UUID) -> Bid:
    """A SAMPLE bid row (B17a: item.bid_id REFERENCES bid). Written directly, not through
    start_bid(), so the item checks need no company settings."""
    unit, _ = BusinessUnit.objects.get_or_create(code="SAMPLE", defaults={"created_by": "sample"})
    bid, _ = Bid.objects.get_or_create(
        bid_id=bid_id,
        defaults={
            "bid_no": f"SAMPLE-{bid_id.hex[-4:]}",
            "project_id": "SAMPLE",
            "name": "SAMPLE bid",
            "location": "SAMPLE",
            "owner_agency": "SAMPLE owner",
            "business_unit": unit,
            "procurement_phase": "RFP",
            "price_required_this_phase": True,
            "due_utc": timezone.now(),
            "due_tz": "UTC",
            "role": "Prime",
            "derived_bid_type": "Commercial",
            "bid_type": "Commercial",
            "created_by": person,
        },
    )
    return bid


def _refused(action: Callable[[], Any]) -> bool:
    try:
        with transaction.atomic():
            action()
    except DatabaseError, ItemChangeRefused:
        return True
    return False


def _sql(statement: str, params: list[Any]) -> Callable[[], None]:
    def run() -> None:
        with connection.cursor() as c:
            c.execute(statement, params)

    return run


def _db_bid(bid: uuid.UUID) -> str:
    """bid_id as stored: uuid on PostgreSQL, 32 hex characters on SQLite."""
    return str(bid) if connection.vendor == "postgresql" else bid.hex


def _item(person: User, bid: uuid.UUID, item_id: str, **extra: Any) -> Item:
    return create_item(
        bid_id=bid,
        item_id=item_id,
        origin=extra.pop("origin", ItemOrigin.TAKEOFF),
        description=f"SAMPLE line {item_id}",
        current_rev="SAMPLE-0",
        created_by=person,
        **extra,
    )


def at_x1(person: User) -> dict[str, bool]:
    """AT-X1: any attempt to change an Item ID is rejected by the database."""
    sample_bid(person, BID_A), sample_bid(person, BID_B)
    item = _item(person, BID_A, "24-0101")
    stale = Item.objects.get(bid_id=BID_A, item_id="24-0101")
    stale.item_id = "24-0199"
    out = {
        "model save with a new Item ID refused": _refused(stale.save),
        "no second item was made": not Item.objects.filter(item_id="24-0199").exists(),
        "queryset update of item_id refused": _refused(
            lambda: Item.objects.filter(bid_id=BID_A, item_id="24-0101").update(item_id="24-0198")
        ),
        "queryset update of bid_id refused": _refused(
            lambda: Item.objects.filter(bid_id=BID_A, item_id="24-0101").update(bid_id=BID_B)
        ),
        "SQL update of item_id refused": _refused(
            _sql("UPDATE item SET item_id = %s WHERE item_id = %s", ["24-0197", "24-0101"])
        ),
        "model delete refused": _refused(item.delete),
        "queryset delete refused": _refused(
            lambda: Item.objects.filter(bid_id=BID_A, item_id="24-0101").delete()
        ),
        "SQL delete refused": _refused(_sql("DELETE FROM item WHERE item_id = %s", ["24-0101"])),
    }
    supersede(Item.objects.get(bid_id=BID_A, item_id="24-0101"))
    kept = Item.objects.get(bid_id=BID_A, item_id="24-0101")
    out["superseded, kept, same Item ID"] = kept.status == ItemStatus.SUPERSEDED
    out["description can still change"] = not _refused(
        lambda: Item.objects.filter(pk=kept.pk).update(description="SAMPLE changed")
    )
    return out


def at_x3(person: User) -> dict[str, bool]:
    """AT-X3: same Item ID on two bids accepted; duplicate in one bid and a parent from
    another bid rejected. Also the ForeignObject reference pattern of 6.2."""
    sample_bid(person, BID_A), sample_bid(person, BID_B)
    a = _item(person, BID_A, "23-0001")
    b = _item(person, BID_B, "23-0001")
    _item(person, BID_A, "23-0010")
    child = _item(person, BID_A, "23-0011", parent_item_id="23-0010")
    line_a = SampleItemLine.objects.create(bid_id=BID_A, item_id="23-0001")
    line_b = SampleItemLine.objects.create(bid_id=BID_B, item_id="23-0001")
    found_b = SampleItemLine.objects.select_related("item").get(pk=line_b.pk)
    return {
        "same Item ID on two bids accepted": a.pk != b.pk
        and Item.objects.filter(item_id="23-0001").count() == 2,
        "duplicate within one bid rejected": _refused(lambda: _item(person, BID_A, "23-0001")),
        "parent from another bid rejected": _refused(
            lambda: _item(person, BID_B, "23-0012", parent_item_id="23-0010")
        ),
        "parent moved to another bid's item rejected": _refused(
            lambda: Item.objects.filter(pk=b.pk).update(parent_item_id="23-0010")
        ),
        "parent from the same bid accepted": Item.objects.get(pk=child.pk).parent
        == Item.objects.get(bid_id=BID_A, item_id="23-0010"),
        "children reverse relation": [
            c.item_id for c in Item.objects.get(bid_id=BID_A, item_id="23-0010").children.all()
        ]
        == ["23-0011"],  # fmt: skip
        "select_related parent": Item.objects.select_related("parent")
        .get(pk=child.pk)
        .parent.item_id  # type: ignore[union-attr]
        == "23-0010",
        "reference resolves within its bid": found_b.item.bid_id == BID_B
        and line_a.item.bid_id == BID_A,
        "reverse relation from the item": list(a.sample_lines.all()) == [line_a],
        "reference to an unknown item rejected": _refused(
            lambda: SampleItemLine.objects.create(bid_id=BID_B, item_id="23-0010")
        ),
        "reference moved to an unknown item rejected": _refused(
            lambda: SampleItemLine.objects.filter(pk=line_a.pk).update(item_id="99-9999")
        ),
        "referenced item cannot be deleted (SQL)": _refused(
            _sql(
                "DELETE FROM item WHERE bid_id = %s AND item_id = %s",
                [_db_bid(BID_A), "23-0001"],
            )
        ),
        "item on a bid that does not exist rejected (REFERENCES bid)": _refused(
            lambda: _item(person, UNKNOWN_BID, "23-0001")
        ),
        "next Item ID within the bid": next_item_id(BID_A, "23") == "23-0012"
        and next_item_id(BID_B, "23") == "23-0002",
    }


def run() -> None:
    """Entry point for `manage.py shell -c` on PostgreSQL: one JSON line."""
    person = User.objects.create_user(username="sample-b16-pg")
    result = {"vendor": connection.vendor, "x1": at_x1(person), "x3": at_x3(person)}
    print(json.dumps(result))
