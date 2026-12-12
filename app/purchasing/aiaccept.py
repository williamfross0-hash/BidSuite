"""Writing an accepted Purchasing AI row onto its own record (design 9.1, 9.2a, 9.2b, 9.5;
block B46a). Called by app.ai.purtasks inside the Review panel decision (10.4 4), so a
refusal here undoes the decision.

- PUR-01 (item requirements): the item's ItemRequirement row (9.2a Technical requirements),
  a source_citation per cited page (record Item) and, when the contract names a mandatory
  seller, Quote slot 1 through quotes.reserve_mandatory (9.1, Purchasing §8; its HOLD cases
  apply).
- PUR-02 (flowdown clauses): one Flowdown per row through flowdowns.add_flowdown, applies
  "Not verified" until a person decides it (9.2b), with its citations (record Flowdown).
- Agent Baseline (9.5): each value written sets the field's FieldBaseline (sheet header,
  workbook version) unless a person owns the field; a value the person edited before
  accepting is the person's (user_owned).
- Record control (9.2a): a locked record (Research action Keep or Exclude; Keep this quote
  Yes) is never changed, and a person-owned field is never overwritten: the finding becomes
  one "proposed update" Exception (HOLD No) linked to the record, with the citations.

TODO(design): 9.5 does not say whether a value the person edited in the Review panel is an
AI value or the person's: built as the person's (user_owned), since they typed it.
TODO(design): 9.1 PUR-01 gives no rule for an item that already has a Current Quote 1 from a
different seller: reserve_mandatory supersedes it (B43, Purchasing §8), unless kept.
"""

import uuid
from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING, Any

from django.db import transaction

from app.core.audit import audit_context
from app.estimating.models import Document
from app.purchasing import citations, flowdowns, quotes
from app.purchasing.contracts import (
    CitationRecord,
    LinkedRecord,
    RecipientType,
    ResearchAction,
    SourceRestriction,
)
from app.purchasing.exceptions import link
from app.purchasing.models import FieldBaseline, ItemRequirement, PurchasingItem
from app.purchasing.vendors import log_exception, workbook
from app.purchasing.workbooksheets import REQUIREMENT, text

if TYPE_CHECKING:
    from app.core.models import User
    from app.estimating.models import Bid

SOURCE = "Purchasing AI review"
PROPOSED = "Proposed update from {task} – record locked or person-owned"
LOCKING = (ResearchAction.KEEP.value, ResearchAction.EXCLUDE.value)
HEADERS = dict(REQUIREMENT)
FLOWDOWN_HEADERS = {"clause_title": "Clause title", "trigger": "Trigger"}  # editable (B45c1)


class AcceptRefused(Exception):
    """The accepted row cannot be written; the message says why."""


def _pages(bid: Bid, cites: Sequence[Mapping[str, Any]]) -> list[tuple[str, int]]:
    """Every cited (Doc ID, page); a row with no page citation is refused (10.4 2)."""
    found = [(str(c["document_id"]), int(c["page"])) for c in cites if c.get("page") is not None]
    if not found:
        raise AcceptRefused("A purchasing requirement needs a page citation (9.1)")
    known = set(Document.objects.filter(bid=bid).values_list("doc_id", flat=True))
    strangers = sorted({d for d, _ in found if d not in known})
    if strangers:
        raise AcceptRefused(f"Not a document of this bid: {', '.join(strangers)}")
    return found


def _cite(
    bid: Bid, user: User, kind: CitationRecord, rid: str, pages: list[tuple[str, int]]
) -> None:
    for doc_id, page in pages:
        citations.add_citation(bid.bid_id, doc_id, kind, rid, by=str(user.pk), pdf_page=page)


def _evidence(task: str, pages: list[tuple[str, int]]) -> str:
    return f"{task}: " + "; ".join(f"{d} p.{p}" for d, p in pages)


def owned(bid_id: uuid.UUID, sheet: str, rid: str) -> set[str]:
    """The headers of this record a person owns (9.5)."""
    rows = FieldBaseline.objects.filter(bid_id=bid_id, sheet=sheet, record_id=rid, user_owned=True)
    return set(rows.values_list("field", flat=True))


def baseline(bid: Bid, user: User, sheet: str, rid: str, values: Mapping[str, str], *,
             person: bool) -> None:  # fmt: skip
    """Set the Agent Baseline of each written field (header → shown text) unless owned."""
    version = workbook(bid).version
    for header, value in values.items():
        row = FieldBaseline.objects.filter(
            bid=bid, sheet=sheet, record_id=rid, field=header
        ).first()
        if row is None:
            row = FieldBaseline(bid=bid, sheet=sheet, record_id=rid, field=header, created_by=user)
        elif row.user_owned:
            continue
        row.value, row.version, row.user_owned, row.updated_by = value, version, person, user
        row.save()


