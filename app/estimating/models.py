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
from typing import Any, NoReturn

from django.db import models
from django.db.models import F, Q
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
from app.rules.contracts import Marker
from app.rules.fields import TrackedDateField, TrackedField
from app.rules.status import BidStatus
from app.rules.tracked import Tracked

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


# 7.7 step 2 "the documented method (stored on the bid)" (B136); "" = typed per bid line.
ALLOC_METHODS = ("In proportion to Estimate Cost Rollup",)


class Bid(Stamped):
    """7.4 bid, with the 4B bid basics. bid_type is proposed from the routing (derived)
    and confirmed by the Contracts Lead (4D.4 A); until then it is unconfirmed."""

    bid_id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    bid_no = models.TextField(unique=True)  # TODO(design): bid_no format not stated (7.4)
    project_id = models.TextField()  # TODO(design): 7.4 project_id meaning not stated
    name = models.TextField()
    alloc_method = models.TextField(blank=True, default="")  # 7.7 step 2, ALLOC_METHODS
    location = models.TextField()
    owner_agency = models.TextField()
    business_unit = models.ForeignKey(
        "core.BusinessUnit", on_delete=models.PROTECT, db_column="business_unit"
    )
    mode = models.TextField(default=LIVE_BID)
    # 6.3 / 11.2a (B82b1): set when a practice bid is created and never changed (migration
    # trigger bid_practice_fixed); a practice bid holds SAMPLE data only.
    is_practice = models.BooleanField(default=False)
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


class CurrentTeam(models.Manager["BidTeamMember"]):
    """Team rows still in force: a removed person no longer opens the bid (4A, B170)."""

    def get_queryset(self) -> models.QuerySet[BidTeamMember]:
        return super().get_queryset().filter(removed_at__isnull=True)


class BidTeamMember(Stamped):
    """4B "Bid team and designations for this bid". designation "" = team member only.

    A removed row is kept with who, when and why (B170). objects and bid.team give current
    rows only; everyone gives all. A join through Bid (team__...) must filter removed_at."""

    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="team")
    user = models.ForeignKey("core.User", on_delete=models.PROTECT, related_name="bid_teams")
    designation = models.TextField(blank=True, default="")
    added_reason = models.TextField(blank=True, default="")
    removed_at = models.DateTimeField(null=True, blank=True)
    removed_by = models.ForeignKey(
        "core.User", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    removed_reason = models.TextField(blank=True, default="")

    objects = CurrentTeam()
    everyone = models.Manager["BidTeamMember"]()

    class Meta:
        db_table = "bid_team_member"
        constraints = [
            models.CheckConstraint(
                condition=Q(removed_at__isnull=True, removed_by__isnull=True, removed_reason="")
                | (Q(removed_at__isnull=False, removed_by__isnull=False) & ~Q(removed_reason="")),
                name="bid_team_removed_filled",
            ),
            models.CheckConstraint(
                condition=Q(designation__in=["", *[d.value for d in Designation]]),
                name="bid_team_designation_valid",
            ),
            models.UniqueConstraint(
                fields=["bid", "user", "designation"],
                condition=Q(removed_at__isnull=True),
                name="bid_team_member_unique",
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


class BidPrime(Stamped):
    """7.4 bid_prime: for a subcontract bid, each prime and the scope offered to it (4B).

    TODO(design): 7.4 "FOREIGN KEY (bid_id, prime_subcontract_form_doc_id) REFERENCES
    document(bid_id, doc_id)": the T2 document table (7.4c) is not built; the column is
    kept without its composite key. The attachment columns and submission_status (no
    values listed in 7.4) are not asked at bid start and stay empty.
    """

    bid_prime_id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="primes")
    prime_name = models.TextField()
    scope_offered = models.TextField()
    prime_subcontract_form_doc_id = models.TextField(blank=True, default="")  # noqa: DJ001 (7.4 DDL)
    scope_letter_attachment_id = models.TextField(blank=True, default="")  # noqa: DJ001 (7.4 DDL)
    flowdown_review_attachment_id = models.TextField(blank=True, default="")  # noqa: DJ001 (7.4 DDL)
    submission_status = models.TextField(blank=True, default="")  # noqa: DJ001 (7.4 DDL)

    class Meta:
        db_table = "bid_prime"
        constraints = [
            models.CheckConstraint(
                condition=~Q(prime_name="") & ~Q(scope_offered=""), name="bid_prime_filled"
            ),
            models.UniqueConstraint(fields=["bid", "prime_name"], name="bid_prime_unique"),
        ]

    def __str__(self) -> str:
        return f"bid {self.bid_id} prime {self.prime_name}"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


class JvDetail(Stamped):
    """7.4 jv_detail: for a JV bid, the JV legal name and registration and the managing
    and signing partner (4B). Blank text = Unknown.

    TODO(design): 7.4 agreement_doc_id "REFERENCES document(bid_id, doc_id)": no T2
    document table yet; agreement and joint bond/insurance evidence columns stay empty.
    """

    bid = models.OneToOneField(
        Bid, on_delete=models.PROTECT, primary_key=True, related_name="jv_detail"
    )
    jv_legal_name = models.TextField()
    jv_registration = models.TextField(blank=True, default="")
    agreement_doc_id = models.TextField(blank=True, default="")  # noqa: DJ001 (7.4 DDL)
    managing_partner = models.TextField()
    signing_partner = models.TextField()
    joint_bond_evidence_attachment_id = models.TextField(blank=True, default="")  # noqa: DJ001 (7.4 DDL)
    joint_insurance_evidence_attachment_id = models.TextField(blank=True, default="")  # noqa: DJ001 (7.4 DDL)

    class Meta:
        db_table = "jv_detail"
        constraints = [
            models.CheckConstraint(
                condition=~Q(jv_legal_name="") & ~Q(managing_partner="") & ~Q(signing_partner=""),
                name="jv_detail_filled",
            ),
        ]

    def __str__(self) -> str:
        return f"JV detail of bid {self.bid_id}"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


class JvPartner(Stamped):
    """7.4 jv_partner, key (bid_id, partner): share (Tracked fraction 0–1), work and risk
    split, registration_verified. Blank text and a blank share = Unknown, never zero.

    TODO(design): 7.4/4B give no rule that shares total 100 % and no values for
    registration_verified (free text); neither is enforced.
    """

    pk = models.CompositePrimaryKey("jv", "partner")
    jv = models.ForeignKey(
        JvDetail, on_delete=models.PROTECT, db_column="bid_id", related_name="partners"
    )
    partner = models.TextField()
    share = TrackedField()
    work_split = models.TextField(blank=True, default="")
    risk_split = models.TextField(blank=True, default="")
    registration_verified = models.TextField(blank=True, default="")

    class Meta:
        db_table = "jv_partner"
        constraints = [
            models.CheckConstraint(condition=~Q(partner=""), name="jv_partner_filled"),
            models.CheckConstraint(  # entered as a percent, stored as a fraction (B15c3b)
                condition=Q(share_value__isnull=True)
                | (Q(share_value__gt=0) & Q(share_value__lte=1)),
                name="jv_partner_share_range",
            ),
        ]

    def __str__(self) -> str:
        return f"bid {self.jv_id} JV partner {self.partner}"

    def share_text(self) -> str:
        """The share as a percent, or its marker (Unknown) when there is no value."""
        share: Tracked = getattr(self, "share")  # noqa: B009 (mypy does not see the property)
        value = share.value
        if value is None:
            return str(share.marker.value)
        return f"{(value * 100).normalize():f} %"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.jv_id)


class VersionReason(StrEnum):
    """7.4 bid_version.reason CHECK values."""

    INITIAL = "Initial"
    PHASE1 = "Phase1"
    PHASE2 = "Phase2"
    NEGOTIATED_REVISION = "NegotiatedRevision"
    BAFO = "BAFO"
    POST_CLOSING_CORRECTION = "PostClosingCorrection"
    WITHDRAWAL = "Withdrawal"


PHASE_OUTCOMES = ("Shortlisted", "NotShortlisted", "Unknown")  # 7.3a.6


class BidVersion(Stamped):
    """7.4 bid_version (block B17c2a): the Initial row (seq 1, HOLD) is made at bid start.

    TODO(design): 7.4 price_approval_id "REFERENCES approval_record": no approval_record
    table yet; the column and the two attachment columns are kept empty. bid_prime_id
    ("one version chain per prime") stays null until per-prime versions are built.
    """

    version_id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="versions")
    seq = models.PositiveIntegerField()
    parent_version = models.ForeignKey(
        "self", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    reason = models.TextField(choices=_choices(VersionReason))
    bid_prime = models.ForeignKey(
        BidPrime, on_delete=models.PROTECT, null=True, blank=True, related_name="versions"
    )
    status = models.TextField(default=BidStatus.HOLD.value)  # 5.3 machine runs per version
    price_approval_id = models.TextField(blank=True, default="")
    submitted_snapshot_attachment_id = models.TextField(blank=True, default="")
    receipt_attachment_id = models.TextField(blank=True, default="")
    # Extension (B25a): 5.3 "AWARDED/NOT AWARDED only with an attached notice or
    # tabulation"; 7.4 bid_version has no column for it. TODO(design).
    outcome_attachment_id = models.TextField(blank=True, default="")
    # 7.3a.6 (B61a). A new row inherits the parent version's phase and price_required, the
    # Initial row the bid's (save()); "Start next phase" (B61b) sets them for Phase 2.
    procurement_phase = models.TextField(
        choices=_choices(ProcurementPhase), default=ProcurementPhase.SEALED_BID.value
    )
    price_required = models.BooleanField()  # 4D price_required_this_phase
    price_required_confirmed_req_id = models.TextField(blank=True, default="")  # T1 row
    phase_outcome = models.TextField(null=True, blank=True)  # noqa: DJ001 (7.3a.6 nullable)
    phase_outcome_doc_id = models.TextField(blank=True, default="")

    class Meta:
        db_table = "bid_version"
        constraints = [
            models.CheckConstraint(
                condition=Q(procurement_phase__in=[p.value for p in ProcurementPhase]),
                name="bid_version_phase_valid",
            ),
            models.CheckConstraint(
                condition=Q(phase_outcome__isnull=True) | Q(phase_outcome__in=PHASE_OUTCOMES),
                name="bid_version_phase_outcome_valid",
            ),
            models.UniqueConstraint(fields=["bid", "seq"], name="bid_version_seq_unique"),
            models.CheckConstraint(
                condition=Q(reason__in=[r.value for r in VersionReason]),
                name="bid_version_reason_valid",
            ),
            models.CheckConstraint(
                condition=Q(status__in=[s.value for s in BidStatus]),
                name="bid_version_status_valid",
            ),
        ]

    def __str__(self) -> str:
        return f"bid {self.bid_id} version {self.seq} ({self.reason})"

    def save(self, *args: Any, **kwargs: Any) -> None:
        if self._state.adding and self.price_required is None:
            parent = self.parent_version
            if parent is not None:
                self.procurement_phase = parent.procurement_phase
                self.price_required = parent.price_required
                self.price_required_confirmed_req_id = parent.price_required_confirmed_req_id
            else:
                self.procurement_phase = self.bid.procurement_phase
                self.price_required = self.bid.price_required_this_phase
        super().save(*args, **kwargs)

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


SCOPES = ("Company", "Bid", "BidVersion")
ASKED_AT = ("Install", "CompanySettings", "BidStart", "Step")
GATES = ("Blocks", "Warns", "None")
PROVENANCE = (
    "CompanyDefault",
    "UserEntered",
    "DocumentExtracted",
    "AIProposedAccepted",
    "CopiedFromBid",
)


class CaptureField(models.Model):
    """4D.6 capture_field: which field, where captured, which step needs it (seeded)."""

    field_key = models.TextField(primary_key=True)
    label = models.TextField()
    scope = models.TextField()
    storage = models.TextField()  # table.column the value lives in
    data_type = models.TextField()
    required_rule = models.TextField(blank=True, default="")
    default_rule = models.TextField(blank=True, default="")
    validation_rule = models.TextField(blank=True, default="")
    asked_at = models.TextField()
    needed_by_step = models.IntegerField(null=True, blank=True)
    gate = models.TextField(blank=True, default="")
    owner_designation = models.TextField(blank=True, default="")
    ai_extractable = models.BooleanField(default=False)
    ai_task_id = models.TextField(blank=True, default="")
    source_cite = models.TextField()

    class Meta:
        db_table = "capture_field"
        constraints = [
            models.CheckConstraint(condition=Q(scope__in=SCOPES), name="capture_field_scope"),
            models.CheckConstraint(condition=Q(asked_at__in=ASKED_AT), name="capture_field_asked"),
            models.CheckConstraint(
                condition=Q(gate="") | Q(gate__in=GATES), name="capture_field_gate"
            ),
        ]

    def __str__(self) -> str:
        return self.field_key


class BidCaptureValue(Stamped):
    """4D.6 bid_capture_value, key (bid_id, version_id, field_key). Snapshot rows from
    company settings carry provenance CompanyDefault; value_json keeps each value with
    its marker, source and as-of, so Unknown stays Unknown (5.1, 4D.6 versioning rule).

    TODO(design): 4D.6 approval_id "REFERENCES approval_record" and entered_by integer:
    no approval_record table; approval_id kept empty, entered_by/at = created_by/at.
    """

    pk = models.CompositePrimaryKey("bid", "version", "field")
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="capture_values")
    version = models.ForeignKey(BidVersion, on_delete=models.PROTECT, related_name="capture_values")
    field = models.ForeignKey(
        CaptureField, on_delete=models.PROTECT, db_column="field_key", related_name="+"
    )
    value_json = models.JSONField()
    marker = models.TextField(blank=True, default="")
    provenance = models.TextField()
    source_ref = models.TextField(blank=True, default="")
    as_of = models.DateField(null=True, blank=True)
    override_reason = models.TextField(blank=True, default="")
    approval_id = models.TextField(blank=True, default="")

    class Meta:
        db_table = "bid_capture_value"
        constraints = [
            models.CheckConstraint(
                condition=Q(provenance__in=PROVENANCE), name="bid_capture_value_provenance"
            ),
            models.CheckConstraint(
                condition=Q(marker__in=[m.value for m in Marker]),
                name="bid_capture_value_marker",
            ),
        ]

    def __str__(self) -> str:
        return f"bid {self.bid_id} version {self.version_id} {self.field_id}"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


# --- typed bid-start snapshots (block B17c2b; 4D.6, 4D.3 "Bid labor rates", 4D.4 A) ---

TIER_SOURCE = "Company threshold tiers"
RATE_SOURCE = "Company rate card"
APPLIES = ("Yes", "No", "Not verified")
MATERIAL = ("Y", "N", "Unknown")


class BidThresholdTier(Stamped):
    """4D.6 bid_threshold_tier, key (bid_id, version_id, tier_no): the unit's approved tiers
    copied at bid start (provenance CompanyDefault). No rows = "materiality Unknown" (G-1).

    TODO(design): 4D.6 gives numeric(18,4) bounds without markers; kept as TrackedField
    (CLAUDE.md 5.1, as B15c1) so a Not applicable upper bound stays Not applicable.
    """

    pk = models.CompositePrimaryKey("bid", "version", "tier_no")
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="threshold_tiers")
    version = models.ForeignKey(
        BidVersion, on_delete=models.PROTECT, related_name="threshold_tiers"
    )
    tier_no = models.PositiveIntegerField()
    lower_amount = TrackedField()
    upper_amount = TrackedField()
    approver_designation = models.TextField()
    provenance = models.TextField(default="CompanyDefault")

    class Meta:
        db_table = "bid_threshold_tier"
        constraints = [
            models.CheckConstraint(
                condition=Q(provenance__in=PROVENANCE), name="bid_threshold_tier_provenance"
            ),
            models.CheckConstraint(
                condition=Q(approver_designation__in=[d.value for d in Designation]),
                name="bid_threshold_tier_designation",
            ),
        ]

    def __str__(self) -> str:
        return f"bid {self.bid_id} version {self.version_id} tier {self.tier_no}"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


class BidRate(Stamped):
    """The bid rate table (4D.3 "Bid labor rates"), key (bid_id, version_id, key): one row
    per labor classification copied from the company rate card in effect at bid start, with
    the company value kept beside it. No rows = rates Unknown.

    TODO(design): 4D.3 names no table or columns for the bid rate table (not in 4D.6 or
    7.4); bid_rate is the build choice approved at the B17c2b prompt. card_id is a plain
    number, not a foreign key, so the bid never reads the company card live (4D.6).
    TODO(design): 4D.3 bid-side rate changes (who, date, reason, source "Bid rate"),
    refresh (G-10), PD-10 wage floor and the full AT-C14 are later blocks.
    """

    pk = models.CompositePrimaryKey("bid", "version", "key")
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="rates")
    version = models.ForeignKey(BidVersion, on_delete=models.PROTECT, related_name="rates")
    kind = models.TextField(default="Labor")
    key = models.TextField()
    unit = models.TextField(blank=True, default="")
    base_rate = TrackedField()
    fringe = TrackedField()
    burden_pct = TrackedField()  # a fraction 0–1, as on the company card (B15c2 Q1)
    company_base_rate = TrackedField()
    company_fringe = TrackedField()
    company_burden_pct = TrackedField()
    source = models.TextField(default=RATE_SOURCE)
    card_name = models.TextField()
    card_id = models.BigIntegerField()
    as_of = models.DateField()

    class Meta:
        db_table = "bid_rate"
        constraints = [
            models.CheckConstraint(condition=Q(kind="Labor"), name="bid_rate_kind"),
            models.CheckConstraint(condition=~Q(key=""), name="bid_rate_key_filled"),
            *[
                models.CheckConstraint(
                    condition=Q(**{f"{n}_value__isnull": True}) | Q(**{f"{n}_value__gte": 0}),
                    name=f"bid_rate_{n}_not_negative",
                )
                for n in ("base_rate", "fringe", "company_base_rate", "company_fringe")
            ],
            *[
                models.CheckConstraint(
                    condition=Q(**{f"{n}_value__isnull": True})
                    | (Q(**{f"{n}_value__gte": 0}) & Q(**{f"{n}_value__lte": 1})),
                    name=f"bid_rate_{n}_range",
                )
                for n in ("burden_pct", "company_burden_pct")
            ],
        ]

    def __str__(self) -> str:
        return f"bid {self.bid_id} version {self.version_id} rate {self.key}"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


class BidTierOverride(Stamped):
    """4D.4 A material_threshold_override on one bid version, with the 4D.2 3 Bid Manager
    approval record (5.4 ApprovalRecord fields). Never edited or deleted: a later override
    replaces an earlier one (block B57b). tiers: [{"tier_no", "lower", "upper", "approver"}],
    amounts as text, upper "" = no upper limit.

    TODO(design): the capture_field row names storage bid_threshold_tier; the override is
    kept in its own table so the company snapshot stays beside it ("Never below the company
    table") and bid rows are never deleted. approval_record (5.4) is not built yet.
    """

    override_id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="tier_overrides")
    version = models.ForeignKey(BidVersion, on_delete=models.PROTECT, related_name="+")
    tiers = models.JSONField()
    reason = models.TextField()
    person = models.ForeignKey("core.User", on_delete=models.PROTECT, related_name="+")
    official_name = models.TextField()
    designation = models.TextField(default=Designation.BID_MANAGER.value)
    on = models.DateField()
    evidence = models.ForeignKey(
        "core.BidFile", on_delete=models.PROTECT, db_column="evidence_file", related_name="+"
    )

    class Meta:
        db_table = "bid_tier_override"
        constraints = [
            models.CheckConstraint(
                condition=Q(designation=Designation.BID_MANAGER.value),
                name="bid_tier_override_bid_manager",
            ),
            models.CheckConstraint(
                condition=~Q(reason="") & ~Q(official_name=""), name="bid_tier_override_filled"
            ),
        ]
        indexes = [models.Index(fields=["bid", "version"], name="bid_tier_override_idx")]

    def __str__(self) -> str:
        return f"bid {self.bid_id} threshold override by {self.person_id} on {self.on}"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


BASELINE_BASES = ("Codified FAR and DFARS", "Agency class deviation")  # 4D.4 D wording


class RegulationBaseline(Stamped):
    """4D.4 D regulation_baseline (block B58a): "Each bid version records
    regulation_baseline: the text the solicitation incorporates, either the codified FAR
    and DFARS or a named agency class deviation ... with its date, plus the clause dates the
    solicitation lists."

    TODO(design): 4D.6 defines no regulation_baseline table: its own table, one row per
    recording, never edited; the newest row of a version is its current baseline and a
    check made against an older one stays Not verified (app.estimating.regulatory).
    """

    baseline_id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="regulation_baselines")
    version = models.ForeignKey(
        BidVersion, on_delete=models.PROTECT, related_name="regulation_baselines"
    )
    basis = models.TextField()
    deviation = models.TextField(blank=True, default="")
    deviation_date = models.DateField(null=True, blank=True)
    clause_dates = models.TextField(blank=True, default="")
    source_ref = models.TextField()  # where the solicitation states it

    class Meta:
        db_table = "regulation_baseline"
        constraints = [
            models.CheckConstraint(
                condition=Q(basis__in=BASELINE_BASES), name="regulation_baseline_basis"
            ),
            models.CheckConstraint(
                condition=Q(basis="Codified FAR and DFARS")
                | (~Q(deviation="") & Q(deviation_date__isnull=False)),
                name="regulation_baseline_deviation",
            ),
            models.CheckConstraint(condition=~Q(source_ref=""), name="regulation_baseline_source"),
        ]

    def __str__(self) -> str:
        return f"bid {self.bid_id} regulation baseline: {self.basis} {self.deviation}".strip()

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


class RegulatoryCheck(Stamped):
    """4D.6 regulatory_check. B17c2b writes the size standard row (4D.4 A: "size_standard
    (copied from the company row for that NAICS, with its regulatory_check)"), one per
    version, only when the company row has one (citation NOT NULL).

    TODO(design): 4D.6 req_id, package_item_id and material are bid-level and not stated
    for the size standard; left blank ("" = not set).

    B58a: baseline (4D.4 D "Every regulatory_check records the baseline it was checked
    against") and alternate_reason (4D.4 D "the user records an alternate with a reason"
    for a url host not on the list) are extensions of the 4D.6 table.
    """

    check_id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="regulatory_checks")
    version = models.ForeignKey(
        BidVersion,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="regulatory_checks",
    )
    subject_type = models.TextField()
    citation = models.TextField()
    official_source = models.TextField(blank=True, default="")
    section = models.TextField(blank=True, default="")
    url = models.TextField(blank=True, default="")
    applies = models.TextField(default="Not verified")
    verified_value = models.TextField(blank=True, default="")
    rationale = models.TextField(blank=True, default="")
    checked_by = models.TextField(blank=True, default="")
    checked_date = models.DateField(null=True, blank=True)
    req_id = models.TextField(blank=True, default="")
    package_item_id = models.TextField(blank=True, default="")
    material = models.TextField(blank=True, default="")
    baseline = models.ForeignKey(
        RegulationBaseline,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="checks",
    )
    alternate_reason = models.TextField(blank=True, default="")

    class Meta:
        db_table = "regulatory_check"
        constraints = [
            models.CheckConstraint(condition=~Q(citation=""), name="regulatory_check_citation"),
            models.CheckConstraint(
                condition=Q(applies__in=APPLIES), name="regulatory_check_applies"
            ),
            models.CheckConstraint(
                condition=Q(material="") | Q(material__in=MATERIAL),
                name="regulatory_check_material",
            ),
            models.UniqueConstraint(
                fields=["version", "subject_type"],
                condition=Q(subject_type="Size standard"),
                name="regulatory_check_one_size_standard",
            ),
        ]

    def __str__(self) -> str:
        return f"bid {self.bid_id} {self.subject_type}: {self.citation}"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


# ---- Step engine (design 7.3, 7.3b, Appendix D3, 11.6 permission matrix; block B18a) ----


class StepState(models.TextChoices):
    """7.3 StepState."""

    NOT_STARTED = "not_started"
    IN_PROGRESS = "in_progress"
    AWAITING_APPROVAL = "awaiting_approval"
    ACCEPTED = "accepted"
    FAILED = "failed"
    REOPENED = "reopened"


class StepDefinition(models.Model):
    """7.3 StepDefinition, seeded from Appendix D3 and 7.3b (migration 0005).

    accountable_designation is the 11.6 permission-matrix name the engine checks;
    accountable_text keeps the D3 cell. start_after entries are "step:N", "decision:bid",
    "decision:price_approved", "status:SUBMITTED" or "output:<key>"; "a|b" means either.
    TODO(design): 7.3 "editable by Administrators": no edit page yet.
    """

    number = models.PositiveSmallIntegerField(primary_key=True)
    name = models.TextField()
    accountable_designation = models.TextField()
    accountable_text = models.TextField()
    ai_task = models.TextField()
    inputs = models.TextField()
    outputs = models.TextField()
    approval_evidence = models.TextField()
    acceptance_test_id = models.TextField()
    acceptance_test = models.TextField()
    failure_action = models.TextField()
    runs_parallel_with = models.JSONField(default=list)
    start_after = models.JSONField(default=list)
    required_before_price_approval = models.BooleanField()

    class Meta:
        db_table = "step_definition"
        constraints = [
            models.CheckConstraint(condition=Q(number__lte=10), name="step_definition_number"),
        ]

    def __str__(self) -> str:
        return f"Step {self.number} – {self.name}"


