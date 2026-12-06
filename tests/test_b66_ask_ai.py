"""B66: Ask AI, task CHAT-01 and its template (design 10.6, 10.2a). AT-AI5.
SAMPLE data only; the provider is the B65 client stack over a fake transport (FakeNet)."""

import json
from collections.abc import Iterator
from dataclasses import dataclass, field

import pytest
from django.urls import reverse
from test_b17b_wizard import _client
from test_b18a_steps import Team, _bid
from test_b18a_steps import team as team  # noqa: F401 (fixture)
from test_b27a_gateway import Gate, _connector
from test_b65_clients import FakeNet

from app.ai import chat, tasks
from app.ai.clients import provider_clients
from app.ai.contracts import UNKNOWN_SLOT, Connector, DataGateError
from app.ai.gateway import Gateway
from app.ai.models import AiCallLog, AiConversation, AiMessage, AiReviewRow, AiTaskStart, ChatRole
from app.ai.prompting import Harness
from app.ai.transport import HttpResponse, ProviderError
from app.core.access import DbRoleTable
from app.core.models import ChangeLog
from app.estimating.models import Bid

QUESTION = "SAMPLE question: how is a SAMPLE takeoff line priced?"
ANSWER = {"answer": "SAMPLE answer: Not verified.", "missing_inputs": []}
FIXTURES = {
    "question": "SAMPLE question",
    "history": [{"role": "question", "text": "SAMPLE earlier question"}],
    "bid_summary": {"project": {"bid_no": "SAMPLE-1"}, "qa": UNKNOWN_SLOT},
}


@dataclass
class Chat:
    net: FakeNet
    conn: Connector
    gate: Gate
    gateways: list[Gateway] = field(default_factory=list)


@pytest.fixture
def ai(team: Team) -> Iterator[Chat]:
    """CHAT-01 on a fake transport; the gate starts with no data-approval record."""
    conn = _connector().as_connector()
    box = Chat(FakeNet(content=json.dumps(ANSWER)), conn, Gate(frozenset(), "", conn, False))
    box.gate.approver = str(team.compliance.pk)

    def factory() -> Gateway:
        gateway = Gateway(
            clients=provider_clients(box.net),
            templates={chat.TEMPLATE.template_id: chat.TEMPLATE},
            authority=DbRoleTable(),
            timeout_s=30,
            gate=box.gate,
        )
        box.gateways.append(gateway)
        return gateway

    tasks.set_gateway_factory(factory)
    yield box
    tasks.set_gateway_factory(None)


def _bodies(net: FakeNet) -> list[str]:
    return [json.dumps(s.body) for s in net.sent]


def _bid_values(bid: Bid) -> dict[str, object]:
    return {f.name: getattr(bid, f.attname) for f in Bid._meta.concrete_fields}


def test_b66_chat_template_passes_the_harness() -> None:
    """10.2a Testing: the CHAT-01 template fills from SAMPLE fixtures with every rule."""
    rules = (
        "Do not invent facts. Answer Unknown or Not verified when you cannot confirm something.",
    )
    assert Harness().check(chat.TEMPLATE, FIXTURES, rules) == []
    assert (chat.CHAT_01.task_id, chat.CHAT_01.needs_bid) == ("CHAT-01", False)