def _proposed(bid: Bid, user: User, task: str, kind: LinkedRecord, rid: str,
              findings: Mapping[str, object], pages: list[tuple[str, int]]) -> None:  # fmt: skip
    """9.2a Record control: the finding becomes a proposed update, the record unchanged."""
    shown = "; ".join(f"{k}: {v!r}" for k, v in findings.items())
    exc = log_exception(bid, user, PROPOSED.format(task=task), evidence=shown,
                        action_needed="Accept into the record, or dismiss",
                        owner=str(user.pk), hold=False)  # fmt: skip
    link(exc, kind, rid, user)
    _cite(bid, user, CitationRecord.EXCEPTION, exc.issue_id, pages)


def accept_item_requirements(bid: Bid, user: User, row: Mapping[str, Any], *, person: bool) -> None:
    """PUR-01: one accepted row onto its item (9.1, 9.2a)."""
    item = PurchasingItem.objects.filter(bid=bid, item_id=row["item_id"]).first()
    if item is None:
        raise AcceptRefused(f"{row['item_id']} is not a Purchasing item of this bid")
    restriction = row.get("source_restriction") or None
    if restriction and restriction not in {e.value for e in SourceRestriction}:
        raise AcceptRefused(f"Source restriction {restriction!r} is not a 9.2a value")
    seller = (row.get("mandatory_seller") or "").strip()
    source = (row.get("requirement_source") or "").strip()
    if seller and not source:
        raise AcceptRefused("A mandatory seller needs the clause that requires it (§8)")
    pages = _pages(bid, row.get("citations") or [])
    found = {n: row[n] for n in HEADERS if n != "source_evidence" and row.get(n) not in ("", None)}
    with transaction.atomic(), audit_context(person=str(user.pk), source=SOURCE):
        if item.research_action in LOCKING:
            _proposed(bid, user, "PUR-01", LinkedRecord.ITEM, item.item_id,
                      found | ({"mandatory_seller": seller} if seller else {}), pages)  # fmt: skip
            return
        req = ItemRequirement.objects.filter(bid=bid, item_id=item.item_id).first()
        req = req or ItemRequirement(bid=bid, item_id=item.item_id, created_by=user)
        mine = owned(bid.bid_id, "purchasing", item.item_id)
        kept = {
            n: v
            for n, v in found.items()
            if HEADERS[n] in mine and text(getattr(req, n)) != text(v)
        }
        for name, value in found.items():
            if name not in kept:
                setattr(req, name, restriction if name == "source_restriction" else value)
        req.source_evidence = _evidence("PUR-01", pages)
        req.updated_by = user
        req.save()
        written = [n for n in (*found, "source_evidence") if n not in kept]
        baseline(bid, user, "purchasing", item.item_id,
                 {HEADERS[n]: text(getattr(req, n)) for n in written}, person=person)  # fmt: skip
        _cite(bid, user, CitationRecord.ITEM, item.item_id, pages)
        if kept:
            _proposed(bid, user, "PUR-01", LinkedRecord.ITEM, item.item_id, kept, pages)
        if seller:
            _mandatory(bid, user, item.item_id, seller, source, pages)


def _mandatory(bid: Bid, user: User, item_id: str, seller: str, source: str,
               pages: list[tuple[str, int]]) -> None:  # fmt: skip
    """Quote slot 1 for the mandatory seller (9.1), unless slot 1 is kept (Record control)."""
    first = quotes.current(bid, item_id).get(1)
    if first is not None and first.mandatory_seller and first.supplier_name == seller:
        return
    if first is not None and first.keep_lock:
        _proposed(bid, user, "PUR-01", LinkedRecord.QUOTE, first.quote_id,
                  {"mandatory_seller": seller, "requirement_source": source}, pages)  # fmt: skip
        return
    try:
        quotes.reserve_mandatory(bid.bid_id, item_id, supplier_name=seller,
                                 requirement_source=source, by=str(user.pk))  # fmt: skip
    except quotes.QuoteRefused as exc:
        raise AcceptRefused(f"Quote 1 refused it: {exc}") from None


def accept_flowdown(bid: Bid, user: User, row: Mapping[str, Any], *, person: bool) -> None:
    """PUR-02: one accepted row becomes a Flowdown, applies Not verified (9.2b)."""
    kind = row.get("recipient_type") or None
    if kind and kind not in {e.value for e in RecipientType}:
        raise AcceptRefused(f"Recipient type {kind!r} is not a 9.2b value")
    pages = _pages(bid, row.get("citations") or [])
    with transaction.atomic(), audit_context(person=str(user.pk), source=SOURCE):
        try:
            made = flowdowns.add_flowdown(
                bid.bid_id, row["package_id"], row["clause_number"], by=str(user.pk),
                recipient_type=RecipientType(kind) if kind else None,
                clause_title=row.get("clause_title") or "", trigger=row.get("trigger") or "",
                source_doc_id=row.get("source_doc_id") or pages[0][0],
            )  # fmt: skip
        except flowdowns.FlowdownRefused as exc:
            raise AcceptRefused(f"The Flowdowns sheet refused it: {exc}") from None
        _cite(bid, user, CitationRecord.FLOWDOWN, made.flowdown_id, pages)
        baseline(bid, user, "flowdowns", made.flowdown_id,
                 {h: text(getattr(made, n)) for n, h in FLOWDOWN_HEADERS.items()},
                 person=person)  # fmt: skip
