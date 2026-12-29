"""T1 (design 8.9.1; AT-T30): scale presets and a passing scale check applied to other
sheets of the same page size. SAMPLE data only."""

from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from django.conf import settings
from test_b17b_wizard import _client
from test_b18a_steps import Team
from test_b34_takeoff import PASSING, _stored
from test_b34_takeoff import team as team
from test_b35a_measure import PLAN, _pts, _q, _sheet
from test_b35b_viewer import _config, _package, _url
from test_b167_takeoff_tools import _post
from weasyprint import HTML  # type: ignore[import-untyped]

from app.takeoff import scaleapply
from app.takeoff.detail import change_line
from app.takeoff.measuredline import save_measured_line
from app.takeoff.models import ScaleCheck, ScalePreset, Sheet
from app.takeoff.register import latest_check, lock_reason, record_scale_check, register_file
from app.takeoff.scale import real_inches_per_paper_inch, written_length

pytestmark = pytest.mark.django_db
RUN = _pts((0, 0), (180, 0))  # 10 ft at 1/4" = 1'-0"
EIGHTH = 'ROOF PLAN SCALE: 1/8" = 1\'-0"'
NO_SCALE = "SAMPLE DETAILS"


def _other_size(team: Team, sheet: Sheet, text: str) -> Sheet:
    """A SAMPLE sheet on the same bid whose page is 11 x 17 in. instead of the usual size."""
    page = f'<p style="border:2px solid black">{text}</p>'
    pdf = HTML(string=f"<html><style>@page{{size:11in 17in}}</style><body>{page}</body></html>")
    name = f"{Sheet.objects.filter(bid=sheet.bid).count()}_SAMPLE_Large.pdf"
    row = _stored(sheet.bid, name, pdf.write_pdf(), team, Path(settings.BIDSUITE_FILES_ROOT))
    return register_file(sheet.bid, row, team.manager)[0]


def test_at_t30_the_scale_list_offers_the_sheets_scales_then_the_presets(team: Team) -> None:
    texts = list(ScalePreset.objects.values_list("text", flat=True))
    assert len(texts) == 18 and texts[0] == '1/16" = 1\'-0"' and texts[-1] == "1\" = 100'"
    assert texts[9] == '1-1/2" = 1\'-0"' and texts[11] == "1\" = 10'"
    for text in texts:  # every preset is a scale the check can read
        assert real_inches_per_paper_inch(text) > 0
    assert real_inches_per_paper_inch('1-1/2" = 1\'-0"') == Decimal(8)  # BS-104
    assert real_inches_per_paper_inch('1 1/2" = 1\'-0"') == Decimal(8)  # as before
    assert written_length("2'-1-1/2\"", False) == Decimal("2.125")
    assert written_length("2'-1 1/2\"", False) == Decimal("2.125")
    assert written_length("12'-6\"", False) == Decimal("12.5")
    sheet = _sheet(team, check=False)
    offered = scaleapply.choices(sheet)
    assert offered[0] == sheet.scales_found[0] and offered.count('1/4" = 1\'-0"') == 1
    assert len(offered) == 18  # the sheet's own 1/4" scale is also a preset: listed once
    ScalePreset.objects.filter(text="1\" = 100'").update(active=False)
    assert "1\" = 100'" not in scaleapply.choices(sheet)
    with pytest.raises(Exception, match="never deleted"):
        ScalePreset.objects.first().delete()  # type: ignore[union-attr]
    client = _client(team.estimator, team.estimator_secret)
    html = client.get(_url(sheet)).content.decode()
    assert 'list="scale-choices"' in html
    assert '<option value="3/32&quot; = 1&#x27;-0&quot;">' in html


