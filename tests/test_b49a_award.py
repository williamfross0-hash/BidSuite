"""B49a: award and contract setup and gate G-14 (design 7.12, 5.3, 4D.5 G-14).

Done when (B49a part): AT-A1, Initial Build cannot start until the award setup is
accepted; an unapproved difference between the award and the submitted version keeps it
open (test_at_a1_award_setup). SAMPLE data only.
"""

from datetime import date
from decimal import Decimal

import pytest
from test_b18a_steps import Team
from test_b18a_steps import team as team
from test_b19a_grids import _doc, _file
from test_b42a_purchasing import _takeoff
from test_b61b_phases import _submitted

from app.estimating import award, transitions
from app.estimating.award import AwardRefused
from app.estimating.models import AwardArea, AwardObligationKind, AwardSetup, Bid
from app.purchasing.contracts import PurchasingStartRefused
from app.purchasing.initialbuild import start_purchasing
from app.purchasing.models import PurchasingWorkbook
from app.rules.contracts import Marker
from app.rules.tracked import Tracked, TrackedDate

pytestmark = pytest.mark.django_db


def _awarded(team: Team, bid_no: str) -> Bid:
    """A submitted SAMPLE bid moved to AWARDED through 5.3 with its notice file."""
    bid, notice = _submitted(team, bid_no)
    transitions.record_outcome(
        bid, awarded=True, notice_file_id=str(notice.file_id), by=team.manager
    )
    bid.refresh_from_db()
    return bid


def _award_doc(bid: Bid, team: Team) -> str:
    _doc(
        bid,
        "D-900",
        _file(bid, "SAMPLE-award.pdf", team.estimator),
        team.estimator,
        title="SAMPLE contract award",
    )
    return "D-900"


def test_at_a1_award_setup(team: Team) -> None:
    """AT-A1: Initial Build cannot start until the award setup is accepted; an unapproved
    difference between the award and the submitted version keeps it open."""
    bid = _awarded(team, "SAMPLE-B49A-A1")
    line = _takeoff(bid, team)
    setup = award.setup_of(bid)
    assert setup is not None and setup.version.status == "AWARDED"  # opened by the award
    start = str(team.estimator.pk)
    with pytest.raises(PurchasingStartRefused, match="G-14"):
        start_purchasing(bid.bid_id, by=start)

    award.link_award_document(bid, _award_doc(bid, team), by=team.estimator)
    diff = award.add_difference(
        bid,
        by=team.estimator,
        area=AwardArea.PRICE,
        bid_line="SAMPLE line 0001",
        submitted="SAMPLE 1,000.00",
        awarded="SAMPLE 950.00",
        owner=team.estimator,
        price_differs=True,
    )
    award.accept_terms(bid, by=team.lead)
    open_state = award.state(bid)
    assert not open_state.accepted and open_state.open_differences == (diff.diff_no,)
    with pytest.raises(AwardRefused, match="Differences not approved: 1"):
        award.accept(bid, by=team.manager)

    award.approve_difference(bid, diff.diff_no, by=team.manager, designation="Bid Manager")
    with pytest.raises(AwardRefused, match="Differences not approved: 1"):  # price differs
        award.accept(bid, by=team.manager)
    with pytest.raises(PurchasingStartRefused, match="Differences not approved: 1"):
        start_purchasing(bid.bid_id, by=start)
    assert not PurchasingWorkbook.objects.filter(bid=bid).exists()

    award.approve_difference(bid, diff.diff_no, by=team.pricing, designation="Pricing Approver")
    with pytest.raises(AwardRefused, match="Bid Manager"):
        award.accept(bid, by=team.estimator)
    award.accept(bid, by=team.manager)
    assert award.state(bid).accepted
    result = start_purchasing(bid.bid_id, by=start)
    assert line.item_id in {m.item_id for m in result.added}
    with pytest.raises(AwardRefused, match="accepted"):  # later changes are 7.13's
        award.add_difference(
            bid,
            by=team.estimator,
            area=AwardArea.SCOPE,
            submitted="a",
            awarded="b",
            owner=team.estimator,
            price_differs=False,
        )


