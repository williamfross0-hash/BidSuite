"""Block B74a: prime contract closeout (7.12a, AT-A3) and the retention clock with legal hold
and purge (11.6, AT-RET1). SAMPLE data only; the FAR 4.703 period is a SAMPLE day count
verified against a SAMPLE baseline, not a reading of the regulation.
"""

from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from django.utils import timezone
from test_b18a_steps import Team, _bid
from test_b20a_estimate import team  # noqa: F401
from test_b26a_workbook import _req
from test_b42a_purchasing import _awarded
from test_b58a_regulatory import _baseline, _verify

from app.core import retention
from app.core.files import files_root
from app.core.models import (
    AuditEvent,
    BidFile,
    ClockBasis,
    HoldKind,
    LegalHold,
    PurgeRecord,
    RetentionClock,
    RetentionRefused,
)
from app.estimating import primeclose
from app.estimating.models import Bid, RegulatoryCheck
from app.estimating.primeclose import CloseoutRefused
from app.purchasing.models import PoPackage
from app.rules.contracts import Marker
from app.rules.status import PoStatus

pytestmark = pytest.mark.django_db
TODAY = timezone.localdate()
PAID = TODAY - timedelta(days=400)


@pytest.fixture(autouse=True)
def _files_root(settings: Any, tmp_path: Path) -> None:
    """Stored SAMPLE files go under a temporary files root (CI cannot write /srv)."""
    settings.BIDSUITE_FILES_ROOT = str(tmp_path)


def _stored(bid: Bid, name: str, people: Team) -> BidFile:
    """A SAMPLE file of the bid, written under the files root."""
    path = f"{bid.bid_id}/{name}"
    target = files_root() / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(b"SAMPLE")
    return BidFile.objects.create(bid_ref=str(bid.bid_id), name=name, revision=1,
                                  sha256="0" * 64, size=6, uploaded_by=str(people.estimator.pk),
                                  path=path)  # fmt: skip


def _closed_out(team: Team, bid_no: str) -> tuple[Bid, BidFile]:  # noqa: F811
    """An awarded SAMPLE bid with its closeout open and the final payment recorded."""
    bid = _awarded(_bid(team, bid_no))
    _req(bid, team, "R-FINAL", obligation="SAMPLE final report", due_phase="Performance")
    primeclose.open_checklist(bid, by=team.lead, req_ids=["R-FINAL"])
    evidence = _stored(bid, "SAMPLE-final-payment.pdf", team)
    primeclose.record_final_payment(bid, by=team.lead, paid_on=PAID, evidence=evidence)
    return bid, evidence


def test_at_a3_prime_closeout(team: Team) -> None:  # noqa: F811
    """AT-A3: closeout cannot be approved with an open package; recording the final payment
    date starts the retention clock."""
    bid = _awarded(_bid(team, "SAMPLE-B74A-A3"))
    _req(bid, team, "R-FINAL", obligation="SAMPLE final report", due_phase="Performance")
    _req(bid, team, "R-OFFER", obligation="SAMPLE offer form", due_phase="With Offer")
    with pytest.raises(CloseoutRefused, match="Contracts Lead"):
        primeclose.open_checklist(bid, by=team.estimator, req_ids=["R-FINAL"])
    with pytest.raises(CloseoutRefused, match="R-OFFER"):
        primeclose.open_checklist(bid, by=team.lead, req_ids=["R-OFFER"])
    primeclose.open_checklist(bid, by=team.lead, req_ids=["R-FINAL"])
    assert [(r.item, r.req_id, r.result) for r in primeclose.rows(bid)] == [
        ("SAMPLE final report", "R-FINAL", "Open"),
        (primeclose.PACKAGES_ROW, "", "Open"),
    ]
    seeded = RegulatoryCheck.objects.get(bid=bid, citation=primeclose.RETENTION_CHECK)
    assert seeded.subject_type == "DayCount" and seeded.applies == "Not verified"

    package = PoPackage.objects.create(bid=bid, package_id="PO-SAMPLE-74", kind="PO",
                                       created_by=team.estimator)  # fmt: skip
    primeclose.decide(bid, 1, by=team.lead, result="Pass")
    with pytest.raises(CloseoutRefused, match="Not applicable needs a reason"):
        primeclose.decide(bid, 2, by=team.lead, result="Not applicable")
    with pytest.raises(CloseoutRefused, match="packages still open: PO-SAMPLE-74"):
        primeclose.decide(bid, 2, by=team.lead, result="Pass")
    primeclose.decide(bid, 2, by=team.lead, result="Not applicable", reason="SAMPLE")
    with pytest.raises(CloseoutRefused, match="packages still open: PO-SAMPLE-74"):
        primeclose.approve(bid, by=team.lead)  # the open package still blocks

    assert retention.clock(str(bid.bid_id)) is None
    evidence = _stored(bid, "SAMPLE-final-payment.pdf", team)
    with pytest.raises(CloseoutRefused, match="Contracts Lead"):
        primeclose.record_final_payment(bid, by=team.manager, paid_on=PAID, evidence=evidence)
    primeclose.record_final_payment(bid, by=team.lead, paid_on=PAID, evidence=evidence)
    clock = RetentionClock.objects.get(bid_ref=str(bid.bid_id))
    assert (clock.basis, clock.started_on, clock.evidence) == (
        ClockBasis.FINAL_PAYMENT,
        PAID,
        evidence,
    )
    with pytest.raises(CloseoutRefused, match="already recorded"):
        primeclose.record_final_payment(bid, by=team.lead, paid_on=TODAY, evidence=evidence)

    package.status = PoStatus.CLOSED.value
    package.save()
    primeclose.decide(bid, 2, by=team.lead, result="Pass")
    closeout = primeclose.approve(bid, by=team.lead)
    assert closeout.approved_by == team.lead and primeclose.problems(bid) == []
    with pytest.raises(CloseoutRefused, match="approved"):
        primeclose.decide(bid, 1, by=team.lead, result="Not applicable", reason="SAMPLE")


