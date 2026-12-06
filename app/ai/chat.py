"""Ask AI: task CHAT-01 and its template (block B66; design 10.6, 10.2a).

- A conversation belongs to the user who started it (10.6 1); its connector is the one
  picked at the start, else the linked bid's connector, else the default (10.6 2).
- Each message needs the tick (10.6 3); tick_text() gives its words for the connector.
- Pressing Send is the recorded user action (7.8, B28b): ask() records an AiTaskStart and
  runs the gateway inside it. The bid summary goes only when the person chose it for the
  message; the bid is then passed to the gateway, so the 5.5 data gate decides (10.6 4).
- Every answer is shown Not verified and changes no data; nothing here writes to a bid
  (10.6 5). The call log keeps hashes, not the text (gateway.HASH_ONLY_TASKS, 10.6 6). A
  failed call raises and stores no message (10.6 6).

TODO(design): 10.6 names no prompt-asset section for CHAT-01; the estimating preamble is
used (10.2 assets supply the rules; the shared rules come with every template).
TODO(design): 10.0 "the choice is recorded on the bid version" is not built, so "the linked
bid's connector" (10.6 2) falls through to the default connector.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from django.db import transaction

from app.ai import tasks
from app.ai.contracts import UNKNOWN_SLOT, AiInput, AiTask, Connector, SlotSpec
from app.ai.gateway import default_connector
from app.ai.models import (
    CURRENT_START,
    AiConnector,
    AiConversation,
    AiMessage,
    AiTaskStart,
    ChatRole,
    StartedBy,
)
from app.ai.prompting import TaskTemplate
from app.ai.schemas import TaskOutput
from app.core.access import can_open_bid
from app.estimating.bids import DbBidTeam
from app.estimating.models import Qualification, Rfi, TradePackage

if TYPE_CHECKING:
    from app.core.models import User
    from app.estimating.models import Bid

SP = "estimating@10.1:preamble"
NOT_VERIFIED = "Not verified"


class ChatAnswer(TaskOutput):
    """The CHAT-01 response: the answer as text, plus missing_inputs (4D.7)."""

    answer: str


TEMPLATE = TaskTemplate(
    template_id="TPL-CHAT-01",
    version="1.0",
    role="Assistant for the users of BidSuite, an estimating, takeoff and purchasing program",
    task="Answer the user's question about takeoff, estimating, purchasing or the program.",
    system_prompt_id=SP,
    schema=ChatAnswer,
    slots=(
        SlotSpec("question", "The user's question", "Ask AI message box"),
        SlotSpec("history", "Earlier messages in this conversation", "ai_message"),
        SlotSpec("bid_summary", "Summary of the linked bid (only when sent)", "bid records"),
    ),
    task_rules=(
        "Do not invent facts. Answer Unknown or Not verified when you cannot confirm something.",
        "Your answer is shown as Not verified and changes no data.",
    ),
)
CHAT_01 = AiTask("CHAT-01", TEMPLATE.template_id, SP, ChatAnswer, False, None, needs_bid=False)
# TODO(design): 5.5 gives no order that lets max_category say "decided by the gate": None
# with no categorised input; the bid summary's categories are checked by the 5.5 gate
# (require_ai_allowed) when the bid is passed.


class ChatRefused(Exception):
    """The message was not sent; the message says why in plain words."""


def tick_text(connector: Connector) -> str:
    """10.6 3: the tick's words for the conversation's connector."""
    if connector.cui_itar_mark:
        return (
            "Nothing in this message is classified, and any CUI or export-controlled content "
            f"is approved to go to {connector.name}."
        )
    return "This message has no CUI, classified or export-controlled information."


def connectors() -> list[AiConnector]:
    return list(AiConnector.objects.filter(enabled=True, removed_at=None).order_by("name"))


def may_link(user: User, bid: Bid) -> bool:
    return can_open_bid(user, str(bid.created_by_id), str(bid.bid_id), DbBidTeam())


def start(user: User, bid: Bid | None = None, connector_id: int | None = None) -> AiConversation:
    """10.6 1-2, 4: a new conversation, optionally linked to a bid the user can open."""
    if bid is not None and not may_link(user, bid):
        raise ChatRefused("You can link only a bid you can open")
    if connector_id is not None:
        row = AiConnector.objects.filter(pk=connector_id, enabled=True, removed_at=None).first()
    else:
        found = default_connector()
        row = None if found is None else AiConnector.objects.get(pk=int(found.connector_id))
    if row is None:
        raise ChatRefused("No enabled AI connector")
    return AiConversation.objects.create(owner=user, bid=bid, connector=row)


def mine(user: User) -> list[AiConversation]:
    """Only the owner's conversations (10.6 1)."""
    return list(AiConversation.objects.filter(owner=user).order_by("-started_at", "-pk"))


