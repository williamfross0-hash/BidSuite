"""B79c: AI task EST-23 Supplier message draft (design 7.8, 7.9c, 5.5, 5.6, 10.2a, 10.4).
SAMPLE bids, suppliers, packages and addresses only; a fake provider answers (no real AI
service) and email goes to Django's locmem outbox.

Done when: the offer on the Supplier messages tab, the template passing the harness, a fake
provider's answer used in the compose form with its call ID and then sent by the estimator
(drafted by AI Yes on Sent messages and in the B8 messages.csv), the 5.6 request check
refusing another supplier's name, and AI disabled without a connector or data approval.
"""

import csv
import html
import io
import json
import zipfile
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from django.core import mail
from pydantic import ValidationError
from test_b17b_wizard import _client
from test_b18a_steps import Team
from test_b18a_steps import team as team  # noqa: PLC0414
from test_b27a_gateway import Gate, _connector
from test_b65_clients import FakeNet
from test_b79a_supplier_messages import PACKAGE, _setup, _smtp_on

from app.ai import messagetask, tasks
from app.ai.clients import provider_clients
from app.ai.contracts import Connector
from app.ai.gateway import Gateway
from app.ai.models import AiCallLog, AiConnector, AiOffer, AiReviewRow
from app.ai.prompting import Harness
from app.ai.schemas.estimating import MessageDraftOut, MessageDraftRow
from app.core.access import DbRoleTable
from app.estimating import recordpack
from app.estimating.models import Bid, BidCategory, BidMessage, TradePackage
from app.estimating.release import latest_version
from app.rules.categories import RESTRICTED, InformationCategory
from app.rules.datagate import BlockReason

pytestmark = pytest.mark.django_db

OPEN = frozenset(InformationCategory) - RESTRICTED  # every category but CUI / Export-controlled
SCOPE = "SAMPLE: furnish and install rooftop units RTU-1 to RTU-3"
ANSWER = {
    "drafts": [{"subject": "SAMPLE: Invitation to bid, package SAMPLE 23 HVAC",
                "body": "SAMPLE: Please quote the rooftop units by [to be confirmed]."}],
    "missing_inputs": [],
}  # fmt: skip


@pytest.fixture(autouse=True)
def files(settings: Any, tmp_path: Path) -> Path:
    settings.BIDSUITE_FILES_ROOT = str(tmp_path)
    return tmp_path


def _gateway(team: Team, net: FakeNet, conn: Connector, approved: bool = True) -> Gateway:
    return Gateway(
        clients=provider_clients(net),
        templates=dict(messagetask.TEMPLATES),
        authority=DbRoleTable(),
        timeout_s=30,
        gate=Gate(OPEN, str(team.compliance.pk), conn, approved),
    )


@pytest.fixture
def ai(team: Team) -> Iterator[FakeNet]:
    conn, net = _connector().as_connector(), FakeNet(content=json.dumps(ANSWER))
    tasks.set_gateway_factory(lambda: _gateway(team, net, conn))
    yield net
    tasks.set_gateway_factory(None)


def _url(bid: Bid) -> str:
    return f"/bids/{bid.bid_id}/supplier-messages/?package={PACKAGE.replace(' ', '+')}"


def _package(bid: Bid, team: Team, scope: str = SCOPE) -> None:
    version = latest_version(bid)
    assert version is not None
    TradePackage.objects.create(
        bid=bid, version=version, package_id="P-23", title=PACKAGE, scope_description=scope,
        inclusions_to_confirm="SAMPLE: curbs", exclusions_to_confirm="SAMPLE: roofing",
        created_by=team.estimator,
    )  # fmt: skip


def _press(client: Any, bid: Bid, invitation: str = "INV-002", kind: str = "Invitation") -> Any:
    return client.post(_url(bid), {"invitation": invitation, "kind": kind, "action": "aidraft"})


