"""B41a: AI tasks TKO-01 (title blocks) and TKO-02 (notes, legends, schedules; template 1.1)
and the cross-sheet symbol list (design 8.1 steps 3 and 5, 7.8, 10.2a). SAMPLE data only:
synthetic drawings with known answers, a fake AI service; no real drawing, bid or model.

Done when (B41a part): the fixture drawings' results match (the SAMPLE answers land as the
expected Review rows and, once accepted, as the expected register, legend, schedule,
assumption and RFI records) and AT-T16 passes. AT-T17 (TKO-03 package choice) is B41b.
"""

import json
from collections.abc import Iterator
from datetime import date
from decimal import Decimal

import pytest
from django.urls import reverse
from test_b17b_wizard import _client
from test_b18a_steps import Team
from test_b27a_gateway import Gate, _connector
from test_b34_takeoff import team  # noqa: F401
from test_b35a_measure import _register
from test_b65_clients import FakeNet

from app.ai import tasks, tkotasks, tkotemplates
from app.ai.clients import provider_clients
from app.ai.contracts import Connector, DataGateError
from app.ai.gateway import Gateway
from app.ai.models import AiConnector, AiOffer, AiReviewRow, Decision
from app.ai.prompting import Harness
from app.ai.schemas import uncited_not_verified
from app.core.access import DbRoleTable
from app.estimating.models import Rfi
from app.rules.contracts import Marker
from app.rules.tracked import Tracked, TrackedDate
from app.takeoff import legends, schedule
from app.takeoff.models import LegendRow, ScheduleRow, Sheet, TakeoffAssumption

LEGEND_SHEET = "SAMPLE MECHANICAL LEGEND V1 BALL VALVE V2 GATE VALVE"
PLAN_SHEET = 'SAMPLE FIRST FLOOR MECHANICAL PLAN V1 V1 V2 SCALE: 1/4" = 1\'-0"'


def _gateway(people: Team, net: FakeNet, conn: Connector) -> Gateway:
    return Gateway(
        clients=provider_clients(net),
        templates=dict(tkotasks.TEMPLATES),
        authority=DbRoleTable(),
        timeout_s=30,
        gate=Gate(frozenset(), str(people.compliance.pk), conn, True),
        post_processors={"TKO-01": uncited_not_verified, "TKO-02": uncited_not_verified},
    )


@pytest.fixture
def ai(team: Team) -> Iterator[FakeNet]:  # noqa: F811
    conn, net = _connector(image_input=True).as_connector(), FakeNet()
    tasks.set_gateway_factory(lambda: _gateway(team, net, conn))
    yield net
    tasks.set_gateway_factory(None)


def _cite(sheet: Sheet) -> list[dict[str, object]]:
    return [{"document_id": str(sheet.bid_file.file_id), "page": sheet.page}]


def _date(sheet: Sheet) -> TrackedDate:
    value: TrackedDate = getattr(sheet, "sheet_date")  # noqa: B009
    return value


def _rows(task_id: str) -> list[AiReviewRow]:
    return list(AiReviewRow.objects.filter(task_id=task_id).order_by("pk"))


def _accept_all(task_id: str, people: Team) -> None:
    for row in _rows(task_id):
        if row.decision == Decision.PENDING:
            tasks.decide(row, people.estimator, Decision.ACCEPTED)


def test_b41a_templates_pass_the_harness() -> None:
    """10.2a "Testing": both templates fill from SAMPLE fixtures with every rule present."""
    shared: dict[str, object] = {
        "bid": {"bid_no": "SAMPLE-1"},
        "scaling": [{"sheet_id": 1, "check": {"result": "Pass"}}],
        "specs": {"value": None, "marker": "Unknown"},
        "addenda": {"register": [{"doc_id": "D-001"}]},
        "intake": {"answers": {"Scope": "SAMPLE mechanical"}},
        "rfis": [],
    }
    one = tkotemplates.TKO_01
    two = tkotemplates.TKO_02
    assert Harness().check(one, {**shared, "sheets": [{"sheet_id": 1}]}, one.task_rules) == []
    fixtures = {**shared, "sheet": {"sheet_id": 1}, "recorded": {"legend_rows": []}}
    assert Harness().check(two, fixtures, two.task_rules) == []
    assert (one.version, two.version) == ("1.0", "1.1")  # 10.2a: TKO-02 at 1.1
    assert {"TKO-01", "TKO-02"} <= set(tasks.TASKS) and {"TKO-01", "TKO-02"} <= set(tasks.WRITERS)


