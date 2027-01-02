"""CS1 (design 7.15.1): labor rates by year and the Cost Summary scopes. SAMPLE data only."""

from decimal import Decimal
from typing import Any

import pytest
from django.test import Client
from test_b17b_wizard import _client
from test_b18a_steps import Team
from test_b18a_steps import team as team

from app.core import yearrates as yr
from app.core.companysettings import SettingRefused, business_unit_choices
from app.core.models import ChangeLog, CompanySettingChangeRefused, WorkScope, YearRateSet
from app.core.workscopes import offered, save_scopes
from app.rules.contracts import Marker

pytestmark = pytest.mark.django_db
LIST, NEW = "/administration/company/year-rates/", "/administration/company/year-rates/new/"
SCOPES = "/administration/company/scopes/"
FORM = {"year": "2027", "unit": "", "shown": "0", "reason": "SAMPLE agreement", "source_ref": "",
        "class_1": "SAMPLE foreman", "regular_1": "75", "ot_premium_1": "26",
        "class_2": "SAMPLE fitter", "regular_2": "$1,070.50", "ot_premium_2": "",
        "class_4": "SAMPLE helper", "regular_4": "0", "ot_premium_4": "15"}  # fmt: skip


def _values(found: YearRateSet | None) -> dict[str, tuple[Any, ...]]:
    assert found is not None
    return {x.labor_class: tuple((v.value, v.marker) for v in yr.values(x))
            for x in found.lines.all()}  # fmt: skip


def _save(admin: Client, **changes: str) -> Any:
    return admin.post(NEW, FORM | changes)


def test_at_cs1_labor_rates_by_year_and_scopes(team: Team) -> None:
    """AT-CS1: versions are kept, a unit's own rates win, a year with none gives none, a blank
    is Unknown, and a scope is hidden and never deleted."""
    admin = _client(team.admin, team.admin_secret)
    unit = business_unit_choices()[0][0]
    assert yr.rates_for(unit, 2027) is None
    assert _save(admin).status_code == 302
    company = yr.rates_for(unit, 2027)
    assert _values(company) == {
        "SAMPLE foreman": ((75, Marker.NONE), (26, Marker.NONE)),
        "SAMPLE fitter": ((Decimal("1070.5"), Marker.NONE), (None, Marker.UNKNOWN)),
        "SAMPLE helper": ((0, Marker.KNOWN_ZERO), (15, Marker.NONE)),
    }
    assert yr.rates_for(unit, 2026) is None and yr.rates_for(unit, 2028) is None
    assert _save(admin, unit=unit, regular_1="80").status_code == 302
    assert _values(yr.rates_for(unit, 2027))["SAMPLE foreman"][0][0] == 80
    assert yr.newest(None, 2027) == company
    assert _save(admin, shown="1", regular_1="76").status_code == 302  # the next version
    assert [r.version for r in YearRateSet.objects.filter(unit=None).order_by("pk")] == [1, 2]
    assert _values(company)["SAMPLE foreman"][0][0] == 75  # the old one is as it was
    assert _values(yr.newest(None, 2027))["SAMPLE foreman"][0][0] == 76
    assert company is not None
    with pytest.raises(CompanySettingChangeRefused):
        company.delete()

    save_scopes(team.admin, {"name": "SAMPLE HVAC", "reason": "SAMPLE"})
    first = offered()[0]
    kept = {f"place_{first.pk}": "1", f"offered_{first.pk}": "yes"}
    save_scopes(team.admin, kept | {"name": "SAMPLE Plumbing", "reason": "SAMPLE"})
    second = offered()[1]
    save_scopes(team.admin, {f"place_{first.pk}": "2", f"place_{second.pk}": "1",
                             f"offered_{second.pk}": "yes", "reason": "SAMPLE"})  # fmt: skip
    assert [s.name for s in offered()] == ["SAMPLE Plumbing"]
    assert WorkScope.objects.count() == 2
    with pytest.raises(CompanySettingChangeRefused):
        first.delete()


