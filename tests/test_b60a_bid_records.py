"""B60a: bid records – submission snapshot, independent review, per-prime versions and
price-cut requests (design 7.4e, 7.4 price_cut_request, C-7). SAMPLE data only.

Done when: test_at_r1_submission_snapshot, test_at_r2_independent_review and
test_at_v1_bid_versions_and_primes pass.
"""

from dataclasses import replace

import pytest
from django.db import DatabaseError, transaction
from test_b17c1_parties import _start
from test_b18a_steps import Team, _active, _through
from test_b19a_grids import _file
from test_b21a_markups import _priced_bid
from test_b21a_markups import team as team  # noqa: PLC0414
from test_b59a_pricing_inputs import _payment, _record
from test_b59c_new_version import INPUTS, LUMP, _approve_price
from test_b59c_new_version import stand_ins as stand_ins  # noqa: PLC0414

from app.core.contracts import Designation
from app.estimating import bidrecords, release
from app.estimating.bidrecords import RecordRefused
from app.estimating.contracts import BidRole, TeamAssignment
from app.estimating.models import (
    Bid,
    BidDeleteRefused,
    BidPrime,
    BidVersion,
    PriceCutRequest,
    ReviewRecord,
    SnapshotFrozen,
    SubmissionSnapshot,
)
from app.estimating.parties import PrimeEntry, start_parties
from app.estimating.versions import VersionRefused, new_version, start_prime_chain

PRIMES = [
    PrimeEntry("SAMPLE Prime Alpha", "SAMPLE mechanical piping"),
    PrimeEntry("SAMPLE Prime Bravo", "SAMPLE mechanical piping and insulation"),
]


def _sub_bid(team: Team, bid_no: str) -> Bid:
    """A SAMPLE subcontract bid offered to two primes, with B18a's bid team."""
    members = (
        TeamAssignment(str(team.reviewer.pk), Designation.SECOND_REVIEWER),
        TeamAssignment(str(team.pricing.pk), Designation.PRICING_APPROVER),
        TeamAssignment(str(team.official.pk), Designation.AUTHORIZED_OFFICIAL),
        TeamAssignment(str(team.lead.pk)),
    )
    start = replace(_start(team, BidRole.SUBCONTRACTOR, bid_no), team=members)
    return Bid.objects.get(bid_id=start_parties(start, by=str(team.estimator.pk), primes=PRIMES))


@pytest.mark.django_db
def test_at_r1_submission_snapshot(team: Team) -> None:
    """AT-R1 (7.4e): a submission snapshot cannot be modified or purged."""
    bid = _priced_bid(team, "SAMPLE-B60A-R1")
    package = _file(bid, "SAMPLE-package.zip", team.estimator)
    receipt = _file(bid, "SAMPLE-receipt.pdf", team.estimator)
    with pytest.raises(RecordRefused, match="Authorized Official"):
        bidrecords.freeze_snapshot(bid, str(package.file_id), by=team.estimator)
    snap = bidrecords.freeze_snapshot(
        bid, str(package.file_id), by=team.official, receipt_file_id=str(receipt.file_id)
    )
    version = release.latest_version(bid)
    assert version is not None and snap.version_id == version.pk
    assert snap.manifest_sha256 == package.sha256
    assert version.submitted_snapshot_attachment_id == str(package.file_id)
    with pytest.raises(RecordRefused, match="already has"):
        bidrecords.freeze_snapshot(bid, str(package.file_id), by=team.official)
    # Not modified: the model refuses a second save; the database refuses UPDATE.
    snap.manifest_sha256 = "0" * 64
    with pytest.raises(SnapshotFrozen):
        snap.save()
    rows = SubmissionSnapshot.objects.filter(pk=snap.pk)
    with pytest.raises(DatabaseError), transaction.atomic():
        rows.update(receipt_attachment_id="SAMPLE-other")
    # Not purged: the model refuses delete(); the database refuses DELETE.
    with pytest.raises(BidDeleteRefused):
        snap.delete()
    with pytest.raises(DatabaseError), transaction.atomic():
        rows._raw_delete(rows.db)
    kept = SubmissionSnapshot.objects.get(pk=snap.pk)
    assert (kept.manifest_sha256, kept.receipt_attachment_id) == (
        package.sha256,
        str(receipt.file_id),
    )


@pytest.mark.django_db
def test_at_r2_independent_review(team: Team) -> None:
    """AT-R2 (7.4e): a review record by the preparer is rejected."""
    bid = _priced_bid(team, "SAMPLE-B60A-R2")  # T5 line prepared by team.estimator
    scope = "SAMPLE quantities, extensions, rates, coverage, schedule, top items"
    with pytest.raises(RecordRefused, match="prepared"):
        bidrecords.record_review(bid, by=team.estimator, scope_checked=scope, result="Accepted")
    version = release.latest_version(bid)
    assert version is not None
    # The database refuses it too, whatever path writes the row.
    with pytest.raises(DatabaseError), transaction.atomic():
        ReviewRecord.objects.create(
            bid=bid,
            version=version,
            reviewer=str(team.estimator.pk),
            scope_checked=scope,
            result="Accepted",
            review_date=version.created_at.date(),
            created_by=team.estimator,
        )
    assert not ReviewRecord.objects.filter(bid=bid).exists()
    review = bidrecords.record_review(
        bid, by=team.reviewer, scope_checked=scope, result="ReturnToSteps4to6",
        findings="SAMPLE top item rate not sourced",
    )  # fmt: skip
    assert (review.reviewer, review.version_id) == (str(team.reviewer.pk), version.pk)
    with pytest.raises(RecordRefused, match="result"):
        bidrecords.record_review(bid, by=team.reviewer, scope_checked=scope, result="OK")


