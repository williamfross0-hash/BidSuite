"""The bid revision counter (design 11.6 Evaluation and caching, B18b).

11.6: "Each bid has a revision counter that every write to the bid's records increments
in the same database transaction." A write to the bid's records is a save or delete of
any model with audit_bid_ref (the attribute that fills the change log's bid_id, B12a):
every bid table, core Item, BidFile and LibraryCopy. The counter row (bid_revision) is
locked with select_for_update and saved one row at a time (B12a forbids bulk writes).

The counter goes up once per bid per transaction, savepoints included: when the savepoint
that held the increment rolls back, the next write increments again.
TODO(design): 11.6 does not say whether "increments" means once per write or once per
transaction; once per transaction is the build choice (the B18b plan).

pending(bid_id) tells the evaluation service that this connection has written the bid in
a transaction that is not committed yet, so its result must not be cached (a rollback
would leave a cached result for a revision that never existed).
"""

from __future__ import annotations

import uuid
from typing import Any

from django.db import models, transaction
from django.db.backends.base.base import BaseDatabaseWrapper
from django.db.models.signals import post_delete, post_save

from app.estimating.models import BidRevision

_STATE = "_bidsuite_revision_bumps"
type _Entry = tuple[object, tuple[str | None, ...]]
_LIVE = "_bidsuite_revision_live"


def bid_of(instance: models.Model) -> uuid.UUID | None:
    """The bid a row belongs to, from its audit_bid_ref; None when it has none."""
    if isinstance(instance, BidRevision):
        return None
    ref = str(getattr(instance, "audit_bid_ref", "") or "")
    try:
        return uuid.UUID(ref) if ref else None
    except ValueError:
        return None


def _bumps(conn: BaseDatabaseWrapper) -> dict[uuid.UUID, _Entry]:
    found: dict[uuid.UUID, _Entry] | None = getattr(conn, _STATE, None)
    if found is None:
        found = {}
        setattr(conn, _STATE, found)
    return found


def _scope(conn: BaseDatabaseWrapper) -> _Entry | None:
    if not conn.in_atomic_block:
        return None
    return (conn.atomic_blocks[0], tuple(conn.savepoint_ids))


def _covered(entry: _Entry | None, scope: _Entry) -> bool:
    """The bump in entry is still live in scope: same transaction, and its savepoints are
    all still open (a prefix of the current ones)."""
    if entry is None or entry[0] is not scope[0]:
        return False
    return scope[1][: len(entry[1])] == entry[1]


def _still_open(conn: BaseDatabaseWrapper, entry: _Entry | None) -> bool:
    """The bump's commit callback is still waiting (BS-080). A rollback drops it, and a function
    decorated with transaction.atomic uses the same block object in its next transaction, so the
    block alone does not tell the two transactions apart."""
    return entry is not None and any(
        getattr(row[1], _LIVE, None) is entry for row in conn.run_on_commit
    )


def bump(bid_id: uuid.UUID, using: str = "default") -> None:
    """Increment the bid's revision in the current transaction (once per transaction)."""
    conn = transaction.get_connection(using)
    scope = _scope(conn)
    bumps = _bumps(conn)
    entry = bumps.get(bid_id)
    if scope is not None and _covered(entry, scope) and _still_open(conn, entry):
        return
    with transaction.atomic(using=using):
        row = BidRevision.objects.using(using).select_for_update().filter(bid_id=bid_id).first()
        if row is None:
            BidRevision.objects.using(using).create(bid_id=bid_id, revision=1)
        else:
            row.revision += 1
            row.save(using=using, update_fields=["revision"])
    if scope is not None:
        bumps[bid_id] = scope

        def done() -> None:
            _committed(conn, bid_id, scope)

        setattr(done, _LIVE, scope)
        transaction.on_commit(done, using=using)


def _committed(conn: BaseDatabaseWrapper, bid_id: uuid.UUID, scope: _Entry) -> None:
    bumps = _bumps(conn)
    if bumps.get(bid_id) is scope:
        del bumps[bid_id]


def pending(bid_id: uuid.UUID, using: str = "default") -> bool:
    """Whether this connection wrote the bid in a transaction not committed yet."""
    conn = transaction.get_connection(using)
    entry = _bumps(conn).get(bid_id)
    return bool(conn.in_atomic_block and entry is not None and entry[0] is conn.atomic_blocks[0])


def current(bid_id: uuid.UUID, using: str = "default") -> int:
    """The bid's revision (0 before its first write, which cannot happen for a saved bid)."""
    row = BidRevision.objects.using(using).filter(bid_id=bid_id).values_list("revision").first()
    return 0 if row is None else int(row[0])


def _on_write(sender: type[models.Model], instance: models.Model, **kwargs: Any) -> None:
    if kwargs.get("raw"):  # fixture loading
        return
    bid_id = bid_of(instance)
    if bid_id is not None:
        bump(bid_id, kwargs.get("using") or "default")


def connect() -> None:
    """Called by EstimatingConfig.ready()."""
    post_save.connect(_on_write, dispatch_uid="bidsuite_bid_revision_save")
    post_delete.connect(_on_write, dispatch_uid="bidsuite_bid_revision_delete")