class BidStep(Stamped):
    """One step's state on one bid (7.3). Rows are made when a step is first touched."""

    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="steps")
    step = models.ForeignKey(StepDefinition, on_delete=models.PROTECT, related_name="+")
    state = models.TextField(choices=StepState.choices, default=StepState.NOT_STARTED)
    note = models.TextField(blank=True, default="")  # failure action or reopen reason

    class Meta:
        db_table = "bid_step"
        constraints = [
            models.UniqueConstraint(fields=["bid", "step"], name="bid_step_unique"),
            models.CheckConstraint(
                condition=Q(state__in=StepState.values), name="bid_step_state_valid"
            ),
        ]

    def __str__(self) -> str:
        return f"bid {self.bid_id} step {self.step_id} {self.state}"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


class ChangeTrigger(models.TextChoices):
    """7.3 reopen-rule triggers, plus the 7.3b step 7 failure."""

    ADDENDUM = "Addendum", "New addendum or SF 30 amendment"
    REVISED_DRAWING = "Revised drawing", "Revised drawing"
    LATE_QUOTE = "Late quote", "Late quote"
    WAGE_CHANGE = "Wage change", "Wage-decision modification"
    PRICE_CHANGE = "Price change", "Any change to the approved price"
    BID_TYPE_CHANGE = "Bid type change", "Bid type change (4D.4 A)"
    ELIGIBILITY_CHANGE = "Eligibility change", "Set-aside type or NAICS code corrected (4D.4 A)"
    STEP7_FAILURE = "Step 7 failure", "Step 7 failure: return to steps 4–6"


class ChangeEvent(Stamped):
    """A change that reopens steps (7.3 StepEngine.reopen); created_by recorded it.

    TODO(design): 7.3 "EST-13 proposes them and a person confirms": the AI proposal is
    not built; the person who records the event is the one who confirms it.
    """

    change_id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="changes")
    trigger = models.TextField(choices=ChangeTrigger.choices)
    detail = models.TextField()
    steps_reopened = models.JSONField(default=list)

    class Meta:
        db_table = "change_event"
        constraints = [
            models.CheckConstraint(
                condition=Q(trigger__in=ChangeTrigger.values), name="change_event_trigger_valid"
            ),
            models.CheckConstraint(condition=~Q(detail=""), name="change_event_detail_filled"),
        ]

    def __str__(self) -> str:
        return f"bid {self.bid_id} change {self.trigger}"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


class ApprovalAction(models.TextChoices):
    """What a step approval records (7.3, 7.3b step 7 parts 1 and 2)."""

    ACCEPT = "Accept"
    SECOND_REVIEW = "Second review"
    PRICE_APPROVAL = "Price approval"
    PRICE_FIRST = "Price approval, first of two"  # B120: the tier's approver still approves
    RECONCILIATION_DIFFERENCE = "Reconciliation difference"  # 7.7 step 5 (B24)


class StepApproval(Stamped):
    """A human approval on a bid step (5.4 ApprovalRecord fields; 11.6 evidence).

    Never deleted: a reopen sets cleared_at and cleared_by_change. decision is the step 1
    bid/no-bid decision ("Bid" or "No bid"), "" for other steps.
    TODO(design): 5.4 ApprovalRecord's database model belongs to app.core (B08 plan);
    this table holds step approvals until it exists.
    """

    approval_id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="step_approvals")
    step = models.ForeignKey(StepDefinition, on_delete=models.PROTECT, related_name="+")
    action = models.TextField(choices=ApprovalAction.choices)
    person = models.ForeignKey("core.User", on_delete=models.PROTECT, related_name="+")
    official_name = models.TextField()
    designation = models.TextField()
    on = models.DateField()
    evidence_file = models.TextField()
    decision = models.TextField(blank=True, default="")
    test_id = models.TextField(blank=True, default="")
    test_outcome = models.TextField(blank=True, default="")
    test_notes = models.TextField(blank=True, default="")
    # B120: the bid price (to the cent) a price approval was given for; NULL on other actions.
    price_seen = models.DecimalField(max_digits=18, decimal_places=2, null=True, blank=True)
    cleared_at = models.DateTimeField(null=True, blank=True)
    cleared_by_change = models.ForeignKey(
        ChangeEvent, on_delete=models.PROTECT, null=True, blank=True, related_name="cleared"
    )

    class Meta:
        db_table = "step_approval"
        constraints = [
            models.CheckConstraint(
                condition=Q(action__in=ApprovalAction.values), name="step_approval_action_valid"
            ),
            models.CheckConstraint(
                condition=Q(decision__in=["", "Bid", "No bid"]),
                name="step_approval_decision_valid",
            ),
            models.CheckConstraint(
                condition=Q(test_outcome__in=["", "Passed", "Not verified"]),
                name="step_approval_outcome_valid",
            ),
            models.CheckConstraint(
                condition=~Q(evidence_file="") & ~Q(official_name="") & ~Q(designation=""),
                name="step_approval_filled",
            ),
            models.CheckConstraint(
                condition=Q(cleared_at__isnull=True) | Q(cleared_by_change__isnull=False),
                name="step_approval_cleared_by_change",
            ),
        ]
        indexes = [models.Index(fields=["bid", "step"], name="step_approval_bid_step")]

    def __str__(self) -> str:
        return f"bid {self.bid_id} step {self.step_id} {self.action}"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


class BidRevision(models.Model):
    """11.6 Evaluation and caching: "Each bid has a revision counter that every write to
    the bid's records increments in the same database transaction" (B18b,
    app.estimating.revision). A table of its own, so the counter's write is not itself a
    write to the bid row. Never deleted.

    TODO(design): 11.6 names no table or column for the counter; bid_revision is the build
    choice.
    """

    bid = models.OneToOneField(
        Bid, on_delete=models.PROTECT, primary_key=True, related_name="revision_row"
    )
    revision = models.PositiveBigIntegerField(default=1)

    class Meta:
        db_table = "bid_revision"
        constraints = [
            models.CheckConstraint(condition=Q(revision__gte=1), name="bid_revision_positive")
        ]

    def __str__(self) -> str:
        return f"bid {self.bid_id} revision {self.revision}"

    def delete(self, *args: object, **kwargs: object) -> NoReturn:
        raise BidDeleteRefused("bid records are never deleted")


# ---- B19a: T2 document register and T3 bid calendar (7.4c) ----------------------------

MARKINGS = ("None", "FCI", "CUI", "Export-controlled")  # 7.4c T2 marking
VECTOR_OR_RASTER = ("Vector", "Raster", "Mixed", "Unknown")  # 7.4c T2 vector_or_raster
CALENDAR_EVENTS = (  # 7.4c T3 event: exactly the eight Word values
    "Questions Due",
    "Site Visit",
    "Addenda Check",
    "Quote Cutoff",
    "Surety Request",
    "Price Approval",
    "Sign-off",
    "Delivery",
)


class Document(Stamped):
    """7.4c T2 document (17 Word columns, key (bid_id, doc_id)) plus the system columns
    attachment_id and sha256 (the B13a BidFile the row registers; sha256 copied from it)
    and the Purchasing §12 Sources extras (not shown or exported here).

    superseded_by and changed_by_addendum are Doc IDs of the same bid (composite FOREIGN
    KEYs added by migration 0007). Blank text = not entered. precedence_rank blank =
    Unknown (precedence_rank_m). marking has no default (7.4c note).
    """

    pk = models.CompositePrimaryKey("bid", "doc_id")
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="documents")
    doc_id = models.TextField()
    file_name = models.TextField()
    title = models.TextField(blank=True, default="")
    document_type = models.TextField(blank=True, default="")
    discipline = models.TextField(blank=True, default="")
    revision = models.TextField(blank=True, default="")
    issue_date = models.DateField(null=True, blank=True)
    date_received = models.DateField()
    received_from = models.TextField(blank=True, default="")
    precedence_rank = models.PositiveIntegerField(null=True, blank=True)
    precedence_rank_m = models.CharField(max_length=14, default=Marker.UNKNOWN.value)
    superseded_by = models.TextField(null=True, blank=True)  # noqa: DJ001 (7.4c FK document)
    superseded_by_doc = models.ForeignObject(
        "self",
        on_delete=models.PROTECT,
        null=True,
        related_name="+",
        from_fields=("bid", "superseded_by"),
        to_fields=("bid", "doc_id"),
    )
    changed_by_addendum = models.TextField(null=True, blank=True)  # noqa: DJ001 (7.4c FK)
    changed_by_addendum_doc = models.ForeignObject(
        "self",
        on_delete=models.PROTECT,
        null=True,
        related_name="+",
        from_fields=("bid", "changed_by_addendum"),
        to_fields=("bid", "doc_id"),
    )
    pages_reviewed = models.TextField(blank=True, default="")
    vector_or_raster = models.TextField(blank=True, default="")
    readability_status = models.TextField(blank=True, default="")
    marking = models.TextField()
    notes = models.TextField(blank=True, default="")
    attachment = models.ForeignKey(
        "core.BidFile", on_delete=models.PROTECT, db_column="attachment_id", related_name="+"
    )
    sha256 = models.CharField(max_length=64)
    purchasing_role = models.TextField(blank=True, default="")  # Purchasing §12 extras
    is_current = models.BooleanField(null=True, blank=True)
    gaps = models.TextField(blank=True, default="")

    class Meta:
        db_table = "document"
        constraints = [
            models.CheckConstraint(condition=~Q(doc_id=""), name="document_id_filled"),
            models.CheckConstraint(condition=~Q(file_name=""), name="document_file_name_filled"),
            models.CheckConstraint(condition=Q(marking__in=MARKINGS), name="document_marking"),
            models.CheckConstraint(
                condition=Q(vector_or_raster__in=("", *VECTOR_OR_RASTER)),
                name="document_vector_or_raster",
            ),
            models.CheckConstraint(
                condition=Q(precedence_rank__isnull=True, precedence_rank_m=Marker.UNKNOWN)
                | Q(precedence_rank__isnull=False, precedence_rank_m=Marker.NONE),
                name="document_precedence_rank_marker",
            ),
            models.CheckConstraint(condition=~Q(sha256=""), name="document_sha256_filled"),
        ]
        indexes = [  # 11.6: an index on every foreign key
            models.Index(fields=["bid", "superseded_by"], name="document_superseded_idx"),
            models.Index(fields=["bid", "changed_by_addendum"], name="document_addendum_idx"),
        ]

    def __str__(self) -> str:
        return f"bid {self.bid_id} document {self.doc_id}"

    def save(self, *args: object, **kwargs: object) -> None:
        """The attachment must be a file of the same bid; sha256 is copied from it. B81a
        (7.8a): an identical file (same SHA-256) is never registered twice on one bid."""
        if self.attachment.bid_ref != str(self.bid_id):
            raise ValueError("the attached file belongs to another bid")
        self.sha256 = self.attachment.sha256
        twin = (
            Document.objects.filter(bid_id=self.bid_id, sha256=self.sha256)
            .exclude(doc_id=self.doc_id)
            .values_list("doc_id", flat=True)
            .first()
        )
        if twin is not None:
            raise ValueError(f"an identical file is already registered as Doc ID {twin}")
        super().save(*args, **kwargs)  # type: ignore[arg-type]

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


UPLOAD_KINDS = ("Duplicate", "Addendum", "Revision")  # 7.8a (B81a)
UPLOAD_STATUSES = ("Duplicate", "Proposed", "Confirmed", "Dismissed")


class AddendumDocument(Stamped):
    """Which recorded addendum (7.3 change) an addendum document of T2 belongs to (B137,
    BS-036). One addendum may bring several documents; a document belongs to one."""

    link_id = models.BigAutoField(primary_key=True)
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="+")
    doc_id = models.TextField()  # checked by app.estimating.addendumdocs.link()
    change = models.ForeignKey(ChangeEvent, on_delete=models.PROTECT, related_name="documents")

    class Meta:
        db_table = "addendum_document"
        constraints = [
            models.UniqueConstraint(fields=["bid", "doc_id"], name="addendum_document_once"),
            models.CheckConstraint(condition=~Q(doc_id=""), name="addendum_document_filled"),
        ]

    def __str__(self) -> str:
        return f"bid {self.bid_id} document {self.doc_id} of change {self.change_id}"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