def bid_summary(bid: Bid) -> dict[str, Any]:
    """10.6 4: project data, packages, takeoff lines, open RFIs, assumptions, QA.

    TODO(design): no takeoff records exist yet (Section 8 blocks), so the takeoff lines, the
    line count per package and the QA label and blockers are sent as Unknown.
    TODO(design): 10.6 "open RFIs" is read as RFIs with no response recorded (7.4c gives
    the status as free text).
    """
    version = bid.versions.order_by("-seq").first()
    packages = TradePackage.objects.filter(bid=bid, version=version).order_by("package_id")
    quals = Qualification.objects.filter(bid=bid, version=version, kind="Assumption")
    rfis = Rfi.objects.filter(bid=bid, response="").order_by("rfi_id")
    return {
        "project": {
            "bid_no": bid.bid_no,
            "project_id": bid.project_id,
            "name": bid.name,
            "location": bid.location,
            "owner_agency": bid.owner_agency,
            "bid_type": bid.bid_type,
            "role": bid.role,
            "procurement_phase": bid.procurement_phase,
            "due_utc": bid.due_utc.isoformat(),
            "status": bid.status,
        },
        "packages": [
            {"package_id": p.package_id, "title": p.title, "performer": p.performer}
            for p in packages
        ],
        "takeoff_lines": UNKNOWN_SLOT,
        "lines_per_package": UNKNOWN_SLOT,
        "open_rfis": [{"rfi_id": r.rfi_id, "question": r.question} for r in rfis],
        "assumptions": [q.text for q in quals.order_by("qual_id")],
        "qa": UNKNOWN_SLOT,
    }


def _owned(conversation: AiConversation, user: User) -> None:
    if conversation.owner_id != user.pk:
        raise ChatRefused("This conversation is not yours")


def ask(
    conversation: AiConversation, user: User, text: str, *, ticked: bool, with_summary: bool
) -> AiMessage:
    """Send one message (10.6 3-6) and return the answer, labelled Not verified. Gateway
    errors (data gate, budget, provider, schema) propagate and nothing is stored."""
    _owned(conversation, user)
    text = text.strip()
    connector = conversation.connector.as_connector()
    if not text:
        raise ChatRefused("Type a question")
    if not ticked:
        raise ChatRefused(f"Tick to confirm: {tick_text(connector)}")
    bid = conversation.bid if with_summary else None
    if with_summary and bid is None:
        raise ChatRefused("Link the conversation to a bid to send its summary")
    history = [{"role": m.role, "text": m.text} for m in conversation.messages.order_by("at", "pk")]
    slots = {
        "question": text,
        "history": history,
        "bid_summary": None if bid is None else bid_summary(bid),
    }
    gateway = tasks.gateway()
    record = AiTaskStart.objects.create(
        task_id=CHAT_01.task_id, bid=bid, user=user, how=StartedBy.BUTTON
    )
    token = CURRENT_START.set(record.pk)
    try:
        proposal = gateway.run(CHAT_01, bid, AiInput(slots=slots), user, connector)
    finally:
        CURRENT_START.reset(token)
    answer = proposal.payload
    if not isinstance(answer, ChatAnswer):
        raise ChatRefused("The answer did not match CHAT-01")
    with transaction.atomic():
        AiMessage.objects.create(
            conversation=conversation,
            role=ChatRole.QUESTION,
            text=text,
            sent_summary=bid is not None,
        )
        return AiMessage.objects.create(
            conversation=conversation,
            role=ChatRole.ANSWER,
            text=answer.answer,
            call_log_id=proposal.call_log_id,
        )


def delete(conversation: AiConversation, user: User) -> None:
    """10.6 1: the owner deletes a conversation; its messages go with it."""
    _owned(conversation, user)
    with transaction.atomic():
        for message in conversation.messages.order_by("pk"):
            message.delete()  # instance delete: change-logged
        conversation.delete()  # instance delete: change-logged
