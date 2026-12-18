"""B99: the assembly templates page and expanding a run from its line page (design 8.6).

Before B99 nothing outside tests called assemblies.seed_templates or expand, so no company
could load or edit the 8.6 templates and no run could be expanded. SAMPLE data only.
"""

import io
from pathlib import Path

import pytest
from django.core.management import call_command
from django.urls import reverse
from pytest_django.fixtures import Settings
from test_b17b_wizard import _client
from test_b18a_steps import Team
from test_b34_takeoff import team  # noqa: F401
from test_b36_detail import _run

from app.servicequote.models import CatalogStep
from app.takeoff.assemblies import TEMPLATES
from app.takeoff.models import AssemblyTemplate, DetailLine

pytestmark = pytest.mark.django_db


def test_templates_page_loads_and_edits(team: Team) -> None:  # noqa: F811
    url = reverse("takeoff_assemblies")
    assert _client(team.estimator, team.estimator_secret).get(url).status_code == 403
    admin = _client(team.admin, team.admin_secret)
    page = admin.get(url).content.decode()
    assert 'id="load-templates"' in page and 'id="none"' in page
    assert url in admin.get(reverse("administration")).content.decode()
    assert admin.post(url, {"action": "load"}).status_code == 302
    assert AssemblyTemplate.objects.count() == len(TEMPLATES)
    page = admin.get(url).content.decode()
    assert 'id="load-templates"' not in page and "Pipe run" in page
    pipe = AssemblyTemplate.objects.get(template_id="ASM-PIPE")
    first = pipe.components.order_by("position").first()
    assert first is not None
    changed = admin.post(url, {"action": "change", "template": "ASM-PIPE", "component": first.pk,
                               "description": "SAMPLE pipe", "unit": "LF",
                               "takes_measured": "yes"})  # fmt: skip
    assert changed.status_code == 302
    first.refresh_from_db()
    assert first.description == "SAMPLE pipe" and first.takes_measured
    added = admin.post(url, {"action": "add", "template": "ASM-PIPE",
                             "description": "SAMPLE flange bolts", "unit": "EA"})  # fmt: skip
    assert added.status_code == 302 and pipe.components.count() == 6
    refused = admin.post(url, {"action": "add", "template": "ASM-PIPE", "description": "x",
                               "unit": "BOX"})  # fmt: skip
    assert refused.status_code == 400 and "unit must be one of" in refused.content.decode()


def test_run_expands_from_its_line_page(team: Team) -> None:  # noqa: F811
    run = _run(team)
    client = _client(team.estimator, team.estimator_secret)
    line_url = reverse("takeoff_line", args=[run.bid_id, run.item_id])
    assert 'id="expand-form"' not in client.get(line_url).content.decode()  # nothing loaded
    admin = _client(team.admin, team.admin_secret)
    admin.post(reverse("takeoff_assemblies"), {"action": "load"})
    assert 'id="expand-form"' in client.get(line_url).content.decode()
    expand = reverse("takeoff_line_expand", args=[run.bid_id, run.item_id])
    done = client.post(expand, {"template": "ASM-PIPE"}, follow=True)
    page = done.content.decode()
    assert 'id="expanded"' in page
    parts = DetailLine.objects.filter(bid_id=run.bid_id, parent_item_id=run.item_id)
    assert parts.count() == 5
    again = client.post(expand, {"template": "ASM-PIPE"}, follow=True).content.decode()
    assert 'id="expand-error"' in again and "already expanded" in again
    part = parts.order_by("item_id").first()
    assert part is not None  # a component line offers no further expansion
    part_url = reverse("takeoff_line", args=[run.bid_id, part.item_id])
    assert 'id="expand-form"' not in client.get(part_url).content.decode()


def test_seed_library_adds_the_example_catalog_only_with_the_pack(
    settings: Settings, tmp_path: Path
) -> None:
    settings.BIDSUITE_FILES_ROOT = str(tmp_path)  # CI cannot write /srv/bidsuite
    out = io.StringIO()
    call_command("seed_library", stdout=out)
    assert "Service catalog: 0 example step(s) added." in out.getvalue()
    assert not CatalogStep.objects.exists()
    call_command("seed_library", "--example-pack", stdout=out)
    assert CatalogStep.objects.filter(example=True).exists()
