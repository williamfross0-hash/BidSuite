"""B64b: AI task TKO-04 Easy-to-miss scan (design 8.4a.3 rule 5, 10.2a; AT-T10). SAMPLE data
only: a synthetic drawing, a fake AI service; no real drawing, bid or model.

Done when: AT-T10 passes (test_at_t10_ai_is_proposal_only: a TKO-04 proposal never changes an
answer until the estimator accepts it; accepting it as "Taken off" creates a takeoff line with
a new Item ID) and the TKO-04 template passes the harness (test_b64b_template_passes_the_harness).
"""

import json
from collections.abc import Iterator

import pytest
from django.urls import reverse
from test_b17b_wizard import _client
from test_b18a_steps import Team
from test_b27a_gateway import Gate, _connector
from test_b34_takeoff import team  # noqa: F401
from test_b38a_workbook import _bid
from test_b41a_tko import _cite, _rows
from test_b65_clients import FakeNet

from app.ai import tasks, tkoscan, tkotasks, tkotemplates
from app.ai.clients import provider_clients
from app.ai.contracts import Connector
from app.ai.gateway import Gateway
from app.ai.models import AiReviewRow, Decision
from app.ai.prompting import Harness
from app.core.access import DbRoleTable
from app.estimating.models import Bid, Rfi
from app.rules.contracts import Marker
from app.rules.tracked import Tracked
from app.takeoff import checklist
from app.takeoff.models import DetailLine, EasyAnswer, EasyDismissal, LineEntry, Sheet


def _gateway(people: Team, net: FakeNet, conn: Connector) -> Gateway:
    return Gateway(
        clients=provider_clients(net),
        templates=dict(tkotasks.TEMPLATES),
        authority=DbRoleTable(),
        timeout_s=30,
        gate=Gate(frozenset(), str(people.compliance.pk), conn, True),
    )


@pytest.fixture
def ai(team: Team) -> Iterator[FakeNet]:  # noqa: F811
    conn, net = _connector(image_input=True).as_connector(), FakeNet()
    tasks.set_gateway_factory(lambda: _gateway(team, net, conn))
    yield net
    tasks.set_gateway_factory(None)


def _candidates(sheet: Sheet) -> list[dict[str, object]]:
    """Three SAMPLE candidates: a sleeve count, a test question (RFI), an accessory."""
    cite = _cite(sheet)
    return [
        {"package": "MECH", "code": "EM-02", "description": "SAMPLE PIPE SLEEVE AT RATED WALL",
         "method": "Counted", "unit": "EA", "quantity": {"value": "3", "marker": "Not verified"},
         "citations": cite},
        {"package": "MECH", "code": "EM-08", "description": "SAMPLE PRESSURE TEST NOTE",
         "quantity": {"value": None, "marker": "Unknown"}, "citations": cite,
         "rfi": {"rfi_id": "RFI-SAMPLE-T04", "question": "SAMPLE test pressure for PG?"}},
        {"package": "MECH", "code": "EM-06", "description": "SAMPLE HANGER NOTE",
         "method": "Counted", "unit": "EA", "quantity": {"value": None, "marker": "Unknown"},
         "citations": cite},
    ]  # fmt: skip


def _scan(bid: Bid, run: DetailLine, net: FakeNet, people: Team) -> list[AiReviewRow]:
    assert run.sheet is not None
    net.content = json.dumps({"candidates": _candidates(run.sheet)})
    tkoscan.start_scan(bid, "MECH", people.estimator)
    return _rows("TKO-04")


def _answers(bid: Bid) -> list[tuple[str, str, str]]:
    rows = EasyAnswer.objects.filter(bid=bid).order_by("category_id")
    return [(a.category_id, a.answer, a.ai_proposal_id) for a in rows]


