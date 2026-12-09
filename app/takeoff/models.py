"""Takeoff tables (design 8.1 steps 3, 4 and 6; B34, B35a).

Sheet is one register row per PDF page of a drawing file. ScaleCheck is one recorded scale
verification of a sheet; a check is never changed (a new check is a new row) and the newest
one counts. Measurement (B35a) is one saved Count, Length, Area or Volume with its
geometry. Rows are stamped and never deleted (Stamped); changes are change-logged (B12).

TODO(design): 8.1 step 3 names the register facts but no columns; the column choices here
(text fields, scales_found as a JSON list) are build choices.
"""

from typing import Any

from django.db import models
from django.db.models import Q

from app.estimating.models import Bid, Stamped
from app.rules.fields import TrackedDateField, TrackedField
from app.takeoff.contracts import ScaleResult, SheetKind


class ScaleCheckChangeRefused(Exception):
    """A recorded scale check is never changed."""


class Sheet(Stamped):
    """8.1 step 3: one page of a drawing file in the bid's sheet register."""

    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="sheets")
    bid_file = models.ForeignKey("core.BidFile", on_delete=models.PROTECT, related_name="sheets")
    page = models.PositiveIntegerField()
    label = models.TextField()  # file name and page until the sheet number is known
    sheet_number = models.TextField(blank=True, default="")
    title = models.TextField(blank=True, default="")
    discipline = models.TextField(blank=True, default="")
    revision = models.TextField(blank=True, default="")
    sheet_date = TrackedDateField()
    scales_found = models.JSONField(default=list, blank=True)
    kind = models.CharField(max_length=6, choices=[(k.value, k.value) for k in SheetKind])
    not_to_scale = models.BooleanField(default=False)
    not_to_scale_line = models.TextField(blank=True, default="")

    class Meta:
        db_table = "takeoff_sheet"
        constraints = [
            models.UniqueConstraint(fields=["bid_file", "page"], name="takeoff_sheet_page"),
            models.CheckConstraint(
                condition=Q(kind__in=sorted(k.value for k in SheetKind)),
                name="takeoff_sheet_kind",
            ),
            models.CheckConstraint(condition=Q(page__gte=1), name="takeoff_sheet_page_from_1"),
        ]

    def __str__(self) -> str:
        return self.sheet_number or self.label


class ScaleCheck(Stamped):
    """8.1 step 4: the two picked ends (PDF points), the stated scale, the written value,
    the bid's tolerance and the pass or fail result."""

    sheet = models.ForeignKey(Sheet, on_delete=models.PROTECT, related_name="scale_checks")
    first_x = models.DecimalField(max_digits=18, decimal_places=4)
    first_y = models.DecimalField(max_digits=18, decimal_places=4)
    second_x = models.DecimalField(max_digits=18, decimal_places=4)
    second_y = models.DecimalField(max_digits=18, decimal_places=4)
    stated_scale = models.TextField()
    written_text = models.TextField()  # the written value as entered
    metric = models.BooleanField()
    tolerance = TrackedField()
    measured_length = TrackedField()
    written_length = TrackedField()
    difference = TrackedField()
    result = models.CharField(max_length=4, choices=[(r.value, r.value) for r in ScaleResult])

    class Meta:
        db_table = "takeoff_scale_check"
        constraints = [
            models.CheckConstraint(
                condition=Q(result__in=sorted(r.value for r in ScaleResult)),
                name="takeoff_scale_check_result",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.sheet} scale check: {self.result}"

    def save(self, *args: Any, **kwargs: Any) -> None:
        if self.pk is not None and ScaleCheck.objects.filter(pk=self.pk).exists():
            raise ScaleCheckChangeRefused("a recorded scale check is never changed")
        super().save(*args, **kwargs)


class MeasurementChangeRefused(Exception):
    """A saved measurement is never changed (a new measurement is a new row and Item ID)."""


MEASURE_TOOLS = ("Count", "Length", "Area", "Volume")  # 8.1 step 6
MEASURE_UNITS = ("EA", "LF", "SF", "CY", "M", "M2", "M3")  # 7.4b and the 8.2 metric units


class Measurement(Stamped):
    """8.1 step 6: one measurement on a sheet with its geometry in PDF points, so it can be
    highlighted again (8.2). It takes its own Item ID (6.2, B16), which the Takeoff Detail
    line (8.2, B36) carries. geometry: {"marks": [[x, y], ...]} for Count, {"points": ...}
    for Length, {"outline": [[x, y], ...], "deductions": [[[x, y], ...], ...]} for Area and
    Volume (8.3a "stores the gross outline and the openings"). Values are text, so Decimal
    points survive JSON."""

    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="measurements")
    item_id = models.TextField()
    item = models.ForeignObject(
        "core.Item",
        on_delete=models.PROTECT,
        related_name="+",
        from_fields=("bid", "item_id"),
        to_fields=("bid", "item_id"),
    )
    sheet = models.ForeignKey(Sheet, on_delete=models.PROTECT, related_name="measurements")
    scale_check = models.ForeignKey(
        ScaleCheck, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    tool = models.CharField(max_length=6, choices=[(t, t) for t in MEASURE_TOOLS])
    package = models.TextField()
    description = models.TextField()
    tag = models.TextField(blank=True, default="")  # legend tag of a count (8.3a colour)
    geometry = models.JSONField()
    unit = models.CharField(max_length=2, choices=[(u, u) for u in MEASURE_UNITS])
    quantity = TrackedField()
    gross = TrackedField()
    deducted = TrackedField()
    depth = TrackedField()

    class Meta:
        db_table = "takeoff_measurement"
        constraints = [
            models.UniqueConstraint(fields=["bid", "item_id"], name="takeoff_measurement_item"),
            models.CheckConstraint(
                condition=Q(tool__in=sorted(MEASURE_TOOLS)), name="takeoff_measurement_tool"
            ),
            models.CheckConstraint(
                condition=Q(unit__in=sorted(MEASURE_UNITS)), name="takeoff_measurement_unit"
            ),
            models.CheckConstraint(
                condition=~Q(package=""), name="takeoff_measurement_package_chosen"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.item_id} {self.tool} on {self.sheet}"

    def save(self, *args: Any, **kwargs: Any) -> None:
        if self.pk is not None and Measurement.objects.filter(pk=self.pk).exists():
            raise MeasurementChangeRefused("a saved measurement is never changed")
        super().save(*args, **kwargs)
