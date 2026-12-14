"""Effects of a contract change (block B74b; design 7.13 "Effects").

7.13: "Effects: affected T1 rows, Item IDs, packages and schedule, proposed by AI task EST-17
and accepted by the Contracts Lead." Only accepted effects are rows (ContractChangeEffect);
EST-17's proposals wait in the Review panel (app.ai.changetask.write_17 calls add_effect).
A person's own entry has source "Manual". Nothing here sets a status, an approval or a price.

A "Clause" effect records that the change alters that clause: 7.13 then requires the
Flowdowns sheet to be re-reviewed for every affected package (app.purchasing.changeimpact).

TODO(design): 7.13 lists T1 rows, Item IDs, packages and schedule; 7.8 adds "clauses" to
EST-17's output. Five kinds are kept (T1 row, Item ID, Package, Clause, Schedule); a Clause
effect is the one that alters a clause; "schedule" is free text (no schedule record exists).
TODO(design): 7.13 gives no way to take back an accepted effect (rows are never deleted).
"""

from collections.abc import Iterable, Mapping
from typing import Any

from django.apps import apps
from django.db import IntegrityError, transaction

from app.core.audit import audit_context
from app.core.models import Item, User
from app.estimating import steps
from app.estimating.models import EFFECT_KINDS, ComplianceReq, ContractChange, ContractChangeEffect

SOURCE = "Contract change effect"  # change_log source (6.1)
CLAUSE = "Clause"
PACKAGE = "Package"
ENDED = ("Withdrawn", "Closed")


class EffectRefused(ValueError):
    """An effect was refused; the message says why."""


def _exists(change: ContractChange, kind: str, ref: str) -> bool:
    bid = change.bid
    if kind in ("T1 row", CLAUSE):
        return ComplianceReq.objects.filter(bid=bid, req_id=ref).exists()
    if kind == "Item ID":
        return Item.objects.filter(bid_id=bid.bid_id, item_id=ref).exists()
    if kind == PACKAGE:
        package = apps.get_model("purchasing", "PoPackage")
        return bool(package.objects.filter(bid=bid, package_id=ref).exists())
    return True  # Schedule: free text


def add_effect(
    change: ContractChange,
    kind: str,
    ref: str,
    *,
    by: User,
    description: str = "",
    source: str = "Manual",
    citations: Iterable[Mapping[str, Any]] | None = None,
) -> ContractChangeEffect:
    """Accept one effect (Contracts Lead only). The reference must exist on the bid."""
    ref = ref.strip()
    if not steps._may_act(change.bid, str(by.pk), "Contracts Lead"):
        raise EffectRefused("only the bid's Contracts Lead accepts the effects of a change")
    if change.status in ENDED:
        raise EffectRefused(f"{change.change_no} is {change.status}")
    if kind not in EFFECT_KINDS:
        raise EffectRefused(f"an effect is one of: {', '.join(EFFECT_KINDS)}")
    if not ref or not _exists(change, kind, ref):
        raise EffectRefused(f"{kind} {ref or '(blank)'} is not on this bid")
    try:
        with transaction.atomic(), audit_context(person=str(by.pk), source=SOURCE):
            return ContractChangeEffect.objects.create(
                change=change,
                kind=kind,
                ref=ref,
                description=description.strip(),
                source=source,
                citations=[dict(c) for c in citations] if citations else None,
                created_by=by,
            )
    except IntegrityError:
        raise EffectRefused(f"{kind} {ref} is already an effect of {change.change_no}") from None


def effects(change: ContractChange) -> list[ContractChangeEffect]:
    return list(ContractChangeEffect.objects.filter(change=change).order_by("id"))


def alters_clause(change: ContractChange) -> bool:
    """7.13 "When a change alters a clause": an accepted Clause effect exists."""
    return ContractChangeEffect.objects.filter(change=change, kind=CLAUSE).exists()


def affected_packages(change: ContractChange) -> list[str]:
    rows = ContractChangeEffect.objects.filter(change=change, kind=PACKAGE)
    return sorted(rows.values_list("ref", flat=True))
