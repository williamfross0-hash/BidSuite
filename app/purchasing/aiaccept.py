"""Writing an accepted Purchasing AI row onto its own record (design 9.1, 9.2a, 9.2b, 9.5,
9.6; blocks B46a, B46b). Called by app.ai.purtasks inside the Review panel decision (10.4 4), so a
refusal here undoes the decision.

- PUR-01 (item requirements): the item's ItemRequirement row (9.2a Technical requirements),
  a source_citation per cited page (record Item) and, when the contract names a mandatory
  seller, Quote slot 1 through quotes.reserve_mandatory (9.1, Purchasing §8; its HOLD cases
  apply).
- PUR-02 (flowdown clauses): one Flowdown per row through flowdowns.add_flowdown, applies
  "Not verified" until a person decides it (9.2b), with its citations (record Flowdown).
- PUR-03 (submittals): a new Submittals record SUB-<NNNN> through submittals.add_submittal,
  or an update of the current revision the row names, its Item IDs (listed, plus the items
  of its package) mapped in item_submittal, and its citations (record Submittal).
- PUR-04 (sources and exceptions): a Source link adds source_citation rows (Document ID plus
  PDF page and printed page, spec paragraph or sheet/detail) to the Item, Submittal or
  Flowdown it names; a Conflict, Missing information or Not covered finding becomes one
  Exception (source New, HOLD No) linked to the records it names, with its citations.
- Agent Baseline (9.5): each value written sets the field's FieldBaseline (sheet header,
  workbook version) unless a person owns the field; a value the person edited before
  accepting is the person's (user_owned).
- Record control (9.2a): a locked record (Research action Keep or Exclude; Keep this quote
  Yes; a submittal past Not started) is never changed, and a person-owned field is never
  overwritten: the finding becomes one "proposed update" Exception (HOLD No) linked to the
  record, with the citations. A locked item is not mapped to a PUR-03 submittal.

TODO(design): 9.5 does not say whether a value the person edited in the Review panel is an
AI value or the person's: built as the person's (user_owned), since they typed it.
TODO(design): 9.1 PUR-01 gives no rule for an item that already has a Current Quote 1 from a
different seller: reserve_mandatory supersedes it (B43, Purchasing §8), unless kept.
TODO(design): 9.2b fixes no Submittal ID form: an AI-proposed submittal gets SUB-<NNNN>.
9.2a §11 does not say when a submittal is locked: built as any normalized status other
than Not started (a person has started its review cycle).
TODO(design): 9.2a Exceptions categories are sourcing categories only: a PUR-04 finding has
category blank, its kind leading the description; priority and owner blank, HOLD No, for
a person to set. "Decision or action needed" is not given by 9.1: blank.
"""

import uuid
from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING, Any

from django.db import transaction

from app.core.audit import audit_context
from app.estimating.models import ComplianceReq, Document
from app.purchasing import citations, flowdowns, quotes, submittals
from app.purchasing.contracts import (
    CitationRecord,
    LinkedRecord,
    RecipientType,
    ResearchAction,
    SourceRestriction,
    SubmittalNormalized,
)
from app.purchasing.exceptions import link
from app.purchasing.models import (
    DeliverableType,
    FieldBaseline,
    ItemRequirement,
    PoPackage,
    PurchasingItem,
    Submittal,
)
from app.purchasing.references import ReferenceRefused
from app.purchasing.vendors import log_exception, workbook
from app.purchasing.workbooksheets import REQUIREMENT, SUBMITTAL_EDIT, text

if TYPE_CHECKING:
    from app.core.models import User
    from app.estimating.models import Bid

SOURCE = "Purchasing AI review"
PROPOSED = "Proposed update from {task} – record locked or person-owned"
LOCKING = (ResearchAction.KEEP.value, ResearchAction.EXCLUDE.value)
HEADERS = dict(REQUIREMENT)
FLOWDOWN_HEADERS = {"clause_title": "Clause title", "trigger": "Trigger"}  # editable (B45c1)
SUBMITTAL_HEADERS = dict(SUBMITTAL_EDIT)
SUBMITTAL_FIELDS = ("deliverable_type", "title", "spec_section", "drawing_ref",
                    "required_deliverable", "sd_designation", "government_approval",
                    "cdrl_frequency", "cdrl_distribution", "customer_po",
                    "customer_req_id")  # fmt: skip
