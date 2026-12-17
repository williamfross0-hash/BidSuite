"""B107: the CUI designation indicator (4C) on the bid record pack and one-bid reports, next
to the marking banner. SAMPLE data only."""

import io
import zipfile
from pathlib import Path

import pytest
from pytest_django.fixtures import Settings as SettingsWrapper
from test_b18a_steps import Team, _bid
from test_b18a_steps import team as team
from test_b103_cui_designation import VALUES

from app.estimating import cuidesignation, recordpack, reports
from app.rules.categories import InformationCategory

pytestmark = pytest.mark.django_db


def test_b107_record_pack_and_report(team: Team, tmp_path: Path, settings: SettingsWrapper) -> None:  # noqa: F811
    settings.BIDSUITE_FILES_ROOT = str(tmp_path)
    bid = _bid(team, "SAMPLE-B107", categories=frozenset({InformationCategory.CUI}))
    _run, handle, _name = recordpack.run_pack(team.estimator, bid)
    with handle:
        archive = zipfile.ZipFile(io.BytesIO(handle.read()))
    manifest = archive.read("MANIFEST.csv").decode()
    assert "Marking: CUI" in manifest and "Controlled by: Unknown" in manifest

    cuidesignation.record(team.estimator, bid, source="SAMPLE DD 254", **VALUES)
    _run, handle, _name = recordpack.run_pack(team.estimator, bid)
    with handle:
        archive = zipfile.ZipFile(io.BytesIO(handle.read()))
    marking = archive.read("MARKING.txt").decode()
    assert (
        "Controlled by: SAMPLE Agency" in marking and "POC: SAMPLE contracting officer" in marking
    )

    table = reports.ReportTable(
        "SAMPLE", "SAMPLE report", "", ("A",), (), bids=(bid,), marking="CUI"
    )
    totals = {r[0]: r[1] for r in reports._sheets(table)[1].rows}
    assert (
        totals["Marking"] == "CUI"
        and totals["Distribution/dissemination control"] == "SAMPLE FEDCON"
    )
    plain = _bid(team, "SAMPLE-B107-2")
    table = reports.ReportTable("SAMPLE", "SAMPLE report", "", ("A",), (), bids=(plain,))
    assert "Controlled by" not in {r[0]: r[1] for r in reports._sheets(table)[1].rows}
