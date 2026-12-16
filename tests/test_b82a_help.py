"""B82a: Help topics and the Help assistant, task CHAT-02 (design 10.6a, 6.3 help_topic,
11.2a "Help on every page"). AT-AI7. SAMPLE data only; the provider is the B65 client stack
over a fake transport (FakeNet). The Help text is the program's own shipped Help."""

import json
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import timedelta

import pytest
from django.urls import reverse
from django.utils import timezone
from test_b17b_wizard import _client
from test_b18a_steps import Team, _bid
from test_b18a_steps import team as team  # noqa: F401 (fixture)
from test_b27a_gateway import Gate, _connector
from test_b65_clients import FakeNet

from app.ai import helpassist, tasks
from app.ai.clients import provider_clients
from app.ai.contracts import Connector
from app.ai.gateway import Gateway, tokens_used
from app.ai.models import AiCallLog, AiConversation, AiMessage, AiReviewRow, AiTaskStart
from app.ai.prompting import Harness
from app.core import help as helptopics
from app.core.access import DbRoleTable
from app.core.models import ChangeLog, HelpTopic, HelpTopicRefused

QUESTION = "SAMPLE question: how do I accept an AI row?"
ANSWER = {
    "answer": "SAMPLE answer: press Accept on each row in the Review panel.",
    "topics": ["ai-review-panel", "SAMPLE-not-a-topic", "ai-review-panel"],
    "covered": True,
    "missing_inputs": [],
}
NOT_COVERED = {"answer": "SAMPLE guess", "topics": [], "covered": False, "missing_inputs": []}
FIXTURES = {
    "question": "SAMPLE question",
    "page": "bid_ai",
    "help_text": [{"key": "SAMPLE-topic", "title": "SAMPLE", "body": "SAMPLE body"}],
}


@dataclass
class Help:
    net: FakeNet
    conn: Connector
    gate: Gate


@pytest.fixture
def ai(team: Team) -> Iterator[Help]:
    """CHAT-02 on a fake transport. The connector has no CUI/ITAR mark and the gate holds
    no data-approval record: the Help assistant needs neither (10.6a)."""
    conn = _connector().as_connector()
    box = Help(FakeNet(content=json.dumps(ANSWER)), conn, Gate(frozenset(), "", conn, False))
    helptopics.seed_help()

    def factory() -> Gateway:
        return Gateway(
            clients=provider_clients(box.net),
            templates={helpassist.TEMPLATE.template_id: helpassist.TEMPLATE},
            authority=DbRoleTable(),
            timeout_s=30,
            gate=box.gate,
        )

    tasks.set_gateway_factory(factory)
    yield box
    tasks.set_gateway_factory(None)


def test_b82a_help_template_passes_the_harness() -> None:
    """10.2a Testing: the CHAT-02 template fills from SAMPLE fixtures with every rule."""
    rules = ("Answer only from the Help and glossary text given; never from other knowledge.",)
    assert Harness().check(helpassist.TEMPLATE, FIXTURES, rules) == []
    assert (helpassist.CHAT_02.task_id, helpassist.CHAT_02.needs_bid) == ("CHAT-02", False)
    assert helpassist.CHAT_02.max_category is None


