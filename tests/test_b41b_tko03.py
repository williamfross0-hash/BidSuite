"""B41b: AI task TKO-03 (count one legend symbol, template 1.1) and the package choice on AI
review (design 8.1 step 6, 8.4b "New work only", 10.2a worked example). SAMPLE data only:
synthetic drawings with known answers, a fake AI service; no real drawing, bid or model.

Done when: the fixture drawings' results match (test_b41b_fixture_drawings_results_match:
the count is the number of boxes, recomputed by the program; an accepted count becomes a
Count measurement with one mark per box and its takeoff line in the chosen package) and
AT-T17 passes (test_at_t17_package_choice).
"""

import json
from collections.abc import Iterator
from decimal import Decimal

import pypdfium2 as pdfium  # type: ignore[import-untyped]
import pytest
from django.urls import reverse
from test_b17b_wizard import _client
from test_b18a_steps import Team
from test_b27a_gateway import Gate, _connector
from test_b34_takeoff import team  # noqa: F401
from test_b35a_measure import _register
from test_b35b_viewer import _package
from test_b41a_tko import LEGEND_SHEET, PLAN_SHEET, _cite, _rows
from test_b65_clients import FakeNet

from app.ai import tasks, tkocount, tkotasks, tkotemplates
from app.ai.clients import provider_clients
from app.ai.contracts import Connector
from app.ai.gateway import Gateway
from app.ai.models import AiReviewRow, Decision
from app.ai.prompting import Harness
from app.ai.schemas.takeoff import CountBox, CountOut, SymbolCount
from app.core.access import DbRoleTable
from app.rules.contracts import Marker
from app.rules.tracked import Tracked
from app.takeoff import legends, schedule
from app.takeoff.lineedit import mark_superseded
from app.takeoff.models import DetailLine, Measurement, Sheet
from app.takeoff.register import _stored_path

BOXES = [{"x0": 100, "y0": 200, "x1": 120, "y1": 220},
         {"x0": 300, "y0": 200, "x1": 320, "y1": 220}]  # fmt: skip


def _gateway(people: Team, net: FakeNet, conn: Connector) -> Gateway:
    return Gateway(
        clients=provider_clients(net),
        templates=dict(tkotasks.TEMPLATES),
        authority=DbRoleTable(),
        timeout_s=30,
        gate=Gate(frozenset(), str(people.compliance.pk), conn, True),
        post_processors={"TKO-03": tkocount.recount},
    )


@pytest.fixture
def ai(team: Team) -> Iterator[FakeNet]:  # noqa: F811
    conn, net = _connector(image_input=True).as_connector(), FakeNet()
    tasks.set_gateway_factory(lambda: _gateway(team, net, conn))
    yield net
    tasks.set_gateway_factory(None)


def _plan(people: Team, *packages: str) -> Sheet:
    """A SAMPLE plan sheet whose legend row V1 was read (TKO-02 accepted), plus packages."""
    plan = _register(people, PLAN_SHEET, "SAMPLE_Plan.pdf")
    legends.add_row(plan, kind="Legend", tag="V1", description="SAMPLE BALL VALVE",
                    source="SAMPLE legend", by=people.estimator)  # fmt: skip
    for prefix in packages:
        _package(people, plan, prefix, f"SAMPLE {prefix} scope")
    return plan


def _count(sheet: Sheet, net: FakeNet, people: Team, count: int = 3) -> AiReviewRow:
    net.content = json.dumps({"counts": [
        {"tag": "V1", "description": "SAMPLE BALL VALVE", "count": count, "boxes": BOXES,
         "notes": "1 left out: marked (E)", "citations": _cite(sheet)},
    ]})  # fmt: skip
    tkocount.start_count(sheet, "V1", people.estimator)
    return _rows("TKO-03")[-1]


def _top(sheet: Sheet) -> Decimal:
    pdf = pdfium.PdfDocument(_stored_path(sheet.bid_file))
    try:
        return Decimal(str(pdf[sheet.page - 1].get_cropbox()[3]))
    finally:
        pdf.close()


def test_b41b_template_passes_the_harness() -> None:
    """10.2a "Testing": TKO-03 fills from SAMPLE fixtures with every rule; version 1.1."""
    three = tkotemplates.TKO_03
    fixtures: dict[str, object] = {
        "bid": {"bid_no": "SAMPLE-1"},
        "scaling": [{"sheet_id": 1, "check": {"result": "Pass"}}],
        "specs": {"value": None, "marker": "Unknown"},
        "addenda": {"register": []},
        "intake": {"answers": {"Scope": "SAMPLE mechanical"}},
        "rfis": [],
        "sheet": {"sheet_id": 1},
        "symbol": {"tag": "V1", "description": "SAMPLE BALL VALVE"},
        "legends": [{"tag": "V1"}],
        "image": {"width_px": 1191, "height_px": 1684, "origin": "top-left"},
    }
    assert Harness().check(three, fixtures, three.task_rules) == []
    assert three.version == "1.1"  # 10.2a: TKO-03 at template version 1.1
    assert any("new work only" in rule.lower() and "(E)" in rule for rule in three.task_rules)
    assert "TKO-03" in tasks.TASKS and "TKO-03" in tasks.WRITERS


