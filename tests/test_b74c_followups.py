"""Block B74c: contract-change follow-ups on top of B74a and B74b (design 7.13, 11.6). The B8
record pack shows the bid's real retention end date, the daily deadline command sends the
7.13 change notices, and an Administrator can purge one stored file once its clock ends
(carried over from PR #153). AT-CC1 and AT-CC2 stay in tests/test_b74a_contract_changes.py
and tests/test_b74b_change_impact.py. SAMPLE data only."""

import hashlib
import io
from datetime import date, timedelta
from pathlib import Path

import pytest
from django.core.management import call_command
from django.utils import timezone
from pytest_django.fixtures import Settings as SettingsWrapper
from test_b18a_steps import Team, _bid
from test_b18a_steps import team as team  # noqa: PLC0414
from test_b19a_grids import _file
from test_b74a_contract_changes import _awarded, _check

from app.core import retention
from app.core.models import AuditEvent, BidFile, PurgeRecord
from app.estimating import contractchange, recordpack
from app.estimating.models import DeadlineNotice

pytestmark = pytest.mark.django_db
PAID = date(2027, 6, 30)  # SAMPLE final payment date


def test_b74c_record_pack_shows_the_retention_end_date(team: Team) -> None:
    """B8: Unknown with the reason until the clock runs, then the clock's end date."""
    bid = _bid(team, "SAMPLE-B74C-RP")
    rows = [_file(bid, "SAMPLE scope.pdf", team.estimator)]
    ref, lead = str(bid.bid_id), str(team.lead.pk)
    assert recordpack.manifest_rows(bid, rows)[0][-1].startswith(
        "Unknown – the clock has not started"
    )
    retention.start_clock(ref, "FinalPayment", PAID, by=lead)
    assert "regulatory period is Unknown" in recordpack.retention_text(bid)  # never guessed
    other = _bid(team, "SAMPLE-B74C-RP2")
    retention.start_clock(str(other.bid_id), "FinalPayment", PAID, by=lead, regulatory_years=3)
    assert recordpack.retention_text(other) == "2052-06-30"  # the longer: Q33 25 years
    retention.place_hold(str(other.bid_id), "SAMPLE claim", by=lead)
    assert recordpack.retention_text(other).startswith("Unknown – the bid is on legal hold")


def test_b74c_daily_command_sends_contract_change_notices(team: Team) -> None:
    """11.6 / 7.13: the daily deadline command also makes the change notice deadlines."""
    bid = _awarded(team, "SAMPLE-B74C-DL")
    due = timezone.now() + timedelta(hours=12)
    contractchange.record_change(
        bid, by=team.estimator, source="Modification", description="SAMPLE SF 30",
        owner=team.estimator, notice_check=_check(bid, team), notice_due=due,
    )  # fmt: skip
    before = DeadlineNotice.objects.filter(bid=bid).count()
    out = io.StringIO()
    call_command("send_deadline_notifications", stdout=out)
    made = DeadlineNotice.objects.filter(bid=bid).exclude(point="").count()
    assert DeadlineNotice.objects.filter(bid=bid).count() == before + 1
    assert made >= 1 and "deadline notification(s) made" in out.getvalue()
    call_command("send_deadline_notifications", stdout=io.StringIO())  # nothing sent twice
    assert DeadlineNotice.objects.filter(bid=bid).count() == before + 1


def test_b74c_purge_file_after_the_clock_ends(
    team: Team, tmp_path: Path, settings: SettingsWrapper
) -> None:
    """11.6: a stored file is purged only by an Administrator, with a reason, after the
    bid's clock ends and with no hold; the register row and a purge record stay."""
    settings.BIDSUITE_FILES_ROOT = str(tmp_path)
    bid = _bid(team, "SAMPLE-B74C-PG")
    ref, lead, admin = str(bid.bid_id), str(team.lead.pk), str(team.admin.pk)
    data = b"SAMPLE superseded drawing"
    sha = hashlib.sha256(data).hexdigest()
    (tmp_path / ref).mkdir()
    stored = tmp_path / ref / sha
    stored.write_bytes(data)
    row = BidFile.objects.create(
        bid_ref=ref, name="SAMPLE drawing.pdf", revision=1, sha256=sha, size=len(data),
        uploaded_by=str(team.estimator.pk), path=f"{ref}/{sha}", superseded=True,
    )  # fmt: skip

    with pytest.raises(retention.RetentionRefused, match="not started"):
        retention.purge_file(row.file_id, by=admin, reason="SAMPLE", today=PAID)
    retention.start_clock(ref, "FinalPayment", PAID, by=lead, regulatory_years=3)
    with pytest.raises(retention.RetentionRefused, match="Administrator"):
        retention.purge_file(row.file_id, by=lead, reason="SAMPLE", today=date(2053, 1, 1))
    with pytest.raises(retention.RetentionRefused, match="retained until 2052-06-30"):
        retention.purge_file(row.file_id, by=admin, reason="SAMPLE", today=date(2052, 6, 30))
    with pytest.raises(retention.RetentionRefused, match="reason"):
        retention.purge_file(row.file_id, by=admin, reason=" ", today=date(2053, 1, 1))
    hold = retention.place_hold(ref, "SAMPLE audit", by=lead)
    with pytest.raises(retention.RetentionRefused, match="legal hold"):
        retention.purge_file(row.file_id, by=admin, reason="SAMPLE", today=date(2053, 1, 1))
    assert stored.exists() and not PurgeRecord.objects.exists()

    retention.release_hold(hold.hold_id, "SAMPLE audit closed", by=lead)
    late = date(2060, 1, 1)
    purged = retention.purge_file(row.file_id, by=admin, reason="SAMPLE period ended", today=late)
    assert not stored.exists() and BidFile.objects.filter(pk=row.file_id).exists()
    assert (purged.file_id, purged.purged_by) == (row.file_id, admin)
    assert AuditEvent.objects.filter(outcome="Allowed", detail__purged=True).count() == 1
    with pytest.raises(retention.RetentionRefused, match="already purged"):
        retention.purge_file(row.file_id, by=admin, reason="SAMPLE again", today=late)
    with pytest.raises(ValueError, match="never changed"):
        purged.save()
    with pytest.raises(ValueError, match="never deleted"):
        purged.delete()