def test_b79c_template_passes_the_harness() -> None:
    """10.2a "Testing": the template fills from SAMPLE fixtures with every rule present; the
    answer is one draft (subject and text) with no recipient, status, schedule or price."""
    values = {
        "bid": {"bid_no": "SAMPLE-1"}, "kind": "Invitation",
        "invitation": {"invitation_id": "INV-1", "supplier": "SAMPLE Supply"},
        "package": {"title": "SAMPLE", "scope": "SAMPLE"}, "due_date": None,
        "contact": {"name": "SAMPLE Estimator"},
    }  # fmt: skip
    template = messagetask.EST_23
    assert Harness().check(template, values, template.task_rules) == []
    assert template.gate_slots == frozenset({"kind", "invitation"})
    assert tasks.TASKS["EST-23"].acceptors == ("Estimator",)
    assert set(MessageDraftRow.model_fields) == {"subject", "body"}
    MessageDraftOut.model_validate(ANSWER)
    two: dict[str, Any] = {"drafts": ANSWER["drafts"] * 2}
    bad: dict[str, Any]
    for bad in (two, {"drafts": []}, {"drafts": [{"subject": "S", "body": "B", "to": "x"}]},
                {"drafts": [{"subject": " ", "body": "B"}]}):  # fmt: skip
        with pytest.raises(ValidationError):
            MessageDraftOut.model_validate(bad)


def test_b79c_draft_used_and_sent(team: Team, ai: FakeNet) -> None:
    """7.8 / 7.9c: the tab offers EST-23 per invitation; the press runs the task through the
    gateway for that one supplier; using the draft only fills the form; the estimator sends
    it and it is kept as drafted by AI with its call ID (Sent messages, B8 messages.csv)."""
    bid, _alpha, _bravo = _setup(team, "SAMPLE-B79C-SEND")
    _package(bid, team)
    _smtp_on()
    client = _client(team.estimator, team.estimator_secret)
    page = client.get(_url(bid)).content.decode()
    assert page.count('value="aidraft" class="secondary">Draft with AI') == 2  # one per invitation
    assert ai.sent == [] and not AiOffer.objects.filter(task_id="EST-23")  # the tab calls nothing

    pressed = _press(client, bid)
    text = html.unescape(pressed.content.decode())
    assert pressed.status_code == 200 and "AI draft, Not verified" in text
    assert "SAMPLE: Please quote the rooftop units" in text
    request = json.dumps(ai.sent[-1].body)
    assert "SAMPLE Bravo Supply" in request and "RTU-1 to RTU-3" in request
    assert "SAMPLE: roofing" in request and "Invitation" in request
    for other in ("SAMPLE Alpha Supply", "SAMPLE-AQ-17", "12345.67"):
        assert other not in request
    (offer,) = AiOffer.objects.filter(bid=bid, task_id="EST-23")
    assert offer.source == f"supplier-message:{bid.bid_id}:1:Invitation:INV-002"
    (log,) = AiCallLog.objects.filter(task_id="EST-23")
    assert log.template_id == "TPL-EST-23" and log.bid_id == bid.bid_id
    assert BidMessage.objects.count() == 0 and mail.outbox == []

    (row,) = AiReviewRow.objects.filter(bid=bid, task_id="EST-23")
    outsider = _client(team.outsider, team.outsider_secret)
    refused = outsider.post(_url(bid), {"invitation": "INV-002", "action": "aidecide",
                                       "row": row.pk, "decision": "accept"})  # fmt: skip
    assert refused.status_code == 403
    used = client.post(_url(bid), {"invitation": "INV-002", "action": "aidecide",
                                   "row": row.pk, "decision": "accept"})  # fmt: skip
    form = html.unescape(used.content.decode())
    assert used.status_code == 200 and f'name="ai_row" value="{row.pk}"' in form
    assert 'value="SAMPLE: Invitation to bid, package SAMPLE 23 HVAC"' in form
    assert "Drafted by AI" in form and BidMessage.objects.count() == 0

    wrong = client.post(_url(bid), {"invitation": "INV-001", "kind": "Invitation",
                                    "to": "bids@alpha.example.test", "subject": "SAMPLE",
                                    "body": "SAMPLE text", "ai_row": row.pk})  # fmt: skip
    assert wrong.status_code == 400 and "not an accepted draft for this invitation" in (
        html.unescape(wrong.content.decode())
    )
    sent = client.post(_url(bid), {"invitation": "INV-002", "kind": "Invitation",
                                   "to": "bids@bravo.example.test",
                                   "subject": ANSWER["drafts"][0]["subject"],
                                   "body": "SAMPLE: Please quote the rooftop units by 2027-02-01.",
                                   "ai_row": row.pk})  # fmt: skip
    assert sent.status_code == 200 and len(mail.outbox) == 1
    (message,) = BidMessage.objects.filter(bid=bid)
    assert message.drafted_by_ai and message.ai_call_id == str(log.pk)
    after = client.get(_url(bid)).content.decode()
    assert f'name="ai_row" value="{row.pk}"' not in after  # used once: the form is empty again

    listed = client.get(f"/bids/{bid.bid_id}/sent-messages/").content.decode()
    assert str(log.pk) in listed
    _run, handle, _name = recordpack.run_pack(team.estimator, bid)
    with handle:
        archive = zipfile.ZipFile(io.BytesIO(handle.read()))
    (kept,) = csv.DictReader(io.StringIO(archive.read(recordpack.MESSAGES_NAME).decode()))
    assert kept["Drafted by AI (EST-23)"] == "Yes" and kept["AI call ID"] == str(log.pk)


