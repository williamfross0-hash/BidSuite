"""B69b2: the AI evaluation kit command manage.py ai_eval (design 10.7; AT-T23). SAMPLE data
only: the ten synthetic SAMPLE drawings of B69b1 and a fake AI client that answers from their
keys; no real drawing, bid or AI service.

Done when: AT-T23 passes (with a fake client, a run on the SAMPLE drawings writes a graded
report; the command refuses to run for a User and never opens a non-SAMPLE bid).
"""

import io
import json
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path

import pytest
from django.conf import settings
from django.core.management import CommandError, call_command
from test_b18a_steps import Team, _bid
from test_b27a_gateway import Gate, _connector
from test_b34_takeoff import team  # noqa: F401
from test_b69b1_evalkit import SCALE, _tko01, _tko02, _tko03, _tko04

from app.ai import chat, tasks, tkocount, tkotasks
from app.ai.contracts import Connector, ProviderResult, Service, Usage
from app.ai.evaldrawings import SAMPLES, Sample
from app.ai.gateway import Gateway
from app.ai.models import AiCallLog, AiReviewRow, AiTaskStart, EvaluationBid
from app.ai.transport import ProviderError
from app.core.access import DbRoleTable
from app.core.models import BidFile
from app.estimating.models import Bid
from app.takeoff.models import Sheet

CHAT = ["Raise an RFI.", "No.", "No, use written dimensions.", "Not as new work."]
FULL = {"Title-block fields": 50, "Legend tags": 14, "Notes and keynotes": 9, "Schedules": 1,
        "Counts": 14, "Marks within 1/2 inch": 85, "Easy-to-miss items": 6,
        "Ask AI answers": 4}  # fmt: skip


def _answers(chosen: tuple[Sample, ...], tko04: bool = True, ask: bool = True) -> list[str]:
    """The right answer for every call, in the order the kit makes them."""
    out: list[str] = []
    for s in chosen:
        out.append(json.dumps({"sheets": [_tko01(s)]}))
        out.append(json.dumps(_tko02(s)))
        out += [json.dumps({"counts": [_tko03(y, list(y.new), dx=6)]}) for y in s.symbols]
        out += [json.dumps(_tko04(s))] if tko04 and s.easy else []
    out += [json.dumps({"answer": a}) for a in CHAT] if ask else []
    return out


@dataclass
class FakeClient:
    """Answers the queued texts in order (an Exception is raised); records each call."""

    answers: list[str | Exception] = field(default_factory=list)
    calls: list[tuple[str, int]] = field(default_factory=list)

    def complete(
        self, connector: Connector, system: str, user_text: str, images: list[bytes],
        schema_name: str, schema: dict[str, object], timeout_s: int,
    ) -> ProviderResult:  # fmt: skip
        self.calls.append((schema_name, len(images)))
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return ProviderResult(answer, Usage(100, 20), "sample-model", "resp-1")

    def chat(
        self, connector: Connector, system: str, messages: list[dict[str, str]], timeout_s: int
    ) -> ProviderResult:
        raise NotImplementedError


@pytest.fixture
def kit(team: Team) -> Iterator[FakeClient]:  # noqa: F811
    conn = _connector(image_input=True).as_connector()
    client = FakeClient()
    templates = {**tkotasks.TEMPLATES, chat.TEMPLATE.template_id: chat.TEMPLATE}
    tasks.set_gateway_factory(
        lambda: Gateway(
            clients={Service.OLLAMA: client},
            templates=templates,
            authority=DbRoleTable(),
            timeout_s=30,
            gate=Gate(frozenset(), str(team.compliance.pk), conn, True),
            post_processors={"TKO-03": tkocount.recount},
        )  # fmt: skip
    )
    yield client
    tasks.set_gateway_factory(None)


def _eval(*args: str, user: str) -> str:
    out = io.StringIO()
    call_command("ai_eval", "--connector", "SAMPLE connector", "--user", user, *args, stdout=out)
    return out.getvalue()


def _stored(row: BidFile) -> bytes:
    return (Path(settings.BIDSUITE_FILES_ROOT) / row.path).read_bytes()


def _reports(bid: Bid) -> dict[str, BidFile]:
    rows = BidFile.objects.filter(bid_ref=str(bid.bid_id), name__startswith="SAMPLE_AI_Eval")
    return {r.name.rsplit(".", 1)[1]: r for r in rows}


