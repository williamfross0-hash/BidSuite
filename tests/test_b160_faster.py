"""B160 and B161 (bsbugs BS-086): company production rates, pasted rows, all release checks on
one page and every ready step at once. The rules of a single save still hold. SAMPLE data."""

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from test_b17b_wizard import _client
from test_b18a_steps import Team, _bid
from test_b18a_steps import team as team
from test_b19a_grids import _file
from test_b20a_estimate import _item

from app.core import productionrates as pr
from app.core.companysettings import SettingRefused
from app.core.models import CompanySettingChangeRefused
from app.estimating import bulk, release, steps
from app.estimating.grids import GRIDS, GridInputError
from app.estimating.models import CalendarEvent, ComplianceReq, EstimateLine, StepState
from app.estimating.reconcile import tracked

pytestmark = pytest.mark.django_db
RATE = {"task": "SAMPLE pipe 2 in", "unit": "LF", "per_hour": "12.5", "conditions": "SAMPLE floor",
        "source": "SAMPLE job 7", "as_of": "2026-06-30", "wage_class": ""}  # fmt: skip


@pytest.fixture(autouse=True)
def files_root(settings: Any, tmp_path: Path) -> Iterator[None]:
    settings.BIDSUITE_FILES_ROOT = tmp_path
    yield


def test_b160_a_company_rate_is_copied_to_the_line(team: Team) -> None:
    with pytest.raises(SettingRefused):
        pr.add(team.estimator, RATE)  # Administrators only
    with pytest.raises(SettingRefused, match="above 0"):
        pr.add(team.admin, RATE | {"per_hour": "0"})
    rate = pr.add(team.admin, RATE)
    bid = _bid(team, "SAMPLE-B160-1")
    _item(bid, team, "MP-EST-0001")
    client = _client(team.estimator, team.estimator_secret)
    url = f"/bids/{bid.bid_id}/grids/estimate/new/"
    assert pr.label(rate) in client.get(url).content.decode()
    post = {"item_id": "MP-EST-0001", "quantity_source": "Calculated", "calc_qty": "100",
            "calc_unit": "LF", "calc_basis": "SAMPLE 4 x 25", "description": "SAMPLE",
            "company_rate": pr.label(rate)}  # fmt: skip
    wrong = client.post(url, post | {"calc_unit": "EA"})
    assert wrong.status_code == 400 and "the line is in EA" in wrong.content.decode()
    assert not EstimateLine.objects.filter(bid=bid).exists()
    own = client.post(url, post | {"prod_rate": "9"})
    assert own.status_code == 400 and "its own production rate" in own.content.decode()
    assert client.post(url, post).status_code == 302
    line = EstimateLine.objects.get(bid=bid)
    assert tracked(line, "labor_hours").value == 8  # 100 LF / 12.5 per hour
    assert "SAMPLE job 7" in line.prod_basis and "PR-" in line.prod_basis

    newer = pr.add(team.admin, RATE | {"per_hour": "10", "replaces": str(rate.rate_id)})
    assert pr.current() == [newer]
    line.refresh_from_db()
    assert tracked(line, "prod_rate").value == 12.5  # a priced bid keeps its rate
    newer.per_hour = 11  # type: ignore[assignment]
    with pytest.raises(CompanySettingChangeRefused):
        newer.save()
    admin = _client(team.admin, team.admin_secret)
    page = "/administration/company/production-rates/"
    assert "SAMPLE pipe 2 in" in admin.get(page).content.decode()
    assert admin.post(page, {"action": "retire", "rate": str(newer.rate_id)}).status_code == 302
    assert pr.current() == []


def test_b161_pasted_rows_are_all_saved_or_none(team: Team) -> None:
    bid = _bid(team, "SAMPLE-B161-1")
    grid = GRIDS["compliance"]
    names = ("req_id", "obligation")
    head = "\t".join(c.header for c in grid.columns if c.name in names)
    good = f"{head}\nR-1\tSAMPLE one\nR-2\tSAMPLE two\n"
    with pytest.raises(GridInputError, match="row 4"):
        bulk.paste_rows(grid, bid, team.estimator, good + "R-1\tSAMPLE again")
    assert not ComplianceReq.objects.filter(bid=bid).exists()
    with pytest.raises(GridInputError, match="no column named SAMPLE wrong"):
        bulk.paste_rows(grid, bid, team.estimator, "SAMPLE wrong\nx")
    client = _client(team.estimator, team.estimator_secret)
    url = f"/bids/{bid.bid_id}/grids/compliance/paste/"
    assert client.get(url).status_code == 200
    assert client.post(url, {"rows": good}).status_code == 302
    assert ComplianceReq.objects.filter(bid=bid).count() == 2
    assert not CalendarEvent.objects.filter(bid=bid, event_id="R-1").exists()


def test_b161_release_checks_together_keep_every_rule(team: Team) -> None:
    bid = _bid(team, "SAMPLE-B161-2")
    file = _file(bid, "SAMPLE-evidence.pdf", team.estimator)
    client = _client(team.estimator, team.estimator_secret)
    url = f"/bids/{bid.bid_id}/release-checks/"
    assert client.get(url).status_code == 200
    free = [k for k in ("04", "05", "11") if k not in release.AUTOMATIC]
    assert free
    post = {f"result_{k}": "Pass" for k in free}
    none = client.post(url, post)  # a Pass needs its evidence
    assert none.status_code == 400 and "a Pass needs its Evidence" in none.content.decode()
    post |= {"evidence": str(file.file_id), "result_17": "Pass"}
    mixed = client.post(url, post)
    assert mixed.status_code == 200
    text = mixed.content.decode()
    assert f"{len(free)} saved. 1 not saved" in text and "Authorized Official" in text
    found = {r.check_id: r for r in release.rows(bid)}
    assert all(found[k].result == "Pass" and found[k].checked_by == team.estimator for k in free)
    assert found["17"].result == "" and found["13"].result == ""  # not chosen: not touched


def test_b161_every_ready_step_starts(team: Team) -> None:
    bid = _bid(team, "SAMPLE-B161-3")
    me = str(team.estimator.pk)
    ready = [n for n, why in steps.start_offers(bid, me).items() if not why]
    client = _client(team.estimator, team.estimator_secret)
    assert client.post(f"/bids/{bid.bid_id}/steps/start-ready/").status_code == 302
    now = steps.states(bid)
    assert ready and all(now[n] == StepState.IN_PROGRESS for n in ready)
    assert [n for n, s in now.items() if s == StepState.IN_PROGRESS] == ready