class UploadCheck(models.Model):
    """7.8a "Addendum and duplicate detection" (block B81a): what the program found on one
    upload of a bid file. kind Duplicate (status Duplicate: shown, never registered) or a
    proposed Addendum / Revision in the document register (T2), which the Bid Coordinator
    confirms (registered_doc_id = the new T2 row) or dismisses. doc_id is the registered
    document it duplicates or revises ("" when none). Made by the program on upload (no
    created_by). Never deleted; a decision is made once.
    """

    check_id = models.BigAutoField(primary_key=True)
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="+")
    file = models.OneToOneField("core.BidFile", on_delete=models.PROTECT, related_name="+")
    kind = models.TextField()
    doc_id = models.TextField(blank=True, default="")
    found = models.TextField()  # what the program saw, in words
    status = models.TextField()
    registered_doc_id = models.TextField(blank=True, default="")
    decided_by = models.ForeignKey(
        "core.User", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    decided_at = models.DateTimeField(null=True, blank=True)
    reason = models.TextField(blank=True, default="")  # why it was dismissed
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        db_table = "upload_check"
        constraints = [
            models.CheckConstraint(condition=Q(kind__in=UPLOAD_KINDS), name="upload_check_kind"),
            models.CheckConstraint(
                condition=Q(status__in=UPLOAD_STATUSES), name="upload_check_status"
            ),
            models.CheckConstraint(  # a duplicate is only shown; a proposal is decided
                condition=Q(kind="Duplicate", status="Duplicate")
                | (~Q(kind="Duplicate") & ~Q(status="Duplicate")),
                name="upload_check_kind_status",
            ),
            models.CheckConstraint(condition=~Q(found=""), name="upload_check_found"),
            models.CheckConstraint(
                condition=Q(
                    status__in=("Duplicate", "Proposed"),
                    decided_by__isnull=True,
                    decided_at__isnull=True,
                )
                | (
                    Q(status__in=("Confirmed", "Dismissed"))
                    & Q(decided_by__isnull=False)
                    & Q(decided_at__isnull=False)
                ),
                name="upload_check_decided",
            ),  # fmt: skip
            models.CheckConstraint(
                condition=~Q(status="Confirmed") | ~Q(registered_doc_id=""),
                name="upload_check_confirmed_doc",
            ),
            models.CheckConstraint(
                condition=~Q(status="Dismissed") | ~Q(reason=""), name="upload_check_reason"
            ),
        ]

    def __str__(self) -> str:
        return f"bid {self.bid_id} upload check {self.check_id}: {self.kind}"

    def delete(self, *args: object, **kwargs: object) -> NoReturn:
        raise BidDeleteRefused("bid records are never deleted")

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


class CalendarEvent(Stamped):
    """7.4c T3 calendar_event (12 Word columns, key (bid_id, event_id)).

    back_scheduled_from is an Event ID of the same bid (composite FOREIGN KEY, migration
    0007); lead_days is Tracked whole days (blank = Unknown, never 0); owner is a person
    on the bid team; evidence is a B13a file of the same bid.

    TODO(design): 7.4c T3 "Built back from the receipt deadline": no rule computes
    due dates from lead_days; both are entered.
    """

    pk = models.CompositePrimaryKey("bid", "event_id")
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="calendar_events")
    event_id = models.TextField()
    event = models.TextField()
    controlling_source = models.TextField(blank=True, default="")
    due_date = models.DateField(null=True, blank=True)
    due_time = models.TimeField(null=True, blank=True)
    due_tz = models.TextField()
    back_scheduled_from = models.TextField(null=True, blank=True)  # noqa: DJ001 (7.4c FK)
    back_scheduled_from_event = models.ForeignObject(
        "self",
        on_delete=models.PROTECT,
        null=True,
        related_name="+",
        from_fields=("bid", "back_scheduled_from"),
        to_fields=("bid", "event_id"),
    )
    lead_days = TrackedField()
    owner = models.ForeignKey(
        "core.User", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    status = models.TextField(blank=True, default="")
    completed_date = models.DateField(null=True, blank=True)
    evidence = models.ForeignKey(
        "core.BidFile",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        db_column="evidence_attachment_id",
        related_name="+",
    )

    class Meta:
        db_table = "calendar_event"
        constraints = [
            models.CheckConstraint(condition=~Q(event_id=""), name="calendar_event_id_filled"),
            models.CheckConstraint(
                condition=Q(event__in=CALENDAR_EVENTS), name="calendar_event_event"
            ),
            models.CheckConstraint(condition=~Q(due_tz=""), name="calendar_event_tz_filled"),
            models.CheckConstraint(  # whole days (build choice)
                condition=Q(lead_days_value__isnull=True)
                | Q(
                    lead_days_value__gte=0,
                    lead_days_value=models.functions.Floor("lead_days_value"),
                ),
                name="calendar_event_lead_days_whole",
            ),
        ]
        indexes = [
            models.Index(fields=["bid", "back_scheduled_from"], name="calendar_event_back_idx"),
        ]

    def __str__(self) -> str:
        return f"bid {self.bid_id} calendar event {self.event_id}"

    def save(self, *args: object, **kwargs: object) -> None:
        """The evidence file must belong to the same bid."""
        if self.evidence is not None and self.evidence.bid_ref != str(self.bid_id):
            raise ValueError("the evidence file belongs to another bid")
        super().save(*args, **kwargs)  # type: ignore[arg-type]

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


RFI_ORIGINS = ("Estimating", "Takeoff")  # 7.4c T8 origin
DUE_PHASES = ("With Offer", "Before Award", "Performance")  # 7.4c T1 due_phase
APPLICABILITY = ("Applicable", "Inapplicable", "Not verified")  # 7.4c T1 applicability
DESTINATIONS = ("Form", "Volume", "Estimate Line")  # 7.4c T1 destination


def _same_bid(model: str, column: str, target: str) -> models.ForeignObject[Any, Any]:
    """A ForeignObject on (bid, <column>) → <model> (bid, <target>); the composite FOREIGN
    KEY itself is added by migration 0008 (7.4c FK ... (bid_id, ...))."""
    return models.ForeignObject(
        model,
        on_delete=models.PROTECT,
        null=True,
        related_name="+",
        from_fields=("bid", column),
        to_fields=("bid", target),
    )


class ItemLink(models.Model):
    """A row of a 7.4c item link table (rfi_item, compliance_req_item): (bid_id, <row ID>,
    item_id), FK item (bid_id, item_id) per 6.2. Created by and when (7.4).

    TODO(design): 7.4c gives the link tables no superseded column: removing an Item ID from
    a row deletes the link row; the change log keeps the removal (B12a).
    """

    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="+")
    item_id = models.TextField()
    item = models.ForeignObject(
        "core.Item",
        on_delete=models.PROTECT,
        related_name="+",
        from_fields=("bid", "item_id"),
        to_fields=("bid", "item_id"),
    )
    created_by = models.ForeignKey("core.User", on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        abstract = True

    def __str__(self) -> str:
        return f"bid {self.bid_id} item link {self.item_id}"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


class Rfi(Stamped):
    """7.4c T8 rfi (18 Word columns, key (bid_id, rfi_id); Affected Item IDs = rfi_item).

    doc_id and addendum_ref are Doc IDs of the same bid (composite FOREIGN KEYs, migration
    0008). impact_price is Tracked money (blank = Unknown, never 0). owner is a person on
    the bid team.
    """

    pk = models.CompositePrimaryKey("bid", "rfi_id")
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="rfis")
    rfi_id = models.TextField()
    origin = models.TextField()
    source_rfi_id = models.TextField(blank=True, default="")
    doc_id = models.TextField(null=True, blank=True)  # noqa: DJ001 (7.4c FK document)
    doc = _same_bid("Document", "doc_id", "doc_id")
    location = models.TextField(blank=True, default="")
    question = models.TextField()
    conflict_between = models.TextField(blank=True, default="")
    impact_quantity = models.TextField(blank=True, default="")
    impact_price = TrackedField()
    suggested_resolution = models.TextField(blank=True, default="")
    owner = models.ForeignKey(
        "core.User", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    date_submitted = models.DateField(null=True, blank=True)
    channel = models.TextField(blank=True, default="")
    response = models.TextField(blank=True, default="")
    response_date = models.DateField(null=True, blank=True)
    addendum_ref = models.TextField(null=True, blank=True)  # noqa: DJ001 (7.4c FK document)
    addendum_doc = _same_bid("Document", "addendum_ref", "doc_id")
    status = models.TextField(blank=True, default="")

    class Meta:
        db_table = "rfi"
        constraints = [
            models.CheckConstraint(condition=~Q(rfi_id=""), name="rfi_id_filled"),
            models.CheckConstraint(condition=Q(origin__in=RFI_ORIGINS), name="rfi_origin"),
            models.CheckConstraint(condition=~Q(question=""), name="rfi_question_filled"),
        ]
        indexes = [  # 11.6: an index on every foreign key
            models.Index(fields=["bid", "doc_id"], name="rfi_doc_idx"),
            models.Index(fields=["bid", "addendum_ref"], name="rfi_addendum_idx"),
        ]

    def __str__(self) -> str:
        return f"bid {self.bid_id} RFI {self.rfi_id}"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


class RfiItem(ItemLink):
    """7.4c rfi_item: T8 "Affected Item IDs"."""

    pk = models.CompositePrimaryKey("bid", "rfi_id", "item_id")
    rfi_id = models.TextField()
    rfi = models.ForeignObject(
        Rfi,
        on_delete=models.PROTECT,
        related_name="item_links",
        from_fields=("bid", "rfi_id"),
        to_fields=("bid", "rfi_id"),
    )

    class Meta:
        db_table = "rfi_item"
        indexes = [models.Index(fields=["bid", "item_id"], name="rfi_item_item_idx")]


class ComplianceReq(Stamped):
    """7.4c T1 compliance_req (26 Word columns, key (bid_id, req_id); Linked Item IDs =
    compliance_req_item).

    Rule (Word T1 purpose): a row with applicability other than Not verified needs a
    reviewer and review date; Inapplicable needs a rationale; a due date needs a time zone.
    source_doc_id → document and rfi_id → rfi of the same bid (migration 0008).
    """

    pk = models.CompositePrimaryKey("bid", "req_id")
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="compliance_reqs")
    req_id = models.TextField()
    business_unit = models.ForeignKey(
        "core.BusinessUnit",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        db_column="business_unit",
        related_name="+",
    )
    source_doc_id = models.TextField(null=True, blank=True)  # noqa: DJ001 (7.4c FK document)
    source_doc = _same_bid("Document", "source_doc_id", "doc_id")
    section_page_clause = models.TextField(blank=True, default="")
    drawing_sheet = models.TextField(blank=True, default="")
    addendum_ref = models.TextField(blank=True, default="")
    effective_rev = models.TextField(blank=True, default="")
    obligation = models.TextField()
    due_phase = models.TextField(blank=True, default="")
    applicability = models.TextField()
    rationale = models.TextField(blank=True, default="")
    information_category = models.TextField(blank=True, default="")
    responsible_role = models.TextField(blank=True, default="")
    responsible_person = models.ForeignKey(
        "core.User", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    due_date = models.DateField(null=True, blank=True)
    due_time = models.TimeField(null=True, blank=True)
    due_tz = models.TextField(blank=True, default="")
    proof_required = models.TextField(blank=True, default="")
    cost_impact = TrackedField()
    schedule_impact = models.TextField(blank=True, default="")
    destination = models.TextField(blank=True, default="")
    rfi_id = models.TextField(null=True, blank=True)  # noqa: DJ001 (7.4c FK rfi)
    rfi = _same_bid("Rfi", "rfi_id", "rfi_id")
    status = models.TextField(blank=True, default="")
    reviewer = models.ForeignKey(
        "core.User", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    review_date = models.DateField(null=True, blank=True)

    class Meta:
        db_table = "compliance_req"
        constraints = [
            models.CheckConstraint(condition=~Q(req_id=""), name="compliance_req_id_filled"),
            models.CheckConstraint(
                condition=~Q(obligation=""), name="compliance_req_obligation_filled"
            ),
            models.CheckConstraint(
                condition=Q(due_phase__in=("", *DUE_PHASES)), name="compliance_req_due_phase"
            ),
            models.CheckConstraint(
                condition=Q(applicability__in=APPLICABILITY),
                name="compliance_req_applicability",
            ),
            models.CheckConstraint(
                condition=~Q(applicability="Inapplicable") | ~Q(rationale=""),
                name="compliance_req_rationale",
            ),
            models.CheckConstraint(
                condition=Q(information_category__in=("", *MARKINGS)),
                name="compliance_req_information_category",
            ),
            models.CheckConstraint(
                condition=Q(due_date__isnull=True) | ~Q(due_tz=""), name="compliance_req_due_tz"
            ),
            models.CheckConstraint(
                condition=Q(destination__in=("", *DESTINATIONS)),
                name="compliance_req_destination",
            ),
            models.CheckConstraint(
                condition=Q(applicability="Not verified")
                | Q(reviewer__isnull=False, review_date__isnull=False),
                name="compliance_req_reviewed",
            ),
        ]
        indexes = [
            models.Index(fields=["bid", "source_doc_id"], name="compliance_req_doc_idx"),
            models.Index(fields=["bid", "rfi_id"], name="compliance_req_rfi_idx"),
        ]

    def __str__(self) -> str:
        return f"bid {self.bid_id} requirement {self.req_id}"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


class ComplianceReqItem(ItemLink):
    """7.4c compliance_req_item: T1 "Linked Item IDs" (per C-4)."""

    pk = models.CompositePrimaryKey("bid", "req_id", "item_id")
    req_id = models.TextField()
    req = models.ForeignObject(
        ComplianceReq,
        on_delete=models.PROTECT,
        related_name="item_links",
        from_fields=("bid", "req_id"),
        to_fields=("bid", "req_id"),
    )

    class Meta:
        db_table = "compliance_req_item"
        indexes = [models.Index(fields=["bid", "item_id"], name="compliance_req_item_item_idx")]


QTY_SOURCES = ("Takeoff", "Owner", "Calculated")  # 7.4b Lists QtySource
CONFIDENCE = ("High", "Medium", "Low")  # 7.4b Lists Confidence
LINE_MARKERS = ("Unknown", "Not verified")  # 7.4b Lists Marker (T5 row marker)
# The 7.4 estimate_line Tracked columns, in T5 order; the formula ones are computed (7.6).
T5_TRACKED = (
    "qty",
    "prod_rate",
    "labor_hours",
    "base_rate",
    "fringe",
    "burden_pct",
    "labor_cost",
    "mat_unit_cost",
    "mat_cost",
    "equip_hours",
    "equip_rate",
    "equip_cost",
    "sub_cost",
    "odc",
    "direct_cost",
)


class EstimateLine(Stamped):
    """7.4 estimate_line, Product 3 T5 (7.4b), key (bid_id, item_id) → item (6.2).

    qty, unit, labor_hours, base_rate, fringe, burden_pct, labor_cost, mat_cost, equip_cost
    and direct_cost are written by app.estimating.estimate (7.6), never typed.
    TODO(design): 7.4 names both the Tracked qty (whose companion column is qty_source) and a
    qty_source rule column; the rule column is quantity_source here (7.4: "the Django models
    in B17–B25 are authoritative"). sub_level_id (T7), mat_quote_id and wage_decision (7.4d)
    stay text until their tables exist.
    """

    pk = models.CompositePrimaryKey("bid", "item_id")
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="estimate_lines")
    item_id = models.TextField()
    item = models.ForeignObject(
        "core.Item",
        on_delete=models.PROTECT,
        related_name="+",
        from_fields=("bid", "item_id"),
        to_fields=("bid", "item_id"),
    )
    takeoff_rev = models.TextField(blank=True, default="")
    business_unit = models.ForeignKey(
        "core.BusinessUnit",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        db_column="business_unit",
        related_name="+",
    )
    bid_item = models.TextField(blank=True, default="")
    work_package = models.TextField(blank=True, default="")
    cost_code = models.TextField(blank=True, default="")
    description = models.TextField(blank=True, default="")
    qty = TrackedField()
    unit = models.TextField(blank=True, default="")
    quantity_source = models.TextField()
    crew_id = models.TextField(blank=True, default="")
    prod_rate = TrackedField()  # units per labor-hour (C-8)
    prod_basis = models.TextField(blank=True, default="")
    labor_hours = TrackedField()
    wage_class = models.TextField(blank=True, default="")
    wage_decision = models.TextField(blank=True, default="")
    base_rate = TrackedField()
    fringe = TrackedField()
    burden_pct = TrackedField()  # a fraction, as on the bid rate table
    labor_cost = TrackedField()
    mat_unit_cost = TrackedField()
    mat_quote_id = models.TextField(blank=True, default="")
    mat_asof = models.DateField(null=True, blank=True)
    mat_cost = TrackedField()
    equip_id = models.TextField(blank=True, default="")
    equip_owned = models.BooleanField(null=True, blank=True)  # Owned / Rental / not given
    equip_includes = models.TextField(blank=True, default="")
    equip_hours = TrackedField()
    equip_rate = TrackedField()
    equip_cost = TrackedField()
    sub_level_id = models.TextField(blank=True, default="")
    sub_cost = TrackedField()
    odc = TrackedField()
    direct_cost = TrackedField()
    basis_notes = models.TextField(blank=True, default="")
    estimator = models.ForeignKey(
        "core.User", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    confidence = models.TextField(blank=True, default="")
    marker = models.TextField(blank=True, default="")

    class Meta:
        db_table = "estimate_line"
        constraints = [
            models.CheckConstraint(
                condition=Q(quantity_source__in=QTY_SOURCES), name="estimate_line_qty_source"
            ),
            models.CheckConstraint(
                condition=Q(confidence="") | Q(confidence__in=CONFIDENCE),
                name="estimate_line_confidence",
            ),
            models.CheckConstraint(
                condition=Q(marker="") | Q(marker__in=LINE_MARKERS), name="estimate_line_marker"
            ),
        ]

    def __str__(self) -> str:
        return f"bid {self.bid_id} estimate line {self.item_id}"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


# 7.4b Lists, spelled exactly as in Product 3 (Category, Basis, MarkupType, YN).
T6_CATEGORIES = (
    "GC Time-Related",
    "GC Fixed",
    "Overhead",
    "Escalation",
    "Tax",
    "Insurance",
    "Bond",
    "Permit",
    "Allowance",
    "Contingency",
    "Fee",
)
T6_BASES = ("Fixed", "% of Cost", "Per Duration")
T6_BASE_SOURCES = ("Total direct cost (T5)", "Direct cost plus indirects")  # B136
T6_TYPES = ("Markup on Cost", "Margin on Revenue")
T6_TRACKED = ("rate", "base_amount", "duration", "amount")


class Markup(Stamped):
    """7.4 markup, Product 3 T6 Indirects and Markups (7.4b), one row per (bid, markup_id).

    amount (T6 Calculated Amount) is written by app.estimating.markups (7.4b formula I),
    never typed.
    TODO(design): 7.4 declares markup_id TEXT PRIMARY KEY beside bid_id; every other bid
    register is keyed per bid, so the key here is (bid, markup_id).
    TODO(design): 7.4's CHECK spells the type 'MarkupOnCost' / 'MarginOnRevenue'; 7.4b and
    7.4c say Product 3 list spellings are kept exactly, so the Lists values are stored.
    TODO(design): 7.4 duration_driver and approval_id have no T6 column; approval_id needs
    the core approval_record table (not built). Neither is built here.
    """

    pk = models.CompositePrimaryKey("bid", "markup_id")
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="markups")
    markup_id = models.TextField()
    category = models.TextField()
    basis = models.TextField()
    applies_to = models.TextField(blank=True, default="")
    rate = TrackedField()  # Rate or Amount (a fraction for % of Cost: 0.10 = 10%)
    base_amount = TrackedField()
    # B136 (BS-009): where a % of Cost base comes from; "" = the base amount is typed
    base_from = models.TextField(blank=True, default="")
    duration = TrackedField()
    duration_unit = models.TextField(blank=True, default="")
    amount = TrackedField()
    on_cost_or_margin = models.TextField(blank=True, default="")
    source_approval = models.TextField(blank=True, default="")
    ocip_enrolled = models.BooleanField(null=True, blank=True)  # Y / N / not given
    contingency_owner = models.TextField(blank=True, default="")
    approver = models.ForeignKey(
        "core.User", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    # 7.4e: a Per Duration line references an activity_id or the schedule total ("TOTAL");
    # blank = the typed duration (B21a). Not a T6 column (extension, B60b).
    activity_ref = models.TextField(blank=True, default="")

    class Meta:
        db_table = "markup"
        constraints = [
            models.CheckConstraint(condition=Q(category__in=T6_CATEGORIES), name="markup_category"),
            models.CheckConstraint(condition=Q(basis__in=T6_BASES), name="markup_basis"),
            models.CheckConstraint(
                condition=Q(base_from="") | Q(base_from__in=T6_BASE_SOURCES),
                name="markup_base_from",
            ),
            models.CheckConstraint(
                condition=Q(on_cost_or_margin="") | Q(on_cost_or_margin__in=T6_TYPES),
                name="markup_type",
            ),
        ]

    def __str__(self) -> str:
        return f"bid {self.bid_id} markup {self.markup_id}"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


# 7.4c T9 value lists, spelled as in the Word T9 headers.
T9_TREATMENTS = ("Price", "Contingency", "Exclude", "Qualify", "Accept")
T9_MATERIAL = ("Y", "N", "Unknown")


class Risk(Stamped):
    """7.4c T9 risk (14 Word columns, key (bid_id, risk_id); Affected Item IDs =
    risk_item, plus the work_package text). low, likely, high and carried are Tracked money
    (blank = Unknown, never 0). basis is required (Estimating §4); owner is a bid-team
    person (user NOT NULL); version is a system column (not exported, 7.4c).

    TODO(design): 7.4c approval_id "REFERENCES approval_record" and CHECK (material <> 'Y'
    OR approval_id IS NOT NULL): no approval_record table exists (B18a); neither is built,
    so a Material = Y row is not approval-checked yet (the approvals block adds both).
    TODO(design): 7.4c version_id "REFERENCES bid_version": set to the bid's latest version
    when the row is added, never changed; copy-forward to a new version (G-11) is later.
    """

    pk = models.CompositePrimaryKey("bid", "risk_id")
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="risks")
    version = models.ForeignKey(
        BidVersion, on_delete=models.PROTECT, null=True, blank=True, related_name="risks"
    )
    risk_id = models.TextField()
    description = models.TextField()
    category = models.TextField(blank=True, default="")
    work_package = models.TextField(blank=True, default="")
    low = TrackedField()
    likely = TrackedField()
    high = TrackedField()
    treatment = models.TextField(blank=True, default="")
    carried = TrackedField()
    basis = models.TextField()
    owner = models.ForeignKey("core.User", on_delete=models.PROTECT, related_name="+")
    approver = models.ForeignKey(
        "core.User", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    material = models.TextField(default="Unknown")
    status = models.TextField(blank=True, default="")

    class Meta:
        db_table = "risk"
        constraints = [
            models.CheckConstraint(condition=~Q(risk_id=""), name="risk_id_filled"),
            models.CheckConstraint(condition=~Q(description=""), name="risk_description_filled"),
            models.CheckConstraint(condition=~Q(basis=""), name="risk_basis_filled"),
            models.CheckConstraint(
                condition=Q(treatment="") | Q(treatment__in=T9_TREATMENTS), name="risk_treatment"
            ),
            models.CheckConstraint(condition=Q(material__in=T9_MATERIAL), name="risk_material"),
        ]

    def __str__(self) -> str:
        return f"bid {self.bid_id} risk {self.risk_id}"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


class RiskItem(ItemLink):
    """7.4c risk_item: T9 "Affected Item IDs"."""

    pk = models.CompositePrimaryKey("bid", "risk_id", "item_id")
    risk_id = models.TextField()
    risk = models.ForeignObject(
        Risk,
        on_delete=models.PROTECT,
        related_name="item_links",
        from_fields=("bid", "risk_id"),
        to_fields=("bid", "risk_id"),
    )

    class Meta:
        db_table = "risk_item"
        indexes = [models.Index(fields=["bid", "item_id"], name="risk_item_item_idx")]


T7_TRACKED = ("original_amount", "freight", "tax", "bond", "leveled_amount")
B3_RESPONSES = (
    "Quoted",
    "Declined",
    "No response",
)  # 7.9b B3 "quoted, declined ... or no response"


class OriginalQuoteEdit(ValueError):
    """An original supplier quote (amount or attachment) cannot change (CLAUDE.md 5)."""


class QuoteLevel(Stamped):
    """7.4 quote_level, Product 3 T7 Quote Leveling (7.4b), key (bid_id, level_id).

    original_amount and original_attachment are the supplier's quote as received: never
    changed after the first save (OriginalQuoteEdit). Adjustments are separate
    level_adjustment rows with a basis; leveled_amount (T7 Y) is worked out by
    app.estimating.quotes, never typed. item → core.Item on (bid, item_id) (6.2).
    confidential is a 7.4 system column (DEFAULT true; no T7 column, not exported).
    """

    pk = models.CompositePrimaryKey("bid", "level_id")
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="quote_levels")
    level_id = models.TextField()
    item_id = models.TextField(null=True, blank=True)  # noqa: DJ001 (7.4 FK item, may be blank)
    item = models.ForeignObject(
        "core.Item",
        on_delete=models.PROTECT,
        null=True,
        related_name="+",
        from_fields=("bid", "item_id"),
        to_fields=("bid", "item_id"),
    )
    work_package = models.TextField(blank=True, default="")
    bidder = models.TextField(blank=True, default="")
    # BS-020: 7.4 names the column after a company; the code does not (CLAUDE.md 1)
    internal_quote = models.BooleanField(null=True, blank=True, db_column="internal_pfc_quote")
    quote_ref = models.TextField(blank=True, default="")
    quote_date = models.DateField(null=True, blank=True)
    as_of = models.DateField()
    expires = models.DateField(null=True, blank=True)
    addenda_ack = models.TextField(blank=True, default="")
    original_amount = TrackedField()
    original_attachment = models.ForeignKey(
        "core.BidFile",
        on_delete=models.PROTECT,
        db_column="original_attachment_id",
        related_name="+",
    )
    scope_in = models.TextField(blank=True, default="")
    scope_out = models.TextField(blank=True, default="")
    freight = TrackedField()
    tax = TrackedField()
    bond = TrackedField()
    alternates = models.TextField(blank=True, default="")
    lead_time = models.TextField(blank=True, default="")
    flowdown_exceptions = models.TextField(blank=True, default="")
    sam_exclusion_check_date = models.DateField(null=True, blank=True)
    domestic_content_evidence = models.TextField(blank=True, default="")
    leveled_amount = TrackedField()
    selected = models.BooleanField(null=True, blank=True)  # Y / N / not given
    selection_reason = models.TextField(blank=True, default="")
    gap_note = models.TextField(blank=True, default="")
    gap_owner = models.TextField(blank=True, default="")
    confidential = models.BooleanField(default=True)

    class Meta:
        db_table = "quote_level"
        constraints = [
            models.CheckConstraint(condition=~Q(level_id=""), name="quote_level_id_filled"),
        ]
        indexes = [models.Index(fields=["bid", "item_id"], name="quote_level_item_idx")]

    def __str__(self) -> str:
        return f"bid {self.bid_id} quote level {self.level_id}"

    def save(self, *args: Any, **kwargs: Any) -> None:
        """The attachment must be a file of this bid; the original never changes."""
        if self.original_attachment.bid_ref != str(self.bid_id):
            raise OriginalQuoteEdit("the original quote file belongs to another bid")
        if not self._state.adding:
            old = QuoteLevel.objects.filter(bid_id=self.bid_id, level_id=self.level_id).first()
            if old is not None:
                was: Tracked = getattr(old, "original_amount")  # noqa: B009
                now: Tracked = getattr(self, "original_amount")  # noqa: B009
                same = (was.value, was.marker, was.reason) == (now.value, now.marker, now.reason)
                if not same or old.original_attachment_id != self.original_attachment_id:
                    raise OriginalQuoteEdit(
                        "the original quote is never edited: record an adjustment instead"
                    )
        super().save(*args, **kwargs)

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


class LevelAdjustment(Stamped):
    """7.4 level_adjustment: one leveling adjustment of a T7 quote, with its basis (kept
    apart from the original quote). level_id is fixed once saved (composite FK, migration
    0012)."""

    pk = models.CompositePrimaryKey("bid", "adj_id")
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="level_adjustments")
    adj_id = models.TextField()
    level_id = models.TextField()
    level = models.ForeignObject(
        QuoteLevel,
        on_delete=models.PROTECT,
        related_name="adjustments",
        from_fields=("bid", "level_id"),
        to_fields=("bid", "level_id"),
    )
    description = models.TextField(blank=True, default="")
    amount = TrackedField()
    basis = models.TextField()

    class Meta:
        db_table = "level_adjustment"
        constraints = [
            models.CheckConstraint(condition=~Q(adj_id=""), name="level_adjustment_id_filled"),
            models.CheckConstraint(condition=~Q(basis=""), name="level_adjustment_basis_filled"),
        ]
        indexes = [models.Index(fields=["bid", "level_id"], name="level_adjustment_level_idx")]

    def __str__(self) -> str:
        return f"bid {self.bid_id} level adjustment {self.adj_id}"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


class SubInvitation(Stamped):
    """7.9b sub_invitation: one subcontractor or supplier invited to quote a package (the B3
    quote coverage and outreach log; B63 makes the report). Entered by hand until 7.9c
    sends requests. quote_id is a T7 Level ID of the same bid (composite FK, 0012).

    TODO(design): 7.9b gives no key: a typed Invitation ID, unique per bid. Outreach
    category is free text (no list given). Response may stay blank until one is recorded.
    """

    pk = models.CompositePrimaryKey("bid", "invitation_id")
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="sub_invitations")
    invitation_id = models.TextField()
    package = models.TextField()
    vendor = models.TextField()
    invited_on = models.DateField()
    method = models.TextField(blank=True, default="")
    contact = models.TextField(blank=True, default="")
    outreach_category = models.TextField(blank=True, default="")
    response = models.TextField(blank=True, default="")
    decline_reason = models.TextField(blank=True, default="")
    quote_id = models.TextField(null=True, blank=True)  # noqa: DJ001 (7.9b Quote ID, FK)
    quote = models.ForeignObject(
        QuoteLevel,
        on_delete=models.PROTECT,
        null=True,
        related_name="invitations",
        from_fields=("bid", "quote_id"),
        to_fields=("bid", "level_id"),
    )

    class Meta:
        db_table = "sub_invitation"
        constraints = [
            models.CheckConstraint(condition=~Q(invitation_id=""), name="sub_invitation_id_filled"),
            models.CheckConstraint(condition=~Q(package=""), name="sub_invitation_package_filled"),
            models.CheckConstraint(condition=~Q(vendor=""), name="sub_invitation_vendor_filled"),
            models.CheckConstraint(
                condition=Q(response="") | Q(response__in=B3_RESPONSES),
                name="sub_invitation_response",
            ),
            models.CheckConstraint(
                condition=~Q(response="Declined") | ~Q(decline_reason=""),
                name="sub_invitation_decline_reason",
            ),
        ]
        indexes = [
            models.Index(fields=["bid", "package"], name="sub_invitation_package_idx"),
            models.Index(fields=["bid", "quote_id"], name="sub_invitation_quote_idx"),
        ]

    def __str__(self) -> str:
        return f"bid {self.bid_id} invitation {self.invitation_id}"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


# 7.4 bidform_line CHECK lists, spelled as in the 7.4 DDL.
T10_RATE_BASES = ("SellingPriceOverOwnerQty", "SellingPriceOverInternalQty", "LumpSumLine")
T10_LINE_TYPES = ("Base", "Option", "Alternate")
T10_CATEGORIES = (
    "BaseVsEvaluated",
    "EvaluatedVsMaxPotential",
    "BuyerRounding",
    "OwnerVsInternalQuantity",
)
T10_TRACKED = (
    "owner_qty",
    "internal_qty",
    "qty_variance",
    "unit_price",
    "extended",
    "cost_rollup",
    "alloc_indirects",
    "alloc_markup",
    "selling_price",
    "evaluated_amount",
    "difference",
)


class BidformLine(Stamped):
    """7.4 bidform_line, Product 3 T10 bid-form reconciliation (7.7), key (bid_id,
    version_id, bid_line). Written only by app.estimating.reconcile.save_line(), which
    works out cost_rollup, selling_price, qty_variance, unit_price, extended,
    evaluated_amount and difference; a save clears the difference approval.

    TODO(design): 7.4 explanation_approval_id "REFERENCES approval_record": no
    approval_record table yet (B08 left it to core); it references the step 6
    step_approval row (action "Reconciliation difference") until it exists.
    """

    pk = models.CompositePrimaryKey("bid", "version", "bid_line")
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="bidform_lines")
    version = models.ForeignKey(BidVersion, on_delete=models.PROTECT, related_name="+")
    bid_line = models.TextField()
    bid_item = models.TextField(blank=True, default="")
    form = models.TextField(blank=True, default="")
    description = models.TextField(blank=True, default="")
    owner_qty = TrackedField()
    unit = models.TextField(blank=True, default="")
    internal_qty = TrackedField()
    qty_variance = TrackedField()
    qty_variance_risk_id = models.TextField(null=True, blank=True)  # noqa: DJ001 (7.4 FK risk)
    qty_variance_risk = _same_bid("Risk", "qty_variance_risk_id", "risk_id")
    unit_rate_basis = models.TextField()
    unit_price = TrackedField()
    extended = TrackedField()
    cost_rollup = TrackedField()
    alloc_indirects = TrackedField()
    alloc_markup = TrackedField()
    selling_price = TrackedField()
    rounding_rule = models.TextField(blank=True, default="")
    line_type = models.TextField()
    in_evaluated_total = models.BooleanField()
    evaluated_amount = TrackedField()
    difference = TrackedField()
    difference_category = models.TextField(null=True, blank=True)  # noqa: DJ001 (7.4 CHECK)
    explanation = models.TextField(blank=True, default="")
    explanation_approval = models.ForeignKey(
        StepApproval, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )

    class Meta:
        db_table = "bidform_line"
        constraints = [
            models.CheckConstraint(condition=~Q(bid_line=""), name="bidform_line_id_filled"),
            models.CheckConstraint(
                condition=Q(unit_rate_basis__in=T10_RATE_BASES), name="bidform_line_rate_basis"
            ),
            models.CheckConstraint(
                condition=Q(line_type__in=T10_LINE_TYPES), name="bidform_line_type"
            ),
            models.CheckConstraint(
                condition=Q(difference_category__isnull=True)
                | Q(difference_category__in=T10_CATEGORIES),
                name="bidform_line_category",
            ),
            models.CheckConstraint(
                condition=Q(difference_category__isnull=True)
                | (~Q(explanation="") & Q(explanation_approval__isnull=False)),
                name="bidform_line_explained",
            ),
        ]
        indexes = [
            models.Index(fields=["bid", "bid_item"], name="bidform_line_item_idx"),
            models.Index(fields=["bid", "qty_variance_risk_id"], name="bidform_line_risk_idx"),
        ]

    def __str__(self) -> str:
        return f"bid {self.bid_id} bid line {self.bid_line}"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


T12_RESULTS = ("Pass", "Fail", "N/A")


