"""B70c: management reports A4 Bonding capacity use and A5 Company expiring items, with the
7.9b backlog_entry and company_credential records (design 7.9b A4/A5, 4D.3, 9.7, 5.1).

Done when: test_at_rp8_bonding_and_expiring_items (AT-RP8: remaining bonding capacity is
Unknown when capacity or backlog is not entered; records lapsing in the window are listed with
owner; a record with no date shows Unknown) passes. Also: test_b70c_backlog_and_credential_rules,
test_b70c_reports_page_backlog_and_banner. SAMPLE data only.
"""

import io
from datetime import timedelta
from decimal import Decimal

import pytest
from django.urls import reverse
from django.utils import timezone
from openpyxl import load_workbook
from test_b17b_wizard import _client
from test_b18a_steps import Team, _bid
from test_b20a_estimate import team  # noqa: F401
from test_b26a_workbook import _req
from test_b43_vendors_quotes import _started
from test_b62c_reports import _cui, _manager, _submitted

from app.core import certifications, licences
from app.core.markupbonding import save_bonding
from app.estimating import releaseterms, reports
from app.estimating.bondingreport import NOT_COUNTED, OPEN_BOND, bonding_report
from app.estimating.companyrecords import (
    RecordRefused,
    backlog,
    credentials,
    record_backlog,
    record_credential,
)
from app.estimating.models import BacklogEntry, CredentialKind
from app.purchasing.expiringreport import NO_OWNER, expiring_report
from app.purchasing.models import QualificationKind
from app.purchasing.qualification import add_qualification
from app.purchasing.vendors import add_vendor
from app.rules.contracts import Marker
from app.rules.tracked import Tracked, TrackedDate

pytestmark = pytest.mark.django_db


def _bond(team: Team, no: str, penal: str) -> None:  # noqa: F811
    """A SAMPLE open bid whose release terms require a bid bond of this penal sum."""
    bid = _bid(team, no)
    releaseterms.record_terms(
        bid, by=team.estimator, security_required="Yes", bid_security_type="SAMPLE bid bond",
        penal_sum=Tracked(Decimal(penal), Marker.NONE, source_ref="SAMPLE L.9"),
    )  # fmt: skip


def _totals(team: Team, user: object) -> dict[str, str]:  # noqa: F811
    return dict(bonding_report(user, {}, timezone.now()).totals)  # type: ignore[arg-type]