def test_b79c_request_for_one_supplier_names_no_other(team: Team, ai: FakeNet) -> None:
    """5.6 / 5.5: a request for one supplier holding another supplier's name is refused
    before the call; a draft naming another supplier cannot be used."""
    bid, _alpha, _bravo = _setup(team, "SAMPLE-B79C-56")
    _package(bid, team, scope="SAMPLE: match the SAMPLE Alpha Supply quote SAMPLE-AQ-17")
    client = _client(team.estimator, team.estimator_secret)
    refused = _press(client, bid)
    text = html.unescape(refused.content.decode())
    assert refused.status_code == 400 and "refused (5.6)" in text
    assert "another supplier's name" in text and "another supplier's quote number" in text
    assert ai.sent == [] and not AiOffer.objects.filter(task_id="EST-23")
    assert AiCallLog.objects.count() == 0

    own = _press(client, bid, "INV-001")  # Alpha's own name and quote go to Alpha only
    assert own.status_code == 200 and len(ai.sent) == 1

    ai.content = json.dumps({"drafts": [{"subject": "SAMPLE", "body": "SAMPLE Alpha Supply "
                                         "quoted lower"}]})  # fmt: skip
    TradePackage.objects.filter(bid=bid).update(scope_description=SCOPE)
    assert _press(client, bid).status_code == 200
    row = AiReviewRow.objects.filter(bid=bid, task_id="EST-23").latest("pk")
    use = client.post(_url(bid), {"invitation": "INV-002", "action": "aidecide",
                                  "row": row.pk, "decision": "accept"})  # fmt: skip
    assert use.status_code == 400 and "refused (5.6): the draft holds" in (
        html.unescape(use.content.decode())
    )
    reject = client.post(_url(bid), {"invitation": "INV-002", "action": "aidecide",
                                     "row": row.pk, "decision": "reject"})  # fmt: skip
    assert reject.status_code == 200 and "AI draft rejected" in reject.content.decode()


def test_b79c_ai_disabled_with_the_reason(team: Team) -> None:
    """No gateway, no connector, no data approval, or a CUI bid without a CUI/ITAR connector:
    the button is disabled with the reason in words, and pressing it anyway is refused;
    manual writing still works. (Every member of the bid team counts as its estimator,
    B18a; an outsider cannot open the tab.)"""
    bid, _alpha, _bravo = _setup(team, "SAMPLE-B79C-OFF")
    client = _client(team.estimator, team.estimator_secret)

    def shown(reason: str) -> None:
        page = html.unescape(client.get(_url(bid)).content.decode())
        assert 'value="aidraft" class="secondary" disabled>Draft with AI' in page
        assert reason in page
        pressed = _press(client, bid)
        assert pressed.status_code in (400, 403) and reason in html.unescape(
            pressed.content.decode()
        )

    shown(tasks.NOT_AVAILABLE)
    conn, net = _connector().as_connector(), FakeNet(content=json.dumps(ANSWER))
    try:
        tasks.set_gateway_factory(lambda: _gateway(team, net, conn, approved=False))
        shown(BlockReason.NO_DATA_APPROVAL.value)
        tasks.set_gateway_factory(lambda: _gateway(team, net, conn))
        BidCategory.objects.create(bid=bid, category="CUI", created_by=team.estimator)
        shown(BlockReason.CONNECTOR_UNMARKED.value)
        AiConnector.objects.update(enabled=False, is_default=False)
        shown("No enabled AI connector")
        assert net.sent == [] and AiCallLog.objects.count() == 0
    finally:
        tasks.set_gateway_factory(None)
    assert 'name="subject" value=""' in client.get(_url(bid)).content.decode()  # write it