class ReleaseCheck(Stamped):
    """7.4c release_check, Product 3 Word T12 (B25a), key (bid_id, version_id, check_id).
    version and na_reason are the 7.4c extensions. result "" = not checked yet (the 7.4c
    DDL allows NULL). Written only by app.estimating.release (seed and record_check()).

    TODO(design): 7.4c evidence_attachment_id "FK attachment" and reopened_by_change "FK
    change_log": they reference the B13a bid file and the 7.3 change_event row.
    """

    pk = models.CompositePrimaryKey("bid", "version", "check_id")
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="release_checks")
    version = models.ForeignKey(BidVersion, on_delete=models.PROTECT, related_name="+")
    check_id = models.TextField()
    check_text = models.TextField()
    evidence_required = models.TextField(blank=True, default="")
    result = models.TextField(blank=True, default="")
    na_reason = models.TextField(blank=True, default="")
    evidence = models.ForeignKey(
        "core.BidFile",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        db_column="evidence_attachment_id",
        related_name="+",
    )
    checked_by = models.ForeignKey(
        "core.User", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    check_date = models.DateField(null=True, blank=True)
    reopened_by_change = models.ForeignKey(
        ChangeEvent, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )

    class Meta:
        db_table = "release_check"
        constraints = [
            models.CheckConstraint(condition=~Q(check_id=""), name="release_check_id_filled"),
            models.CheckConstraint(condition=~Q(check_text=""), name="release_check_text_filled"),
            models.CheckConstraint(
                condition=Q(result__in=["", *T12_RESULTS]), name="release_check_result_valid"
            ),
            models.CheckConstraint(
                condition=~Q(result="N/A") | ~Q(na_reason=""), name="release_check_na_reason"
            ),
        ]

    def __str__(self) -> str:
        return f"bid {self.bid_id} release check {self.check_id}"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


class PackageItem(Stamped):
    """7.4c package_item, Product 3 Word T11 (B25b), key (bid_id, version_id, pkg_item_id).
    version and is_price_item are the 7.4c extensions; edition_explanation is a B25b
    extension (7.4c Form Edition Used: "must equal required or carry an explanation (T12
    check 10)", with no column for it). Written only by app.estimating.packages.

    form_edition_required_m is "Not verified" until a FormEdition regulatory_check (4D.4 D)
    verifies the required edition for this package item. req_id references compliance_req
    (bid_id, req_id) (composite FOREIGN KEY added by migration 0015).
    TODO(design): 7.4c form_number "FK form library when mapped": text until B31.
    """

    pk = models.CompositePrimaryKey("bid", "version", "pkg_item_id")
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="package_items")
    version = models.ForeignKey(BidVersion, on_delete=models.PROTECT, related_name="+")
    pkg_item_id = models.TextField()
    req_id = models.TextField(null=True, blank=True)  # noqa: DJ001 (7.4c FK compliance_req)
    req = _same_bid("ComplianceReq", "req_id", "req_id")
    item = models.TextField()
    form_number = models.TextField(blank=True, default="")
    form_edition_required = models.TextField(blank=True, default="")
    form_edition_required_m = models.CharField(max_length=14, default=Marker.NOT_VERIFIED.value)
    form_edition_used = models.TextField(blank=True, default="")
    edition_explanation = models.TextField(blank=True, default="")  # extension (B25b)
    volume = models.TextField(blank=True, default="")
    format = models.TextField(blank=True, default="")
    page_limit = models.PositiveIntegerField(null=True, blank=True)
    page_limit_m = models.CharField(max_length=14, default=Marker.UNKNOWN.value)
    copies = models.PositiveIntegerField(null=True, blank=True)
    copies_m = models.CharField(max_length=14, default=Marker.UNKNOWN.value)
    signature_required = models.BooleanField(null=True, blank=True)
    signer = models.ForeignKey(
        "core.User", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    prepared_by = models.ForeignKey(
        "core.User", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    status = models.TextField(blank=True, default="")
    file = models.ForeignKey(
        "core.BidFile",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        db_column="file_attachment_id",
        related_name="+",
    )
    checked_by = models.ForeignKey(
        "core.User", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    check_date = models.DateField(null=True, blank=True)
    is_price_item = models.BooleanField(default=False)  # extension (AT-E2, Appendix B Q25)

    class Meta:
        db_table = "package_item"
        constraints = [
            models.CheckConstraint(condition=~Q(pkg_item_id=""), name="package_item_id_filled"),
            models.CheckConstraint(condition=~Q(item=""), name="package_item_item_filled"),
            models.CheckConstraint(  # 7.4c "proposed rule"
                condition=Q(checked_by__isnull=True) | ~Q(checked_by=F("prepared_by")),
                name="package_item_checker_not_preparer",
            ),
            models.CheckConstraint(
                condition=Q(form_edition_required_m__in=["", Marker.NOT_VERIFIED.value]),
                name="package_item_edition_marker",
            ),
        ]
        indexes = [models.Index(fields=["bid", "req_id"], name="package_item_req_idx")]

    def __str__(self) -> str:
        return f"bid {self.bid_id} package item {self.pkg_item_id}"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


class BidAction(models.TextChoices):
    """The bid-level Authorized Official actions of B25b (5.6 check 17, 5.3 WITHDRAWN)."""

    INDEPENDENT_PRICE = "Independent price (release check 17)"
    WITHDRAW = "Withdraw bid"
    COST_DATA_CERTIFICATE = "Certificate of current cost or pricing data"  # 7.5b (B50)
    PRICE_CUT_DECISION = "Price-cut request decision"  # 7.4 price_cut_request (B60a)


class BidApproval(Stamped):
    """A bid-level human approval (5.4 ApprovalRecord fields: action, official's name and
    role, date, evidence file) on one bid version. Never deleted. req_id: the T1 row of the
    solicitation's own certificate, when check 17 points to one (5.6).

    TODO(design): 5.4's approval_record table belongs to app.core (B08 plan); this table
    holds the bid-level Authorized Official records until it exists.
    """

    approval_id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="approvals")
    version = models.ForeignKey(BidVersion, on_delete=models.PROTECT, related_name="+")
    action = models.TextField(choices=BidAction.choices)
    person = models.ForeignKey("core.User", on_delete=models.PROTECT, related_name="+")
    official_name = models.TextField()
    designation = models.TextField()
    on = models.DateField()
    evidence = models.ForeignKey(
        "core.BidFile", on_delete=models.PROTECT, db_column="evidence_file", related_name="+"
    )
    req_id = models.TextField(blank=True, default="")

    class Meta:
        db_table = "bid_approval"
        constraints = [
            models.CheckConstraint(
                condition=Q(action__in=BidAction.values), name="bid_approval_action_valid"
            ),
            models.CheckConstraint(
                condition=~Q(official_name="") & ~Q(designation=""), name="bid_approval_filled"
            ),
        ]
        indexes = [models.Index(fields=["bid", "version", "action"], name="bid_approval_idx")]

    def __str__(self) -> str:
        return f"bid {self.bid_id} {self.action} by {self.person_id} on {self.on}"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


# ---- 7.5b cost proposals (block B50) ----

DATA_REQUIREMENTS = ("Certified", "Other data", "No data", "Unknown")
ALLOWABILITY = ("Allowable", "Unallowable", "Not verified")
# 7.5b cost elements (app.estimating.pricing.COST_ELEMENTS; indirect costs are rate rows).
COST_ELEMENT_NAMES = (
    "Direct labor",
    "Direct material",
    "Subcontracts",
    "Other direct costs",
    "Facilities capital cost of money",
    "Profit or fee",
)


class CostProposal(Stamped):
    """7.5b cost-proposal header, one per bid version. data_requirement is the decision
    the data_check regulatory_check supports; "Unknown" until decided.

    TODO(design): 7.5b names these fields but no table; the header is keyed by version.
    """

    version = models.OneToOneField(
        BidVersion, on_delete=models.PROTECT, primary_key=True, related_name="cost_proposal"
    )
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="cost_proposals")
    data_requirement = models.TextField(default="Unknown")
    data_check = models.ForeignKey(
        RegulatoryCheck, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    data_currency_date = models.DateField(null=True, blank=True)
    fccm_claimed = models.BooleanField(default=False)
    cost_type_work = models.BooleanField(default=False)
    # B73a (7.5b, AT-CP3): "The data-requirement decision records which threshold row it
    # used"; null = no row could be picked when the decision was recorded.
    data_threshold = models.ForeignKey(
        "RegulatoryThreshold", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )

    class Meta:
        db_table = "cost_proposal"
        constraints = [
            models.CheckConstraint(
                condition=Q(data_requirement__in=DATA_REQUIREMENTS),
                name="cost_proposal_data_requirement",
            ),
            models.CheckConstraint(
                condition=Q(data_requirement="Unknown") | Q(data_check__isnull=False),
                name="cost_proposal_decision_has_check",
            ),
        ]

    def __str__(self) -> str:
        return f"bid {self.bid_id} cost proposal ({self.data_requirement})"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


class CostElement(Stamped):
    """One 7.5b cost element line of a cost proposal. rate_source: None = no rate on the
    line; "" = a rate with no source (G-16 holds)."""

    line_id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    proposal = models.ForeignKey(CostProposal, on_delete=models.PROTECT, related_name="elements")
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="+")
    element = models.TextField()
    description = models.TextField()
    amount = TrackedField()
    allowability = models.TextField(default="Not verified")
    basis = models.TextField(blank=True, default="")
    rate_source = models.TextField(null=True, blank=True)  # noqa: DJ001

    class Meta:
        db_table = "cost_element"
        constraints = [
            models.CheckConstraint(
                condition=Q(element__in=COST_ELEMENT_NAMES), name="cost_element_element"
            ),
            models.CheckConstraint(
                condition=Q(allowability__in=ALLOWABILITY), name="cost_element_allowability"
            ),
            models.CheckConstraint(condition=~Q(description=""), name="cost_element_filled"),
        ]

    def __str__(self) -> str:
        return f"bid {self.bid_id} {self.element}: {self.description}"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


class CostIndirectRate(Stamped):
    """A 7.5b indirect cost (overhead, G&A …): a rate applied to a stated base. The rate's
    source is rate_source (company rate record or forward-pricing basis)."""

    rate_id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    proposal = models.ForeignKey(
        CostProposal, on_delete=models.PROTECT, related_name="indirect_rates"
    )
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="+")
    name = models.TextField()
    rate = TrackedField()  # a fraction
    base = TrackedField()

    class Meta:
        db_table = "cost_indirect_rate"
        constraints = [models.CheckConstraint(condition=~Q(name=""), name="cost_indirect_filled")]

    def __str__(self) -> str:
        return f"bid {self.bid_id} indirect {self.name}"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


# 7.4f scope assignment, trade packages and coverage (B54a) ------------------------------
PACKAGE_PERFORMERS = ("Self-perform", "Subcontract", "Supplier", "Service quote", "Mixed")
SCOPE_PERFORMERS = (
    *PACKAGE_PERFORMERS[:4],
    "Owner-furnished",
    "Allowance",
    "Alternate",
    "Excluded",
    "Unknown",
)
RESPONSIBILITY = ("Company", "Sub", "Owner", "Other", "Unknown")
COVERAGE = ("Included", "Excluded", "Qualified")
TREATMENTS = ("Allowance", "Exclusion", "Unknown")


def _item_ref(null: bool = False) -> models.ForeignObject[Any, Any]:
    """A ForeignObject on (bid, item_id) → core.Item (6.2); FK added by migration 0017."""
    return models.ForeignObject(
        "core.Item",
        on_delete=models.PROTECT,
        null=null,
        related_name="+",
        from_fields=("bid", "item_id"),
        to_fields=("bid", "item_id"),
    )


class TradePackage(Stamped):
    """7.4f trade_package, key (bid_id, version_id, package_id).
    TODO(design): make_or_buy_approval_id references 7.4 approval_record (core, not built)."""

    pk = models.CompositePrimaryKey("bid", "version", "package_id")
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="trade_packages")
    version = models.ForeignKey(BidVersion, on_delete=models.PROTECT, related_name="+")
    package_id = models.TextField()
    title = models.TextField()
    scope_description = models.TextField(blank=True, default="")
    inclusions_to_confirm = models.TextField(blank=True, default="")
    exclusions_to_confirm = models.TextField(blank=True, default="")
    drawing_refs = models.TextField(blank=True, default="")
    work_package = models.TextField(blank=True, default="")
    performer = models.TextField(default="Unknown")
    make_or_buy_basis = models.TextField(blank=True, default="")
    make_or_buy_approval_id = models.TextField(null=True, blank=True)  # noqa: DJ001 (7.4f FK)

    class Meta:
        db_table = "trade_package"
        constraints = [
            models.CheckConstraint(condition=~Q(package_id=""), name="trade_package_id_filled"),
            models.CheckConstraint(condition=~Q(title=""), name="trade_package_title_filled"),
            models.CheckConstraint(
                condition=Q(performer__in=[*PACKAGE_PERFORMERS, "Unknown"]),
                name="trade_package_performer",
            ),
        ]

    def __str__(self) -> str:
        return f"bid {self.bid_id} trade package {self.package_id}"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


class Exclusion(Stamped):
    """7.4 exclusion (every bid type, 7.4f F-7), key (bid_id, exclusion_id).
    TODO(design): 7.4 gives exclusion_id alone as the key: (bid_id, exclusion_id) here, as
    every other register. bid_item is a B54a extension (7.4f G-12 condition 2 "a disclosed
    exclusion" for a bid item / CLIN; 7.4 exclusion has only item_id)."""

    pk = models.CompositePrimaryKey("bid", "exclusion_id")
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="exclusions")
    exclusion_id = models.TextField()
    version = models.ForeignKey(
        BidVersion, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    item_id = models.TextField(null=True, blank=True)  # noqa: DJ001 (7.4 FK item, may be blank)
    item = _item_ref(null=True)
    bid_item = models.TextField(blank=True, default="")  # extension (B54a)
    description = models.TextField()
    reason = models.TextField()
    owner = models.TextField()
    disclosed_in_package = models.BooleanField(default=True)

    class Meta:
        db_table = "exclusion"
        constraints = [
            models.CheckConstraint(
                condition=~Q(exclusion_id="") & ~Q(description="") & ~Q(reason="") & ~Q(owner=""),
                name="exclusion_filled",
            ),
        ]
        indexes = [models.Index(fields=["bid", "item_id"], name="exclusion_item_idx")]

    def __str__(self) -> str:
        return f"bid {self.bid_id} exclusion {self.exclusion_id}"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


class Allowance(Stamped):
    """7.4 allowance, key (bid_id, allowance_id) (as Exclusion).
    TODO(design): approval_id references 7.4 approval_record (core, not built)."""

    pk = models.CompositePrimaryKey("bid", "allowance_id")
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="allowances")
    allowance_id = models.TextField()
    version = models.ForeignKey(
        BidVersion, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    item_id = models.TextField(null=True, blank=True)  # noqa: DJ001 (7.4 FK item, may be blank)
    item = _item_ref(null=True)
    description = models.TextField()
    basis = models.TextField()
    amount = TrackedField()
    owner = models.TextField()
    in_gmp = models.BooleanField(null=True, blank=True)
    approval_id = models.TextField(null=True, blank=True)  # noqa: DJ001 (7.4 FK approval_record)

    class Meta:
        db_table = "allowance"
        constraints = [
            models.CheckConstraint(
                condition=~Q(allowance_id="") & ~Q(description="") & ~Q(basis="") & ~Q(owner=""),
                name="allowance_filled",
            ),
        ]
        indexes = [models.Index(fields=["bid", "item_id"], name="allowance_item_idx")]

    def __str__(self) -> str:
        return f"bid {self.bid_id} allowance {self.allowance_id}"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


class ScopeAssignment(Stamped):
    """7.4f scope_assignment: one performer per item and version, key (bid_id, version_id,
    item_id). package_id, exclusion_id and allowance_id are composite FKs (migration 0017).
    split_explanation is a B54a extension (G-12 condition 4 "split into separate lines with
    an explanation"; estimate_line holds one line per item)."""

    pk = models.CompositePrimaryKey("bid", "version", "item_id")
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="scope_assignments")
    version = models.ForeignKey(BidVersion, on_delete=models.PROTECT, related_name="+")
    item_id = models.TextField()
    item = _item_ref()
    package_id = models.TextField(null=True, blank=True)  # noqa: DJ001 (7.4f FK trade_package)
    performer = models.TextField()
    furnish = models.TextField(default="Unknown")
    install = models.TextField(default="Unknown")
    test = models.TextField(default="Unknown")
    warrant = models.TextField(default="Unknown")
    exclusion_id = models.TextField(null=True, blank=True)  # noqa: DJ001 (7.4f FK exclusion)
    allowance_id = models.TextField(null=True, blank=True)  # noqa: DJ001 (7.4f FK allowance)
    basis = models.TextField(blank=True, default="")
    split_explanation = models.TextField(blank=True, default="")  # extension (B54a)

    class Meta:
        db_table = "scope_assignment"
        constraints = [
            models.CheckConstraint(
                condition=Q(performer__in=SCOPE_PERFORMERS), name="scope_assignment_performer"
            ),
            *(
                models.CheckConstraint(
                    condition=Q(**{f"{c}__in": RESPONSIBILITY}), name=f"scope_assignment_{c}"
                )
                for c in ("furnish", "install", "test", "warrant")
            ),
            models.CheckConstraint(
                condition=~Q(performer="Excluded") | Q(exclusion_id__isnull=False),
                name="scope_assignment_excluded_needs_exclusion",
            ),
            models.CheckConstraint(
                condition=~Q(performer="Allowance") | Q(allowance_id__isnull=False),
                name="scope_assignment_allowance_needs_allowance",
            ),
        ]
        indexes = [models.Index(fields=["bid", "item_id"], name="scope_assignment_item_idx")]

    def __str__(self) -> str:
        return f"bid {self.bid_id} scope assignment {self.item_id}"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


class UnresolvedScope(Stamped):
    """7.4 unresolved_scope (every bid type, 7.4f F-7), key (bid_id, scope_id) (as
    Exclusion). allowance_id, exclusion_id and risk_id are composite FKs (migration 0017)."""

    pk = models.CompositePrimaryKey("bid", "scope_id")
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="unresolved_scope")
    scope_id = models.TextField()
    description = models.TextField()
    treatment = models.TextField(default="Unknown")
    allowance_id = models.TextField(null=True, blank=True)  # noqa: DJ001 (7.4 FK allowance)
    exclusion_id = models.TextField(null=True, blank=True)  # noqa: DJ001 (7.4 FK exclusion)
    owner = models.TextField(blank=True, default="")
    risk_id = models.TextField(null=True, blank=True)  # noqa: DJ001 (7.4 FK risk)

    class Meta:
        db_table = "unresolved_scope"
        constraints = [
            models.CheckConstraint(
                condition=~Q(scope_id="") & ~Q(description=""), name="unresolved_scope_filled"
            ),
            models.CheckConstraint(
                condition=Q(treatment__in=TREATMENTS), name="unresolved_scope_treatment"
            ),
            models.CheckConstraint(
                condition=~Q(treatment="Allowance") | Q(allowance_id__isnull=False),
                name="unresolved_scope_allowance",
            ),
            models.CheckConstraint(
                condition=~Q(treatment="Exclusion") | Q(exclusion_id__isnull=False),
                name="unresolved_scope_exclusion",
            ),
        ]

    def __str__(self) -> str:
        return f"bid {self.bid_id} unresolved scope {self.scope_id}"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


class QuoteScopeItem(Stamped):
    """7.4f quote_scope_item: a quote's coverage of one Item ID (F-3), key (bid_id,
    level_id, item_id); FKs to quote_level and item (migration 0017)."""

    pk = models.CompositePrimaryKey("bid", "level_id", "item_id")
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="quote_scope_items")
    level_id = models.TextField()
    item_id = models.TextField()
    item = _item_ref()
    coverage = models.TextField()
    note = models.TextField(blank=True, default="")

    class Meta:
        db_table = "quote_scope_item"
        constraints = [
            models.CheckConstraint(
                condition=Q(coverage__in=COVERAGE), name="quote_scope_item_coverage"
            ),
        ]
        indexes = [models.Index(fields=["bid", "item_id"], name="quote_scope_item_item_idx")]

    def __str__(self) -> str:
        return f"bid {self.bid_id} quote {self.level_id} scope {self.item_id}"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


# 7.4f qualifications and flowdown exceptions, 7.4e quote distribution (B54b) -------------
QUALIFICATION_KINDS = ("Qualification", "Clarification", "Assumption", "Substitution")
YES_NO_UNKNOWN = ("Yes", "No", "Unknown")


class Qualification(Stamped):
    """7.4f qualification (F-5, F-6), key (bid_id, version_id, qual_id); permitted_req_id is
    the T1 row stating the solicitation allows it (composite FK, migration 0018)."""

    pk = models.CompositePrimaryKey("bid", "version", "qual_id")
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="qualifications")
    version = models.ForeignKey(BidVersion, on_delete=models.PROTECT, related_name="+")
    qual_id = models.TextField()
    kind = models.TextField()
    text = models.TextField()
    applies_to = models.TextField(blank=True, default="")
    bid_prime = models.ForeignKey(
        BidPrime, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    permitted_req_id = models.TextField(null=True, blank=True)  # noqa: DJ001 (7.4f FK T1)
    disclosed = models.BooleanField(default=True)

    class Meta:
        db_table = "qualification"
        constraints = [
            models.CheckConstraint(
                condition=~Q(qual_id="") & ~Q(text=""), name="qualification_filled"
            ),
            models.CheckConstraint(
                condition=Q(kind__in=QUALIFICATION_KINDS), name="qualification_kind"
            ),
        ]

    def __str__(self) -> str:
        return f"bid {self.bid_id} qualification {self.qual_id}"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


class QuoteFlowdownException(Stamped):
    """7.4f quote_flowdown_exception (F-13): a sub's exception to a T1 requirement, key
    (bid_id, level_id, req_id); FKs to quote_level and compliance_req (migration 0018)."""

    pk = models.CompositePrimaryKey("bid", "level_id", "req_id")
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="+")
    level_id = models.TextField()
    req_id = models.TextField()
    exception = models.TextField()

    class Meta:
        db_table = "quote_flowdown_exception"
        constraints = [
            models.CheckConstraint(
                condition=~Q(exception=""), name="quote_flowdown_exception_filled"
            ),
        ]

    def __str__(self) -> str:
        return f"bid {self.bid_id} quote {self.level_id} flowdown exception {self.req_id}"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


class PackageRevision(Stamped):
    """Extension (B54b): 7.3b "Trade packages released from it carry revision P1 … each
    affected package gets a new revision". 7.4f trade_package has no revision column, so each
    released revision is a row (never edited or deleted), key (bid_id, version_id,
    package_id, revision); seq orders them (the highest is current). (version_id,
    package_id) is a composite FK to trade_package (migration 0018)."""

    pk = models.CompositePrimaryKey("bid", "version", "package_id", "revision")
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="+")
    version = models.ForeignKey(BidVersion, on_delete=models.PROTECT, related_name="+")
    package_id = models.TextField()
    revision = models.TextField()
    seq = models.PositiveIntegerField()

    class Meta:
        db_table = "package_revision"
        constraints = [
            models.CheckConstraint(condition=~Q(revision=""), name="package_revision_filled"),
            models.UniqueConstraint(
                fields=["bid", "version", "package_id", "seq"], name="package_revision_seq"
            ),
        ]

    def __str__(self) -> str:
        return f"bid {self.bid_id} package {self.package_id} revision {self.revision}"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


class QuoteDistribution(Stamped):
    """7.4e quote_distribution: who received each package revision and whether their quote
    covers it, key (bid_id, package, package_revision, recipient); quote_level_id is a
    composite FK (migration 0018). TODO(design): released_by_approval_id references 7.4
    approval_record (core, not built): text."""

    pk = models.CompositePrimaryKey("bid", "package", "package_revision", "recipient")
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="+")
    package = models.TextField()
    package_revision = models.TextField()
    recipient = models.TextField()
    released_by_approval_id = models.TextField(null=True, blank=True)  # noqa: DJ001 (7.4e FK)
    sent_date = models.DateField(null=True, blank=True)
    quote_level_id = models.TextField(null=True, blank=True)  # noqa: DJ001 (7.4e quote_level)
    covers_revision = models.TextField(default="Unknown")

    class Meta:
        db_table = "quote_distribution"
        constraints = [
            models.CheckConstraint(
                condition=~Q(package="") & ~Q(package_revision="") & ~Q(recipient=""),
                name="quote_distribution_filled",
            ),
            models.CheckConstraint(
                condition=Q(covers_revision__in=YES_NO_UNKNOWN),
                name="quote_distribution_covers_revision",
            ),
        ]

    def __str__(self) -> str:
        return f"bid {self.bid_id} distribution {self.package} {self.package_revision}"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


class ScopePermission(Stamped):
    """Extension (B54b): 7.4f "Step 2 records, as a T1 row, whether the solicitation
    permits exclusions, qualifications and substitutions" (F-5). One row per bid naming that
    T1 row (composite FK, migration 0018) and its answer, read by release check 15.
    TODO(design): T1 (7.4c) has no column marking that row or its answer."""

    bid = models.OneToOneField(
        Bid, on_delete=models.PROTECT, primary_key=True, related_name="scope_permission"
    )
    req_id = models.TextField()
    permits = models.TextField(default="Unknown")

    class Meta:
        db_table = "scope_permission"
        constraints = [
            models.CheckConstraint(
                condition=Q(permits__in=YES_NO_UNKNOWN), name="scope_permission_permits"
            ),
            models.CheckConstraint(condition=~Q(req_id=""), name="scope_permission_req_filled"),
        ]

    def __str__(self) -> str:
        return f"bid {self.bid_id} scope permission {self.req_id}"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


ROM_PURPOSES = ("Pre-quote", "Plug", "Benchmark")
ROM_CLASSES = ("R1 Quantity-based", "R2 Unit-cost from history", "R3 Budget allowance")
ROM_EVIDENCE = ("Calculation", "Judgment", "Open item")
ROM_STATUSES = ("Draft", "Accepted", "Stale", "Superseded")
ROM_COST_KINDS = ("Labor", "Material", "Equipment", "Sub-tier", "Other", "Sub OH&P")
ROM_RATE_SOURCES = ("RateCard", "History", "BidInput", "WageDecision")
ROM_CONFIDENCE = ("High", "Medium", "Low")


class RomEstimate(Stamped):
    """7.4g rom_estimate, key (bid_id, version_id, rom_id); (version_id, package_id) is a
    composite FK to trade_package (migration 0019). Totals are Tracked (5.1 columns).

    Extensions (B55a): package_revision (the package's current revision when built; a later
    revision makes the ROM stale, 7.4g §5 "scope map ... changes") and ohp_trade (the trade
    whose company Sub OH&P allowance the ROM uses, 4D.3 "by trade"; trade_package has no
    trade column). TODO(design): approval_id references approval_record (core, not built):
    text; the CHECK "purpose <> 'Plug' OR approval_id IS NOT NULL OR status = 'Draft'" is
    B55b's (plugs). prepared_by is a bid-team user (7.4g TEXT).
    """

    pk = models.CompositePrimaryKey("bid", "version", "rom_id")
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="+")
    version = models.ForeignKey(BidVersion, on_delete=models.PROTECT, related_name="+")
    rom_id = models.TextField()
    package_id = models.TextField()
    purpose = models.TextField()
    rom_class = models.TextField()
    basis = models.TextField()
    prepared_by = models.ForeignKey("core.User", on_delete=models.PROTECT, related_name="+")
    prepared_at = models.DateTimeField(default=timezone.now)
    total_low = TrackedField()
    total_likely = TrackedField()
    total_high = TrackedField()
    evidence_class = models.TextField()
    status = models.TextField(default="Draft")
    approval_id = models.TextField(null=True, blank=True)  # noqa: DJ001 (7.4g FK, B55b)
    package_revision = models.TextField(blank=True, default="")
    ohp_trade = models.TextField(blank=True, default="")

    class Meta:
        db_table = "rom_estimate"
        constraints = [
            models.CheckConstraint(condition=~Q(rom_id=""), name="rom_estimate_id_filled"),
            models.CheckConstraint(condition=~Q(basis=""), name="rom_estimate_basis_filled"),
            models.CheckConstraint(condition=Q(purpose__in=ROM_PURPOSES), name="rom_purpose"),
            models.CheckConstraint(condition=Q(rom_class__in=ROM_CLASSES), name="rom_class"),
            models.CheckConstraint(
                condition=Q(evidence_class__in=ROM_EVIDENCE), name="rom_evidence_class"
            ),
            models.CheckConstraint(condition=Q(status__in=ROM_STATUSES), name="rom_status"),
        ]

    def __str__(self) -> str:
        return f"bid {self.bid_id} ROM {self.rom_id}"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