@pytest.mark.django_db
def test_at_ai5_ask_ai(team: Team, ai: Chat) -> None:
    """AT-AI5: a message without the tick is refused; the bid summary is sent only when the
    gate clears; answers are labelled Not verified and change no data; another user cannot
    see the conversation; the call log holds hashes only."""
    bid = _bid(team, "SAMPLE-B66-AI5")
    before = _bid_values(bid)
    with pytest.raises(chat.ChatRefused, match="only a bid you can open"):
        chat.start(team.outsider, bid)
    conv = chat.start(team.estimator, bid)
    assert conv.connector_id == int(ai.conn.connector_id)  # the default (10.6 2)

    # 10.6 3: no tick, no message, no call.
    with pytest.raises(chat.ChatRefused, match="no CUI, classified or export-controlled"):
        chat.ask(conv, team.estimator, QUESTION, ticked=False, with_summary=False)
    assert ai.net.sent == [] and AiCallLog.objects.count() == 0

    # 10.6 4: the summary goes only when the gate clears (here: no data-approval record).
    with pytest.raises(DataGateError, match="data-approval"):
        chat.ask(conv, team.estimator, QUESTION, ticked=True, with_summary=True)
    assert ai.net.sent == [] and AiMessage.objects.count() == 0

    answer = chat.ask(conv, team.estimator, QUESTION, ticked=True, with_summary=False)
    assert (answer.role, answer.text) == (ChatRole.ANSWER, ANSWER["answer"])
    assert bid.bid_no not in _bodies(ai.net)[0] and QUESTION in _bodies(ai.net)[0]

    ai.gate.approved = True
    second = chat.ask(conv, team.estimator, "SAMPLE follow-up", ticked=True, with_summary=True)
    body = _bodies(ai.net)[1]
    assert bid.bid_no in body and bid.name in body and QUESTION in body  # summary + history
    question = AiMessage.objects.get(conversation=conv, text="SAMPLE follow-up")
    assert question.sent_summary and second.call_log is not None

    # 10.6 6: logged as CHAT-01 with hashes, never the text; each call has its start (7.8).
    logs = list(AiCallLog.objects.order_by("pk"))
    assert [log.task_id for log in logs] == ["CHAT-01", "CHAT-01"]
    assert [log.bid_id for log in logs] == [None, bid.bid_id]
    for log in logs:
        assert log.output == "" and log.start is not None and log.user == team.estimator
        assert set(log.input_hashes) == {"question", "history", "bid_summary"}
        assert all(len(h) == 64 for h in log.input_hashes.values())
        stored = json.dumps([log.input_hashes, log.request_hash, log.output, log.response_id])
        assert "SAMPLE question" not in stored and "SAMPLE answer" not in stored
    # Every Send is a recorded action, the gate-refused one too (as B28b's start_task).
    assert AiTaskStart.objects.filter(task_id="CHAT-01").count() == 3

    # 10.6 5: Not verified, and no data changed.
    assert AiReviewRow.objects.count() == 0
    bid.refresh_from_db()
    assert _bid_values(bid) == before

    # 10.6 1: nobody else sees it, an Administrator included.
    assert chat.mine(team.outsider) == [] and chat.mine(team.admin) == []
    assert chat.mine(team.estimator) == [conv]
    with pytest.raises(chat.ChatRefused, match="not yours"):
        chat.ask(conv, team.outsider, QUESTION, ticked=True, with_summary=False)
    url = reverse("ask_ai_conversation", kwargs={"conversation_id": conv.pk})
    assert _client(team.outsider, team.outsider_secret).get(url).status_code == 404
    assert _client(team.admin, team.admin_secret).get(url).status_code == 404
    owner = _client(team.estimator, team.estimator_secret)
    page = owner.get(url).content.decode()
    assert "SAMPLE answer" in page and "AI answer <strong>Not verified</strong>" in page

    # 10.6 6: a failed call shows the provider's error, keeps the text and stores nothing.
    ai.net.answers.append(HttpResponse(500, {"error": "SAMPLE"}))
    failed = owner.post(url, {"text": "SAMPLE failing question", "tick": "on"})
    assert failed.status_code == 400 and b"HTTP 500" in failed.content
    assert b"SAMPLE failing question</textarea>" in failed.content
    assert not AiMessage.objects.filter(text="SAMPLE failing question").exists()
    ai.net.answers.append(HttpResponse(500, {"error": "SAMPLE"}))
    with pytest.raises(ProviderError):
        chat.ask(conv, team.estimator, "SAMPLE again", ticked=True, with_summary=False)
    assert AiMessage.objects.filter(conversation=conv).count() == 4

    # 10.6 1: the owner deletes it; the call log keeps hashes only, the change log no text.
    assert owner.post(url, {"action": "delete"}).status_code == 302
    assert not AiConversation.objects.filter(pk=conv.pk).exists()
    assert AiMessage.objects.count() == 0 and AiCallLog.objects.count() == 4
    texts = json.dumps(list(ChangeLog.objects.values_list("old", "new")))
    assert "SAMPLE question" not in texts and "SAMPLE answer" not in texts


@pytest.mark.django_db
def test_b66_marked_connector_tick_and_pages(team: Team, ai: Chat) -> None:
    """10.6 2-3: the picked connector is used; a marked connector's tick says CUI may go."""
    marked = _connector(
        "SAMPLE marked",
        is_default=False,
        cui_itar_mark=True,
        cui_basis="SAMPLE basis",
        cui_confirmed_by=team.compliance,
    )
    assert "approved to go to SAMPLE marked" in chat.tick_text(marked.as_connector())
    client = _client(team.estimator, team.estimator_secret)
    page = client.get(reverse("ask_ai"))
    assert page.status_code == 200 and b"No conversations yet." in page.content
    started = client.post(reverse("ask_ai"), {"connector": str(marked.pk), "bid": ""})
    conv = AiConversation.objects.get(owner=team.estimator)
    assert started["Location"].endswith(f"/ask/{conv.pk}/") and conv.connector == marked
    assert conv.bid is None
    text = client.get(started["Location"]).content.decode()
    assert "approved to go to SAMPLE marked" in text and 'name="summary"' not in text
    refused = client.post(started["Location"], {"text": "SAMPLE question"})
    assert refused.status_code == 400 and b"Tick to confirm" in refused.content