def test_b64b_template_passes_the_harness() -> None:
    """10.2a "Testing": TKO-04 fills from SAMPLE fixtures with every slot and rule."""
    four = tkotemplates.TKO_04
    fixtures: dict[str, object] = {
        "bid": {"bid_no": "SAMPLE-1"},
        "scaling": [{"sheet_id": 1, "check": {"result": "Pass"}}],
        "specs": {"value": None, "marker": "Unknown"},
        "addenda": {"register": []},
        "intake": {"answers": {"Scope": "SAMPLE mechanical"}},
        "rfis": [],
        "package": {"prefix": "MECH", "scope": "SAMPLE mechanical piping"},
        "categories": [{"code": "EM-01", "label": "Blocking", "hint": "SAMPLE"}],
        "sheets": [{"sheet_id": 1}],
        "notes": [{"kind": "Keynote", "tag": "4", "description": "SAMPLE SLEEVE"}],
        "lines": [{"item_id": "MECH-0001"}],
        "answers": [],
    }
    assert Harness().check(four, fixtures, four.task_rules) == []
    assert (four.template_id, four.version) == ("TPL-TKO-04", "1.0")
    assert any("Never give a checklist answer" in rule for rule in four.task_rules)
    assert "TKO-04" in tasks.TASKS and "TKO-04" in tasks.WRITERS
    assert tasks.TASKS["TKO-04"].task.needs_images


@pytest.mark.django_db
def test_at_t10_ai_is_proposal_only(team: Team, ai: FakeNet) -> None:  # noqa: F811
    """AT-T10: the scan lands as Not verified rows and changes no answer; accepting the
    sleeve candidate as Taken off makes a new takeoff line with a new Item ID and links it."""
    bid, run, hidden = _bid(team)
    checklist.answer(bid, "MECH", "EM-02", "NotShown", by=team.estimator,
                     sheets_reviewed="SAMPLE M-101")  # fmt: skip
    before_answers, before_ids = _answers(bid), set(
        DetailLine.objects.filter(bid=bid).values_list("item_id", flat=True))  # fmt: skip
    rows = _scan(bid, run, ai, team)

    text = json.dumps(ai.sent[-1].body, ensure_ascii=False)
    assert text.count('"type": "image_url"') == 1 and "Takeoff §3" in text
    assert "Easy-to-miss categories" in text and "Sleeves" in text and "EM-09" in text
    assert "SAMPLE process gas pipe" in text and run.item_id in text  # lines already taken off
    assert "Never give a checklist answer" in text
    assert [r.decision for r in rows] == [Decision.PENDING] * 3
    assert _answers(bid) == before_answers  # a proposal changes no answer
    assert set(DetailLine.objects.filter(bid=bid).values_list("item_id", flat=True)) == before_ids

    with pytest.raises(tasks.DecisionRefused, match="Taken off or RFI raised"):
        tasks.decide(rows[0], team.estimator, Decision.ACCEPTED)  # not through accept_scan
    rows[0].refresh_from_db()
    assert rows[0].decision == Decision.PENDING and _answers(bid) == before_answers

    tkoscan.accept_scan(rows[0], team.estimator, "TakenOff")
    new = DetailLine.objects.filter(bid=bid).exclude(item_id__in=before_ids).get()
    assert new.item_id.startswith("MECH-") and new.item_id not in before_ids
    quantity: Tracked = getattr(new, "raw_quantity")  # noqa: B009
    assert (str(quantity.value), quantity.marker) == ("3.0000", Marker.NOT_VERIFIED)
    assert (new.sheet_id, new.unit, new.method, new.confidence) == (
        run.sheet_id, "EA", "Counted", "Medium")  # fmt: skip
    assert LineEntry.objects.get(line=new).way == "Accepted AI proposal"
    answer = EasyAnswer.objects.get(bid=bid, package="MECH", category_id="EM-02")
    assert (answer.answer, answer.ai_proposal_id) == ("TakenOff", f"ai_review_row:{rows[0].pk}")
    assert list(answer.items.values_list("item_id", flat=True)) == [new.item_id]
    assert answer.checked_by == team.estimator
    assert hidden.item_id in before_ids