class RomLine(Stamped):
    """7.4g rom_line, key (bid_id, version_id, rom_id, line_no); (version_id, rom_id) →
    rom_estimate and (bid_id, item_id) → item (migration 0019). Every number is a Tracked
    value (5.1 columns) rather than 7.4g's one unit_cost_m / amount_m per three values.
    CHECK "no rate without a source" (7.4g). Extensions (B55a): rate_reference (the rate
    card key, history references or bid-input source as text; 7.4g's rate_card_id,
    historical_cost_id and wd_id point at tables not built) and history_count. 7.4g's
    qty_source rule column is quantity_source (qty's 5.1 companion is qty_source), as T5.
    """

    pk = models.CompositePrimaryKey("bid", "version", "rom_id", "line_no")
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="+")
    version = models.ForeignKey(BidVersion, on_delete=models.PROTECT, related_name="+")
    rom_id = models.TextField()
    line_no = models.PositiveIntegerField()
    item_id = models.TextField(null=True, blank=True)  # noqa: DJ001 (7.4g FK item, may be blank)
    item = models.ForeignObject(
        "core.Item",
        on_delete=models.PROTECT,
        null=True,
        related_name="+",
        from_fields=("bid", "item_id"),
        to_fields=("bid", "item_id"),
    )
    qty = TrackedField()
    unit = models.TextField(blank=True, default="")
    quantity_source = models.TextField(null=True, blank=True)  # noqa: DJ001 (7.4g qty_source)
    prod_rate = TrackedField()  # units per labor-hour (7.6)
    labor_hours = TrackedField()
    cost_kind = models.TextField()
    unit_cost_low = TrackedField()
    unit_cost_likely = TrackedField()
    unit_cost_high = TrackedField()
    rate_source_kind = models.TextField(null=True, blank=True)  # noqa: DJ001 (7.4g CHECK)
    rate_reference = models.TextField(blank=True, default="")
    rate_as_of = models.DateField(null=True, blank=True)
    history_count = models.PositiveIntegerField(default=0)
    amount_low = TrackedField()
    amount_likely = TrackedField()
    amount_high = TrackedField()
    confidence = models.TextField(null=True, blank=True)  # noqa: DJ001 (7.4g CHECK)

    class Meta:
        db_table = "rom_line"
        constraints = [
            models.CheckConstraint(condition=Q(cost_kind__in=ROM_COST_KINDS), name="rom_cost_kind"),
            models.CheckConstraint(
                condition=Q(quantity_source__isnull=True) | Q(quantity_source__in=QTY_SOURCES),
                name="rom_line_qty_source",
            ),
            models.CheckConstraint(
                condition=Q(rate_source_kind__isnull=True)
                | Q(rate_source_kind__in=ROM_RATE_SOURCES),
                name="rom_line_rate_source_kind",
            ),
            models.CheckConstraint(
                condition=Q(confidence__isnull=True) | Q(confidence__in=ROM_CONFIDENCE),
                name="rom_line_confidence",
            ),
            models.CheckConstraint(
                condition=Q(unit_cost_likely_value__isnull=True)
                | Q(rate_source_kind__isnull=False),
                name="rom_line_rate_has_source",
            ),
        ]

    def __str__(self) -> str:
        return f"bid {self.bid_id} ROM {self.rom_id} line {self.line_no}"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


# ---- 7.4g plug numbers (block B55b) ----

PLUG_DESIGNATIONS = tuple(d.value for d in Designation)


class RomPlug(Stamped):
    """7.4g §6 plug: a ROM carried as a package price, key (bid_id, version_id, rom_id) →
    rom_estimate (migration 0020). Extension table for 7.4g's estimate_line plug_rom_id,
    plug_risk_id and plug_open_item_id: new estimate_line columns would rebuild that table
    on SQLite and drop its triggers (B54b note). item_id is the T5 line whose sub_cost
    carries the plug; risk_id the T9 row with the exposure (composite FKs).

    TODO(design): 7.4g "an open item ... with owner and deadline": no open-item table exists;
    the open item is the three open_item columns here.
    """

    pk = models.CompositePrimaryKey("bid", "version", "rom_id")
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="+")
    version = models.ForeignKey(BidVersion, on_delete=models.PROTECT, related_name="+")
    rom_id = models.TextField()
    package_id = models.TextField()
    item_id = models.TextField()
    item = models.ForeignObject(
        "core.Item",
        on_delete=models.PROTECT,
        related_name="+",
        from_fields=("bid", "item_id"),
        to_fields=("bid", "item_id"),
    )
    risk_id = models.TextField()
    open_item = models.TextField(default="quote needed")
    open_item_owner = models.ForeignKey(
        "core.User", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    open_item_deadline = models.DateField(null=True, blank=True)

    class Meta:
        db_table = "rom_plug"
        constraints = [
            models.CheckConstraint(condition=~Q(risk_id=""), name="rom_plug_risk_filled"),
            models.CheckConstraint(condition=~Q(open_item=""), name="rom_plug_open_item_filled"),
        ]

    def __str__(self) -> str:
        return f"bid {self.bid_id} plug {self.rom_id}"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


class RomPlugApproval(Stamped):
    """A plug's human approval (5.4 ApprovalRecord fields): Bid Manager before the quote
    cutoff, Pricing Approver, and the threshold tier's approver for a material amount
    (7.4g §6 1 and 3). Never deleted. (version_id, rom_id) → rom_estimate (migration 0020):
    the Bid Manager's comes before the plug row exists.

    TODO(design): 7.4g approval_id "REFERENCES approval_record": core's table is not built;
    these rows hold the plug approvals until it is.
    """

    approval_id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="+")
    version = models.ForeignKey(BidVersion, on_delete=models.PROTECT, related_name="+")
    rom_id = models.TextField()
    designation = models.TextField()
    person = models.ForeignKey("core.User", on_delete=models.PROTECT, related_name="+")
    official_name = models.TextField()
    on = models.DateField()
    evidence = models.ForeignKey(
        "core.BidFile", on_delete=models.PROTECT, db_column="evidence_file", related_name="+"
    )
    # The figures approved (Pricing Approver and tier rows): a recomputed ROM needs a new
    # approval. Plain numbers of the ROM's likely total and high − likely when approved.
    plug_amount = models.DecimalField(max_digits=18, decimal_places=4, null=True, blank=True)
    exposure = models.DecimalField(max_digits=18, decimal_places=4, null=True, blank=True)

    class Meta:
        db_table = "rom_plug_approval"
        constraints = [
            models.CheckConstraint(
                condition=Q(designation__in=PLUG_DESIGNATIONS), name="rom_plug_approval_designation"
            ),
            models.CheckConstraint(
                condition=~Q(official_name=""), name="rom_plug_approval_name_filled"
            ),
        ]
        indexes = [models.Index(fields=["bid", "version", "rom_id"], name="rom_plug_approval_idx")]

    def __str__(self) -> str:
        return f"bid {self.bid_id} plug {self.rom_id} {self.designation} by {self.person_id}"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


LATE_CHANGE_CHOICES = (  # 7.3 late-addendum escalation: the Bid Manager's three choices
    "Rework and re-approve",
    "Ask the buyer for an extension",
    "No-bid or withdraw",
)


class LateChangeDecision(Stamped):
    """7.3 late-addendum escalation (block B57c, AT-E13): an addendum or SF 30 recorded
    inside the bid's late-change window places a decision for the Bid Manager. One row per
    change event; choice "" = waiting. Once chosen it is never changed or deleted.

    window_hours/window_marker: the bid's company_late_change_window snapshot (4D.6) as it
    was read; deadline: bid.due_utc then. rows: the rows the change reopened, as the
    recorder listed them (TODO(design): 7.3 "EST-13 lists them"; EST-13 is not built).
    TODO(design): 11.2a / AT-E19 Approvals inbox does not exist yet; approval_record (5.4).
    """

    change = models.OneToOneField(
        ChangeEvent, on_delete=models.PROTECT, primary_key=True, related_name="late_decision"
    )
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="late_decisions")
    window_hours = models.TextField(blank=True, default="")  # "" = Unknown
    window_marker = models.TextField()
    deadline = models.DateTimeField()
    rows = models.JSONField(default=list)
    choice = models.TextField(blank=True, default="")
    chosen_by = models.ForeignKey(
        "core.User", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    chosen_at = models.DateTimeField(null=True, blank=True)
    note = models.TextField(blank=True, default="")

    class Meta:
        db_table = "late_change_decision"
        constraints = [
            models.CheckConstraint(
                condition=Q(choice="") | Q(choice__in=LATE_CHANGE_CHOICES),
                name="late_change_decision_choice",
            ),
            models.CheckConstraint(
                condition=(Q(choice="") & Q(chosen_by__isnull=True) & Q(chosen_at__isnull=True))
                | (~Q(choice="") & Q(chosen_by__isnull=False) & Q(chosen_at__isnull=False)),
                name="late_change_decision_who_chose",
            ),
        ]
        indexes = [models.Index(fields=["bid", "choice"], name="late_change_decision_idx")]

    def __str__(self) -> str:
        return f"bid {self.bid_id} late change {self.change_id} {self.choice or 'waiting'}"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


class ReleaseTerms(Stamped):
    """4D.6 release_terms (block B58b): the 4D.4 E release inputs (steps 8–9), one row per
    bid version. Blank text, a null date and an Unknown Tracked value are Unknown.

    TODO(design): 4D.4 E names fields 4D.6 gives no column for; extensions here:
    security_required ("Required if the solicitation requires security": whether it does),
    reps_certs_current ("reps_certs_current (SAM.gov) ... boolean"; Yes/No/Unknown),
    flowdowns_confirmed ("cmmc_required ..., flowdowns confirmed") and sprs_assessment_date
    (9.4 "Release inputs (4D.4 E) include sprs_assessment_date"). 4D.4 E calls
    bid_security_type and delivery_method "enum" but lists no values: text.
    """

    pk = models.CompositePrimaryKey("bid", "version")
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="release_terms")
    version = models.ForeignKey(BidVersion, on_delete=models.PROTECT, related_name="+")
    security_required = models.TextField(default="Unknown")
    bid_security_type = models.TextField(blank=True, default="")
    penal_sum = TrackedField()
    penal_pct = TrackedField()  # a fraction, as numeric(9,6) in 4D.6
    surety = models.TextField(blank=True, default="")
    bid_validity_days = TrackedField()
    delivery_method = models.TextField(blank=True, default="")
    delivery_address = models.TextField(blank=True, default="")
    deadline = models.DateTimeField(null=True, blank=True)
    deadline_tz = models.TextField(blank=True, default="")
    reps_certs_current = models.TextField(default="Unknown")
    reps_certs_checked_date = models.DateField(null=True, blank=True)
    cmmc_required = models.TextField(blank=True, default="")
    flowdowns_confirmed = models.TextField(blank=True, default="")
    sprs_assessment_date = models.DateField(null=True, blank=True)
    # B73b (Appendix A check 6, 7.10, AT-F2): the solicitation's bid-guarantee rule and the
    # T1 row that records it. TODO(design): 4D.6 has no columns for the rule; extensions.
    guarantee_req_id = models.TextField(blank=True, default="")
    guarantee_rule = models.TextField(blank=True, default="")  # "" = Unknown
    guarantee_pct = TrackedField()  # a fraction of the final offer
    guarantee_sum = TrackedField()  # the fixed sum
    guarantee_cap = TrackedField()  # the cap on a capped percentage

    class Meta:
        db_table = "release_terms"
        constraints = [
            models.CheckConstraint(
                condition=Q(security_required__in=YES_NO_UNKNOWN),
                name="release_terms_security_required",
            ),
            models.CheckConstraint(
                condition=Q(reps_certs_current__in=YES_NO_UNKNOWN),
                name="release_terms_reps_current",
            ),
            models.CheckConstraint(
                condition=Q(deadline__isnull=True) | ~Q(deadline_tz=""),
                name="release_terms_deadline_tz",  # 4D.4 E "Time zone mandatory"
            ),
            models.CheckConstraint(
                condition=Q(
                    guarantee_rule__in=["", "Percentage", "Fixed sum", "Capped percentage"]
                ),
                name="release_terms_guarantee_rule",
            ),
        ]

    def __str__(self) -> str:
        return f"bid {self.bid_id} release terms (version {self.version_id})"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


class PricingTerm(Stamped):
    """4D.6 pricing_terms (block B59a): one 4D.4 B pricing input of a bid version for its
    payment type (7.5a capture_field key). value is a Tracked amount (5.1 columns);
    text_value holds a text input (bearer, references, formula text, rules); source_ref is
    where the input was read. Never deleted: a changed input is the same row updated.

    TODO(design): 4D.6 keys the table (bid, version, payment_type, field_key) but 4D.4 B
    asks some inputs per entry ("loaded rate schedule (per classification)", coefficients,
    reimbursable categories): field_key is then "<key>|<entry>" (one row per entry).
    """

    pk = models.CompositePrimaryKey("bid", "version", "payment_type", "field_key")
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="pricing_terms")
    version = models.ForeignKey(BidVersion, on_delete=models.PROTECT, related_name="+")
    payment_type = models.TextField()
    field_key = models.TextField()
    value = TrackedField()
    text_value = models.TextField(blank=True, default="")
    source_ref = models.TextField(blank=True, default="")

    class Meta:
        db_table = "pricing_terms"
        constraints = [
            models.CheckConstraint(
                condition=~Q(payment_type="") & ~Q(field_key=""), name="pricing_terms_keyed"
            ),
        ]

    def __str__(self) -> str:
        return f"bid {self.bid_id} {self.payment_type} {self.field_key}"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


WD_STATUSES = ("Proposed", "Governing", "Superseded", "NotApplicable")  # 7.4d
WD_AUTHORITIES = ("Federal", "State", "Local")  # 7.4h issuing_authority


class WageDecision(Stamped):
    """4D.6 wage_decision extended by 7.4d (block B59b): one published wage decision (or a
    modification of one) on a bid version. Never deleted: a modification is a new row whose
    supersedes points at the old one. checked_by / checked_date: until both are set the
    decision is Not verified (4D.4 C). governs: the Contracts Lead determination that made
    it Governing (4D.6 governs_determination_id)."""

    wd_id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="wage_decisions")
    version = models.ForeignKey(BidVersion, on_delete=models.PROTECT, related_name="+")
    identifier = models.TextField()
    modification_no = models.TextField()
    locality = models.TextField()
    construction_type = models.TextField()
    applies_to = models.TextField(blank=True, default="")
    source_url = models.TextField(blank=True, default="")
    source_doc_id = models.TextField(blank=True, default="")
    published_date = models.DateField(null=True, blank=True)
    checked_by = models.ForeignKey(
        "core.User", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    checked_date = models.DateField(null=True, blank=True)
    status = models.TextField(default="Proposed")
    supersedes = models.ForeignKey(
        "self", null=True, blank=True, on_delete=models.PROTECT, related_name="successors"
    )
    governs = models.ForeignKey(
        "WageDetermination", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    # 7.4h (block B51a): who issued the decision, the issuing authority's reference, and
    # (State or Local) the regulatory_check that the state or local act applies.
    issuing_authority = models.TextField(default="Federal")
    authority_ref = models.TextField(blank=True, default="")
    applicability_check = models.ForeignKey(
        RegulatoryCheck, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )

    class Meta:
        db_table = "wage_decision"
        constraints = [
            models.CheckConstraint(
                condition=Q(issuing_authority__in=WD_AUTHORITIES),
                name="wage_decision_issuing_authority",
            ),
            models.CheckConstraint(
                condition=Q(status__in=WD_STATUSES), name="wage_decision_status_valid"
            ),
            models.CheckConstraint(
                condition=~Q(identifier="")
                & ~Q(modification_no="")
                & ~Q(locality="")
                & ~Q(construction_type=""),
                name="wage_decision_filled",
            ),
            models.CheckConstraint(
                condition=~Q(status="Governing") | Q(governs__isnull=False),
                name="wage_decision_governing_determined",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.identifier} / Mod {self.modification_no}"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


class WageRate(Stamped):
    """4D.6 wage_rate: one classification of a wage decision; base rate and fringe are
    Tracked (5.1 columns). Never deleted."""

    pk = models.CompositePrimaryKey("decision", "classification")
    decision = models.ForeignKey(
        WageDecision, on_delete=models.PROTECT, db_column="wd_id", related_name="rates"
    )
    classification = models.TextField()
    base_rate = TrackedField()
    fringe = TrackedField()

    class Meta:
        db_table = "wage_rate"
        constraints = [
            models.CheckConstraint(
                condition=~Q(classification=""), name="wage_rate_classification_filled"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.decision_id} {self.classification}"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.decision.bid_id)


class WageClassMap(Stamped):
    """BS-011 (B139): which classification of a wage decision a labor class of the company
    rate card is, when their names differ. A person records it; one per class and bid."""

    map_id = models.BigAutoField(primary_key=True)
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="+")
    wage_class = models.TextField()
    classification = models.TextField()

    class Meta:
        db_table = "wage_class_map"
        constraints = [
            models.UniqueConstraint(fields=["bid", "wage_class"], name="wage_class_map_once"),
            models.CheckConstraint(
                condition=~Q(wage_class="") & ~Q(classification=""), name="wage_class_map_filled"
            ),
        ]

    def __str__(self) -> str:
        return f"bid {self.bid_id} {self.wage_class} = {self.classification}"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


class WageDetermination(Stamped):
    """7.4d rule 2 / 4D.4 C "governs_bid determination": the Contracts Lead's record (5.4
    fields: person, official name, designation, date, evidence file) with its authority.
    timing_check: the WageDecision regulatory_check of publication timing versus bid
    opening (needed for a modification). Never edited or deleted.

    TODO(design): 5.4's approval_record table belongs to app.core; this table holds the
    determination until it exists (as bid_approval does).
    """

    determination_id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="+")
    decision = models.ForeignKey(
        WageDecision, on_delete=models.PROTECT, related_name="determinations"
    )
    person = models.ForeignKey("core.User", on_delete=models.PROTECT, related_name="+")
    official_name = models.TextField()
    designation = models.TextField()
    on = models.DateField()
    authority = models.TextField()
    evidence = models.ForeignKey(
        "core.BidFile", on_delete=models.PROTECT, db_column="evidence_file", related_name="+"
    )
    timing_check = models.ForeignKey(
        RegulatoryCheck, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )

    class Meta:
        db_table = "wage_determination"
        constraints = [
            models.CheckConstraint(
                condition=Q(designation=Designation.CONTRACTS_LEAD.value)
                & ~Q(authority="")
                & ~Q(official_name=""),
                name="wage_determination_filled",
            ),
        ]

    def __str__(self) -> str:
        return f"determination {self.determination_id} for {self.decision_id}"


class WageNotApplicable(Stamped):
    """B148 (BS-058; owner decision 2026-12-27): the Contracts Lead's record that no wage
    decision applies to the bid (who, when, why). While one stands and the bid holds no wage
    decision, T5 base rate and fringe from the bid rate table are not marked Not verified.
    Withdrawn, never edited or deleted.

    TODO(design): 7.4b T5 and 7.6 say "cite the wage decision when one applies" and 4D.4 C
    "Required when ... trigger Davis-Bacon", but name no record that none applies. The owner
    chose this one.
    """

    record_id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="+")
    person = models.ForeignKey("core.User", on_delete=models.PROTECT, related_name="+")
    official_name = models.TextField()
    designation = models.TextField()
    on = models.DateField()
    reason = models.TextField()
    withdrawn_by = models.ForeignKey(
        "core.User", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    withdrawn_on = models.DateField(null=True, blank=True)
    withdrawn_reason = models.TextField(blank=True, default="")

    class Meta:
        db_table = "wage_not_applicable"
        constraints = [
            models.CheckConstraint(
                condition=Q(designation=Designation.CONTRACTS_LEAD.value)
                & ~Q(reason="")
                & ~Q(official_name=""),
                name="wage_not_applicable_filled",
            ),
            models.UniqueConstraint(
                fields=["bid"],
                condition=Q(withdrawn_on__isnull=True),
                name="wage_not_applicable_one_standing",
            ),
        ]

    def __str__(self) -> str:
        return f"no wage decision applies to {self.bid_id}"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


# ---- 7.4h contract-terms checklist (block B51a) ----


class ContractTerm(Stamped):
    """7.4h contract-terms checklist (State and local and Commercial bids, step 3): one
    seeded item per bid, answered from the contract with a citation or left Unknown (answer
    and citation both blank). material is Y, N or Unknown; a material item opens a T9 risk
    row, whose Risk ID is kept in risk_id. Never deleted.

    TODO(design): 7.4h does not say whether the checklist is per bid or per bid version:
    per bid (contract terms belong to the solicitation; an addendum is answered again).
    """

    pk = models.CompositePrimaryKey("bid", "seq")
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="contract_terms")
    seq = models.PositiveSmallIntegerField()
    item = models.TextField()
    answer = models.TextField(blank=True, default="")
    citation = models.TextField(blank=True, default="")
    material = models.TextField(default="Unknown")
    risk_id = models.TextField(blank=True, default="")
    answered_by = models.ForeignKey(
        "core.User", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    answered_on = models.DateField(null=True, blank=True)

    class Meta:
        db_table = "contract_term"
        constraints = [
            models.CheckConstraint(condition=~Q(item=""), name="contract_term_item_filled"),
            models.CheckConstraint(
                condition=Q(material__in=T9_MATERIAL), name="contract_term_material"
            ),
            models.CheckConstraint(
                condition=(Q(answer="") & Q(citation=""))
                | (~Q(answer="") & ~Q(citation="") & Q(answered_on__isnull=False)),
                name="contract_term_answer_cited",
            ),
        ]

    def __str__(self) -> str:
        return f"bid {self.bid_id} contract term {self.seq}: {self.item}"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


# ---- 7.4h state certifications, participation goals, tax treatment (block B51b) ----

TAX_TREATMENTS = ("Taxable", "Exempt with certificate", "Owner direct purchase", "Unknown")


class _BidRecord(Stamped):
    """A B51b record of one bid (never deleted; the bid team adds and updates it)."""

    record_id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    class Meta:
        abstract = True

    @property
    def audit_bid_ref(self) -> str:
        return str(getattr(self, "bid_id"))  # noqa: B009


class StateCertification(_BidRecord):
    """7.4h state_certification: a certification the solicitation requires, with its type,
    form (a published form-mapper form, 4C; null = none named), statute citation, signer and
    evidence file. It is signed when the signer and the signed evidence file are both set.

    TODO(design): 7.4h names no signer designation: signer is the name as signed (text)."""

    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="state_certifications")
    cert_type = models.TextField()
    form = models.ForeignKey(
        "forms.MappedForm", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    statute_citation = models.TextField(blank=True, default="")
    signer = models.TextField(blank=True, default="")
    evidence = models.ForeignKey(
        "core.BidFile", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )

    class Meta:
        db_table = "state_certification"
        constraints = [
            models.CheckConstraint(condition=~Q(cert_type=""), name="state_cert_type_filled"),
        ]

    def __str__(self) -> str:
        return f"bid {self.bid_id} state certification {self.cert_type}"


class ParticipationGoal(_BidRecord):
    """7.4h participation goal (DBE, MBE, WBE or similar) the solicitation sets.

    TODO(design): 7.4h "records the goal" does not say percentage or amount: goal is a
    Tracked amount; goal_text keeps the solicitation's wording (for example "12% of bid")."""

    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="participation_goals")
    program = models.TextField()
    goal = TrackedField()
    goal_text = models.TextField(blank=True, default="")

    class Meta:
        db_table = "participation_goal"
        constraints = [
            models.CheckConstraint(condition=~Q(program=""), name="participation_program_filled"),
        ]

    def __str__(self) -> str:
        return f"bid {self.bid_id} {self.program} goal"


class ParticipationFirm(_BidRecord):
    """7.4h listed firm: certification evidence file and committed amount (Tracked)."""

    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="+")
    goal = models.ForeignKey(ParticipationGoal, on_delete=models.PROTECT, related_name="firms")
    firm_name = models.TextField()
    evidence = models.ForeignKey("core.BidFile", on_delete=models.PROTECT, related_name="+")
    committed = TrackedField()

    class Meta:
        db_table = "participation_firm"
        constraints = [
            models.CheckConstraint(condition=~Q(firm_name=""), name="participation_firm_named"),
        ]

    def __str__(self) -> str:
        return f"bid {self.bid_id} firm {self.firm_name}"