def test_at_rp8_bonding_and_expiring_items(team: Team) -> None:  # noqa: F811
    manager, _ = _manager(team)
    today = timezone.localdate()

    # A4: no capacity and no backlog entered → remaining capacity Unknown, never zero.
    _bond(team, "SAMPLE-70C-1", "100000")
    _bid(team, "SAMPLE-70C-2")  # no release terms: requirement Unknown, listed, not counted
    totals = _totals(team, manager)
    assert totals["Remaining aggregate capacity"] == "Unknown"
    assert totals["Aggregate bonding capacity"] == "Unknown"
    rows = {r[1]: r for r in bonding_report(manager, {}, timezone.now()).rows}
    assert rows["SAMPLE-70C-1"][0] == OPEN_BOND and rows["SAMPLE-70C-1"][4] == "100000.00"
    assert rows["SAMPLE-70C-2"][0] == NOT_COUNTED

    # Capacity entered, backlog still not entered → still Unknown.
    save_bonding(team.admin, today, "5000000", "20000000", "SAMPLE Surety Co", "SAMPLE")
    totals = _totals(team, manager)
    assert totals["Remaining aggregate capacity"] == "Unknown"
    assert totals["Backlog (as of Unknown)"] == "Unknown"

    # Backlog entered → remaining = aggregate − (backlog + bonds listed).
    record_backlog(manager, "8,000,000", today - timedelta(days=1))
    totals = _totals(team, manager)
    assert totals["Remaining aggregate capacity"] == "11900000.00"
    assert totals[f"Backlog (as of {today - timedelta(days=1)})"] == "8000000.00"
    assert rows["SAMPLE-70C-1"][5] == "Unknown"  # before capacity: compared Unknown
    now_rows = bonding_report(manager, {}, timezone.now()).rows
    assert next(r for r in now_rows if r[1] == "SAMPLE-70C-1")[5] == "Yes"

    # A bid awaiting award with a bond in T1: amount Unknown → remaining Unknown again,
    # the known part and the Unknown count shown.
    waiting = _bid(team, "SAMPLE-70C-3")
    _submitted(waiting, Tracked(Decimal("900000"), Marker.NONE))
    _req(waiting, team, "R-BOND-1", obligation="SAMPLE 100% performance and payment bonds",
         due_phase="Before Award", applicability="Applicable", reviewer=str(team.lead.pk),
         review_date=str(today))  # fmt: skip
    totals = _totals(team, manager)
    assert totals["Remaining aggregate capacity"] == "Unknown"
    assert totals["Backlog and bonds"].startswith("Unknown – 8100000.00 known + 1 Unknown")

    # A5: records lapsing in the window listed with owner; no date shows Unknown.
    record_credential(manager, CredentialKind.INSURANCE, holder="SAMPLE Mech Co",
                      number="SAMPLE-GL-1", expires=today + timedelta(days=10),
                      owner=team.manager)  # fmt: skip
    record_credential(manager, CredentialKind.SURETY_LETTER, holder="SAMPLE Surety Co")
    record_credential(manager, CredentialKind.QUALITY, holder="SAMPLE ISO",
                      expires=today + timedelta(days=200))  # fmt: skip
    licences.save_licence(team.admin, None, today, "SAMPLE State", "SAMPLE Mechanical",
                          "SAMPLE-L-1", "SAMPLE Mech Co", str(today - timedelta(days=5)),
                          "SAMPLE")  # fmt: skip
    certifications.save_certification(team.admin, None, today, "HUBZone", "", "SAMPLE SBA",
                                      "SAMPLE-HZ-1", "", "", "SAMPLE")  # fmt: skip
    bid, _, by = _started(team, "SAMPLE-70C-4")
    vendor = add_vendor(bid.bid_id, "SAMPLE Sub Insurer LLC", use_flag="Use", by=by)
    add_qualification(bid.bid_id, vendor.vendor_id, QualificationKind.INSURANCE, by=by,
                      issued=TrackedDate(today, Marker.NONE),
                      expires=TrackedDate(today + timedelta(days=20), Marker.NONE))  # fmt: skip

    table = expiring_report(manager, {"window": "30"}, timezone.now())
    found = {r[0]: r for r in table.rows}
    gl = found["Insurance certificate"]
    owner = team.manager.get_full_name() or team.manager.get_username()
    assert gl[3] == owner and gl[4] == str(today + timedelta(days=10))
    assert gl[5] == "Lapses in the window"
    assert found["Surety letter"][4] == "Unknown" and found["Surety letter"][5] == "Date Unknown"
    assert found["Socioeconomic certification"][4] == "Unknown"
    lic = found["Contractor licence"]
    assert lic[5] == "Lapsed" and lic[3] == NO_OWNER
    sub = found["Subcontractor insurance certificate or endorsement (9.7)"]
    creator = bid.created_by.get_full_name() or bid.created_by.get_username()
    assert sub[1] == "SAMPLE Sub Insurer LLC" and sub[3] == creator and sub[6] == "SAMPLE-70C-4"
    assert "Quality certificate" not in found  # lapses after the window
    later = expiring_report(manager, {"window": "90"}, timezone.now())
    assert "Quality certificate" not in {r[0] for r in later.rows}  # 200 days: outside 90 too
    assert dict(table.totals)["Date Unknown"] == "2"
    with pytest.raises(reports.ReportRefused):
        expiring_report(manager, {"window": "45"}, timezone.now())


