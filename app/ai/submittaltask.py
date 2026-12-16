"""AI task PUR-08 Submittal check (design 9.6, 10.2a, 10.4, 5.3, 5.5; block B81c).

9.6: "For one supplier submittal (product data, certificates, test reports) attached to a
submittal record, AI task PUR-08 compares the submittal with the accepted PUR-01
requirements for its Item IDs and proposes a matrix: each requirement with Met, Not met or
Cannot tell, the requirement's citation and the submittal page that supports the answer.
Cannot tell is the answer whenever the submittal does not show the requirement. The Quality
Reviewer or the buyer accepts each row; the matrix is kept with the submittal, and the
submittal's status still changes only by a person's action (5.3). PUR-08 sends only that
supplier's submittal."

- Start (7.8): a person presses PUR-08 on one file attached to one submittal
  (start_on_attachment). The press records an offer naming the submittal, revision and file
  (source submittal:<bid>:<submittal>:<revision>:<file>:<n>) and accepts it, so the start
  names what it checks; a start from a plain button names nothing and is refused.
- Input (10.2a slots): the bid, the submittal record, its accepted PUR-01 requirements (gate
  slot: none stops the call) and that one file's pages as text (gate slot: no text stops the
  call). AiInput.file_ids is that one file and AiInput.supplier the submittal's supplier;
  the gateway's scope check (check_scope) refuses any other file, any quote and a file that
  another supplier's submittal also attaches (5.5, 5.6).
- Rows land Not verified in the Review panel. Accepting one (Quality Reviewer or the buyer,
  row by row, through decide_row) writes one submittal_check row through
  app.purchasing.submittalcheck.record, which refuses a row missing a needed citation. The
  schema has no status, approval or price field and nothing here calls set_status.

TODO(design): 9.6 "the buyer" is no designation: the Estimator (User-role bid-team member),
as B46a reads 9.1's "Purchasing staff". 7.8 gives PUR-08 no step, offer event or
max_category: started from its button on a chosen file, any step, the highest category
(the 5.5 gate and the connector's CUI/ITAR mark decide). 10.2 names no asset: the
Submittals asset (purchasing §2, §4, §11) as PUR-03.
"""

from __future__ import annotations

import contextvars
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

from app.ai import tasks
from app.ai.contracts import CATEGORY_ORDER, UNKNOWN_SLOT, AiInput, AiTask, SlotSpec
from app.ai.esttasks import _bid, _categories
from app.ai.esttemplates import NO_TOTALS
from app.ai.gateway import PACKAGE_SCOPES
from app.ai.models import CURRENT_START, AiOffer, AiReviewRow, AiTaskStart, Decision
from app.ai.prompting import TaskTemplate
from app.ai.purtemplates import SUBMITTAL_ASSET
from app.ai.schemas.purchasing import SubmittalCheckOut
from app.core.models import BidFile
from app.estimating.steps import ESTIMATOR
from app.purchasing import submittalcheck
from app.purchasing.models import Submittal
from app.rules.datagate import ConfidentialQuoteError

if TYPE_CHECKING:
    from app.core.models import User
    from app.estimating.models import Bid

TASK_ID = "PUR-08"
QUALITY_REVIEWER = "Quality Reviewer"
SOURCE = "submittal"
NO_STATUS = (
    "Never set or suggest a submittal's status, an approval or a price: a person accepts each "
    "row and alone moves the submittal's status (5.3)."
)

PUR_08 = TaskTemplate(
    template_id="TPL-PUR-08",
    version="1.0",
    role="Quality reviewer checking one supplier submittal against the item requirements",
    task=(
        "For the one supplier submittal in the Submittal pages slot, answer each requirement "
        "of the Requirements slot Met, Not met or Cannot tell, citing the requirement and the "
        "submittal page that supports the answer. The Quality Reviewer or the buyer accepts "
        "each row."
    ),
    system_prompt_id=SUBMITTAL_ASSET,
    schema=SubmittalCheckOut,
    slots=(
        SlotSpec("bid", "Bid record", "bid record (7.4 bid): bid number, name, bid type"),
        SlotSpec(
            "submittal",
            "Submittal record",
            "submittal (9.2a §11): Submittal ID, revision, type, title, spec section, "
            "proposed product, supplier, and the attached file's ID and name",
        ),
        SlotSpec(
            "requirements",
            "Requirements",
            "accepted PUR-01 requirements (item_requirement) of the submittal's Item IDs: "
            "requirement ID, Item ID, requirement, its citation (Doc ID and page)",
        ),
        SlotSpec(
            "submittal_pages",
            "Submittal pages",
            "the attached supplier file's text layer per page (file ID and page number)",
        ),
    ),
    gate_slots=frozenset({"requirements", "submittal_pages"}),
    task_rules=(
        "Give one row per requirement of the Requirements slot, by its requirement ID, and no "
        "other row.",
        "Answer Met only where a submittal page shows the requirement is satisfied, Not met "
        "only where a page shows it is not, and Cannot tell whenever the submittal does not "
        "show the requirement (9.6).",
        "Cite the requirement as its citation in the Requirements slot (Doc ID and page) and, "
        "for Met or Not met, the submittal page as the file ID and page number.",
        "Never use anything but this one submittal and the requirements given; never "
        "invent a page or a value; say what is missing in missing_inputs.",
        NO_STATUS,
        NO_TOTALS,
    ),
    examples=(
        'SAMPLE: {"requirement_id": "MP-0001-EST/model_number", "answer": "Met", "reason": '
        '"SAMPLE model shown", "requirement_citations": [{"document_id": "SAMPLE-SPEC", '
        '"page": 2}], "submittal_citations": [{"document_id": "101", "page": 1}]}',
    ),
)
TASK_PUR08 = AiTask(TASK_ID, PUR_08.template_id, SUBMITTAL_ASSET, SubmittalCheckOut, False,
                    CATEGORY_ORDER[-1])  # fmt: skip