@pytest.mark.django_db
def test_at_v1_bid_versions_and_primes(team: Team, stand_ins: None) -> None:
    """AT-V1 (7.4): a negotiated revision creates a new bid_version with its own status and
    approvals; two primes on one subcontract bid keep separate versions; a price-cut
    request cannot be decided without a Pricing Approver record."""
    # 1. A negotiated revision: own status, own (price) approval.
    bid = _priced_bid(team, "SAMPLE-B60A-V1")
    _payment(bid, LUMP)
    _record(bid, team, LUMP, INPUTS)
    _through(team, bid, 5)
    assert _approve_price(team, bid)
    old = release.latest_version(bid)
    assert old is not None
    BidVersion.objects.filter(pk=old.pk).update(status="SUBMITTED")  # SAMPLE: submitted
    new = new_version(
        bid, "NegotiatedRevision", by=team.estimator, detail="SAMPLE negotiation"
    ).version
    old.refresh_from_db()
    assert (old.status, new.status, new.parent_version_id) == ("SUBMITTED", "HOLD", old.pk)
    assert _active(bid, 7) == []  # the old version's price approval does not carry over
    assert _approve_price(team, bid)

    # 2. Two primes, two separate version chains.
    sub = _sub_bid(team, "SAMPLE-B60A-V1-SUB")
    alpha, bravo = (BidPrime.objects.get(bid=sub, prime_name=p.prime_name) for p in PRIMES)
    with pytest.raises(VersionRefused, match="no version chain"):
        new_version(sub, "BAFO", by=team.estimator, detail="SAMPLE BAFO", prime=alpha)
    a1 = start_prime_chain(sub, alpha, by=team.estimator)
    b1 = start_prime_chain(sub, bravo, by=team.estimator)
    with pytest.raises(VersionRefused, match="already has"):
        start_prime_chain(sub, alpha, by=team.estimator)
    a2 = new_version(
        sub, "NegotiatedRevision", by=team.estimator, detail="SAMPLE Alpha", prime=alpha
    ).version
    b2 = new_version(sub, "BAFO", by=team.estimator, detail="SAMPLE Bravo", prime=bravo).version
    a3 = new_version(sub, "BAFO", by=team.estimator, detail="SAMPLE Alpha 2", prime=alpha).version
    chain = {
        p.prime_name: list(
            BidVersion.objects.filter(bid=sub, bid_prime=p)
            .order_by("seq")
            .values_list("pk", "parent_version_id")
        )
        for p in (alpha, bravo)
    }
    assert chain[alpha.prime_name] == [(a1.pk, None), (a2.pk, a1.pk), (a3.pk, a2.pk)]
    assert chain[bravo.prime_name] == [(b1.pk, None), (b2.pk, b1.pk)]
    assert len({v.seq for v in (a1, b1, a2, b2, a3)}) == 5

    # 3. A price-cut request needs the Pricing Approver's record to be decided.
    letter = _file(sub, "SAMPLE-price-cut-decision.pdf", team.estimator)
    cut = bidrecords.record_price_cut(alpha, "SAMPLE prime asks for 3 % off", by=team.estimator)
    assert (cut.decision, cut.version_id, cut.decision_approval_id) == ("Pending", a3.pk, None)
    for who in (team.estimator, team.official):
        with pytest.raises(RecordRefused, match="Pricing Approver"):
            bidrecords.decide_price_cut(cut, "Rejected", str(letter.file_id), by=who)
    with pytest.raises(DatabaseError), transaction.atomic():  # the 7.4 CHECK
        PriceCutRequest.objects.filter(pk=cut.pk).update(decision="Accepted")
    with pytest.raises(RecordRefused, match="evidence"):
        bidrecords.decide_price_cut(cut, "Rejected", "999999", by=team.pricing)
    done = bidrecords.decide_price_cut(
        cut, "Countered", str(letter.file_id), by=team.pricing, basis="SAMPLE scope reduced"
    )
    assert done.decision_approval is not None
    record = done.decision_approval
    assert (record.action, record.designation, record.person) == (
        "Price-cut request decision",
        "Pricing Approver",
        team.pricing,
    )
    assert (record.version_id, record.evidence_id) == (a3.pk, letter.pk)
    with pytest.raises(RecordRefused, match="already decided"):
        bidrecords.decide_price_cut(done, "Accepted", str(letter.file_id), by=team.pricing)
