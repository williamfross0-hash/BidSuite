"""Bid records (design 7.4 bid and bid_routing, 4B bid-start rows, 4D.4 A; block B17a).

7.4: "the Django models in B17–B25 are authoritative; and every table also carries
created/updated user and timestamp columns." Writes go to the change log (B12a) with the
bid's id (audit_bid_ref). Bids are never deleted (11.6).

TODO(design): 7.4 "bid_type_confirmation TEXT REFERENCES approval_record": no
approval_record table exists yet (B08 left its model to core); the Contracts Lead's
confirmation is kept on the bid row (who, when, reason). Its evidence file is Unknown.
"""

import uuid
from enum import StrEnum
from typing import NoReturn

from django.db import models
from django.db.models import Q
from django.utils import timezone

from app.core.contracts import Designation
from app.estimating.contracts import (
    BidRole,
    BidType,
    FundingSource,
    ProcurementPhase,
    SetAside,
    SubcontractingPlan,
)
from app.rules.categories import InformationCategory
from app.rules.status import BidStatus

LIVE_BID = "LiveBid"  # 7.4 bid.mode CHECK (mode IN ('LiveBid'))


def _choices(enum: type[StrEnum]) -> list[tuple[str, str]]:
    return [(m.value, m.value) for m in enum]


class BidDeleteRefused(Exception):
    """Bid records are never deleted (11.6)."""


