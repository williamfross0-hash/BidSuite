"""B109d: assembly factors, components following their run, reminders and the QA warning
(design 8.3a Assemblies, 8.6; ported from the standalone takeoff app, 8.8).

Done when: a component with a factor becomes a Calculated line with quantity = run x factor,
and it and the copied run line follow the run when its raw quantity changes; an Unknown run
makes them Unknown with the run's RFI (test_factor_lines_follow_the_run); components counted
from the drawing are reminders on the run's line page and a QA warning
(test_reminders_and_qa_warning); the templates page sets a factor and refuses a bad one
(test_templates_page_sets_factor).
SAMPLE drawings and values only; nothing is real bid data.
"""

from decimal import Decimal

import pytest
from django.urls import reverse
from test_b17b_wizard import _client
from test_b18a_steps import Team
from test_b34_takeoff import team  # noqa: F401
from test_b36_detail import _n, _q, _run

from app.estimating.models import Rfi
from app.rules.contracts import Marker
from app.rules.tracked import Tracked
from app.takeoff import qa
from app.takeoff.assemblies import expand, reminders, seed_templates, set_factor
from app.takeoff.detail import change_line
from app.takeoff.models import AssemblyComponent, ComponentFactor, ComponentLink, DetailLine

SUPPORTS = "Supports and hangers"


def _component(description: str) -> AssemblyComponent:
    return AssemblyComponent.objects.get(template__template_id="ASM-PIPE", description=description)


def _row(report: qa.QaReport, name: str) -> qa.CheckRow:
    return next(r for r in report.rows if r.name == name)


def _part(run: DetailLine, description: str) -> DetailLine:
    return DetailLine.objects.get(bid=run.bid, parent_item_id=run.item_id, description=description)


@pytest.mark.django_db
def test_factor_lines_follow_the_run(team: Team) -> None:  # noqa: F811
    seed_templates(by=team.manager)
    set_factor(_component(SUPPORTS), "0.1", basis="SAMPLE one per 10 ft", by=team.manager)
    run = _run(team)  # 15 LF
    expand(run, "ASM-PIPE", by=team.manager)
    supports, pipe = _part(run, SUPPORTS), _part(run, "Pipe")
    assert (supports.method, _q(supports).value) == ("Calculated", Decimal("1.5"))
    assert supports.formula == f"= {run.item_id} raw quantity x 0.1"
    assert ComponentLink.objects.filter(line__in=[supports, pipe]).count() == 2
    change_line(run, by=team.manager, values={"raw_quantity": _n("40")})
    assert _q(DetailLine.objects.get(pk=supports.pk)).value == Decimal(4)
    assert _q(DetailLine.objects.get(pk=pipe.pk)).value == Decimal(40)
    fittings = _part(run, "Fittings by type (counted from drawing)")
    assert _q(fittings).marker is Marker.UNKNOWN  # no factor: still counted from the drawing
    rfi = Rfi(bid=run.bid, rfi_id="RFI-001", origin="Takeoff", question="SAMPLE run length?",
              created_by=team.manager)  # fmt: skip
    setattr(rfi, "impact_price", Tracked.unknown("SAMPLE"))  # noqa: B010
    rfi.save()
    change_line(run, by=team.manager, values={"raw_quantity": Tracked.unknown("SAMPLE"),
                                              "linked_rfi_id": "RFI-001"})  # fmt: skip
    after = DetailLine.objects.get(pk=supports.pk)
    assert _q(after).marker is Marker.UNKNOWN and after.linked_rfi_id == "RFI-001"


@pytest.mark.django_db
def test_reminders_and_qa_warning(team: Team) -> None:  # noqa: F811
    seed_templates(by=team.manager)
    run = _run(team)
    assert _row(qa.run(run.bid), qa.ASSEMBLY).result is qa.Result.PASS
    expand(run, "ASM-PIPE", by=team.manager)
    waiting = reminders(run)
    assert len(waiting) == 4 and all(_q(r).marker is Marker.UNKNOWN for r in waiting)
    row = _row(qa.run(run.bid), qa.ASSEMBLY)
    assert row.result is qa.Result.WARNING and not row.blocks and len(row.details) == 4
    assert f"(component of {run.item_id})" in row.details[0]
    first = waiting[0]
    change_line(first, by=team.manager, values={"raw_quantity": _n("6"), "method": "Counted"})
    assert len(reminders(run)) == 3
    client = _client(team.estimator, team.estimator_secret)
    page = client.get(reverse("takeoff_line", args=[run.bid.bid_id, run.item_id])).content
    assert (
        b'id="reminders"' in page
        and first.item_id.encode() not in page.split(b"reminders")[1][:2000]
    )


@pytest.mark.django_db
def test_templates_page_sets_factor(team: Team) -> None:  # noqa: F811
    url = reverse("takeoff_assemblies")
    admin = _client(team.admin, team.admin_secret)
    admin.post(url, {"action": "load"})
    supports, pipe = _component(SUPPORTS), _component("Pipe")
    body = {"action": "change", "template": "ASM-PIPE", "component": supports.pk,
            "description": SUPPORTS, "unit": "EA"}  # fmt: skip
    assert admin.post(url, {**body, "factor": "0.25", "basis": "SAMPLE"}).status_code == 302
    row = ComponentFactor.objects.get(component=supports)
    assert getattr(row, "factor").value == Decimal("0.25") and row.basis == "SAMPLE"  # noqa: B009
    assert 'value="0.25"' in admin.get(url).content.decode()
    for bad in ("-1", "0", "x"):
        refused = admin.post(url, {**body, "factor": bad})
        assert refused.status_code == 400 and "factor" in refused.content.decode()
    copies = admin.post(url, {"action": "change", "template": "ASM-PIPE", "component": pipe.pk,
                              "description": "Pipe", "unit": "LF", "takes_measured": "yes",
                              "factor": "2"})  # fmt: skip
    assert copies.status_code == 400 and "needs no factor" in copies.content.decode()
    assert admin.post(url, {**body, "factor": ""}).status_code == 302
    row.refresh_from_db()
    assert getattr(row, "factor").marker is Marker.UNKNOWN  # noqa: B009  (kept, not deleted)
    added = admin.post(url, {"action": "add", "template": "ASM-PIPE", "unit": "EA",
                             "description": "SAMPLE clamps", "factor": "-2"})  # fmt: skip
    assert added.status_code == 400
    assert not AssemblyComponent.objects.filter(description="SAMPLE clamps").exists()
