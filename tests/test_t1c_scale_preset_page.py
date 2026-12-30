"""Scale presets page (design 8.9.1; Administrators edit the list, decided 2026-12-29).
SAMPLE data only."""

from typing import Any

import pytest
from django.test import Client
from django.urls import reverse
from test_b17b_wizard import _client
from test_b18a_steps import Team
from test_b34_takeoff import team as team

from app.core.models import ChangeLog
from app.takeoff import scaleapply
from app.takeoff.models import ScalePreset

pytestmark = pytest.mark.django_db
PAGE = "/administration/company/scale-presets/"


def _form(**changes: str) -> dict[str, str]:
    form = {"reason": "SAMPLE reason", "text": ""}
    for row in ScalePreset.objects.all():
        form[f"place_{row.pk}"] = str(row.position)
        if row.active:
            form[f"offered_{row.pk}"] = "yes"
    return form | changes


def _pk(text: str) -> int:
    return ScalePreset.objects.get(text=text).pk


def _refused(client: Client, form: dict[str, Any], says: str) -> None:
    before = list(ScalePreset.objects.values_list("text", "position", "active"))
    answer = client.post(PAGE, form)
    assert answer.status_code in (400, 409) and says in answer.content.decode()
    assert list(ScalePreset.objects.values_list("text", "position", "active")) == before


def test_only_administrators_open_it(team: Team) -> None:
    admin = _client(team.admin, team.admin_secret)
    assert reverse("takeoff_scale_presets") == PAGE
    assert PAGE in admin.get("/administration/").content.decode()
    assert "Stated scale list" in admin.get(PAGE).content.decode()
    user = _client(team.estimator, team.estimator_secret)
    assert user.get(PAGE).status_code == 403
    assert user.post(PAGE, _form(text="1:75")).status_code == 403
    assert not ScalePreset.objects.filter(text="1:75").exists()


def test_add_move_and_hide_in_one_save(team: Team) -> None:
    admin = _client(team.admin, team.admin_secret)
    first, last = scaleapply.presets()[0], scaleapply.presets()[-1]
    form = _form(text="1\" =  80'")
    form[f"place_{_pk(last)}"] = "1"  # the same number as the first: the higher stays higher
    del form[f"offered_{_pk(first)}"]
    assert admin.post(PAGE, form).status_code == 302
    now = scaleapply.presets()
    assert now[0] == last and first not in now and now[-1] == "1\" = 80'"
    places = list(ScalePreset.objects.values_list("position", flat=True))
    assert places == list(range(1, len(places) + 1))
    log = ChangeLog.objects.filter(record_type__iexact="takeoff.scalepreset").latest("pk")
    assert (log.person, log.reason) == (str(team.admin.pk), "SAMPLE reason")
    # hidden, never deleted: it can be offered again
    assert admin.post(PAGE, _form(**{f"offered_{_pk(first)}": "yes"})).status_code == 302
    assert first in scaleapply.presets()


def test_what_is_refused(team: Team) -> None:
    admin = _client(team.admin, team.admin_secret)
    first = _pk(scaleapply.presets()[0])
    _refused(admin, _form(text="quarter scale"), "cannot be read as a scale")
    _refused(admin, _form(text='1/4"=1\'-0"'), "in the list already")
    _refused(admin, _form(text="1:75", reason=" "), "enter a reason")
    _refused(admin, _form(**{f"place_{first}": "top"}), "the place is a whole number")
    _refused(admin, _form(**{f"place_{first}": "0"}), "the place is a whole number")
    _refused(admin, _form(), "nothing was changed")