@pytest.mark.django_db
def test_b64b_rfi_and_dismissal(team: Team, ai: FakeNet) -> None:  # noqa: F811
    """Accept as an RFI: the T8 RFI (origin Takeoff) and the answer RFI raised. Dismiss: the
    reason is kept and no answer changes; an Unknown quantity cannot become a line."""
    bid, run, _hidden = _bid(team)
    test_row, hanger = _scan(bid, run, ai, team)[1:]

    with pytest.raises(tasks.DecisionRefused, match="Unknown quantity needs a linked RFI"):
        tkoscan.accept_scan(hanger, team.estimator, "TakenOff")
    tkoscan.accept_scan(test_row, team.estimator, "RFIRaised")
    rfi = Rfi.objects.get(bid=bid, rfi_id="RFI-SAMPLE-T04")
    assert rfi.origin == "Takeoff"
    assert _answers(bid) == [("EM-08", "RFIRaised", f"ai_review_row:{test_row.pk}")]
    assert EasyAnswer.objects.get(bid=bid, category_id="EM-08").rfi_id == rfi.rfi_id

    hanger.refresh_from_db()
    with pytest.raises(tasks.DecisionRefused, match="give a reason"):
        tkoscan.accept_scan(hanger, team.estimator, tkoscan.DISMISS, " ")
    hanger.refresh_from_db()
    assert hanger.decision == Decision.PENDING
    tkoscan.accept_scan(hanger, team.estimator, tkoscan.DISMISS, "SAMPLE hangers in ASM-PIPE")
    hanger.refresh_from_db()
    assert hanger.decision == Decision.REJECTED
    gone = EasyDismissal.objects.get(bid=bid)
    assert (gone.package, gone.category_id, gone.reason, gone.ai_proposal_id) == (
        "MECH", "EM-06", "SAMPLE hangers in ASM-PIPE", f"ai_review_row:{hanger.pk}")  # fmt: skip
    assert [a[0] for a in _answers(bid)] == ["EM-08"]  # the dismissal answered nothing


@pytest.mark.django_db
def test_b64b_scan_needs_a_package_with_sheets(team: Team, ai: FakeNet) -> None:  # noqa: F811
    bid, _run, _hidden = _bid(team)
    with pytest.raises(tasks.StartRefused, match="Choose a quote package"):
        tkoscan.start_scan(bid, "", team.estimator)
    with pytest.raises(tasks.StartRefused, match="Choose a quote package"):
        tkoscan.start_scan(bid, "ELEC", team.estimator)
    assert not ai.sent


@pytest.mark.django_db
def test_b64b_ai_page_scan_and_accept(team: Team, ai: FakeNet) -> None:  # noqa: F811
    """The AI page runs TKO-04 for the chosen package and accepts a row as Taken off."""
    bid, run, _hidden = _bid(team)
    assert run.sheet is not None
    ai.content = json.dumps({"candidates": _candidates(run.sheet)[:1]})
    client = _client(team.estimator, team.estimator_secret)
    url = reverse("bid_ai", args=[bid.bid_id])
    page = client.get(url).content.decode()
    assert "Scan a package for easy-to-miss items" in page and 'name="package"' in page
    response = client.post(url, {"action": "run", "task": "TKO-04", "package": "MECH"})
    assert response.status_code == 302
    (row,) = _rows("TKO-04")
    page = client.get(url).content.decode()
    assert 'name="accept_as"' in page and "Reason to dismiss" in page
    response = client.post(url, {"action": "accept", "row": row.pk, "accept_as": "TakenOff"})
    assert response.status_code == 302
    answer = EasyAnswer.objects.get(bid=bid, category_id="EM-02")
    assert answer.answer == "TakenOff" and answer.items.count() == 1
