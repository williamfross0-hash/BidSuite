"""Service-quote tables (design 7.11, 7.4b T5-S; B33a).

ServiceQuote is the header on a bid (B33 plan). ServiceLine is a T5-S row keyed (bid,
item_id) to an SVC- item (6.2), with the composite FK added by item_reference() in the
migration. CatalogStep is the 7.11 step 3 service catalog; CleaningTrial the step 5 trial.
Every row is stamped and never deleted (Stamped); changes are change-logged (B12).

TODO(design): 7.11 gives no column list for the catalog or the trial record: a catalog step
is a name with its Process / Test list values; a trial is its parts, results and the process
it proves (7.11 step 5 words), each linked to its quote.
"""

from typing import NoReturn

from django.db import models
from django.db.models import Q
from django.utils import timezone

from app.estimating.models import Bid, BidDeleteRefused, Stamped
from app.rules.fields import TrackedField
from app.servicequote.contracts import (
    LineMarker,
    Process,
    QuoteStrategy,
    ShopField,
    TestType,
)


def _in(name: str, values: list[str]) -> Q:
    return Q(**{f"{name}__in": sorted(values)})  # sorted: a stable migration (B27a note)


class ServiceQuote(Stamped):
    """The 7.11 step 1 intake header of a service quote (one per bid)."""

    bid = models.OneToOneField(
        Bid, on_delete=models.PROTECT, primary_key=True, related_name="service_quote"
    )
    customer = models.TextField()
    rfq_po_ref = models.TextField(blank=True, default="")
    po_terms = models.TextField(blank=True, default="")
    strategy = models.TextField(blank=True, default="")  # "" = not chosen

    class Meta:
        db_table = "service_quote"
        constraints = [
            models.CheckConstraint(
                condition=Q(strategy="") | _in("strategy", [s.value for s in QuoteStrategy]),
                name="service_quote_strategy",
            )
        ]

    def __str__(self) -> str:
        return f"service quote on bid {self.bid_id}"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


class ServiceLine(Stamped):
    """One T5-S line (7.4b, columns A-AE). labor_cost and line_total are written by
    app.servicequote.lines, never typed."""

    pk = models.CompositePrimaryKey("bid", "item_id")
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="service_lines")
    item_id = models.TextField()
    item = models.ForeignObject(
        "core.Item",
        on_delete=models.PROTECT,
        related_name="+",
        from_fields=("bid", "item_id"),
        to_fields=("bid", "item_id"),
    )
    customer = models.TextField(blank=True, default="")
    rfq_po_ref = models.TextField(blank=True, default="")
    part = models.TextField(blank=True, default="")
    part_number = models.TextField(blank=True, default="")
    quantity = TrackedField()
    material = models.TextField(blank=True, default="")
    customer_spec = models.TextField(blank=True, default="")
    cleanliness_requirement = models.TextField(blank=True, default="")
    process = models.TextField(blank=True, default="")
    test_type = models.TextField(blank=True, default="")
    test_pressure = TrackedField()
    test_medium = models.TextField(blank=True, default="")
    shop_field = models.TextField(blank=True, default="")
    labor_hours = TrackedField()
    labor_rate = TrackedField()
    labor_cost = TrackedField()
    clean_room_cost = TrackedField()
    consumables_cost = TrackedField()
    lab_cost = TrackedField()
    lab_source = models.TextField(blank=True, default="")
    packaging_cost = TrackedField()
    documentation = models.TextField(blank=True, default="")
    documentation_cost = TrackedField()
    mobilization_cost = TrackedField()
    crew_days = TrackedField()
    equipment_cost = TrackedField()
    line_total = TrackedField()
    lead_time = models.TextField(blank=True, default="")
    trial_id = models.TextField(blank=True, default="")
    marker = models.TextField(blank=True, default="")

    class Meta:
        db_table = "service_line"
        constraints = [
            models.CheckConstraint(
                condition=Q(process="") | _in("process", [p.value for p in Process]),
                name="service_line_process",
            ),
            models.CheckConstraint(
                condition=Q(test_type="") | _in("test_type", [t.value for t in TestType]),
                name="service_line_test_type",
            ),
            models.CheckConstraint(
                condition=Q(shop_field="") | _in("shop_field", [s.value for s in ShopField]),
                name="service_line_shop_field",
            ),
            models.CheckConstraint(
                condition=_in("marker", [m.value for m in LineMarker]),
                name="service_line_marker",
            ),
        ]

    def __str__(self) -> str:
        return f"bid {self.bid_id} service line {self.item_id}"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


class CatalogStep(models.Model):
    """One service-catalog step (7.11 step 3). example marks the 1A example pack (EXAMPLE).
    No rates: rates come from the service process rate card or the line (7.11). Seeded at
    install (no person), like the Master Library (4C); never deleted."""

    name = models.TextField(unique=True)
    process = models.TextField(blank=True, default="")
    test_type = models.TextField(blank=True, default="")
    example = models.BooleanField(default=False)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        db_table = "service_catalog_step"
        constraints = [
            models.CheckConstraint(
                condition=Q(process="") | _in("process", [p.value for p in Process]),
                name="service_catalog_process",
            ),
            models.CheckConstraint(
                condition=Q(test_type="") | _in("test_type", [t.value for t in TestType]),
                name="service_catalog_test_type",
            ),
        ]

    def __str__(self) -> str:
        return self.name

    def delete(self, *args: object, **kwargs: object) -> NoReturn:
        raise BidDeleteRefused("catalog steps are never deleted")


class CleaningTrial(Stamped):
    """A cleaning trial linked to its quote (7.11 step 5); trial_id TR-<NNNN> per quote."""

    pk = models.CompositePrimaryKey("quote", "trial_id")
    quote = models.ForeignKey(ServiceQuote, on_delete=models.PROTECT, related_name="trials")
    trial_id = models.TextField()
    parts = models.TextField()
    results = models.TextField(blank=True, default="")
    process_proven = models.TextField(blank=True, default="")

    class Meta:
        db_table = "cleaning_trial"

    def __str__(self) -> str:
        return f"cleaning trial {self.trial_id} on bid {self.quote_id}"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.quote_id)