TEMPLATES = {PUR_08.template_id: PUR_08}

_DECIDING: contextvars.ContextVar[AiReviewRow | None] = contextvars.ContextVar(
    "pur08_row", default=None
)


def _prefix(bid: Bid) -> str:
    return f"{SOURCE}:{bid.bid_id}:"


def context(bid: Bid, start: AiTaskStart | None) -> tuple[Submittal, BidFile] | None:
    """The submittal revision and the file a PUR-08 start names (None for a button start)."""
    source = start.offer.source if start is not None and start.offer is not None else ""
    if not source.startswith(_prefix(bid)):
        return None
    parts = source[len(_prefix(bid)) :].rsplit(":", 3)
    if len(parts) != 4 or not parts[2].isdecimal():
        return None
    submittal_id, revision, file_id, _n = parts
    sub = Submittal.objects.filter(bid=bid, submittal_id=submittal_id, revision=revision).first()
    file = BidFile.objects.filter(file_id=int(file_id), bid_ref=str(bid.bid_id)).first()
    return None if sub is None or file is None else (sub, file)


def _started(bid: Bid) -> tuple[Submittal, BidFile] | None:
    start_pk = CURRENT_START.get()
    start = None if start_pk is None else AiTaskStart.objects.filter(pk=start_pk).first()
    return context(bid, start)


def _checked(bid: Bid, sub: Submittal, file_id: int) -> BidFile:
    """The file may be checked: current, attached, the supplier named, no other supplier's."""
    try:
        file = submittalcheck.attached(bid, sub, file_id)
    except submittalcheck.SubmittalCheckRefused as error:
        raise tasks.StartRefused(str(error)) from None
    if not sub.is_current:
        raise tasks.StartRefused(f"{sub.submittal_id} rev {sub.revision} is not current")
    if not sub.supplier.strip():
        raise tasks.StartRefused(f"{sub.submittal_id} names no supplier: enter it first")
    others = submittalcheck.other_suppliers(bid, sub, file)
    if others:
        raise tasks.StartRefused(f"another supplier's submittal also attaches it: {others[0]}")
    return file


def start_on_attachment(bid: Bid, submittal_id: str, file_id: int, user: User) -> AiTaskStart:
    """A person pressed PUR-08 on one file attached to one submittal (7.8, 9.6)."""
    try:
        sub = submittalcheck.current(bid, submittal_id)
    except submittalcheck.SubmittalCheckRefused as error:
        raise tasks.StartRefused(str(error)) from None
    file = _checked(bid, sub, file_id)
    if not tasks.may_work(bid, user, tasks.TASKS[TASK_ID]):
        raise tasks.StartRefused(f"Only a person who works on this step can run {TASK_ID}")
    prefix = f"{_prefix(bid)}{sub.submittal_id}:{sub.revision}:{file.file_id}:"
    count = AiOffer.objects.filter(task_id=TASK_ID, source__startswith=prefix).count() + 1
    offered = tasks.offer(
        bid, TASK_ID, f"Check {sub.submittal_id} against its requirements", f"{prefix}{count}"
    )
    return tasks.accept_offer(offered, user)


def choices(bid: Bid) -> list[tuple[str, str]]:
    """The AI page's PUR-08 pick list: ("<Submittal ID>|<file ID>", label) per attached file."""
    out = []
    for sub in Submittal.objects.filter(bid=bid, is_current=True).order_by("submittal_id"):
        for file in submittalcheck.attachments(bid, sub):
            label = f"{sub.submittal_id} rev {sub.revision}: {file.name} ({sub.supplier or '-'})"
            out.append((f"{sub.submittal_id}|{file.file_id}", label))
    return out


def start_on_choice(bid: Bid, choice: str, user: User) -> AiTaskStart:
    """The AI page's PUR-08 button with a picked "<Submittal ID>|<file ID>"."""
    submittal_id, _, file_id = choice.rpartition("|")
    if not submittal_id or not file_id.isdecimal():
        raise tasks.StartRefused("Choose the submittal file to check")
    return start_on_attachment(bid, submittal_id, int(file_id), user)


