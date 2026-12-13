"""AI task PUR-06 Award-record draft (design 7.8, 9.8, 10.2a, 10.4, 5.5, 5.6; block B52c).

7.8: "PUR-06 Award-record draft (9.8): the package's quotes, ROM and estimate basis; output
is a draft basis and price-reasonableness narrative; the buyer edits and the approver
decides." 9.8: "The buyer prepares it, and AI task PUR-06 may draft it."

- Offer, never a call (7.8): offer_draft(bid, package_id) offers PUR-06 for one package
  (source package:<bid>:<package>:<n>). It runs only when a person accepts that offer; a
  start from the button names no package, so the gate slot "package" stops the call.
- Input (10.2a slots): the bid, the package, the package's items with their estimate basis
  (basis-of-estimate amount, documented and required quantity), the Current quotes in the
  Quotes slots of those items only (awardrecord.competing: supplier, evidence, valid or not,
  delivered cost, Selected), the valid and expected quote counts, the awarded version's ROM
  lines for those items, and the award record already prepared. No bid file and no supplier
  contact is sent.
- Scope (5.5, 5.6): the request is about the package. Gateway.PACKAGE_SCOPES runs
  check_scope instead of the one-supplier check: every quote sent must be one of the
  package's competing quotes and quote_suppliers exactly their suppliers, so no quote of
  another package (or its supplier) can go in.
- Accepting a row (Review panel, row by row; 10.4 4) writes it only through
  awardrecord.prepare(source="PUR-06", citations=...) as the accepting buyer; each citation
  must name the package's quote, item or ROM. A rejected row writes nothing. Nothing here
  approves the record (awardrecord.approve is the approver's), sets a status or a price, or
  totals anything (10.4 3); release check 2 fails until a person approves.

TODO(design): 9.8 "the buyer" is no designation: the Estimator (a bid-team member, as B46a)
starts and accepts; prepare() checks bid-team membership.
TODO(design): 5.5 reads "one supplier's quote is never sent in a request about another
supplier"; 9.8 gives PUR-06 all the package's quotes. Built: the request is about the
package (PACKAGE_SCOPES); recommended: confirm in the design text (5.5 note).
TODO(design): 7.4g ROMs are per trade package, not per PO package: the ROM lines of the
awarded version whose Item ID is in the package are sent (no ROM basis text or rate
reference, which may name a bid-stage supplier). 10.2a gives no PUR-06 template version: 1.0.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

from app.ai import esttasks, gateway, tasks
from app.ai.contracts import CATEGORY_ORDER, AiInput, AiTask, SlotSpec
from app.ai.esttemplates import NO_STATUS, NO_TOTALS
from app.ai.models import CURRENT_START, AiOffer, AiTaskStart
from app.ai.prompting import TaskTemplate
from app.ai.schemas.purchasing import AwardDraftOut
from app.estimating import award
from app.estimating.models import RomEstimate, RomLine
from app.estimating.steps import ESTIMATOR
from app.purchasing import awardrecord
from app.purchasing.models import (
    AwardBasis,
    AwardRecord,
    PoPackage,
    PriceMethod,
    PurchasingItem,
    Quote,
    Vendor,
)
from app.purchasing.quoteprices import _required, quote_cost
from app.rules.categories import InformationCategory
from app.rules.datagate import ConfidentialQuoteError
from app.rules.tracked import Tracked

if TYPE_CHECKING:
    from app.core.models import User
    from app.estimating.models import Bid

TASK_ID = "PUR-06"
SOURCE = "PUR-06"
ASSET = "purchasing@10.1:§0,§10,§14"
NO_APPROVAL = (
    "Never approve the award record, select a quote, set a status or set a price: the buyer "
    "edits the draft and the approver decides (9.8)."
)

PUR_06 = TaskTemplate(
    template_id="TPL-PUR-06",
    version="1.0",
    role="Purchasing analyst drafting a PO or subcontract package's award record",
    task=(
        "Draft the award record of this one package (9.8): the award basis and a "
        "price-reasonableness narrative comparing the package's quotes with its ROM and "
        "estimate basis, with citations, and a sole-source justification when there are "
        "fewer valid quotes than expected. The buyer edits it; the approver decides."
    ),
    system_prompt_id=ASSET,
    schema=AwardDraftOut,
    slots=(
        SlotSpec("bid", "Bid record", "awarded bid (7.4 bid): bid type, routing Q1-Q4"),
        SlotSpec("package", "Package", "po_package row: package ID, kind, title, recipient"),
        SlotSpec(
            "items",
            "Package items and estimate basis",
            "purchasing_item of the package: basis-of-estimate amount, quantities (9.2a)",
        ),
        SlotSpec(
            "quotes",
            "Package quotes",
            "Current quotes in the Quotes slots of the package's items only: supplier, "
            "evidence, valid, delivered cost, Selected (9.2a, 9.3)",
        ),
        SlotSpec("quote_count", "Valid and expected quotes", "awardrecord.quote_count (9.8)"),
        SlotSpec("rom", "ROM lines", "rom_line of the awarded version for the package's items"),
        SlotSpec("award_record", "Award record on file", "award_record of the package, if any"),
    ),
    gate_slots=frozenset({"package"}),
    task_rules=(
        "Draft one row for the package in the Package slot only; never name, compare with or "
        "cite a quote, supplier or price that is not in the Package quotes slot (5.5, 5.6).",
        "Basis is one of: " + "; ".join(b.value for b in AwardBasis) + ".",
        "Price method is one of: " + "; ".join(m.value for m in PriceMethod) + "; use Cost "
        "analysis only where cost data was obtained (9.8).",
        "Cite each statement: a quote as its Quote ID, an item as its Item ID, a ROM as its "
        "ROM ID, in the record field of a citation; a value with no citation is Not verified "
        "(10.4 2).",
        "When valid quotes are fewer than expected, write a sole-source justification from "
        "the facts in the slots only; otherwise leave it blank.",
        "Copy amounts as the slots give them; an Unknown amount stays Unknown, never zero.",
        NO_APPROVAL,
        NO_STATUS,
        NO_TOTALS,
    ),
    examples=(
        'SAMPLE: {"package_id": "PO-SAMPLE-1", "basis": "Lowest evaluated price", '
        '"price_method": "Competition", "narrative": "SAMPLE: three valid formal quotes; '
        'QTE-0001 is the lowest delivered cost and is below the ROM likely amount.", '
        '"sole_source_justification": "", "citations": [{"document_id": "", "record": '
        '"QTE-0001"}, {"document_id": "", "record": "ROM-SAMPLE-1"}]}',
    ),
)
TASK_PUR06 = AiTask(TASK_ID, PUR_06.template_id, ASSET, AwardDraftOut, False, CATEGORY_ORDER[-1])
TEMPLATES = {PUR_06.template_id: PUR_06}
ITEM_TEXTS = ("item_id", "description", "base_unit", "quantity_basis", "estimate_basis_quote_id")


def _t(value: Tracked) -> dict[str, object]:
    return {
        "value": None if value.value is None else str(value.value),
        "marker": value.marker.value,
    }


def offer_draft(bid: Bid, package_id: str) -> AiOffer:
    """The buyer asks for a PUR-06 draft of one package: an offer, no AI call (7.8)."""
    if not PoPackage.objects.filter(bid=bid, package_id=package_id).exists():
        raise tasks.StartRefused(f"{package_id} is not a package of this bid")
    prefix = f"package:{bid.bid_id}:{package_id}:"
    done = AiOffer.objects.filter(task_id=TASK_ID, source__startswith=prefix)
    waiting = done.filter(accepted_by=None).first()
    if waiting is not None:
        return waiting
    return tasks.offer(
        bid, TASK_ID, f"Draft the award record of {package_id}", f"{prefix}{done.count() + 1}"
    )


def _offered_package(bid: Bid) -> PoPackage | None:
    """The package of the offer this start accepted (None for a button start)."""
    start_pk = CURRENT_START.get()
    if start_pk is None:
        return None
    start = AiTaskStart.objects.filter(pk=start_pk).select_related("offer").first()
    source = start.offer.source if start and start.offer else ""
    prefix = f"package:{bid.bid_id}:"
    if not source.startswith(prefix):
        return None
    package_id = source[len(prefix) :].rsplit(":", 1)[0]
    return PoPackage.objects.filter(bid=bid, package_id=package_id).first()


def _supplier(quote: Quote, names: Mapping[str, str]) -> str:
    return quote.supplier_name.strip() or names.get(quote.vendor_id or "", "") or "Unknown"


def _quotes(bid: Bid, package_id: str) -> tuple[list[dict[str, object]], tuple[str, ...]]:
    quotes = awardrecord.competing(bid.bid_id, package_id)
    names = {v.vendor_id: v.legal_name for v in Vendor.objects.filter(bid=bid)}
    selected = set(
        PurchasingItem.objects.filter(bid=bid, package_id=package_id).values_list(
            "selected_quote_id", flat=True
        )
    )
    rows: list[dict[str, object]] = [
        {
            "quote_id": q.quote_id,
            "item_id": q.item_id,
            "slot": q.slot,
            "supplier": _supplier(q, names),
            "evidence_type": q.evidence_type or None,
            "valid": awardrecord.valid(q),
            "delivered_cost": _t(quote_cost(bid.bid_id, q.quote_id).delivered),
            "selected": q.quote_id in selected,
        }
        for q in quotes
    ]
    return rows, tuple(sorted({str(r["supplier"]) for r in rows}))


def _items(bid: Bid, package_id: str) -> list[dict[str, object]]:
    out = []
    for item in awardrecord.items(bid.bid_id, package_id):
        row: dict[str, object] = {n: getattr(item, n) or None for n in ITEM_TEXTS}
        row |= {
            "basis_amount": _t(getattr(item, "basis_amount")),  # noqa: B009
            "documented_qty": _t(getattr(item, "documented_qty")),  # noqa: B009
            "required_qty": _t(_required(item)),
        }
        out.append(row)
    return out


def _rom(bid: Bid, package_id: str) -> list[dict[str, object]]:
    setup = award.setup_of(bid)
    if setup is None:
        return []
    ids = [i.item_id for i in awardrecord.items(bid.bid_id, package_id)]
    lines = RomLine.objects.filter(bid=bid, version=setup.version, item_id__in=ids)
    heads = {r.rom_id: r for r in RomEstimate.objects.filter(bid=bid, version=setup.version)}
    out = []
    for line in lines.order_by("rom_id", "line_no"):
        head = heads.get(line.rom_id)
        row: dict[str, object] = {
            "rom_id": line.rom_id,
            "line_no": line.line_no,
            "item_id": line.item_id,
            "rom_class": head.rom_class if head else None,
            "status": head.status if head else None,
            "unit": line.unit or None,
            "cost_kind": line.cost_kind,
        }
        for name in ("qty", "amount_low", "amount_likely", "amount_high"):
            row[name] = _t(getattr(line, name))
        out.append(row)
    return out


def _record(bid: Bid, package_id: str) -> dict[str, object] | None:
    found = AwardRecord.objects.filter(bid=bid, package_id=package_id).first()
    if found is None:
        return None
    return {"basis": found.basis, "price_method": found.price_method,
            "narrative": found.narrative, "source": found.source,
            "approved": found.approved_by_id is not None}  # fmt: skip


def input_pur06(bid: Bid) -> AiInput:
    """One package's quotes, ROM and estimate basis; nothing of another package (5.5)."""
    package = _offered_package(bid)
    slots: dict[str, object] = {"bid": esttasks._bid(bid), "package": None}
    categories = esttasks._categories(bid, [])
    if package is None:
        return AiInput(slots=slots, categories=categories)  # Unknown package: gate stops it
    pid = package.package_id
    quotes, suppliers = _quotes(bid, pid)
    valid, expected = awardrecord.quote_count(bid.bid_id, pid)
    slots |= {
        "package": {
            "package_id": pid,
            "kind": package.kind,
            "title": package.title or None,
            "recipient": package.recipient or None,
        },  # fmt: skip
        "items": _items(bid, pid),
        "quotes": quotes,
        "quote_count": {"valid": valid, "expected": expected},
        "rom": _rom(bid, pid),
        "award_record": _record(bid, pid),
    }
    return AiInput(
        slots=slots,
        categories=categories | {InformationCategory.PROPRIETARY_QUOTES},
        supplier=None,
        quote_suppliers=suppliers,
    )