def test_at_ret1_retention_clock_and_legal_hold(team: Team) -> None:  # noqa: F811
    """AT-RET1: purge of a retained record before its clock ends is refused; a legal hold
    stops the clock until released with a reason."""
    bid, evidence = _closed_out(team, "SAMPLE-B74A-RET1")
    ref = str(bid.bid_id)
    assert retention.retained(evidence)
    company_end = retention.add_years(PAID, 25)  # Q33 "25 years"
    end = retention.retention_end(ref)
    assert (end.value, end.marker) == (company_end, Marker.NOT_VERIFIED)  # contract period

    with pytest.raises(RetentionRefused, match="Administrator"):
        retention.purge_file(evidence, by=team.lead, reason="SAMPLE")
    with pytest.raises(RetentionRefused, match="retained record: retention end date Not"):
        retention.purge_file(evidence, by=team.admin, reason="SAMPLE tidy-up")
    assert AuditEvent.objects.filter(outcome="Refused", detail__action="purge (11.6)").count() == 2

    _baseline(bid, team)
    check = RegulatoryCheck.objects.get(bid=bid, citation=primeclose.RETENTION_CHECK)
    _verify(check, team, verified_value="1095")  # SAMPLE day count
    assert retention.retention_end(ref).marker is Marker.NONE
    with pytest.raises(RetentionRefused, match=f"runs until {company_end.isoformat()}"):
        retention.purge_file(evidence, by=team.admin, reason="SAMPLE tidy-up")

    with pytest.raises(RetentionRefused, match="Contracts Lead"):
        retention.set_hold(ref, HoldKind.CLAIM, "SAMPLE claim", by=team.estimator)
    hold = retention.set_hold(ref, HoldKind.CLAIM, "SAMPLE claim", by=team.lead)
    assert retention.retention_end(ref).marker is Marker.UNKNOWN
    later = datetime(company_end.year + 1, 1, 2, tzinfo=ZoneInfo("UTC"))
    with pytest.raises(RetentionRefused, match="legal hold"):
        retention.purge_file(evidence, by=team.admin, reason="SAMPLE", at=later)
    with pytest.raises(RetentionRefused, match="with a reason"):
        retention.release_hold(hold, by=team.lead, reason=" ")
    with pytest.raises(RetentionRefused, match="never deleted"):
        hold.delete()

    past = LegalHold.objects.create(bid_ref=ref, kind=HoldKind.AUDIT, reason="SAMPLE audit",
                                    set_by=team.lead,
                                    set_at=timezone.now() - timedelta(days=100))  # fmt: skip
    retention.release_hold(hold, by=team.lead, reason="SAMPLE claim settled")
    retention.release_hold(past, by=team.lead, reason="SAMPLE audit closed")
    end = retention.retention_end(ref)
    assert end.value == company_end + timedelta(days=100)  # overlaps counted once
    with pytest.raises(RetentionRefused, match="already released"):
        retention.release_hold(past, by=team.lead, reason="again")

    other = _stored(bid, "SAMPLE-site-photo.jpg", team)  # not a retained record
    assert not retention.retained(other)
    record = retention.purge_file(other, by=team.admin, reason="SAMPLE duplicate photo")
    assert not (files_root() / other.path).exists() and BidFile.objects.filter(pk=other.pk)
    assert record.purged_by == team.admin
    after = datetime.combine(end.value, datetime.min.time(), ZoneInfo("UTC")) + timedelta(days=1)
    retention.purge_file(evidence, by=team.admin, reason="SAMPLE clock ended", at=after)
    assert PurgeRecord.objects.filter(file__bid_ref=ref).count() == 2
    with pytest.raises(RetentionRefused, match="already purged"):
        retention.purge_file(other, by=team.admin, reason="SAMPLE")