@pytest.mark.django_db
def test_at_t23_evaluation_kit(team: Team, kit: FakeClient) -> None:  # noqa: F811
    """AT-T23: a User is refused; an Administrator's run on the SAMPLE drawings writes a
    graded Markdown and JSON report to the evaluation bid's Documents; every call goes
    through the gateway inside a recorded start, nothing enters the Review panel, and no
    other bid is opened."""
    other = _bid(team, "SAMPLE-B69B2-LIVE")
    with pytest.raises(CommandError, match="Only an active Administrator"):
        _eval(user=team.estimator.username)
    assert not EvaluationBid.objects.exists() and not AiTaskStart.objects.exists()

    kit.answers = list(_answers(SAMPLES))
    out = _eval(user=team.admin.username)
    bid = EvaluationBid.objects.get().bid
    assert bid.bid_no == "SAMPLE-AI-EVAL" and kit.answers == []
    assert len(kit.calls) == 42 and "42 calls, 0 failed" in out  # 10.7 "about 43"
    assert all(n == 1 for name, n in kit.calls if name != "ChatAnswer")  # one page image each
    assert Sheet.objects.filter(bid=bid).count() == 10

    starts = AiTaskStart.objects.all()
    assert {s.bid_id for s in starts} == {bid.bid_id} and starts.count() == 42
    logs = AiCallLog.objects.all()
    assert logs.count() == 42 and all(c.start_id is not None for c in logs)
    assert not logs.filter(bid=other).exists() and not AiReviewRow.objects.exists()
    assert not BidFile.objects.filter(bid_ref=str(other.bid_id)).exists()

    files = _reports(bid)
    data = json.loads(_stored(files["json"]))
    assert {g: v["graded"] for g, v in data["summary"].items()} == FULL
    assert all(v["correct"] == v["graded"] for v in data["summary"].values())
    assert data["calls"] == 42 and data["connector"] == "SAMPLE connector"
    text = _stored(files["md"]).decode()
    assert "# AI evaluation report (SAMPLE drawings)" in text and "| Counts | 14 | 14 |" in text


@pytest.mark.django_db
def test_b69b2_only_narrowing_failures_and_reuse(team: Team, kit: FakeClient) -> None:  # noqa: F811
    """--only, --no-tko04 and --no-chat narrow the run; a failed call is reported and its
    items graded wrong; a second run reuses the evaluation bid and its registered drawings."""
    chosen = tuple(s for s in SAMPLES if s.sample_id in ("S01", "S04"))
    kit.answers = [
        ProviderError("Ollama", 500, "SAMPLE error"),
        *_answers(chosen, False, False)[1:],
    ]
    out = _eval("--only", "s01,S04", "--no-tko04", "--no-chat", user=team.admin.username)
    assert len(kit.calls) == 2 + 1 + 2 + 2 and kit.answers == []
    assert "Title-block fields: 5/10" in out and "Easy-to-miss" not in out and "Ask AI" not in out
    bid = EvaluationBid.objects.get().bid
    data = json.loads(_stored(_reports(bid)["json"]))
    assert data["narrowed"] == ["--only S01,S04", "--no-tko04", "--no-chat"]
    assert [f["task"] for f in data["failures"]] == ["TKO-01"]

    kit.answers = list[str | Exception](_answers(chosen[:1], False, False))
    _eval("--only", "S01", "--no-tko04", "--no-chat", user=team.admin.username)
    assert EvaluationBid.objects.count() == 1 and Sheet.objects.filter(bid=bid).count() == 2
    drawings = BidFile.objects.filter(bid_ref=str(bid.bid_id), name__endswith=".pdf")
    assert drawings.count() == 2 and not drawings.filter(superseded=True).exists()

    with pytest.raises(CommandError, match="Unknown sample S11"):
        _eval("--only", "S11", user=team.admin.username)


@pytest.mark.django_db
def test_b69b2_refusals_before_anything_is_created(team: Team, kit: FakeClient) -> None:  # noqa: F811
    """No gateway factory = "AI is not available" (the 5.5 gate is never bypassed); a bid
    numbered SAMPLE-AI-EVAL that the kit did not create is never opened."""
    _bid(team, "SAMPLE-AI-EVAL")
    with pytest.raises(CommandError, match="not created by the kit"):
        _eval(user=team.admin.username)
    assert not kit.calls and not AiTaskStart.objects.exists()
    assert (
        not EvaluationBid.objects.exists()
        and Bid.objects.filter(bid_no__contains="EVAL").count() == 1
    )

    tasks.set_gateway_factory(None)
    with pytest.raises(CommandError, match="AI is not available"):
        _eval(user=team.admin.username)
    assert not EvaluationBid.objects.exists() and not AiTaskStart.objects.exists()
    with pytest.raises(CommandError, match="No enabled AI connector"):
        call_command("ai_eval", "--connector", "SAMPLE none", "--user", team.admin.username)
    assert SCALE == tkotasks.IMAGE_SCALE
