"""The Help assistant: AI task CHAT-02 and its template (block B82a; design 10.6a, 10.2a).

- It sends only the person's question, the name of the page they are on and the Help and
  glossary text (help_topic, 6.3). No bid, file or record goes, so the call passes no bid to
  the gateway: any enabled connector may answer, one without the CUI/ITAR mark too, and no
  data-approval record is needed (10.6a).
- The 10.6 item 3 tick still applies to the person's own typed text (chat.tick_text).
- Each answer names the Help topics it used; only keys of topics that were sent are kept.
  When the Help does not cover the question, the answer says so. Answers change no data.
- The call is logged as CHAT-02 with hashes only (gateway.HASH_ONLY_TASKS) and counts against
  the budgets like any call (10.5). Nothing else is kept: no conversation or message rows.

TODO(design): 10.6a names no prompt-asset section for CHAT-02: the estimating preamble is
used, as for CHAT-01 (B66).
TODO(design): 7.8 makes every AI call start from a recorded user action, so pressing Ask
records an ai_task_start row (task, person, time; no text). AT-AI7 "nothing is stored but
the hashed call log" is read as no question or answer text stored anywhere.
TODO(design): 10.6a names no connector choice: the one the person picks, else the default
connector, else the first enabled connector by name.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING

from app.ai import tasks
from app.ai.chat import connectors, tick_text
from app.ai.contracts import AiInput, AiTask, Connector, SlotSpec
from app.ai.gateway import default_connector
from app.ai.models import CURRENT_START, AiTaskStart, StartedBy
from app.ai.prompting import TaskTemplate
from app.ai.schemas import TaskOutput
from app.core import help as helptopics

if TYPE_CHECKING:
    from app.core.models import HelpTopic, User

SP = "estimating@10.1:preamble"
NOT_COVERED = "The Help does not cover this question."
NO_CONNECTOR = (
    "No AI connector is enabled, so the Help assistant is off. The Help topics below still work."
)


class HelpAnswer(TaskOutput):
    """The CHAT-02 response: the answer, the keys of the Help topics used, and whether the
    Help covers the question (10.6a)."""

    answer: str
    topics: list[str]
    covered: bool


TEMPLATE = TaskTemplate(
    template_id="TPL-CHAT-02",
    version="1.0",
    role="Help assistant for the users of BidSuite, an estimating, takeoff and purchasing program",
    task="Answer the user's question about using BidSuite from the Help and glossary text only.",
    system_prompt_id=SP,
    schema=HelpAnswer,
    slots=(
        SlotSpec("question", "The user's question", "Help panel question box"),
        SlotSpec("page", "The name of the page the user is on", "Help link"),
        SlotSpec("help_text", "The in-program Help and glossary", "help_topic"),
    ),
    task_rules=(
        "Answer only from the Help and glossary text given; never from other knowledge.",
        "List in topics the key of every Help topic you used.",
        "When the Help does not cover the question, set covered to false and say so.",
        "Your answer changes no data.",
    ),
)
CHAT_02 = AiTask("CHAT-02", TEMPLATE.template_id, SP, HelpAnswer, False, None, needs_bid=False)


class HelpRefused(Exception):
    """The question was not sent; the message says why in plain words."""


@dataclass(frozen=True)
class HelpReply:
    answer: str
    topics: list[HelpTopic]
    covered: bool


def page_name(raw: str) -> str:
    """The page name as the Help link gives it (a URL name); other characters dropped."""
    return re.sub(r"[^a-z0-9_-]", "", raw.lower())[:80]


def connector_for(connector_id: int | None) -> Connector | None:
    enabled = connectors()
    if connector_id is not None:
        return next((c.as_connector() for c in enabled if c.pk == connector_id), None)
    found = default_connector()
    if found is not None:
        return found
    return enabled[0].as_connector() if enabled else None


def ask(
    user: User, page: str, question: str, *, ticked: bool, connector_id: int | None = None
) -> HelpReply:
    """Ask the Help assistant (10.6a). Gateway errors (budget, provider, schema) and
    tasks.StartRefused propagate; nothing is stored but the call log and the start record."""
    question = question.strip()
    if not question:
        raise HelpRefused("Type a question")
    connector = connector_for(connector_id)
    if connector is None:
        raise HelpRefused(NO_CONNECTOR)
    if not ticked:
        raise HelpRefused(f"Tick to confirm: {tick_text(connector)}")
    topics = helptopics.current()
    slots = {
        "question": question,
        "page": page_name(page) or "Unknown",
        "help_text": helptopics.help_text(topics),
    }
    gateway = tasks.gateway()
    record = AiTaskStart.objects.create(
        task_id=CHAT_02.task_id, bid=None, user=user, how=StartedBy.BUTTON
    )
    token = CURRENT_START.set(record.pk)
    try:
        proposal = gateway.run(CHAT_02, None, AiInput(slots=slots), user, connector)
    finally:
        CURRENT_START.reset(token)
    payload = proposal.payload
    if not isinstance(payload, HelpAnswer):
        raise HelpRefused("The answer did not match CHAT-02")
    by_key = {t.key: t for t in topics}
    used = [by_key[k] for k in dict.fromkeys(payload.topics) if k in by_key]
    covered = payload.covered and bool(used)
    return HelpReply(payload.answer if covered else NOT_COVERED, used, covered)