@pytest.mark.django_db
def test_b41a_fixture_drawings_results_match(team: Team, ai: FakeNet) -> None:  # noqa: F811
    """A SAMPLE legend sheet and plan sheet: TKO-01 is offered, reads the title blocks and,
    accepted, fills the register; TKO-02 on the legend sheet proposes legend, schedule and
    scope-note rows that, accepted, land in their records. Nothing is written before."""
    legend = _register(team, LEGEND_SHEET, "SAMPLE_Legend.pdf")
    plan = _register(team, PLAN_SHEET, "SAMPLE_Plan.pdf")
    bid = legend.bid
    offers = list(AiOffer.objects.filter(bid=bid, task_id="TKO-01").order_by("pk"))
    assert [o.source for o in offers] == [f"bid_file:{s.bid_file.pk}" for s in (legend, plan)]

    ai.content = json.dumps({"sheets": [
        {"sheet_id": legend.pk, "sheet_number": "M-001", "title": "SAMPLE MECHANICAL LEGEND",
         "discipline": "Mechanical", "revision": "0", "sheet_date": "2026-01-15",
         "citations": _cite(legend)},
        {"sheet_id": plan.pk, "sheet_number": "M-101", "title": "SAMPLE FIRST FLOOR PLAN",
         "discipline": "Mechanical", "revision": "1", "sheet_date": None,
         "citations": _cite(plan)},
    ]})  # fmt: skip
    tasks.accept_offer(offers[0], team.estimator)
    text = json.dumps(ai.sent[-1].body, ensure_ascii=False)
    assert text.count('"type": "image_url"') == 2  # one page image per unread sheet
    assert "Governing specification sections" in text and "Takeoff §2" in text
    got = [(r.proposed["sheet_number"], r.proposed["sheet_date"]) for r in _rows("TKO-01")]
    assert got == [("M-001", "2026-01-15"), ("M-101", None)]
    assert Sheet.objects.get(pk=legend.pk).sheet_number == ""  # nothing until accepted
    _accept_all("TKO-01", team)
    legend.refresh_from_db()
    plan.refresh_from_db()
    assert (legend.sheet_number, legend.title, plan.sheet_number, plan.revision) == (
        "M-001", "SAMPLE MECHANICAL LEGEND", "M-101", "1")  # fmt: skip
    assert _date(legend).value == date(2026, 1, 15)
    assert _date(plan).marker == Marker.UNKNOWN  # no date in the title block: Unknown
    with pytest.raises(tasks.StartRefused, match="already has its sheet number"):
        tasks.start_task("TKO-01", bid, team.estimator)

    # TKO-02 runs on one sheet only: started from the sheet.
    with pytest.raises(tasks.StartRefused, match="from a sheet"):
        tasks.start_task("TKO-02", bid, team.estimator)
    legend_schedule = _cite(legend)
    ai.content = json.dumps({"items": [
        {"kind": "Legend", "tag": "V1", "description": "SAMPLE BALL VALVE",
         "citations": legend_schedule},
        {"kind": "Symbol key", "tag": "V2", "description": "SAMPLE GATE VALVE",
         "citations": legend_schedule},
        {"kind": "Schedule", "tag": "P1", "description": "SAMPLE PUMP",
         "schedule_title": "SAMPLE PUMP SCHEDULE", "quantity": {"value": "2",
         "citations": legend_schedule}, "citations": legend_schedule},
        {"kind": "Scope note", "description": "SAMPLE: valves V9 by owner",
         "assumption": "SAMPLE: V9 owner-furnished, install only", "citations": legend_schedule},
        {"kind": "Scope note", "description": "SAMPLE: existing piping to remain?",
         "rfi": {"rfi_id": "RFI-SAMPLE-41", "question": "SAMPLE: is the existing piping reused?"},
         "citations": legend_schedule},
    ]})  # fmt: skip
    tkotasks.start_on_sheet("TKO-02", legend, team.estimator)
    text = json.dumps(ai.sent[-1].body)
    assert "Rows already recorded" in text and "M-001" in text
    kinds = [(r.proposed["kind"], r.proposed["tag"]) for r in _rows("TKO-02")]
    assert kinds == [("Legend", "V1"), ("Symbol key", "V2"), ("Schedule", "P1"),
                     ("Scope note", ""), ("Scope note", "")]  # fmt: skip
    assert not LegendRow.objects.filter(bid=bid).exists()
    _accept_all("TKO-02", team)
    rows = LegendRow.objects.filter(bid=bid).order_by("pk")
    assert [(r.sheet_id, r.kind, r.tag) for r in rows] == [
        (legend.pk, "Legend", "V1"), (legend.pk, "Symbol key", "V2")]  # fmt: skip
    assert rows[0].source.startswith("TKO-02 accepted:")
    pump = ScheduleRow.objects.get(bid=bid, tag="P1")
    assert (pump.title, schedule._tracked(pump).value) == ("SAMPLE PUMP SCHEDULE", Decimal("2"))
    assert TakeoffAssumption.objects.get(bid=bid).text == "SAMPLE: V9 owner-furnished, install only"
    assert Rfi.objects.get(bid=bid, rfi_id="RFI-SAMPLE-41").origin == "Takeoff"

    # The next TKO-02 call carries what is recorded, so the model can leave it out.
    ai.content = json.dumps({"items": []})
    tkotasks.start_on_sheet("TKO-02", plan, team.estimator)
    recorded = json.dumps(ai.sent[-1].body)
    assert "SAMPLE GATE VALVE" in recorded and "is the existing piping reused" in recorded

    # The viewer offers the cross-sheet list and the TKO-02 button.
    client = _client(team.estimator, team.estimator_secret)
    html = client.get(reverse("takeoff_sheet_viewer", args=[bid.bid_id, plan.pk])).content.decode()
    assert "V1 – SAMPLE BALL VALVE (legend on M-001)" in html
    assert 'name="task" value="TKO-02"' in html