def test_at_t30_a_passing_check_is_applied_to_a_sheet_of_the_same_size(team: Team) -> None:
    source = _sheet(team)
    same = _sheet(team, check=False)
    bare = _sheet(team, NO_SCALE, check=False)  # no scale in its text: the size decides
    eighth = _sheet(team, EIGHTH, check=False)
    large = _other_size(team, source, PLAN)
    checked = _sheet(team)  # its own passing check
    reasons = {o.sheet.pk: o.reason for o in scaleapply.offers(source)}
    assert reasons[same.pk] == "" and reasons[bare.pk] == ""
    assert "its text gives" in reasons[eighth.pk] and '1/8" = 1\'-0"' in reasons[eighth.pk]
    assert "its page is 792 x 1224 pt, not" in reasons[large.pk]
    assert "already checked on this sheet" in reasons[checked.pk]
    assert lock_reason(same) == "no scale check yet"
    made = scaleapply.apply(source, [same.pk, bare.pk], team.manager)
    assert [r.sheet_id for r in made] == [same.pk, bare.pk]
    row = latest_check(same)
    assert row is not None and row.applied_from == latest_check(source)
    assert (row.result, row.stated_scale, row.written_text) == ("Pass", '1/4" = 1\'-0"', "10'-0\"")
    assert lock_reason(same) == ""  # Length, Area and Volume are open
    assert scaleapply.applied_note(same) == f"Applied from {source}, not checked on this sheet"
    assert scaleapply.applied_note(source) == ""
    for sheet, says in ((eighth, "its text gives"), (large, "its page is"),
                        (checked, "already checked"), (same, "already applied")):  # fmt: skip
        with pytest.raises(scaleapply.ApplyRefused, match=says):
            scaleapply.apply(source, [sheet.pk], team.manager)
    with pytest.raises(scaleapply.ApplyRefused, match="apply from the sheet where"):
        scaleapply.apply(same, [eighth.pk], team.manager)  # no chains of applied checks
    with pytest.raises(scaleapply.ApplyRefused, match="choose at least one"):
        scaleapply.apply(source, [], team.manager)
    with pytest.raises(scaleapply.ApplyRefused, match="no such sheet"):
        scaleapply.apply(source, [999999], team.manager)
    # a sheet whose page cannot be read is refused with the reason, never an error page
    ghost = Sheet.objects.get(pk=same.pk)
    ghost.pk, ghost.page, ghost.label = None, 9, "SAMPLE missing page"
    ghost.save()
    assert "page 9 of" in {o.sheet.pk: o.reason for o in scaleapply.offers(source)}[ghost.pk]
    assert scaleapply.offers(ghost) == []
    # one refused sheet refuses the whole request: nothing is applied
    third = _sheet(team, check=False)
    with pytest.raises(scaleapply.ApplyRefused, match="its page is"):
        scaleapply.apply(source, [third.pk, large.pk], team.manager)
    assert latest_check(third) is None
    assert ScaleCheck.objects.filter(applied_from__isnull=False).count() == 2


def test_at_t30_a_line_under_an_applied_check_is_capped_at_medium(team: Team) -> None:
    source, target = _sheet(team), _sheet(team, check=False)
    scaleapply.apply(source, [target.pk], team.manager)
    common: dict[str, Any] = {"tool": "Length", "geometry": {"points": RUN}, "package": "MECH",
                              "description": "SAMPLE pipe", "confidence": "High",
                              "by": team.manager}  # fmt: skip
    m, line = save_measured_line(target, **common)
    assert _q(m).value == Decimal(10) and line.confidence == "Medium"
    change_line(line, by=team.manager, values={"confidence": "High"})
    line.refresh_from_db()
    assert line.confidence == "Medium"  # also when the line is edited
    _m, own = save_measured_line(source, **common)
    assert own.confidence == "High"  # a sheet checked on itself is not capped
    count = {**common, "tool": "Count", "geometry": {"marks": RUN}}
    assert save_measured_line(target, **count)[1].confidence == "High"  # a count has no scale
    # a check made on the sheet lifts the cap for what is measured after it
    record_scale_check(target, PASSING, team.manager)
    assert scaleapply.applied_note(target) == ""
    assert save_measured_line(target, **common)[1].confidence == "High"
    line.refresh_from_db()
    assert line.confidence == "Medium"  # the earlier line keeps what it was measured under
    # and an applied check never replaces a check made on the sheet
    with pytest.raises(scaleapply.ApplyRefused, match="already checked on this sheet"):
        scaleapply.apply(source, [target.pk], team.manager)


def test_t1_applying_from_the_viewer_page(team: Team) -> None:
    source, target = _sheet(team), _sheet(team, check=False)
    large = _other_size(team, source, PLAN)
    _package(team, source, "MECH", "SAMPLE mechanical")
    client = _client(team.estimator, team.estimator_secret)
    html = client.get(_url(source)).content.decode()
    assert f'class="apply-to" value="{target.pk}"' in html
    assert f'class="apply-to" value="{large.pk}"' not in html
    assert "cannot be used, its page" in html
    url = _config(html)["scale_check_url"]
    refused = _post(client, url, {"apply_to": [large.pk]})
    assert refused.status_code == 400 and "its page is" in refused.json()["error"]
    done = _post(client, url, {"apply_to": [str(target.pk)]})
    assert done.status_code == 201 and done.json() == {"applied": [str(target)]}
    page = client.get(_url(target)).content.decode()
    assert f"Applied from {source}, not checked on this sheet" in page
    assert 'id="apply-scale"' not in page  # an applied check is not passed on
    assert _config(page)["locked_because"] == ""