def test_b41b_count_is_the_number_of_boxes() -> None:
    box = CountBox(x0=0, y0=0, x1=1, y1=1)
    out = CountOut(counts=[SymbolCount(tag="V1", count=7, boxes=[box, box])])
    row = tkocount.recount(out).counts[0]  # type: ignore[attr-defined]
    assert row.count == 2 and "model said 7" in row.notes


@pytest.mark.django_db
def test_b41b_fixture_drawings_results_match(team: Team, ai: FakeNet) -> None:  # noqa: F811
    """A SAMPLE plan sheet with legend row V1: TKO-03 sends the page, the symbol and the
    new-work-only rule; the fake model says 3 but draws 2 boxes, so the row proposes 2.
    Accepted in package MECH, it becomes one Count measurement (2 marks at the box centres,
    in PDF points) and its takeoff line, 2 EA. Nothing is written before."""
    plan = _plan(team, "MECH", "PLMB")
    row = _count(plan, ai, team)
    text = json.dumps(ai.sent[-1].body, ensure_ascii=False)
    assert text.count('"type": "image_url"') == 1 and "Takeoff §3" in text
    assert "Symbol to count" in text and "SAMPLE BALL VALVE" in text
    assert "Count new work only" in text and "top-left" in text
    assert (row.proposed["count"], len(row.proposed["boxes"])) == (2, 2)
    assert "model said 3" in row.proposed["notes"]
    assert not Measurement.objects.filter(bid=plan.bid).exists()  # nothing until accepted

    tkocount.accept_count(row, team.estimator, Decision.ACCEPTED, "MECH")
    m = Measurement.objects.get(bid=plan.bid)
    quantity: Tracked = getattr(m, "quantity")  # noqa: B009
    assert (m.tool, m.tag, m.package, m.sheet_id, quantity.value) == (
        "Count", "V1", "MECH", plan.pk, Decimal(2))  # fmt: skip
    top = _top(plan)
    expected = [[Decimal(55), top - 105], [Decimal(155), top - 105]]  # 144 px an inch
    assert [[Decimal(x), Decimal(y)] for x, y in m.geometry["marks"]] == expected
    line = DetailLine.objects.get(bid=plan.bid, item_id=m.item_id)
    raw: Tracked = getattr(line, "raw_quantity")  # noqa: B009
    assert (line.package, line.method, line.unit, raw.value, line.confidence) == (
        "MECH", "Counted", "EA", Decimal(2), "Medium")  # fmt: skip
    assert m.item_id.startswith("MECH-")


@pytest.mark.django_db
def test_at_t17_package_choice(team: Team, ai: FakeNet) -> None:  # noqa: F811
    """AT-T17: on a bid with two packages, accepting an AI count with no package chosen is
    refused; the AI page's package list starts blank. With one package it is chosen."""
    plan = _plan(team, "MECH", "PLMB")
    row = _count(plan, ai, team)
    with pytest.raises(tasks.DecisionRefused, match="Choose a package"):
        tkocount.accept_count(row, team.estimator, Decision.ACCEPTED)
    with pytest.raises(tasks.DecisionRefused, match="not a package"):
        tkocount.accept_count(row, team.estimator, Decision.ACCEPTED, "HVAC")
    row.refresh_from_db()
    assert row.decision == Decision.PENDING and not Measurement.objects.exists()

    client = _client(team.estimator, team.estimator_secret)
    url = reverse("bid_ai", args=[plan.bid.bid_id])
    html = client.get(url).content.decode()
    assert '<option value="">- Choose a package -</option>' in html
    assert "selected>" not in html.split('name="package"')[1].split("</select>")[0]
    refused = client.post(url, {"action": "accept", "row": row.pk, "package": ""})
    assert refused.status_code == 400 and "Choose a package" in refused.content.decode()
    done = client.post(url, {"action": "accept", "row": row.pk, "package": "PLMB"})
    assert done.status_code == 302
    assert Measurement.objects.get(bid=plan.bid).package == "PLMB"


