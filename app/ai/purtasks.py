"""AI tasks PUR-01 (item requirements), PUR-02 (flowdown clauses), PUR-03 (submittals and
deliverables) and PUR-04 (sources and exceptions) of Purchasing Initial Build (design 9.1,
9.2a, 9.4, 9.6, 10.2a; blocks B46a, B46b).

Each runs only through tasks.start_task (B28b) on a bid whose Purchasing workbook is
started (B42a), through AiGateway with its own template (purtemplates). Its rows land in the
Review panel Not verified and change nothing until a person accepts each one; the writer
(app.purchasing.aiaccept) then puts the row on its own record, Agent Baseline and Record
control included (9.5, 9.2a).

Slots (9.1 note): the bid, the T2 register, the contract documents' text, the Purchasing
items with their takeoff and estimate data by Item ID, Search_Mode and the Vendors list, open
Exceptions and the flowdown clauses on record (PUR-02 adds the packages; PUR-03 the packages
and current submittals; PUR-04 the extracted requirements and the Sources rows). Blank values are
sent as Unknown (4D.7 2).

TODO(design): 9.1 "until Purchasing staff accept it": no designation is "Purchasing staff".
Built: the Estimator designation (a User-role bid-team member, as B42a lets the bid's team
start Purchasing) starts and accepts; steps () = any step's accountable designation.
TODO(design): no block extracts text from bid files yet (B29a, B33b): TEXT_SOURCES["contract"]
gives None, so the contract gate slot stops the call until the extraction block fills it.
TODO(design): 7.8 gives no max_category per task: the highest; the 5.5 gate and the
connector's CUI/ITAR mark decide (as B29a, B33b). 7.8 names no event that offers PUR-01 or
PUR-02: they start from their buttons only.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import asdict
from typing import TYPE_CHECKING, Any

from app.ai import tasks
from app.ai.contracts import CATEGORY_ORDER, UNKNOWN_SLOT, AiInput, AiTask
from app.ai.esttasks import _bid, _categories, _files, _register
from app.ai.models import AiReviewRow, Decision
from app.ai.purtemplates import ITEM_ASSET, PUR_01, PUR_02, PUR_03, PUR_04, TEMPLATES
from app.ai.schemas.purchasing import FlowdownOut, ItemReqOut, SourceFindingOut, SubmittalReqOut
from app.estimating.steps import ESTIMATOR
from app.purchasing import aiaccept, sources, submittals
from app.purchasing.contracts import ExceptionStatus, PurchasingStartRefused
from app.purchasing.models import (
    Flowdown,
    ItemRequirement,
    PoPackage,
    PurchasingException,
    PurchasingItem,
    Submittal,
    Vendor,
)
from app.purchasing.vendors import workbook
from app.purchasing.workbooksheets import text

if TYPE_CHECKING:
    from app.core.models import User
    from app.estimating.models import Bid

TOP = CATEGORY_ORDER[-1]
TASK_PUR01 = AiTask("PUR-01", PUR_01.template_id, ITEM_ASSET, ItemReqOut, False, TOP)
TASK_PUR02 = AiTask("PUR-02", PUR_02.template_id, PUR_02.system_prompt_id, FlowdownOut, False, TOP)
TASK_PUR03 = AiTask("PUR-03", PUR_03.template_id, PUR_03.system_prompt_id, SubmittalReqOut,
                    False, TOP)  # fmt: skip
TASK_PUR04 = AiTask("PUR-04", PUR_04.template_id, PUR_04.system_prompt_id, SourceFindingOut,
                    False, TOP)  # fmt: skip
__all__ = ["TEMPLATES", "TASK_PUR01", "TASK_PUR02", "TASK_PUR03", "TASK_PUR04", "load"]

# Text extracted from the award's contract documents; None = not available (Unknown).
TEXT_SOURCES: dict[str, Callable[[Bid], object]] = {"contract": lambda bid: None}

ITEM_TEXTS = ("description", "trade", "spec_section", "sheet_detail", "equipment_tag",
              "location", "bid_item", "work_package", "alternate", "responsibility",
              "package_id", "base_unit", "quantity_basis", "research_action")  # fmt: skip
VENDOR_TEXTS = ("vendor_id", "legal_name", "trading_names", "use_flag", "approval_status",
                "scope", "represented_brands", "us_presence", "sam_exclusion_status")  # fmt: skip


def _shown(value: object) -> object:
    shown = text(value)
    return shown if shown else dict(UNKNOWN_SLOT)


def _rows(records: Any, names: tuple[str, ...]) -> list[dict[str, object]]:
    return [{n: _shown(getattr(r, n)) for n in names} for r in records]


def _slots(bid: Bid) -> dict[str, object]:
    try:
        book = workbook(bid)
    except PurchasingStartRefused:
        raise tasks.StartRefused("Purchasing has not been started on this bid") from None
    items = PurchasingItem.objects.filter(bid=bid).order_by("item_id")
    sent = [r | {"item_id": i.item_id, "documented_qty": _shown(i.documented_qty),
                 "basis_amount": _shown(i.basis_amount)}
            for i, r in zip(items, _rows(items, ITEM_TEXTS), strict=True)]  # fmt: skip
    vendors = Vendor.objects.filter(bid=bid).order_by("vendor_id")
    open_exc = PurchasingException.objects.filter(bid=bid).exclude(
        status=ExceptionStatus.CLOSED.value
    )
    clauses = Flowdown.objects.filter(bid=bid).order_by("flowdown_id")
    return {
        "bid": _bid(bid),
        "register": _register(bid),
        "contract": TEXT_SOURCES["contract"](bid),
        "items": sent,
        "search": {
            "search_mode": _shown(book.search_mode),
            "vendors": _rows(vendors, VENDOR_TEXTS),
        },  # fmt: skip
        "exceptions": _rows(open_exc.order_by("issue_id"), ("issue_id", "category", "description")),
        "flowdowns": _rows(clauses, ("flowdown_id", "package_id", "clause_number", "trigger")),
    }


def _input(bid: Bid, slots: Mapping[str, object]) -> AiInput:
    files = _files(bid)
    return AiInput(slots=slots, categories=_categories(bid, files),
                   file_ids=tuple(str(f.file_id) for f in files))  # fmt: skip


def input_pur01(bid: Bid) -> AiInput:
    return _input(bid, _slots(bid))


def input_pur02(bid: Bid) -> AiInput:
    return _input(bid, _slots(bid) | {"packages": _packages(bid)})


SUBMITTAL_TEXTS = ("submittal_id", "revision", "deliverable_type", "title", "spec_section",
                   "sd_designation", "normalized_status")  # fmt: skip
REQUIREMENT_TEXTS = ("item_id", "manufacturer", "model_number", "required_attributes",
                     "source_restriction", "mandated_seller", "domestic_content")  # fmt: skip


def _packages(bid: Bid) -> list[dict[str, object]]:
    packages = PoPackage.objects.filter(bid=bid).order_by("package_id")
    return _rows(packages, ("package_id", "kind", "title", "recipient"))


def _submittals(bid: Bid) -> list[dict[str, object]]:
    current = Submittal.objects.filter(bid=bid, is_current=True).order_by("submittal_id")
    return [r | {"item_ids": submittals.affected_items(bid.bid_id, s.submittal_id, s.revision)}
            for s, r in zip(current, _rows(current, SUBMITTAL_TEXTS), strict=True)]  # fmt: skip


def input_pur03(bid: Bid) -> AiInput:
    extra = {"packages": _packages(bid), "submittals": _submittals(bid)}
    return _input(bid, _slots(bid) | extra)


def input_pur04(bid: Bid) -> AiInput:
    reqs = ItemRequirement.objects.filter(bid=bid).order_by("item_id")
    clauses = Flowdown.objects.filter(bid=bid).order_by("flowdown_id")
    found = {
        "items": _rows(reqs, REQUIREMENT_TEXTS),
        "submittals": _submittals(bid),
        "flowdowns": _rows(clauses, ("flowdown_id", "package_id", "clause_number",
                                     "clause_title", "trigger")),
    }  # fmt: skip
    rows = [{k: _shown(v) for k, v in asdict(r).items() if k != "sheet_id"}
            for r in sources.sources(bid.bid_id)]  # fmt: skip
    return _input(bid, _slots(bid) | {"requirements": found, "sources": rows})


def _person_edited(bid: Bid, task_id: str, user: User, row: Mapping[str, Any]) -> bool:
    """The row being written is the person's edit (Decision Edited) rather than the AI's."""
    last = AiReviewRow.objects.filter(bid=bid, task_id=task_id, decided_by=user).order_by(
        "-decided_at", "-pk"
    )
    first = last.first()
    return first is not None and first.decision == Decision.EDITED and first.edited == dict(row)


def _writer(
    task_id: str, accept: Callable[..., None]
) -> Callable[[Bid, User, Mapping[str, Any]], None]:
    def write(bid: Bid, user: User, row: Mapping[str, Any]) -> None:
        try:
            accept(bid, user, row, person=_person_edited(bid, task_id, user, row))
        except (aiaccept.AcceptRefused, ValueError, PurchasingStartRefused) as exc:
            raise tasks.DecisionRefused(str(exc)) from None

    return write


SPEC_PUR01 = tasks.TaskSpec(TASK_PUR01, "Extract item requirements from the contract", (),
                            (ESTIMATOR,), "items", input_pur01)  # fmt: skip
SPEC_PUR02 = tasks.TaskSpec(TASK_PUR02, "Extract flowdown clauses for each package", (),
                            (ESTIMATOR,), "flowdowns", input_pur02)  # fmt: skip
SPEC_PUR03 = tasks.TaskSpec(TASK_PUR03, "Extract submittals and deliverables for each package",
                            (), (ESTIMATOR,), "submittals", input_pur03)  # fmt: skip
SPEC_PUR04 = tasks.TaskSpec(TASK_PUR04, "Link requirements to sources and raise exceptions",
                            (), (ESTIMATOR,), "findings", input_pur04)  # fmt: skip


def load() -> None:
    """Called from apps.py: registers PUR-01 to PUR-04 and their record writers."""
    for spec, accept in ((SPEC_PUR01, aiaccept.accept_item_requirements),
                         (SPEC_PUR02, aiaccept.accept_flowdown),
                         (SPEC_PUR03, aiaccept.accept_submittal),
                         (SPEC_PUR04, aiaccept.accept_source_finding)):  # fmt: skip
        tasks.register(spec)
        tasks.WRITERS[spec.task.task_id] = _writer(spec.task.task_id, accept)