def test_cs1_pages_show_and_start_from_what_is_saved(team: Team) -> None:
    admin = _client(team.admin, team.admin_secret)
    _save(admin)
    made = YearRateSet.objects.get()
    home = admin.get("/administration/").content.decode()
    assert LIST in home and SCOPES in home
    page = admin.get(LIST).content.decode()
    assert "does not alter a bid already started" in page
    assert "SAMPLE fitter" in page and "Unknown" in page
    change = admin.get(f"{NEW}?from={made.pk}").content.decode()
    assert 'name="shown" value="1"' in change and 'value="1070.5"' in change
    following = admin.get(f"{NEW}?from={made.pk}&next=1").content.decode()
    assert 'value="2028"' in following and 'name="shown" value="0"' in following
    _save(admin, shown="1")
    assert "Older versions (1)" in admin.get(LIST).content.decode()
    assert ChangeLog.objects.filter(reason="SAMPLE agreement").exists()


@pytest.mark.parametrize(("changes", "says"), [
    ({"year": "27"}, "four digits"), ({"year": "x"}, "four digits"),
    ({"reason": " "}, "give a reason"), ({"regular_1": "-5"}, "enter dollars"),
    ({"class_2": "sample FOREMAN"}, "entered twice"), ({"class_1": ""}, "enter the labor class"),
    ({f"{f}_{n}": "" for f in ("class", "regular", "ot_premium") for n in (1, 2, 4)},
     "at least one"), ({"unit": "NOPE"}, ""),
])  # fmt: skip
def test_cs1_what_is_refused_keeps_what_was_typed(
    team: Team, changes: dict[str, str], says: str
) -> None:
    answer = _save(_client(team.admin, team.admin_secret), source_ref="SAMPLE kept", **changes)
    page = answer.content.decode()
    assert answer.status_code >= 400 and "Not saved" in page and says in page
    assert 'value="SAMPLE kept"' in page and not YearRateSet.objects.exists()


def test_cs1_two_people_cannot_overwrite_each_other(team: Team) -> None:
    admin = _client(team.admin, team.admin_secret)
    _save(admin)
    late = _save(admin, regular_1="99")  # started from nothing, but version 1 is there now
    assert late.status_code == 409 and "at version 1 now" in late.content.decode()
    assert YearRateSet.objects.count() == 1


def test_cs1_only_administrators(team: Team) -> None:
    user = _client(team.estimator, team.estimator_secret)
    for url in (LIST, NEW, SCOPES):
        assert user.get(url).status_code == 403
    assert _save(user).status_code == 403
    with pytest.raises(SettingRefused):
        yr.save_set(team.estimator, None, 2027, [], "SAMPLE", shown=0)
    with pytest.raises(SettingRefused):
        save_scopes(team.estimator, {"name": "SAMPLE", "reason": "SAMPLE"})


def test_cs1_scopes_page(team: Team) -> None:
    admin = _client(team.admin, team.admin_secret)
    assert "No scopes yet" in admin.get(SCOPES).content.decode()
    assert admin.post(SCOPES, {"name": " SAMPLE  HVAC ", "reason": "SAMPLE"}).status_code == 302
    row = WorkScope.objects.get()
    assert row.name == "SAMPLE HVAC"
    same = {f"place_{row.pk}": "1", f"offered_{row.pk}": "yes", "reason": "SAMPLE"}
    for form, says in (
        (same, "nothing was changed"), (same | {"name": "sample hvac"}, "in the list already"),
        (same | {"reason": ""}, "give a reason"), (same | {f"place_{row.pk}": "0"}, "whole number"),
        (same | {"name": "x" * 81}, "at most 80"),
    ):  # fmt: skip
        answer = admin.post(SCOPES, form)
        assert answer.status_code in (400, 409) and says in answer.content.decode()
    row.name = "SAMPLE other"
    with pytest.raises(CompanySettingChangeRefused):
        row.save()