SUBMITTAL_PREFIX = "SUB-"
SOURCE_LINK = "Source link"
FINDING_KINDS = (SOURCE_LINK, "Conflict", "Missing information", "Not covered")
CITED = {CitationRecord.ITEM, CitationRecord.SUBMITTAL, CitationRecord.FLOWDOWN}
EXCEPTION_HEADERS = {"description": "Description", "evidence": "Evidence",
                     "consequence": "Consequence"}  # fmt: skip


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


def _items(bid: Bid, row: Mapping[str, Any]) -> list[PurchasingItem]:
    """The listed Item IDs plus the items of the row's package, each an item of this bid."""
    ids = list(dict.fromkeys(row.get("item_ids") or []))
    package = (row.get("package_id") or "").strip()
    if package:
        if not PoPackage.objects.filter(bid=bid, package_id=package).exists():
            raise AcceptRefused(f"{package} is not a package of this bid")
        in_package = PurchasingItem.objects.filter(bid=bid, package_id=package)
        ids += [i for i in in_package.order_by("item_id").values_list("item_id", flat=True)
                if i not in ids]  # fmt: skip
    found = {i.item_id: i for i in PurchasingItem.objects.filter(bid=bid, item_id__in=ids)}
    strangers = [i for i in ids if i not in found]
    if strangers:
        raise AcceptRefused(f"Not a Purchasing item of this bid: {', '.join(strangers)}")
    return [found[i] for i in ids]


def _next_submittal_id(bid: Bid) -> str:
    ids = Submittal.objects.filter(bid=bid).values_list("submittal_id", flat=True)
    tails = [i.removeprefix(SUBMITTAL_PREFIX) for i in ids if i.startswith(SUBMITTAL_PREFIX)]
    numbers = [int(t) for t in tails if t.isdigit()]
    return f"{SUBMITTAL_PREFIX}{max(numbers, default=0) + 1:04d}"


def _submittal_found(bid: Bid, row: Mapping[str, Any]) -> dict[str, object]:
    kind = row.get("deliverable_type") or ""
    if kind not in {e.value for e in DeliverableType}:
        raise AcceptRefused(f"Deliverable type {kind!r} is not a 9.6 type")
    if not (row.get("title") or "").strip():
        raise AcceptRefused("A submittal needs a title")
    req = row.get("customer_req_id") or ""
    if req and not ComplianceReq.objects.filter(bid=bid, req_id=req).exists():
        raise AcceptRefused(f"{req} is not a T1 requirement of this bid")
    return {n: row[n] for n in SUBMITTAL_FIELDS if row.get(n) not in ("", None)}


def accept_submittal(bid: Bid, user: User, row: Mapping[str, Any], *, person: bool) -> None:
    """PUR-03: one accepted row onto the Submittals sheet (9.1, 9.2a §11, 9.6)."""
    found = _submittal_found(bid, row)
    pages = _pages(bid, row.get("citations") or [])
    items = _items(bid, row)
    wanted = (row.get("submittal_id") or "").strip()
    with transaction.atomic(), audit_context(person=str(user.pk), source=SOURCE):
        for item in items:
            if item.research_action in LOCKING:
                _proposed(bid, user, "PUR-03", LinkedRecord.ITEM, item.item_id,
                          {"submittal": wanted or found["title"]}, pages)  # fmt: skip
        free = tuple(i.item_id for i in items if i.research_action not in LOCKING)
        if not wanted:
            fields: dict[str, Any] = dict(found)
            sid = _next_submittal_id(bid)
            sub = submittals.add_submittal(bid.bid_id, sid, str(fields.pop("title")),
                                           by=str(user.pk), items=free, **fields)  # fmt: skip
            written = set(found)
        else:
            updated = _update_submittal(bid, user, wanted, found, free, pages)
            if updated is None:
                return
            sub, written = updated, set(found) - _kept(bid, updated, found)
        rid = f"{sub.submittal_id} rev {sub.revision}"
        baseline(bid, user, "submittals", rid,
                 {SUBMITTAL_HEADERS[n]: text(getattr(sub, n)) for n in written
                  if n in SUBMITTAL_HEADERS}, person=person)  # fmt: skip
        _cite(bid, user, CitationRecord.SUBMITTAL, sub.submittal_id, pages)


def _kept(bid: Bid, sub: Submittal, found: Mapping[str, object]) -> set[str]:
    """Fields a person owns whose value the finding would change (9.5)."""
    mine = owned(bid.bid_id, "submittals", f"{sub.submittal_id} rev {sub.revision}")
    return {n for n, v in found.items()
            if SUBMITTAL_HEADERS.get(n) in mine and text(getattr(sub, n)) != text(v)}  # fmt: skip