def test_b49a_setup_records_and_approval_rules(team: Team) -> None:
    """7.12 record: contract number/type, key dates and LD rate (Not verified without a
    citation), bonds and insurance with cited due dates, designation checks, terms again
    after a change, and the setup opens only on AWARDED."""
    bid = _awarded(team, "SAMPLE-B49A-2")
    assert AwardSetup.objects.filter(bid=bid).count() == 1
    with pytest.raises(AwardRefused, match="document register"):
        award.link_award_document(bid, "D-404", by=team.estimator)
    with pytest.raises(AwardRefused, match="bid team"):
        award.link_award_document(bid, "D-900", by=team.outsider)
    award.link_award_document(bid, _award_doc(bid, team), by=team.estimator)

    cited = TrackedDate(date(2027, 1, 4), Marker.NONE, "D-900 p.2")
    setup = award.set_contract(
        bid,
        by=team.lead,
        contract_number="SAMPLE-C-0001",
        contract_type="SAMPLE firm fixed",
        dates={
            "notice_to_proceed": cited,
            "contract_completion": TrackedDate(date(2027, 9, 30), Marker.NONE),
        },
        ld_rate=Tracked(Decimal("250"), Marker.NONE, "D-900 p.7"),
        ld_rate_basis="per calendar day",
    )
    rate: Tracked = setup.ld_rate  # type: ignore[assignment]
    assert setup.contract_number == "SAMPLE-C-0001" and rate.value == Decimal("250")
    ntp: TrackedDate = setup.notice_to_proceed  # type: ignore[assignment]
    done: TrackedDate = setup.contract_completion  # type: ignore[assignment]
    assert ntp.marker is Marker.NONE and done.marker is Marker.NOT_VERIFIED  # no citation
    start: TrackedDate = setup.contract_start  # type: ignore[assignment]
    assert start.marker is Marker.UNKNOWN

    bond = award.add_obligation(
        bid,
        by=team.estimator,
        kind=AwardObligationKind.PERFORMANCE_BOND,
        form="SF 25",
        due=TrackedDate(date(2027, 1, 14), Marker.NONE),
    )
    due: TrackedDate = bond.due  # type: ignore[assignment]
    assert due.marker is Marker.NOT_VERIFIED  # Not verified until cited from the contract
    with pytest.raises(AwardRefused, match="kind"):
        award.add_obligation(bid, by=team.estimator, kind="Bid bond", due=cited)

    with pytest.raises(AwardRefused, match="Contracts Lead"):
        award.accept_terms(bid, by=team.manager)
    award.accept_terms(bid, by=team.lead)
    award.set_contract(bid, by=team.lead, contract_type="SAMPLE unit price")  # terms changed
    with pytest.raises(AwardRefused, match="Contract terms not accepted"):
        award.accept(bid, by=team.manager)
    diff = award.add_difference(
        bid,
        by=team.estimator,
        area=AwardArea.SCOPE,
        submitted="SAMPLE A",
        awarded="SAMPLE A and B",
        owner=team.lead,
        price_differs=False,
    )
    with pytest.raises(AwardRefused, match="only when the price differs"):
        award.approve_difference(bid, diff.diff_no, by=team.pricing, designation="Pricing Approver")
    with pytest.raises(AwardRefused, match="Bid Manager designation"):
        award.approve_difference(bid, diff.diff_no, by=team.estimator, designation="Bid Manager")
    with pytest.raises(AwardRefused, match="owner"):
        award.add_difference(
            bid,
            by=team.estimator,
            area=AwardArea.SCOPE,
            submitted="a",
            awarded="b",
            owner=team.outsider,
            price_differs=False,
        )
    award.approve_difference(bid, diff.diff_no, by=team.manager, designation="Bid Manager")
    award.accept_terms(bid, by=team.lead)
    assert award.accept(bid, by=team.manager).accepted_by == team.manager

    lost, notice = _submitted(team, "SAMPLE-B49A-3")
    transitions.record_outcome(
        lost, awarded=False, notice_file_id=str(notice.file_id), by=team.manager
    )
    assert award.setup_of(lost) is None
    assert award.state(lost).reasons == ("No award setup: the bid has not been awarded",)
