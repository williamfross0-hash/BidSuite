"""AI task PUR-07 Terms comparison (design 7.8, 9.8a, 10.2a, 10.4, 5.5; block B75d).

7.8: "PUR-07 Terms comparison proposes the differences between a package's terms and the
prime's terms (9.8a), accepted by the Contracts Lead. As for every task, the model never sets
a status, an approval or a price." 9.8a: "AI task PUR-07 proposes the comparison with
citations; the Contracts Lead accepts it."

- Offer, never a call (7.8): recording a package's terms (packageterms.record_terms creates
  the package_terms row) offers PUR-07 once for that package (offer_on_terms, apps.py; source
  terms:<bid>:<package>:<n>); offer_comparison() asks again. A start from the button names no
  package, so the gate slot "package" is Unknown and stops the call (as PUR-06).
- Input (10.2a slots): the bid, the package, its package_terms record, its 12 back-to-back
  checklist rows, its supplier exceptions and the bid's T1 rows (the prime's terms). No bid
  file and no supplier quote is sent: the request is about one package and its one recipient.
- Accepting a row (Contracts Lead only, row by row in the Review panel) writes it only through
  packageterms.set_item with source "PUR-07": result, values, reason and the citations (in the
  row's package_source). A rejected row writes nothing. Nothing here sets materiality, a
  status, an approval or a price; packageterms.approve stays the Contracts Lead's own button.

TODO(design): 9.8a gives TermsItem no citations field: the accepted citations are kept as text
in package_source ("PUR-07: D-900 p.3; ..."), no migration.
TODO(design): rows 5 and 6 (payment terms, retainage) are worked out from the payment numbers
(record_terms, B75c); a PUR-07 row for them is refused, so the numbers decide the conflict.
TODO(design): 10.2 names no prompt asset for PUR-07: Purchasing §0, §2, §12; template 1.0;
no bid step (as PUR-06).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

from app.ai import esttasks, tasks
from app.ai.contracts import CATEGORY_ORDER, AiInput, AiTask, SlotSpec
from app.ai.esttemplates import NO_TOTALS
from app.ai.models import CURRENT_START, AiOffer, AiTaskStart
from app.ai.prompting import TaskTemplate
from app.ai.schemas.purchasing import TermsCompareOut
from app.estimating.models import ComplianceReq
from app.purchasing import packageterms
from app.purchasing.models import PackageTerms, PoPackage, TermsException, TermsResult
from app.rules.tracked import Tracked

if TYPE_CHECKING:
    from app.core.models import User
    from app.estimating.models import Bid

TASK_ID = "PUR-07"
SOURCE = "PUR-07"
CONTRACTS_LEAD = "Contracts Lead"
ASSET = "purchasing@10.1:§0,§2,§12"
UNCITED = "A compared row must cite the prime's or the package's term (10.4 2)"
COMPUTED = packageterms.ALWAYS_COUNT  # rows 5 and 6: worked out from the payment numbers
NO_APPROVALS = (
    "Never approve a difference, set a row's materiality, a status or a price: the Contracts "
    "Lead accepts each row and alone approves a difference (9.8a)."
)

PUR_07 = TaskTemplate(
    template_id="TPL-PUR-07",
    version="1.0",
    role="Contracts analyst comparing a PO or subcontract package's terms with the prime's",
    task=(
        "For the one package in the Package slot, compare each back-to-back checklist row "
        "(9.8a) of the package's terms with the prime's terms, and propose the package's "
        "value, the prime's value and a result (Match, Different, Not applicable or "
        "Unknown), each with citations. The Contracts Lead accepts each row."
    ),
    system_prompt_id=ASSET,
    schema=TermsCompareOut,
    slots=(
        SlotSpec("bid", "Bid record", "bid record (7.4 bid): bid number, name, bid type"),
        SlotSpec("package", "Package", "po_package row: package ID, kind, title, recipient"),
        SlotSpec(
            "terms",
            "Package terms",
            "package_terms (9.8a): form used, payment days, retainage and its release, the "
            "prime's payment clause T1 row and limits",
        ),
        SlotSpec(
            "checklist",
            "Back-to-back checklist",
            "terms_item rows (9.8a): row number, item, prime's value and source, package's "
            "value and source, result",
        ),
        SlotSpec("exceptions", "Supplier exceptions", "terms_exception rows of the package"),
        SlotSpec("prime_terms", "Prime's T1 rows", "T1 compliance rows of this bid: ID, text"),
    ),
    gate_slots=frozenset({"package"}),
    task_rules=(
        "Propose rows for the package in the Package slot only, by the row numbers of the "
        "Back-to-back checklist slot; skip rows 5 and 6, which the program works out from the "
        "payment numbers.",
        "Result is Different only where the package's term gives the sub more, or the company "
        "less, than the prime's term (for example a lower liquidated-damages rate or a "
        "narrower indemnity); Unknown where either side is not stated; Not applicable only "
        "with its reason.",
        "Cite each value: a T1 row as its ID, an exception as its EXC ID, a document as its "
        "Document ID and page; a value with no citation is Not verified (10.4 2).",
        "Never invent a term: when a side is not in the slots, say so in missing_inputs.",
        NO_APPROVALS,
        NO_TOTALS,
    ),
    examples=(
        'SAMPLE: {"package_id": "PO-SAMPLE-1", "seq": 1, "package_value": "SAMPLE $500 per '
        'day", "prime_value": "SAMPLE $1,000 per day", "result": "Different", "reason": "", '
        '"citations": [{"document_id": "", "record": "R-001"}]}',
    ),
)
TASK_PUR07 = AiTask(TASK_ID, PUR_07.template_id, ASSET, TermsCompareOut, False, CATEGORY_ORDER[-1])
TEMPLATES = {PUR_07.template_id: PUR_07}


def offer_comparison(bid: Bid, package_id: str) -> AiOffer:
    """Offer PUR-07 for one package (no AI call, 7.8); one waiting offer at a time."""
    if not PoPackage.objects.filter(bid=bid, package_id=package_id).exists():
        raise tasks.StartRefused(f"{package_id} is not a package of this bid")
    prefix = f"terms:{bid.bid_id}:{package_id}:"
    done = AiOffer.objects.filter(task_id=TASK_ID, source__startswith=prefix)
    waiting = done.filter(accepted_by=None).first()
    if waiting is not None:
        return waiting
    return tasks.offer(
        bid, TASK_ID, f"Compare the terms of {package_id}", f"{prefix}{done.count() + 1}"
    )


def offer_on_terms(sender: object, instance: PackageTerms, created: bool, **_: object) -> None:
    """post_save on PackageTerms: recording a package's terms offers PUR-07 once (7.8)."""
    if created:
        offer_comparison(instance.bid, instance.package_id)