@pytest.mark.django_db
def test_b41b_one_package_and_refusals(team: Team, ai: FakeNet) -> None:  # noqa: F811
    """One package: the list starts on it and an accept with none chosen uses it. A tag not
    in the sheet's symbol list, and a row with no boxes, are refused; the viewer posts
    TKO-03 with the tag."""
    plan = _plan(team, "MECH")
    with pytest.raises(tasks.StartRefused, match="legend list"):
        tkocount.start_count(plan, "V9", team.estimator)
    client = _client(team.estimator, team.estimator_secret)
    viewer = client.get(reverse("takeoff_sheet_viewer", args=[plan.bid.bid_id, plan.pk]))
    assert 'value="TKO-03"' in viewer.content.decode()
    url = reverse("bid_ai", args=[plan.bid.bid_id])
    ai.content = json.dumps({"counts": [{"tag": "V1", "count": 0, "boxes": [],
                                         "citations": _cite(plan)}]})  # fmt: skip
    posted = client.post(url, {"action": "run", "task": "TKO-03", "sheet": plan.pk, "tag": "V1"})
    assert posted.status_code == 302
    empty = _rows("TKO-03")[-1]
    with pytest.raises(tasks.DecisionRefused, match="no boxes"):
        tkocount.accept_count(empty, team.estimator, Decision.ACCEPTED, "MECH")
    html = client.get(url).content.decode()
    assert 'value="MECH" selected' in html
    row = _count(plan, ai, team, count=2)
    tkocount.accept_count(row, team.estimator, Decision.ACCEPTED)
    assert Measurement.objects.get(bid=plan.bid).package == "MECH"


@pytest.mark.django_db
def test_b41b_legend_on_another_sheet(team: Team, ai: FakeNet) -> None:  # noqa: F811
    """A symbol from a legend kept on its own sheet (AT-T16) can be counted on a plan."""
    legend = _register(team, LEGEND_SHEET, "SAMPLE_Legend.pdf")
    legends.add_row(legend, kind="Legend", tag="V2", description="SAMPLE GATE VALVE",
                    source="SAMPLE legend", by=team.estimator)  # fmt: skip
    plan = _register(team, PLAN_SHEET, "SAMPLE_Plan.pdf")
    ai.content = json.dumps({"counts": [{"tag": "V2", "boxes": BOXES[:1],
                                         "citations": _cite(plan)}]})  # fmt: skip
    tkocount.start_count(plan, "V2", team.estimator)
    assert "from_sheet" in json.dumps(ai.sent[-1].body, ensure_ascii=False)
    assert _rows("TKO-03")[-1].proposed["count"] == 1


@pytest.mark.django_db
def test_b164_a_count_is_accepted_once(team: Team, ai: FakeNet) -> None:  # noqa: F811
    """BS-091: found with a live service: the same symbol accepted twice doubled the takeoff."""
    plan = _plan(team, "MECH")
    first, again = _count(plan, ai, team), _count(plan, ai, team)
    tkocount.accept_count(first, team.estimator, Decision.ACCEPTED, "MECH")
    held = Measurement.objects.get(bid=plan.bid)
    with pytest.raises(tasks.DecisionRefused, match=f"already counted .* as {held.item_id}"):
        tkocount.accept_count(again, team.estimator, Decision.ACCEPTED, "MECH")
    assert Measurement.objects.filter(bid=plan.bid).count() == 1
    line = DetailLine.objects.get(item_id=held.item_id)
    mark_superseded(line, reason="SAMPLE recount", by=team.estimator)
    tkocount.accept_count(again, team.estimator, Decision.ACCEPTED, "MECH")
    assert Measurement.objects.filter(bid=plan.bid).count() == 2


@pytest.mark.django_db
def test_b164_a_revised_sheet_keeps_the_old_legend_names(team: Team, ai: FakeNet) -> None:  # noqa: F811
    """BS-092, BS-093: the replaced sheet's legend names the symbol (not a schedule title),
    and a row read from the replaced sheet says why it is refused."""
    old = _plan(team, "MECH")
    row = _count(old, ai, team)
    new = _register(team, PLAN_SHEET, "SAMPLE_Plan_Rev1.pdf")
    add_schedule(old, team)
    old.replaced_by = new
    old.save()
    (option,) = [o for o in legends.symbol_options(new) if o.tag == "V1"]
    assert option.description == "SAMPLE BALL VALVE"
    with pytest.raises(tasks.DecisionRefused, match="a revision has replaced"):
        tkocount.accept_count(row, team.estimator, Decision.ACCEPTED, "MECH")


def add_schedule(sheet: Sheet, people: Team) -> None:
    other = _register(people, LEGEND_SHEET, "SAMPLE_Schedule.pdf")
    schedule.add_row(
        other,
        title="SAMPLE SCHEDULE",
        tag="V1",
        quantity=Tracked(Decimal(3), Marker.NONE),
        by=people.estimator,
    )