class GoodFaithEffort(_BidRecord):
    """7.4h good-faith-effort record for a goal whose commitments fall short."""

    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="+")
    goal = models.ForeignKey(ParticipationGoal, on_delete=models.PROTECT, related_name="efforts")
    description = models.TextField()
    evidence = models.ForeignKey("core.BidFile", on_delete=models.PROTECT, related_name="+")

    class Meta:
        db_table = "good_faith_effort"
        constraints = [
            models.CheckConstraint(condition=~Q(description=""), name="gfe_description_filled"),
        ]

    def __str__(self) -> str:
        return f"bid {self.bid_id} good-faith effort {self.record_id}"


class TaxTreatment(_BidRecord):
    """7.4h tax_treatment pricing input (4D.4 B), one per bid version. Exempt with
    certificate needs the certificate file; an exemption is never assumed (9.3)."""

    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="+")
    version = models.OneToOneField(BidVersion, on_delete=models.PROTECT, related_name="+")
    treatment = models.TextField()
    certificate = models.ForeignKey(
        "core.BidFile", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    source_ref = models.TextField(blank=True, default="")

    class Meta:
        db_table = "tax_treatment"
        constraints = [
            models.CheckConstraint(
                condition=Q(treatment__in=TAX_TREATMENTS), name="tax_treatment_value"
            ),
            models.CheckConstraint(
                condition=~Q(treatment="Exempt with certificate") | Q(certificate__isnull=False),
                name="tax_exempt_has_certificate",
            ),
        ]

    def __str__(self) -> str:
        return f"bid {self.bid_id} tax treatment {self.treatment}"


# ---- 7.4e bid records and 7.4 price-cut requests (block B60a) ----


class SnapshotFrozen(ValueError):
    """A submission snapshot is never changed or deleted (7.4e, AT-R1)."""


class SubmissionSnapshot(Stamped):
    """7.4e submission_snapshot: the exact submitted package of one version (one per prime,
    C-7). Immutable: no UPDATE or DELETE (database triggers, migration 0028); exempt from
    purge (11.6). manifest_sha256 is the package file's stored sha256 (B13a).
    """

    snapshot_id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="+")
    version = models.ForeignKey(BidVersion, on_delete=models.PROTECT, related_name="+")
    bid_prime = models.ForeignKey(
        BidPrime, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    package_zip_attachment_id = models.TextField()
    manifest_sha256 = models.TextField()
    receipt_attachment_id = models.TextField(blank=True, default="")
    submitted_at = models.DateTimeField(null=True, blank=True)
    frozen_at = models.DateTimeField(default=timezone.now)

    class Meta:
        db_table = "submission_snapshot"
        constraints = [
            models.UniqueConstraint(fields=["version"], name="submission_snapshot_one"),
            models.CheckConstraint(
                condition=~Q(package_zip_attachment_id="") & ~Q(manifest_sha256=""),
                name="submission_snapshot_filled",
            ),
        ]

    def __str__(self) -> str:
        return f"snapshot of bid {self.bid_id} version {self.version_id}"

    def save(self, *args: Any, **kwargs: Any) -> None:
        if not self._state.adding:
            raise SnapshotFrozen("a submission snapshot is never changed (7.4e)")
        super().save(*args, **kwargs)

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


REVIEW_RESULTS = ("Accepted", "ReturnToSteps4to6")


class ReviewRecord(Stamped):
    """7.4e review_record (Product 2 step 7). reviewer holds the person ID. A trigger
    (migration 0028) refuses a reviewer who prepared a T5 line of the bid (AT-R2).

    TODO(design): 7.4e "the preparer of any item the review covers": estimate_line has no
    version column and no preparer column; the preparer is whoever created or last
    updated a T5 line of the bid.
    """

    review_id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="+")
    version = models.ForeignKey(BidVersion, on_delete=models.PROTECT, related_name="+")
    reviewer = models.TextField()
    scope_checked = models.TextField()
    findings = models.TextField(blank=True, default="")
    result = models.TextField(choices=[(r, r) for r in REVIEW_RESULTS])
    review_date = models.DateField()

    class Meta:
        db_table = "review_record"
        constraints = [
            models.CheckConstraint(
                condition=~Q(reviewer="") & ~Q(scope_checked=""), name="review_record_filled"
            ),
            models.CheckConstraint(
                condition=Q(result__in=REVIEW_RESULTS), name="review_record_result_valid"
            ),
        ]

    def __str__(self) -> str:
        return f"review {self.review_id} of bid {self.bid_id}"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


PRICE_CUT_DECISIONS = ("Accepted", "Rejected", "Countered", "Pending")


class PriceCutRequest(Stamped):
    """7.4 price_cut_request (C-7): a prime's post-bid request to cut the price. A decision
    other than Pending needs the Pricing Approver's record (bid_approval, AT-V1).

    TODO(design): decision_approval_id "REFERENCES approval_record": no core approval_record
    table yet; it references the bid-level bid_approval row (as B25b).
    """

    request_id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    bid_prime = models.ForeignKey(BidPrime, on_delete=models.PROTECT, related_name="+")
    version = models.ForeignKey(
        BidVersion, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    received_at = models.DateTimeField(null=True, blank=True)
    request = models.TextField()
    decision = models.TextField(default="Pending")
    basis = models.TextField(blank=True, default="")
    decision_approval = models.ForeignKey(
        BidApproval,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        db_column="decision_approval_id",
        related_name="+",
    )
    scope_change_attachment_id = models.TextField(blank=True, default="")

    class Meta:
        db_table = "price_cut_request"
        constraints = [
            models.CheckConstraint(condition=~Q(request=""), name="price_cut_request_filled"),
            models.CheckConstraint(
                condition=Q(decision__in=PRICE_CUT_DECISIONS), name="price_cut_decision_valid"
            ),
            models.CheckConstraint(
                condition=Q(decision="Pending") | Q(decision_approval__isnull=False),
                name="price_cut_decision_approved",
            ),
        ]

    def __str__(self) -> str:
        return f"price-cut request {self.request_id} ({self.decision})"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_prime.bid_id)


class Activity(Stamped):
    """7.4e activity (Estimating §3.6 activity schedule), key (bid, version, activity_id).

    duration (7.4e duration_days) = quantity ÷ (prod_rate × crew_size × hours_per_day),
    worked out by app.estimating.schedule, never typed; an Unknown input gives Unknown.
    driving_item → core.Item on (bid, driving_item_id) (6.2).
    TODO(design): 7.4e gives crew_size, hours_per_day and start_offset_days no marker
    column; they are Tracked like every quantity and duration (5.1), blank = Unknown.
    """

    pk = models.CompositePrimaryKey("bid", "version", "activity_id")
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="+")
    version = models.ForeignKey(BidVersion, on_delete=models.PROTECT, related_name="+")
    activity_id = models.TextField()
    description = models.TextField(blank=True, default="")
    work_package = models.TextField(blank=True, default="")
    driving_item_id = models.TextField(null=True, blank=True)  # noqa: DJ001 (7.4e FK item)
    driving_item = models.ForeignObject(
        "core.Item",
        on_delete=models.PROTECT,
        null=True,
        related_name="+",
        from_fields=("bid", "driving_item_id"),
        to_fields=("bid", "item_id"),
    )
    quantity = TrackedField()
    crew_size = TrackedField()
    prod_rate = TrackedField()  # units per labor-hour (C-8)
    hours_per_day = TrackedField()
    duration = TrackedField()  # days
    predecessors = models.TextField(blank=True, default="")
    access_window = models.TextField(blank=True, default="")
    start_offset = TrackedField()  # days

    class Meta:
        db_table = "activity"
        constraints = [
            models.CheckConstraint(condition=~Q(activity_id=""), name="activity_id_filled"),
            models.CheckConstraint(condition=~Q(activity_id="TOTAL"), name="activity_id_not_total"),
        ]

    def __str__(self) -> str:
        return f"bid {self.bid_id} activity {self.activity_id}"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


class BidCompetitor(Stamped):
    """A competitor name for the 5.6 leveling-note flag (extension).

    TODO(design): 5.6 names no source for "competitor names"; the bid team lists them per
    bid here.
    """

    pk = models.CompositePrimaryKey("bid", "name")
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="+")
    name = models.TextField()

    class Meta:
        db_table = "bid_competitor"
        constraints = [
            models.CheckConstraint(condition=~Q(name=""), name="bid_competitor_filled"),
        ]

    def __str__(self) -> str:
        return f"bid {self.bid_id} competitor {self.name}"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


class QuoteConflict(Stamped):
    """5.6: a T7 quote tagged "possible conflict / improperly received" (extension, B60b).

    While a row has no clearance the quote is out of pricing (app.estimating.ethics); the
    Ethics Reviewer clears it with a reason. Rows are kept: a later tag is a new row.
    level → quote_level on (bid, level_id) (composite FK, migration 0029).
    """

    conflict_id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="+")
    level_id = models.TextField()
    level = models.ForeignObject(
        QuoteLevel,
        on_delete=models.PROTECT,
        related_name="conflicts",
        from_fields=("bid", "level_id"),
        to_fields=("bid", "level_id"),
    )
    reason = models.TextField()
    cleared_by = models.ForeignKey(
        "core.User", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    cleared_at = models.DateTimeField(null=True, blank=True)
    clear_reason = models.TextField(blank=True, default="")

    class Meta:
        db_table = "quote_conflict"
        constraints = [
            models.CheckConstraint(condition=~Q(reason=""), name="quote_conflict_reason"),
            models.CheckConstraint(
                condition=Q(cleared_by__isnull=True, cleared_at__isnull=True, clear_reason="")
                | (Q(cleared_by__isnull=False, cleared_at__isnull=False) & ~Q(clear_reason="")),
                name="quote_conflict_cleared",
            ),
        ]

    def __str__(self) -> str:
        return f"bid {self.bid_id} quote {self.level_id} conflict"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


# 7.3a.6 qualifications-only bids (B61a) --------------------------------------------------
CLAIM_TYPES = (
    "PastPerformance",
    "Capability",
    "Experience",
    "Personnel",
    "Certification",
    "TechnicalApproach",
    "Other",
)


class EvaluationFactor(Stamped):
    """7.3a.6 evaluation_factor (Estimating §3.8), key (bid, version, factor_id).
    source_req_id names the T1 row the factor comes from (text, as 7.3a.6)."""

    pk = models.CompositePrimaryKey("bid", "version", "factor_id")
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="+")
    version = models.ForeignKey(BidVersion, on_delete=models.PROTECT, related_name="+")
    factor_id = models.TextField()
    factor = models.TextField()
    source_req_id = models.TextField(blank=True, default="")
    weight_or_order = models.TextField(blank=True, default="")

    class Meta:
        db_table = "evaluation_factor"
        constraints = [
            models.CheckConstraint(
                condition=~Q(factor_id="") & ~Q(factor=""), name="evaluation_factor_filled"
            ),
        ]

    def __str__(self) -> str:
        return f"bid {self.bid_id} factor {self.factor_id}"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


class QualificationClaim(Stamped):
    """7.3a.6 qualification_claim, key (bid, version, claim_id). factor → evaluation_factor
    on (bid, version, factor_id) (composite FK, migration 0030). evidence_attachment_id
    holds a BidFile ID; marker is "Not verified" until evidence is attached and reviewed.
    project_ref names a real project record, never an invented one (Estimating §4)."""

    pk = models.CompositePrimaryKey("bid", "version", "claim_id")
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="+")
    version = models.ForeignKey(BidVersion, on_delete=models.PROTECT, related_name="+")
    claim_id = models.TextField()
    factor_id = models.TextField()
    factor = models.ForeignObject(
        EvaluationFactor,
        on_delete=models.PROTECT,
        related_name="claims",
        from_fields=("bid", "version", "factor_id"),
        to_fields=("bid", "version", "factor_id"),
    )
    claim = models.TextField()
    claim_type = models.TextField(choices=[(c, c) for c in CLAIM_TYPES])
    evidence_attachment_id = models.TextField(blank=True, default="")
    evidence_source = models.TextField(blank=True, default="")
    project_ref = models.TextField(blank=True, default="")
    pkg_item_id = models.TextField(blank=True, default="")
    reviewed_by = models.ForeignKey(
        "core.User", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)
    marker = models.TextField(blank=True, default=Marker.NOT_VERIFIED.value)

    class Meta:
        db_table = "qualification_claim"
        constraints = [
            models.CheckConstraint(
                condition=~Q(claim_id="") & ~Q(claim=""), name="qualification_claim_filled"
            ),
            models.CheckConstraint(
                condition=Q(claim_type__in=CLAIM_TYPES), name="qualification_claim_type"
            ),
            models.CheckConstraint(
                condition=Q(marker__in=["", Marker.NOT_VERIFIED.value]),
                name="qualification_claim_marker",
            ),
            models.CheckConstraint(
                condition=Q(reviewed_by__isnull=True, reviewed_at__isnull=True)
                | Q(reviewed_by__isnull=False, reviewed_at__isnull=False),
                name="qualification_claim_reviewed",
            ),
        ]

    def __str__(self) -> str:
        return f"bid {self.bid_id} claim {self.claim_id}"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


NOTICE_POINTS = ("lead_days", "24 hours", "1 hour", "not verified")  # 11.6 (B62b)


class DeadlineNotice(models.Model):
    """11.6 "Deadline notifications" (block B62b): one in-app notice to one person for one
    point before one T3 deadline. The key includes the due time, so a moved deadline
    notifies again and a rerun of the command never sends twice. Never deleted.

    point: lead_days / 24 hours / 1 hour before the due time, or "not verified" (the
    Contracts Lead's notice for a lead time that is Not verified). Made by the worker's
    command, not a person, so it has no created_by (change_log person "", source system).
    """

    notice_id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="+")
    event_id = models.TextField()
    point = models.TextField()
    recipient = models.ForeignKey("core.User", on_delete=models.PROTECT, related_name="+")
    due_at = models.DateTimeField()
    due_tz = models.TextField()
    not_verified = models.BooleanField()
    text = models.TextField()
    created_at = models.DateTimeField(default=timezone.now)
    email = models.TextField(default="")  # "sent", "No email", "no address", "failed: ..."
    read_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "deadline_notice"
        constraints = [
            models.CheckConstraint(
                condition=Q(point__in=NOTICE_POINTS), name="deadline_notice_point"
            ),
            models.CheckConstraint(
                condition=~Q(event_id="") & ~Q(due_tz="") & ~Q(text=""),
                name="deadline_notice_filled",
            ),
            models.UniqueConstraint(
                fields=["bid", "event_id", "point", "recipient", "due_at"],
                name="deadline_notice_once",
            ),
        ]
        indexes = [models.Index(fields=["recipient", "read_at"], name="deadline_notice_user_idx")]

    def __str__(self) -> str:
        return f"bid {self.bid_id} event {self.event_id} notice {self.point}"

    def delete(self, *args: object, **kwargs: object) -> NoReturn:
        raise BidDeleteRefused("bid records are never deleted")

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


REPORT_FORMATS = ("xlsx", "pdf", "zip")  # zip: B63d1 B8 bid record pack
SCHEDULE_FORMATS = ("xlsx", "pdf", "both")
SCHEDULE_FREQUENCIES = ("daily", "weekly", "monthly")


class ReportSchedule(models.Model):
    """7.9b report_schedule (block B62d): owner, report, filters, format, frequency, time,
    time zone, recipients, active, last run. created_at anchors the weekly weekday and the
    monthly day (TODO(design): 7.9b names no day for weekly or monthly). Never deleted: a
    schedule is turned off instead.
    """

    schedule_id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    owner = models.ForeignKey("core.User", on_delete=models.PROTECT, related_name="+")
    report = models.TextField()
    filters = models.JSONField(default=dict)
    format = models.TextField()
    frequency = models.TextField()
    time = models.TimeField()
    time_zone = models.TextField()
    recipients = models.ManyToManyField(
        "core.User", related_name="+", db_table="report_schedule_recipient"
    )
    active = models.BooleanField(default=False)
    last_run = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        db_table = "report_schedule"
        constraints = [
            models.CheckConstraint(
                condition=Q(format__in=SCHEDULE_FORMATS), name="report_schedule_format"
            ),
            models.CheckConstraint(
                condition=Q(frequency__in=SCHEDULE_FREQUENCIES), name="report_schedule_frequency"
            ),
            models.CheckConstraint(
                condition=~Q(report="") & ~Q(time_zone=""), name="report_schedule_filled"
            ),
        ]

    def __str__(self) -> str:
        return f"report {self.report} schedule {self.schedule_id}"

    def delete(self, *args: object, **kwargs: object) -> NoReturn:
        raise BidDeleteRefused("report schedules are never deleted; turn them off")


class ReportRun(models.Model):
    """7.9b report_run (block B62c): one row per report run (report, user or schedule,
    filters, time, file hash). Reports only read data; a run never changes a record.
    TODO(design): the schedule link (7.9b "user or schedule") is added with report_schedule
    in B62d; format is kept so each file's hash can be matched to the file. Never deleted.
    """

    run_id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    report = models.TextField()  # "A1", "A3", ...
    format = models.TextField()
    filters = models.JSONField(default=dict)
    user = models.ForeignKey(
        "core.User", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    at = models.DateTimeField(default=timezone.now)
    file_sha256 = models.TextField()
    # B62d: the schedule that made this copy (user = the recipient), and the email result.
    schedule = models.ForeignKey(
        "ReportSchedule", on_delete=models.PROTECT, null=True, blank=True, related_name="runs"
    )
    email = models.TextField(blank=True, default="")

    class Meta:
        db_table = "report_run"
        constraints = [
            models.CheckConstraint(
                condition=Q(format__in=REPORT_FORMATS), name="report_run_format"
            ),
            models.CheckConstraint(
                condition=~Q(report="") & ~Q(file_sha256=""), name="report_run_filled"
            ),
        ]

    def __str__(self) -> str:
        return f"report {self.report} run {self.run_id}"

    def delete(self, *args: object, **kwargs: object) -> NoReturn:
        raise BidDeleteRefused("report runs are never deleted")


# ---- Step 10 closeout (block B63a; design 4D.4 F, 7.4e, 4D.6, 4D.5 G-8) ----

CLOSEOUT_RESULTS = ("AWARDED", "NOT AWARDED", "WITHDRAWN")  # 7.4e closeout_record.result
DEADLINE_KINDS = ("Protest", "MistakeClaim", "Withdrawal", "Validity")  # 4D.6


class CloseoutRecord(Stamped):
    """7.4e closeout_record: the bid's step 10 result and debrief (one per bid)."""

    bid = models.OneToOneField(Bid, on_delete=models.PROTECT, primary_key=True, related_name="+")
    result = models.TextField()
    result_doc_id = models.TextField(blank=True, default="")
    debrief_offered = models.BooleanField(null=True, blank=True)
    debrief_requested = models.BooleanField(null=True, blank=True)
    debrief_held_date = models.DateField(null=True, blank=True)
    debrief_notes = models.TextField(blank=True, default="")

    class Meta:
        db_table = "closeout_record"
        constraints = [
            models.CheckConstraint(
                condition=Q(result__in=CLOSEOUT_RESULTS), name="closeout_record_result"
            ),
        ]

    def __str__(self) -> str:
        return f"bid {self.bid_id} closeout {self.result}"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


class Lesson(Stamped):
    """7.4e lesson: a lesson learned with its owner (4D.4 F "owner required per lesson")."""

    pk = models.CompositePrimaryKey("bid", "lesson_id")
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="+")
    lesson_id = models.TextField()
    lesson = models.TextField()
    owner = models.ForeignKey("core.User", on_delete=models.PROTECT, related_name="+")
    action = models.TextField(blank=True, default="")
    status = models.TextField(blank=True, default="")

    class Meta:
        db_table = "lesson"
        constraints = [
            models.CheckConstraint(
                condition=~Q(lesson_id="") & ~Q(lesson=""), name="lesson_filled"
            ),
        ]

    def __str__(self) -> str:
        return f"bid {self.bid_id} lesson {self.lesson_id}"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


class CloseoutDeadline(Stamped):
    """4D.6 closeout_deadline: a protest, mistake-claim, withdrawal or validity deadline.
    due is Unknown (due_m) when not given; the day count is Not verified unless a verified
    DayCount regulatory_check is linked (4D.4 F, G-8)."""

    deadline_id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="+")
    kind = models.TextField()
    due = models.DateTimeField(null=True, blank=True)
    due_m = models.TextField(blank=True, default="")
    regulatory_check = models.ForeignKey(
        RegulatoryCheck, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    owner = models.ForeignKey(
        "core.User", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )

    class Meta:
        db_table = "closeout_deadline"
        constraints = [
            models.CheckConstraint(
                condition=Q(kind__in=DEADLINE_KINDS), name="closeout_deadline_kind"
            ),
            models.CheckConstraint(
                condition=(Q(due__isnull=False) & Q(due_m=""))
                | (Q(due__isnull=True) & Q(due_m=Marker.UNKNOWN.value)),
                name="closeout_deadline_due_marker",
            ),
        ]

    def __str__(self) -> str:
        return f"bid {self.bid_id} {self.kind} deadline"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


class ValidityExtension(Stamped):
    """4D.4 F validity_extension request: requested date, new expiry, approver and whether
    bid security and quote validity are aligned (Y/N).
    TODO(design): 4D.4 F "Approver = authorized designation" names no designation: the
    bid's Authorized Official (as for WITHDRAWN, 5.3)."""

    extension_id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="+")
    requested_date = models.DateField()
    new_expiry = models.DateField()
    approver = models.ForeignKey("core.User", on_delete=models.PROTECT, related_name="+")
    approved_at = models.DateTimeField(default=timezone.now)
    aligned = models.BooleanField()

    class Meta:
        db_table = "validity_extension"

    def __str__(self) -> str:
        return f"bid {self.bid_id} validity extension to {self.new_expiry}"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


# ---- B63b1: 7.9 outputs, one record per generated file and bid version ---------------
OUTPUT_KINDS = (
    "estimate-boe",
    "compliance-xref",
    "release-record",
    "price-schedule",  # B141 (BS-038): the priced bid schedule from T10
    "proposal-letter",  # B153 (BS-082): the LT06 proposal letter
    "rfi-letter",  # B157 (BS-087): LT02 for one RFI
    "change-request",  # B157 (BS-087): LT13 for one contract change
    "pay-application",  # B158 (BS-088)
    # B63b2: per prime, then the JV and GMP records
    "scope-letter",
    "flowdown-review",
    "price-cut-record",
    "jv-split",
    "gmp-breakdown",
)


class BidOutput(Stamped):
    """One 7.9 output generated for one bid version (AT-E22), stored as a bid file (4C).
    created_by / created_at are the person and time that generated it. Never deleted; a
    second output of the same kind and version is a new file revision and a new row.
    TODO(design): 7.4e has no output table; this is an extension (B63b1).
    """

    output_id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="+")
    version = models.ForeignKey(BidVersion, on_delete=models.PROTECT, related_name="+")
    kind = models.TextField()
    file = models.ForeignKey(
        "core.BidFile", on_delete=models.PROTECT, db_column="file_id", related_name="+"
    )
    sha256 = models.CharField(max_length=64)

    class Meta:
        db_table = "bid_output"
        constraints = [
            models.CheckConstraint(condition=Q(kind__in=OUTPUT_KINDS), name="bid_output_kind"),
        ]

    def __str__(self) -> str:
        return f"bid {self.bid_id} {self.kind} output"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


class BidResultCompetitor(Stamped):
    """7.9b bid_result_competitor: a competitor result taken from a public award document
    (a public bid tabulation or award notice) attached to the bid's result record (A2,
    AT-RP7). Never deleted. rank None = Unknown; price is Tracked (Unknown kept)."""

    competitor_id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="+")
    document = models.ForeignKey(
        "core.BidFile", on_delete=models.PROTECT, db_column="document_id", related_name="+"
    )
    name = models.TextField()
    price = TrackedField()
    rank = models.PositiveIntegerField(null=True, blank=True)

    class Meta:
        db_table = "bid_result_competitor"
        constraints = [
            models.CheckConstraint(condition=~Q(name=""), name="bid_result_competitor_name"),
            models.CheckConstraint(
                condition=Q(rank__isnull=True) | Q(rank__gte=1), name="bid_result_competitor_rank"
            ),
        ]

    def __str__(self) -> str:
        return f"bid {self.bid_id} competitor result {self.name}"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


# 7.3c copy groups, in the order 7.3c lists them (block B84a).
COPY_GROUPS = ("basics", "team", "scope", "estimate", "wording", "risk")


class BidCopy(Stamped):
    """7.3c "The copy is logged on both bids ("copied to" / "copied from"), with who
    copied it and which groups": one row per new bid started from a past bid version.
    created_by / created_at are who copied it and the copy date. Never deleted.
    TODO(design): 7.3c names no table; this is an extension (B84a). One row serves both
    bids (source_bid "copied to", new_bid "copied from"); its change-log entry carries the
    new bid, so the past bid is not changed in any way (no write, no revision bump).
    """

    copy_id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    source_bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="copied_to")
    source_version = models.ForeignKey(BidVersion, on_delete=models.PROTECT, related_name="+")
    new_bid = models.OneToOneField(Bid, on_delete=models.PROTECT, related_name="copied_from")
    groups = models.JSONField()  # the COPY_GROUPS ticked, in COPY_GROUPS order

    class Meta:
        db_table = "bid_copy"
        constraints = [
            models.CheckConstraint(
                condition=~Q(source_bid=F("new_bid")), name="bid_copy_not_itself"
            ),
        ]

    def __str__(self) -> str:
        return f"bid {self.new_bid_id} copied from bid {self.source_bid_id}"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.new_bid_id)