def _offered_package(bid: Bid) -> PoPackage | None:
    """The package of the offer this start accepted (None for a button start)."""
    start_pk = CURRENT_START.get()
    if start_pk is None:
        return None
    start = AiTaskStart.objects.filter(pk=start_pk).select_related("offer").first()
    source = start.offer.source if start and start.offer else ""
    prefix = f"terms:{bid.bid_id}:"
    if not source.startswith(prefix):
        return None
    package_id = source[len(prefix) :].rsplit(":", 1)[0]
    return PoPackage.objects.filter(bid=bid, package_id=package_id).first()


def _t(value: Tracked) -> dict[str, object]:
    number = None if value.value is None else str(value.value)
    return {"value": number, "marker": value.marker.value}


def _terms(row: PackageTerms) -> dict[str, object]:
    out: dict[str, object] = {
        "form_used": row.form_used,
        "retainage_release": row.retainage_release or None,
        "prime_req_id": row.prime_req_id or None,
    }
    for name in ("payment_days", "retainage_pct", "prime_payment_days", "prime_retainage_pct"):
        out[name] = _t(getattr(row, name))
    return out


def input_pur07(bid: Bid) -> AiInput:
    """One package's terms, checklist and exceptions, and the prime's T1 rows (5.5)."""
    package = _offered_package(bid)
    slots: dict[str, object] = {"bid": esttasks._bid(bid), "package": None}
    categories = esttasks._categories(bid, [])
    if package is None:
        return AiInput(slots=slots, categories=categories)  # Unknown package: gate stops it
    pid = package.package_id
    row = packageterms.terms(bid.bid_id, pid)
    slots |= {
        "package": {
            "package_id": pid,
            "kind": package.kind,
            "title": package.title or None,
            "recipient": package.recipient or None,
        },  # fmt: skip
        "terms": _terms(row) if row is not None else None,
        "checklist": [
            {
                "seq": i.seq,
                "item": i.item,
                "prime_value": i.prime_value or None,
                "prime_source": i.prime_source or None,
                "package_value": i.package_value or None,
                "package_source": i.package_source or None,
                "result": i.result,
            }  # fmt: skip
            for i in packageterms.items(bid.bid_id, pid)
        ],
        "exceptions": [
            {
                "exception_id": e.exception_id,
                "clause": e.clause,
                "summary": e.summary,
                "decision": e.decision,
            }  # fmt: skip
            for e in TermsException.objects.filter(bid=bid, package_id=pid).order_by("exception_id")
        ],
        "prime_terms": [
            {"req_id": r.req_id, "obligation": r.obligation}
            for r in ComplianceReq.objects.filter(bid=bid).order_by("req_id")
        ],
    }
    return AiInput(slots=slots, categories=categories)


def _cited(citation: Mapping[str, Any]) -> str:
    """One citation as text: the record, or the document with its revision and page."""
    record = str(citation.get("record") or "").strip()
    if record:
        return record
    text = str(citation.get("document_id") or "").strip()
    if citation.get("revision"):
        text += f" rev {citation['revision']}"
    if citation.get("page") is not None:
        text += f" p.{citation['page']}"
    return text


def write_pur07(bid: Bid, user: User, row: Mapping[str, Any]) -> None:
    """An accepted (or edited) PUR-07 row becomes that checklist row, source PUR-07."""
    package_id, seq = str(row.get("package_id") or ""), int(row.get("seq") or 0)
    if seq in COMPUTED:
        raise tasks.DecisionRefused(
            f"row {seq} is worked out from the payment numbers; change them in the terms"
        )
    result = TermsResult(row["result"])
    cited = [c for c in (_cited(c) for c in row.get("citations") or []) if c]
    if not cited and result is not TermsResult.UNKNOWN:
        raise tasks.DecisionRefused(UNCITED)
    try:
        packageterms.set_item(
            bid.bid_id,
            package_id,
            seq,
            by=str(user.pk),
            result=result,
            prime_value=str(row.get("prime_value") or "") or None,
            package_value=str(row.get("package_value") or ""),
            package_source=f"{SOURCE}: " + "; ".join(cited) if cited else SOURCE,
            reason=str(row.get("reason") or ""),
            source=SOURCE,
        )
    except packageterms.TermsRefused as error:
        raise tasks.DecisionRefused(str(error)) from None


SPEC = tasks.TaskSpec(
    TASK_PUR07,
    "Compare a package's terms with the prime's",
    (),
    (CONTRACTS_LEAD,),
    "comparisons",
    input_pur07,
)


def load() -> None:
    """Called from apps.py: registers PUR-07 and its record writer."""
    tasks.register(SPEC)
    tasks.WRITERS[TASK_ID] = write_pur07