@pytest.mark.django_db
def test_at_ai7_help_assistant(team: Team, ai: Help) -> None:
    """AT-AI7: CHAT-02 sends only the question, the page name and the Help text; it works
    with any enabled connector and needs no data-approval record; each answer names its Help
    topics; nothing is stored but the hashed call log."""
    bid = _bid(team, "SAMPLE-B82A-AI7")  # a bid exists, and has no data-approval record
    assert not ai.conn.cui_itar_mark and ai.gate.record(bid) is None

    # 10.6 3: no tick, no call.
    with pytest.raises(helpassist.HelpRefused, match="no CUI, classified or export-controlled"):
        helpassist.ask(team.estimator, "bid_ai", QUESTION, ticked=False)
    assert ai.net.sent == [] and AiCallLog.objects.count() == 0

    reply = helpassist.ask(team.estimator, "bid_ai", QUESTION, ticked=True)
    assert reply.covered and reply.answer == ANSWER["answer"]
    assert [t.key for t in reply.topics] == ["ai-review-panel"]  # unknown keys dropped

    # Only the question, the page name and the Help text were sent; no bid data.
    body = json.dumps(ai.net.sent[0].body)
    assert QUESTION in body and "bid_ai" in body
    for t in helptopics.current():
        assert json.dumps(t.body)[1:-1] in body
    for value in (bid.bid_no, bid.name, str(bid.bid_id), bid.location, bid.owner_agency):
        assert not value or value not in body

    # Not covered: the answer says so and names no topic.
    ai.net.content = json.dumps(NOT_COVERED)
    missed = helpassist.ask(team.estimator, "home", "SAMPLE off-topic question", ticked=True)
    assert (missed.answer, missed.topics, missed.covered) == (helpassist.NOT_COVERED, [], False)

    # Logged as CHAT-02 with hashes only, no bid; it counts toward the budgets (10.5).
    logs = list(AiCallLog.objects.order_by("pk"))
    assert [(log.task_id, log.bid_id) for log in logs] == [("CHAT-02", None)] * 2
    for log in logs:
        assert log.output == "" and log.start is not None
        assert set(log.input_hashes) == {"question", "page", "help_text"}
        stored = json.dumps([log.input_hashes, log.request_hash, log.output, log.response_id])
        assert "SAMPLE question" not in stored and "SAMPLE answer" not in stored
    now = timezone.now()
    used = tokens_used(now - timedelta(hours=1), now + timedelta(hours=1))
    assert used > 0
    assert used == tokens_used(
        now - timedelta(hours=1), now + timedelta(hours=1), connector_id=ai.conn.connector_id
    )

    # Nothing kept as a conversation; no review rows; the change log holds no text.
    assert AiConversation.objects.count() == 0 and AiMessage.objects.count() == 0
    assert AiReviewRow.objects.count() == 0
    assert AiTaskStart.objects.filter(task_id="CHAT-02", bid=None).count() == 2
    texts = json.dumps(list(ChangeLog.objects.values_list("old", "new")))
    assert "SAMPLE question" not in texts and "SAMPLE answer" not in texts


@pytest.mark.django_db
def test_b82a_help_pages(team: Team, ai: Help) -> None:
    """11.2a: the Help link opens the help for that page; the assistant's answer links the
    topics it used; a topic page shows the newest version."""
    client = _client(team.estimator, team.estimator_secret)
    page = client.get(reverse("help") + "?page=bid_ai").content.decode()
    assert 'id="topic-ai-review-panel"' in page and 'name="tick"' in page
    assert 'id="term-term-unknown"' in page  # the glossary
    refused = client.post(reverse("help"), {"page": "bid_ai", "question": QUESTION})
    assert refused.status_code == 400 and b"Tick to confirm" in refused.content
    answered = client.post(
        reverse("help"), {"page": "bid_ai", "question": QUESTION, "tick": "on"}
    ).content.decode()
    link = reverse("help_topic", kwargs={"key": "ai-review-panel"})
    assert str(ANSWER["answer"]) in answered and f'href="{link}"' in answered
    assert client.get(link).status_code == 200
    assert client.get(reverse("help_topic", kwargs={"key": "no-such"})).status_code == 404
    assert client.get(reverse("home")).content.count(b'id="help-link"') == 1


@pytest.mark.django_db
def test_b82a_help_without_a_connector(team: Team) -> None:
    """10.6a: with no enabled connector, Help works without the assistant."""
    helptopics.seed_help()
    with pytest.raises(helpassist.HelpRefused, match="No AI connector is enabled"):
        helpassist.ask(team.estimator, "home", QUESTION, ticked=True)
    page = _client(team.estimator, team.estimator_secret).get(reverse("help") + "?page=home")
    text = page.content.decode()
    assert page.status_code == 200 and 'id="no-assistant"' in text
    assert 'id="topic-my-bids"' in text and 'name="question"' not in text


@pytest.mark.django_db
def test_b82a_help_topics_seed_and_publish(team: Team) -> None:
    """6.3 help_topic: shipped once; Administrators publish new versions; never edited."""
    shipped = len(helptopics.shipped())
    assert helptopics.seed_help() == shipped and helptopics.seed_help() == 0
    assert len(helptopics.glossary()) >= 1 and helptopics.for_page("home")
    with pytest.raises(helptopics.HelpRefused, match="Only Administrators"):
        helptopics.publish(
            team.estimator, "my-bids", page="home", title="SAMPLE", body="SAMPLE", glossary=False
        )
    new = helptopics.publish(
        team.admin, "my-bids", page="home", title="SAMPLE My Bids", body="SAMPLE", glossary=False
    )
    assert new.version == 2 and new.published_by == str(team.admin.pk)
    assert [t.title for t in helptopics.for_page("home")] == ["SAMPLE My Bids"]
    assert len(helptopics.current()) == shipped
    old = HelpTopic.objects.get(key="my-bids", version=1)
    old.title = "SAMPLE edit"
    with pytest.raises(HelpTopicRefused):
        old.save()
    with pytest.raises(HelpTopicRefused):
        old.delete()