def check_scope(bid: Bid, ai_input: AiInput) -> None:
    """Gateway.PACKAGE_SCOPES check: every quote and supplier sent is the package's own."""
    package = ai_input.slots.get("package")
    sent = ai_input.slots.get("quotes") or []
    if not isinstance(package, Mapping) or not isinstance(sent, list):
        if ai_input.quote_suppliers:
            raise ConfidentialQuoteError("a supplier quote cannot go into this request")
        return
    pid = str(package.get("package_id"))
    own = {q.quote_id: q for q in awardrecord.competing(bid.bid_id, pid)}
    ids = [str(q.get("quote_id")) for q in sent if isinstance(q, Mapping)]
    if len(ids) != len(sent) or any(i not in own for i in ids):
        raise ConfidentialQuoteError(f"a quote that is not one of {pid}'s cannot go in")
    names = {v.vendor_id: v.legal_name for v in Vendor.objects.filter(bid=bid)}
    allowed = {_supplier(own[i], names) for i in ids}
    if ai_input.supplier is not None or not set(ai_input.quote_suppliers) <= allowed:
        raise ConfidentialQuoteError(f"a supplier outside {pid}'s quotes cannot be named")
    if ai_input.file_ids:
        raise ConfidentialQuoteError("PUR-06 sends no bid file")