def input_pur08(bid: Bid) -> AiInput:
    """One submittal, its requirements and that one file's pages (5.5: nothing else)."""
    found = _started(bid)
    if found is None:
        raise tasks.StartRefused("Start PUR-08 on a file attached to a submittal")
    sub, file = found
    _checked(bid, sub, file.file_id)
    reqs = submittalcheck.requirements(bid, sub)
    try:
        texts = submittalcheck.pages(file)
    except submittalcheck.SubmittalCheckRefused as error:
        raise tasks.StartRefused(str(error)) from None
    pages = [{"file_id": str(file.file_id), "page": n,
              "text": t if t is not None else dict(UNKNOWN_SLOT)}
             for n, t in enumerate(texts, start=1)]  # fmt: skip
    slots: dict[str, object] = {
        "bid": _bid(bid),
        "submittal": {
            "submittal_id": sub.submittal_id,
            "revision": sub.revision,
            "deliverable_type": sub.deliverable_type,
            "title": sub.title,
            "spec_section": sub.spec_section or None,
            "proposed_product": sub.proposed_product or None,
            "supplier": sub.supplier,
            "file_id": str(file.file_id),
            "file_name": file.name,
        },  # fmt: skip
        "requirements": [
            {
                "requirement_id": r.requirement_id,
                "item_id": r.item_id,
                "requirement": f"{r.label}: {r.text}",
                "citation": r.citation,
            }
            for r in reqs
        ]
        or None,  # fmt: skip
        "submittal_pages": pages if any(t is not None for t in texts) else None,
    }
    return AiInput(
        slots=slots,
        categories=_categories(bid, [file]),
        file_ids=(str(file.file_id),),
        supplier=sub.supplier.strip(),
    )


def check_scope(bid: Bid, ai_input: AiInput) -> None:
    """Gateway.PACKAGE_SCOPES check: only the started submittal's one file and supplier."""
    found = _started(bid)
    if found is None:
        raise ConfidentialQuoteError("PUR-08 names no submittal")
    sub, file = found
    if ai_input.quote_suppliers:
        raise ConfidentialQuoteError("a supplier quote cannot go into a submittal check")
    if ai_input.file_ids != (str(file.file_id),) or ai_input.supplier != sub.supplier.strip():
        raise ConfidentialQuoteError(f"PUR-08 sends only {sub.submittal_id}'s own file")
    shown = ai_input.slots.get("submittal")
    if not isinstance(shown, Mapping) or shown.get("file_id") != str(file.file_id):
        raise ConfidentialQuoteError(f"PUR-08 sends only {sub.submittal_id}'s own file")
    sent = ai_input.slots.get("submittal_pages") or []
    if not isinstance(sent, list):
        raise ConfidentialQuoteError(f"PUR-08 sends only {sub.submittal_id}'s own file")
    for page in sent:
        if not isinstance(page, Mapping) or page.get("file_id") != str(file.file_id):
            raise ConfidentialQuoteError(f"PUR-08 sends only {sub.submittal_id}'s own file")
    if submittalcheck.other_suppliers(bid, sub, file):
        raise ConfidentialQuoteError("another supplier's submittal also attaches this file")


def decide_row(
    row: AiReviewRow, user: User, decision: Decision, values: Mapping[str, object] | None = None
) -> AiReviewRow:
    """Accept, edit or reject one PUR-08 row; an accepted row joins the submittal's matrix."""
    token = _DECIDING.set(row)
    try:
        return tasks.decide(row, user, decision, values)
    finally:
        _DECIDING.reset(token)


def write_pur08(bid: Bid, user: User, values: Mapping[str, Any]) -> None:
    """tasks.WRITERS: the accepted row as a submittal_check row (only through decide_row)."""
    row = _DECIDING.get()
    if row is None:
        raise tasks.DecisionRefused("Decide PUR-08 rows on the AI page")
    found = context(bid, row.start)
    if found is None:
        raise tasks.DecisionRefused("This PUR-08 row names no submittal")
    sub, file = found
    try:
        submittalcheck.record(bid, sub, file, values, by=user, call_log_id=row.call_log_id,
                              review_row_id=row.pk)  # fmt: skip
    except (submittalcheck.SubmittalCheckRefused, ValueError) as error:
        raise tasks.DecisionRefused(str(error)) from None


SPEC = tasks.TaskSpec(
    TASK_PUR08,
    "Check a supplier submittal against its requirements",
    (),
    (QUALITY_REVIEWER, ESTIMATOR),
    "matrix",
    input_pur08,
)


def load() -> None:
    """Called from apps.py: registers PUR-08, its record writer and its scope check."""
    tasks.register(SPEC)
    tasks.WRITERS[TASK_ID] = write_pur08
    PACKAGE_SCOPES[TASK_ID] = check_scope
