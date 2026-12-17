"""The Bid block's BidFilesHook (B13a plan Q1; block B62a for AT-E21): who may open a
bid's files (4A: the bid's creator and team; Administrators refused until the 4A
read-only view, as on every bid page).

B86: the bid's data state and data-approval record (5.5) come from app.ai.dataapproval
(the bid's categories, its connector and the C1 to C7 ticks; the Compliance Officer's
approval), so uploads go ahead once the bid's data handling is approved and not stale.
"""

import uuid

from django.contrib.auth.models import AbstractBaseUser, AnonymousUser

from app.core.access import can_open_bid
from app.estimating.bids import DbBidTeam
from app.estimating.models import Bid
from app.rules.datagate import BidDataState, DataApprovalRecord


def _bid(bid_ref: str) -> Bid | None:
    try:
        bid_id = uuid.UUID(bid_ref)
    except ValueError:
        return None
    return Bid.objects.filter(bid_id=bid_id).first()


class EstimatingBidFiles:
    """Satisfies app.core.files.BidFilesHook. bid_ref is str(bid_id)."""

    def can_open(self, user: AbstractBaseUser | AnonymousUser, bid_ref: str) -> bool:
        try:
            bid_id = uuid.UUID(bid_ref)
        except ValueError:
            return False
        creator = Bid.objects.filter(bid_id=bid_id).values_list("created_by_id", flat=True).first()
        if creator is None:
            return False
        return can_open_bid(user, str(creator), bid_ref, DbBidTeam())

    def data_state(self, bid_ref: str) -> BidDataState | None:
        from app.ai import dataapproval

        bid = _bid(bid_ref)
        return None if bid is None else dataapproval.state(bid)

    def approval(self, bid_ref: str) -> DataApprovalRecord | None:
        from app.ai import dataapproval

        bid = _bid(bid_ref)
        return None if bid is None else dataapproval.record(bid)