def test_b70c_backlog_and_credential_rules(team: Team) -> None:  # noqa: F811
    manager, _ = _manager(team)
    today = timezone.localdate()
    with pytest.raises(RecordRefused, match="Bid Manager"):
        record_backlog(team.estimator, "100", today)
    with pytest.raises(RecordRefused, match="future"):
        record_backlog(manager, "100", today + timedelta(days=1))
    with pytest.raises(RecordRefused, match="Known zero"):
        record_backlog(manager, "0", today)
    with pytest.raises(RecordRefused, match="dollars"):
        record_backlog(manager, "", today)
    zero = record_backlog(manager, "0", today - timedelta(days=3), "SAMPLE no open work")
    assert getattr(zero, "amount").marker is Marker.KNOWN_ZERO  # noqa: B009
    record_backlog(manager, "250000", today - timedelta(days=1))
    latest = backlog()
    assert latest is not None and getattr(latest, "amount").value == Decimal("250000")  # noqa: B009
    assert BacklogEntry.objects.count() == 2  # a new figure is a new row

    with pytest.raises(RecordRefused, match="Bid Manager or an Administrator"):
        record_credential(team.estimator, CredentialKind.INSURANCE)
    with pytest.raises(RecordRefused, match="kind"):
        record_credential(manager, "SAMPLE kind")
    with pytest.raises(RecordRefused, match="before the issue date"):
        record_credential(
            manager, CredentialKind.VR, issued=today, expires=today - timedelta(days=1)
        )
    old = record_credential(team.admin, CredentialKind.INSURANCE, holder="SAMPLE Mech Co")
    new = record_credential(manager, CredentialKind.INSURANCE, holder="SAMPLE Mech Co",
                            expires=today + timedelta(days=365), replaces=old.pk)  # fmt: skip
    old.refresh_from_db()
    assert old.superseded_by_id == new.pk and [c.pk for c in credentials()] == [new.pk]
    with pytest.raises(RecordRefused, match="not a current"):
        record_credential(manager, CredentialKind.INSURANCE, replaces=old.pk)


def test_b70c_reports_page_backlog_and_banner(team: Team) -> None:  # noqa: F811
    manager, secret = _manager(team)
    client = _client(manager, secret)
    url = reverse("reports")
    page = client.get(url)
    assert "Unknown – no backlog entered" in page.content.decode()
    refused = client.post(url, {"amount": "1000", "as_of": "not a date"})
    assert refused.status_code == 400
    saved = client.post(url, {"amount": "1000", "as_of": str(timezone.localdate())})
    assert saved.status_code == 200 and "Backlog saved." in saved.content.decode()
    assert backlog() is not None

    # A CUI bid on the manager's team with a bid bond: the A4 file carries its banner on
    # every sheet; a manager not on the team sees it only as a restricted bid.
    cui = _cui(team, "SAMPLE-70C-CUI")
    releaseterms.record_terms(
        cui,
        by=team.estimator,
        security_required="Yes",
        penal_sum=Tracked(Decimal("5000"), Marker.NONE, source_ref="SAMPLE"),
    )
    _, data, _, table = reports.run_table(team.manager, "A4", "xlsx", {})  # on the bid team
    book = load_workbook(io.BytesIO(data))
    assert table.marking == "CUI"
    for sheet in book.worksheets:
        header, footer = sheet.oddHeader, sheet.oddFooter
        assert header is not None and footer is not None
        assert "CUI" in str(header.center.text) and "CUI" in str(footer.center.text)
    hidden = bonding_report(manager, {}, timezone.now())
    assert hidden.restricted == 1 and not hidden.rows
    assert dict(hidden.totals)["Remaining aggregate capacity"] == "Unknown"
    _, data, _ = reports.run(manager, "A5", "pdf", {"window": "60"})
    assert data.startswith(b"%PDF")
