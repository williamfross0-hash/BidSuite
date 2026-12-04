"""The Bid block's BidFilesHook (B13a plan Q1; block B62a for AT-E21): who may open a
bid's files (4A: the bid's creator and team; Administrators refused until the 4A
read-only view, as on every bid page).

TODO(design): app/config/settings/base.py still names B13a's NoBids default
(BIDSUITE_BID_FILES), and app/config/ is outside B62a's allowed folders: until a reviewed
change sets BIDSUITE_BID_FILES = "app.estimating.bidfiles.EstimatingBidFiles", the
Documents page refuses every real bid (tests set it).
TODO(design): 4C / 5.5 data state and data-approval record for uploads: step 0's
approval is a StepApproval, not a B09 DataApprovalRecord, and the bid's information
categories are not mapped to a BidDataState yet; both return None here, so uploads stay
refused (as with NoBids) until the data-gate block supplies them.
"""

import uuid

from django.contrib.auth.models import AbstractBaseUser, AnonymousUser

from app.core.access import can_open_bid
from app.estimating.bids import DbBidTeam
from app.estimating.models import Bid
from app.rules.datagate import BidDataState, DataApprovalRecord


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
        return None

    def approval(self, bid_ref: str) -> DataApprovalRecord | None:
        return None