def _citations(bid: Bid, package_id: str, row: Mapping[str, Any]) -> list[dict[str, object]]:
    citations = [dict(c) for c in row.get("citations") or []]
    if not citations:
        raise tasks.DecisionRefused("A draft must cite the package's quotes, items or ROM")
    ids = {i.item_id for i in awardrecord.items(bid.bid_id, package_id)}
    allowed = {q.quote_id for q in awardrecord.competing(bid.bid_id, package_id)} | ids
    allowed |= {str(r["rom_id"]) for r in _rom(bid, package_id)}
    for c in citations:
        cited = str(c.get("record") or c.get("document_id") or "").strip()
        if cited not in allowed:
            raise tasks.DecisionRefused(f"{cited or 'A citation'} is not a record of {package_id}")
    return citations


def write_pur06(bid: Bid, user: User, row: Mapping[str, Any]) -> None:
    """An accepted (or edited) PUR-06 row becomes the package's unapproved award record."""
    package_id = str(row.get("package_id") or "")
    citations = _citations(bid, package_id, row)
    try:
        awardrecord.prepare(
            bid.bid_id,
            package_id,
            by=str(user.pk),
            basis=AwardBasis(row["basis"]),
            price_method=PriceMethod(row["price_method"]),
            narrative=str(row.get("narrative") or ""),
            sole_source_justification=str(row.get("sole_source_justification") or ""),
            source=SOURCE,
            citations=citations,
        )
    except (awardrecord.AwardRecordRefused, ValueError) as error:
        raise tasks.DecisionRefused(str(error)) from None


SPEC = tasks.TaskSpec(
    TASK_PUR06, "Draft the award record of a package", (), (ESTIMATOR,), "drafts", input_pur06
)


def load() -> None:
    """Called from apps.py: registers PUR-06, its record writer and its package scope."""
    tasks.register(SPEC)
    tasks.WRITERS[TASK_ID] = write_pur06
    gateway.PACKAGE_SCOPES[TASK_ID] = check_scope