class Stamped(models.Model):
    """7.4: created/updated user and timestamp columns on every table."""

    created_by = models.ForeignKey("core.User", on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(default=timezone.now)
    updated_by = models.ForeignKey(
        "core.User", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True

    def delete(self, *args: object, **kwargs: object) -> NoReturn:
        raise BidDeleteRefused("bid records are never deleted")


class Bid(Stamped):
    """7.4 bid, with the 4B bid basics. bid_type is proposed from the routing (derived)
    and confirmed by the Contracts Lead (4D.4 A); until then it is unconfirmed."""

    bid_id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    bid_no = models.TextField(unique=True)  # TODO(design): bid_no format not stated (7.4)
    project_id = models.TextField()  # TODO(design): 7.4 project_id meaning not stated
    name = models.TextField()
    location = models.TextField()
    owner_agency = models.TextField()
    business_unit = models.ForeignKey(
        "core.BusinessUnit", on_delete=models.PROTECT, db_column="business_unit"
    )
    mode = models.TextField(default=LIVE_BID)
    procurement_phase = models.TextField(choices=_choices(ProcurementPhase))
    price_required_this_phase = models.BooleanField()
    due_utc = models.DateTimeField()
    due_tz = models.TextField()
    status = models.TextField(default=BidStatus.HOLD.value)
    role = models.TextField(choices=_choices(BidRole))
    derived_bid_type = models.TextField(choices=_choices(BidType))
    bid_type = models.TextField(choices=_choices(BidType))
    bid_type_reason = models.TextField(blank=True, default="")
    bid_type_confirmed_by = models.ForeignKey(
        "core.User", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    bid_type_confirmed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "bid"
        constraints = [
            models.CheckConstraint(condition=Q(mode=LIVE_BID), name="bid_mode_valid"),
            models.CheckConstraint(
                condition=Q(procurement_phase__in=[p.value for p in ProcurementPhase]),
                name="bid_phase_valid",
            ),
            models.CheckConstraint(
                condition=Q(status__in=[s.value for s in BidStatus]), name="bid_status_valid"
            ),
            models.CheckConstraint(
                condition=Q(role__in=[r.value for r in BidRole]), name="bid_role_valid"
            ),
            models.CheckConstraint(
                condition=Q(bid_type__in=[t.value for t in BidType])
                & Q(derived_bid_type__in=[t.value for t in BidType]),
                name="bid_type_valid",
            ),
            models.CheckConstraint(  # 4D.4 A: a change from the derived value needs a reason
                condition=Q(bid_type=models.F("derived_bid_type")) | ~Q(bid_type_reason=""),
                name="bid_type_change_reason",
            ),
            models.CheckConstraint(
                condition=Q(bid_type_confirmed_by__isnull=True, bid_type_confirmed_at__isnull=True)
                | Q(bid_type_confirmed_by__isnull=False, bid_type_confirmed_at__isnull=False),
                name="bid_type_confirmed_pair",
            ),
            models.CheckConstraint(condition=~Q(bid_no="") & ~Q(due_tz=""), name="bid_filled"),
        ]

    def __str__(self) -> str:
        return f"bid {self.bid_no}"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)

    @property
    def bid_type_confirmed(self) -> bool:
        return self.bid_type_confirmed_at is not None


class BidRouting(Stamped):
    """7.4 bid_routing (Appendix D1 Q1–Q4) and the 4D.4 A routing facts."""

    bid = models.OneToOneField(
        Bid, on_delete=models.PROTECT, primary_key=True, related_name="routing"
    )
    funding_source = models.TextField(choices=_choices(FundingSource))
    # TODO(design): 4D.4 A bid-type rule facts; 7.4 names no columns for them.
    defense_buyer = models.BooleanField()
    dfars_clauses = models.BooleanField()
    q1_buyer = models.TextField(blank=True, default="")
    q2_selection = models.TextField(blank=True, default="")
    q3_delivery = models.TextField(blank=True, default="")
    q3_ordering = models.TextField(blank=True, default="")
    q4_payment = models.TextField(blank=True, default="")
    evaluated_price_rule = models.TextField(blank=True, default="")  # "" = Unknown (4D.4 A)
    cpppc_flag = models.BooleanField(default=False)
    naics_code = models.TextField(blank=True, default="")
    set_aside_type = models.TextField(choices=_choices(SetAside), default=SetAside.UNKNOWN.value)
    subcontracting_plan_required = models.TextField(
        choices=_choices(SubcontractingPlan), default=SubcontractingPlan.NOT_VERIFIED.value
    )

    class Meta:
        db_table = "bid_routing"
        constraints = [
            models.CheckConstraint(
                condition=Q(funding_source__in=[f.value for f in FundingSource]),
                name="bid_routing_funding_valid",
            ),
            models.CheckConstraint(
                condition=Q(set_aside_type__in=[s.value for s in SetAside]),
                name="bid_routing_set_aside_valid",
            ),
            models.CheckConstraint(
                condition=Q(subcontracting_plan_required__in=[s.value for s in SubcontractingPlan]),
                name="bid_routing_subk_plan_valid",
            ),
        ]

    def __str__(self) -> str:
        return f"routing of bid {self.bid_id}"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


class BidTeamMember(Stamped):
    """4B "Bid team and designations for this bid". designation "" = team member only."""

    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="team")
    user = models.ForeignKey("core.User", on_delete=models.PROTECT, related_name="bid_teams")
    designation = models.TextField(blank=True, default="")

    class Meta:
        db_table = "bid_team_member"
        constraints = [
            models.CheckConstraint(
                condition=Q(designation__in=["", *[d.value for d in Designation]]),
                name="bid_team_designation_valid",
            ),
            models.UniqueConstraint(
                fields=["bid", "user", "designation"], name="bid_team_member_unique"
            ),
        ]

    def __str__(self) -> str:
        return f"bid {self.bid_id} team {self.user_id} {self.designation}".rstrip()

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


class BidCategory(Stamped):
    """4B "Information categories on the files" recorded for the bid (5.5)."""

    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="categories")
    category = models.TextField(choices=_choices(InformationCategory))

    class Meta:
        db_table = "bid_category"
        constraints = [
            models.CheckConstraint(
                condition=Q(category__in=[c.value for c in InformationCategory]),
                name="bid_category_valid",
            ),
            models.UniqueConstraint(fields=["bid", "category"], name="bid_category_unique"),
        ]

    def __str__(self) -> str:
        return f"bid {self.bid_id} category {self.category}"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)
