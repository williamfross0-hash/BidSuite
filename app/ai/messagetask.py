"""AI task EST-23 Supplier message draft (design 7.8, 7.9c, 5.5, 5.6, 10.2a, 10.4; block
B79c).

7.8: "EST-23 Supplier message draft | 5 | One package's scope, inclusions, exclusions and due
date; the invitation record (7.9c) | Draft invitation or reminder email to one supplier |
Estimator, who alone can send it (7.9c)"; "a package's Quotes page offers EST-23". 7.9c: "AI
task EST-23 can draft each message from the package's scope, inclusions, exclusions and due
date and the bid's contact details; the estimator can also write it."

- The Supplier messages tab shows a secondary button per invitation (never Send). Pressing it
  records the offer (source supplier-message:<bid>:<n>:<kind>:<invitation>) and accepts it,
  so the start names its invitation and kind (draft_message). The button is disabled with
  the reason in words when no gateway, no enabled connector, no data-approval record, or a
  CUI or Export-controlled bid without a CUI/ITAR connector (unavailable(); 5.5 check_ai_call
  on the bid's categories); manual writing still works.
- 5.6 / 5.5: the request for one supplier carries no other supplier's price, quote number or
  name: the filled slots are checked with ethics.foreign_supplier_content and refused before
  the call (and again when the input is built). The request names its supplier.
- The answer is one draft (subject, text), Not verified, in the Review panel. Accepting it
  (Estimator; checked again for 5.6) only fills that invitation's compose form with the
  draft and its call ID (call_id()); BidMessage.drafted_by_ai is then Yes when the estimator
  sends it. AI never sends, schedules, sets a status or a price.
- estimating does not import app.ai: load() registers these functions as the tab's
  messagepages.AI_DRAFTING hooks; every refusal reaches the tab as suppliermail.MessageRefused.

TODO(design): 7.8 "due date": no record holds a package's quote due date (7.4f trade_package
has none; 7.9b sub_invitation has none), so the slot is Unknown and the draft says
"[to be confirmed]". "The package": the 7.4f trade_package of the latest version whose
Package ID or title equals the invitation's package name (free text); none = Unknown.
TODO(design): 7.9c "the bid's contact details": the estimator who presses the button (name
and email; they are the reply-to). The invitation slot leaves out the supplier's address
(the To field is filled by the page, not by the model).
TODO(design): a draft accepted on the AI page (not the tab) is not checked for 5.6 at
acceptance; Send's check (suppliermail.check) refuses it either way.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

from app.ai import esttasks, tasks
from app.ai.contracts import (
    CATEGORY_ORDER,
    AiInput,
    AiTask,
    BudgetExceeded,
    DataGateError,
    MissingGateInputs,
    SlotSpec,
    TaskFailed,
)
from app.ai.esttemplates import ASSET, NO_STATUS, NO_TOTALS
from app.ai.gateway import default_connector
from app.ai.models import CURRENT_START, AiOffer, AiReviewRow, AiTaskStart, Decision
from app.ai.prompting import TaskTemplate
from app.ai.schemas.estimating import MessageDraftOut
from app.ai.transport import ProviderError
from app.core.models import User
from app.estimating import ethics, messagepages, suppliermail
from app.estimating.models import Bid, BidMessage, SubInvitation, TradePackage
from app.estimating.release import latest_version
from app.estimating.suppliermail import MessageRefused
from app.rules.datagate import BlockReason, check_ai_call

KINDS = ("Invitation", "Reminder")
SOURCE = "supplier-message"
TBC = "[to be confirmed]"

EST_23 = TaskTemplate(
    template_id="TPL-EST-23",
    version="1.0",
    role="Estimator writing to one supplier about one package",
    task=(
        "Draft the invitation to bid or the reminder email to the one supplier in the "
        "invitation record, from the package's scope, inclusions, exclusions and due date and "
        "the bid's contact details. The estimator reviews the exact text and alone sends it."
    ),
    system_prompt_id=ASSET,
    schema=MessageDraftOut,
    slots=(
        SlotSpec("bid", "Bid record", "bid record (7.4 bid): bid number, name, owner"),
        SlotSpec("kind", "Message kind", "Invitation or Reminder, chosen by the estimator"),
        SlotSpec("invitation", "Invitation record", "7.9b sub_invitation: ID, supplier, dates"),
        SlotSpec("package", "Package", "7.4f trade_package: scope, inclusions, exclusions"),
        SlotSpec("due_date", "Quote due date", "the package's quote due date"),
        SlotSpec("contact", "Bid contact", "the estimator who sends it: name and email"),
    ),
    gate_slots=frozenset({"kind", "invitation"}),
    task_rules=(
        "Write exactly one draft, a subject and the text, to the supplier named in the "
        "invitation record only; a Reminder refers to the earlier invitation.",
        "Never name another supplier or competitor, and never give another supplier's price "
        "or quote number (5.6).",
        f"Use only the scope, inclusions, exclusions and due date in the slots; where one is "
        f"Unknown write {TBC} in its place, never a guessed date, scope or term.",
        "Never state a price, budget or award promise; never attach, schedule or send "
        "anything: the estimator reviews the text and sends it.",
        NO_STATUS,
        NO_TOTALS,
    ),
    examples=(
        'SAMPLE: {"drafts": [{"subject": "SAMPLE: Invitation to bid, package SAMPLE 23 HVAC",'
        ' "body": "SAMPLE: Please quote the package scope by [to be confirmed]."}], '
        '"missing_inputs": []}',
    ),
)
TASK_23 = AiTask("EST-23", EST_23.template_id, ASSET, MessageDraftOut, False, CATEGORY_ORDER[-1])
TEMPLATES = {EST_23.template_id: EST_23}


def _parse(source: str) -> tuple[str, str] | None:
    """(kind, invitation ID) from an EST-23 offer source; None for any other source."""
    parts = source.split(":", 4)
    if len(parts) != 5 or parts[0] != SOURCE or parts[3] not in KINDS:
        return None
    return parts[3], parts[4]


def _package(bid: Bid, name: str) -> TradePackage | None:
    version = latest_version(bid)
    if version is None:
        return None
    rows = TradePackage.objects.filter(bid=bid, version=version).order_by("package_id")
    key = name.strip().casefold()
    return next(
        (p for p in rows if key in {p.package_id.strip().casefold(), p.title.strip().casefold()}),
        None,
    )


def _slots(bid: Bid, invitation: SubInvitation, kind: str, user: User) -> dict[str, object]:
    package = _package(bid, invitation.package)
    return {
        "bid": esttasks._bid(bid),
        "kind": kind,
        "invitation": {
            "invitation_id": invitation.invitation_id,
            "package": invitation.package,
            "supplier": invitation.vendor,
            "invited_on": str(invitation.invited_on),
            "method": invitation.method or None,
            "response": invitation.response or None,
        },
        "package": None
        if package is None
        else {
            "package_id": package.package_id,
            "title": package.title,
            "scope": package.scope_description or None,
            "inclusions": package.inclusions_to_confirm or None,
            "exclusions": package.exclusions_to_confirm or None,
        },
        "due_date": None,  # no record holds the package's quote due date: Unknown
        "contact": {
            "name": user.get_full_name() or user.get_username(),
            "email": user.email or None,
        },
    }


def request_problems(bid: Bid, invitation: SubInvitation, slots: Mapping[str, object]) -> list[str]:
    """5.6 / 5.5: what the request for one supplier would give away about the others."""
    text = json.dumps(slots, ensure_ascii=False, default=str)
    return [
        f"refused (5.6): the request holds {found}"
        for found in ethics.foreign_supplier_content(text, bid, invitation.vendor)
    ]


def _requested(bid: Bid) -> tuple[SubInvitation, str, User] | None:
    start_pk = CURRENT_START.get()
    if start_pk is None:
        return None
    start = AiTaskStart.objects.filter(pk=start_pk).select_related("offer", "user").first()
    parsed = _parse(start.offer.source) if start is not None and start.offer else None
    if start is None or parsed is None:
        return None
    invitation = SubInvitation.objects.filter(bid=bid, invitation_id=parsed[1]).first()
    return None if invitation is None else (invitation, parsed[0], start.user)


def input_23(bid: Bid) -> AiInput:
    found = _requested(bid)
    if found is None:  # no invitation pressed: the gate slots stop the call
        empty = dict.fromkeys(("kind", "invitation", "package", "due_date", "contact"))
        return AiInput(slots={"bid": esttasks._bid(bid), **empty},
                       categories=esttasks._categories(bid, []))  # fmt: skip
    invitation, kind, user = found
    slots = _slots(bid, invitation, kind, user)
    problems = request_problems(bid, invitation, slots)
    if problems:
        raise tasks.StartRefused("; ".join(problems))
    return AiInput(
        slots=slots, categories=esttasks._categories(bid, []), supplier=invitation.vendor
    )


def unavailable(bid: Bid, user: User) -> str:
    """Why the draft button is disabled, in words ("" = it works)."""
    if not suppliermail.may_send(bid, user):
        return "Only an estimator on the bid team drafts supplier messages"
    try:
        gateway = tasks.gateway()
    except tasks.StartRefused as refused:
        return str(refused)
    connector = default_connector()
    if connector is None:
        return "No enabled AI connector: write the message yourself"
    gate, authority = getattr(gateway, "gate", None), getattr(gateway, "authority", None)
    state = None if gate is None else gate.state(bid)
    if gate is None or authority is None or state is None:
        return f"{BlockReason.NO_DATA_APPROVAL.value}: write the message yourself"
    decision = check_ai_call(
        policy=gate.policy(), state=state, record=gate.record(bid),
        input_categories=esttasks._categories(bid, []), authority=authority,
    )  # fmt: skip
    if not decision.allowed:
        return "; ".join(r.value for r in decision.reasons) + ": write the message yourself"
    return ""


def _invitation(bid: Bid, invitation_id: str) -> SubInvitation:
    found = SubInvitation.objects.filter(bid=bid, invitation_id=invitation_id).first()
    if found is None:
        raise MessageRefused("no such invitation on this bid", 404)
    return found


def draft_message(bid: Bid, user: User, invitation_id: str, kind: str) -> AiTaskStart:
    """The estimator pressed the EST-23 button on one invitation (7.8, 7.9c)."""
    invitation = _invitation(bid, invitation_id)
    if kind not in KINDS:
        raise MessageRefused("EST-23 drafts an Invitation or a Reminder: choose the kind")
    reason = unavailable(bid, user)
    if reason:
        raise MessageRefused(reason, 403 if not suppliermail.may_send(bid, user) else 400)
    problems = request_problems(bid, invitation, _slots(bid, invitation, kind, user))
    if problems:
        raise MessageRefused("; ".join(problems))
    count = AiOffer.objects.filter(bid=bid, task_id=TASK_23.task_id).count() + 1
    source = f"{SOURCE}:{bid.bid_id}:{count}:{kind}:{invitation.invitation_id}"
    offered = tasks.offer(bid, TASK_23.task_id, f"Draft the {kind} to {invitation.vendor}", source)
    try:
        return tasks.accept_offer(offered, user)
    except (tasks.StartRefused, DataGateError, BudgetExceeded, TaskFailed) as refused:
        raise MessageRefused(str(refused)) from None
    except MissingGateInputs as missing:
        raise MessageRefused(str(missing)) from None
    except ProviderError as error:
        raise MessageRefused(f"the AI service did not answer ({error})") from None


def _rows(bid: Bid) -> list[tuple[AiReviewRow, str, str]]:
    """(row, kind, invitation ID) of every EST-23 row on the bid, newest first."""
    rows = AiReviewRow.objects.filter(bid=bid, task_id=TASK_23.task_id)
    found = []
    for row in rows.select_related("start__offer").order_by("-start__at", "-pk"):
        offer = row.start.offer
        parsed = _parse(offer.source) if offer is not None else None
        if parsed is not None:
            found.append((row, *parsed))
    return found


def _text(row: AiReviewRow) -> dict[str, str]:
    values = row.edited if row.edited is not None else row.proposed
    return {"subject": str(values.get("subject") or ""), "body": str(values.get("body") or "")}


def drafts(bid: Bid) -> dict[str, dict[str, Any]]:
    """Invitation ID → its latest pending draft ("pending") and its latest accepted draft not
    yet used in a stored message ("ready"), each {row, call, kind, subject, body}."""
    used = set(BidMessage.objects.filter(bid=bid).values_list("ai_call_id", flat=True))
    out: dict[str, dict[str, Any]] = {}
    for row, kind, invitation_id in _rows(bid):
        shown = {"row": row.pk, "call": str(row.call_log_id), "kind": kind, **_text(row)}
        mine = out.setdefault(invitation_id, {"pending": None, "ready": None})
        if row.decision == Decision.PENDING and mine["pending"] is None:
            mine["pending"] = shown
        accepted = row.decision in (Decision.ACCEPTED, Decision.EDITED)
        if accepted and mine["ready"] is None and str(row.call_log_id) not in used:
            mine["ready"] = shown
    return out


def _row(bid: Bid, row_id: int) -> tuple[AiReviewRow, SubInvitation]:
    for row, _kind, invitation_id in _rows(bid):
        if row.pk == row_id:
            return row, _invitation(bid, invitation_id)
    raise MessageRefused("no such AI draft on this bid", 404)


def decide(bid: Bid, user: User, row_id: int, accept: bool) -> None:
    """The estimator uses (accepts) or rejects one draft; acceptance is checked for 5.6."""
    row, invitation = _row(bid, row_id)
    if not tasks.may_decide(bid, user, tasks.TASKS[TASK_23.task_id]):
        raise MessageRefused("only an estimator on the bid team decides an AI draft", 403)
    if accept:
        text = _text(row)
        found = ethics.foreign_supplier_content(
            f"{text['subject']}\n{text['body']}", bid, invitation.vendor
        )
        if found:
            raise MessageRefused("; ".join(f"refused (5.6): the draft holds {f}" for f in found))
    try:
        tasks.decide(row, user, Decision.ACCEPTED if accept else Decision.REJECTED)
    except tasks.DecisionRefused as refused:
        raise MessageRefused(str(refused)) from None


def call_id(bid: Bid, invitation_id: str, row_id: int) -> str:
    """The call ID of the accepted draft the estimator is sending (Draft.ai_call_id)."""
    row, invitation = _row(bid, row_id)
    accepted = row.decision in (Decision.ACCEPTED, Decision.EDITED)
    if invitation.invitation_id != invitation_id or not accepted:
        raise MessageRefused("that AI draft is not an accepted draft for this invitation")
    return str(row.call_log_id)


SPEC = tasks.TaskSpec(TASK_23, "Draft a supplier message", (5,), ("Estimator",), "drafts", input_23)


def load() -> None:
    """Called from apps.py: registers EST-23 and the Supplier messages tab's hooks."""
    tasks.register(SPEC)
    messagepages.AI_DRAFTING[:] = [
        messagepages.AiDrafting(unavailable, drafts, draft_message, decide, call_id)
    ]