COPIED_PROVENANCE = "CopiedFromBid"  # 4D.2 item 4 provenance


class CopiedRow(Stamped):
    """7.3c / 4D.2: one row copied from a past bid into a new bid (B84b). It holds the
    provenance CopiedFromBid with the source bid, version and copy date (created_at), and
    7.3c "the copied line keeps a reference to the source line for history" (source_key).
    The copied row is Not verified until a person confirms it (confirmed_by / confirmed_at
    empty; the confirm action is B84c's). Never deleted.

    TODO(design): 7.3c names no table and only bid_capture_value has a provenance column;
    this side table is an extension. table "item" maps a source Item ID to the new one;
    table "distribution" (row_key = the package) keeps the 7.3c distribution list in
    detail (vendor, contact, method, outreach category): no sub_invitation row is made,
    since nobody has invited anyone on the new bid (sub_invitation.invited_on).
    """

    row_id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="copied_rows")
    group = models.TextField()
    table = models.TextField()
    row_key = models.TextField()
    source_bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="+")
    source_version = models.ForeignKey(BidVersion, on_delete=models.PROTECT, related_name="+")
    source_key = models.TextField(blank=True, default="")
    provenance = models.TextField(default=COPIED_PROVENANCE)
    detail = models.JSONField(default=dict, blank=True)
    confirmed_by = models.ForeignKey(
        "core.User", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    confirmed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "copied_row"
        constraints = [
            models.CheckConstraint(condition=Q(group__in=COPY_GROUPS), name="copied_row_group"),
            models.CheckConstraint(
                condition=Q(provenance=COPIED_PROVENANCE), name="copied_row_provenance"
            ),
            models.CheckConstraint(
                condition=~Q(source_bid=F("bid")), name="copied_row_not_its_own_source"
            ),
            models.CheckConstraint(
                condition=Q(confirmed_by__isnull=True, confirmed_at__isnull=True)
                | Q(confirmed_by__isnull=False, confirmed_at__isnull=False),
                name="copied_row_confirmed",
            ),
        ]
        indexes = [models.Index(fields=["bid", "table", "row_key"], name="copied_row_key_idx")]

    def __str__(self) -> str:
        return f"bid {self.bid_id} {self.table} {self.row_key} copied from {self.source_key}"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


# ---- 7.12 award and contract setup (block B49a) ----


class AwardArea(models.TextChoices):
    """7.12 bid-to-award comparison: what a difference is about (the 7.12 list)."""

    PRICE = "Price"
    QUANTITY = "Quantity by bid line"
    SCOPE = "Scope"
    OPTIONS = "Options exercised"
    PERIOD = "Period of performance"
    TERMS = "Key terms"
    CHANGE = "Change made at award"


class AwardObligationKind(models.TextChoices):
    """7.12 post-award bonds and insurance."""

    PERFORMANCE_BOND = "Performance bond"
    PAYMENT_BOND = "Payment bond"
    INSURANCE_CERTIFICATE = "Insurance certificate"
    INSURANCE_ENDORSEMENT = "Insurance endorsement"


def _both_or_neither(by: str, at: str, name: str) -> models.CheckConstraint:
    return models.CheckConstraint(
        condition=Q(**{f"{by}__isnull": True, f"{at}__isnull": True})
        | Q(**{f"{by}__isnull": False, f"{at}__isnull": False}),
        name=name,
    )


class AwardSetup(Stamped):
    """7.12 award-setup record: one per awarded bid, opened when a version moves to AWARDED.
    Purchasing's Initial Build waits until it is accepted (G-14). award_doc_id is the T2
    Document ID of the award, contract or notice; version is the version the award names.
    Contract number and type "" = Unknown. The Contracts Lead accepts the contract terms
    and the Bid Manager accepts the setup (terms first). Never deleted."""

    bid = models.OneToOneField(Bid, on_delete=models.PROTECT, primary_key=True, related_name="+")
    version = models.ForeignKey(BidVersion, on_delete=models.PROTECT, related_name="+")
    award_doc_id = models.TextField(blank=True, default="")
    contract_number = models.TextField(blank=True, default="")
    contract_type = models.TextField(blank=True, default="")
    notice_to_proceed = TrackedDateField()
    contract_start = TrackedDateField()
    contract_completion = TrackedDateField()
    ld_rate = TrackedField()  # liquidated damages, as the contract states it
    ld_rate_basis = models.TextField(blank=True, default="")  # e.g. "per calendar day"
    terms_accepted_by = models.ForeignKey(
        "core.User", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    terms_accepted_at = models.DateTimeField(null=True, blank=True)
    accepted_by = models.ForeignKey(
        "core.User", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    accepted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "award_setup"
        constraints = [
            _both_or_neither("terms_accepted_by", "terms_accepted_at", "award_setup_terms_pair"),
            _both_or_neither("accepted_by", "accepted_at", "award_setup_accepted_pair"),
            models.CheckConstraint(
                condition=Q(accepted_at__isnull=True)
                | (Q(terms_accepted_at__isnull=False) & ~Q(award_doc_id="")),
                name="award_setup_accepted_needs_terms_and_document",
            ),
        ]

    def __str__(self) -> str:
        return f"bid {self.bid_id} award setup"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


class AwardDifference(Stamped):
    """7.12 one difference between the award and the submitted version, with its owner.
    Approved by the Bid Manager, and also by the Pricing Approver when the price differs.
    source: "Manual", or "EST-16" for a row the Bid Manager accepted from the AI comparison
    (B49b). citations: the accepted row's citations (document ID, revision, page, record);
    [] for a manual difference."""

    pk = models.CompositePrimaryKey("bid", "diff_no")
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="+")
    diff_no = models.PositiveIntegerField()
    area = models.TextField(choices=AwardArea.choices)
    bid_line = models.TextField(blank=True, default="")
    submitted = models.TextField()
    awarded = models.TextField()
    price_differs = models.BooleanField()
    owner = models.ForeignKey("core.User", on_delete=models.PROTECT, related_name="+")
    source = models.TextField(default="Manual")
    citations = models.JSONField(default=list, blank=True)
    manager_approved_by = models.ForeignKey(
        "core.User", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    manager_approved_at = models.DateTimeField(null=True, blank=True)
    pricing_approved_by = models.ForeignKey(
        "core.User", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    pricing_approved_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "award_difference"
        constraints = [
            models.CheckConstraint(
                condition=Q(area__in=AwardArea.values), name="award_difference_area"
            ),
            models.CheckConstraint(
                condition=~Q(submitted="") & ~Q(awarded=""), name="award_difference_filled"
            ),
            _both_or_neither(
                "manager_approved_by", "manager_approved_at", "award_difference_manager_pair"
            ),
            _both_or_neither(
                "pricing_approved_by", "pricing_approved_at", "award_difference_pricing_pair"
            ),
        ]

    def __str__(self) -> str:
        return f"bid {self.bid_id} award difference {self.diff_no}"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


class AwardObligation(Stamped):
    """7.12 a post-award bond or insurance item: its form, the due date cited from the
    contract (Not verified until cited) and its evidence file. Never deleted."""

    obligation_id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="+")
    kind = models.TextField(choices=AwardObligationKind.choices)
    form = models.TextField(blank=True, default="")  # "" = Unknown
    due = TrackedDateField()
    evidence = models.ForeignKey(
        "core.BidFile", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )

    class Meta:
        db_table = "award_obligation"
        constraints = [
            models.CheckConstraint(
                condition=Q(kind__in=AwardObligationKind.values), name="award_obligation_kind"
            ),
        ]

    def __str__(self) -> str:
        return f"bid {self.bid_id} {self.kind}"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


class HistoricalCostKind(models.TextChoices):
    """7.4e historical_cost.source_kind."""

    BID_ESTIMATE = "BidEstimate"
    JOB_ACTUAL = "JobActual"
    AWARD_TABULATION = "AwardTabulation"
    LAWFUL_COMPETITOR_PRICING = "LawfulCompetitorPricing"


class HistoricalCost(Stamped):
    """7.4e historical_cost (block B53c): one cost-history record. Archiving a bid copies its
    T5 estimate lines here as BidEstimate (app.estimating.costhistory); job actuals are
    imported later. unit_cost is Tracked (Unknown kept). Never deleted."""

    historical_cost_id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    source_bid = models.ForeignKey(
        Bid, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    source_kind = models.TextField(choices=HistoricalCostKind.choices)
    business_unit = models.TextField(blank=True, default="")
    cost_code = models.TextField(blank=True, default="")
    description = models.TextField(blank=True, default="")
    unit = models.TextField(blank=True, default="")
    unit_cost = TrackedField()
    location = models.TextField(blank=True, default="")
    as_of = models.DateField()
    lawful_source_note = models.TextField(null=True, blank=True)  # noqa: DJ001 (7.4e DDL)

    class Meta:
        db_table = "historical_cost"
        constraints = [
            models.CheckConstraint(
                condition=Q(source_kind__in=sorted(HistoricalCostKind.values)),
                name="historical_cost_source_kind",
            ),
            models.CheckConstraint(
                condition=~Q(source_kind=HistoricalCostKind.LAWFUL_COMPETITOR_PRICING)
                | Q(lawful_source_note__isnull=False),
                name="historical_cost_lawful_source_note",
            ),
        ]

    def __str__(self) -> str:
        return f"historical cost {self.source_kind} {self.cost_code} {self.as_of}"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.source_bid_id or "")


class PartnerRole(models.TextChoices):
    """7.14 teaming_agreement partner role ("per partner (prime, subcontractor or supplier)")."""

    PRIME = "Prime"
    SUBCONTRACTOR = "Subcontractor"
    SUPPLIER = "Supplier"


class AgreementType(models.TextChoices):
    """7.14 teaming_agreement type."""

    TEAMING = "Teaming agreement"
    NDA = "NDA"
    PROPRIETARY = "Proprietary-information agreement"
    EXCLUSIVITY = "Exclusivity letter"


class Exclusivity(models.TextChoices):
    """7.14 "exclusivity and its scope": Yes, No or Unknown (never assumed)."""

    YES = "Yes"
    NO = "No"
    UNKNOWN = "Unknown"


class TeamingAgreement(_BidRecord):
    """7.14 teaming_agreement (block B70b): one agreement with a partner of the bid, with its
    type, exclusivity and scope, workshare (Tracked fraction 0–1, Unknown kept), effective and
    expiry dates, signatory and evidence file (a file of this bid). Links to bid_prime, a JV
    partner and a Vendors row of the same bid (checked in app.estimating.teaming). Never
    deleted.

    TODO(design): 7.14 gives no keys for the links: jv_partner (key bid + partner) and the
    Purchasing vendor (key bid + vendor_id) are kept as the partner name and the vendor ID,
    checked against the same bid when recorded; Vendors is read only here (B43)."""

    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="teaming_agreements")
    partner_name = models.TextField()
    partner_role = models.TextField(choices=PartnerRole.choices)
    agreement_type = models.TextField(choices=AgreementType.choices)
    exclusive = models.TextField(choices=Exclusivity.choices, default=Exclusivity.UNKNOWN)
    exclusivity_scope = models.TextField(blank=True, default="")
    workshare = TrackedField()
    effective = TrackedDateField()
    expiry = TrackedDateField()
    signatory = models.TextField(blank=True, default="")
    evidence = models.ForeignKey(
        "core.BidFile", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    bid_prime = models.ForeignKey(
        BidPrime, on_delete=models.PROTECT, null=True, blank=True, related_name="agreements"
    )
    jv_partner = models.TextField(blank=True, default="")
    vendor_id = models.TextField(blank=True, default="")

    class Meta:
        db_table = "teaming_agreement"
        constraints = [
            models.CheckConstraint(condition=~Q(partner_name=""), name="teaming_partner_filled"),
            models.CheckConstraint(
                condition=Q(partner_role__in=sorted(PartnerRole.values)), name="teaming_role"
            ),
            models.CheckConstraint(
                condition=Q(agreement_type__in=sorted(AgreementType.values)), name="teaming_type"
            ),
            models.CheckConstraint(
                condition=Q(exclusive__in=sorted(Exclusivity.values)), name="teaming_exclusive"
            ),
            models.CheckConstraint(
                condition=Q(workshare_value__isnull=True)
                | (Q(workshare_value__gte=0) & Q(workshare_value__lte=1)),
                name="teaming_workshare_range",
            ),
        ]

    def __str__(self) -> str:
        return f"bid {self.bid_id} {self.agreement_type} with {self.partner_name}"


class BacklogEntry(Stamped):
    """7.9b backlog_entry (block B70c): the backlog figure a Bid Manager enters for A4, with
    its as-of date (amount, as-of date, entered by = created_by). The newest as-of date is in
    effect. Never edited or deleted: a new figure is a new row."""

    entry_id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    amount = TrackedField()
    as_of = models.DateField()

    class Meta:
        db_table = "backlog_entry"
        constraints = [
            models.CheckConstraint(
                condition=Q(amount_value__isnull=True) | Q(amount_value__gte=0),
                name="backlog_amount_not_negative",
            ),
        ]

    def __str__(self) -> str:
        return f"backlog as of {self.as_of}"

    @property
    def audit_bid_ref(self) -> str:
        return ""


class CredentialKind(models.TextChoices):
    """7.9b company_credential kinds for the A5 records no 4D.3 setting holds. Licences, SAM.gov
    registration, size status and certifications stay in their 4D.3 company settings."""

    INSURANCE = "Insurance certificate"
    SURETY_LETTER = "Surety letter"
    QUALITY = "Quality certificate"
    VR = "VR certificate"
    OTHER = "Other"


class CompanyCredential(Stamped):
    """7.9b company_credential (block B70c): kind, holder, issuer, number, issue date, expiry or
    re-check date, Document ID, owner. Blank text, a null owner and an Unknown date are
    Unknown. Never edited or deleted: a renewal is a new row and the old one is marked
    superseded (superseded_by)."""

    credential_id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    kind = models.TextField(choices=CredentialKind.choices)
    holder = models.TextField(blank=True, default="")
    issuer = models.TextField(blank=True, default="")
    number = models.TextField(blank=True, default="")
    issued = TrackedDateField()
    expires = TrackedDateField()  # expiry or re-check date
    document_id = models.TextField(blank=True, default="")
    owner = models.ForeignKey(
        "core.User", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    superseded_by = models.ForeignKey(
        "self", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )

    class Meta:
        db_table = "company_credential"
        constraints = [
            models.CheckConstraint(
                condition=Q(kind__in=sorted(CredentialKind.values)), name="credential_kind"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.kind} {self.holder or 'holder Unknown'}"

    @property
    def audit_bid_ref(self) -> str:
        return ""


# ---- 7.4f limitations on subcontracting (block B71a) ----


class LosCategory(models.TextChoices):
    """7.4f los_category ("applied as the clause states")."""

    SERVICES = "Services"
    SUPPLIES = "Supplies"
    GENERAL_CONSTRUCTION = "General construction"
    SPECIAL_TRADE = "Construction by special trade contractors"
    MIXED = "Mixed"


class SimilarlySituated(models.TextChoices):
    """7.4f performer similarly_situated: Yes, No or Unknown (never assumed)."""

    YES = "Yes"
    NO = "No"
    UNKNOWN = "Unknown"


class LosRecord(Stamped):
    """7.4f: the bid's limitations-on-subcontracting record (block B71a): los_category, the T1
    row (req_id) that holds the clause, and the cap as a regulatory_check (verified_value =
    the cap as a fraction; Not verified until checked on the bid). One per bid; changes are
    logged by the audit trail.

    TODO(design): 7.4f names no table for los_category; kept beside the bid (one row)."""

    bid = models.OneToOneField(
        Bid, on_delete=models.PROTECT, primary_key=True, related_name="los_record"
    )
    los_category = models.TextField(choices=LosCategory.choices)
    req_id = models.TextField()  # the T1 compliance_req row naming the clause (same bid)
    cap_check = models.ForeignKey(RegulatoryCheck, on_delete=models.PROTECT, related_name="+")

    class Meta:
        db_table = "los_record"
        constraints = [
            models.CheckConstraint(
                condition=Q(los_category__in=sorted(LosCategory.values)), name="los_category"
            ),
            models.CheckConstraint(condition=~Q(req_id=""), name="los_req_filled"),
        ]

    def __str__(self) -> str:
        return f"bid {self.bid_id} LOS {self.los_category}"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


class LosPerformer(Stamped):
    """7.4f: a performer's similarly_situated status with its evidence (block B71a), key (bid,
    performer = the T7 bidder or teaming partner name). Yes and No need an evidence file of
    the bid.

    TODO(design): 7.4f reads the status "from the Vendors table", but Vendors rows exist only
    once Purchasing starts after award (B43); at bid time the status is kept here, by name."""

    pk = models.CompositePrimaryKey("bid", "performer")
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="los_performers")
    performer = models.TextField()
    similarly_situated = models.TextField(
        choices=SimilarlySituated.choices, default=SimilarlySituated.UNKNOWN
    )
    evidence = models.ForeignKey(
        "core.BidFile", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    basis = models.TextField(blank=True, default="")

    class Meta:
        db_table = "los_performer"
        constraints = [
            models.CheckConstraint(condition=~Q(performer=""), name="los_performer_filled"),
            models.CheckConstraint(
                condition=Q(similarly_situated__in=sorted(SimilarlySituated.values)),
                name="los_performer_status",
            ),
            models.CheckConstraint(
                condition=Q(similarly_situated="Unknown") | Q(evidence__isnull=False),
                name="los_performer_evidence",
            ),
        ]

    def __str__(self) -> str:
        return f"bid {self.bid_id} {self.performer}: similarly situated {self.similarly_situated}"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


class PastPerformance(Stamped):
    """7.14 past_performance (block B72a): a company record per contract with customer,
    contract number, value, period, scope, point of contact and the date the contact agreed to
    be named, any rating the customer issued with its evidence, and relevance tags. Ratings are
    entered from evidence, never estimated (CHECK). Never edited or deleted: a correction is a
    new row and the old one is marked superseded (superseded_by).

    TODO(design): 7.14 names no evidence store for a company record (no bid): rating_evidence is
    a document reference as text, like company_credential's Document ID (B70c)."""

    record_id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    customer = models.TextField()
    contract_number = models.TextField()
    value = TrackedField()
    period_start = TrackedDateField()
    period_end = TrackedDateField()
    scope = models.TextField(blank=True, default="")
    poc_name = models.TextField(blank=True, default="")
    poc_contact = models.TextField(blank=True, default="")
    poc_agreed = TrackedDateField()  # date the contact agreed to be named
    rating = models.TextField(blank=True, default="")
    rating_evidence = models.TextField(blank=True, default="")
    relevance_tags = models.JSONField(default=list)
    superseded_by = models.ForeignKey(
        "self", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )

    class Meta:
        db_table = "past_performance"
        constraints = [
            models.CheckConstraint(condition=~Q(customer=""), name="past_perf_customer"),
            models.CheckConstraint(condition=~Q(contract_number=""), name="past_perf_contract"),
            models.CheckConstraint(  # 7.14 "Ratings are entered from evidence"
                condition=Q(rating="") | ~Q(rating_evidence=""), name="past_perf_rating_evidence"
            ),
        ]

    def __str__(self) -> str:
        return f"past performance {self.customer} {self.contract_number}"

    @property
    def audit_bid_ref(self) -> str:
        return ""


class PastPerformanceCitation(Stamped):
    """7.14 "A bid links the records it cites; T11 can list them as a reference volume"
    (block B72a): the citation and the T11 package_item made for it on the version cited."""

    citation_id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="past_performance")
    record = models.ForeignKey(PastPerformance, on_delete=models.PROTECT, related_name="+")
    version = models.ForeignKey(BidVersion, on_delete=models.PROTECT, related_name="+")
    pkg_item_id = models.TextField()

    class Meta:
        db_table = "past_performance_citation"
        constraints = [
            models.UniqueConstraint(fields=["bid", "record"], name="past_perf_cited_once"),
        ]

    def __str__(self) -> str:
        return f"bid {self.bid_id} cites {self.record_id}"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


REVIEW_STAGE_STEPS = (7, 8)  # 7.14 "sits before step 7 or step 8"


class ReviewStage(Stamped):
    """7.14 review stages (block B72a): the company's named proposal reviews (none by
    default), each before step 7 or step 8. Never deleted: a stage is retired (retired_at).

    TODO(design): 7.14 calls this "an optional company setting"; the 4D.3 Defaults page
    (app/core) has no such setting, so the list is kept here, changed by an Administrator."""

    stage_id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.TextField()
    before_step = models.PositiveSmallIntegerField()
    retired_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "proposal_review_stage"
        constraints = [
            models.CheckConstraint(condition=~Q(name=""), name="review_stage_named"),
            models.CheckConstraint(
                condition=Q(before_step__in=REVIEW_STAGE_STEPS), name="review_stage_step"
            ),
        ]

    def __str__(self) -> str:
        return f"review stage {self.name} before step {self.before_step}"

    @property
    def audit_bid_ref(self) -> str:
        return ""


class ProposalReview(Stamped):
    """7.14 "Each stage ... is an approval record by someone other than the preparer; its
    findings go to T8 or T9" (block B72a): one stage's approval on one bid version, with the
    T8 RFI and T9 risk IDs where the findings were entered. Never edited or deleted; not
    copied to a new version (G-11: approvals are never copied)."""

    review_id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="+")
    version = models.ForeignKey(BidVersion, on_delete=models.PROTECT, related_name="+")
    stage = models.ForeignKey(ReviewStage, on_delete=models.PROTECT, related_name="+")
    reviewer = models.ForeignKey("core.User", on_delete=models.PROTECT, related_name="+")
    designation = models.TextField(blank=True, default="")
    on = models.DateField()
    findings = models.TextField(blank=True, default="")
    rfi_ids = models.JSONField(default=list)
    risk_ids = models.JSONField(default=list)
    evidence = models.ForeignKey(
        "core.BidFile", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )

    class Meta:
        db_table = "proposal_review"

    def __str__(self) -> str:
        return f"bid {self.bid_id} review {self.stage_id} by {self.reviewer_id}"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


# 7.14 discussion log; 7.5b CAS and accounting-system checks (B72b) ----------------------
DISCUSSION_KINDS = ("Evaluation notice", "Clarification request", "Discussion item")  # 7.14


class DiscussionItem(Stamped):
    """7.14 "Discussion log" (block B72b): on a NegotiatedRevision version, one evaluation
    notice, clarification request or discussion item with its received date, due date
    (notified at the 11.6 intervals), response and the T1, T5 and T10 rows it touches.

    TODO(design): 7.14 names no table, ID form or owner: item_id DL-<NNN> per bid, owner a
    bid-team member. Kept on the version it arrived on (not copied by G-11); the response is
    written once (never edited). due_at blank = Unknown (no notice)."""

    discussion_id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="+")
    version = models.ForeignKey(BidVersion, on_delete=models.PROTECT, related_name="+")
    item_id = models.TextField()
    kind = models.TextField()
    subject = models.TextField()
    received_date = models.DateField()
    due_at = models.DateTimeField(null=True, blank=True)
    due_tz = models.TextField()
    owner = models.ForeignKey(
        "core.User", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    req_ids = models.JSONField(default=list)  # T1
    item_ids = models.JSONField(default=list)  # T5
    bid_lines = models.JSONField(default=list)  # T10 (this version)
    response = models.TextField(blank=True, default="")
    responded_at = models.DateTimeField(null=True, blank=True)
    responded_by = models.ForeignKey(
        "core.User", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )

    class Meta:
        db_table = "discussion_item"
        constraints = [
            models.CheckConstraint(condition=Q(kind__in=DISCUSSION_KINDS), name="discussion_kind"),
            models.CheckConstraint(
                condition=~Q(item_id="") & ~Q(subject="") & ~Q(due_tz=""),
                name="discussion_filled",
            ),
            models.CheckConstraint(
                condition=(Q(responded_at__isnull=True) & Q(response=""))
                | (Q(responded_at__isnull=False) & ~Q(response="")),
                name="discussion_response_dated",
            ),
            models.UniqueConstraint(fields=["bid", "item_id"], name="discussion_item_unique"),
        ]

    def __str__(self) -> str:
        return f"bid {self.bid_id} discussion {self.item_id}"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


class CostProposalCompliance(Stamped):
    """7.5b G-16 "three regulatory_checks on a cost proposal" (block B72b), the first two:
    whether Cost Accounting Standards apply (and if so the coverage and the
    disclosure-statement status), and whether the contract type needs an adequate
    accounting system (and the evidence the company holds). One per cost proposal (bid
    version), copied forward with it (G-11). The third (certified-data threshold row) is
    B73's.

    TODO(design): 7.5b names these fields but no table, and no value lists for coverage or
    disclosure-statement status (free text); the evidence is a document reference (text),
    as B72a's rating evidence (no company document store)."""

    proposal = models.OneToOneField(
        CostProposal, on_delete=models.PROTECT, primary_key=True, related_name="compliance"
    )
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="+")
    cas_check = models.ForeignKey(
        RegulatoryCheck, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    cas_coverage = models.TextField(blank=True, default="")
    disclosure_status = models.TextField(blank=True, default="")
    accounting_check = models.ForeignKey(
        RegulatoryCheck, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    accounting_evidence = models.TextField(blank=True, default="")

    class Meta:
        db_table = "cost_proposal_compliance"

    def __str__(self) -> str:
        return f"bid {self.bid_id} cost proposal compliance"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


# ---- 4D.4 D threshold table and the bid's expected award date (block B73a) ----

THRESHOLD_DATE_RULES = ("Solicitations issued on or after", "Contracts awarded on or after")


class RegulatoryThreshold(Stamped):
    """4D.4 D "A regulatory_threshold row holds the threshold key ..., the amount, the
    regulation_baseline it belongs to, the date rule (applies to solicitations issued, or
    contracts awarded, on or after a date), the citation, the source URL, and who checked
    it and when." Company-wide rows (not per bid); seeded as suggested and Not verified.
    Never deleted; the amount is never edited (a changed threshold is a new row).

    TODO(design): 4D.6 has no regulatory_threshold DDL and 4D.3 no Company page for it:
    kept here, written by an Administrator (app.estimating.thresholds). The baseline a row
    "belongs to" is stored as the 4D.4 D basis plus the deviation name (blank for the
    codified FAR and DFARS), matched to the bid's current regulation_baseline. A blank
    date rule or effective date = Unknown (the row is never picked).
    """

    threshold_id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    # Overrides Stamped: null only on the rows the install seeds (suggested, no person).
    created_by = models.ForeignKey(  # type: ignore[assignment]
        "core.User", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    key = models.TextField()
    amount = TrackedField()
    baseline_basis = models.TextField()
    deviation = models.TextField(blank=True, default="")
    date_rule = models.TextField(blank=True, default="")
    effective_from = models.DateField(null=True, blank=True)
    citation = models.TextField(blank=True, default="")
    official_source = models.TextField(blank=True, default="")
    url = models.TextField(blank=True, default="")
    alternate_reason = models.TextField(blank=True, default="")
    checked_by = models.TextField(blank=True, default="")
    checked_date = models.DateField(null=True, blank=True)
    suggested = models.BooleanField(default=False)  # 4D.4 D "seeded as suggested"

    class Meta:
        db_table = "regulatory_threshold"
        constraints = [
            models.CheckConstraint(condition=~Q(key=""), name="regulatory_threshold_key"),
            models.CheckConstraint(
                condition=Q(created_by__isnull=False) | Q(suggested=True),
                name="regulatory_threshold_seeded_or_added",
            ),
            models.CheckConstraint(
                condition=Q(baseline_basis__in=BASELINE_BASES), name="regulatory_threshold_basis"
            ),
            models.CheckConstraint(
                condition=(Q(baseline_basis="Codified FAR and DFARS") & Q(deviation=""))
                | (Q(baseline_basis="Agency class deviation") & ~Q(deviation="")),
                name="regulatory_threshold_deviation",
            ),
            models.CheckConstraint(
                condition=Q(date_rule="") | Q(date_rule__in=THRESHOLD_DATE_RULES),
                name="regulatory_threshold_date_rule",
            ),
        ]

    def __str__(self) -> str:
        return f"threshold {self.key} ({self.baseline_basis} {self.deviation})".strip()

    @property
    def audit_bid_ref(self) -> str:
        return ""


class BidAwardDate(Stamped):
    """4D.4 D "A bid picks each threshold by its own regulation_baseline and its expected
    award date". TODO(design): no field holds the expected award date; smallest option: one
    row per bid (not per version, so G-11 has nothing to copy), a TrackedDate, Unknown
    until the bid team records it with its source."""

    bid = models.OneToOneField(
        Bid, on_delete=models.PROTECT, primary_key=True, related_name="award_date"
    )
    expected_award_date = TrackedDateField()

    class Meta:
        db_table = "bid_award_date"

    def __str__(self) -> str:
        return f"bid {self.bid_id} expected award date"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


FASCSA_NONE, FASCSA_FOUND = "No FASCSA order found", "FASCSA order found"
FASCSA_RESULTS = (FASCSA_NONE, FASCSA_FOUND)


class FascsaSearch(Stamped):
    """9.4 "Each search is recorded with date, who searched and the result" (block B73c):
    one SAM.gov search for "FASCSA order". package_id "" = the bid's search before release
    (T12 check 21); a Purchasing package ID = that package's re-check (9.8 check 15).

    TODO(design): 4D.6 names no table, ID form or result list: fascsa_search, FS-<NNNN> per
    bid, two results (an order found names it). Rows are never edited or deleted; the newest
    row of a bid or package decides. package_id is text, checked by Purchasing on save."""

    search_pk = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="+")
    search_id = models.TextField()
    package_id = models.TextField(blank=True, default="")
    searched_on = models.DateField()
    searched_by = models.ForeignKey("core.User", on_delete=models.PROTECT, related_name="+")
    result = models.TextField()
    order_ref = models.TextField(blank=True, default="")
    evidence = models.ForeignKey(
        "core.BidFile",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        db_column="evidence_file",
        related_name="+",
    )
    note = models.TextField(blank=True, default="")

    class Meta:
        db_table = "fascsa_search"
        constraints = [
            models.CheckConstraint(condition=Q(result__in=FASCSA_RESULTS), name="fascsa_result"),
            models.CheckConstraint(
                condition=~Q(result=FASCSA_FOUND) | ~Q(order_ref=""), name="fascsa_order_named"
            ),
            models.UniqueConstraint(fields=["bid", "search_id"], name="fascsa_search_unique"),
        ]
        indexes = [models.Index(fields=["bid", "package_id"], name="fascsa_search_package_idx")]

    def __str__(self) -> str:
        return f"bid {self.bid_id} FASCSA search {self.search_id}"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


# --- B74a: contract changes after award (7.13) and prime closeout (7.12a) ---

CHANGE_SOURCES = (
    "Modification",
    "Change order or directive",
    "Differing site condition",
    "Company-identified",
    "Prime change to subcontract",
)
CHANGE_STATUSES = (
    "Identified",
    "Notice sent",
    "Pricing",
    "Proposal or REA submitted",
    "Negotiating",
    "Executed",
    "Disputed or claim",
    "Withdrawn",
    "Closed",
)
CLOSEOUT_RESULTS = ("Open", "Passed", "Not applicable")


class ContractChange(Stamped):
    """7.13 contract_change: one change to an awarded contract. clause_req_id names the T1
    row of the clause ("" = Unknown). notice_due is the notice deadline the clause states,
    from notice_check (a regulatory_check); Unknown (notice_due_m) when the clause states
    none. Never deleted."""

    change_id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="contract_changes")
    change_no = models.TextField()  # CC-<NNNN>
    source = models.TextField()
    description = models.TextField()
    clause_req_id = models.TextField(blank=True, default="")
    notice_check = models.ForeignKey(
        RegulatoryCheck, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    notice_due = models.DateTimeField(null=True, blank=True)
    notice_due_m = models.TextField(blank=True, default="")
    owner = models.ForeignKey("core.User", on_delete=models.PROTECT, related_name="+")
    status = models.TextField(default="Identified")
    status_reason = models.TextField(blank=True, default="")

    class Meta:
        db_table = "contract_change"
        constraints = [
            models.CheckConstraint(
                condition=Q(source__in=CHANGE_SOURCES), name="contract_change_source"
            ),
            models.CheckConstraint(
                condition=Q(status__in=CHANGE_STATUSES), name="contract_change_status"
            ),
            models.CheckConstraint(
                condition=~Q(description="") & ~Q(change_no=""), name="contract_change_filled"
            ),
            models.CheckConstraint(
                condition=(Q(notice_due__isnull=False) & Q(notice_due_m=""))
                | (Q(notice_due__isnull=True) & Q(notice_due_m=Marker.UNKNOWN.value)),
                name="contract_change_due_marker",
            ),
            models.UniqueConstraint(fields=["bid", "change_no"], name="contract_change_no"),
        ]

    def __str__(self) -> str:
        return f"bid {self.bid_id} {self.change_no} {self.status}"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


EFFECT_KINDS = ("T1 row", "Item ID", "Package", "Clause", "Schedule")


class ContractChangeEffect(Stamped):
    """7.13 effects of a contract change: an affected T1 row, Item ID, package, clause or
    schedule item, proposed by AI task EST-17 (source "EST-17", with its citations) or
    entered by the Contracts Lead, and accepted by the Contracts Lead (created_by). Only
    accepted effects are rows. A "Clause" effect means the change alters that clause (9.9
    flowdown re-review). Never edited or deleted."""

    change = models.ForeignKey(ContractChange, on_delete=models.PROTECT, related_name="effects")
    kind = models.TextField()
    ref = models.TextField()
    description = models.TextField(blank=True, default="")
    source = models.TextField(default="Manual")
    citations = models.JSONField(null=True, blank=True)

    class Meta:
        db_table = "contract_change_effect"
        constraints = [
            models.CheckConstraint(
                condition=Q(kind__in=EFFECT_KINDS), name="contract_change_effect_kind"
            ),
            models.CheckConstraint(condition=~Q(ref=""), name="contract_change_effect_ref"),
            models.UniqueConstraint(
                fields=["change", "kind", "ref"], name="contract_change_effect_one"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.change_id} {self.kind} {self.ref}"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.change.bid_id)


class PrimeCloseout(Stamped):
    """7.12a closeout of the prime contract, one per bid. The final payment date, with its
    evidence file, starts the retention clock (11.6). approved_* is the Contracts Lead's
    approval (5.4 fields: person, designation, date, evidence = the final payment evidence).

    TODO(design): 5.4's approval_record table is not built (as bid_approval): the approval
    fields are kept on this row."""

    closeout_id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    bid = models.OneToOneField(Bid, on_delete=models.PROTECT, related_name="prime_closeout")
    final_payment_date = models.DateField(null=True, blank=True)
    final_payment_evidence = models.ForeignKey(
        "core.BidFile", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    approved_by = models.ForeignKey(
        "core.User", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    approved_designation = models.TextField(blank=True, default="")
    approved_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "prime_closeout"
        constraints = [
            models.CheckConstraint(
                condition=(
                    Q(final_payment_date__isnull=True) & Q(final_payment_evidence__isnull=True)
                )
                | (Q(final_payment_date__isnull=False) & Q(final_payment_evidence__isnull=False)),
                name="prime_closeout_payment_evidence",
            ),
            models.CheckConstraint(
                condition=Q(approved_at__isnull=True)
                | (
                    Q(approved_by__isnull=False)
                    & ~Q(approved_designation="")
                    & Q(final_payment_date__isnull=False)
                ),
                name="prime_closeout_approved",
            ),
        ]

    def __str__(self) -> str:
        return f"bid {self.bid_id} prime closeout"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


class PrimeCloseoutRow(Stamped):
    """7.12a one checklist row, seeded from a T1 row (source_req_id) or added by the
    Contracts Lead; Passed, or Not applicable with a reason."""

    row_id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    closeout = models.ForeignKey(PrimeCloseout, on_delete=models.PROTECT, related_name="rows")
    row_no = models.PositiveIntegerField()
    label = models.TextField()
    source_req_id = models.TextField(blank=True, default="")
    result = models.TextField(default="Open")
    reason = models.TextField(blank=True, default="")

    class Meta:
        db_table = "prime_closeout_row"
        constraints = [
            models.CheckConstraint(
                condition=Q(result__in=CLOSEOUT_RESULTS), name="prime_closeout_row_result"
            ),
            models.CheckConstraint(
                condition=~Q(result="Not applicable") | ~Q(reason=""),
                name="prime_closeout_row_na_reason",
            ),
            models.CheckConstraint(condition=~Q(label=""), name="prime_closeout_row_label"),
            models.UniqueConstraint(fields=["closeout", "row_no"], name="prime_closeout_row_no"),
        ]

    def __str__(self) -> str:
        return f"closeout row {self.row_no}: {self.result}"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.closeout.bid_id)


MESSAGE_KINDS = ("Invitation", "Reminder", "Other")
# 7.9c: content columns of a stored message; once saved they never change.
MESSAGE_CONTENT = ("package", "vendor", "invitation_id", "kind", "recipient", "subject", "body",
                   "attachments", "drafted_by_ai", "ai_call_id", "no_cui_ticked")  # fmt: skip


class MessageFrozen(Exception):
    """7.9c: a sent message is never edited or deleted; sending again makes a new record."""


class BidMessage(Stamped):
    """7.9c bid_message: one supplier message, sent or scheduled, kept with its bid.

    attachments = [{"file_id", "name", "sha256"}] (Document ID and SHA-256). A scheduled
    Reminder has scheduled_at and no sent_at until it goes; cancelled_at/cancel_reason
    record that it stopped (invitation responded or declined). Triggers (0057) refuse
    DELETE, any change after the message went or was cancelled, and any content change.
    TODO(design): 7.9c names the columns but no key or types; competitor_flags (5.6 flag)
    and cancelled_at/cancel_reason are B79a extensions.
    """

    message_id = models.BigAutoField(primary_key=True)
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="messages")
    package = models.TextField()
    vendor = models.TextField()
    invitation_id = models.TextField()
    invitation = models.ForeignObject(
        SubInvitation,
        on_delete=models.PROTECT,
        related_name="messages",
        from_fields=("bid", "invitation_id"),
        to_fields=("bid", "invitation_id"),
    )
    kind = models.TextField(choices=[(k, k) for k in MESSAGE_KINDS])
    recipient = models.TextField()
    subject = models.TextField()
    body = models.TextField()
    attachments = models.JSONField(default=list, blank=True)
    drafted_by_ai = models.BooleanField(default=False)
    ai_call_id = models.TextField(blank=True, default="")
    no_cui_ticked = models.BooleanField(default=False)
    competitor_flags = models.JSONField(default=list, blank=True)
    approved_by = models.ForeignKey("core.User", on_delete=models.PROTECT, related_name="+")
    approved_at = models.DateTimeField()
    sent_by = models.ForeignKey(
        "core.User", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    scheduled_at = models.DateTimeField(null=True, blank=True)
    sent_at = models.DateTimeField(null=True, blank=True)
    server_response = models.TextField(blank=True, default="")
    bounce = models.TextField(blank=True, default="")
    cancelled_at = models.DateTimeField(null=True, blank=True)
    cancel_reason = models.TextField(blank=True, default="")

    class Meta:
        db_table = "bid_message"
        constraints = [
            models.CheckConstraint(condition=Q(kind__in=MESSAGE_KINDS), name="bid_message_kind"),
            models.CheckConstraint(
                condition=~Q(recipient="") & ~Q(subject="") & ~Q(body=""),
                name="bid_message_filled",
            ),
            models.CheckConstraint(
                condition=Q(sent_at__isnull=True) | Q(cancelled_at__isnull=True),
                name="bid_message_sent_or_cancelled",
            ),
            models.CheckConstraint(
                condition=Q(cancelled_at__isnull=True) | ~Q(cancel_reason=""),
                name="bid_message_cancel_reason",
            ),
            models.CheckConstraint(
                condition=Q(drafted_by_ai=False) | ~Q(ai_call_id=""),
                name="bid_message_ai_call",
            ),
        ]

    def __str__(self) -> str:
        return f"bid {self.bid_id} message {self.message_id} ({self.kind})"

    def save(self, *args: Any, **kwargs: Any) -> None:
        if not self._state.adding:
            old = BidMessage.objects.get(pk=self.pk)
            if old.sent_at is not None or old.cancelled_at is not None:
                raise MessageFrozen("a sent or cancelled message is never changed")
            if any(getattr(old, c) != getattr(self, c) for c in MESSAGE_CONTENT):
                raise MessageFrozen("a stored message's text and recipient never change")
        super().save(*args, **kwargs)

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


class FciAllowance(Stamped):
    """7.9c: the Contracts Lead allows files marked FCI to be attached for one package.
    TODO(design): no table named; one row per (bid, package), never deleted (B79a)."""

    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="fci_allowances")
    package = models.TextField()
    reason = models.TextField()

    class Meta:
        db_table = "fci_allowance"
        constraints = [
            models.CheckConstraint(condition=~Q(package="") & ~Q(reason=""), name="fci_filled"),
            models.UniqueConstraint(fields=["bid", "package"], name="fci_allowance_unique"),
        ]

    def __str__(self) -> str:
        return f"bid {self.bid_id} FCI allowed for {self.package}"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


class TransferChangeRefused(Exception):
    """7.9c: a recorded transfer method is never changed or deleted; record a new one."""


class BidTransferMethod(Stamped):
    """7.9c: the bid's document transfer method, recorded by the Contracts Lead (B79b2).

    The latest row is the method in force; until a row exists the method is Unknown. Rows are
    never changed or deleted (save() here, triggers in 0058). A side table, never a column
    on bid, because SQLite triggers refer to bid tables (a rebuild would drop them).
    TODO(design): 7.9c names no table, columns or method list; the method is free text and
    a reason is required (as the FCI allowance).
    """

    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="transfer_methods")
    method = models.TextField()
    reason = models.TextField()

    class Meta:
        db_table = "bid_transfer_method"
        constraints = [
            models.CheckConstraint(
                condition=~Q(method="") & ~Q(reason=""), name="bid_transfer_method_filled"
            ),
        ]

    def __str__(self) -> str:
        return f"bid {self.bid_id} documents available by {self.method}"

    def save(self, *args: Any, **kwargs: Any) -> None:
        if not self._state.adding:
            raise TransferChangeRefused("a recorded transfer method is never changed")
        super().save(*args, **kwargs)

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


class RecentView(models.Model):
    """recent_view (6.3; block B83a): when the person last opened the bid.

    "What changed" lists change-log rows of the bid newer than last opened (11.2a). The row
    has no audit_bid_ref, so its own change-log rows carry no bid_id and never appear in
    "What changed" (an opening is not a change to the bid).
    TODO(design): 6.3 gives the columns only; "opened" is read as a successful GET of the
    bid page (Overview and status, 11.2).
    """

    user = models.ForeignKey("core.User", on_delete=models.PROTECT, related_name="+")
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="+")
    last_opened = models.DateTimeField()

    class Meta:
        db_table = "recent_view"
        constraints = [
            models.UniqueConstraint(fields=["user", "bid"], name="recent_view_unique"),
        ]

    def __str__(self) -> str:
        return f"user {self.user_id} opened bid {self.bid_id} at {self.last_opened}"


# ---- 4C CUI designation indicator (block B103) ----


class CuiDesignation(Stamped):
    """B103: the designation indicator printed on the first page or sheet of a CUI export
    (4C marking; DoDI 5200.48 form: Controlled by, Controlled by office, CUI category,
    Distribution/dissemination control, POC). Entered by a bid-team member from the
    contract's own marking instructions (source says where, e.g. "DD 254 item 13"), never
    guessed; a blank value is Unknown and printed as "Unknown". Never edited or deleted: a
    change is a new row and the old one is marked superseded (superseded_by).
    TODO(design): 4C names the banner only; these fields and their wording are the build's."""

    designation_id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="cui_designations")
    controlled_by = models.TextField(blank=True, default="")
    controlled_by_office = models.TextField(blank=True, default="")
    categories = models.TextField(blank=True, default="")
    dissemination = models.TextField(blank=True, default="")
    poc = models.TextField(blank=True, default="")
    source = models.TextField()
    superseded_by = models.ForeignKey(
        "self", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )

    class Meta:
        db_table = "cui_designation"
        constraints = [
            models.CheckConstraint(condition=~Q(source=""), name="cui_designation_source"),
        ]

    def __str__(self) -> str:
        return f"CUI designation for {self.bid_id}"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


# --- B157, B158 (BS-087, BS-088): change-order amounts, pay applications -------
CHANGE_COSTS = ("labor", "material", "equipment", "subcontract", "markup")


class ChangeAmount(Stamped):
    """What a contract change costs (B157). Requested: what the company asks for, by cost part.
    Approved: the amount the owner agreed to, with its signed file; pay applications bill it. A
    correction is a new row and the newest of each stage counts. Never edited or deleted.
    TODO(design): 7.13 prices a change through a bid version of kind Change and stores no
    amount on the change; an owner-approved figure is needed to bill it (owner request)."""

    class Stage(models.TextChoices):
        REQUESTED = "Requested"
        APPROVED = "Approved"

    amount_id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    change = models.ForeignKey(ContractChange, on_delete=models.PROTECT, related_name="amounts")
    stage = models.TextField()
    labor = TrackedField()
    material = TrackedField()
    equipment = TrackedField()
    subcontract = TrackedField()
    markup = TrackedField()
    amount = TrackedField()  # Requested: the total of the parts
    days = TrackedField()
    basis = models.TextField(blank=True, default="")
    evidence = models.ForeignKey(
        "core.BidFile", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )

    class Meta:
        db_table = "contract_change_amount"
        constraints = [
            models.CheckConstraint(
                condition=Q(stage="Requested") | Q(stage="Approved", evidence__isnull=False),
                name="contract_change_amount_stage",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.change_id} {self.stage}"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.change.bid_id)


class PayApplication(Stamped):
    """One bill to the owner or prime after award (B158, BS-088). Its lines are the schedule of
    values (7.12) and the approved contract changes. Retainage is a fraction (0.10 = 10 %).
    Once issued it is never edited; the next one continues from it."""

    application_id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="pay_applications")
    number = models.PositiveIntegerField()
    period_to = models.DateField()
    retainage_work = TrackedField()
    retainage_stored = TrackedField()
    issued_by = models.ForeignKey(
        "core.User", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    issued_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "pay_application"
        constraints = [
            models.UniqueConstraint(fields=["bid", "number"], name="pay_application_no"),
            _both_or_neither("issued_by", "issued_at", "pay_application_issued_pair"),
        ]

    def __str__(self) -> str:
        return f"bid {self.bid_id} pay application {self.number}"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


class PayApplicationLine(Stamped):
    """One line of a pay application: the value scheduled, the work billed on earlier
    applications and on this one, and the materials stored now (B158)."""

    line_id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    application = models.ForeignKey(PayApplication, on_delete=models.PROTECT, related_name="lines")
    position = models.PositiveIntegerField()
    key = models.TextField()  # the bid line, or the CC-<NNNN> of an approved change
    is_change = models.BooleanField(default=False)
    description = models.TextField(blank=True, default="")
    scheduled = TrackedField()
    previous = TrackedField()
    this_period = TrackedField()
    stored = TrackedField()

    class Meta:
        db_table = "pay_application_line"
        constraints = [
            models.UniqueConstraint(fields=["application", "key"], name="pay_application_line_key"),
        ]

    def __str__(self) -> str:
        return f"{self.application_id} {self.key}"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.application.bid_id)


class CostSummary(Stamped):
    """A bid's Cost Summary for one scope (7.15.2; CS2b). A trial until
    in_use. Percentages are kept as typed (7.25 = 7.25 %); foreman_per and apprentice_per are
    the estimated workers for each one added. revision goes up with every save."""

    bid = models.OneToOneField(Bid, on_delete=models.PROTECT, related_name="cost_summary")
    scope = models.ForeignKey(
        "core.WorkScope", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    revision = models.PositiveIntegerField(default=1)
    in_use = models.BooleanField(default=False)  # the bid's price comes from it (7.15.3; CS2d)
    foreman_class = models.TextField(blank=True, default="")
    foreman_per = TrackedField()
    apprentice_class = models.TextField(blank=True, default="")
    apprentice_per = TrackedField()
    overtime_pct = TrackedField()
    second_shift_pct = TrackedField()
    second_shift_rate = TrackedField()
    shop_pct = TrackedField()
    shop_rate = TrackedField()
    small_tools_pct = TrackedField()
    sales_tax_pct = TrackedField()
    overhead_pct = TrackedField()
    profit_pct = TrackedField()
    sub_markup_pct = TrackedField()
    equipment_markup_pct = TrackedField()
    general_conditions = TrackedField()  # 7.15.2 rule 8 (CS2c1)
    bond_pct = TrackedField()

    class Meta:
        db_table = "cost_summary"

    def __str__(self) -> str:
        return f"Cost Summary of {self.bid_id}"


class CostSummaryYear(Stamped):
    """The share of the hours that falls in a year (7.15.2 rule 4), a percent as typed."""

    summary = models.ForeignKey(CostSummary, on_delete=models.PROTECT, related_name="years")
    year = models.PositiveSmallIntegerField()
    share_pct = TrackedField()

    class Meta:
        db_table = "cost_summary_year"
        ordering = ("year",)
        constraints = [
            models.UniqueConstraint(fields=["summary", "year"], name="cost_summary_year_once"),
            models.CheckConstraint(
                condition=Q(year__gte=2000, year__lte=2100), name="cost_summary_year_valid"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.year}"


class CostSummaryRate(Stamped):
    """A class's rates in a year on this bid: copied from the company's (7.15.1), then changed
    here. source_ref on each value says which."""

    in_year = models.ForeignKey(CostSummaryYear, on_delete=models.PROTECT, related_name="rates")
    labor_class = models.TextField()
    regular = TrackedField()
    ot_premium = TrackedField()

    class Meta:
        db_table = "cost_summary_rate"
        constraints = [
            models.UniqueConstraint(
                fields=["in_year", "labor_class"], name="cost_summary_rate_once"
            ),
            models.CheckConstraint(condition=~Q(labor_class=""), name="cost_summary_rate_class"),
        ]

    def __str__(self) -> str:
        return self.labor_class