def _update_submittal(
    bid: Bid, user: User, sid: str, found: dict[str, object], free: tuple[str, ...],
    pages: list[tuple[str, int]],
) -> Submittal | None:  # fmt: skip
    """The current revision updated with the unowned findings, or None when it is locked."""
    sub = Submittal.objects.filter(bid=bid, submittal_id=sid, is_current=True).first()
    if sub is None:
        raise AcceptRefused(f"{sid} is not a current submittal of this bid")
    if sub.normalized_status != SubmittalNormalized.NOT_STARTED.value:
        _proposed(bid, user, "PUR-03", LinkedRecord.SUBMITTAL, sid,
                  found | ({"item_ids": list(free)} if free else {}), pages)  # fmt: skip
        return None
    kept = _kept(bid, sub, found)
    for name, value in found.items():
        if name not in kept:
            setattr(sub, name, value)
    sub.updated_by = user
    sub.save()
    mapped = set(submittals.affected_items(bid.bid_id, sid, sub.revision))
    for item_id in free:
        if item_id not in mapped:
            submittals.map_item(bid.bid_id, sid, item_id, by=str(user.pk))
    if kept:
        _proposed(bid, user, "PUR-03", LinkedRecord.SUBMITTAL, sid,
                  {n: found[n] for n in sorted(kept)}, pages)  # fmt: skip
    return sub


def _record(kind: str, rid: str) -> tuple[LinkedRecord, str]:
    try:
        return LinkedRecord(kind), rid
    except ValueError:
        raise AcceptRefused(f"{kind!r} is not a record type an Exception can name") from None


def accept_source_finding(bid: Bid, user: User, row: Mapping[str, Any], *, person: bool) -> None:
    """PUR-04: a Source link, or one Exception (9.1, 9.2a §12)."""
    kind = row.get("kind") or ""
    if kind not in FINDING_KINDS:
        raise AcceptRefused(f"Finding kind {kind!r} is not one of {', '.join(FINDING_KINDS)}")
    pages = _pages(bid, row.get("citations") or [])
    named = [_record(row["record_type"], row["record_id"])] if row.get("record_id") else []
    for entry in row.get("affected") or []:
        rtype, _, rid = str(entry).partition(" ")
        named.append(_record(rtype, rid.strip()))
    with transaction.atomic(), audit_context(person=str(user.pk), source=SOURCE):
        try:
            if kind == SOURCE_LINK:
                _source_link(bid, user, row, pages)
            else:
                _finding(bid, user, row, kind, named, pages, person=person)
        except ReferenceRefused as exc:
            raise AcceptRefused(str(exc)) from None


def _source_link(bid: Bid, user: User, row: Mapping[str, Any],
                 pages: list[tuple[str, int]]) -> None:  # fmt: skip
    """Cite the requirement's source document in Sources (9.2a §12)."""
    targets = {c.value: c for c in CITED}
    target = targets.get(row.get("record_type") or "")
    rid = row.get("record_id") or ""
    if target is None or not rid:
        raise AcceptRefused("A Source link names an Item, Submittal or Flowdown record")
    item = PurchasingItem.objects.filter(bid=bid, item_id=rid).first()
    if target == CitationRecord.ITEM and item is not None and item.research_action in LOCKING:
        _proposed(bid, user, "PUR-04", LinkedRecord.ITEM, rid, {"source": pages}, pages)
        return
    for doc_id, page in pages:
        citations.add_citation(
            bid.bid_id, doc_id, target, rid, by=str(user.pk), pdf_page=page,
            printed_page=row.get("printed_page") or "",
            spec_paragraph=row.get("spec_paragraph") or "",
            sheet_detail=row.get("sheet_detail") or "",
        )  # fmt: skip


def _finding(bid: Bid, user: User, row: Mapping[str, Any], kind: str,
             named: list[tuple[LinkedRecord, str]], pages: list[tuple[str, int]], *,
             person: bool) -> None:  # fmt: skip
    """A conflict, missing information or uncovered requirement: one Exception (9.1)."""
    said = (row.get("description") or "").strip()
    if not said:
        raise AcceptRefused(f"A {kind} finding needs a description")
    exc = log_exception(bid, user, f"{kind}: {said}", evidence=_evidence("PUR-04", pages),
                        consequence=row.get("consequence") or "", hold=False)  # fmt: skip
    for record_type, rid in named:
        link(exc, record_type, rid, user)
    _cite(bid, user, CitationRecord.EXCEPTION, exc.issue_id, pages)
    baseline(bid, user, "exceptions", exc.issue_id,
             {h: text(getattr(exc, n)) for n, h in EXCEPTION_HEADERS.items()},
             person=person)  # fmt: skip