@pytest.mark.django_db
def test_at_t16_cross_sheet_legend(team: Team) -> None:  # noqa: F811
    """AT-T16: a legend row on M-001 is offered on a plan sheet as "(legend on M-001)"; a tag
    with a legend row and a schedule row appears once."""
    legend = _register(team, LEGEND_SHEET, "SAMPLE_Legend.pdf")
    plan = _register(team, PLAN_SHEET, "SAMPLE_Plan.pdf")
    sched = _register(team, "SAMPLE VALVE SCHEDULE", "SAMPLE_Schedules.pdf")
    for sheet, number in ((legend, "M-001"), (plan, "M-101"), (sched, "M-601")):
        sheet.sheet_number = number
        sheet.save()
    by = team.estimator
    legends.add_row(legend, kind="Legend", tag="V1", description="SAMPLE BALL VALVE",
                    source="SAMPLE M-001", by=by)  # fmt: skip
    legends.add_row(legend, kind="Keynote", tag="3", description="SAMPLE keynote",
                    source="SAMPLE M-001", by=by)  # fmt: skip
    legends.add_row(plan, kind="Symbol key", tag="SV1", description="SAMPLE SOLENOID VALVE",
                    source="SAMPLE M-101", by=by)  # fmt: skip
    for tag in ("V1", "P1"):
        schedule.add_row(sched, title="SAMPLE SCHEDULE", tag=tag, quantity=Tracked(
            Decimal(2), Marker.NONE), by=by)  # fmt: skip

    options = legends.symbol_options(plan)
    assert [o.text for o in options] == [
        "SV1 – SAMPLE SOLENOID VALVE",  # the sheet's own legend rows first
        "V1 – SAMPLE BALL VALVE (legend on M-001)",  # legend preferred to the schedule row
        "P1 – SAMPLE SCHEDULE (legend on M-601)",
    ]
    assert [o.tag for o in options].count("V1") == 1


@pytest.mark.django_db
def test_b41a_refusals(team: Team, ai: FakeNet) -> None:  # noqa: F811
    """Image tasks need an image connector; rows need a page citation on a register sheet;
    a scope note is an assumption or an RFI, not both; refused rows write nothing."""
    sheet = _register(team, LEGEND_SHEET, "SAMPLE_Legend.pdf")
    bid = sheet.bid
    image = AiConnector.objects.get(is_default=True)
    image.image_input = False  # the default connector takes no images
    image.save()
    with pytest.raises(DataGateError, match="image input"):
        tkotasks.start_on_sheet("TKO-02", sheet, team.estimator)
    image.image_input = True
    image.save()
    other = {"document_id": "999999", "page": 1}
    ai.content = json.dumps({"items": [
        {"kind": "Legend", "tag": "V1", "description": "SAMPLE", "citations": []},
        {"kind": "Legend", "tag": "V1", "description": "SAMPLE", "citations": [other]},
        {"kind": "Scope note", "description": "SAMPLE", "assumption": "SAMPLE",
         "rfi": {"rfi_id": "RFI-SAMPLE-42", "question": "SAMPLE?"}, "citations": _cite(sheet)},
        {"kind": "Legend", "tag": "", "description": "SAMPLE", "citations": _cite(sheet)},
    ]})  # fmt: skip
    tkotasks.start_on_sheet("TKO-02", sheet, team.estimator)
    rows = _rows("TKO-02")
    for row, why in zip(rows, ("page citation", "sheet in the register", "not both", "tag"),
                        strict=True):  # fmt: skip
        with pytest.raises(tasks.DecisionRefused, match=why):
            tasks.decide(row, team.estimator, Decision.ACCEPTED)
    assert not LegendRow.objects.filter(bid=bid).exists()
    assert not Rfi.objects.filter(bid=bid, rfi_id="RFI-SAMPLE-42").exists()
    with pytest.raises(legends.LegendRefused, match="kind"):
        legends.add_row(
            sheet, kind="Schedule", tag="V1", description="SAMPLE", source="S", by=team.estimator
        )
